"""Local-only HTTP entry points for the full demonstration workflow."""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlparse
from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import engine as e
from . import dialogue as d
from . import care as c
from .dialogue_rules import FLAG_IDS, policy as dialogue_policy
from .data import LABELS, RESOURCES, SCENARIOS
from .specialty_packs import public_registry, PACK_VERSION
from ruraldoc import geography
from ruraldoc.runtime import VERSION, clinic


def local_request(request: Request):
    origin = request.headers.get("origin")
    if origin and urlparse(origin).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise e.WorkflowError("本地演示仅接受本机页面操作。", "LOCAL_ONLY", 403)


router = APIRouter(prefix="/api/v1", dependencies=[Depends(local_request)])


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PatientInput(StrictBody):
    patient_id: str | None = Field(default=None, max_length=100)
    name_alias: str = Field(min_length=1, max_length=40)
    age: int = Field(strict=True, ge=0, le=120)
    sex: Literal["男", "女", "未知"] = "未知"
    text: str = Field(min_length=5, max_length=6000)
    needs: list[str] = Field(default_factory=list, max_length=32)
    pregnancy_status: Literal[
        "unknown",
        "not_applicable",
        "not_pregnant",
        "possible",
        "pregnant",
        "postpartum",
    ] = "unknown"
    urgency: Literal["routine", "urgent", "emergency", "unknown"] = "routine"
    transport: Literal["ordinary", "medical_transport", "unknown"] = "ordinary"
    scenario_id: str = "custom"
    expected_revision: int | None = None
    referral_mode: Literal["real", "demo"] = "demo"
    intake_mode: Literal["guided", "quick", "manual"] = "guided"
    origin_source: Literal["unverified", "visit", "clinic"] = "unverified"
    origin_coord: list[float] | None = Field(default=None, min_length=2, max_length=2)

    @model_validator(mode="after")
    def valid_needs(self):
        if self.origin_coord is not None and not geography.valid_coord(
            self.origin_coord
        ):
            raise ValueError("起点须为有效的 WGS84 纬度、经度")
        if clinic() and self.origin_source == "unverified":
            self.origin_coord = None
        elif self.referral_mode == "real" and self.origin_coord is None:
            raise ValueError("真实道路模式需要选择接诊起点")
        if len(self.needs) != len(set(self.needs)) or set(self.needs) - {
            r["id"] for r in RESOURCES
        }:
            raise ValueError("未知或重复的服务需求")
        return self


class RunInput(StrictBody):
    encounter_id: str
    expected_revision: int
    mode: Literal["live", "fixture"] = "live"
    reuse_rag: bool = False


class ResourceInput(StrictBody):
    expected_version: int
    status: Literal["available", "unavailable", "unknown"]
    quantity: int = Field(strict=True, ge=0, le=100000)
    expire: bool = False


class DialogueStart(StrictBody):
    expected_revision: int
    mode: Literal["live", "fixture"] = "live"


class DialogueMessage(StrictBody):
    expected_version: int
    text: str = Field(min_length=1, max_length=1500)
    safety: dict[str, Literal["present", "absent", "unknown"]] = Field(
        default_factory=dict
    )

    @model_validator(mode="after")
    def safety_keys(self):
        if set(self.safety) - FLAG_IDS:
            raise ValueError("未知的危险信号类别")
        return self


class DialogueStop(StrictBody):
    expected_version: int
    reason: Literal["user_stop", "red_flag"] = "user_stop"
    flag_id: str | None = None
    note: str = Field(min_length=2, max_length=1000)

    @model_validator(mode="after")
    def valid_flag(self):
        if self.reason == "red_flag" and self.flag_id not in FLAG_IDS:
            raise ValueError("请选择危险信号类别")
        return self


class DialogueReview(StrictBody):
    expected_version: int
    expected_revision: int
    confirmed: bool
    note: str = Field(default="", max_length=1000)
    risk_review: dict[str, Literal["present", "absent", "unknown"]] = Field(
        default_factory=dict
    )
    confirmed_needs: list[str] | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def safety_keys(self):
        if set(self.risk_review) - FLAG_IDS:
            raise ValueError("未知的危险信号类别")
        if self.confirmed_needs is not None and (
            len(self.confirmed_needs) != len(set(self.confirmed_needs))
            or set(self.confirmed_needs) - {r["id"] for r in RESOURCES}
        ):
            raise ValueError("未知或重复的服务需求")
        return self


