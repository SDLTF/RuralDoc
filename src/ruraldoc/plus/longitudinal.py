"""Cross-visit care context and result-driven, explicitly reviewed schedules."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from . import engine as e


def current_encounter(con, patient_id, fallback):
    visits = [p for p in e.rows(con, "encounter") if p["patient_id"] == patient_id
              and p.get("care_status") != "completed"]
    return max(visits, key=lambda p: p["created_at"]) if visits else fallback


def result_encounter(con, task, patient):
    if task["kind"] != "followup":
        return patient
    current = current_encounter(con, patient["patient_id"], patient)
    if (current.get("care_status") == "completed"
            or current["created_at"] <= task["created_at"]):
        current = dict(id=e.uid("enc"), patient_id=patient["patient_id"], revision=1,
                       name_alias=patient["name_alias"], age=patient["age"], sex=patient["sex"],
                       text="随访记录：" + task["title"], needs=[], urgency="unknown", transport="unknown",
                       pregnancy_status="unknown", created_at=e.now(), synthetic=True,
                       scenario_id="followup", referral_mode="demo", origin_coord=None,
                       work_mode="manual", mode_reason="随访结果记录，等待医生复核")
        e.put(con, "encounter", current)
        e.put(con, "revision", dict(current, id=current["id"] + ":1", encounter_id=current["id"]))
    if current["id"] != task["encounter_id"]:
        task.setdefault("origin_encounter_id", task["encounter_id"])
        task["encounter_id"] = current["id"]
    return current


def next_time(plan, completed_at=None):
    now = datetime.fromisoformat(completed_at or e.now())
    interval = timedelta(days=plan["interval_days"])
    if plan.get("schedule_basis", "completion") == "fixed":
        anchor = datetime.fromisoformat(plan["next_at"])
        if anchor <= now:
            anchor += (int((now - anchor) // interval) + 1) * interval
        return anchor.isoformat()
    return (now + interval).isoformat()


def record_result(con, plan, task, patient):
    from . import care as c
    plan.setdefault("result_history", []).append(dict(
        task_id=task["id"], encounter_id=patient["id"], fact_id=task["result_fact_id"],
        revision=patient["revision"], at=e.now()))
    plan.update(review_state="needs_review", review_reason="新随访结果需要核实并确认照护安排",
                context_encounter_id=patient["id"], proposed_next_at=next_time(plan),
                version=plan["version"] + 1)
    plan["events"].append(dict(at=e.now(), actor=c.clinician(con)["name"], status=plan["status"],
                               note="已收到新结果；保留原计划并提出下一次时间，等待医生复核。"))
    e.put(con, "care_plan", plan)
    # One provisional follow-up is visible, never presented as an approved new plan.
    provisional = dict(plan, next_at=plan["proposed_next_at"])
    c.schedule_followup(con, patient, provisional)


def review_plan(con, plan, patient):
    from .care import initial_facts
    for result in plan.get("result_history", []):
        visit = e.get(con, "encounter", result["encounter_id"])
        fact = next((f for f in initial_facts(visit) if f["id"] == result["fact_id"]), None)
        if not fact or not fact.get("confirmed") or fact["status"] in {"unknown", "conflicting"}:
            raise e.WorkflowError("请先核实随访结果，再确认新的照护安排。", "CARE_RESULT_REVIEW_REQUIRED")
    if patient.get("dialogue_guard", {}).get("status") == "red_flag":
        raise e.WorkflowError("存在风险警示，请先完成现场接管；可暂停照护计划。", "CARE_RISK_REVIEW_REQUIRED")
    plan.update(review_state="reviewed", reviewed_revision=patient["revision"],
                context_encounter_id=patient["id"], reviewed_at=e.now())
