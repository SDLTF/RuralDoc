from ruraldoc.rag.case_retriever import CaseRetriever


def test_outcomes_are_not_indexed_and_current_article_is_excluded():
    records = [
        {"id": "a", "group_id": "article1", "input_text": "itchy red skin", "evidence_text": "pneumonia"},
        {"id": "b", "group_id": "article2", "input_text": "cough fever"},
        {"id": "c", "group_id": "article1", "input_text": "red skin rash"},
    ]
    index = CaseRetriever(records)
    assert index.search("pneumonia") == []
    assert index.search("itchy rash", exclude_groups={"article1"}) == []
    assert [x["id"] for x in index.search("cough")] == ["b"]


def test_exact_duplicates_and_same_article_do_not_fill_context():
    index = CaseRetriever([
        {"id": "a", "group_id": "g1", "input_text": "cough fever"},
        {"id": "b", "group_id": "g1", "input_text": "cough fever more"},
        {"id": "c", "group_id": "g2", "input_text": "cough fever other"},
    ])
    results = index.search("cough fever", 3)
    assert "a" not in [x["id"] for x in results]
    assert len({x["group_id"] for x in results}) == len(results)


def test_chinese_and_english_inputs_are_supported():
    index = CaseRetriever([
        {"id": "zh", "input_text": "宝宝咳嗽发热"},
        {"id": "en", "input_text": "itchy rash"},
    ])
    assert index.search("咳嗽")[0]["id"] == "zh"
    assert index.search("rash")[0]["id"] == "en"


def test_pilot_prompt_keeps_test_answer_out_of_both_arms():
    import importlib.util
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts/run_public_case_pilot.py"
    spec = importlib.util.spec_from_file_location("public_case_pilot", path)
    pilot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pilot)
    case = {"query": "current symptoms", "expected": "SECRET_TEST_ANSWER",
            "candidate_labels": ["A", "B", "C"], "base_evidence": [],
            "case_evidence": [{"id": "train-1", "source": "training",
                               "input_text": "past symptoms", "evidence_text": "past symptoms",
                               "outcome_label": "B"}]}
    baseline = pilot.make_messages(case, "baseline")
    augmented = pilot.make_messages(case, "with_cases")
    assert "SECRET_TEST_ANSWER" not in json.dumps(baseline + augmented)
    assert json.loads(baseline[1]["content"])["evidence"] == []
    assert json.loads(augmented[1]["content"])["evidence"][0]["outcome_label"] == "B"