class HospitalInput(StrictBody):
    expected_version: int
    intake: Literal["available", "unavailable", "unknown"]
    road: Literal["reachable", "unreachable", "unknown"]
    transport: Literal["available", "unavailable", "unknown"]
    minutes: int = Field(strict=True, ge=1, le=1440)
    wait_minutes: int = Field(strict=True, ge=0, le=1440)


class ApproveInput(StrictBody):
    expected_version: int
    target_id: str | None = None
    comment: str = Field(default="", max_length=1000)


class ReferralInput(StrictBody):
    plan_id: str


class EventInput(StrictBody):
    expected_version: int
    action: Literal["accept", "reject", "cancel", "depart", "arrive", "complete"]
    note: str = Field(min_length=2, max_length=2000)
    contact: str = Field(default="演示接收方", max_length=80)
    valid_minutes: int = Field(default=30, ge=1, le=120)


class LocalInput(StrictBody):
    plan_id: str
    note: str = Field(min_length=2, max_length=2000)


class ExperienceInput(StrictBody):
    referral_id: str
    diagnosis_code: str | None = None
    outcome: str = Field(min_length=5, max_length=2000)


class ExternalEvidenceInput(StrictBody):
    title: str = Field(min_length=2, max_length=100)
    presentation: str = Field(min_length=10, max_length=3000)
    judgment: str = Field(min_length=5, max_length=2000)
    management: str = Field(min_length=5, max_length=2000)
    preconditions: str = Field(min_length=5, max_length=1000)
    codes: list[str] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def supported_codes(self):
        if len(self.codes) != len(set(self.codes)) or set(self.codes) - set(LABELS):
            raise ValueError("请选择不同的已支持病种")
        return self


@router.get("/bootstrap")
def bootstrap():
    config = e.settings()
    with e.db() as con:
        return {
            "version": VERSION,
            "model": config["DEEPSEEK_MODEL"],
            "model_configured": bool(config["DEEPSEEK_API_KEY"]),
            "thinking": False,
            "geography": geography.catalog(),
            "dialogue_policy": dialogue_policy(),
            "specialty_packs": public_registry(),
            "pack_version": PACK_VERSION,
            "scenarios": [] if clinic() else SCENARIOS,
            "resources": e.rows(con, "resource"),
            "hospitals": [] if clinic() else e.rows(con, "hospital"),
            "experiences": e.rows(con, "experience"),
            "external_evidence": e.rows(con, "external_evidence"),
            "encounters": e.rows(con, "encounter"),
            "care": c.bootstrap(con),
            "diseases": LABELS,
            "clinic": {
                "name": "河谷基层诊所",
                "coord": [29.62, 94.31],
                "synthetic": True,
            },
        }


class GeographyInput(StrictBody):
    origin_source: Literal["unverified", "visit", "clinic"] = "unverified"
    origin_coord: list[float] = Field(min_length=2, max_length=2)
    needs: list[str] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def coordinates(self):
        if not geography.valid_coord(self.origin_coord):
            raise ValueError("起点坐标无效")
        if set(self.needs) - {r["id"] for r in RESOURCES}:
            raise ValueError("未知服务需求")
        return self


@router.get("/geography/roads")
def geography_roads():
    if not geography.catalog()["available"]:
        raise e.WorkflowError("真实路网资料未就绪。", "GEOGRAPHY_UNAVAILABLE", 503)
    return geography.roads_geojson()


@router.post("/geography/preview")
def geography_preview(body: GeographyInput):
    if clinic() and (body.origin_source == "unverified" or not geography.inside(body.origin_coord)):
        raise e.WorkflowError("请先确认路网覆盖范围内的接诊起点。", "ORIGIN_REQUIRED", 422)
    if not geography.catalog()["available"]:
        raise e.WorkflowError("真实路网资料未就绪。", "GEOGRAPHY_UNAVAILABLE", 503)
    return {
        "origin_coord": body.origin_coord,
        "hospitals": geography.candidates(body.origin_coord, body.needs),
    }


