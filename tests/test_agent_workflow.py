"""Three-round agent redesign acceptance, using isolated synthetic records only."""
import io
import json
import uuid
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from app.server import app
from ruraldoc.plus import engine as e, care as c, dialogue as d
from ruraldoc.plus import agent_state as a, consultation as q, agent_review as ar
from ruraldoc.plus.longitudinal import next_time


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(e, "DB_PATH", tmp_path / "agents.db")
    with TestClient(app) as client:
        yield client


def post(client, path, body, expected=200):
    response = client.post("/api/v1" + path, json=body, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert response.status_code == expected, response.text
    return response.json()


def patient(client, **changes):
    return post(client, "/encounters", dict(name_alias="架构验收模拟患者", age=35, sex="男",
        text="双侧肘窝干燥瘙痒一周，没有同住者出现类似症状。", pregnancy_status="not_applicable",
        needs=["skin_exam", "emollient"], urgency="routine", transport="ordinary", **changes))


def view(client, p):
    return client.get("/api/v1/encounters/" + p["id"]).json()


def plan(client, p):
    post(client, "/runs", dict(encounter_id=p["id"], expected_revision=p["revision"], mode="fixture"), 202)
    result = view(client, p)
    assert result["run"]["state"] == "ready", result["run"]
    return result["plan"]


def accept(client, value, resource="emollient", expected=200, **extra):
    return post(client, f'/care/plans/{value["id"]}/actions/service-{resource}',
                dict(expected_version=value["version"], decision="accepted", note="医生核实当前行动适用条件。", **extra), expected)


def event(client, task, expected=200, **extra):
    body = dict(expected_version=task["version"], status="completed", note="模拟执行记录。", quantity=1)
    body.update(extra)
    return post(client, f'/care/tasks/{task["id"]}/events', body, expected)


def edit(client, p, **extra):
    body = dict(expected_revision=p["revision"], fact_id="history", label="既往背景",
                value="医生本次核实的既往背景。", status="known", source="clinician", scope="history")
    body.update(extra)
    return post(client, f'/care/encounters/{p["id"]}/facts', body)


def review(client, p):
    post(client, f'/care/encounters/{p["id"]}/quick-review', dict(expected_revision=p["revision"],
        confirmed=True, note="医生现场已核实当前风险与服务需求。", needs=p["needs"],
        safety={k: "absent" for k in view(client, p)["care"]["required_risks"]}))
    return view(client, p)["patient"]


def careplan(client, p, **extra):
    return post(client, f'/care/encounters/{p["id"]}/care-plans', dict(expected_revision=p["revision"],
        goal="观察并按时复查", population="模拟长期跟进患者", monitoring="记录医生指定的观察内容",
        interval_days=7, next_at=e.deadline(60), **extra), 201)


def test_changed_risk_blocks_old_task_and_stock_then_requires_explicit_manual_review(client):
    p = patient(client)
    accept(client, plan(client, p))
    t = view(client, p)["care"]["tasks"][0]
    p = edit(client, p, fact_id="new_risk", value="呼吸困难", scope="encounter")
    assert p["dialogue_guard"]["status"] == "red_flag"
    assert event(client, t, 409)["code"] == "TASK_REVIEW_REQUIRED"
    assert view(client, p)["care"]["tasks"][0]["requires_review"]
    with e.db() as con:
        assert e.get(con, "resource", "emollient")["quantity"] == 12
    p = post(client, f'/care/encounters/{p["id"]}/mode', dict(expected_revision=p["revision"], mode="manual", note="医生现场接管并独立评估。"))
    t = post(client, f'/care/tasks/{t["id"]}/review', dict(expected_version=t["version"], expected_revision=p["revision"], manual=True, note="已查看新增风险，医生明确确认此既有任务。"))
    assert event(client, t)["status"] == "completed"


def test_unknowns_bind_to_affected_actions_and_cannot_be_bypassed(client):
    p = patient(client)
    value = plan(client, p)
    with e.db(True) as con:
        value["rag"].update(mode="live", missing_information=["需核实处置相关背景"],
                            decision_gaps=[dict(index=0, resource_ids=["emollient"], acquisition="clinician_review")])
        value.update(c.contract(p, value["rag"], value))
        e.put(con, "plan", value)
    assert accept(client, value, expected=409)["code"] == "UNRESOLVED_ACTIONS"
    accepted = accept(client, value, resource="skin_exam")
    assert next(x for x in accepted["actions"] if x["id"] == "service-skin_exam")["status"] == "accepted"
    assert post(client, f'/plans/{value["id"]}/approval',dict(expected_version=accepted["version"]),409)["code"] == "UNRESOLVED_ACTIONS"


def test_unmapped_unknown_conservatively_blocks_every_service(client):
    p = patient(client)
    value = plan(client, p)
    with e.db(True) as con:
        value["rag"]["mode"] = "live"
        value.update(c.contract(p, value["rag"], value))
        e.put(con, "plan", value)
    assert accept(client, value, resource="skin_exam", expected=409)["code"] == "UNRESOLVED_ACTIONS"


def test_new_plan_reuses_active_task_and_preserves_progress(client):
    p = patient(client)
    accept(client, plan(client, p))
    t = event(client, view(client, p)["care"]["tasks"][0], status="in_progress")
    accept(client, plan(client, p))
    tasks = view(client, p)["care"]["tasks"]
    assert len(tasks) == 1 and tasks[0]["id"] == t["id"]
    assert tasks[0]["status"] == "in_progress" and tasks[0]["events"]


def test_completed_service_requires_explicit_repeat_and_is_idempotent(client):
    p = patient(client)
    accept(client, plan(client, p))
    original = event(client, view(client, p)["care"]["tasks"][0])
    value = plan(client, p)
    assert accept(client, value, expected=409)["code"] == "REPEAT_CONFIRMATION_REQUIRED"
    body = dict(expected_version=value["version"], decision="accepted", note="医生明确确认此次需要重复执行。", repeat_of=original["id"])
    headers = {"Idempotency-Key": str(uuid.uuid4())}
    endpoint = f'/api/v1/care/plans/{value["id"]}/actions/service-emollient'
    first = client.post(endpoint, json=body, headers=headers)
    again = client.post(endpoint, json=body, headers=headers)
    assert first.status_code == again.status_code == 200
    assert first.json() == again.json()
    assert len(view(client, p)["care"]["tasks"]) == 2


def test_wrong_action_decision_cannot_mark_service_verified(client):
    p = patient(client)
    value = plan(client, p)
    assert post(client, f'/care/plans/{value["id"]}/actions/service-emollient',
        dict(expected_version=value["version"], decision="verified", note="错误方式不能跳过确认。"),422)["code"] == "INVALID_ACTION_DECISION"


def test_stale_task_can_be_cancelled_without_reapproval(client):
    p = patient(client)
    accept(client, plan(client, p))
    t = view(client, p)["care"]["tasks"][0]
    edit(client, p)
    assert event(client, t, status="cancelled")["status"] == "cancelled"


def test_renew_task_requires_current_patient_review(client):
    p = patient(client)
    accept(client, plan(client, p))
    t = view(client, p)["care"]["tasks"][0]
    p = edit(client, p)
    body = dict(expected_version=t["version"], expected_revision=p["revision"], note="医生重新核实此行动条件。")
    post(client, f'/care/tasks/{t["id"]}/review',body,409)
    review(client, p)
    p = view(client, p)["patient"]
    t = post(client, f'/care/tasks/{t["id"]}/review',dict(body, expected_revision=p["revision"]))
    assert event(client, t)["status"] == "completed"


def test_history_is_attributed_unapplied_and_cross_patient_import_is_rejected(client):
    first = edit(client, patient(client))
    second = patient(client, patient_id=first["patient_id"])
    s = view(client, second)["care"]["agent_state"]
    assert s["history"][0]["encounter_id"] == first["id"]
    assert all(f["id"] != "history" for f in s["facts"])
    body = dict(expected_revision=second["revision"], source_encounter_id=first["id"], source_revision=first["revision"], fact_id="history", note="医生本次确认这项历史资料仍适用。")
    other = patient(client)
    post(client, f'/care/encounters/{other["id"]}/history',body,422)
    imported = post(client, f'/care/encounters/{second["id"]}/history',body)
    fact = next(f for f in imported["facts"] if f["id"] == "history")
    assert fact["confirmed"] and fact["history_origin"]["encounter_id"] == first["id"]


def test_followup_result_targets_current_visit_and_requires_plan_review(client):
    first = patient(client)
    cp = careplan(client, first)
    followup = view(client, first)["care"]["tasks"][0]
    current = patient(client, patient_id=first["patient_id"])
    s = post(client, f'/encounters/{current["id"]}/dialogue', dict(expected_revision=current["revision"], mode="fixture"))
    post(client, f'/dialogues/{s["id"]}/messages', dict(expected_version=s["version"],
        text="医生已逐项核实未见这些风险。", safety={k:"absent" for k in s["required_risks"]}),202)
    result = event(client, followup, note="家属反馈本周观察记录，等待医生核实。", source="family")
    assert result["encounter_id"] == current["id"] and result["origin_encounter_id"] == first["id"]
    assert not any(f["id"] == result["result_fact_id"] for f in view(client, first)["care"]["facts"])
    cp = view(client, current)["care"]["care_plans"][0]
    assert view(client, current)["dialogue"]["decision_state"]["phase"] == "handoff"
    assert view(client, current)["dialogue"]["decision_state"]["stale"]
    assert cp["review_state"] == "needs_review" and cp["proposed_next_at"]
    post(client, f'/care/care-plans/{cp["id"]}', dict(expected_version=cp["version"], status="active", note="尝试跳过结果核实。"),409)
    p = view(client, current)["patient"]
    p = edit(client, p, fact_id=result["result_fact_id"], label="随访结果", value="医生已核实本次反馈。", scope="encounter")
    cp = post(client, f'/care/care-plans/{cp["id"]}',dict(expected_version=cp["version"], status="active", note="已核实反馈，医生确认继续此计划。", next_at=cp["proposed_next_at"]))
    assert cp["review_state"] == "reviewed"


def test_fixed_schedule_retains_anchor_after_delayed_followup():
    p = dict(interval_days=7,next_at="2026-11-01T08:00:00+00:00",schedule_basis="fixed")
    assert next_time(p,"2026-11-10T10:00:00+00:00") == "2026-11-15T08:00:00+00:00"
    p["schedule_basis"] = "completion"
    assert next_time(p,"2026-11-10T10:00:00+00:00") == "2026-11-17T10:00:00+00:00"


def test_editing_care_plan_preserves_in_progress_followup(client):
    p = patient(client)
    cp = careplan(client,p)
    t = event(client,view(client,p)["care"]["tasks"][0],status="in_progress")
    post(client,f'/care/care-plans/{cp["id"]}',dict(expected_version=cp["version"],status="active",note="医生调整监测内容。",monitoring="新的监测记录要求"))
    tasks=view(client,p)["care"]["tasks"]
    assert len(tasks)==1 and tasks[0]["id"]==t["id"] and tasks[0]["status"]=="in_progress"


def test_independent_review_failure_blocks_action(client, monkeypatch):
    monkeypatch.setattr(ar,"review",lambda *args: dict(status="unavailable",findings=[],mode="independent_model",error="模拟服务不可用"))
    p=patient(client)
    value=plan(client,p)
    assert accept(client,value,expected=409)["code"]=="AGENT_REVIEW_REQUIRED"


def test_late_reviewer_cannot_commit_after_patient_revision(client, monkeypatch):
    def late(p, value, care_plans):
        with e.db(True) as con:
            current=e.get(con,"encounter",p["id"])
            current["revision"]+=1
            e.put(con,"encounter",current)
        return dict(status="reviewed",findings=[])
    monkeypatch.setattr(ar,"review",late)
    p=patient(client)
    post(client,"/runs",dict(encounter_id=p["id"],expected_revision=p["revision"],mode="fixture"),202)
    result=view(client,p)
    assert result["run"]["state"]=="superseded" and result["plan"] is None


def test_reviewer_rejects_unknown_targets_with_one_bounded_retry(client,monkeypatch):
    p=patient(client)
    value=plan(client,p)
    value["rag"]["mode"]="live"
    calls=[]
    def response(req,**kwargs):
        calls.append(req)
        return io.BytesIO(json.dumps({"choices":[{"message":{"content":json.dumps({"findings":[dict(code="contradiction",severity="blocking",target_id="invented",message="虚构目标",fact_ids=[],evidence_ids=[])]})}}]}).encode())
    monkeypatch.setattr("urllib.request.urlopen",response)
    result=ar.review(p,value)
    assert result["status"]=="unavailable" and len(calls)==2


def test_clinician_confirmed_fact_is_not_overwritten_by_model():
    original=dict(status="known",quote="医生确认的记录",message_id="m1",clinician_confirmed=True)
    session=dict(facts={"history":original},messages=[dict(id="m1",role="user",text=original["quote"]),dict(id="m2",role="user",text="不同的新回答")],deferred_fields={})
    d.merge_facts(session,{"history":dict(status="known",quote="不同的新回答",message_id="m2")})
    assert session["facts"]["history"]==original and session["fact_conflicts"][0]["field"]=="history"


def test_live_interview_runs_extraction_then_gap_planning(client,monkeypatch):
    calls=[]
    monkeypatch.setattr(e,"settings",lambda:dict(DEEPSEEK_API_KEY="test",DEEPSEEK_MODEL="stub",DEEPSEEK_BASE_URL="https://invalid.test"))
    def response(req,**kwargs):
        payload=json.loads(req.data)
        calls.append(payload)
        info=json.loads(payload["messages"][1]["content"])
        if "user_messages" in info:
            msg=info["user_messages"][0]
            content=dict(facts={"skin":dict(status="known",quote=msg["text"],message_id=msg["id"])},next_field="course",question="何时开始？",red_flags=[])
        else:
            content=dict(hypotheses=[],gaps=[dict(field="course",kind="general",reason="了解起病与进展后确定下一步核实内容",question="最早什么时候开始不舒服？",acquisition="patient",affected_candidates=[],action_ids=[],evidence_ids=[])],stop_suggestion="continue")
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(content)),finish_reason="stop")])).encode())
    monkeypatch.setattr("urllib.request.urlopen",response)
    p=patient(client)
    s=post(client,f'/encounters/{p["id"]}/dialogue',dict(expected_revision=p["revision"],mode="live"))
    post(client,f'/dialogues/{s["id"]}/messages',dict(expected_version=s["version"],text="已逐项核实未见这些情况。",safety={k:"absent" for k in s["required_risks"]}),202)
    s=view(client,p)["dialogue"]
    assert len(calls)==2 and s["status"]=="active"
    assert s["decision_state"]["mode"]=="live" and s["current_field"]=="course"
    assert s["messages"][-1]["purpose"]=="了解起病与进展后确定下一步核实内容"


