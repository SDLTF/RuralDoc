"""Versioned, read-through clinical state and clinician-owned execution guards.

Model hypotheses never enter the fact store. All writes run inside the caller's
SQLite transaction; old model results cannot grant execution permission.
"""
from __future__ import annotations

from copy import deepcopy
from . import engine as e

VERSION = "agent-state-2026-11-v1"
TERMINAL = {"completed", "cancelled", "rejected"}


def care_context_key(con, patient_id):
    return e.digest([p for p in e.rows(con, "care_plan") if p["patient_id"] == patient_id])


def environment_key(con, mode):
    from .specialty_packs import PACK_VERSION
    from .dialogue_rules import RULE_VERSION
    config = e.settings()
    return e.digest(dict(version=VERSION, mode=mode, model=config["DEEPSEEK_MODEL"],
                         provider=config["DEEPSEEK_BASE_URL"], packs=PACK_VERSION, rules=RULE_VERSION,
                         evidence=e.knowledge(), experiences=e.rows(con, "experience"),
                         external=e.rows(con, "external_evidence")))


def facts(patient):
    from .care import initial_facts
    return initial_facts(patient)


def fact_signature(fact):
    return e.digest({k: fact.get(k) for k in
                     ("id", "value", "status", "confirmed", "source", "observed_at")})


def dependencies(patient, fact_ids=None):
    selected = facts(patient)
    if fact_ids is not None:
        selected = [f for f in selected if f["id"] in fact_ids]
    return dict(
        scope="all" if fact_ids is None else "selected",
        facts={f["id"]: fact_signature(f) for f in selected},
        context=e.digest({k: patient.get(k) for k in
                          ("age", "sex", "pregnancy_status", "urgency", "transport", "needs")}),
        revision=patient["revision"],
    )


def changes(patient, baseline):
    if not baseline:
        return ["旧任务缺少依赖快照，需要重新确认"]
    current = dependencies(patient, None if baseline["scope"] == "all" else baseline["facts"])
    changed = sorted(k for k in set(current["facts"]) | set(baseline["facts"])
                     if current["facts"].get(k) != baseline["facts"].get(k))
    if current["context"] != baseline["context"]:
        changed.append("patient_context")
    return changed


def history(con, patient):
    """History remains attributed to its encounter until a clinician imports it."""
    records = []
    for visit in e.rows(con, "encounter"):
        if visit["patient_id"] != patient["patient_id"] or visit["id"] == patient["id"]:
            continue
        for fact in facts(visit):
            if fact.get("scope") == "history":
                records.append(dict(deepcopy(fact), encounter_id=visit["id"],
                                    encounter_revision=visit["revision"], recorded_at=visit["created_at"]))
    records.sort(key=lambda f: (f.get("observed_at") or f["recorded_at"], f["encounter_id"]), reverse=True)
    groups = {}
    for item in records:
        groups.setdefault(item["id"], []).append(item)
    result = []
    for group in groups.values():
        latest = dict(group[0])
        latest["previous_records"] = group[1:]
        latest["needs_confirmation"] = True
        latest["has_changes"] = len({(f["value"], f["status"]) for f in group}) > 1
        result.append(latest)
    return result


def snapshot(con, patient, session=None):
    current = facts(patient)
    state = dict(schema_version=VERSION, patient_id=patient["patient_id"],
                 encounter_id=patient["id"], revision=patient["revision"],
                 facts=deepcopy(current), history=history(con, patient),
                 conflicts=[f["id"] for f in current if f["status"] == "conflicting"],
                 unverified=[f["id"] for f in current if not f.get("confirmed")],
                 hypotheses=[], gaps=[], phase="intake", dialogue_facts={},
                 risk=deepcopy(patient.get("dialogue_guard", {})))
    if session:
        decision = session.get("decision_state", {})
        state.update(hypotheses=deepcopy(decision.get("hypotheses", [])),
                     gaps=deepcopy(decision.get("gaps", [])), phase=decision.get("phase", "intake"),
                     dialogue_facts=deepcopy(session.get("facts", {})),
                     dialogue_version=session["version"], stop_reason=session.get("stop_reason"))
        state["dialogue_conflicts"] = deepcopy(session.get("fact_conflicts", []))
    plans = [p for p in e.rows(con, "plan") if p["encounter_id"] == patient["id"]]
    if plans:
        plan = max(plans, key=lambda p: p["created_at"])
        state["latest_plan"] = dict(id=plan["id"], revision=plan["revision"],
                                    stale=plan["revision"] != patient["revision"],
                                    review=plan.get("agent_review"))
    state["care_plans"] = [p for p in e.rows(con, "care_plan") if p["patient_id"] == patient["patient_id"]]
    state["signature"] = e.digest({k: state[k] for k in ("facts", "history", "risk")})
    return state