@router.get("/encounters/{identifier}")
def encounter_view(identifier: str):
    return e.view(identifier)


@router.post("/encounters")
def create_patient(body: PatientInput, idempotency_key: str = Header(...)):
    def action(con):
        patient = body.model_dump(exclude={"expected_revision"})
        if clinic() and body.origin_source == "clinic":
            from ruraldoc.desktop_store import public_settings
            if body.origin_coord != public_settings().get("origin_coord"):
                raise e.WorkflowError("诊所起点已变化，请重新核实。", "ORIGIN_CHANGED")
        if body.patient_id:
            e.get(con, "patient_profile", body.patient_id)
        patient.update(
            id=e.uid("enc"),
            patient_id=body.patient_id or e.uid("pat"),
            revision=1,
            created_at=e.now(),
            synthetic=not clinic(),
        )
        e.put(con, "encounter", patient)
        c.profile_for(con, patient)
        e.put(
            con,
            "revision",
            dict(patient, id=patient["id"] + ":1", encounter_id=patient["id"]),
        )
        e.audit(
            con,
            patient["id"],
            "patient",
            "建立患者档案",
            patient["name_alias"] + (" · 诊所记录" if clinic() else " · 模拟病例"),
        )
        if body.intake_mode in {"quick", "manual"}:
            # The ordinary local screening runs before either shortcut becomes available.
            from . import dialogue
            session = dialogue.start(con, patient, "live" if clinic() else "fixture")
            if body.intake_mode == "manual":
                patient.update(work_mode="manual", mode_reason="医生选择手动记录",
                               mode_actor=c.clinician(con)["name"])
                if session["status"] == "active":
                    dialogue.manual_stop(con, session, patient, "user_stop", None, "医生选择手动记录")
                e.put(con, "encounter", patient)
                e.audit(con, patient["id"], "mode", "手动记录", patient["mode_actor"])
        return patient

    return e.mutation("create_patient", idempotency_key, body.model_dump(), action)


@router.post("/encounters/{identifier}/revisions")
def revise_patient(
    identifier: str, body: PatientInput, idempotency_key: str = Header(...)
):
    def action(con):
        patient = e.get(con, "encounter", identifier)
        if patient["revision"] != body.expected_revision:
            raise e.WorkflowError("患者版本已变化，请刷新后修改。", "VERSION_CONFLICT")
        if (
            patient.get("dialogue_guard", {}).get("status") == "red_flag"
            and body.urgency != "emergency"
        ):
            raise e.WorkflowError(
                "危险信号已触发，不能改为常规处置。", "RED_FLAG_LOCKED"
            )
        if patient.get("dialogue_guard", {}).get("status") == "reviewed" and any(
            patient[key] != getattr(body, key) for key in ("text", "age", "sex")
        ):
            patient["dialogue_guard"]["status"] = "needs_review"
        if body.patient_id and body.patient_id != patient["patient_id"]:
            raise e.WorkflowError("本次接诊不能更换患者档案。", "PATIENT_MISMATCH")
        if clinic() and body.origin_source == "clinic" and (
            patient.get("origin_source") != "clinic" or patient.get("origin_coord") != body.origin_coord
        ):
            from ruraldoc.desktop_store import public_settings
            if body.origin_coord != public_settings().get("origin_coord"):
                raise e.WorkflowError("诊所起点已变化，请重新核实。", "ORIGIN_CHANGED")
        text_changed = patient["text"] != body.text
        patient.update(body.model_dump(exclude={"expected_revision", "patient_id", "intake_mode"}))
        if text_changed:
            patient.pop("clinical_state", None)
            patient.pop("facts", None)
        if body.age >= 18 and body.pregnancy_status in {
            "not_pregnant",
            "not_applicable",
        }:
            patient.pop("population_guard", None)
        patient["revision"] += 1
        if patient.get("clinical_state"):
            patient["clinical_state"]["revision"] = patient["revision"]
        e.put(con, "encounter", patient)
        e.put(
            con,
            "revision",
            dict(
                patient,
                id=identifier + ":" + str(patient["revision"]),
                encounter_id=identifier,
            ),
        )
        e.audit(
            con,
            identifier,
            "patient",
            "更新患者信息",
            f"患者版本 v{patient['revision']}",
        )
        if (text_changed and patient.get("work_mode") == "manual"
                and patient.get("dialogue_guard", {}).get("status") != "red_flag"):
            from . import dialogue
            session = dialogue.start(con, patient, "live" if clinic() else "fixture")
            if session["status"] == "active":
                dialogue.manual_stop(con, session, patient, "user_stop", None, "医生修订手动记录")
        return patient

    return e.mutation(
        "revise:" + identifier, idempotency_key, body.model_dump(), action
    )


