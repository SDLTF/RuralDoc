"""Multi-specialty workflows, correction handling, population and risk boundaries."""

import uuid
import pytest
from fastapi.testclient import TestClient
from app.server import app
from ruraldoc.plus import engine as e, dialogue as d
from ruraldoc.plus.data import SCENARIOS, RESOURCES, LABELS
from ruraldoc.plus.specialty_packs import PACKS, CARDS
from ruraldoc.plus.clinical_routing import route, fields_for
from ruraldoc.plus.dialogue_rules import FLAG_IDS
from ruraldoc.plus.dialogue_rules import scan_red_flags
from ruraldoc.plus.interview_language import patient_question
from ruraldoc.plus.interview_language import unknown_answer


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(e, "DB_PATH", tmp_path / "multi.db")
    from ruraldoc.plus import consultation
    monkeypatch.setattr(consultation, "plan_turn", lambda session, patient, retrieval: consultation.rule_plan(session, retrieval))
    with TestClient(app) as c:
        yield c


def post(c, path, data, status=200):
    r = c.post(
        "/api/v1" + path, json=data, headers={"Idempotency-Key": str(uuid.uuid4())}
    )
    assert r.status_code == status, r.text
    return r.json()


def create(c, specialty="respiratory", **changes):
    scenario = next(
        s
        for s in SCENARIOS
        if s["id"] == ("tinea" if specialty == "dermatology" else "multi_" + specialty)
    )
    body = {k: scenario[k] for k in ("name_alias", "age", "sex", "text", "needs")}
    body.update(
        urgency="routine", transport="ordinary", pregnancy_status="not_applicable"
    )
    body.update(changes)
    return post(c, "/encounters", body)


def view(c, person):
    return c.get("/api/v1/encounters/" + person["id"]).json()


def start(c, person):
    return post(
        c,
        f'/encounters/{person["id"]}/dialogue',
        dict(expected_revision=person["revision"], mode="fixture"),
    )


def answer(c, person, session, text, safety=None):
    post(
        c,
        f'/dialogues/{session["id"]}/messages',
        dict(expected_version=session["version"], text=text, safety=safety or {}),
        202,
    )
    return view(c, person)["dialogue"]


FEATURE_ANSWERS = {
    "respiratory": "主要是干咳，没有痰，夜间稍多。",
    "digestive": "肚脐周围隐痛，程度中等，水样便每天三次。",
    "cardiology": "感觉心跳变快，每次两分钟，与喝咖啡有关，未测心率。",
    "neurology": "左侧头部胀痛，不是旋转感，能正常走路。",
    "urology": "排尿灼热，每天八次，尿液颜色正常。",
    "orthopaedics": "腰部局限性疼痛，不向腿部放射，弯腰时明显。",
    "ent": "主要咽部疼痛，两侧鼻塞，没有声音改变。",
    "dermatology": "小腿环形红斑，边缘有脱屑，中央变淡。",
    "endocrinology": "每天喝水比以前多，排尿增加，食欲正常，未做过相关检查。",
    "rheumatology": "双手小关节对称肿胀，早晨僵硬半小时，活动后减轻。",
    "ophthalmology": "双眼干涩和异物感，没有分泌物或视力变化。",
    "dentistry": "右侧后牙疼，遇冷水诱发，没有面颊肿胀。",
    "gynaecology": "月经开始时下腹隐痛，没有异常出血或分泌物变化，已确认未怀孕。",
    "mental_health": "担心持续一个月，每天出现，工作注意力下降。",
}


