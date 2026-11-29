"""Persistent, bounded interview with independent safety gates and grounded facts."""

from __future__ import annotations

import json
import re
import urllib.request
from copy import deepcopy

from . import engine as e
from .clinical_routing import (
    SCOPE_MESSAGE,
    POPULATION_MESSAGE,
    assess_scope,
    course_answered,
    session_scope,
    route,
    fields_for,
    risk_ids,
    suggested_services,
    update_routing,
    population_guard,
    active_messages,
    clinical_text,
)
from .specialty_packs import REGISTRY
from .interview_language import CHEST_PAIN, patient_question, unknown_answer
from .dialogue_rules import (
    EMERGENCY_MESSAGE,
    FIELDS,
    FLAG_IDS,
    MAX_ASKS_PER_FIELD,
    MAX_NO_PROGRESS,
    MAX_ROUNDS,
    RULE_VERSION,
    SCREEN_QUESTION,
    scan_red_flags,
)


def latest(con, encounter_id):
    sessions = [s for s in e.rows(con, "dialogue") if s["encounter_id"] == encounter_id]
    return max(sessions, key=lambda s: s["created_at"]) if sessions else None


def add_message(session, role, text, **extra):
    message = dict(id=e.uid("msg"), role=role, text=text, at=e.now(), **extra)
    session["messages"].append(message)
    return message


def update_patient(con, patient, session, guard, **changes):
    patient.update(changes)
    patient["dialogue_guard"] = dict(
        status=guard, session_id=session["id"], reason=session.get("stop_reason")
    )
    patient["revision"] += 1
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
    session["base_revision"] = patient["revision"]


def build_summary(session):
    lines = [
        "动态问诊摘要（待医生独立复核）",
        "当前主诉：" + session_scope(session)["current_complaint"][:1600],
    ]
    scope_blocked = session.get("scope", {}).get("status") in {
        "unsupported",
        "unconfirmed",
    }
    if scope_blocked:
        lines.append("主诉范围：尚未匹配已覆盖方向；需医生核实与接管。")
        lines.append("触发原话：" + session["scope"]["quote"])
    for key, definition in fields_for(session).items():
        fact = session["facts"].get(key)
        value = fact["quote"] if fact and fact["status"] == "known" else "未知 / 未确认"
        if key in session.get("deferred_fields", {}):
            value += (
                "（患者表示无法回忆：" + session["deferred_fields"][key]["quote"] + "）"
            )
        lines.append(definition["label"] + "：" + value)
    clear = all(
        session["safety"].get(key) == "absent"
        for key in session.get("required_risks", session["safety"])
    )
    lines.append(
        "危险信号排查："
        + (
            "本次填写者逐项报告未见；未替代现场检查。"
            if clear
            else "存在风险或未确认项，需人工核实。"
        )
    )
    lines.append("完整原始对话另行保留，可在病历导出中追溯。")
    return "\n".join(lines)


def finish(con, session, patient, reason, message, hits=()):
    critical = any(
        hit["status"] == "present" and hit.get("severity") != "urgent" for hit in hits
    )
    urgent = any(
        hit["status"] == "present" and hit.get("severity") == "urgent" for hit in hits
    )
    if urgent and not critical:
        reason, message = (
            "clinical_assessment",
            "已停止常规追问：报告的症状需要及时现场评估。请医生核实紧迫程度与检查需求；这里不将其自动判定为急救诊断。",
        )
        if any(re.search(CHEST_PAIN, hit["quote"]) for hit in hits):
            message += " 请向患者核实胸口具体不适位置，并完成胸部不适相关风险评估；患者所说的‘心脏疼’先按症状原话记录。"
    session.update(
        status=(
            "red_flag"
            if critical
            else "ready" if reason in {"information_ready", "decision_ready"} else "needs_review"
        ),
        stop_reason=reason,
        stopped_at=e.now(),
        pending_turn=None,
        current_field=None,
    )
    session["red_flags"].extend(hits)
    for hit in hits:
        if hit["id"] in FLAG_IDS and (
            hit["status"] == "present" or session["safety"].get(hit["id"]) != "present"
        ):
            session["safety"][hit["id"]] = hit["status"]
    add_message(session, "assistant", message, stop_reason=reason)
    session["summary"] = build_summary(session)
    if session.get("decision_state"):
        session["decision_state"].update(phase="handoff", stop_reason=reason)
    changes = (
        {"urgency": "emergency", "transport": "medical_transport"}
        if critical
        else {"urgency": "urgent"} if urgent else {}
    )
    update_patient(con, patient, session, session["status"], **changes)
    e.audit(
        con, patient["id"], "dialogue_stop", "停止动态问诊", reason + " · " + message
    )