@router.post("/runs", status_code=202)
def start_run(
    body: RunInput, tasks: BackgroundTasks, idempotency_key: str = Header(...)
):
    def action(con):
        patient = e.get(con, "encounter", body.encounter_id)
        if patient["revision"] != body.expected_revision:
            raise e.WorkflowError("请使用当前患者版本。", "VERSION_CONFLICT")
        d.workflow_gate(con, patient)
        for item in e.rows(con, "run"):
            if (
                item["encounter_id"] == patient["id"]
                and item["revision"] == patient["revision"]
                and item["state"] in {"queued", "running"}
            ):
                return item
        run = {
            "id": e.uid("run"),
            "encounter_id": patient["id"],
            "revision": patient["revision"],
            "patient": patient,
            "mode": body.mode,
            "state": "queued",
            "step": "queued",
            "trace": [],
            "created_at": e.now(),
            "plan_id": None,
            "cache_key": c.cache_key(con, patient, body.mode),
        }
        if body.reuse_rag:
            for plan in sorted(
                e.rows(con, "plan"), key=lambda x: x["created_at"], reverse=True
            ):
                if (
                    plan["encounter_id"] == patient["id"]
                    and plan.get("cache_key") == run["cache_key"]
                    and plan["rag"]["mode"] == body.mode
                ):
                    run["cached_rag"] = plan["rag"]
                    break
        e.put(con, "run", run)
        e.audit(
            con,
            patient["id"],
            "run",
            "启动总控研判",
            "DeepSeek 非思考模式" if body.mode == "live" else "本地回放",
        )
        return run

    result = e.mutation("run", idempotency_key, body.model_dump(), action)
    tasks.add_task(e.run_job, result["id"])
    return {k: v for k, v in result.items() if k != "cached_rag"}


@router.get("/runs/{identifier}")
def get_run(identifier: str):
    with e.db() as con:
        return {
            k: v for k, v in e.get(con, "run", identifier).items() if k != "cached_rag"
        }


@router.post("/encounters/{identifier}/dialogue")
def start_dialogue(
    identifier: str, body: DialogueStart, idempotency_key: str = Header(...)
):
    def action(con):
        patient = e.get(con, "encounter", identifier)
        if patient["revision"] != body.expected_revision:
            raise e.WorkflowError("患者版本已变化，请刷新。", "VERSION_CONFLICT")
        return d.start(con, patient, body.mode)

    return e.mutation(
        "dialogue_start:" + identifier, idempotency_key, body.model_dump(), action
    )


@router.post("/dialogues/{identifier}/messages", status_code=202)
def dialogue_message(
    identifier: str,
    body: DialogueMessage,
    tasks: BackgroundTasks,
    idempotency_key: str = Header(...),
):
    def action(con):
        session = e.get(con, "dialogue", identifier)
        risk_signal = any(
            value in {"present", "unknown"} for value in body.safety.values()
        ) or bool(d.scan_red_flags(body.text))
        if session["version"] != body.expected_version and not risk_signal:
            raise e.WorkflowError("对话已更新，请刷新后提交。", "VERSION_CONFLICT")
        patient = e.get(con, "encounter", session["encounter_id"])
        return d.submit(con, session, patient, body.text, body.safety)

    result = e.mutation(
        "dialogue_message:" + identifier, idempotency_key, body.model_dump(), action
    )
    if result.get("pending_turn"):
        tasks.add_task(d.run_turn, result["pending_turn"])
    return result