def action_blockers(plan, action):
    ids = action.get("blocked_by")
    if ids is None:  # Conservative compatibility for v0.4 contracts.
        ids = [a["id"] for a in plan.get("actions", []) if a.get("blocking")]
    return [a for a in plan.get("actions", []) if a["id"] in ids and a["status"] != "verified"]


def check_action(plan, action):
    review = plan.get("agent_review", {})
    if review.get("status") in {"blocked", "unavailable"}:
        raise e.WorkflowError("独立复核尚未通过，请处理复核问题或由医生人工接管。", "AGENT_REVIEW_REQUIRED")
    if action_blockers(plan, action) or action.get("unresolved_fact_ids"):
        raise e.WorkflowError("此行动依赖的信息尚未核实，请先处理关联缺口。", "UNRESOLVED_ACTIONS")


def task_issues(con, patient, task):
    if task["status"] in TERMINAL or task["kind"] not in {"check", "treatment"}:
        return []
    issues = changes(patient, task.get("dependency_snapshot"))
    guard = patient.get("dialogue_guard", {}).get("status")
    approval = task.get("approval", {})
    manual_current = (patient.get("work_mode") == "manual" and approval.get("manual")
                      and approval.get("revision") == patient["revision"])
    if guard in {"red_flag", "active", "ready", "needs_review"} and not manual_current:
        issues.append("patient_review_required")
    if patient.get("care_status") == "completed":
        issues.append("encounter_closed")
    if task.get("plan_id") and not approval.get("manual"):
        plan = e.get(con, "plan", task["plan_id"], False)
        if not plan:
            issues.append("plan_missing")
        else:
            action = next((a for a in plan.get("actions", []) if a["id"] == task.get("action_id")), {})
            if action_blockers(plan, action) or action.get("unresolved_fact_ids"):
                issues.append("unresolved_action_dependencies")
            if plan.get("agent_review", {}).get("status") in {"blocked", "unavailable"}:
                issues.append("agent_review_required")
            if plan.get("care_context_key") and (approval.get("care_context_key") or plan["care_context_key"]) != care_context_key(con, patient["patient_id"]):
                issues.append("care_goals_changed")
            from .care import cache_key
            if plan.get("environment_key"):
                if (approval.get("context_key") or plan["environment_key"]) != environment_key(con, plan["medical_mode"]):
                    issues.append("medical_context_changed")
            elif plan.get("cache_key") and plan.get("medical_mode") and plan["rag"]["mode"] != "emergency":
                if plan["cache_key"] != cache_key(con, patient, plan["medical_mode"]):
                    # A clinician may explicitly renew an old task against current facts.
                    if approval.get("context_key") != cache_key(con, patient, plan["medical_mode"]):
                        issues.append("medical_context_changed")
    return list(dict.fromkeys(issues))


def decorate_task(con, task):
    item = deepcopy(task)
    patient = e.get(con, "encounter", item["encounter_id"])
    item["review_reasons"] = task_issues(con, patient, item)
    item["requires_review"] = bool(item["review_reasons"])
    return item


def check_execution(con, patient, task):
    issues = task_issues(con, patient, task)
    if issues:
        raise e.WorkflowError("患者事实或行动条件已变化，请重新核实此任务后记录执行。",
                              "TASK_REVIEW_REQUIRED", details={"reasons": issues})


