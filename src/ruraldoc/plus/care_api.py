"""Versioned local APIs for continuous care; all mutations are transactional."""

from __future__ import annotations

import json
from typing import Literal
from fastapi import APIRouter, Header
from pydantic import ConfigDict, Field, model_validator

from . import care as c, engine as e, dialogue as d
from .api import StrictBody, local_request
from fastapi import Depends

router = APIRouter(prefix="/api/v1/care", dependencies=[Depends(local_request)])


class CareBody(StrictBody):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class FactInput(CareBody):
    expected_revision: int
    fact_id: str | None = Field(default=None, max_length=100)
    label: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1, max_length=3000)
    status: Literal["known", "absent", "unknown", "conflicting"]
    source: Literal["clinician", "patient", "family", "result"] = "clinician"
    scope: Literal["encounter", "history"] = "encounter"
    observed_at: str | None = None


class VersionedNote(CareBody):
    expected_version: int
    note: str = Field(min_length=2, max_length=3000)


class ModeInput(CareBody):
    expected_revision: int
    mode: Literal["manual", "assisted"]
    note: str = Field(min_length=2, max_length=3000)


class TaskInput(CareBody):
    expected_revision: int
    kind: Literal["check", "treatment", "review", "referral", "followup"]
    title: str = Field(min_length=2, max_length=160)
    owner: str = Field(default="", max_length=80)
    due_at: str | None = None
    note: str = Field(default="", max_length=3000)
    hospital_id: str | None = Field(default=None, max_length=100)
    manual_hospital: str = Field(default="", max_length=120)


class TaskEvent(VersionedNote):
    quantity: int | None = Field(default=None, strict=True, ge=1, le=100000)
    status: Literal[
        "in_progress",
        "waiting",
        "completed",
        "cancelled",
        "contacted",
        "accepted",
        "rejected",
        "departed",
        "arrived",
    ]
    due_at: str | None = None
    contact: str = Field(default="", max_length=120)
    valid_until: str | None = None
    transport_confirmed: bool = False
    source: Literal["clinician", "patient", "family", "result"] = "result"


class TaskReview(VersionedNote):
    expected_revision: int
    manual: bool = False


class HistoryImport(CareBody):
    expected_revision: int
    source_encounter_id: str
    source_revision: int
    fact_id: str
    note: str = Field(min_length=5, max_length=3000)


class CarePlanInput(CareBody):
    expected_revision: int
    goal: str = Field(min_length=2, max_length=160)
    population: str = Field(min_length=2, max_length=120)
    monitoring: str = Field(min_length=2, max_length=3000)
    interval_days: int = Field(strict=True, ge=1, le=3650)
    next_at: str
    owner: str = Field(default="", max_length=80)
    schedule_basis: Literal["completion", "fixed"] = "completion"


class CarePlanEvent(VersionedNote):
    status: Literal["active", "paused", "completed"]
    goal: str | None = Field(default=None, min_length=2, max_length=160)
    monitoring: str | None = Field(default=None, min_length=2, max_length=3000)
    interval_days: int | None = Field(default=None, strict=True, ge=1, le=3650)
    next_at: str | None = None
    schedule_basis: Literal["completion", "fixed"] | None = None


class DraftInput(CareBody):
    expected_version: int
    encounter_id: str | None = None
    base_revision: int | None = None
    content: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def size(self):
        if len(json.dumps(self.content, ensure_ascii=False).encode()) > 50000:
            raise ValueError("草稿超过大小限制")
        return self


class ClinicianInput(CareBody):
    expected_version: int
    name: str = Field(min_length=2, max_length=80)


class QuickReview(CareBody):
    expected_revision: int
    confirmed: bool
    note: str = Field(min_length=5, max_length=3000)
    needs: list[str] = Field(default_factory=list, max_length=32)
    safety: dict[str, Literal["absent", "present", "unknown"]]


class CloseInput(CareBody):
    expected_revision: int
    status: Literal["completed", "active"]
    note: str = Field(min_length=2, max_length=3000)


