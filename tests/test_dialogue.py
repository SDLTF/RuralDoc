"""Interview lifecycle, red-flag preemption, grounding, and workflow gates."""

import io
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.server import app
from ruraldoc.plus import dialogue as d, engine as e
from ruraldoc.plus.dialogue_rules import FIELDS, FLAG_IDS, scan_red_flags
from ruraldoc.plus.dialogue_scope import assess_scope
from ruraldoc.plus.data import SCENARIOS


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(e, "DB_PATH", tmp_path / "dialogue.db")
    from ruraldoc.plus import consultation
    # This suite isolates extraction/lifecycle; planner protocol has its own tests.
    monkeypatch.setattr(consultation, "plan_turn", lambda session, patient, retrieval: consultation.rule_plan(session, retrieval))
    with TestClient(app) as value:
        yield value


def post(client, path, payload, status=200, key=None):
    response = client.post(
        "/api/v1" + path,
        json=payload,
        headers={"Idempotency-Key": key or str(uuid.uuid4())},
    )
    assert response.status_code == status, response.text
    return response.json()


def create(client, text="皮肤出现瘙痒性红斑，需要进一步问诊。"):
    return post(
        client,
        "/encounters",
        dict(
            name_alias="问诊测试",
            age=33,
            sex="未知",
            text=text,
            needs=["skin_exam"],
            urgency="routine",
            transport="ordinary",
        ),
    )


def start(client, person=None, mode="live"):
    person = person or create(client)
    return post(
        client,
        f'/encounters/{person["id"]}/dialogue',
        dict(expected_revision=person["revision"], mode=mode),
    )


def current(client, session):
    return client.get("/api/v1/encounters/" + session["encounter_id"]).json()


def answer(client, session, text="已核实排查项。", safety=None, key=None):
    result = post(
        client,
        f'/dialogues/{session["id"]}/messages',
        dict(expected_version=session["version"], text=text, safety=safety or {}),
        202,
        key,
    )
    return current(client, result)["dialogue"]


def none_present():
    return {key: "absent" for key in FLAG_IDS}


def model_facts(session, keys):
    message = next(m for m in reversed(session["messages"]) if m["role"] == "user")
    return dict(
        facts={
            key: dict(status="known", quote=message["text"], message_id=message["id"])
            for key in keys
        },
        next_field=None,
        red_flags=[],
        model="test",
        thinking=False,
    )


@pytest.mark.parametrize("mode", ["live", "fixture"])
def test_cough_complaint_routes_to_respiratory_without_skin_questions(
    client, monkeypatch, mode
):
    monkeypatch.setattr(
        d, "analyze", lambda *a: pytest.fail("Out-of-scope interview called model")
    )
    person = create(client, "一直在咳嗽")
    session = start(client, person, mode)
    assert session["stop_reason"] is None
    assert session["status"] == "active"
    assert session["routing"]["primary"] == "respiratory"
    assert "skin" not in session["fields"]
    assert session["facts"] == {}
    assert session["rounds"] == 0
    assert session["pending_turn"] is None
    assert not any(m.get("field") in FIELDS for m in session["messages"])
    assert current(client, session)["patient"]["urgency"] == "routine"


@pytest.mark.parametrize("correction", ["没有皮损", "我说我是咳嗽，喉喽疼"])
def test_chief_complaint_correction_is_not_collected_as_skin_fact(
    client, monkeypatch, correction
):
    monkeypatch.setattr(d, "analyze", lambda session, patient: model_facts(session, []))
    session = answer(client, start(client), correction, none_present())
    assert session["status"] == "active"
    assert not session["facts"]
    assert session["scope"]["quote"] == correction
    assert "skin" not in session["fields"]
    assert session["messages"][-2]["text"] == correction


def test_cough_direct_retrieval_does_not_generate_skin_candidates(client):
    person = create(client, "一直在咳嗽")
    result = post(
        client,
        "/runs",
        dict(encounter_id=person["id"], expected_revision=1, mode="fixture"),
        202,
    )
    view = client.get("/api/v1/encounters/" + person["id"]).json()
    assert view["run"]["state"] == "ready"
    assert view["plan"]["rag"]["candidates"]
    assert all(not c["code"].startswith("D") for c in view["plan"]["rag"]["candidates"])


