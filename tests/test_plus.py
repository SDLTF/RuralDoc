"""Behavioral checks for the local orchestrator and persistent referral workflow."""

import io
import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.server import app
from ruraldoc.plus import engine as e
from ruraldoc.plus.data import SCENARIOS, knowledge


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(e, "DB_PATH", tmp_path / "demo.db")
    with TestClient(app) as test_client:
        yield test_client


def post(client, path, payload, status=200, key=None):
    response = client.post(
        "/api/v1" + path,
        json=payload,
        headers={"Idempotency-Key": key or str(uuid.uuid4())},
    )
    assert response.status_code == status, response.text
    return response.json()


def patient(client, scenario="tinea", **overrides):
    example = next(item for item in SCENARIOS if item["id"] == scenario)
    payload = {
        key: example[key]
        for key in ("name_alias", "age", "sex", "text", "needs", "urgency", "transport")
    }
    payload.update(scenario_id=scenario, **overrides)
    return post(client, "/encounters", payload)


def plan(client, person, **changes):
    run = post(
        client,
        "/runs",
        dict(
            encounter_id=person["id"],
            expected_revision=person["revision"],
            mode="fixture",
            **changes,
        ),
        202,
    )
    result = client.get("/api/v1/runs/" + run["id"]).json()
    assert result["state"] == "ready", result
    return client.get("/api/v1/encounters/" + person["id"]).json()["plan"]


def approve(client, value):
    return post(
        client,
        f'/plans/{value["id"]}/approval',
        {"expected_version": value["version"], "target_id": value["target_id"]},
    )


def referral(client, person=None):
    person = person or patient(client)
    value = approve(client, plan(client, person))
    return post(client, "/referrals", {"plan_id": value["id"]}, 201)


def event(client, value, action, status=200):
    return post(
        client,
        f'/referrals/{value["id"]}/events',
        {
            "expected_version": value["version"],
            "action": action,
            "note": "模拟交接情况已核实",
            "contact": "模拟接收方",
        },
        status,
    )


def resource(client, identifier, **changes):
    values = client.get("/api/v1/bootstrap").json()["resources"]
    item = next(x for x in values if x["id"] == identifier)
    payload = dict(
        expected_version=item["version"],
        status=item["status"],
        quantity=item["quantity"],
    )
    payload.update(changes)
    return post(client, "/resources/" + identifier, payload)


def test_referral_feedback_is_retrieved_only_for_other_patients(client):
    person = patient(client)
    item = referral(client, person)
    for action in ["accept", "depart", "arrive", "complete"]:
        item = event(client, item, action)
    assert item["status"] == "completed"
    experience = post(
        client,
        "/experiences",
        {
            "referral_id": item["id"],
            "diagnosis_code": "D010",
            "outcome": "模拟镜检结果回传，由接收医生完成后续处理。",
        },
        201,
    )
    assert experience["presentation"] == person["text"]
    own = e.retrieve(person, [experience])["evidence"]
    other = e.retrieve(patient(client), [experience])["evidence"]
    assert experience["id"] not in {x["id"] for x in own}
    assert experience["id"] in {x["id"] for x in other}
    exported = client.get(f'/api/v1/encounters/{person["id"]}/export')
    assert "attachment" in exported.headers["content-disposition"]
    assert len(exported.json()["timeline"]) >= 8


def test_local_care_deducts_stock_once_under_repeated_submission(client):
    value = approve(client, plan(client, patient(client, "eczema")))
    assert value["disposition"] == "local"
    payload = {"plan_id": value["id"], "note": "模拟本地处置已经完成，安排复诊。"}
    first = post(client, "/care-executions", payload, key="care-one")
    repeated = post(client, "/care-executions", payload, key="care-one")
    assert first == repeated
    post(client, "/care-executions", payload, 409)
    items = client.get("/api/v1/bootstrap").json()["resources"]
    assert next(x for x in items if x["id"] == "emollient")["quantity"] == 11


def test_resource_changes_invalidate_old_plan_and_replan_switches_branch(client):
    person = patient(client)
    old = plan(client, person)
    assert old["disposition"] == "refer"
    resource(client, "microscopy", status="available", quantity=1)
    result = post(client, f'/plans/{old["id"]}/approval', {"expected_version": 1}, 409)
    assert result["code"] == "STALE_PLAN"
    new = plan(client, person, reuse_rag=True)
    assert new["disposition"] == "local"
    assert new["rag"] == old["rag"]