class ActionReview(VersionedNote):
    decision: Literal["verified", "accepted", "dismissed"]
    repeat_of: str | None = None


class TrialInput(CareBody):
    encounter_id: str
    scenario: str = Field(min_length=2, max_length=160)
    variant: str = Field(min_length=1, max_length=80)
    duration_seconds: int = Field(ge=0, le=86400)
    repeated_questions: int = Field(ge=0, le=1000)
    critical_errors: int = Field(ge=0, le=1000)
    corrections_applied: bool
    completed: bool
    note: str = Field(min_length=2, max_length=3000)


def mutate(name, key, body, action):
    return e.mutation("care:" + name, key, body.model_dump(), action)


@router.post("/clinician")
def update_clinician(body: ClinicianInput, idempotency_key: str = Header(...)):
    def action(con):
        item = c.clinician(con)
        c.version(item, body.expected_version)
        item.update(name=body.name, version=item["version"] + 1)
        e.put(con, "clinician", item)
        return item

    return mutate("clinician", idempotency_key, body, action)


@router.post("/encounters/{identifier}/facts")
def fact(identifier: str, body: FactInput, idempotency_key: str = Header(...)):
    return mutate(
        "fact:" + identifier,
        idempotency_key,
        body,
        lambda con: c.edit_fact(
            con, e.get(con, "encounter", identifier), body.model_dump()
        ),
    )


@router.post("/encounters/{identifier}/mode")
def mode(identifier: str, body: ModeInput, idempotency_key: str = Header(...)):
    def action(con):
        patient = e.get(con, "encounter", identifier)
        c.version(patient, body.expected_revision)
        patient.update(
            work_mode=body.mode,
            mode_reason=body.note,
            mode_actor=c.clinician(con)["name"],
        )
        session = d.latest(con, identifier)
        if session and session["status"] == "active":
            d.manual_stop(con, session, patient, "user_stop", None, body.note)
        if (
            body.mode == "assisted"
            and patient.get("dialogue_guard", {}).get("status") != "red_flag"
        ):
            patient["dialogue_guard"] = dict(
                status="needs_review", reason="mode_changed"
            )
        c.save_revision(con, patient)
        if session:
            session.update(
                base_revision=patient["revision"],
                version=session["version"] + 1,
                pending_turn=None,
            )
            e.put(con, "dialogue", session)
        e.audit(
            con,
            identifier,
            "mode",
            "切换为" + ("人工处置" if body.mode == "manual" else "辅助接诊"),
            body.note,
        )
        return patient

    return mutate("mode:" + identifier, idempotency_key, body, action)


@router.post("/encounters/{identifier}/quick-review")
def quick_review(
    identifier: str, body: QuickReview, idempotency_key: str = Header(...)
):
    def action(con):
        from .clinical_routing import fields_for

        patient = e.get(con, "encounter", identifier)
        c.version(patient, body.expected_revision)
        if not body.confirmed:
            raise e.WorkflowError("请确认已核实事实与风险。", "REVIEW_REQUIRED")
        if len(body.needs) != len(set(body.needs)) or set(body.needs) - {
            r["id"] for r in e.RESOURCES
        }:
            raise e.WorkflowError("请选择已支持的服务需求。", "UNKNOWN_RESOURCE", 422)
        from ruraldoc.runtime import clinic
        session = d.start(con, patient, "live" if clinic() else "fixture")
        if session["status"] != "active":
            return session
        if set(session["required_risks"]) != set(body.safety):
            raise e.WorkflowError(
                "请逐项核实当前主诉对应的风险。", "RISK_REVIEW_REQUIRED"
            )
        if any(value != "absent" for value in body.safety.values()):
            hits = [
                dict(id=k, status=v, quote=body.note, origin="clinician_review")
                for k, v in body.safety.items()
                if v != "absent"
            ]
            d.finish(
                con,
                session,
                patient,
                "risk_uncertain",
                "请医生处理已报告的风险或不确定项。",
                hits,
            )
            e.put(con, "dialogue", session)
            return session
        for item in c.initial_facts(patient):
            if item["id"] in fields_for(session) and item["confirmed"]:
                msg = d.add_message(
                    session, "user", item["value"], clinician_correction=True
                )
                session["facts"][item["id"]] = dict(
                    quote=item["value"],
                    status=(
                        "known" if item["status"] in {"known", "absent"} else "unknown"
                    ),
                    message_id=msg["id"],
                )
        session.update(
            status="needs_review",
            stop_reason="clinician_direct_review",
            pending_turn=None,
        )
        e.put(con, "dialogue", session)
        return d.review(con, session, patient, body.note, body.safety, body.needs)

    return mutate("quick-review:" + identifier, idempotency_key, body, action)


