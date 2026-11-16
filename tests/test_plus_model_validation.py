"""Regressions for invalid model citations and the bounded correction request."""

import copy
import io
import json

import pytest

from ruraldoc.plus import engine as e


@pytest.fixture
def context(monkeypatch):
    monkeypatch.setattr(
        e,
        "settings",
        lambda: dict(
            DEEPSEEK_API_KEY="test-secret-never-persist",
            DEEPSEEK_MODEL="test-model",
            DEEPSEEK_BASE_URL="https://api.deepseek.com",
        ),
    )
    patient = dict(
        age=33, sex="未知", text="模拟信息不足病例，皮肤瘙痒，需要进一步问诊。"
    )
    retrieval = dict(
        allowed_codes=["D008", "D011"],
        evidence=[
            dict(id="local-eczema", codes=["D008", "D011"]),
            dict(id="kg-D011", codes=["D011"]),
        ],
    )
    valid = dict(
        candidates=[
            dict(
                code="D008",
                reason="信息不足，湿疹需进一步鉴别。",
                evidence_ids=["local-eczema"],
            )
        ],
        missing_information=["皮损形态与病程"],
        summary="补充问诊后进一步鉴别。",
    )
    return patient, retrieval, valid


def raw_response(content, finish="stop"):
    return dict(
        id="mock-response",
        model="test-model",
        usage={"total_tokens": 100},
        choices=[
            dict(
                finish_reason=finish,
                message=dict(
                    content=(
                        content if isinstance(content, str) else json.dumps(content)
                    ),
                    reasoning_content="",
                ),
            )
        ],
    )


def provider(monkeypatch, responses):
    payloads = []

    def request(req, **kwargs):
        payloads.append(json.loads(req.data))
        assert len(payloads) <= len(responses), "Unexpected extra model request"
        return io.BytesIO(json.dumps(responses[len(payloads) - 1]).encode())

    monkeypatch.setattr(e.urllib.request, "urlopen", request)
    return payloads


def test_reproduced_cross_disease_citation_is_corrected_once(context, monkeypatch):
    patient, retrieval, valid = context
    invalid = copy.deepcopy(valid)
    invalid["candidates"][0]["evidence_ids"].append("kg-D011")
    payloads = provider(monkeypatch, [raw_response(invalid), raw_response(valid)])
    progress = []
    result = e.generate(patient, retrieval, "live", on_repair=progress.append)
    assert len(payloads) == 2
    assert all(p["thinking"] == {"type": "disabled"} for p in payloads)
    mapping = json.loads(payloads[0]["messages"][1]["content"])["candidate_evidence"]
    assert mapping["D008"] == ["local-eczema"]
    assert mapping["D011"] == ["local-eczema", "kg-D011"]
    assert progress[0][0]["code"] == "CITATION_CODE_MISMATCH"
    assert "CITATION_CODE_MISMATCH" in payloads[1]["messages"][-1]["content"]
    assert payloads[1]["messages"][-2]["role"] == "assistant"
    assert result["repair_count"] == 1
    assert result["mode"] == "live"
    assert result["candidates"][0]["evidence_ids"] == ["local-eczema"]
    assert (
        result["validation_attempts"][0]["issues"][0]["path"]
        == "candidates[0].evidence_ids[1]"
    )
    assert result["validation_attempts"][1]["issues"] == []
    assert "test-secret-never-persist" not in json.dumps(result)


def test_repeat_invalid_citation_fails_without_dropping_or_replacing_it(
    context, monkeypatch
):
    patient, retrieval, valid = context
    valid["candidates"][0]["evidence_ids"] = ["kg-D011"]
    payloads = provider(monkeypatch, [raw_response(valid), raw_response(valid)])
    with pytest.raises(e.WorkflowError) as raised:
        e.generate(patient, retrieval, "live")
    assert len(payloads) == 2
    assert raised.value.code == "MODEL_INVALID_OUTPUT"
    assert "自动纠正一次" in raised.value.message
    attempts = raised.value.details["attempts"]
    assert len(attempts) == 2
    assert all(a["issues"][0]["code"] == "CITATION_CODE_MISMATCH" for a in attempts)
    assert "test-secret-never-persist" not in json.dumps(attempts)


@pytest.mark.parametrize("first", ["not-json", "[]", "null", '{"candidates":'])
def test_bad_json_is_corrected(context, monkeypatch, first):
    patient, retrieval, valid = context
    provider(monkeypatch, [raw_response(first), raw_response(valid)])
    result = e.generate(patient, retrieval, "live")
    assert result["repair_count"] == 1


def test_truncated_output_is_not_published_even_if_json_parses(context, monkeypatch):
    patient, retrieval, valid = context
    payloads = provider(
        monkeypatch, [raw_response(valid, "length"), raw_response(valid)]
    )
    result = e.generate(patient, retrieval, "live")
    assert result["validation_attempts"][0]["issues"][0]["code"] == "TRUNCATED_OUTPUT"
    assert payloads[1]["max_tokens"] > payloads[0]["max_tokens"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("code", []),
        ("evidence_ids", [{}]),
        ("evidence_ids", []),
        ("reason", None),
    ],
)
def test_malformed_candidate_fields_produce_specific_validation_errors(
    context, field, value
):
    _, retrieval, valid = context
    valid["candidates"][0][field] = value
    with pytest.raises(e.ModelValidationError) as raised:
        e.validate_model_output(raw_response(valid), retrieval)
    assert raised.value.issues[0]["path"].startswith("candidates[0]")


def test_valid_response_uses_only_one_request(context, monkeypatch):
    patient, retrieval, valid = context
    payloads = provider(monkeypatch, [raw_response(valid)])
    result = e.generate(patient, retrieval, "live")
    assert len(payloads) == 1
    assert result["repair_count"] == 0


def test_thinking_content_is_rejected_without_automatic_retry(context, monkeypatch):
    patient, retrieval, valid = context
    response = raw_response(valid)
    response["choices"][0]["message"]["reasoning_content"] = "unexpected reasoning"
    payloads = provider(monkeypatch, [response])
    with pytest.raises(e.WorkflowError) as raised:
        e.generate(patient, retrieval, "live")
    assert raised.value.code == "THINKING_MODE_MISMATCH"
    assert len(payloads) == 1
