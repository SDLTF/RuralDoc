"""Offline acceptance cases for the 2026-11-24 continuous-care decisions.

These validate software behavior; they do not measure clinical accuracy or
replace observed doctor usability trials. All records and model responses are synthetic.
"""

import io
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from app.server import app
from ruraldoc.plus import care as c, dialogue as d, engine as e


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(e, "DB_PATH", tmp_path / "care.db")
    with TestClient(app) as value:
        yield value


def post(client, path, body, status=200, key=None):
    response = client.post(
        "/api/v1" + path,
        json=body,
        headers={"Idempotency-Key": key or str(uuid.uuid4())},
    )
    assert response.status_code == status, response.text
    return response.json()


def patient(client, **changes):
    data = dict(
        name_alias="连续照护测试",
        age=35,
        sex="男",
        text="双侧肘窝皮肤干燥瘙痒一周，无同住者类似症状。",
        pregnancy_status="not_applicable",
        needs=["skin_exam"],
        urgency="routine",
        transport="ordinary",
    )
    return post(client, "/encounters", dict(data, **changes))


def view(client, p):
    return client.get("/api/v1/encounters/" + p["id"]).json()


def fact(client, p, **changes):
    body = dict(
        expected_revision=p["revision"],
        fact_id="medications",
        label="用药与过敏",
        value="医生现场核实：未使用药物，暂无已知药物过敏。",
        status="known",
        source="clinician",
        scope="history",
    )
    return post(client, f'/care/encounters/{p["id"]}/facts', dict(body, **changes))


def review(client, p, **changes):
    body = dict(
        expected_revision=p["revision"],
        confirmed=True,
        note="医生现场已核实风险并确认服务需求。",
        needs=p["needs"],
        safety={key: "absent" for key in view(client, p)["care"]["required_risks"]},
    )
    return post(
        client, f'/care/encounters/{p["id"]}/quick-review', dict(body, **changes)
    )


def plan(client, p, **changes):
    post(
        client,
        "/runs",
        dict(
            encounter_id=p["id"],
            expected_revision=p["revision"],
            mode="fixture",
            **changes,
        ),
        202,
    )
    result = view(client, p)
    assert result["run"]["state"] == "ready", result["run"]
    return result["plan"]


def task(client, p, **changes):
    body = dict(
        expected_revision=p["revision"],
        kind="check",
        title="医生安排的复查",
        owner="测试医生",
        due_at=e.deadline(30),
        note="按现场评估安排。",
    )
    return post(client, f'/care/encounters/{p["id"]}/tasks', dict(body, **changes), 201)


def event(client, t, status="completed", expected=200, **changes):
    body = dict(
        expected_version=t["version"],
        status=status,
        note="模拟检查已完成，结果等待医生复核。",
    )
    return post(
        client, f'/care/tasks/{t["id"]}/events', dict(body, **changes), expected
    )


def test_repeat_encounter_links_one_patient_without_copying_current_symptoms(client):
    first = patient(client)
    second = patient(
        client, patient_id=first["patient_id"], text="本次复诊记录新的皮肤症状。"
    )
    data = client.get("/api/v1/bootstrap").json()
    assert first["id"] != second["id"] and first["patient_id"] == second["patient_id"]
    assert len(data["care"]["profiles"]) == 1
    assert "本次复诊" in view(client, second)["care"]["facts"][0]["value"]