@router.post("/encounters/{identifier}/tasks", status_code=201)
def create_task(identifier: str, body: TaskInput, idempotency_key: str = Header(...)):
    def action(con):
        patient = e.get(con, "encounter", identifier)
        c.version(patient, body.expected_revision)
        return c.create_task(
            con, patient, body.model_dump(exclude={"expected_revision"})
        )

    return mutate("task:" + identifier, idempotency_key, body, action)


@router.post("/tasks/{identifier}/events")
def task_event(identifier: str, body: TaskEvent, idempotency_key: str = Header(...)):
    return mutate(
        "task-event:" + identifier,
        idempotency_key,
        body,
        lambda con: c.transition_task(
            con, e.get(con, "care_task", identifier), body.model_dump()
        ),
    )


@router.post("/tasks/{identifier}/review")
def review_task(identifier: str, body: TaskReview, idempotency_key: str = Header(...)):
    def action(con):
        from .agent_state import approve_task
        task = e.get(con, "care_task", identifier)
        patient = e.get(con, "encounter", task["encounter_id"])
        c.version(task, body.expected_version)
        c.version(patient, body.expected_revision)
        return approve_task(con, patient, task, body.note, body.manual)
    return mutate("task-review:" + identifier, idempotency_key, body, action)


@router.post("/encounters/{identifier}/history")
def import_history(identifier: str, body: HistoryImport, idempotency_key: str = Header(...)):
    def action(con):
        patient = e.get(con, "encounter", identifier)
        source = e.get(con, "encounter", body.source_encounter_id)
        c.version(patient, body.expected_revision)
        c.version(source, body.source_revision)
        if source["patient_id"] != patient["patient_id"] or source["id"] == patient["id"]:
            raise e.WorkflowError("历史记录与当前患者不匹配。", "HISTORY_MISMATCH", 422)
        fact = next((f for f in c.initial_facts(source) if f["id"] == body.fact_id and f.get("scope") == "history"), None)
        if not fact:
            raise e.WorkflowError("历史事实不存在。", "NOT_FOUND", 404)
        result = c.edit_fact(con, patient, dict(expected_revision=patient["revision"],
            fact_id=fact["id"], label=fact["label"], value=fact["value"], status=fact["status"],
            source="clinician", scope="history", observed_at=e.now(),
            history_origin=dict(encounter_id=source["id"], fact_id=fact["id"],
                                fact_version=fact["version"], original_observed_at=fact["observed_at"], note=body.note)))
        return result
    return mutate("history:" + identifier, idempotency_key, body, action)


@router.post("/encounters/{identifier}/status")
def encounter_status(
    identifier: str, body: CloseInput, idempotency_key: str = Header(...)
):
    def action(con):
        patient = e.get(con, "encounter", identifier)
        c.version(patient, body.expected_revision)
        outstanding = [
            t
            for t in e.rows(con, "care_task")
            if t["encounter_id"] == identifier and t["status"] not in c.TERMINAL
        ]
        if body.status == "completed" and any(
            not t.get("owner") or not t.get("due_at") for t in outstanding
        ):
            raise e.WorkflowError(
                "未完成任务需要负责人和下一次跟进时间，才能结束接诊。",
                "UNASSIGNED_TASKS",
            )
        patient.update(care_status=body.status, close_note=body.note)
        c.save_revision(con, patient)
        e.audit(
            con,
            identifier,
            "encounter",
            "结束接诊" if body.status == "completed" else "恢复接诊",
            body.note,
        )
        return patient

    return mutate("status:" + identifier, idempotency_key, body, action)