def test_planner_cannot_invent_facts_or_candidate_evidence(client):
    p=patient(client)
    s=post(client,f'/encounters/{p["id"]}/dialogue',dict(expected_revision=p["revision"],mode="fixture"))
    retrieval=e.retrieve(p,[])
    code=retrieval["allowed_codes"][0]
    bad=dict(hypotheses=[dict(code=code,supporting_fact_ids=["imaginary"],opposing_fact_ids=[],evidence_ids=[retrieval["evidence"][0]["id"]],rationale="模拟判断")],gaps=[],stop_suggestion="review")
    with pytest.raises(ValueError): q.validate(bad,s,retrieval)


def test_all_deferred_information_is_handed_off_without_reasking(client):
    p=patient(client)
    s=post(client,f'/encounters/{p["id"]}/dialogue',dict(expected_revision=p["revision"],mode="fixture"))
    s["deferred_fields"]={k:dict(quote="不知道") for k in s["fields"]}
    assert q.next_gap(s) is None
    assert all(g["acquisition"]=="clinician_review" for g in q.base_gaps(s))


def test_selected_dependencies_allow_unrelated_edit_after_patient_review(client):
    p = edit(client, patient(client), fact_id="skin", value="医生已核实本次皮肤表现。", scope="encounter")
    p = review(client, p)
    value = plan(client, p)
    with e.db(True) as con:
        value["rag"]["action_dependencies"] = [dict(resource_id="emollient", fact_ids=["skin"])]
        value.update(c.contract(p, value["rag"], value))
        e.put(con, "plan", value)
    accept(client, value)
    t = view(client, p)["care"]["tasks"][0]
    assert t["dependency_snapshot"]["scope"] == "selected"
    p = edit(client, p, value="新增无关的既往背景。")
    assert event(client, t, 409)["code"] == "TASK_REVIEW_REQUIRED"
    p = review(client, p)
    assert not view(client, p)["care"]["tasks"][0]["requires_review"]
    p = edit(client, p, fact_id="skin", value="本次表现已更正，需要重新确认行动。", scope="encounter")
    review(client, p)
    assert event(client, t, 409)["code"] == "TASK_REVIEW_REQUIRED"


