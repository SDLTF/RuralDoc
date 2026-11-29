"""Evidence-gap planning between grounded extraction and patient-facing language."""
from __future__ import annotations

import json
import urllib.request
from . import engine as e
from .clinical_routing import fields_for

VERSION = "consultation-2026-11-v1"


def phase(session):
    if session.get("status") != "active":
        return "handoff"
    known = {k for k, v in session["facts"].items() if v["status"] == "known"}
    observed = "symptoms" in known or any(k.startswith("features_") or k == "skin" for k in known)
    return "focused" if "course" in known and observed else "intake"


def base_gaps(session):
    """Rules define the permitted question space; models rank within that space."""
    decision = session.get("decision_state", {})
    enriched = {g["field"]: g for g in decision.get("gaps", [])}
    result = []
    for key, field in fields_for(session).items():
        if session["facts"].get(key, {}).get("status") == "known":
            continue
        context = enriched.get(key, {})
        category = context.get("kind", "general")
        priority = {"action": 1, "differential": 2, "general": 3}[category]
        if key in {"complaint", "course"}:
            priority = 0
        deferred = key in session.get("deferred_fields", {})
        result.append(dict(
            id="gap-" + key, field=key, label=field["label"], kind=category,
            priority=priority, reason=context.get("reason", "补充" + field["label"] + "，供医生判断下一步"),
            question=context.get("question", field["question"]),
            affected_candidates=context.get("affected_candidates", []),
            action_ids=context.get("action_ids", []), evidence_ids=context.get("evidence_ids", []),
            acquisition="clinician_review" if deferred else context.get("acquisition", "patient"),
            deferred=deferred, status="deferred" if deferred else "open",
            fallback="保留未知；查看历史记录、现场核实或等待检查结果",
        ))
    return sorted(result, key=lambda g: (g["deferred"], g["priority"], list(fields_for(session)).index(g["field"])))


def rule_plan(session, retrieval):
    hypotheses = [dict(code=code, name=e.LABELS[code],
                       supporting_fact_ids=[], opposing_fact_ids=[],
                       evidence_ids=[x["id"] for x in retrieval["evidence"] if code in x["codes"]],
                       rationale="本地检索候选；演示模式未判断患者事实的支持或反对关系。", origin="retrieval")
                  for code in retrieval["allowed_codes"][:5]]
    return dict(hypotheses=hypotheses, gaps=base_gaps(session),
                stop_suggestion="continue", mode="fixture", preferred_field=session.get("extraction_suggestion"))


def validate(raw, session, retrieval):
    if not isinstance(raw, dict) or set(raw) - {"hypotheses", "gaps", "stop_suggestion"}:
        raise ValueError("unexpected decision fields")
    hypotheses, gaps = raw.get("hypotheses"), raw.get("gaps")
    if not isinstance(hypotheses, list) or len(hypotheses) > 5 or not isinstance(gaps, list) or len(gaps) > 12:
        raise ValueError("bounded hypotheses and gaps required")
    evidence = {x["id"]: x for x in retrieval["evidence"]}
    known = {k for k, v in session["facts"].items() if v["status"] == "known"}
    def refs(value, allowed):
        if not isinstance(value, list) or any(not isinstance(x, str) or x not in allowed for x in value):
            raise ValueError("unknown reference")
        return list(dict.fromkeys(value))
    codes = set()
    for item in hypotheses:
        if not isinstance(item, dict) or item.get("code") not in retrieval["allowed_codes"] or item["code"] in codes:
            raise ValueError("unsupported or duplicate candidate")
        codes.add(item["code"])
        for key in ("supporting_fact_ids", "opposing_fact_ids"):
            item[key] = refs(item.get(key), known)
        item["evidence_ids"] = refs(item.get("evidence_ids"), evidence)
        if not item["evidence_ids"] or any(item["code"] not in evidence[x]["codes"] for x in item["evidence_ids"]):
            raise ValueError("candidate citation mismatch")
        if not isinstance(item.get("rationale"), str) or not 1 <= len(item["rationale"]) <= 700:
            raise ValueError("missing explanation")
        item.update(name=e.LABELS[item["code"]], origin="model")
    fields = fields_for(session)
    seen = set()
    for gap in gaps:
        if not isinstance(gap, dict) or gap.get("field") not in fields or gap["field"] in seen or gap["field"] in known:
            raise ValueError("gap must reference one unresolved permitted field")
        seen.add(gap["field"])
        if gap.get("kind") not in {"general", "action", "differential"} or gap.get("acquisition") not in {"patient", "record", "measurement", "clinician_review"}:
            raise ValueError("invalid gap kind/acquisition")
        for key in ("reason", "question"):
            if not isinstance(gap.get(key), str) or not 1 <= len(gap[key]) <= 300:
                raise ValueError("gap needs reason and atomic question")
        gap["affected_candidates"] = refs(gap.get("affected_candidates", []), codes)
        gap["action_ids"] = refs(gap.get("action_ids", []), {r["id"] for r in e.RESOURCES})
        gap["evidence_ids"] = refs(gap.get("evidence_ids", []), evidence)
        if gap["kind"] == "action" and not gap["action_ids"]:
            raise ValueError("action gap must identify action")
        if gap["kind"] == "differential" and not gap["affected_candidates"]:
            raise ValueError("differential gap must identify candidate")
    if raw.get("stop_suggestion") not in {"continue", "review", "objective", "conflict"}:
        raise ValueError("invalid stop suggestion")
    return raw