def workflow_gate(con, patient):
    if patient.get("care_status") == "completed":
        raise e.WorkflowError(
            "本次接诊已结束，请先恢复接诊或建立复诊。", "ENCOUNTER_CLOSED"
        )
    if patient.get("work_mode") == "manual":
        raise e.WorkflowError(
            "当前为人工处置，可在任务中继续检查、处置和转诊记录。", "MANUAL_MODE"
        )
    guard = patient.get("dialogue_guard", {})
    if guard.get("status") == "red_flag":
        if patient["urgency"] != "emergency":
            raise e.WorkflowError(
                "危险信号已触发，仅允许急救协调，不能降为常规研判。", "RED_FLAG_LOCKED"
            )
        return
    if any(
        not f.get("confirmed")
        and (f.get("source") in {"result", "family"} or f["id"].startswith("result_"))
        for f in patient.get("facts", [])
    ):
        raise e.WorkflowError(
            "新结果或家属反馈尚待核实，请先复核对应患者事实。", "RESULT_REVIEW_REQUIRED"
        )
    # A clinician's review cannot add a missing specialty or its evidence corpus.
    if patient["urgency"] != "emergency":
        if population_guard(patient) or patient.get("population_guard"):
            raise e.WorkflowError(POPULATION_MESSAGE, "SPECIAL_POPULATION_REVIEW")
        if not guard and scan_red_flags(patient["text"]):
            raise e.WorkflowError(
                "主诉含需核实的风险信号，请先动态问诊或由现场医生评估。",
                "RISK_REVIEW_REQUIRED",
            )
        scope = assess_scope(patient["text"])
        session = latest(con, patient["id"])
        if scope["status"] != "supported" or (
            session
            and session["base_revision"] == patient["revision"]
            and session_scope(session)["status"] != "supported"
        ):
            raise e.WorkflowError(SCOPE_MESSAGE, "SPECIALTY_SCOPE_UNSUPPORTED")
    if guard.get("status") in {"active", "ready", "needs_review"}:
        raise e.WorkflowError(
            "动态问诊尚未完成医生复核，请先处理对话与停止原因。",
            "DIALOGUE_REVIEW_REQUIRED",
        )


def start(con, patient, mode):
    previous = latest(con, patient["id"])
    if patient.get("dialogue_guard", {}).get("status") == "red_flag":
        raise e.WorkflowError(
            "本次接诊已触发危险信号，请转现场评估，不再继续常规问诊。",
            "RED_FLAG_LOCKED",
        )
    if (
        previous
        and previous["status"] == "active"
        and previous["base_revision"] == patient["revision"]
        and previous.get("rule_version") == RULE_VERSION
    ):
        return previous
    if previous and previous["status"] == "active":
        previous.update(
            status="needs_review",
            stop_reason="patient_changed",
            pending_turn=None,
            version=previous["version"] + 1,
        )
        from .consultation import invalidate
        invalidate(previous, "patient_changed")
        e.put(con, "dialogue", previous)
    session = dict(
        id=e.uid("dialog"),
        encounter_id=patient["id"],
        mode=mode,
        version=1,
        status="active",
        rounds=0,
        no_progress=0,
        facts={},
        safety={key: "unasked" for key in risk_ids(route(patient["text"]))},
        red_flags=[],
        asked={},
        deferred_fields={},
        messages=[],
        current_field="safety",
        pending_turn=None,
        initial_text=patient["text"],
        scope=assess_scope(patient["text"]),
        routing=route(patient["text"]),
        routing_history=[],
        retired_facts=[],
        stop_reason=None,
        summary=None,
        rule_version=RULE_VERSION,
        created_at=e.now(),
        expires_at=e.deadline(30),
    )
    from .agent_state import history
    session["history_context"] = history(con, patient)
    session["care_context"] = [p for p in e.rows(con, "care_plan") if p["patient_id"] == patient["patient_id"]]
    add_message(session, "user", patient["text"], initial=True)
    session["fields"] = fields_for(session)
    restore_unknowns(session, previous, patient)
    for fact in patient.get("facts", []):
        if (
            fact["id"] in session["fields"]
            and fact.get("confirmed")
            and fact["status"] in {"known", "absent"}
        ):
            message = add_message(
                session, "user", fact["value"], clinician_correction=True
            )
            session["facts"][fact["id"]] = dict(
                status="known", quote=fact["value"], message_id=message["id"], clinician_confirmed=True
            )
    session["required_risks"] = risk_ids(session["routing"])
    session["suggested_needs"] = suggested_services(session["routing"])
    session["population_guard"] = population_guard(patient)
    hits = scan_red_flags(patient["text"])
    if patient["urgency"] == "emergency" and not any(
        h["status"] == "present" for h in hits
    ):
        hits.append(
            dict(
                id="clinician_priority",
                status="present",
                quote="医生已选择急救协调",
                origin="clinician_priority",
            )
        )
    if any(h["status"] == "present" for h in hits):
        finish(con, session, patient, "red_flag", EMERGENCY_MESSAGE, hits)
    elif hits:
        finish(
            con,
            session,
            patient,
            "risk_uncertain",
            "危险信号的时态、对象或是否存在尚不明确，请现场医生核实后接管。",
            hits,
        )
    elif session["population_guard"]:
        patient["population_guard"] = session["population_guard"]
        finish(con, session, patient, "special_population", POPULATION_MESSAGE)
    else:
        update_patient(con, patient, session, "active")
        add_message(session, "assistant", SCREEN_QUESTION, field="safety")
    e.put(con, "dialogue", session)
    e.audit(
        con,
        patient["id"],
        "dialogue_start",
        "建立动态问诊",
        "DeepSeek 非思考" if mode == "live" else "本地规则回放",
    )
    return session