def test_legacy_execution_becomes_visible_task_and_requires_repeat(client):
    p = patient(client)
    value = plan(client, p)
    post(client, f'/plans/{value["id"]}/approval', dict(expected_version=value["version"]))
    post(client, "/care-executions", dict(plan_id=value["id"], note="医生记录既有整体执行。"))
    tasks = view(client, p)["care"]["tasks"]
    assert len(tasks) == len(value["local"]) and all(t["status"] == "completed" for t in tasks)
    original = next(t for t in tasks if t["resource_id"] == "emollient")
    assert original["owner"] == "旧版整体执行记录"
    with e.db(True) as con:
        a.materialize_executions(con)
        assert e.get(con, "resource", "emollient")["quantity"] == 11
    value = plan(client, p)
    assert accept(client, value, expected=409)["code"] == "REPEAT_CONFIRMATION_REQUIRED"
    accept(client, value, repeat_of=original["id"])
    assert len(view(client, p)["care"]["tasks"]) == len(tasks) + 1


def test_late_reviewer_cannot_commit_after_care_goal_change(client, monkeypatch):
    p = patient(client)
    cp = careplan(client, p)
    def late(*args):
        with e.db(True) as con:
            current = e.get(con, "care_plan", cp["id"])
            current.update(goal="已更正的照护目标", version=current["version"] + 1)
            e.put(con, "care_plan", current)
        return dict(status="reviewed", findings=[])
    monkeypatch.setattr(ar, "review", late)
    post(client, "/runs", dict(encounter_id=p["id"], expected_revision=p["revision"], mode="fixture"), 202)
    assert view(client, p)["run"]["state"] == "superseded"