def test_fact_version_history_and_current_model_input(client, monkeypatch):
    p = patient(client)
    p = fact(client, p, value="医生更正：既往记录错误，目前明确未使用外用药。")
    old = p["revision"]
    p = fact(client, p, value="医生核实了新的用药原话，仍需观察皮肤变化。")
    v = view(client, p)
    assert v["care"]["fact_changes"][0]["before"]["value"].startswith("医生更正")
    assert p["revision"] == old + 1 and "既往记录错误" not in c.description(p)
    assert "医生核实了新的用药原话" in c.description(p)
    review(client, p, note="补充确认标记 REVIEW_NOTE_MUST_REACH_MODEL。")
    p = view(client, p)["patient"]
    captured = []
    monkeypatch.setattr(
        e,
        "settings",
        lambda: dict(
            DEEPSEEK_API_KEY="test",
            DEEPSEEK_MODEL="test-model",
            DEEPSEEK_BASE_URL="https://invalid.test",
        ),
    )
    retrieval = e.retrieve(p, [])
    code = retrieval["allowed_codes"][0]
    ref = next(x["id"] for x in retrieval["evidence"] if code in x["codes"])
    raw = dict(
        candidates=[dict(code=code, reason="模拟核实依据", evidence_ids=[ref])],
        missing_information=[],
        summary="模拟结果",
    )

    def response(req, **kwargs):
        captured.append(json.loads(req.data))
        return io.BytesIO(
            json.dumps(
                dict(
                    choices=[
                        dict(
                            message=dict(content=json.dumps(raw)), finish_reason="stop"
                        )
                    ]
                )
            ).encode()
        )

    monkeypatch.setattr(e.urllib.request, "urlopen", response)
    e.generate(p, retrieval, "live")
    sent = json.loads(captured[0]["messages"][1]["content"])["patient"]["description"]
    assert "REVIEW_NOTE_MUST_REACH_MODEL" in sent and "新的用药原话" in sent


def test_fact_conflict_rejects_stale_write(client):
    p = patient(client)
    fact(client, p)
    response = post(
        client,
        f'/care/encounters/{p["id"]}/facts',
        dict(
            expected_revision=p["revision"],
            label="错误覆盖",
            value="不能覆盖新版本",
            status="known",
        ),
        409,
    )
    assert response["code"] == "VERSION_CONFLICT"


def test_chief_correction_retires_old_question_and_services(client):
    p = patient(client)
    review(client, p)
    p = view(client, p)["patient"]
    p = fact(
        client,
        p,
        fact_id="complaint",
        label="当前主诉",
        value="更正为咳嗽三天，没有皮疹。",
        scope="encounter",
    )
    v = view(client, p)
    assert not p["needs"]
    assert v["dialogue"]["routing"]["primary"] == "respiratory"
    assert v["dialogue"]["status"] == "needs_review"
    assert v["dialogue"]["pending_turn"] is None


def test_check_result_requires_fact_review_and_is_idempotent(client):
    p = patient(client)
    t = task(client, p)
    t = event(client, t, "waiting")
    body = dict(
        expected_version=t["version"],
        status="completed",
        note="回报的模拟检查数值已录入。",
    )
    key = str(uuid.uuid4())
    first = post(client, f'/care/tasks/{t["id"]}/events', body, key=key)
    assert post(client, f'/care/tasks/{t["id"]}/events', body, key=key) == first
    v = view(client, p)
    assert len(v["care"]["tasks"]) == 2
    result = next(f for f in v["care"]["facts"] if f["id"].startswith("result_"))
    assert not result["confirmed"]
    rt = next(t for t in v["care"]["tasks"] if t["kind"] == "review")
    assert event(client, rt, expected=409)["code"] == "RESULT_REVIEW_REQUIRED"
    response = post(
        client,
        "/runs",
        dict(
            encounter_id=p["id"],
            expected_revision=v["patient"]["revision"],
            mode="fixture",
        ),
        409,
    )
    assert response["code"] == "RESULT_REVIEW_REQUIRED"
    fact(
        client,
        v["patient"],
        fact_id=result["id"],
        label=result["label"],
        value=result["value"],
        source="result",
        scope="encounter",
    )
    assert event(client, rt)["status"] == "completed"


def test_new_result_can_trigger_existing_risk_lock(client):
    p = patient(client)
    t = task(client, p)
    event(client, t, note="患者现在呼吸困难，嘴唇肿胀。")
    v = view(client, p)
    assert v["patient"]["urgency"] == "emergency"
    assert v["patient"]["dialogue_guard"]["status"] == "red_flag"


def test_manual_mode_keeps_full_task_workflow_for_unsupported_population(client):
    p = patient(client, age=8)
    p = post(
        client,
        f'/care/encounters/{p["id"]}/mode',
        dict(
            expected_revision=p["revision"],
            mode="manual",
            note="由现场医生独立接管处置。",
        ),
    )
    assert (
        post(
            client,
            "/runs",
            dict(encounter_id=p["id"], expected_revision=p["revision"], mode="fixture"),
            409,
        )["code"]
        == "MANUAL_MODE"
    )
    t = task(client, p, kind="treatment", title="现场医生安排的处置")
    assert event(client, t)["status"] == "completed"
    assert view(client, p)["care"]["mode"] == "manual"