@router.post("/dialogues/{identifier}/stop")
def stop_dialogue(
    identifier: str, body: DialogueStop, idempotency_key: str = Header(...)
):
    def action(con):
        session = e.get(con, "dialogue", identifier)
        if session["version"] != body.expected_version and body.reason != "red_flag":
            raise e.WorkflowError("对话已更新，请刷新。", "VERSION_CONFLICT")
        patient = e.get(con, "encounter", session["encounter_id"])
        return d.manual_stop(
            con, session, patient, body.reason, body.flag_id, body.note
        )

    return e.mutation(
        "dialogue_stop:" + identifier, idempotency_key, body.model_dump(), action
    )


@router.post("/dialogues/{identifier}/review")
def review_dialogue(
    identifier: str, body: DialogueReview, idempotency_key: str = Header(...)
):
    def action(con):
        session = e.get(con, "dialogue", identifier)
        patient = e.get(con, "encounter", session["encounter_id"])
        if not body.confirmed:
            raise e.WorkflowError(
                "请明确确认已复核问诊摘要。", "CLINICIAN_REVIEW_REQUIRED"
            )
        if (
            session["version"] != body.expected_version
            or patient["revision"] != body.expected_revision
        ):
            raise e.WorkflowError(
                "病历或对话已变化，请刷新后复核。", "VERSION_CONFLICT"
            )
        return d.review(
            con, session, patient, body.note, body.risk_review, body.confirmed_needs
        )

    return e.mutation(
        "dialogue_review:" + identifier, idempotency_key, body.model_dump(), action
    )


class ResourceCheck(ResourceInput):
    id: str = Field(min_length=1, max_length=100)
    expire: Literal[False] = False


class ResourceBatch(StrictBody):
    checks: list[ResourceCheck] = Field(min_length=1, max_length=100)


def verify_resource(con, identifier, body):
    item = e.get(con, "resource", identifier)
    if item["version"] != body.expected_version:
        raise e.WorkflowError("资源已被更新，请刷新。", "VERSION_CONFLICT")
    item.update(
        status=body.status,
        quantity=body.quantity,
        version=item["version"] + 1,
        verified_at=e.now(),
        expires_at=e.now() if body.expire else e.deadline(8 * 60),
    )
    e.put(con, "resource", item)
    e.audit(con, None, "resource", "核实诊所资源", item["name"] + " · " + item["status"])
    return item


@router.post("/resources/batch-check")
def batch_resources(body: ResourceBatch, idempotency_key: str = Header(...)):
    def action(con):
        if len({x.id for x in body.checks}) != len(body.checks):
            raise e.WorkflowError("同一资源不能重复提交。", "DUPLICATE_RESOURCE", 422)
        if any(x.status == "available" and x.quantity < 1 for x in body.checks):
            raise e.WorkflowError("可用资源的数量需要大于零。", "QUANTITY_REQUIRED", 422)
        return {"resources": [verify_resource(con, x.id, x) for x in body.checks]}

    return e.mutation("batch_resources", idempotency_key, body.model_dump(), action)


@router.post("/resources/{identifier}")
def update_resource(
    identifier: str, body: ResourceInput, idempotency_key: str = Header(...)
):
    return e.mutation(
        "resource:" + identifier, idempotency_key, body.model_dump(),
        lambda con: verify_resource(con, identifier, body),
    )


@router.get("/catalog/barcode/{barcode}")
def barcode_lookup(barcode: str):
    if not barcode.isdigit() or len(barcode) not in {8, 12, 13, 14}:
        return {"status": "invalid", "product": None}
    weighted = sum(
        int(value) * (3 if index % 2 == 0 else 1)
        for index, value in enumerate(reversed(barcode[:-1]))
    )
    if (10 - weighted % 10) % 10 != int(barcode[-1]):
        return {"status": "invalid", "product": None}
    with e.db() as con:
        found = next(
            (
                x
                for x in e.rows(con, "resource")
                if x.get("barcode", "").zfill(14) == barcode.zfill(14)
            ),
            None,
        )
    return {"status": "found" if found else "not_found", "product": found}