@pytest.mark.parametrize("specialty", [p["id"] for p in PACKS])
def test_each_pack_interview_evidence_and_referral_complete(client, specialty):
    person = create(client, specialty)
    session = start(client, person)
    assert session["status"] == "active", session
    assert specialty in session["routing"]["specialties"]
    session = answer(
        client,
        person,
        session,
        "已核实所列危险信号。",
        {k: "absent" for k in session["required_risks"]},
    )
    responses = dict(
        course="三天前开始，间歇出现，目前没有加重。",
        symptoms="没有其他伴随不适，日常活动基本正常。",
        medications="没有用药，也没有已知药物过敏。",
        contacts="近期没有新接触或外伤，作息饮食没有变化。",
        history="没有相关既往史或慢性病，没有免疫抑制；不涉及妊娠。",
    )
    for _ in range(8):
        if session["status"] != "active":
            break
        field = session["current_field"]
        text = (
            FEATURE_ANSWERS[specialty]
            if field == "skin" or field.startswith("features_")
            else responses[field]
        )
        session = answer(client, person, session, text)
    assert session["status"] == "ready", (
        specialty,
        session.get("stop_reason"),
        session.get("facts"),
    )
    person = view(client, person)["patient"]
    post(
        client,
        f'/dialogues/{session["id"]}/review',
        dict(
            expected_version=session["version"],
            expected_revision=person["revision"],
            confirmed=True,
            note="模拟医生复核原话与所选检查需求。",
            confirmed_needs=person["needs"],
        ),
    )
    person = view(client, person)["patient"]
    post(
        client,
        "/runs",
        dict(
            encounter_id=person["id"],
            expected_revision=person["revision"],
            mode="fixture",
        ),
        202,
    )
    result = view(client, person)
    assert result["run"]["state"] == "ready", result["run"]
    plan = result["plan"]
    assert plan["rag"]["candidates"]
    evidence = {item["id"]: item for item in plan["rag"]["evidence"]}
    for candidate in plan["rag"]["candidates"]:
        assert candidate["evidence_ids"]
        assert all(
            candidate["code"] in evidence[ref]["codes"]
            for ref in candidate["evidence_ids"]
        )
    assert plan["disposition"] == "refer", plan
    approved = post(
        client,
        f'/plans/{plan["id"]}/approval',
        dict(expected_version=plan["version"], target_id=plan["target_id"]),
    )
    referral = post(client, "/referrals", dict(plan_id=approved["id"]), 201)
    for action in ("accept", "depart", "arrive", "complete"):
        referral = post(
            client,
            f'/referrals/{referral["id"]}/events',
            dict(
                expected_version=referral["version"],
                action=action,
                note="模拟接收与交接已核实。",
                contact="模拟院区接收方",
            ),
        )
    assert referral["status"] == "completed"


def test_correction_retires_old_facts_and_changes_questions(client):
    person = create(client, "dermatology")
    session = start(client, person)
    session = answer(
        client,
        person,
        session,
        "已核实排查。",
        {k: "absent" for k in session["required_risks"]},
    )
    old_facts = session["facts"]
    assert old_facts
    session = answer(
        client,
        person,
        session,
        "我说的是咳嗽，没有皮损。",
        {k: "absent" for k in FLAG_IDS},
    )
    assert session["routing"]["specialties"] == ["respiratory"]
    assert session["retired_facts"][-1]["facts"] == old_facts
    assert "skin" not in session["facts"]
    assert "皮损" not in session["messages"][-1]["text"]
    assert not any(
        c["code"].startswith("D") for c in session["retrieval_preview"]["candidates"]
    )


def test_mixed_complaints_keep_both_routes_and_negative_symptoms(client):
    person = create(client, text="咳嗽一周，饭后有反酸，没有皮疹。")
    session = start(client, person)
    assert set(session["routing"]["specialties"]) == {"respiratory", "digestive"}
    assert (
        "features_respiratory" in session["fields"]
        and "features_digestive" in session["fields"]
    )
    assert any(
        o["specialty"] == "dermatology" and o["status"] == "absent"
        for o in session["routing"]["observations"]
    )
    retrieval = e.retrieve(person, [])
    assert "G002" in retrieval["allowed_codes"]
    assert not any(code.startswith("D") for code in retrieval["allowed_codes"])


def test_denied_sputum_does_not_erase_cough_route(client):
    person = create(client, text="一直在咳嗽")
    session = start(client, person)
    session = answer(
        client,
        person,
        session,
        "没有咳痰",
        {k: "absent" for k in session["required_risks"]},
    )
    assert session["routing"]["primary"] == "respiratory"
    assert not session["routing_history"]


def test_normal_feature_answer_preserves_existing_facts(client):
    person = create(client, text="咳嗽已有三天。")
    session = start(client, person)
    session = answer(
        client,
        person,
        session,
        "已核实排查。",
        {k: "absent" for k in session["required_risks"]},
    )
    session = answer(client, person, session, "三天前开始，目前没有加重。")
    prior = session["facts"]["course"]
    session = answer(client, person, session, "主要是干咳，没有痰，夜间稍多。")
    assert session["facts"]["course"] == prior
    assert not session["retired_facts"]


@pytest.mark.parametrize(
    "changes",
    [
        dict(age=8),
        dict(pregnancy_status="pregnant"),
        dict(pregnancy_status="possible"),
        dict(text="怀孕十二周，咳嗽三天。"),
    ],
)
def test_special_populations_cannot_use_adult_rag(client, changes):
    person = create(client, **changes)
    session = start(client, person)
    assert session["stop_reason"] == "special_population"
    person = view(client, person)["patient"]
    result = post(
        client,
        "/runs",
        dict(
            encounter_id=person["id"],
            expected_revision=person["revision"],
            mode="fixture",
        ),
        409,
    )
    assert result["code"] == "SPECIAL_POPULATION_REVIEW"