def test_quick_review_does_not_clear_unknown_or_positive_risks(client):
    p = patient(client)
    risks = {key: "absent" for key in view(client, p)["care"]["required_risks"]}
    risks["airway"] = "unknown"
    session = review(client, p, safety=risks)
    assert session["status"] == "needs_review"
    p = view(client, p)["patient"]
    risks["airway"] = "present"
    session = review(client, p, safety=risks)
    assert session["status"] == "red_flag"


def test_confirmed_facts_are_reused_without_reinterview(client):
    p = fact(
        client,
        patient(client),
        fact_id="course",
        label="病程",
        value="皮肤瘙痒已经一周，近期没有扩大。",
        scope="encounter",
    )
    session = post(
        client,
        f'/encounters/{p["id"]}/dialogue',
        dict(expected_revision=p["revision"], mode="fixture"),
    )
    assert session["facts"]["course"]["status"] == "known"
    assert "course" not in [g["field"] for g in c.question_gaps(session)]


def test_unrelated_resource_does_not_invalidate_but_dependency_does(client):
    p = patient(client)
    original = plan(client, p)
    with e.db(True) as con:
        r = e.get(con, "resource", "antifungal")
        r["quantity"] += 1
        e.put(con, "resource", r)
    assert not view(client, p)["plan"]["stale"]
    with e.db(True) as con:
        r = e.get(con, "resource", "skin_exam")
        r["status"] = "unavailable"
        e.put(con, "resource", r)
    assert view(client, p)["plan"]["stale"]
    assert original["dependencies"]["resource_ids"] == ["skin_exam"]


def test_medical_cache_survives_service_change_but_not_correction(client, monkeypatch):
    p = patient(client)
    value = plan(client, p)
    p = post(
        client,
        f'/encounters/{p["id"]}/revisions',
        dict(
            {
                k: p[k]
                for k in (
                    "name_alias",
                    "age",
                    "sex",
                    "text",
                    "urgency",
                    "transport",
                    "pregnancy_status",
                )
            },
            needs=["skin_exam", "emollient"],
            expected_revision=p["revision"],
        ),
    )
    old = e.retrieve
    monkeypatch.setattr(
        e,
        "retrieve",
        lambda *a, **kw: pytest.fail(
            "clinical input unchanged; should reuse reasoning"
        ),
    )
    assert plan(client, p, reuse_rag=True)["rag"] == value["rag"]
    monkeypatch.setattr(e, "retrieve", old)
    p = fact(client, p)
    review(client, p)
    p = view(client, p)["patient"]
    assert c.medical_key(p) != value["medical_key"]
    with e.db() as con:
        assert c.cache_key(con, p, "fixture") != value["cache_key"]


def test_live_unknowns_block_whole_plan_approval(client):
    p = patient(client)
    value = plan(client, p)
    with e.db(True) as con:
        value = e.get(con, "plan", value["id"])
        value["actions"][0]["blocking"] = True
        e.put(con, "plan", value)
    response = post(
        client,
        f'/plans/{value["id"]}/approval',
        dict(expected_version=value["version"]),
        409,
    )
    assert response["code"] == "UNRESOLVED_ACTIONS"
    assert (
        post(
            client,
            f'/care/plans/{value["id"]}/actions/{value["actions"][0]["id"]}',
            dict(
                expected_version=value["version"],
                decision="dismissed",
                note="不能跳过未知项",
            ),
            409,
        )["code"]
        == "UNRESOLVED_ACTIONS"
    )