def submit(con, session, patient, text, safety):
    hits = scan_red_flags(text)
    hits += [
        dict(
            id=key, status=value, quote="填写者本轮明确选择：" + value, origin="screen"
        )
        for key, value in safety.items()
        if value in {"present", "unknown"}
    ]
    if hits:
        session = latest(con, patient["id"]) or session
    if session["status"] == "red_flag" and hits:
        return session
    if session["status"] != "active" and not hits:
        raise e.WorkflowError(
            "对话已停止，请查看停止原因或由医生接管。", "DIALOGUE_STOPPED"
        )
    if session["base_revision"] != patient["revision"] and not hits:
        raise e.WorkflowError(
            "患者资料已修改，请基于当前病历重新开始问诊。", "STALE_DIALOGUE"
        )
    # Scan before awaiting the model; a new red flag can cancel a pending turn.
    if session["pending_turn"] and not hits:
        raise e.WorkflowError(
            "上一轮仍在处理，请等待回答；危险信号按钮始终可用。", "DIALOGUE_BUSY"
        )
    session["version"] += 1
    session["rounds"] += 1
    question = session["current_field"]
    message = add_message(session, "user", text, answers_field=question, safety=safety)
    changed = update_routing(session, text, message["id"])
    answered_unknown = (
        not changed and question in fields_for(session) and unknown_answer(text)
    )
    if answered_unknown:
        fact = dict(status="unknown", quote=text, message_id=message["id"])
        session["facts"][question] = fact
        session.setdefault("deferred_fields", {})[question] = dict(fact)
    session["safety"].update(
        {key: value for key, value in safety.items() if key in session["safety"]}
    )
    population = population_guard(patient, text)
    if changed:
        session.pop("decision_state", None)
        e.audit(
            con,
            patient["id"],
            "dialogue_route",
            "更新问诊方向",
            "、".join(
                REGISTRY[key]["name"] for key in session["routing"]["specialties"]
            )
            or "通用主诉澄清",
        )
    if any(h["status"] == "present" for h in hits):
        finish(con, session, patient, "red_flag", EMERGENCY_MESSAGE, hits)
    elif hits:
        finish(
            con,
            session,
            patient,
            "risk_uncertain",
            "已停止自动问诊：危险信号尚不能明确排除，请医生现场核实。",
            hits,
        )
    elif population:
        session["population_guard"] = population
        patient["population_guard"] = population
        finish(con, session, patient, "special_population", POPULATION_MESSAGE)
    elif re.search(
        r"不想(?:再)?(?:聊|回答)|不聊了|停止(?:对话|问诊|聊天)|结束(?:对话|问诊|聊天)|不问了|^(?:停止|结束|暂停|stop)[。.!！\s]*$",
        text,
        re.I,
    ):
        finish(
            con,
            session,
            patient,
            "user_stop",
            "已按要求结束自动问诊，记录已保留，等待医生接管。",
        )
    elif session["expires_at"] <= e.now():
        finish(
            con,
            session,
            patient,
            "session_expired",
            "会话已超过 30 分钟，请医生重新核实患者状态。",
        )
    elif any(
        session["safety"].get(key) != "absent" for key in session["required_risks"]
    ):
        session["screen_attempts"] = (
            1 if changed else session.get("screen_attempts", 0) + 1
        )
        if session["screen_attempts"] >= MAX_NO_PROGRESS:
            finish(
                con,
                session,
                patient,
                "risk_uncertain",
                "危险信号排查仍未完成，已停止自动问诊，请医生核实。",
            )
        else:
            session["current_field"] = "safety"
            add_message(session, "assistant", SCREEN_QUESTION, field="safety")
    else:
        turn = dict(
            id=e.uid("turn"),
            dialogue_id=session["id"],
            encounter_id=patient["id"],
            state="queued",
            version=session["version"],
            patient_revision=patient["revision"],
            message_id=message["id"],
            created_at=e.now(),
            answered_unknown=answered_unknown,
        )
        session["pending_turn"] = turn["id"]
        e.put(con, "dialogue_turn", turn)
    e.put(con, "dialogue", session)
    return session