@pytest.mark.parametrize(
    "text",
    [
        "突然剧烈腹痛，现在非常难受。",
        "胸痛伴冷汗，一直不缓解。",
        "突然口齿不清，右侧无力。",
        "突然剧烈头痛，和以往不同。",
        "腰痛并且会阴麻木。",
        "眼睛突然看不见。",
        "我现在想伤害自己。",
    ],
)
def test_cross_specialty_red_flags_stop_before_model(client, text):
    person = create(client, text=text)
    session = start(client, person)
    assert session["status"] == "red_flag", session
    assert view(client, person)["patient"]["urgency"] == "emergency"


def test_coughing_blood_requires_assessment_without_false_emergency_diagnosis(client):
    person = create(client, text="咳嗽三天，今天出现咳血。")
    session = start(client, person)
    assert session["stop_reason"] == "clinical_assessment"
    assert session["status"] == "needs_review"
    assert view(client, person)["patient"]["urgency"] == "urgent"


@pytest.mark.parametrize(
    "text",
    [
        "经常熬夜，心脏时不时出现间歇性疼痛",
        "心脏那边疼",
        "心口偶尔痛",
        "胸口有点疼",
        "左胸时不时刺痛",
    ],
)
def test_colloquial_chest_pain_uses_existing_assessment_gate(client, monkeypatch, text):
    monkeypatch.setattr(d, "analyze", lambda *args: pytest.fail("胸部不适先由现场评估"))
    person = create(client, text=text, age=19)
    session = start(client, person)
    assert session["routing"]["primary"] == "cardiology"
    assert "cardiac" in session["required_risks"]
    assert session["routing"]["current_complaint"] == text
    assert "具体在胸口哪个位置" in session["fields"]["features_cardiology"]["question"]
    assert session["status"] == "needs_review"
    assert session["stop_reason"] == "clinical_assessment"
    assert view(client, person)["patient"]["urgency"] == "urgent"
    assert view(client, person)["patient"]["transport"] == "ordinary"
    assert not session.get("retrieval_preview", {}).get("candidates")
    assert "核实胸口具体不适位置" in session["messages"][-1]["text"]


@pytest.mark.parametrize("text", ["心脏那边疼，伴冷汗。", "心口痛一直不缓解。"])
def test_colloquial_chest_pain_with_danger_stops_immediately(client, text):
    session = start(client, create(client, text=text))
    assert session["status"] == "red_flag"
    assert session["safety"]["cardiac"] == "present"


def test_old_reviewed_summary_keeps_unknown_and_gets_chest_assessment(client):
    complaint = "经常熬夜，心脏时不时出现间歇性疼痛"
    person = create(
        client,
        age=19,
        text=(
            "动态问诊摘要（演示医生已复核）\n当前主诉："
            + complaint
            + "\n病程与变化：一周前开始，每次五分钟，最近减少。\n诱因与接触：未知 / 未确认"
        ),
    )
    with e.db(True) as con:
        saved = e.get(con, "encounter", person["id"])
        saved["clinical_state"] = dict(
            routing=dict(status="unconfirmed", current_complaint=complaint),
            facts={
                "contacts": dict(
                    status="unknown", quote="不知道", message_id="synthetic-old-message"
                )
            },
        )
        e.put(con, "encounter", saved)
    session = start(client, person)
    assert session["routing"]["primary"] == "cardiology"
    assert session["stop_reason"] == "clinical_assessment"
    assert session["facts"]["contacts"]["quote"] == "不知道"
    assert session["facts"]["contacts"]["status"] == "unknown"
    assert session["asked"].get("contacts", 0) == 0
    assert "cardiac" in session["required_risks"]


@pytest.mark.parametrize(
    "text",
    ["没有心脏那边疼。", "以前心口痛。", "我爸爸心口痛。", "不确定是不是心脏那边疼。"],
)
def test_denied_past_other_person_or_uncertain_chest_pain_is_not_positive(text):
    assert "cardiology" not in route(text)["specialties"]
    assert not any(hit["status"] == "present" for hit in scan_red_flags(text))


@pytest.mark.parametrize(
    "proposed",
    [
        "这种心脏部位的间歇性疼痛与熬夜、活动、情绪或饮食等有什么关系？",
        "你觉得是不是熬夜导致的？",
        "你认为诱因是什么？",
        "与运动是否有关？",
        "最近一次在做什么？后来怎样了？",
    ],
)
def test_abstract_model_question_falls_back_to_concrete_recall(proposed):
    fallback = "最近一次不舒服开始时，你正在做什么？想不起来也没关系。"
    assert patient_question(proposed, fallback) == fallback