@router.post("/encounters/{identifier}/care-plans", status_code=201)
def create_care_plan(
    identifier: str, body: CarePlanInput, idempotency_key: str = Header(...)
):
    def action(con):
        patient = e.get(con, "encounter", identifier)
        c.version(patient, body.expected_revision)
        item = dict(
            body.model_dump(exclude={"expected_revision"}),
            id=e.uid("careplan"),
            patient_id=patient["patient_id"],
            encounter_id=identifier,
            status="active",
            version=1,
            next_at=c.timestamp(body.next_at),
            owner=body.owner or c.clinician(con)["name"],
            events=[],
            created_at=e.now(),
            review_state="reviewed",
            context_encounter_id=identifier,
            reviewed_revision=patient["revision"],
        )
        e.put(con, "care_plan", item)
        c.schedule_followup(con, patient, item)
        e.audit(con, identifier, "careplan", "建立长期照护计划", body.goal)
        return item

    return mutate("careplan:" + identifier, idempotency_key, body, action)


@router.post("/care-plans/{identifier}")
def update_care_plan(
    identifier: str, body: CarePlanEvent, idempotency_key: str = Header(...)
):
    def action(con):
        plan = e.get(con, "care_plan", identifier)
        c.version(plan, body.expected_version)
        if plan["status"] == "completed":
            raise e.WorkflowError("此照护计划已结束，请建立新计划。", "PLAN_CLOSED")
        plan["events"].append(
            dict(
                at=e.now(),
                actor=c.clinician(con)["name"],
                note=body.note,
                status=body.status,
            )
        )
        from .longitudinal import current_encounter, review_plan
        patient = current_encounter(con, plan["patient_id"], e.get(con, "encounter", plan["encounter_id"]))
        if body.status == "active":
            if body.next_at is None and plan.get("proposed_next_at"):
                plan["next_at"] = plan["proposed_next_at"]
            review_plan(con, plan, patient)
            plan.pop("proposed_next_at", None)
            plan.pop("review_reason", None)
        for key in ("goal", "monitoring", "interval_days", "next_at", "schedule_basis"):
            value = getattr(body, key)
            if value is not None:
                plan[key] = c.timestamp(value) if key == "next_at" else value
        plan.update(status=body.status, version=plan["version"] + 1)
        e.put(con, "care_plan", plan)
        for task in e.rows(con, "care_task"):
            if (
                task.get("care_plan_id") == identifier
                and task["status"] not in c.TERMINAL
            ):
                task["events"].append(
                    dict(
                        at=e.now(),
                        status="cancelled" if body.status != "active" else task["status"],
                        note="照护计划调整：" + body.note,
                        actor=c.clinician(con)["name"],
                    )
                )
                task.update(version=task["version"] + 1)
                if body.status == "active":
                    task.update(due_at=plan["next_at"], note=plan["monitoring"], schedule_review=False)
                else:
                    task["status"] = "cancelled"
                e.put(con, "care_task", task)
        if plan["status"] == "active":
            c.schedule_followup(
                con, patient, plan
            )
        e.audit(con, plan["encounter_id"], "careplan", "更新长期照护计划", body.note)
        return plan

    return mutate("careplan-update:" + identifier, idempotency_key, body, action)


@router.post("/drafts/{identifier}")
def save_draft(identifier: str, body: DraftInput, idempotency_key: str = Header(...)):
    def action(con):
        if len(identifier) > 300:
            raise e.WorkflowError("草稿标识过长。", "INVALID_DRAFT", 422)
        old = e.get(con, "server_draft", identifier, False) or dict(version=0)
        c.version(old, body.expected_version)
        if body.encounter_id:
            patient = e.get(con, "encounter", body.encounter_id)
            if body.base_revision != patient["revision"]:
                raise e.WorkflowError(
                    "病历已变化，草稿已留在当前浏览器，请刷新核对。", "STALE_DRAFT"
                )
        item = dict(
            body.model_dump(exclude={"expected_version"}),
            id=identifier,
            version=old["version"] + 1,
            actor=c.clinician(con)["name"],
            updated_at=e.now(),
        )
        e.put(con, "server_draft", item)
        return item

    return mutate("draft:" + identifier, idempotency_key, body, action)