def test_corrected_complaint_survives_review_and_retrieval(client):
    session = start(client, mode="fixture")
    session = answer(client, session, "我说我是咳嗽，喉喽疼", none_present())
    session = post(
        client,
        f'/dialogues/{session["id"]}/stop',
        dict(
            expected_version=session["version"],
            reason="user_stop",
            note="医生接管并核实当前主诉。",
        ),
    )
    view = current(client, session)
    post(
        client,
        f'/dialogues/{session["id"]}/review',
        dict(
            expected_version=session["version"],
            expected_revision=view["patient"]["revision"],
            confirmed=True,
            note="保留主诉并由医生接管核实。",
            risk_review=none_present(),
        ),
    )
    view = current(client, session)
    result = post(
        client,
        "/runs",
        dict(
            encounter_id=view["patient"]["id"],
            expected_revision=view["patient"]["revision"],
            mode="fixture",
        ),
        202,
    )
    view = current(client, session)
    assert "瘙痒性红斑" not in view["patient"]["text"]
    assert view["patient"]["needs"] == []
    assert all(not c["code"].startswith("D") for c in view["plan"]["rag"]["candidates"])


def test_corrected_intake_can_start_a_new_supported_session(client):
    session = start(client, create(client, "一直在咳嗽"))
    person = current(client, session)["patient"]
    payload = {
        key: person[key]
        for key in (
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
    payload.update(
        text="录入更正：小腿出现环形红斑，瘙痒一周。",
        expected_revision=person["revision"],
    )
    person = post(client, f'/encounters/{person["id"]}/revisions', payload)
    new_session = start(client, person)
    assert new_session["status"] == "active"
    assert new_session["scope"]["status"] == "supported"
    assert new_session["id"] != session["id"]
    with e.db() as con:
        assert e.get(con, "dialogue", session["id"])["initial_text"] == "一直在咳嗽"


def test_emergency_signal_still_takes_priority_over_specialty_scope(client):
    session = start(client, create(client, "一直在咳嗽，现在喘不上气。"))
    assert session["status"] == "red_flag"
    view = current(client, session)
    result = post(
        client,
        "/runs",
        dict(
            encounter_id=view["patient"]["id"],
            expected_revision=view["patient"]["revision"],
            mode="fixture",
        ),
        202,
    )
    run = client.get("/api/v1/runs/" + result["id"]).json()
    assert run["state"] == "ready"
    assert current(client, session)["plan"]["rag"]["candidates"] == []


def test_scope_routes_complaint_not_scenario_or_negated_cough():
    for scenario in SCENARIOS:
        if not scenario["text"]:
            continue
        assert assess_scope(scenario["text"])["status"] == "supported", scenario["id"]
    assert assess_scope("小腿红斑，否认咳嗽。")["status"] == "supported"
    assert assess_scope("最近不舒服，原因不清楚。")["status"] == "unconfirmed"
    assert assess_scope("没有用药", followup=True) is None
    assert (
        assess_scope(
            "动态问诊摘要（演示医生已复核）\n初始主诉：一直在咳嗽\n皮损：未知 / 未确认"
        )["status"]
        == "supported"
    )


def test_denial_of_lesions_does_not_count_as_known_disease_course(client):
    session = start(client)
    message = d.add_message(session, "user", "没有皮损", answers_field="course")
    result = d.valid_model_result(
        dict(
            facts={
                "course": dict(
                    status="known", quote="没有皮损", message_id=message["id"]
                )
            },
            next_field="skin",
            red_flags=[],
        ),
        session,
    )
    assert result["facts"]["course"]["status"] == "unknown"


def test_legacy_cough_session_cannot_continue_fixed_skin_questions(client, monkeypatch):
    monkeypatch.setattr(d, "analyze", lambda session, patient: model_facts(session, []))
    session = start(client)
    with e.db(True) as con:
        old = e.get(con, "dialogue", session["id"])
        old.pop("scope")
        old.pop("routing")
        old["initial_text"] = "一直在咳嗽"
        old["messages"][0]["text"] = "一直在咳嗽"
        e.put(con, "dialogue", old)
    result = answer(client, session, safety=none_present())
    assert result["status"] == "active"
    assert "皮损" not in result["messages"][-1]["text"]
    assert result["routing"]["primary"] == "respiratory"


def test_unknown_chief_complaint_requires_confirmation_before_skin_questions(client):
    session = start(client, create(client, "最近不舒服，原因不清楚。"), mode="fixture")
    session = answer(client, session, safety=none_present())
    assert session["status"] == "active"
    assert session["current_field"] == "complaint"
    assert session["scope"]["status"] == "unconfirmed"


def test_information_collection_stops_then_requires_review(client, monkeypatch):
    calls = []

    def analyze(session, patient):
        calls.append(session["id"])
        return model_facts(
            session, ["course", "skin", "symptoms"] if len(calls) == 1 else list(FIELDS)
        )

    monkeypatch.setattr(d, "analyze", analyze)
    session = answer(
        client, start(client), "病程一周，手腕丘疹伴夜间瘙痒。", none_present()
    )
    assert session["status"] == "active"
    assert session["current_field"] not in {"course", "skin", "symptoms"}
    session = answer(client, session, "未用药无已知过敏，同住者无症状，无慢性病。")
    assert (
        session["status"] == "ready" and session["stop_reason"] == "information_ready"
    )
    view = current(client, session)
    post(
        client,
        "/runs",
        dict(
            encounter_id=view["patient"]["id"],
            expected_revision=view["patient"]["revision"],
            mode="fixture",
        ),
        409,
    )
    reviewed = post(
        client,
        f'/dialogues/{session["id"]}/review',
        dict(
            expected_version=session["version"],
            expected_revision=view["patient"]["revision"],
            confirmed=True,
            note="已完成模拟资料复核。",
        ),
    )
    assert reviewed["status"] == "reviewed"
    view = current(client, session)
    assert "动态问诊摘要" in view["patient"]["text"]
    post(
        client,
        "/runs",
        dict(
            encounter_id=view["patient"]["id"],
            expected_revision=view["patient"]["revision"],
            mode="fixture",
        ),
        202,
    )
    assert current(client, session)["run"]["state"] == "ready"
    assert len(calls) == 2


@pytest.mark.parametrize(
    "text",
    [
        "我现在呼吸困难。",
        "现在喘不上气，舌头肿了。",
        "患者叫不醒，口唇发紫。",
        "全身起疱脱皮，口腔糜烂，刚开始服药。",
        "红肿热痛迅速加重，还有高热寒战。",
    ],
)
def test_initial_red_flag_stops_before_any_model_call(client, monkeypatch, text):
    monkeypatch.setattr(
        d, "analyze", lambda *args: pytest.fail("Red flag must not wait for model")
    )
    session = start(client, create(client, text))
    assert session["status"] == "red_flag" and session["pending_turn"] is None
    view = current(client, session)
    assert view["patient"]["urgency"] == "emergency"
    assert view["patient"]["transport"] == "medical_transport"
    post(
        client,
        f'/encounters/{session["encounter_id"]}/dialogue',
        dict(expected_revision=view["patient"]["revision"]),
        409,
    )


@pytest.mark.parametrize(
    "text",
    [
        "没有呼吸困难，也没有喉咙肿胀。",
        "否认意识不清或口唇发紫。",
        "呼吸困难：无。",
        "没有高热，只有少量局部水疱。",
    ],
)
def test_negated_or_limited_symptoms_do_not_become_positive(text):
    assert not any(hit["status"] == "present" for hit in scan_red_flags(text))


def test_new_danger_overrides_previous_negative_screen(client, monkeypatch):
    monkeypatch.setattr(
        d, "analyze", lambda session, patient: model_facts(session, ["skin"])
    )
    session = answer(client, start(client), safety=none_present())
    session = answer(client, session, "之前没有呼吸困难，但是现在喘不上气。")
    assert session["status"] == "red_flag"
    assert session["safety"]["airway"] == "present"
    post(
        client,
        f'/dialogues/{session["id"]}/messages',
        dict(expected_version=session["version"], text="继续问诊"),
        409,
    )


def test_unknown_screen_requires_human_review_not_false_clearance(client, monkeypatch):
    monkeypatch.setattr(
        d, "analyze", lambda *args: pytest.fail("Unknown safety must go to clinician")
    )
    screen = none_present()
    screen["airway"] = "unknown"
    session = answer(client, start(client), safety=screen)
    assert session["stop_reason"] == "risk_uncertain"
    view = current(client, session)
    payload = dict(
        expected_version=session["version"],
        expected_revision=view["patient"]["revision"],
        confirmed=True,
        note="医生已检查患者现场情况。",
        risk_review=screen,
    )
    post(client, f'/dialogues/{session["id"]}/review', payload, 409)
    payload["risk_review"] = none_present()
    assert (
        post(client, f'/dialogues/{session["id"]}/review', payload)["status"]
        == "reviewed"
    )
    assert "未知 / 未确认" in current(client, session)["patient"]["text"]


def test_two_rounds_without_new_information_stop_loop(client, monkeypatch):
    monkeypatch.setattr(d, "analyze", lambda session, patient: model_facts(session, []))
    session = answer(client, start(client), safety=none_present())
    session = answer(client, session, "嗯")
    assert (
        session["status"] == "needs_review" and session["stop_reason"] == "no_progress"
    )


@pytest.mark.parametrize(
    "reply", ["不知道", "我没注意。", "这个我不清楚", "不记得了", "不知道是否有关"]
)
def test_unknown_answer_is_preserved_and_moves_to_another_question(
    client, monkeypatch, reply
):
    def analyze(session, patient):
        result = model_facts(
            session, ["skin"] if session["rounds"] == 1 else ["contacts"]
        )
        result.update(
            next_field="contacts", question="症状与熬夜、活动或饮食有什么关系？"
        )
        return result

    monkeypatch.setattr(d, "analyze", analyze)
    session = answer(client, start(client), safety=none_present())
    assert session["current_field"] == "contacts"
    assert "有什么关系" not in session["messages"][-1]["text"]
    session = answer(client, session, reply)
    assert session["status"] == "active"
    assert session["current_field"] != "contacts"
    assert session["facts"]["contacts"]["status"] == "unknown"
    assert session["facts"]["contacts"]["quote"] == reply
    assert session["no_progress"] == 0
    assert "保留为未知" in session["messages"][-1]["text"]
    session = answer(client, session, "想不起来")
    assert session["status"] == "active"
    assert session["current_field"] not in session["deferred_fields"]
    assert session["facts"]["contacts"]["status"] == "unknown"


def test_all_other_fields_known_stops_with_unknowns_for_review(client, monkeypatch):
    def analyze(session, patient):
        result = model_facts(
            session,
            [k for k in FIELDS if k != "contacts"] if session["rounds"] == 1 else [],
        )
        result["next_field"] = "contacts"
        return result

    monkeypatch.setattr(d, "analyze", analyze)
    session = answer(client, start(client), safety=none_present())
    session = answer(client, session, "不知道")
    assert session["status"] == "needs_review"
    assert session["stop_reason"] == "unknowns_preserved"
    assert "患者表示无法回忆：不知道" in session["summary"]
    assert session["facts"]["contacts"]["status"] == "unknown"
    assert session["asked"]["contacts"] == 1


@pytest.mark.parametrize("review_first", [False, True])
def test_restart_preserves_unknown_answer_without_reasking(
    client, monkeypatch, review_first
):
    def analyze(session, patient):
        result = model_facts(session, [])
        result["next_field"] = "contacts"
        return result

    monkeypatch.setattr(d, "analyze", analyze)
    session = answer(client, start(client), safety=none_present())
    session = answer(client, session, "不知道")
    session = post(
        client,
        f'/dialogues/{session["id"]}/stop',
        dict(
            expected_version=session["version"],
            reason="user_stop",
            note="模拟医生接管。",
        ),
    )
    if review_first:
        person = current(client, session)["patient"]
        session = post(
            client,
            f'/dialogues/{session["id"]}/review',
            dict(
                expected_version=session["version"],
                expected_revision=person["revision"],
                confirmed=True,
                note="模拟医生复核，保留未知回答。",
                risk_review=none_present(),
            ),
        )
    restarted = start(client, current(client, session)["patient"])
    assert "contacts" in restarted["deferred_fields"]
    assert all(value == "unasked" for value in restarted["safety"].values())
    restarted = answer(client, restarted, safety=none_present())
    assert restarted["status"] == "active"
    assert restarted["current_field"] != "contacts"
    assert restarted["facts"]["contacts"]["status"] == "unknown"


def test_new_observation_can_replace_unknown_but_old_summary_cannot(client):
    session = start(client)
    initial = session["messages"][0]
    unknown = d.add_message(session, "user", "不知道", answers_field="contacts")
    fact = dict(status="unknown", quote="不知道", message_id=unknown["id"])
    session["facts"]["contacts"] = fact
    session["deferred_fields"]["contacts"] = dict(fact)
    d.merge_facts(
        session,
        {
            "contacts": dict(
                status="known", quote=initial["text"], message_id=initial["id"]
            )
        },
    )
    assert session["facts"]["contacts"]["status"] == "unknown"
    new = d.add_message(
        session, "user", "刚想起来，前一天用了新的沐浴露。", answers_field="history"
    )
    d.merge_facts(
        session,
        {"contacts": dict(status="known", quote=new["text"], message_id=new["id"])},
    )
    assert session["facts"]["contacts"]["quote"] == new["text"]
    assert "contacts" not in session["deferred_fields"]


def test_chief_complaint_correction_clears_deferred_fields(client, monkeypatch):
    def analyze(session, patient):
        result = model_facts(session, [])
        result["next_field"] = "contacts"
        return result

    monkeypatch.setattr(d, "analyze", analyze)
    session = answer(client, start(client), safety=none_present())
    session = answer(client, session, "不知道")
    assert session["deferred_fields"]
    session = answer(client, session, "我说的是咳嗽，没有皮损。", none_present())
    assert not session["deferred_fields"]
    assert session["routing"]["primary"] == "respiratory"
    assert session["retired_facts"][-1]["facts"]["contacts"]["status"] == "unknown"


def test_round_limit_stops_even_when_model_suggests_more_questions(client, monkeypatch):
    monkeypatch.setattr(
        d, "analyze", lambda session, patient: model_facts(session, ["skin"])
    )
    session = start(client)
    with e.db(True) as con:
        saved = e.get(con, "dialogue", session["id"])
        saved["rounds"] = 7
        e.put(con, "dialogue", saved)
    session = answer(client, session, safety=none_present())
    assert session["stop_reason"] == "round_limit"


def test_emergency_preempts_inflight_model_and_late_reply_cannot_resume(
    client, monkeypatch
):
    def delayed(session, patient):
        with e.db(True) as con:
            saved = e.get(con, "dialogue", session["id"])
            current_patient = e.get(con, "encounter", patient["id"])
            d.manual_stop(
                con, saved, current_patient, "red_flag", "airway", "现场发现呼吸困难。"
            )
        return model_facts(session, list(FIELDS))

    monkeypatch.setattr(d, "analyze", delayed)
    session = answer(client, start(client), safety=none_present())
    assert session["status"] == "red_flag"
    assert session["summary"] and session["pending_turn"] is None
    with e.db() as con:
        assert e.rows(con, "dialogue_turn")[0]["state"] == "superseded"


def test_repeated_message_key_does_not_repeat_model_or_user_turn(client, monkeypatch):
    calls = []

    def analyze(session, patient):
        calls.append(1)
        return model_facts(session, ["skin"])

    monkeypatch.setattr(d, "analyze", analyze)
    session = start(client)
    first = answer(client, session, safety=none_present(), key="same-turn")
    repeated = answer(client, session, safety=none_present(), key="same-turn")
    assert first["rounds"] == repeated["rounds"] == 1
    assert len(calls) == 1
    post(
        client,
        f'/dialogues/{session["id"]}/messages',
        dict(expected_version=session["version"], text="另一个过期回答"),
        409,
    )


def test_positive_signal_is_not_dropped_when_version_has_advanced(client, monkeypatch):
    monkeypatch.setattr(
        d, "analyze", lambda session, patient: model_facts(session, list(FIELDS))
    )
    old = start(client)
    ready = answer(client, old, safety=none_present())
    assert ready["status"] == "ready"
    stopped = answer(client, old, "现在呼吸困难。")
    assert stopped["status"] == "red_flag"


def test_uncertain_risk_can_preempt_ready_state_with_stale_version(client, monkeypatch):
    monkeypatch.setattr(
        d, "analyze", lambda session, patient: model_facts(session, list(FIELDS))
    )
    old = start(client)
    answer(client, old, safety=none_present())
    stopped = answer(client, old, "我不确定有没有呼吸困难。")
    assert (
        stopped["status"] == "needs_review"
        and stopped["stop_reason"] == "risk_uncertain"
    )


def test_positive_clause_outweighs_negation_and_unknown_screen(client):
    assert any(
        hit["status"] == "present" for hit in scan_red_flags("没有发热但呼吸困难。")
    )
    session = answer(client, start(client), "我现在呼吸困难。", {"airway": "unknown"})
    assert session["status"] == "red_flag" and session["safety"]["airway"] == "present"


def test_user_stop_is_immediate_and_persistent(client):
    session = start(client)
    stopped = post(
        client,
        f'/dialogues/{session["id"]}/stop',
        dict(
            expected_version=session["version"],
            reason="user_stop",
            note="停止问诊，医生接管。",
        ),
    )
    assert stopped["stop_reason"] == "user_stop" and not stopped["pending_turn"]
    assert current(client, session)["dialogue"]["status"] == "needs_review"


def test_positive_signal_during_clinician_review_enters_emergency(client):
    screen = none_present()
    screen["airway"] = "unknown"
    session = answer(client, start(client), safety=screen)
    view = current(client, session)
    screen["airway"] = "present"
    result = post(
        client,
        f'/dialogues/{session["id"]}/review',
        dict(
            expected_version=session["version"],
            expected_revision=view["patient"]["revision"],
            confirmed=True,
            note="医生复核发现呼吸困难。",
            risk_review=screen,
        ),
    )
    assert result["status"] == "red_flag"


def test_expiry_during_model_call_cannot_publish_ready_state(client, monkeypatch):
    def analyze(session, patient):
        with e.db(True) as con:
            saved = e.get(con, "dialogue", session["id"])
            saved["expires_at"] = e.deadline(-1)
            e.put(con, "dialogue", saved)
        return model_facts(session, list(FIELDS))

    monkeypatch.setattr(d, "analyze", analyze)
    session = answer(client, start(client), safety=none_present())
    assert session["stop_reason"] == "session_expired"


def test_inflight_turn_recovers_to_human_handoff_on_restart(client):
    session = start(client)
    with e.db(True) as con:
        person = e.get(con, "encounter", session["encounter_id"])
        queued = d.submit(con, session, person, "已核实风险排查。", none_present())
        assert queued["pending_turn"]
    e.initialize()
    assert current(client, session)["dialogue"]["stop_reason"] == "model_error"


def test_fact_extraction_requires_verbatim_patient_source_and_non_thinking(
    client, monkeypatch
):
    session = start(client)
    person = current(client, session)["patient"]
    first = session["messages"][0]
    result = dict(
        facts={
            "skin": dict(status="known", quote=first["text"], message_id=first["id"])
        },
        next_field="course",
        red_flags=[],
    )
    captured = []

    def request(req, **kwargs):
        captured.append(json.loads(req.data))
        return io.BytesIO(
            json.dumps(
                dict(
                    choices=[
                        dict(
                            finish_reason="stop",
                            message=dict(content=json.dumps(result)),
                        )
                    ],
                    model="test",
                )
            ).encode()
        )

    monkeypatch.setattr(d.urllib.request, "urlopen", request)
    monkeypatch.setattr(
        e,
        "settings",
        lambda: dict(
            DEEPSEEK_API_KEY="test",
            DEEPSEEK_MODEL="test",
            DEEPSEEK_BASE_URL="https://api.deepseek.com",
        ),
    )
    assert d.analyze(session, person)["thinking"] is False
    assert captured[0]["thinking"] == {"type": "disabled"}
    result["facts"]["skin"]["quote"] = "模型编造的症状"
    with pytest.raises(ValueError, match="verbatim"):
        d.valid_model_result(result, session)


def test_active_dialogue_invalidates_previous_plan_and_emergency_cannot_downgrade(
    client,
):
    person = create(client)
    post(
        client,
        "/runs",
        dict(encounter_id=person["id"], expected_revision=1, mode="fixture"),
        202,
    )
    old = client.get("/api/v1/encounters/" + person["id"]).json()["plan"]
    session = start(client, person)
    post(
        client,
        f'/plans/{old["id"]}/approval',
        dict(expected_version=old["version"]),
        409,
    )
    session = answer(client, session, "现在喘不上气。")
    patient = current(client, session)["patient"]
    payload = {
        key: patient[key]
        for key in [
            "name_alias",
            "age",
            "sex",
            "text",
            "needs",
            "urgency",
            "transport",
            "scenario_id",
        ]
    }
    payload.update(urgency="routine", expected_revision=patient["revision"])
    post(client, f'/encounters/{patient["id"]}/revisions', payload, 409)
    post(
        client,
        "/runs",
        dict(
            encounter_id=patient["id"],
            expected_revision=patient["revision"],
            mode="fixture",
        ),
        202,
    )
    assert current(client, session)["plan"]["disposition"] == "emergency"