@router.post("/hospitals/{identifier}")
def update_hospital(
    identifier: str, body: HospitalInput, idempotency_key: str = Header(...)
):
    def action(con):
        item = e.get(con, "hospital", identifier)
        if item["version"] != body.expected_version:
            raise e.WorkflowError("院区状态已更新，请刷新。", "VERSION_CONFLICT")
        item.update(body.model_dump(exclude={"expected_version"}))
        item.update(
            version=item["version"] + 1,
            verified_at=e.now(),
            expires_at=e.deadline(8 * 60),
        )
        e.put(con, "hospital", item)
        e.audit(con, None, "hospital", "更新院区与交通条件", item["name"])
        return item

    return e.mutation(
        "hospital:" + identifier, idempotency_key, body.model_dump(), action
    )


@router.post("/plans/{identifier}/approval")
def approve(identifier: str, body: ApproveInput, idempotency_key: str = Header(...)):
    def action(con):
        plan = e.get(con, "plan", identifier)
        e.check_plan(con, plan)
        c.check_actions(plan)
        if plan["version"] != body.expected_version or plan["status"] != "draft":
            raise e.WorkflowError("方案状态已改变，请刷新。", "VERSION_CONFLICT")
        if plan["disposition"] in {"needs_information", "emergency"}:
            raise e.WorkflowError("请先完成信息核实或急救协调。", "ACTION_REQUIRED")
        if plan["disposition"] == "refer":
            target = body.target_id or plan["target_id"]
            if not any(
                item["id"] == target and item["status"] == "ready"
                for item in plan["hospitals"]
            ):
                raise e.WorkflowError(
                    "所选院区仍有待核实或不可用条件。", "TARGET_UNAVAILABLE"
                )
            plan["target_id"] = target
        plan.update(
            status="approved",
            version=plan["version"] + 1,
            approved_at=e.now(),
            approval_note=body.comment,
        )
        e.put(con, "plan", plan)
        e.audit(
            con,
            plan["encounter_id"],
            "approval",
            "医生确认处置方案",
            body.comment or plan["headline"],
        )
        return plan

    return e.mutation(
        "approve:" + identifier, idempotency_key, body.model_dump(), action
    )


@router.post("/referrals", status_code=201)
def create_referral(body: ReferralInput, idempotency_key: str = Header(...)):
    def action(con):
        plan = e.get(con, "plan", body.plan_id)
        e.check_plan(con, plan)
        if (
            plan["status"] != "approved"
            or plan["disposition"] != "refer"
            or not plan["target_id"]
        ):
            raise e.WorkflowError("请先确认有效的转诊方案。", "PLAN_NOT_APPROVED")
        if any(
            x["encounter_id"] == plan["encounter_id"]
            and x["status"] in {"requested", "accepted", "departed", "arrived"}
            for x in e.rows(con, "referral")
        ):
            raise e.WorkflowError(
                "当前患者有办理中的转诊，请先完成或取消。", "ACTIVE_REFERRAL"
            )
        if any(x["plan_id"] == plan["id"] for x in e.rows(con, "referral")):
            raise e.WorkflowError(
                "该方案已办理过申请，请重新规划并确认新方案。", "PLAN_ALREADY_USED"
            )
        hospital = e.get(con, "hospital", plan["target_id"])
        item = {
            "id": e.uid("ref"),
            "encounter_id": plan["encounter_id"],
            "revision": plan["revision"],
            "plan_id": plan["id"],
            "hospital_id": hospital["id"],
            "hospital_name": hospital["name"],
            "status": "requested",
            "version": 1,
            "created_at": e.now(),
            "request_valid_until": e.deadline(30),
            "accepted_until": None,
            "events": [],
            "synthetic": True,
        }
        e.put(con, "referral", item)
        e.audit(
            con,
            item["encounter_id"],
            "referral",
            "发起模拟转诊申请",
            hospital["name"] + " · 等待接收确认",
        )
        return item

    return e.mutation("referral", idempotency_key, body.model_dump(), action)