def manual_stop(con, session, patient, reason, flag_id, note):
    if reason == "red_flag":
        session = latest(con, patient["id"]) or session
    if session["status"] == "red_flag":
        return session
    if reason != "red_flag" and session["status"] != "active":
        raise e.WorkflowError("对话已经停止。", "DIALOGUE_STOPPED")
    session["version"] += 1
    add_message(session, "user", note, event="manual_stop")
    hits = (
        [dict(id=flag_id, status="present", quote=note, origin="manual_button")]
        if reason == "red_flag"
        else []
    )
    finish(
        con,
        session,
        patient,
        reason,
        (
            EMERGENCY_MESSAGE
            if hits
            else "医生已接管，自动问诊停止。请复核已收集信息与未知项。"
        ),
        hits,
    )
    e.put(con, "dialogue", session)
    return session


def valid_model_result(raw, session):
    if not isinstance(raw, dict) or not isinstance(raw.get("facts"), dict):
        raise ValueError("facts must be an object")
    messages = {m["id"]: m["text"] for m in active_messages(session)}
    fields = fields_for(session)
    facts = {}
    for key, item in raw["facts"].items():
        if key not in fields or not isinstance(item, dict):
            raise ValueError("unknown field")
        status, quote, source = (
            item.get("status"),
            item.get("quote"),
            item.get("message_id"),
        )
        if (
            status not in {"known", "unknown"}
            or not isinstance(quote, str)
            or not quote
            or len(quote) > 350
        ):
            raise ValueError("invalid fact")
        if (
            not isinstance(source, str)
            or source not in messages
            or quote not in messages[source]
        ):
            raise ValueError("fact has no verbatim user evidence")
        if unknown_answer(quote):
            status = "unknown"
        if key == "course" and not course_answered(quote):
            status = "unknown"
        facts[key] = dict(status=status, quote=quote, message_id=source)
    risks = raw.get("red_flags", [])
    if not isinstance(risks, list):
        raise ValueError("invalid red flags")
    validated_risks = []
    for item in risks:
        if not isinstance(item, dict) or item.get("id") not in FLAG_IDS:
            raise ValueError("unknown red flag")
        quote, source = item.get("quote"), item.get("message_id")
        if (
            not isinstance(quote, str)
            or not quote
            or not isinstance(source, str)
            or source not in messages
            or quote not in messages[source]
        ):
            raise ValueError("red flag has no evidence")
        # Model-only signals require review; deterministic/explicit signals already stopped immediately.
        validated_risks.append(
            dict(
                id=item["id"],
                quote=quote[:350],
                status="unknown",
                origin="model_suspected",
            )
        )
    next_field = raw.get("next_field")
    if next_field is not None and next_field not in fields:
        raise ValueError("unknown next field")
    question = raw.get("question")
    if question is not None:
        if not isinstance(question, str) or not 1 <= len(question) <= 300:
            raise ValueError("invalid question")
        if "dermatology" not in session_scope(session)["specialties"] and re.search(
            r"皮损|皮疹|瘙痒|脱屑", question
        ):
            raise ValueError("question does not match current chief complaint")
    return dict(
        facts=facts, red_flags=validated_risks, next_field=next_field, question=question
    )