def test_dependency_mapping_rejects_invented_fact_ids():
    content = dict(candidates=[], missing_information=[], summary="说明",
                   action_dependencies=[dict(resource_id="skin_exam", fact_ids=["invented"])])
    with pytest.raises(e.ModelValidationError) as error:
        e.validate_model_output(dict(choices=[dict(message=dict(content=json.dumps(content)))]),
            dict(allowed_codes=[], evidence=[], fact_ids=["complaint"]))
    assert any(i["code"] == "DEPENDENCY_STRUCTURE" for i in error.value.issues)


def test_objective_action_gap_hands_off_while_general_questions_remain(client):
    p = patient(client)
    s = post(client, f'/encounters/{p["id"]}/dialogue', dict(expected_revision=p["revision"], mode="fixture"))
    s["facts"] = {key:dict(status="known",quote="合成记录") for key in ("course", "skin")}
    s["decision_state"] = dict(mode="live",stop_suggestion="objective",gaps=[
        dict(field="medications",kind="action",action_ids=["emollient"],acquisition="record",
             reason="核实处置相关记录",question="记录待医生查看")])
    assert q.phase(s) == "focused" and q.next_gap(s)
    assert q.stop_reason(s) == "objective_required"
    s["fact_conflicts"] = [dict(field="skin")]
    assert q.stop_reason(s) == "fact_conflict"