@router.post("/referrals/{identifier}/events")
def referral_event(
    identifier: str, body: EventInput, idempotency_key: str = Header(...)
):
    def action(con):
        item = e.get(con, "referral", identifier)
        if item["version"] != body.expected_version:
            raise e.WorkflowError("转诊状态已经变化，请刷新。", "VERSION_CONFLICT")
        transitions = {
            ("requested", "accept"): "accepted",
            ("requested", "reject"): "rejected",
            ("requested", "cancel"): "cancelled",
            ("accepted", "cancel"): "cancelled",
            ("accepted", "depart"): "departed",
            ("departed", "arrive"): "arrived",
            ("arrived", "complete"): "completed",
        }
        target = transitions.get((item["status"], body.action))
        if not target:
            raise e.WorkflowError("当前转诊状态不支持此操作。", "INVALID_TRANSITION")
        patient = e.get(con, "encounter", item["encounter_id"])
        if (
            body.action in {"accept", "depart"}
            and patient["revision"] != item["revision"]
        ):
            raise e.WorkflowError(
                "患者信息已更新，请取消旧申请并重新确认。", "STALE_PATIENT"
            )
        if body.action == "accept":
            if item["request_valid_until"] <= e.now():
                raise e.WorkflowError(
                    "申请已经超时，请取消并重新发起。", "REQUEST_EXPIRED"
                )
            item["accepted_until"] = e.deadline(body.valid_minutes)
        if body.action == "depart":
            if not item["accepted_until"] or item["accepted_until"] <= e.now():
                raise e.WorkflowError(
                    "接收确认已经过期，需要重新联系。", "ACCEPTANCE_EXPIRED"
                )
            plan = e.get(con, "plan", item["plan_id"])
            try:
                e.check_plan(con, plan)
            except e.WorkflowError:
                alternatives = [
                    x
                    for x in e.rows(con, "plan")
                    if x["encounter_id"] == item["encounter_id"]
                    and x["revision"] == item["revision"]
                    and x["status"] == "approved"
                    and x["target_id"] == item["hospital_id"]
                ]
                valid = None
                for other in alternatives:
                    try:
                        e.check_plan(con, other)
                        valid = other
                        break
                    except e.WorkflowError:
                        continue
                if valid is None:
                    raise e.WorkflowError(
                        "出发前资源发生变化，请重新规划并确认。", "STALE_PLAN"
                    )
                item["plan_id"] = valid["id"]
        item["status"] = target
        item["version"] += 1
        item["events"].append(
            dict(
                body.model_dump(),
                at=e.now(),
                actor="演示医生",
                idempotency_key=idempotency_key,
            )
        )
        e.put(con, "referral", item)
        titles = {
            "accept": "录入接收确认",
            "reject": "接收方暂不能接诊",
            "cancel": "取消本次申请",
            "depart": "记录出发与病历交接",
            "arrive": "记录到院与接诊回执",
            "complete": "关闭转诊流程",
        }
        e.audit(
            con,
            item["encounter_id"],
            "referral",
            titles[body.action],
            body.contact + " · " + body.note,
        )
        return item

    return e.mutation("event:" + identifier, idempotency_key, body.model_dump(), action)


@router.post("/care-executions")
def local_execution(body: LocalInput, idempotency_key: str = Header(...)):
    def action(con):
        plan = e.get(con, "plan", body.plan_id)
        if any(t.get("plan_id") == plan["id"] for t in e.rows(con, "care_task")):
            raise e.WorkflowError(
                "此方案已采用分项任务，请在任务中记录进度，避免重复执行。",
                "USE_ACTION_TASKS",
            )
        e.check_plan(con, plan)
        if plan["status"] != "approved" or plan["disposition"] != "local":
            raise e.WorkflowError("请先确认本地处置方案。", "PLAN_NOT_APPROVED")
        c.check_actions(plan)
        if any(p["encounter_id"] == plan["encounter_id"] and p.get("executed_at")
               and p["id"] != plan["id"] for p in e.rows(con, "plan")):
            raise e.WorkflowError("本次接诊已有整体执行记录，请用分项任务明确安排新增或重复行动。", "REPEAT_CONFIRMATION_REQUIRED")
        if plan.get("executed_at"):
            raise e.WorkflowError("该方案已经记录处置。", "ALREADY_EXECUTED")
        for need in plan["local"]:
            item = e.get(con, "resource", need["id"])
            if item["kind"] == "medicine":
                if item["quantity"] < 1:
                    raise e.WorkflowError("库存已经不足。", "RESOURCE_CHANGED")
                item.update(quantity=item["quantity"] - 1, version=item["version"] + 1)
                e.put(con, "resource", item)
        plan["executed_at"] = e.now()
        plan["outcome_note"] = body.note
        e.put(con, "plan", plan)
        from .agent_state import materialize_executions
        materialize_executions(con, plan["encounter_id"])
        e.audit(
            con,
            plan["encounter_id"],
            "outcome",
            "记录本地处置与随访",
            body.note + "；模拟药品按需扣减1个库存单位。",
        )
        return {"id": plan["id"], "executed_at": plan["executed_at"]}

    return e.mutation("care", idempotency_key, body.model_dump(), action)