def test_partial_action_execution_consumes_only_explicit_medicine_quantity(client):
    p = patient(client, needs=["skin_exam", "emollient"])
    value = plan(client, p)
    medicine = next(a for a in value["actions"] if a["id"] == "service-emollient")
    value = post(
        client,
        f'/care/plans/{value["id"]}/actions/{medicine["id"]}',
        dict(
            expected_version=value["version"],
            decision="accepted",
            note="医生确认这项处置的执行条件。",
        ),
    )
    t = view(client, p)["care"]["tasks"][0]
    assert t["kind"] == "treatment"
    assert event(client, t, expected=409)["code"] == "QUANTITY_REQUIRED"
    event(client, t, quantity=2)
    assert len(view(client, p)["care"]["tasks"]) == 1
    resources = client.get("/api/v1/bootstrap").json()["resources"]
    assert next(r for r in resources if r["id"] == "emollient")["quantity"] == 10
    assert next(r for r in resources if r["id"] == "skin_exam")["quantity"] == 1


def test_referral_receipt_transport_and_closed_loop(client):
    p = patient(client)
    hospital = client.get("/api/v1/bootstrap").json()["geography"]["hospitals"][0]
    t = task(
        client, p, kind="referral", hospital_id=hospital["id"], title="联系真实院区"
    )
    assert event(client, t, "departed", 409)["code"] == "INVALID_TRANSITION"
    t = event(client, t, "contacted")
    assert event(client, t, "accepted", 409)["code"] == "RECEIPT_REQUIRED"
    t = event(
        client, t, "accepted", contact="已核实的测试接收人", valid_until=e.deadline(30)
    )
    assert event(client, t, "departed", 409)["code"] == "TRANSPORT_REQUIRED"
    t = event(client, t, "departed", transport_confirmed=True)
    t = event(client, t, "arrived")
    assert event(client, t)["status"] == "completed"


def test_referral_receipt_invalid_after_fact_change(client):
    p = patient(client)
    hospital = client.get("/api/v1/bootstrap").json()["geography"]["hospitals"][0]
    t = event(
        client,
        task(client, p, kind="referral", hospital_id=hospital["id"]),
        "contacted",
    )
    t = event(client, t, "accepted", contact="测试接收人", valid_until=e.deadline(30))
    fact(client, p)
    assert (
        event(client, t, "departed", 409, transport_confirmed=True)["code"]
        == "RECEIPT_EXPIRED"
    )
    assert event(client, t, "contacted")["status"] == "contacted"


def test_longitudinal_plan_recurrence_feedback_and_pause(client):
    p = patient(client)
    plan = post(
        client,
        f'/care/encounters/{p["id"]}/care-plans',
        dict(
            expected_revision=p["revision"],
            goal="按医嘱观察与复查",
            population="需要长期跟进的测试患者",
            monitoring="医生填写监测内容与回访项目",
            interval_days=7,
            next_at=e.deadline(60),
        ),
        201,
    )
    t = view(client, p)["care"]["tasks"][0]
    result = event(client, t, note="家属反馈已记录，具体变化待医生确认。", source="family")
    assert result["encounter_id"] != p["id"]
    v = client.get("/api/v1/encounters/" + result["encounter_id"]).json()
    active = [
        t
        for t in v["care"]["tasks"]
        if t.get("care_plan_id") == plan["id"]
        and not c.TERMINAL.intersection({t["status"]})
    ]
    assert len(active) == 1 and active[0]["id"] != t["id"]
    assert any(
        f["source"] == "family" and not f["confirmed"] for f in v["care"]["facts"]
    )
    plan = v["care"]["care_plans"][0]
    post(
        client,
        f'/care/care-plans/{plan["id"]}',
        dict(
            expected_version=plan["version"], status="paused", note="医生调整复查安排。"
        ),
    )
    assert not [
        t
        for t in client.get("/api/v1/encounters/" + result["encounter_id"]).json()["care"]["tasks"]
        if t.get("care_plan_id") == plan["id"] and t["status"] not in c.TERMINAL
    ]


def test_close_encounter_preserves_owned_scheduled_work(client):
    p = patient(client)
    t = task(client, p, due_at=None)
    body = dict(
        expected_revision=p["revision"], status="completed", note="本次接诊记录已核对。"
    )
    assert (
        post(client, f'/care/encounters/{p["id"]}/status', body, 409)["code"]
        == "UNASSIGNED_TASKS"
    )
    event(client, t, "waiting", due_at=e.deadline(30))
    assert (
        post(client, f'/care/encounters/{p["id"]}/status', body)["care_status"]
        == "completed"
    )
    assert view(client, p)["care"]["tasks"][0]["status"] == "waiting"