def test_expired_information_is_unknown_not_available(client):
    resource(client, "emollient", expire=True)
    value = plan(client, patient(client, "eczema"))
    assert value["disposition"] == "needs_information"
    assert (
        next(x for x in value["local"] if x["id"] == "emollient")["status"] == "unknown"
    )


@pytest.mark.parametrize(
    "scenario,target", [("tinea", "H1"), ("pigmented", "H2"), ("scabies", "H2")]
)
def test_hospital_selection_respects_required_capabilities(client, scenario, target):
    value = plan(client, patient(client, scenario))
    assert value["target_id"] == target
    assert all(
        set(value["patient_snapshot"]["needs"]) <= set(h["services"])
        for h in value["hospitals"]
        if h["status"] == "ready"
    )


def test_medical_transport_cannot_use_ordinary_only_target(client):
    value = plan(client, patient(client, transport="medical_transport"))
    assert value["target_id"] == "H2"
    assert (
        next(x for x in value["hospitals"] if x["id"] == "H1")["status"] == "excluded"
    )


def test_road_change_changes_target_after_replan(client):
    person = patient(client)
    old = plan(client, person)
    item = next(h for h in old["hospitals"] if h["id"] == "H1")
    post(
        client,
        "/hospitals/H1",
        dict(
            expected_version=item["version"],
            road="unreachable",
            intake="available",
            transport="available",
            minutes=35,
            wait_minutes=15,
        ),
    )
    assert plan(client, person, reuse_rag=True)["target_id"] == "H2"


def test_missing_requirements_cannot_be_approved(client):
    value = plan(client, patient(client, "incomplete"))
    assert value["disposition"] == "needs_information"
    assert (
        post(client, f'/plans/{value["id"]}/approval', {"expected_version": 1}, 409)[
            "code"
        ]
        == "ACTION_REQUIRED"
    )