def analyze(session, patient):
    from .care import question_gaps

    fields = fields_for(session)
    if session["mode"] == "fixture":
        patterns = {
            "course": r"周|天|月|年|开始|加重|扩大",
            "skin": r"红斑|皮疹|丘疹|脱屑|小腿|指缝|腕|屈侧",
            "symptoms": r"瘙痒|疼|发热|夜间|渗液",
            "medications": r"药|过敏|外用",
            "contacts": r"同住|家人|接触|洗护|宠物",
            "history": r"既往|慢性病|怀孕|妊娠|免疫|以前",
        }
        facts = {}
        patterns.update({key: r"(?!)" for key in fields if key not in patterns})
        patterns = {key: value for key, value in patterns.items() if key in fields}
        for message in active_messages(session):
            if message["role"] != "user":
                continue
            for key, pattern in patterns.items():
                if (
                    message.get("answers_field") in fields
                    and message["answers_field"] != key
                ):
                    continue
                if (
                    re.search(pattern, message["text"])
                    or message.get("answers_field") == key
                ):
                    facts[key] = dict(
                        status=(
                            "unknown" if unknown_answer(message["text"]) else "known"
                        ),
                        quote=message["text"][:350],
                        message_id=message["id"],
                    )
        return dict(
            valid_model_result(
                dict(facts=facts, red_flags=[], next_field=None), session
            ),
            model="本地规则回放",
            thinking=False,
        )
    config = e.settings()
    if not config["DEEPSEEK_API_KEY"]:
        raise e.WorkflowError(
            "DeepSeek 尚未配置，已保留回答并转医生接管。", "MODEL_NOT_CONFIGURED", 503
        )
    instructions = """你是基层多科室动态问诊的信息整理模块，使用非思考模式。不得诊断、开药、推荐去向或自行宣布对话结束。
从 user_messages 中提取已明确的信息；每个 facts 值必须使用患者原话的连续子串 quote（1-350字符）及真实 message_id。
本轮 fields 定义允许的信息类别及问题，必须按当前主诉和相关科室提取；不要默认皮肤科。known 要求该字段关键内容已得到回答；仍缺关键内容时为 unknown。course 为起病与进展，features_* 为相应方向表现，medications 为用药与过敏，history 为既往史及特殊人群。不得把症状本身当作病程。
患者否认皮损、纠正主诉、指出问题不相关，不等于已回答病程；例如“没有皮损”不能标为 course=known。
已知信息可来自多轮；不要把助手问题、检索候选或资料当成患者事实。未提及的字段不输出。仅回答不知道时 status=unknown。患者修正主诉后只能使用本次提供的有效消息。
根据已有信息选择最值得补问的一个缺失字段 next_field；不得重复选已经 known 的字段，也不得追问 deferred_fields 中患者已表示不知道或记不清的项目。有新原话时可更新该项目；已有摘要和旧描述不能用来填补未知。没有可补问项时填 null。
decision_gaps 提供缺失事实与下一步行动条件的关联，优先补充能改变现场评估、检查或处置选择的信息；已有医生确认事实时不再重复追问。
可提供 question，用当前 fields 中对应问题为依据，每轮只问一个简短、患者能直接回答的问题，优先询问最近一次发作时的具体经历。患者可以回答不知道。检索线索只帮助选择问题，不能作为诊断或引导患者承认症状。
只问患者观察到的事实，例如‘最近一次不舒服开始时，你正在做什么？’；不要让患者判断医学因果、诱因、相关性，不问‘与熬夜、活动、饮食有什么关系’。根据回答再单独询问当时休息后的变化，不要求患者现在运动或诱发症状来验证。熬夜与疼痛分别记录，不据此推定因果。
‘心脏疼’是患者的位置描述，具体部位应澄清为胸口哪里不适，不把它当作心源性诊断。不要重复询问已经明确的起病时间、持续时间等信息。
red_flags 仅列当前患者可能出现的危险信号；否认、假设、问题和他人既往症状不能作为阳性证据。每项仍须提供原话及 message_id。
只输出JSON：{"facts":{"course":{"status":"known","quote":"患者原话","message_id":"msg_..."}},"next_field":"course","question":"与当前主诉相关的问题","red_flags":[]}。"""
    payload = dict(
        model=config["DEEPSEEK_MODEL"],
        thinking={"type": "disabled"},
        temperature=0.1,
        max_tokens=1500,
        response_format={"type": "json_object"},
        messages=[
            dict(role="system", content=instructions),
            dict(
                role="user",
                content=json.dumps(
                    dict(
                        patient=dict(age=patient["age"], sex=patient["sex"]),
                        fields=fields,
                        decision_gaps=question_gaps(session),
                        routing=session_scope(session),
                        retrieval_preview=session.get("retrieval_preview", {}),
                        historical_context=session.get("history_context", []),
                        allowed_red_flags=sorted(FLAG_IDS),
                        known_facts={
                            k: v
                            for k, v in session["facts"].items()
                            if k not in session.get("deferred_fields", {})
                        },
                        deferred_fields={
                            k: v["quote"]
                            for k, v in session.get("deferred_fields", {}).items()
                        },
                        user_messages=active_messages(session),
                        last_question_field=session["current_field"],
                    ),
                    ensure_ascii=False,
                ),
            ),
        ],
    )
    for attempt in range(2):
        request = urllib.request.Request(
            config["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode(),
            headers={
                "Authorization": "Bearer " + config["DEEPSEEK_API_KEY"],
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                raw = json.load(response)
            choice = raw["choices"][0]
            message = choice["message"]
            if message.get("reasoning_content"):
                raise e.WorkflowError(
                    "模型返回了思考内容，已停止自动问诊。",
                    "THINKING_MODE_MISMATCH",
                    502,
                )
            if choice.get("finish_reason") == "length":
                raise ValueError("response truncated")
            result = valid_model_result(json.loads(message["content"]), session)
            return dict(
                result,
                model=raw.get("model", config["DEEPSEEK_MODEL"]),
                thinking=False,
                provider_request_id=raw.get("id"),
                usage=raw.get("usage", {}),
                repair_count=attempt,
            )
        except e.WorkflowError:
            raise
        except (ValueError, KeyError, TypeError, IndexError):
            if attempt == 1:
                raise e.WorkflowError(
                    "模型整理的内容未通过原话引用校验，已停止自动问诊。",
                    "DIALOGUE_INVALID_OUTPUT",
                    502,
                ) from None
            payload["messages"].append(
                dict(
                    role="user",
                    content="请重新输出完整 JSON；quote 必须逐字复制某条用户消息的连续子串，message_id 必须存在，不能拼接原话或编造信息。",
                )
            )
        except Exception:
            raise e.WorkflowError(
                "模型连接暂不可用，回答已保存，请医生接管。",
                "DIALOGUE_MODEL_UNAVAILABLE",
                503,
            ) from None


def restore_unknowns(session, previous, patient):
    """同一次接诊重开时保留明确的未知回答，不继承旧的风险排除结论。"""
    sources = []
    state = patient.get("clinical_state") or {}
    if (
        patient["text"].startswith("动态问诊摘要（")
        and state.get("routing", {}).get("current_complaint")
        == session["routing"]["current_complaint"]
    ):
        sources.append((state, state.get("dialogue_id")))
    if (
        previous
        and previous["initial_text"] == patient["text"]
        and session_scope(previous)["current_complaint"]
        == session["routing"]["current_complaint"]
    ):
        sources.append((previous, previous["id"]))
    for source, dialogue_id in sources:
        for key, fact in source.get("facts", {}).items():
            if fact.get("status") == "known":
                session["facts"].pop(key, None)
                session["deferred_fields"].pop(key, None)
                continue
            if key not in session["fields"] or fact.get("status") != "unknown":
                continue
            if not unknown_answer(fact.get("quote", "")) and key not in source.get(
                "deferred_fields", {}
            ):
                continue
            carried = dict(fact, source_dialogue_id=dialogue_id)
            session["facts"][key] = carried
            session["deferred_fields"][key] = dict(carried)


def merge_facts(session, incoming):
    """模型不能把无法回忆的回答或更早的摘要改写成已知事实。"""
    messages = {m["id"]: (i, m) for i, m in enumerate(active_messages(session))}
    deferred = session.setdefault("deferred_fields", {})
    for key, fact in incoming.items():
        old = session["facts"].get(key, {})
        if old.get("clinician_confirmed") and (fact["quote"] != old["quote"] or fact["status"] != old["status"]):
            conflict = dict(field=key, confirmed=old, proposed=fact)
            if conflict not in session.setdefault("fact_conflicts", []):
                session["fact_conflicts"].append(conflict)
            continue
        if old.get("clinician_confirmed"):
            fact = dict(fact, clinician_confirmed=True)
        held = deferred.get(key)
        if held:
            index, message = messages.get(fact.get("message_id"), (-1, {}))
            old_index = messages.get(held.get("message_id"), (-1, {}))[0]
            if (
                index <= old_index
                or message.get("initial")
                or message.get("answers_field") == "safety"
                or fact["status"] != "known"
                or unknown_answer(fact["quote"])
            ):
                continue
            deferred.pop(key)
        session["facts"][key] = fact


def choose_question(session, proposed):
    from .care import question_gaps

    missing = [
        key
        for key in [gap["field"] for gap in question_gaps(session)]
        if session["facts"].get(key, {}).get("status") != "known"
        and key not in session.get("deferred_fields", {})
        and session["asked"].get(key, 0) < MAX_ASKS_PER_FIELD
    ]
    # Risk screening is upstream. Ask the highest-priority unresolved action gap.
    if session.get("decision_state"):
        from .consultation import next_gap
        gap = next_gap(session)
        return gap["field"] if gap else None
    return proposed if proposed in missing else (missing[0] if missing else None)


def run_turn(identifier):
    with e.db(True) as con:
        turn = e.get(con, "dialogue_turn", identifier, False)
        if not turn or turn["state"] != "queued":
            return
        session = e.get(con, "dialogue", turn["dialogue_id"])
        patient = e.get(con, "encounter", turn["encounter_id"])
        if session["pending_turn"] != identifier or session["status"] != "active":
            turn["state"] = "superseded"
            e.put(con, "dialogue_turn", turn)
            return
        turn["state"] = "running"
        e.put(con, "dialogue_turn", turn)
    try:
        query_patient = dict(patient, text=clinical_text(session), clinical_state=None)
        query_patient.pop("facts", None)
        retrieval = e.retrieve(query_patient, [])
        preview = dict(
            candidates=[
                dict(code=code, name=e.LABELS[code])
                for code in retrieval["allowed_codes"][:5]
            ],
            evidence=[
                dict(
                    id=item["id"],
                    codes=item["codes"],
                    summary=item["judgment"],
                    source_url=item.get("source_url", ""),
                )
                for item in retrieval["evidence"][:6]
            ],
        )
        session["retrieval_preview"] = preview
        with e.MODEL_SLOTS:
            result = analyze(session, patient)
            working = deepcopy(session)
            merge_facts(working, result["facts"])
            working["extraction_suggestion"] = result.get("next_field")
            from .consultation import plan_turn
            result["decision"] = plan_turn(working, patient, retrieval)
        failure = None
    except Exception as error:
        result = None
        failure = (
            error.message
            if isinstance(error, e.WorkflowError)
            else "自动问诊未能完成，请医生接管已保存的记录。"
        )
    with e.db(True) as con:
        turn = e.get(con, "dialogue_turn", identifier, False)
        if not turn:
            return
        session = e.get(con, "dialogue", turn["dialogue_id"])
        patient = e.get(con, "encounter", turn["encounter_id"])
        if (
            session["pending_turn"] != identifier
            or session["status"] != "active"
            or session["version"] != turn["version"]
            or patient.get("dialogue_guard", {}).get("session_id") != session["id"]
        ):
            turn["state"] = "superseded"
            e.put(con, "dialogue_turn", turn)
            return
        session["pending_turn"] = None
        session["version"] += 1
        if patient["revision"] != turn["patient_revision"]:
            finish(
                con,
                session,
                patient,
                "patient_changed",
                "问诊期间病历已修改，请医生复核后重新开始。",
            )
        elif session["expires_at"] <= e.now():
            finish(
                con,
                session,
                patient,
                "session_expired",
                "会话已超过 30 分钟，请医生重新核实患者状态。",
            )
        elif failure:
            session["model_error"] = failure
            finish(con, session, patient, "model_error", failure)
        else:
            session["retrieval_preview"] = preview
            fields = fields_for(session)
            before = {
                key
                for key, value in session["facts"].items()
                if value["status"] == "known"
            }
            merge_facts(session, result["facts"])
            from .consultation import apply_plan, stop_reason as decision_stop, next_gap
            apply_plan(session, patient, result["decision"])
            after = {
                key
                for key, value in session["facts"].items()
                if value["status"] == "known"
            }
            session["no_progress"] = (
                0
                if after - before or turn.get("answered_unknown")
                else session["no_progress"] + 1
            )
            session["model_meta"] = {
                key: result[key]
                for key in (
                    "model",
                    "thinking",
                    "provider_request_id",
                    "usage",
                    "repair_count",
                )
                if key in result
            }
            field = choose_question(session, result["next_field"])
            selected_gap = next_gap(session) or {}
            planned_stop = decision_stop(session)
            if result["red_flags"]:
                finish(
                    con,
                    session,
                    patient,
                    "risk_uncertain",
                    "模型发现疑似危险信号，自动问诊停止，请医生核实原话与现场情况。",
                    result["red_flags"],
                )
            elif planned_stop:
                messages = {
                    "fact_conflict": "新回答与已有确认记录存在冲突，原记录已保留，请医生核实。",
                    "objective_required": "剩余缺口需要历史记录、现场核实或检查结果，已停止重复询问。",
                    "decision_ready": "当前信息已可供医生处理下一步决策；其余未知项列入交接。",
                }
                finish(con, session, patient, planned_stop, messages[planned_stop])
            elif set(fields).issubset(after):
                finish(
                    con,
                    session,
                    patient,
                    "information_ready",
                    "当前问诊信息已可供复核，停止继续追问。这不代表已经确诊；请医生复核摘要、风险与检查需求后再研判。",
                )
            elif set(fields).issubset(after | set(session.get("deferred_fields", {}))):
                finish(
                    con,
                    session,
                    patient,
                    "unknowns_preserved",
                    "已保留能够提供的信息，以及患者不知道或记不清的项目。停止重复追问，请医生复核未知项与检查需求。",
                )
            elif session["rounds"] >= MAX_ROUNDS:
                finish(
                    con,
                    session,
                    patient,
                    "round_limit",
                    "已达到 8 轮回答上限，仍有未知项，请医生接管。",
                )
            elif session["no_progress"] >= MAX_NO_PROGRESS or not field:
                finish(
                    con,
                    session,
                    patient,
                    "no_progress",
                    "连续追问未能补齐新信息，已停止重复提问，请医生接管。",
                )
            else:
                session["current_field"] = field
                session["asked"][field] = session["asked"].get(field, 0) + 1
                add_message(
                    session,
                    "assistant",
                    (
                        (
                            "记不清的部分已保留为未知。"
                            if turn.get("answered_unknown")
                            else ""
                        )
                        + patient_question(
                            (
                                selected_gap.get("question")
                            ),
                            fields[field]["question"],
                        )
                    ),
                    field=field,
                    gap_id="gap-" + field,
                    purpose=selected_gap.get("reason", ""),
                )
        turn.update(state="failed" if failure else "ready", finished_at=e.now())
        e.put(con, "dialogue_turn", turn)
        e.put(con, "dialogue", session)


def review(con, session, patient, note, risk_review, confirmed_needs=None):
    if session.get("fact_conflicts"):
        raise e.WorkflowError("请在患者事实中逐项核实冲突，再完成接诊复核。", "FACT_CONFLICT_REVIEW_REQUIRED")
    if session["status"] not in {"ready", "needs_review"}:
        raise e.WorkflowError(
            "当前对话不支持常规复核；危险信号需现场评估。", "DIALOGUE_REVIEW_BLOCKED"
        )
    if session["base_revision"] != patient["revision"]:
        raise e.WorkflowError(
            "患者已有新版本，请重新核实后开启新问诊。", "STALE_DIALOGUE"
        )
    if session.get("retired_facts") and confirmed_needs is None:
        # Old service selections belonged to the corrected presentation.
        # An omitted confirmation must not silently carry those into a new plan.
        confirmed_needs = []
    if any(value == "present" for value in risk_review.values()):
        session["version"] += 1
        hits = [
            dict(
                id=key,
                status="present",
                quote=note or "医生复核发现危险信号",
                origin="clinician_review",
            )
            for key, value in risk_review.items()
            if value == "present"
        ]
        finish(con, session, patient, "red_flag", EMERGENCY_MESSAGE, hits)
        e.put(con, "dialogue", session)
        return session
    if session["status"] == "needs_review":
        if (
            len(note.strip()) < 5
            or not set(session.get("required_risks", session["safety"])).issubset(
                risk_review
            )
            or any(value != "absent" for value in risk_review.values())
        ):
            raise e.WorkflowError(
                "人工接管需医生填写评估记录，并逐项重新核实危险信号。",
                "CLINICIAN_REVIEW_REQUIRED",
            )
        session["safety"] = risk_review
    session.update(
        status="reviewed",
        version=session["version"] + 1,
        clinician_note=note,
        reviewed_at=e.now(),
    )
    session["summary"] = build_summary(session).replace(
        "待医生独立复核", "演示医生已复核"
    )
    update_patient(
        con,
        patient,
        session,
        "reviewed",
        text=session["summary"] + ("\n医生复核记录：" + note if note else ""),
        clinical_state=dict(
            routing=session_scope(session),
            facts=session["facts"],
            deferred_fields=session.get("deferred_fields", {}),
            dialogue_id=session["id"],
            text=clinical_text(session),
            revision=patient["revision"] + 1,
        ),
        **({"needs": confirmed_needs} if confirmed_needs is not None else {}),
    )
    from .care import sync_review

    sync_review(con, patient, session, note)
    e.put(con, "dialogue", session)
    e.audit(
        con,
        patient["id"],
        "dialogue_review",
        "复核问诊摘要并写入病历",
        "原始对话保留，病历更新至 v" + str(patient["revision"]),
    )
    return session


def recover_interrupted(con):
    for turn in e.rows(con, "dialogue_turn"):
        if turn["state"] not in {"queued", "running"}:
            continue
        turn["state"] = "failed"
        e.put(con, "dialogue_turn", turn)
        session = e.get(con, "dialogue", turn["dialogue_id"], False)
        if (
            session
            and session["pending_turn"] == turn["id"]
            and session["status"] == "active"
        ):
            patient = e.get(con, "encounter", session["encounter_id"])
            session["version"] += 1
            finish(
                con,
                session,
                patient,
                "model_error",
                "服务重启中断了本轮问诊，回答已保留，请医生接管。",
            )
            e.put(con, "dialogue", session)