def test_observation_based_followup_is_kept():
    question = "当时停下来休息后，疼痛有没有变化？"
    assert patient_question(question, "模板问题？") == question


@pytest.mark.parametrize("text", ["不知道，没有注意过。", "我没注意过这个", "没注意过"])
def test_natural_unknown_answers(text):
    assert unknown_answer(text)


@pytest.mark.parametrize(
    "text", ["没有", "不知道原因，但走路时明显", "没注意时间，咳嗽已经一周了"]
)
def test_unknown_word_does_not_discard_other_observations(text):
    assert not unknown_answer(text)


def test_question_cannot_force_skin_complaint_into_cough_session(client):
    session = start(client, create(client))
    with pytest.raises(ValueError, match="chief complaint"):
        d.valid_model_result(
            dict(
                facts={},
                red_flags=[],
                next_field="course",
                question="你的皮疹从什么时候开始？",
            ),
            session,
        )


def test_pack_references_and_identifiers_are_consistent():
    services = {r["id"] for r in RESOURCES}
    assert len(PACKS) == 14
    assert sum(len(p["complaints"]) for p in PACKS[:8]) == 24
    for p in PACKS:
        assert set(p["services"]) <= services
        assert set(p["risks"]) <= FLAG_IDS
        assert not p["clinically_validated"]
        for c in p["cards"]:
            assert c["code"] in LABELS and c["source"].startswith("https://www.nhs.uk/")
    assert len(CARDS) == len({c["code"] for p in PACKS for c in p["cards"]})


@pytest.mark.parametrize(
    "specialty,phrase,expected_code",
    [
        ("respiratory", "咳嗽", "R001"),
        ("respiratory", "咳痰", "R001"),
        ("respiratory", "喘息", "R002"),
        ("digestive", "肚子疼", "G001"),
        ("digestive", "腹泻", "G001"),
        ("digestive", "反酸", "G002"),
        ("cardiology", "胸痛", "C002"),
        ("cardiology", "心慌", "C001"),
        ("cardiology", "血压高", "C003"),
        ("neurology", "头痛", "N001"),
        ("neurology", "天旋地转", "N003"),
        ("neurology", "手麻", "N004"),
        ("urology", "尿痛", "U001"),
        ("urology", "尿频", "U001"),
        ("urology", "血尿", "U002"),
        ("orthopaedics", "腰痛", "O001"),
        ("orthopaedics", "膝盖疼", "O003"),
        ("orthopaedics", "崴脚", "O004"),
        ("ent", "嗓子疼", "E001"),
        ("ent", "耳朵疼", "E002"),
        ("ent", "鼻塞", "E003"),
        ("dermatology", "环形红斑伴脱屑", "D010"),
        ("dermatology", "皮肤干燥瘙痒", "D008"),
        ("dermatology", "色素痣颜色深浅不均", "D001"),
        ("endocrinology", "一直口渴", "M001"),
        ("endocrinology", "怕热", "M002"),
        ("rheumatology", "晨僵", "F001"),
        ("rheumatology", "多关节肿痛", "F001"),
        ("ophthalmology", "眼红", "V001"),
        ("ophthalmology", "眼干", "V002"),
        ("dentistry", "牙痛", "T001"),
        ("dentistry", "牙龈肿", "T002"),
        ("gynaecology", "痛经", "W001"),
        ("gynaecology", "白带异常", "W002"),
        ("mental_health", "焦虑", "P001"),
        ("mental_health", "情绪低落", "P002"),
    ],
)
def test_complaint_entries_reach_relevant_evidence(specialty, phrase, expected_code):
    text = phrase + "已有三天，目前没有明显变化。"
    assert specialty in route(text)["specialties"]
    retrieval = e.retrieve(dict(id="synthetic", text=text), [])
    assert expected_code in retrieval["allowed_codes"], retrieval["allowed_codes"]


@pytest.mark.parametrize(
    "text,expected,irrelevant",
    [
        ("喘息已经三天", "喘息", "干咳"),
        ("血压高已有一周", "血压", "心跳"),
        ("手麻已有一周", "麻木", "头晕"),
    ],
)
def test_questions_follow_specific_complaint(text, expected, irrelevant):
    routing = route(text)
    fields = fields_for(dict(initial_text=text, routing=routing))
    question = fields["features_" + routing["primary"]]["question"]
    assert expected in question and irrelevant not in question


def test_injury_red_flag_and_negation(client):
    session = start(client, create(client, text="崴脚以后脚麻木，而且受伤部位发青。"))
    assert session["status"] == "red_flag"
    session = start(client, create(client, text="崴脚以后没有脚麻木，没有局部发冷。"))
    assert session["status"] == "active"