def test_emergency_bypasses_model(client, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Emergency branch must bypass model")

    monkeypatch.setattr(e, "generate", forbidden)
    value = plan(client, patient(client, urgency="emergency"))
    assert value["disposition"] == "emergency"
    assert value["rag"]["mode"] == "emergency"


def test_rejection_requires_new_plan_and_excludes_rejected_target(client):
    person = patient(client)
    item = event(client, referral(client, person), "reject")
    result = post(client, "/referrals", {"plan_id": item["plan_id"]}, 409)
    assert result["code"] == "PLAN_ALREADY_USED"
    assert plan(client, person, reuse_rag=True)["target_id"] == "H2"


def test_departure_requires_acceptance_and_current_resources(client):
    item = referral(client)
    assert event(client, item, "depart", 409)["code"] == "INVALID_TRANSITION"
    item = event(client, item, "accept")
    resource(client, "microscopy", quantity=9)
    assert event(client, item, "depart", 409)["code"] == "STALE_PLAN"
    person = client.get("/api/v1/encounters/" + item["encounter_id"]).json()["patient"]
    approve(client, plan(client, person, reuse_rag=True))
    assert event(client, item, "depart")["status"] == "departed"


def test_patient_revision_invalidates_old_referral(client):
    person = patient(client)
    item = referral(client, person)
    payload = {
        k: person[k]
        for k in (
            "name_alias",
            "age",
            "sex",
            "text",
            "needs",
            "urgency",
            "transport",
            "scenario_id",
        )
    }
    payload.update(text=person["text"] + "补充新的检查资料。", expected_revision=1)
    revised = post(client, f'/encounters/{person["id"]}/revisions', payload)
    assert revised["revision"] == 2
    assert event(client, item, "accept", 409)["code"] == "STALE_PATIENT"


def test_expired_acceptance_blocks_departure(client):
    item = event(client, referral(client), "accept")
    with e.db(True) as con:
        saved = e.get(con, "referral", item["id"])
        saved["accepted_until"] = e.deadline(-1)
        e.put(con, "referral", saved)
    assert event(client, item, "depart", 409)["code"] == "ACCEPTANCE_EXPIRED"


def test_compare_and_swap_prevents_lost_inventory_updates(client):
    payload = dict(expected_version=1, status="available", quantity=7)
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(
            executor.map(
                lambda _: client.post(
                    "/api/v1/resources/emollient",
                    json=payload,
                    headers={"Idempotency-Key": str(uuid.uuid4())},
                ),
                range(2),
            )
        )
    assert sorted(response.status_code for response in responses) == [200, 409]


def test_idempotency_rejects_changed_payload(client):
    payload = dict(expected_version=1, status="available", quantity=7)
    post(client, "/resources/emollient", payload, key="same-key")
    payload["quantity"] = 6
    assert (
        post(client, "/resources/emollient", payload, 409, key="same-key")["code"]
        == "IDEMPOTENCY_CONFLICT"
    )


def test_external_experience_is_indexed_without_final_outcome_leakage(client):
    item = post(
        client,
        "/knowledge/external",
        dict(
            title="新输入的专家模拟经验",
            presentation="手腕指缝夜间瘙痒明显，同住者有相同丘疹症状。",
            judgment="结合接触史鉴别疥疮。",
            management="隔离关键词不进入检索查询匹配。",
            preconditions="需要独立核实当前患者的皮损与检查。",
            codes=["D012"],
        ),
        201,
    )
    person = patient(client, "scabies")
    results = plan(client, person)["rag"]["evidence"]
    assert item["id"] in {x["id"] for x in results}
    person["text"] = "隔离关键词"
    assert item["id"] not in {
        x["id"] for x in e.retrieve(person, [], [item])["evidence"]
    }


def test_model_request_disables_thinking_and_citations_are_validated(
    client, monkeypatch
):
    person = patient(client)
    retrieval = e.retrieve(person, [])
    captured = []
    answer = dict(
        candidates=[
            dict(code="D010", reason="环形红斑需进一步核实", evidence_ids=["kg-D010"])
        ],
        missing_information=["镜检结果"],
        summary="模拟结构化响应",
    )
    message = {"content": json.dumps(answer), "reasoning_content": ""}

    def request(req, **kwargs):
        captured.append(json.loads(req.data))
        return io.BytesIO(
            json.dumps(
                dict(choices=[dict(message=message)], model="test", usage={})
            ).encode()
        )

    monkeypatch.setattr(e.urllib.request, "urlopen", request)
    monkeypatch.setattr(
        e,
        "settings",
        lambda: dict(
            DEEPSEEK_API_KEY="test-key",
            DEEPSEEK_MODEL="test",
            DEEPSEEK_BASE_URL="https://api.deepseek.com",
        ),
    )
    assert e.generate(person, retrieval, "live")["mode"] == "live"
    assert captured[0]["thinking"] == {"type": "disabled"}
    answer["candidates"][0]["evidence_ids"] = ["fabricated"]
    message["content"] = json.dumps(answer)
    with pytest.raises(e.WorkflowError, match="引用校验"):
        e.generate(person, retrieval, "live")
    message["reasoning_content"] = "unexpected thinking"
    with pytest.raises(e.WorkflowError, match="思考内容"):
        e.generate(person, retrieval, "live")


def test_model_errors_are_visible_and_do_not_silently_fallback(client, monkeypatch):
    def failed(*args, **kwargs):
        raise e.WorkflowError("模拟模型调用失败", "MODEL_TEST_FAILURE", 503)

    monkeypatch.setattr(e, "generate", failed)
    person = patient(client)
    run = post(
        client,
        "/runs",
        dict(encounter_id=person["id"], expected_revision=1, mode="live"),
        202,
    )
    result = client.get("/api/v1/runs/" + run["id"]).json()
    assert result["state"] == "failed"
    assert result["error_code"] == "MODEL_TEST_FAILURE"
    assert e.view(person["id"])["plan"] is None


def test_barcode_and_browser_origin_validation(client):
    assert (
        client.get("/api/v1/catalog/barcode/6901234567892").json()["product"]["id"]
        == "emollient"
    )
    assert (
        client.get("/api/v1/catalog/barcode/6901234567891").json()["status"]
        == "invalid"
    )
    assert (
        client.get(
            "/api/v1/bootstrap", headers={"Origin": "https://example.com"}
        ).status_code
        == 403
    )
    assert "DEEPSEEK_API_KEY" not in client.get("/api/v1/bootstrap").text


def test_knowledge_includes_real_existing_graph_facts():
    entry = next(item for item in knowledge() if item["id"] == "kg-D010")
    assert entry["graph_facts"]
    assert any(fact["relation"] == "has_symptom" for fact in entry["graph_facts"])