def approve_task(con, patient, task, note, manual=False):
    from . import care as c, dialogue as d
    if task["status"] in TERMINAL:
        raise e.WorkflowError("已结束任务不能重新确认。", "TASK_CLOSED")
    if patient.get("care_status") == "completed":
        raise e.WorkflowError("请先恢复接诊。", "ENCOUNTER_CLOSED")
    if manual:
        if patient.get("work_mode") != "manual":
            raise e.WorkflowError("人工确认需要先切换人工处置并记录接管原因。", "MANUAL_MODE_REQUIRED")
    else:
        d.workflow_gate(con, patient)
        if task.get("plan_id"):
            plan = e.get(con, "plan", task["plan_id"])
            action = next((a for a in plan.get("actions", []) if a["id"] == task.get("action_id")), {})
            check_action(plan, action)
    old = task.get("dependency_snapshot", {})
    task["dependency_snapshot"] = dependencies(patient, list(old["facts"]) if old.get("scope") == "selected" else None)
    task["fact_revision"] = patient["revision"]
    task["approval"] = dict(revision=patient["revision"], actor=c.clinician(con)["name"],
                            at=e.now(), note=note, manual=manual,
                            care_context_key=care_context_key(con, patient["patient_id"]))
    if task.get("plan_id"):
        plan = e.get(con, "plan", task["plan_id"])
        task["approval"]["context_key"] = (environment_key(con, plan["medical_mode"]) if plan.get("environment_key")
                                             else c.cache_key(con, patient, plan.get("medical_mode", "fixture")))
    task["version"] += 1
    task["events"].append(dict(at=e.now(), status=task["status"], kind="reconfirmation",
                               actor=c.clinician(con)["name"], note=note))
    e.put(con, "care_task", task)
    e.audit(con, patient["id"], "task_review", "重新确认行动条件", note)
    return task


def reconcile_task(con, patient, data):
    """Return an existing active service; repeating completed work is explicit."""
    if not data.get("resource_id"):
        return None
    # Bring pre-task whole-plan execution records into the same repeat guard.
    materialize_executions(con, patient["id"])
    matches = [t for t in e.rows(con, "care_task") if t["encounter_id"] == patient["id"]
               and t.get("resource_id") == data["resource_id"] and t["kind"] == data["kind"]]
    active = [t for t in matches if t["status"] not in TERMINAL]
    if active:
        item = active[0]
        item.setdefault("related_plans", [])
        if data.get("plan_id") not in item["related_plans"]:
            item["related_plans"].append(data.get("plan_id"))
        # Explicit acceptance of a fresh proposal renews the same task, preserving progress.
        item.update(plan_id=data.get("plan_id"), action_id=data.get("action_id"))
        item["dependency_snapshot"] = data.get("dependency_snapshot") or dependencies(patient)
        return approve_task(con, patient, item, data.get("note", "医生确认新方案中的同一行动"))
    completed = [t for t in matches if t["status"] == "completed"]
    if completed and data.get("repeat_of") not in {t["id"] for t in completed}:
        raise e.WorkflowError("已有同项执行记录；如确需重复，请选择原任务并明确确认。", "REPEAT_CONFIRMATION_REQUIRED",
                              details={"task_ids": [t["id"] for t in completed]})
    if data.get("repeat_of") and data["repeat_of"] not in {t["id"] for t in completed}:
        raise e.WorkflowError("重复执行关联的原任务不匹配。", "INVALID_REPEAT", 422)
    return None


def materialize_executions(con, encounter_id=None):
    """Idempotent projection of legacy execution records; never debit stock again."""
    for plan in e.rows(con, "plan"):
        if not plan.get("executed_at") or (encounter_id and plan["encounter_id"] != encounter_id):
            continue
        patient = e.get(con, "encounter", plan["encounter_id"])
        for resource in plan["local"]:
            identifier = "legacy_" + plan["id"] + "_" + resource["id"]
            if e.get(con, "care_task", identifier, False):
                continue
            kind = "treatment" if e.get(con, "resource", resource["id"])["kind"] == "medicine" else "check"
            e.put(con, "care_task", dict(
                id=identifier, encounter_id=patient["id"], patient_id=patient["patient_id"],
                kind=kind, resource_id=resource["id"], title=resource["name"],
                plan_id=plan["id"], origin="legacy_execution", status="completed", version=1,
                created_at=plan["executed_at"], updated_at=plan["executed_at"], due_at=None,
                owner="旧版整体执行记录", note=plan.get("outcome_note", "既有整体执行记录"),
                events=[dict(at=plan["executed_at"], status="completed", kind="legacy_execution",
                             actor="旧版整体执行记录",
                             note="从既有整体执行记录映射；不重新执行或扣减库存。")]))