def test_server_draft_versions_revision_and_restart_recovery(client):
    p = patient(client)
    body = dict(
        expected_version=0,
        encounter_id=p["id"],
        base_revision=p["revision"],
        content={"text": "未完成原话"},
    )
    saved = post(client, "/care/drafts/test-draft", body)
    assert saved["version"] == 1
    assert (
        post(client, "/care/drafts/test-draft", body, 409)["code"] == "VERSION_CONFLICT"
    )
    e.initialize()
    assert (
        client.get("/api/v1/bootstrap").json()["care"]["drafts"][0]["content"]["text"]
        == "未完成原话"
    )
    fact(client, p)
    assert (
        post(client, "/care/drafts/test-draft", dict(body, expected_version=1), 409)[
            "code"
        ]
        == "STALE_DRAFT"
    )


def test_usability_trials_are_observed_records_not_generated_results(client):
    p = patient(client)
    assert client.get("/api/v1/care/trials").json()["count"] == 0
    post(
        client,
        "/care/trials",
        dict(
            encounter_id=p["id"],
            scenario="模拟可用性记录测试",
            variant="offline-test",
            duration_seconds=45,
            repeated_questions=1,
            critical_errors=0,
            corrections_applied=True,
            completed=True,
            note="仅验证记录接口，不代表医生试用结果。",
        ),
        201,
    )
    report = client.get("/api/v1/care/trials").json()
    assert (
        report["count"] == report["completed"] == 1 and report["critical_errors"] == 0
    )


def test_patient_reported_result_survives_summary_review(client):
    p = patient(client)
    result = event(
        client,
        task(client, p, kind="followup"),
        source="patient",
        note="患者反馈近期变化，尚待医生核实。",
    )
    p = view(client, {"id": result["encounter_id"]})["patient"]
    assert p["work_mode"] == "manual"
    p = post(client, f'/care/encounters/{p["id"]}/mode', dict(expected_revision=p["revision"],
        mode="assisted", note="医生明确切回辅助接诊。"))
    review(client, p)
    v = view(client, p)
    assert any(
        f["id"].startswith("result_") and not f["confirmed"] for f in v["care"]["facts"]
    )
    assert (
        post(
            client,
            "/runs",
            dict(
                encounter_id=p["id"],
                expected_revision=v["patient"]["revision"],
                mode="fixture",
            ),
            409,
        )["code"]
        == "RESULT_REVIEW_REQUIRED"
    )


def test_negative_fact_label_does_not_create_positive_risk(client):
    p = patient(client)
    p = fact(
        client,
        p,
        fact_id=None,
        label="呼吸困难",
        status="absent",
        value="现场核实未见呼吸困难。",
    )
    assert p["urgency"] != "emergency"


@pytest.mark.parametrize(
    "action",
    [
        {"resource_id": ["skin_exam"]},
        {
            "resource_id": "not-a-service",
            "reason": "模拟理由",
            "conditions": ["条件"],
            "evidence_ids": ["e1"],
        },
        {
            "resource_id": "skin_exam",
            "reason": "模拟理由",
            "conditions": ["条件"],
            "evidence_ids": ["invented"],
        },
        {
            "resource_id": "emollient",
            "reason": "模拟理由",
            "conditions": ["条件"],
            "evidence_ids": ["e1"],
        },
    ],
)
def test_model_action_contract_rejects_unknown_services_citations_and_medicine(action):
    raw = dict(
        choices=[
            dict(
                message=dict(
                    content=json.dumps(
                        dict(
                            candidates=[],
                            missing_information=[],
                            summary="模拟结果",
                            actions=[action],
                        )
                    )
                )
            )
        ]
    )
    with pytest.raises(e.ModelValidationError):
        e.validate_model_output(
            raw, dict(allowed_codes=["D008"], evidence=[dict(id="e1", codes=["D008"])])
        )


def test_new_evidence_invalidates_current_medical_context(client):
    p = patient(client)
    plan(client, p)
    with e.db(True) as con:
        e.put(
            con,
            "external_evidence",
            dict(id="new-evidence", codes=["D008"], title="新增合成资料"),
        )
    assert view(client, p)["plan"]["stale"]