@router.post("/experiences", status_code=201)
def experience(body: ExperienceInput, idempotency_key: str = Header(...)):
    def action(con):
        referral = e.get(con, "referral", body.referral_id)
        if referral["status"] not in {"arrived", "completed"}:
            raise e.WorkflowError(
                "取得到院回执后才能审核转诊经验。", "ARRIVAL_REQUIRED"
            )
        if any(x["referral_id"] == referral["id"] for x in e.rows(con, "experience")):
            raise e.WorkflowError("该转诊已经入库。", "EXPERIENCE_EXISTS")
        if body.diagnosis_code and body.diagnosis_code not in LABELS:
            raise e.WorkflowError("请选择已收录的诊断编码。", "INVALID_DIAGNOSIS", 422)
        plan = e.get(con, "plan", referral["plan_id"])
        patient = plan["patient_snapshot"]
        codes = (
            [body.diagnosis_code]
            if body.diagnosis_code
            else [x["code"] for x in plan["rag"]["candidates"]]
        )
        item = {
            "id": e.uid("exp"),
            "referral_id": referral["id"],
            "encounter_id": patient["id"],
            "patient_id": patient["patient_id"],
            "title": patient["name_alias"] + " · 已审核转诊经验",
            "presentation": patient["text"],
            "codes": codes,
            "judgment": (
                ("反馈诊断：" + LABELS[body.diagnosis_code])
                if body.diagnosis_code
                else "反馈诊断尚未确认，保留原候选。"
            ),
            "management": body.outcome,
            "hospital_name": referral["hospital_name"],
            "created_at": e.now(),
            "synthetic": True,
            "reviewed_by": "演示医生",
        }
        e.put(con, "experience", item)
        e.audit(
            con,
            patient["id"],
            "experience",
            "审核转诊经验并入库",
            "索引采用转诊前患者描述；后续反馈单独保存。",
        )
        return item

    return e.mutation("experience", idempotency_key, body.model_dump(), action)


@router.get("/encounters/{identifier}/export")
def export(identifier: str):
    data = e.view(identifier)
    return JSONResponse(
        data,
        headers={"Content-Disposition": f'attachment; filename="{identifier}.json"'},
    )


@router.post("/knowledge/external", status_code=201)
def external_evidence(body: ExternalEvidenceInput, idempotency_key: str = Header(...)):
    def action(con):
        item = dict(
            body.model_dump(),
            id=e.uid("ext"),
            channel="huaxi_cases",
            synthetic=True,
            source_label="手工录入的模拟外部经验，非真实华西病历",
            source_url="",
            created_at=e.now(),
            reviewed_by="演示医生",
        )
        e.put(con, "external_evidence", item)
        return item

    return e.mutation("external_evidence", idempotency_key, body.model_dump(), action)


@router.post("/demo/reset")
def reset_demo(idempotency_key: str = Header(...)):
    def action(con):
        if any(x["state"] in {"queued", "running"} for x in e.rows(con, "run")):
            raise e.WorkflowError("请等待当前研判结束后重置。", "RUN_IN_PROGRESS")
        if any(
            x["state"] in {"queued", "running"} for x in e.rows(con, "dialogue_turn")
        ):
            raise e.WorkflowError("请等待当前问诊处理结束后重置。", "RUN_IN_PROGRESS")
        con.execute("DELETE FROM entities")
        con.execute("DELETE FROM timeline")
        con.execute("DELETE FROM requests")
        e.seed(con)
        return {"reset": True}

    return e.mutation("reset", idempotency_key, {}, action)