def plan_turn(session, patient, retrieval):
    if session["mode"] == "fixture":
        return rule_plan(session, retrieval)
    config = e.settings()
    instructions = """你是问诊中的证据缺口规划模块。输入事实仅用于当前版本，不能新增患者事实。
先广泛了解主诉和病程，再用候选差异指导追问。不得输出概率、处方或已执行行动。
hypotheses最多5个，每项包含code、supporting_fact_ids、opposing_fact_ids、evidence_ids、rationale。
code及引用必须来自allowed_codes与evidence；引用的证据必须支持对应编码。事实引用只能来自facts中known字段。
gaps仅针对fields中未known的字段，每项field、kind(general/action/differential)、reason、question、acquisition(patient/record/measurement/clinician_review)、affected_candidates、action_ids、evidence_ids。
question只问一个患者观察到的事实，不诱导症状或让患者判断医学因果。已经回答的内容不要重问；deferred项目改为查看记录或医生核实。
action_ids只能来自allowed_actions。action缺口必须说明影响的行动，differential必须关联候选。
stop_suggestion为continue/review/objective/conflict。review表示可供医生判断，objective表示必须取得客观信息，不能用自信程度代替缺失资料。
只返回包含hypotheses、gaps、stop_suggestion的JSON对象。"""
    payload = dict(model=config["DEEPSEEK_MODEL"], thinking={"type": "disabled"}, temperature=0.1,
                   max_tokens=2400, response_format={"type": "json_object"}, messages=[
                       dict(role="system", content=instructions), dict(role="user", content=json.dumps(dict(
                           age=patient["age"], sex=patient["sex"], phase=phase(session),
                           facts=session["facts"], fields=fields_for(session),
                           deferred=session.get("deferred_fields", {}),
                           allowed_codes=retrieval["allowed_codes"], evidence=retrieval["evidence"],
                           allowed_actions={r["id"]: r["name"] for r in e.RESOURCES},
                           previous_hypotheses=session.get("decision_state", {}).get("hypotheses", []),
                           history_context=session.get("history_context", []),
                           care_goals=session.get("care_context", []),
                           extraction_suggestion=session.get("extraction_suggestion"),
                       ), ensure_ascii=False))])
    for attempt in range(2):
        try:
            request = urllib.request.Request(config["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions",
                data=json.dumps(payload, ensure_ascii=False).encode(), headers={
                    "Authorization": "Bearer " + config["DEEPSEEK_API_KEY"], "Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=40) as response:
                envelope = json.load(response)
            choice = envelope["choices"][0]
            if choice.get("finish_reason") == "length" or choice["message"].get("reasoning_content"):
                raise ValueError("invalid completion")
            result = validate(json.loads(choice["message"]["content"]), session, retrieval)
            return dict(result, mode="live", repair_count=attempt, request_id=envelope.get("id"))
        except (ValueError, KeyError, TypeError, IndexError):
            if attempt == 0:
                payload["messages"].append(dict(role="user", content="输出未通过引用与结构校验；请核对字段、事实和证据引用，重新返回完整JSON。"))
                continue
            raise e.WorkflowError("缺口规划未通过校验，已保留回答并交给医生。", "DECISION_INVALID_OUTPUT", 502) from None
        except e.WorkflowError:
            raise
        except Exception:
            raise e.WorkflowError("缺口规划暂不可用，已保留回答并交给医生。", "DECISION_UNAVAILABLE", 503) from None


def apply_plan(session, patient, result):
    session["decision_state"] = dict(result, schema_version=VERSION, phase=phase(session), stale=False,
                                      patient_revision=patient["revision"], session_version=session["version"],
                                      updated_at=e.now())
    session["decision_state"]["gaps"] = base_gaps(session)
    session.setdefault("decision_history", []).append(dict(
        at=e.now(), phase=session["decision_state"]["phase"],
        candidates=[h["code"] for h in result["hypotheses"]],
        gaps=[g["id"] for g in session["decision_state"]["gaps"]],
        stop_suggestion=result["stop_suggestion"], revision=patient["revision"]))


def invalidate(session, reason):
    decision = session.get("decision_state")
    if decision:
        decision.update(phase="handoff", stale=True, stop_reason=reason)
        decision["gaps"] = base_gaps(session)


def next_gap(session):
    from .dialogue_rules import MAX_ASKS_PER_FIELD
    eligible = [g for g in base_gaps(session) if not g["deferred"] and g["acquisition"] == "patient"
                and session["asked"].get(g["field"], 0) < MAX_ASKS_PER_FIELD]
    decision = session.get("decision_state", {})
    if decision.get("mode") == "fixture":
        suggested = next((g for g in eligible if g["field"] == decision.get("preferred_field")), None)
        if suggested:
            return suggested
    return eligible[0] if eligible else None


def stop_reason(session):
    if session.get("fact_conflicts"):
        return "fact_conflict"
    decision = session.get("decision_state", {})
    if decision.get("stop_suggestion") == "conflict":
        return "fact_conflict"
    gaps = base_gaps(session)
    known = {k for k, v in session["facts"].items() if v["status"] == "known"}
    if set(fields_for(session)).issubset(known | set(session.get("deferred_fields", {}))):
        return None  # Existing explicit information_ready / unknowns_preserved outcomes.
    if (decision.get("stop_suggestion") == "objective" and phase(session) == "focused"
            and any(g["kind"] == "action" and g["acquisition"] in {"record", "measurement", "clinician_review"} for g in gaps)):
        return "objective_required"
    if gaps and not next_gap(session) and any(g["acquisition"] in {"record", "measurement", "clinician_review"} for g in gaps):
        return "objective_required"
    required = {k for k in fields_for(session) if k in {"course", "symptoms", "medications", "history"} or k.startswith("features_") or k == "skin"}
    if (decision.get("stop_suggestion") == "review" and phase(session) == "focused"
            and required.issubset(known) and not any(g["kind"] == "action" for g in gaps)):
        return "decision_ready"
    return None
