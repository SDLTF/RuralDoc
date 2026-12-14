"""Clinician-owned facts, actions and longitudinal tasks for the local workbench.

The existing entity store provides transactions and idempotency. Clinical rules
remain in dialogue/engine; this module never promotes model text to a fact.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import engine as e

TERMINAL = {"completed", "cancelled", "rejected"}
TASK_TRANSITIONS = {
    "pending": {"in_progress", "waiting", "completed", "cancelled"},
    "in_progress": {"waiting", "completed", "cancelled"},
    "waiting": {"in_progress", "completed", "cancelled"},
}
REFERRAL_TRANSITIONS = {
    "pending": {"contacted", "cancelled"},
    "contacted": {"accepted", "rejected", "cancelled"},
    "accepted": {"contacted", "departed", "cancelled"},
    "departed": {"arrived"},
    "arrived": {"completed"},
}
FACT_STATUSES = {"known", "absent", "unknown", "conflicting"}


def clinician(con):
    return e.get(con, "clinician", "local", False) or {
        "id": "local",
        "name": "本机医生",
        "version": 0,
    }


def version(item, expected):
    if item.get("version", item.get("revision")) != expected:
        raise e.WorkflowError("记录已被更新，请刷新后核对差异。", "VERSION_CONFLICT")


def timestamp(value):
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, AttributeError):
        raise e.WorkflowError("请提供带时区的有效时间。", "INVALID_TIME", 422) from None


def profile_for(con, encounter):
    profile = e.get(con, "patient_profile", encounter["patient_id"], False)
    if profile is None:
        profile = dict(
            id=encounter["patient_id"],
            name_alias=encounter["name_alias"],
            sex=encounter["sex"],
            created_at=encounter["created_at"],
            version=1,
        )
        e.put(con, "patient_profile", profile)
    return profile


def migrate(con):
    for patient in e.rows(con, "encounter"):
        profile_for(con, patient)
    from .agent_state import materialize_executions
    materialize_executions(con)
    tasks = e.rows(con, "care_task")
    for item in tasks:
        if item["kind"] != "referral" or item["status"] != "rejected" or item.get("followup_id"):
            continue
        # Do not reopen a historical transfer that subsequently completed.
        if any(t["encounter_id"] == item["encounter_id"] and t["kind"] == "referral"
               and t["status"] in {"arrived", "completed"}
               and t.get("updated_at", "") >= item.get("updated_at", item["created_at"]) for t in tasks):
            continue
        follow_rejection(con, e.get(con, "encounter", item["encounter_id"]), item)


def follow_rejection(con, patient, item):
    if item.get("followup_id"):
        return
    follow = create_task(con, patient, dict(
        kind="review", rejected_task_id=item["id"], owner=item.get("owner"),
        due_at=e.now(), title="拒收后重新协调 · " + item.get("hospital_name", item["title"]),
        note="核实后续安排并记录去向。拒收记录：" + (item.get("events") or [{}])[-1].get("note", ""),
    ))
    item["followup_id"] = follow["id"]
    e.put(con, "care_task", item)


def initial_facts(patient):
    if "facts" in patient:
        return patient["facts"]
    clinical = patient.get("clinical_state") or {}
    facts = []
    for key, value in clinical.get("facts", {}).items():
        facts.append(
            dict(
                id=key,
                label=key,
                value=value.get("quote", ""),
                status=value.get("status", "unknown"),
                source="patient",
                confirmed=patient.get("dialogue_guard", {}).get("status") == "reviewed",
                observed_at=patient.get("created_at"),
                version=1,
                scope="encounter",
                source_id=value.get("message_id"),
            )
        )
    facts.insert(
        0,
        dict(
            id="complaint",
            label="当前主诉",
            value=patient["text"],
            status="known",
            source="patient",
            confirmed=False,
            observed_at=patient.get("created_at"),
            version=1,
            scope="encounter",
        ),
    )
    return facts


def description(patient):
    if "facts" not in patient:
        clinical = patient.get("clinical_state") or {}
        return (
            clinical.get("text", patient["text"])
            if clinical.get("revision") == patient.get("revision")
            else patient["text"]
        )
    labels = {
        "known": "已记录",
        "absent": "明确未见",
        "unknown": "未知 / 未确认",
        "conflicting": "存在冲突",
    }
    return "\n".join(
        f"{f['label']}（{labels[f['status']]}，{'医生已确认' if f['confirmed'] else '待核实'}，"
        f"来源：{f['source']}）：{'明确否认：' if f['status'] == 'absent' else '尚未确认是否：' if f['status'] in {'unknown', 'conflicting'} else ''}{f['value']}"
        for f in patient["facts"]
    )


def medical_key(patient):
    return e.digest(
        {
            "description": description(patient),
            "age": patient["age"],
            "sex": patient["sex"],
            "pregnancy": patient.get("pregnancy_status"),
        }
    )


def cache_key(con, patient, mode):
    from .specialty_packs import PACK_VERSION
    from .dialogue_rules import RULE_VERSION
    from .agent_state import VERSION

    # Facts, evidence corpus and model configuration each invalidate medical reasoning.
    config = e.settings()
    return e.digest(
        dict(
            medical=medical_key(patient),
            mode=mode,
            model=config["DEEPSEEK_MODEL"],
            **({"review_model": config["REVIEW_MODEL"]} if config.get("REVIEW_MODEL") else {}),
            provider=config["DEEPSEEK_BASE_URL"],
            pack=PACK_VERSION,
            rules=RULE_VERSION,
            agent=VERSION,
            evidence=e.knowledge(),
            experiences=e.rows(con, "experience"),
            external=e.rows(con, "external_evidence"),
        )
    )


def save_revision(con, patient):
    patient["revision"] += 1
    canonical = description(patient)
    if patient.get("facts"):
        complaint = next(
            (f["value"] for f in patient["facts"] if f["id"] == "complaint"),
            patient["text"][:1600],
        )
        patient["text"] = (
            "动态问诊摘要（医生维护）\n当前主诉：" + complaint + "\n" + canonical
        )
    patient["clinical_state"] = dict(
        patient.get("clinical_state") or {},
        text=canonical,
        revision=patient["revision"],
    )
    e.put(con, "encounter", patient)
    e.put(
        con,
        "revision",
        dict(
            patient,
            id=f"{patient['id']}:{patient['revision']}",
            encounter_id=patient["id"],
        ),
    )


def sync_review(con, patient, session, note):
    """A reviewed note and a reviewed dialogue have one downstream snapshot."""
    from .clinical_routing import fields_for, session_scope

    existing = {f["id"]: f for f in patient.get("facts", [])}
    facts = [
        f
        for f in existing.values()
        if f["source"] in {"clinician", "result", "family"}
        or f.get("confirmed_by")
        or f["id"].startswith("result_")
    ]
    facts.insert(
        0,
        dict(
            id="complaint",
            label="当前主诉",
            value=session_scope(session)["current_complaint"],
            status="known",
            source="patient",
            confirmed=True,
            version=1,
            observed_at=e.now(),
            scope="encounter",
        ),
    )
    for key, field in fields_for(session).items():
        if (
            key == "complaint"
            or existing.get(key, {}).get("source") == "clinician"
            or existing.get(key, {}).get("confirmed_by")
        ):
            continue
        item = session["facts"].get(key, {})
        facts.append(
            dict(
                id=key,
                label=field["label"],
                value=item.get("quote", "未确认"),
                status=item.get("status", "unknown"),
                source="patient",
                confirmed=True,
                source_id=item.get("message_id"),
                observed_at=e.now(),
                version=1,
                scope="history" if key == "history" else "encounter",
            )
        )
    if note.strip():
        facts = [f for f in facts if f["id"] != "clinician_note"]
        facts.append(
            dict(
                id="clinician_note",
                label="医生复核补充",
                value=note,
                status="known",
                source="clinician",
                confirmed=True,
                observed_at=e.now(),
                version=1,
                scope="encounter",
            )
        )
    patient["facts"] = list({f["id"]: f for f in facts}.values())
    patient["clinical_state"]["text"] = description(patient)
    e.put(con, "encounter", patient)
    e.put(
        con,
        "revision",
        dict(
            patient,
            id=f"{patient['id']}:{patient['revision']}",
            encounter_id=patient["id"],
        ),
    )


def edit_fact(con, patient, data):
    from . import dialogue as d
    from .clinical_routing import fields_for, update_routing

    version(patient, data.pop("expected_revision"))
    facts = initial_facts(patient)
    identifier = data.pop("fact_id", None) or e.uid("fact")
    old = next((f for f in facts if f["id"] == identifier), None)
    fact = dict(old or {})
    fact.update(
        data,
        id=identifier,
        version=(old or {}).get("version", 0) + 1,
        observed_at=timestamp(data.get("observed_at")) or e.now(),
        confirmed_by=clinician(con)["name"],
        confirmed=True,
    )
    patient["facts"] = [f for f in facts if f["id"] != identifier] + [fact]
    hits = d.scan_red_flags(fact["value"]) if fact["status"] == "known" else []
    critical = any(
        hit["status"] == "present" and hit.get("severity") != "urgent" for hit in hits
    )
    if critical:
        patient["urgency"] = "emergency"
        patient["transport"] = "medical_transport"
        patient["dialogue_guard"] = dict(status="red_flag", reason="clinician_fact")
    elif any(hit["status"] == "present" for hit in hits):
        patient["urgency"] = "urgent"
    save_revision(con, patient)
    session = d.latest(con, patient["id"])
    if session and session["status"] != "red_flag":
        session["base_revision"] = patient["revision"]
        session["version"] += 1
        session["pending_turn"] = None
        if identifier == "complaint":
            message = d.add_message(
                session, "user", "更正主诉：" + fact["value"], clinician_correction=True
            )
            update_routing(session, message["text"], message["id"])
            patient["needs"] = []
        if identifier in fields_for(session):
            message = d.add_message(
                session, "user", fact["value"], clinician_correction=True
            )
            session["facts"][identifier] = dict(
                status="known" if fact["status"] in {"known", "absent"} else "unknown",
                quote=fact["value"],
                message_id=message["id"],
                clinician_confirmed=True,
            )
            session["fact_conflicts"] = [x for x in session.get("fact_conflicts", []) if x["field"] != identifier]
        # Changed observations require a fresh risk/summary review, not a fresh interview.
        session["status"] = "needs_review"
        session["stop_reason"] = "clinician_correction"
        session["summary"] = d.build_summary(session)
        if critical:
            session.update(
                status="red_flag",
                stop_reason="red_flag",
                red_flags=session.get("red_flags", []) + hits,
            )
        from .consultation import invalidate
        invalidate(session, session["stop_reason"])
        e.put(con, "dialogue", session)
        if patient.get("dialogue_guard", {}).get("status") != "red_flag":
            patient["dialogue_guard"] = dict(
                status="needs_review", session_id=session["id"]
            )
            e.put(con, "encounter", patient)
    elif not session and patient.get("dialogue_guard", {}).get("status") != "red_flag":
        patient["dialogue_guard"] = dict(
            status="needs_review", reason="clinician_correction"
        )
        e.put(con, "encounter", patient)
    e.put(
        con,
        "revision",
        dict(
            patient,
            id=f"{patient['id']}:{patient['revision']}",
            encounter_id=patient["id"],
        ),
    )
    e.audit(
        con,
        patient["id"],
        "fact",
        "医生修订患者事实",
        f"{fact['label']} · {fact['status']} · {clinician(con)['name']}",
    )
    e.put(
        con,
        "fact_change",
        dict(
            id=e.uid("change"),
            encounter_id=patient["id"],
            before=old,
            after=fact,
            revision=patient["revision"],
            actor=clinician(con)["name"],
            at=e.now(),
        ),
    )
    return patient


def resource_fingerprint(patient, resources, hospitals):
    relevant = [r for r in resources if r["id"] in patient["needs"]]
    # Hospitals matter only when local resources cannot satisfy the confirmed needs.
    local_ready = (
        patient["urgency"] != "emergency"
        and bool(relevant)
        and len(relevant) == len(patient["needs"])
        and all(
            e.fresh(r) and r["status"] == "available" and r["quantity"] > 0
            for r in relevant
        )
    )
    return e.digest(
        {"resources": relevant, "hospitals": [] if local_ready else hospitals}
    )


def contract(patient, rag, plan):
    actions = []
    mappings = {g["index"]: g for g in rag.get("decision_gaps", [])}
    for index, missing in enumerate(rag.get("missing_information", [])):
        if not missing.strip():
            continue
        actions.append(
            dict(
                id=f"verify-{index}",
                kind="verify",
                title=missing,
                status="proposed",
                blocking=rag.get("mode") in {"live", "retrieval_only"},
                evidence_ids=[],
                conditions=["医生核实后记录结果或保留未知并改用人工处置"],
                resources=[],
                requires_confirmation=True,
                fact_revision=patient["revision"],
                affected_resources=mappings.get(index, {}).get("resource_ids", []),
                acquisition=mappings.get(index, {}).get("acquisition", "clinician_review"),
            )
        )
    for item in plan["local"]:
        actions.append(
            dict(
                id="service-" + item["id"],
                kind="service",
                title=item["name"],
                status="proposed",
                blocking=False,
                evidence_ids=[],
                conditions=["医生已确认的服务需求", "执行前核实资源状态"],
                resources=[item["id"]],
                requires_confirmation=True,
                fact_revision=patient["revision"],
            )
        )
    evidence = list(
        dict.fromkeys(
            ref for c in rag.get("candidates", []) for ref in c["evidence_ids"]
        )
    )
    from .clinical_routing import route, suggested_services

    proposed = [
        code
        for code in suggested_services(route(description(patient)))
        if code not in patient["needs"]
    ]
    model_actions = {a["resource_id"]: a for a in rag.get("actions", [])}
    if rag.get("mode") == "live":
        proposed = [code for code in model_actions if code not in patient["needs"]]
    if rag.get("candidates"):
        for code in proposed:
            resource = next((r for r in e.RESOURCES if r["id"] == code), None)
            if resource:
                actions.append(
                    dict(
                        id="consider-" + code,
                        kind="consider_service",
                        title="核实是否需要" + resource["name"],
                        status="proposed",
                        blocking=False,
                        evidence_ids=model_actions.get(code, {}).get(
                            "evidence_ids", evidence
                        ),
                        reason=model_actions.get(code, {}).get(
                            "reason", "本地问诊方向提示"
                        ),
                        conditions=model_actions.get(code, {}).get(
                            "conditions", ["相关问诊方向提示，需医生结合现场判断适用性"]
                        ),
                        resources=[code],
                        requires_confirmation=True,
                        fact_revision=patient["revision"],
                    )
                )
    from .agent_state import dependencies
    dependency_map = {x["resource_id"]: x["fact_ids"] for x in rag.get("action_dependencies", [])}
    for action in actions:
        selected = dependency_map.get(action["resources"][0]) if action["resources"] else None
        action["dependency_snapshot"] = dependencies(patient, selected)
        action["unresolved_fact_ids"] = [f["id"] for f in initial_facts(patient)
                                         if selected and f["id"] in selected and
                                         (f["status"] not in {"known", "absent"} or not f["confirmed"])]
        action["blocked_by"] = [a["id"] for a in actions if a["kind"] == "verify" and a["blocking"]
                                and (not a["affected_resources"] or set(a["affected_resources"]) & set(action["resources"]))]
        action["invalidated_by"] = ["依赖事实变化", "新增风险或未核实结果", "资源与医学依据变化"]
    return dict(
        contract_version=2,
        actions=actions,
        medical_key=medical_key(patient),
        decision_summary=dict(
            reason=rag.get("summary", plan["headline"]),
            resource_gaps=[
                r["name"] for r in plan["local"] if r["status"] != "available"
            ],
            unknowns=rag.get("missing_information", []),
        ),
        dependencies=dict(
            fact_revision=patient["revision"], resource_ids=patient["needs"]
        ),
    )


def check_actions(plan):
    from .agent_state import check_action
    check_action(plan, {"blocked_by": []})
    for action in plan.get("actions", []):
        if action["kind"] != "verify" and action["status"] != "dismissed":
            check_action(plan, action)
    if any(
        a["blocking"] and a["status"] == "proposed" for a in plan.get("actions", [])
    ):
        raise e.WorkflowError(
            "请先核实医学研判中的关键未知项，或切换人工处置。", "UNRESOLVED_ACTIONS"
        )


def create_task(con, patient, data):
    from .agent_state import dependencies, reconcile_task
    if patient.get("care_status") == "completed" and data["kind"] in {
        "treatment",
        "check",
    }:
        raise e.WorkflowError(
            "本次接诊已结束，请先恢复接诊或建立复诊。", "ENCOUNTER_CLOSED"
        )
    existing = reconcile_task(con, patient, data)
    if existing:
        return existing
    item = dict(
        data,
        id=e.uid("task"),
        encounter_id=patient["id"],
        patient_id=patient["patient_id"],
        status="pending",
        version=1,
        created_at=e.now(),
        events=[],
        owner=data.get("owner") or clinician(con)["name"],
        due_at=timestamp(data.get("due_at")),
        origin="clinician",
        fact_revision=patient["revision"],
        dependency_snapshot=data.get("dependency_snapshot") or dependencies(patient),
        approval=dict(revision=patient["revision"], actor=clinician(con)["name"], at=e.now(),
                      note=data.get("note", ""), manual=patient.get("work_mode") == "manual"),
    )
    if item["kind"] == "referral":
        from ruraldoc import geography

        hospitals = geography.catalog().get("hospitals", [])
        hospital = next(
            (h for h in hospitals if h["id"] == item.get("hospital_id")), None
        )
        if hospital:
            item["hospital_name"] = hospital["name"]
        elif not item.get("hospital_id") and item.get("manual_hospital"):
            item["hospital_name"] = item["manual_hospital"] + "（手工登记）"
        else:
            raise e.WorkflowError("请选择院区或手工登记接收单位。", "UNKNOWN_HOSPITAL", 422)
    e.put(con, "care_task", item)
    e.audit(con, patient["id"], "task", "建立" + item["title"], item["owner"])
    return item


def transition_task(con, item, data):
    version(item, data["expected_version"])
    status = data["status"]
    transitions = (
        REFERRAL_TRANSITIONS if item["kind"] == "referral" else TASK_TRANSITIONS
    )
    if status not in transitions.get(item["status"], set()):
        raise e.WorkflowError(
            "当前任务不能这样变更状态，请刷新核对。", "INVALID_TRANSITION"
        )
    patient = e.get(con, "encounter", item["encounter_id"])
    from .agent_state import check_execution
    if item.get("rejected_task_id") and status in {"completed", "cancelled"}:
        if status == "cancelled" or not data.get("note", "").strip():
            raise e.WorkflowError("请记录拒收后的协调结果或去向并完成跟进。", "DISPOSITION_REQUIRED")
    if status in {"in_progress", "completed"}:
        check_execution(con, patient, item)
    if status == "completed" and item["kind"] == "followup":
        from .longitudinal import result_encounter
        patient = result_encounter(con, item, patient)
    if (
        status == "completed"
        and item["kind"] == "review"
        and item.get("result_fact_id")
    ):
        fact = next(
            (f for f in initial_facts(patient) if f["id"] == item["result_fact_id"]),
            None,
        )
        if not fact or not fact["confirmed"]:
            raise e.WorkflowError(
                "请先在患者事实中核实这项结果，再完成复核任务。",
                "RESULT_REVIEW_REQUIRED",
            )
    if status == "completed" and item.get("resource_id"):
        resource = e.get(con, "resource", item["resource_id"])
        if (
            not e.fresh(resource)
            or resource["status"] != "available"
            or resource["quantity"] < 1
        ):
            raise e.WorkflowError(
                "资源已变化，请核实可用情况后再记录执行。", "RESOURCE_UNAVAILABLE"
            )
        if resource["kind"] == "medicine":
            quantity = data.get("quantity")
            if not quantity or quantity > resource["quantity"]:
                raise e.WorkflowError(
                    "请填写实际使用数量，且不能超过当前库存。", "QUANTITY_REQUIRED"
                )
            resource["quantity"] -= quantity
            resource["version"] += 1
            e.put(con, "resource", resource)
            item["quantity_used"] = quantity
    if item["kind"] == "referral":
        if status == "accepted":
            if not data.get("contact") or not data.get("valid_until"):
                raise e.WorkflowError(
                    "接收确认需要联系人与有效截止时间。", "RECEIPT_REQUIRED"
                )
            until = timestamp(data["valid_until"])
            if until <= e.now():
                raise e.WorkflowError(
                    "接收确认已经到期，请重新核实。", "RECEIPT_EXPIRED"
                )
            item.update(
                contact=data["contact"],
                valid_until=until,
                acceptance_revision=patient["revision"],
            )
        if status == "departed":
            if (
                item.get("valid_until", "") <= e.now()
                or item.get("acceptance_revision") != patient["revision"]
            ):
                raise e.WorkflowError(
                    "接收已到期或患者情况已变化，请重新联系确认。", "RECEIPT_EXPIRED"
                )
            if not data.get("transport_confirmed"):
                raise e.WorkflowError(
                    "出发前需医生明确核实转运条件。", "TRANSPORT_REQUIRED"
                )
    if status in {"waiting", "contacted"} and not (
        data.get("due_at") or item.get("due_at")
    ):
        raise e.WorkflowError("等待事项请设置下一次跟进时间。", "DUE_REQUIRED")
    if data.get("due_at"):
        item["due_at"] = timestamp(data["due_at"])
    event = dict(
        id=e.uid("event"),
        from_status=item["status"],
        status=status,
        note=data["note"],
        contact=data.get("contact", ""),
        actor=clinician(con)["name"],
        at=e.now(),
    )
    item["events"].append(event)
    item.update(status=status, version=item["version"] + 1, updated_at=e.now())
    e.put(con, "care_task", item)
    e.audit(con, patient["id"], "task", item["title"] + " · " + status, data["note"])
    if status == "rejected" and item["kind"] == "referral":
        follow_rejection(con, patient, item)
    if status == "completed" and item["kind"] in {"check", "followup"}:
        identifier = "result_" + item["id"]
        item["result_fact_id"] = identifier
        patient["facts"] = initial_facts(patient) + [
            dict(
                id=identifier,
                label=item["title"] + "结果",
                value=data["note"],
                status="known",
                source=data.get("source", "result"),
                confirmed=False,
                observed_at=e.now(),
                version=1,
                scope="encounter",
                source_id=item["id"],
            )
        ]
        save_revision(con, patient)
        from . import dialogue as d

        session = d.latest(con, patient["id"])
        hits = d.scan_red_flags(data["note"])
        if any(
            hit["status"] == "present" and hit.get("severity") != "urgent"
            for hit in hits
        ):
            patient.update(
                urgency="emergency",
                transport="medical_transport",
                dialogue_guard=dict(status="red_flag", reason="new_result"),
            )
            if session:
                session.update(
                    status="red_flag",
                    stop_reason="red_flag",
                    pending_turn=None,
                    red_flags=hits,
                    version=session["version"] + 1,
                    base_revision=patient["revision"],
                )
                e.put(con, "dialogue", session)
        elif patient.get("dialogue_guard", {}).get("status") != "red_flag":
            if any(hit["status"] == "present" for hit in hits):
                patient["urgency"] = "urgent"
            patient["dialogue_guard"] = dict(status="needs_review", reason="new_result")
            if session:
                session.update(
                    base_revision=patient["revision"],
                    version=session["version"] + 1,
                    pending_turn=None,
                    status="needs_review",
                    stop_reason="new_result",
                )
                patient["dialogue_guard"]["session_id"] = session["id"]
                e.put(con, "dialogue", session)
        if session:
            from .consultation import invalidate
            invalidate(session, session.get("stop_reason", "new_result"))
            e.put(con, "dialogue", session)
        e.put(con, "encounter", patient)
        e.put(
            con,
            "revision",
            dict(
                patient,
                id=f"{patient['id']}:{patient['revision']}",
                encounter_id=patient["id"],
            ),
        )
        review = create_task(
            con,
            patient,
            dict(
                kind="review",
                title="复核：" + item["title"],
                owner=item["owner"],
                due_at=e.now(),
                result_fact_id=identifier,
                note="新结果已回报，请核实后更新判断。",
            ),
        )
        item["review_task_id"] = review["id"]
        e.put(con, "care_task", item)
    if status == "completed" and item.get("care_plan_id"):
        plan = e.get(con, "care_plan", item["care_plan_id"])
        if plan["status"] == "active":
            from .longitudinal import record_result
            record_result(con, plan, item, patient)
    return item


def schedule_followup(con, patient, plan):
    if any(
        t.get("care_plan_id") == plan["id"] and t["status"] not in TERMINAL
        for t in e.rows(con, "care_task")
    ):
        return
    return create_task(
        con,
        patient,
        dict(
            kind="followup",
            title="随访：" + plan["goal"],
            owner=plan["owner"],
            due_at=plan["next_at"],
            note=plan["monitoring"],
            care_plan_id=plan["id"],
            schedule_review=plan.get("review_state") == "needs_review",
        ),
    )


def encounter_data(con, patient):
    from .clinical_routing import route, risk_ids, fields_for, suggested_services
    from .agent_state import decorate_task, snapshot
    from .dialogue import latest

    tasks = [decorate_task(con, t) for t in e.rows(con, "care_task")
             if t["encounter_id"] == patient["id"] or
             (t["patient_id"] == patient["patient_id"] and t["kind"] == "followup" and t["status"] not in TERMINAL)]
    return dict(
        agent_state=snapshot(con, patient, latest(con, patient["id"])),
        facts=initial_facts(patient),
        tasks=tasks,
        care_plans=[
            p
            for p in e.rows(con, "care_plan")
            if p["patient_id"] == patient["patient_id"]
        ],
        fact_changes=[
            f for f in e.rows(con, "fact_change") if f["encounter_id"] == patient["id"]
        ],
        mode=patient.get("work_mode", "assisted"),
        status=patient.get("care_status", "active"),
        actor=clinician(con)["name"],
        required_risks=risk_ids(route(patient["text"])),
        suggested_needs=suggested_services(route(patient["text"])),
        fact_templates=fields_for({"routing": route(patient["text"])}),
    )


def bootstrap(con):
    from .agent_state import decorate_task
    tasks = [decorate_task(con, t) for t in e.rows(con, "care_task")]
    profiles = e.rows(con, "patient_profile")
    return dict(
        tasks=tasks,
        profiles=profiles,
        care_plans=e.rows(con, "care_plan"),
        drafts=e.rows(con, "server_draft"),
        clinician=clinician(con),
    )


def question_gaps(session):
    from .consultation import base_gaps
    return base_gaps(session)