def test_empty_live_retrieval_keeps_unknowns_blocking(client):
    p = patient(client)
    contract = c.contract(
        p,
        dict(
            mode="retrieval_only",
            missing_information=["没有足够证据，请补充资料"],
            candidates=[],
        ),
        dict(local=[], headline="资料不足"),
    )
    with pytest.raises(e.WorkflowError, match="关键未知项"):
        c.check_actions(contract)


def test_late_superseded_run_does_not_hide_newer_success(client):
    p = patient(client)
    first = plan(client, p)
    second = plan(client, p)
    with e.db(True) as con:
        run = e.get(con, "run", first["run_id"])
        run["state"] = "superseded"
        e.put(con, "run", run)
    assert view(client, p)["run"]["id"] == second["run_id"]


@pytest.mark.parametrize("entry", ["quick", "manual"])
def test_shortcuts_still_lock_red_flags(client, entry):
    p = patient(client, intake_mode=entry, urgency="emergency")
    v = view(client, p)
    assert v["patient"]["dialogue_guard"]["status"] == v["dialogue"]["status"] == "red_flag"
    assert p["revision"] == v["patient"]["revision"]


def test_quick_intake_resumes_without_presuming_risk_answers(client):
    p = patient(client, intake_mode="quick")
    assert view(client, p)["dialogue"]["status"] == "active"
    assert set(view(client, p)["dialogue"]["safety"].values()) == {"unasked"}
    assert review(client, p)["status"] == "reviewed"


def test_manual_intake_records_without_chat(client):
    p = patient(client, intake_mode="manual")
    v = view(client, p)
    assert v["care"]["mode"] == "manual"
    assert v["dialogue"]["status"] != "active"
    assert task(client, p, kind="followup")["owner"]


def test_rejection_and_legacy_repair_are_idempotent(client):
    p = patient(client)
    t = task(client, p, kind="referral", manual_hospital="模拟接收院区")
    contacted = event(client, t, "contacted")
    rejected = event(client, contacted, "rejected", note="合成示例，接收方暂无床位。")
    assert rejected["status"] == "rejected"
    with e.db(True) as con:
        c.migrate(con)
        c.migrate(con)
        linked = e.get(con, "care_task", rejected["followup_id"])
        assert linked["owner"] == t["owner"] and linked["due_at"]
        assert linked["rejected_task_id"] == t["id"]
        assert "暂无床位" in linked["note"]
        legacy = dict(rejected, id="legacy")
        legacy.pop("followup_id")
        e.put(con, "care_task", legacy)
        c.migrate(con)
        c.migrate(con)
        assert len([x for x in e.rows(con, "care_task") if x.get("rejected_task_id") == "legacy"]) == 1
    event(client, linked, "cancelled", expected=409)
    event(client, linked, note="已记录替代接收单位并安排后续联系。")
    with e.db(True) as con:
        c.migrate(con)
        assert e.get(con, "care_task", linked["id"])["status"] == "completed"
        assert len([x for x in e.rows(con, "care_task") if x.get("rejected_task_id") == t["id"]]) == 1


def test_stock_batch_rolls_back_if_another_item_is_stale(client):
    resources = client.get("/api/v1/bootstrap").json()["resources"]
    checks = [dict(id=r["id"], expected_version=r["version"], quantity=3, status="available") for r in resources[:2]]
    checks[1]["expected_version"] += 1
    post(client, "/resources/batch-check", {"checks": checks}, 409)
    with e.db() as con:
        assert e.get(con, "resource", checks[0]["id"]) == resources[0]
    checks[1]["expected_version"] -= 1
    updated = post(client, "/resources/batch-check", {"checks": checks})["resources"]
    assert [r["quantity"] for r in updated] == [3, 3]


def test_revised_manual_complaint_gets_local_screening(client):
    p = patient(client, intake_mode="manual")
    changed = post(client, f'/encounters/{p["id"]}/revisions', dict(
        expected_revision=p["revision"], name_alias=p["name_alias"], age=35, sex="男",
        text="现在呼吸困难，嘴唇发紫。", urgency="emergency"))
    assert changed["work_mode"] == "manual"
    assert changed["dialogue_guard"]["status"] == "red_flag"