@router.post("/plans/{identifier}/actions/{action_id}")
def review_action(
    identifier: str,
    action_id: str,
    body: ActionReview,
    idempotency_key: str = Header(...),
):
    def action(con):
        plan = e.get(con, "plan", identifier)
        c.version(plan, body.expected_version)
        e.check_plan(con, plan)
        item = next((a for a in plan.get("actions", []) if a["id"] == action_id), None)
        if not item or item["status"] != "proposed":
            raise e.WorkflowError("行动已更新，请刷新核对。", "ACTION_CHANGED")
        if item["blocking"] and body.decision != "verified":
            raise e.WorkflowError(
                "关键未知项需要核实记录，仍不明确时请使用人工处置。",
                "UNRESOLVED_ACTIONS",
            )
        allowed = {"verified", "dismissed"} if item["kind"] == "verify" else {"accepted", "dismissed"}
        if body.decision not in allowed:
            raise e.WorkflowError("行动类型与确认方式不匹配。", "INVALID_ACTION_DECISION", 422)
        if body.decision == "accepted":
            from .agent_state import check_action
            check_action(plan, item)
        patient = e.get(con, "encounter", plan["encounter_id"])
        item.update(
            status=body.decision,
            review_note=body.note,
            reviewed_by=c.clinician(con)["name"],
            reviewed_at=e.now(),
        )
        plan["version"] += 1
        if item["kind"] == "consider_service" and body.decision == "accepted":
            patient["needs"] = list(dict.fromkeys(patient["needs"] + item["resources"]))
            patient["revision"] += 1
            if patient.get("clinical_state"):
                patient["clinical_state"]["revision"] = patient["revision"]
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
            session = d.latest(con, patient["id"])
            if session:
                session["base_revision"] = patient["revision"]
                session["version"] += 1
                e.put(con, "dialogue", session)
        elif body.decision == "accepted" and item["kind"] == "service":
            resource = e.get(con, "resource", item["resources"][0])
            task = c.create_task(
                con,
                patient,
                dict(
                    kind="treatment" if resource["kind"] == "medicine" else "check",
                    resource_id=resource["id"],
                    plan_id=plan["id"],
                    action_id=item["id"],
                    dependency_snapshot=item.get("dependency_snapshot"),
                    repeat_of=body.repeat_of,
                    title=item["title"],
                    note=body.note,
                    owner=c.clinician(con)["name"],
                    due_at=None,
                ),
            )
            item["task_id"] = task["id"]
        elif body.decision == "verified" and item["kind"] == "verify":
            c.edit_fact(
                con,
                patient,
                dict(
                    expected_revision=patient["revision"],
                    label=item["title"],
                    value=body.note,
                    status="known",
                    source="clinician",
                    scope="encounter",
                    observed_at=None,
                ),
            )
        e.put(con, "plan", plan)
        e.audit(
            con,
            patient["id"],
            "action",
            item["title"] + " · " + body.decision,
            body.note,
        )
        return plan

    return mutate(
        "action:" + identifier + ":" + action_id, idempotency_key, body, action
    )


@router.post("/trials", status_code=201)
def record_trial(body: TrialInput, idempotency_key: str = Header(...)):
    def action(con):
        e.get(con, "encounter", body.encounter_id)
        item = dict(
            body.model_dump(),
            id=e.uid("trial"),
            recorded_at=e.now(),
            actor=c.clinician(con)["name"],
        )
        e.put(con, "usability_trial", item)
        return item

    return mutate("trial", idempotency_key, body, action)


@router.get("/trials")
def trials():
    with e.db() as con:
        items = e.rows(con, "usability_trial")
        return dict(
            trials=items,
            count=len(items),
            completed=sum(t["completed"] for t in items),
            critical_errors=sum(t["critical_errors"] for t in items),
        )
