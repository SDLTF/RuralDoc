"""Persistent local workflow, independent retrieval, and non-thinking DeepSeek calls."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager, closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import json
import math
import os
import re
import sqlite3
import threading
import urllib.request
import urllib.error
import uuid

from .data import ROOT, LABELS, RESOURCES, HOSPITALS, SCENARIOS, knowledge
from ruraldoc.runtime import desktop, clinic

DB_PATH = Path(os.environ.get("RURALDOC_PLUS_DB", str(ROOT / "var/medragplus.db")))
MODEL_SLOTS = threading.Semaphore(2)


class WorkflowError(Exception):
    def __init__(self, message, code="CONFLICT", status=409, details=None):
        self.message, self.code, self.status = message, code, status
        self.details = details
        super().__init__(message)


class ModelValidationError(Exception):
    """Machine-readable output problems, without storing raw patient/model text."""

    def __init__(self, issues):
        self.issues = issues
        super().__init__("Model output failed validation")


def now():
    return datetime.now(timezone.utc).isoformat()


def deadline(minutes=15):
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def uid(prefix):
    return prefix + "_" + uuid.uuid4().hex[:12]


def digest(value):
    return sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def settings():
    if desktop():
        from ruraldoc.desktop_store import model_settings
        return model_settings()
    values = {}
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    return {
        key: os.environ.get(key, values.get(key, default))
        for key, default in {
            "DEEPSEEK_API_KEY": "",
            "DEEPSEEK_MODEL": "deepseek-flash",
            "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
        }.items()
    }


@contextmanager
def db(write=False):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=5)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=5000")
    if write:
        con.execute("BEGIN IMMEDIATE")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def get(con, kind, identifier, required=True):
    row = con.execute(
        "SELECT data FROM entities WHERE kind=? AND id=?", (kind, identifier)
    ).fetchone()
    if row:
        return json.loads(row["data"])
    if required:
        raise WorkflowError("记录不存在，请刷新工作台。", "NOT_FOUND", 404)
    return None


def rows(con, kind):
    return [
        json.loads(row["data"])
        for row in con.execute(
            "SELECT data FROM entities WHERE kind=? ORDER BY updated DESC,id", (kind,)
        )
    ]


def put(con, kind, value):
    con.execute(
        "INSERT INTO entities(kind,id,data,updated) VALUES(?,?,?,?) ON CONFLICT(kind,id) DO UPDATE SET data=excluded.data,updated=excluded.updated",
        (
            kind,
            value["id"],
            json.dumps(value, ensure_ascii=False, allow_nan=False),
            now(),
        ),
    )


def audit(con, encounter_id, kind, title, detail=""):
    con.execute(
        "INSERT INTO timeline(id,encounter_id,kind,title,detail,at) VALUES(?,?,?,?,?,?)",
        (uid("evt"), encounter_id, kind, title, detail, now()),
    )


def seed(con):
    for item in RESOURCES:
        put(
            con,
            "resource",
            dict(
                item,
                version=1,
                verified_at=now(),
                expires_at=deadline(8 * 60),
                synthetic=True,
            ),
        )
    for item in HOSPITALS:
        put(
            con,
            "hospital",
            dict(
                item,
                version=1,
                verified_at=now(),
                expires_at=deadline(8 * 60),
                synthetic=True,
            ),
        )
    if clinic():
        for item in rows(con, "resource"):
            item.update(status="unknown", quantity=0, verified_at=None, expires_at=now(), synthetic=False)
            put(con, "resource", item)
        for item in rows(con, "hospital"):
            item.update(intake="unknown", road="unknown", transport="unknown", expires_at=now())
            put(con, "hospital", item)


def initialize():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH)) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(
            """CREATE TABLE IF NOT EXISTS entities(kind TEXT NOT NULL,id TEXT NOT NULL,data TEXT NOT NULL,updated TEXT NOT NULL,PRIMARY KEY(kind,id));
        CREATE TABLE IF NOT EXISTS timeline(seq INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT UNIQUE NOT NULL,encounter_id TEXT,kind TEXT NOT NULL,title TEXT NOT NULL,detail TEXT NOT NULL,at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS requests(operation TEXT NOT NULL,key TEXT NOT NULL,hash TEXT NOT NULL,response TEXT NOT NULL,PRIMARY KEY(operation,key));"""
        )
    with db(True) as con:
        if not rows(con, "resource"):
            seed(con)
        # Add new demo capabilities without resetting user-edited records.
        for item in RESOURCES:
            if not get(con, "resource", item["id"], False):
                put(
                    con,
                    "resource",
                    dict(
                        item,
                        status="unknown",
                        version=1,
                        verified_at=now(),
                        expires_at=now(),
                        synthetic=True,
                    ),
                )
        for item in HOSPITALS:
            if not get(con, "hospital", item["id"], False):
                put(
                    con,
                    "hospital",
                    dict(
                        item,
                        version=1,
                        verified_at=now(),
                        expires_at=deadline(8 * 60),
                        synthetic=True,
                    ),
                )
        for hospital in rows(con, "hospital"):
            if "transport_modes" not in hospital:
                hospital["transport_modes"] = next(
                    item["transport_modes"]
                    for item in HOSPITALS
                    if item["id"] == hospital["id"]
                )
                hospital["version"] += 1
                put(con, "hospital", hospital)
        for run in rows(con, "run"):
            if run["state"] in {"queued", "running"}:
                run.update(state="failed", error="服务重启导致运行中断，可以重新研判。")
                put(con, "run", run)
        from .dialogue import recover_interrupted

        recover_interrupted(con)
        from .care import migrate

        migrate(con)


def mutation(operation, key, payload, action):
    with db(True) as con:
        old = con.execute(
            "SELECT hash,response FROM requests WHERE operation=? AND key=?",
            (operation, key),
        ).fetchone()
        request_hash = digest(payload)
        if old:
            if old["hash"] != request_hash:
                raise WorkflowError(
                    "相同请求标识对应了不同内容。", "IDEMPOTENCY_CONFLICT"
                )
            return json.loads(old["response"])
        result = action(con)
        con.execute(
            "INSERT INTO requests VALUES(?,?,?,?)",
            (operation, key, request_hash, json.dumps(result, ensure_ascii=False)),
        )
        return result


def tokenise(text):
    result = []
    for word in re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", text.lower()):
        if re.fullmatch(r"[\u4e00-\u9fff]+", word):
            result.extend(word[i : i + 2] for i in range(len(word) - 1))
            if len(word) == 1:
                result.append(word)
        else:
            result.append(word)
    return result


def retrieve(patient, experiences, external_evidence=()):
    from .clinical_routing import route
    from .care import description as fact_description

    description = fact_description(patient)
    routing = route(description)
    corpus = knowledge() + list(external_evidence)
    for item in experiences:
        if (
            item["patient_id"] == patient["patient_id"]
            or item["encounter_id"] == patient["id"]
        ):
            continue
        corpus.append(
            {
                "id": item["id"],
                "channel": "local_cases",
                "codes": item["codes"],
                "title": item["title"],
                "presentation": item["presentation"],
                "judgment": item["judgment"],
                "management": item["management"],
                "preconditions": "已审核的模拟转诊经验；当前患者需独立核实。",
                "synthetic": True,
                "source_url": "",
                "source_label": "本项目转诊经验",
            }
        )
    if clinic():
        corpus = [item for item in corpus if not item.get("synthetic", True)]
    positive = [o for o in routing["observations"] if o["status"] == "present"]
    query = set(tokenise(description + " " + " ".join(o["label"] for o in positive)))
    by_channel = {name: [] for name in ["kg", "local_cases", "huaxi_cases"]}
    for channel in by_channel:
        documents = [item for item in corpus if item["channel"] == channel]
        terms = {item["id"]: tokenise(item["presentation"]) for item in documents}
        df = Counter(word for words in terms.values() for word in set(words))
        average = sum(map(len, terms.values())) / max(1, len(terms)) or 1
        scored = []
        for item in documents:
            specialty = item.get("specialty")
            if not specialty and all(code.startswith("D") for code in item["codes"]):
                specialty = "dermatology"
            direct_match = any(
                o["term"] in item["presentation"] or o["label"] in item["presentation"]
                for o in positive
            )
            if not positive or (
                specialty not in routing["specialties"] and not direct_match
            ):
                continue
            words = terms[item["id"]]
            counts = Counter(words)
            score = 0.0
            for word in query:
                tf = counts[word]
                if tf:
                    idf = math.log(
                        1 + (len(documents) - df[word] + 0.5) / (df[word] + 0.5)
                    )
                    score += (
                        idf
                        * tf
                        * 2.2
                        / (tf + 1.2 * (0.25 + 0.75 * len(words) / average))
                    )
            if score > 0:
                if specialty in routing["specialties"]:
                    score *= 1.2
                scored.append(dict(item, retrieval_score=round(score, 4)))
        by_channel[channel] = sorted(
            scored, key=lambda item: (-item["retrieval_score"], item["id"])
        )[:4]
    candidates = []
    evidence = []
    for index in range(4):
        for channel in by_channel:
            if index < len(by_channel[channel]):
                item = by_channel[channel][index]
                evidence.append(item)
                for code in item["codes"]:
                    if code not in candidates:
                        candidates.append(code)
    return {
        "evidence": evidence,
        "allowed_codes": candidates[:12],
        "channels": [
            {"name": name, "count": len(items), "status": "ok" if items else "empty"}
            for name, items in by_channel.items()
        ],
    }


def validate_model_output(raw, retrieval):
    """Validate every candidate and citation; never silently drop bad evidence."""

    def fail(code, path, detail):
        raise ModelValidationError([dict(code=code, path=path, detail=detail)])

    if (
        not isinstance(raw, dict)
        or not isinstance(raw.get("choices"), list)
        or not raw["choices"]
    ):
        fail("RESPONSE_STRUCTURE", "choices", "响应缺少有效的 choices 列表。")
    choice = raw["choices"][0]
    if not isinstance(choice, dict) or not isinstance(choice.get("message"), dict):
        fail(
            "RESPONSE_STRUCTURE", "choices[0].message", "响应缺少有效的 message 对象。"
        )
    message = choice["message"]
    if message.get("reasoning_content"):
        raise WorkflowError(
            "模型返回了思考内容，本次结果已拒绝。", "THINKING_MODE_MISMATCH", 502
        )
    if choice.get("finish_reason") == "length":
        fail(
            "TRUNCATED_OUTPUT",
            "finish_reason",
            "输出达到长度上限，请缩短解释并返回完整 JSON。",
        )
    if not isinstance(message.get("content"), str):
        fail("JSON_FORMAT", "content", "content 必须是 JSON 字符串。")
    try:
        result = json.loads(message["content"])
    except (ValueError, TypeError):
        fail(
            "JSON_FORMAT",
            "content",
            "只返回一个完整 JSON 对象，不加 Markdown 或额外文字。",
        )
    if not isinstance(result, dict):
        fail("JSON_STRUCTURE", "$", "JSON 顶层必须是对象。")
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or len(candidates) > 5:
        fail("CANDIDATE_STRUCTURE", "candidates", "candidates 必须是最多 5 项的数组。")
    evidence_map = {item["id"]: item for item in retrieval["evidence"]}
    allowed = set(retrieval["allowed_codes"])
    seen, output, issues = set(), [], []
    for index, candidate in enumerate(candidates):
        path = f"candidates[{index}]"
        if not isinstance(candidate, dict):
            issues.append(
                dict(code="CANDIDATE_STRUCTURE", path=path, detail="候选必须是对象。")
            )
            continue
        code = candidate.get("code")
        if not isinstance(code, str) or code not in allowed or code in seen:
            issues.append(
                dict(
                    code="CANDIDATE_CODE",
                    path=path + ".code",
                    detail="病种编码必须来自 allowed_codes 且不能重复。",
                )
            )
            continue
        seen.add(code)
        references = candidate.get("evidence_ids")
        if (
            not isinstance(references, list)
            or not references
            or any(not isinstance(ref, str) for ref in references)
        ):
            issues.append(
                dict(
                    code="CITATION_STRUCTURE",
                    path=path + ".evidence_ids",
                    detail="每个候选须引用至少一个证据 ID；引用必须为字符串数组。",
                )
            )
            continue
        for position, ref in enumerate(references):
            citation_path = path + f".evidence_ids[{position}]"
            if ref not in evidence_map:
                issues.append(
                    dict(
                        code="UNKNOWN_CITATION",
                        path=citation_path,
                        detail=f"{code} 使用了本次检索中不存在的证据 ID。请从 candidate_evidence 中选取。",
                    )
                )
            elif code not in evidence_map[ref]["codes"]:
                supported = ", ".join(evidence_map[ref]["codes"])
                issues.append(
                    dict(
                        code="CITATION_CODE_MISMATCH",
                        path=citation_path,
                        detail=f"{code} 引用了 {ref}，但该证据仅标注支持 {supported}。请重新核对解释和引用。",
                    )
                )
        reason = candidate.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            issues.append(
                dict(
                    code="EXPLANATION_STRUCTURE",
                    path=path + ".reason",
                    detail="reason 必须是非空字符串。",
                )
            )
            continue
        output.append(
            dict(
                code=code,
                name=LABELS[code],
                reason=reason[:700],
                evidence_ids=references,
            )
        )
    missing = result.get("missing_information")
    if not isinstance(missing, list) or any(
        not isinstance(item, str) for item in missing
    ):
        issues.append(
            dict(
                code="MISSING_INFORMATION_STRUCTURE",
                path="missing_information",
                detail="missing_information 必须是字符串数组。",
            )
        )
    summary = result.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        issues.append(
            dict(
                code="SUMMARY_STRUCTURE",
                path="summary",
                detail="summary 必须是非空字符串。",
            )
        )
    actions = result.get("actions", [])
    service_ids = {r["id"] for r in RESOURCES if r["kind"] != "medicine"}
    if not isinstance(actions, list) or len(actions) > 8:
        issues.append(
            dict(
                code="ACTION_STRUCTURE",
                path="actions",
                detail="actions 必须是最多 8 项的数组。",
            )
        )
        actions = []
    for index, action in enumerate(actions):
        if (
            not isinstance(action, dict)
            or not isinstance(action.get("resource_id"), str)
            or action.get("resource_id") not in service_ids
            or not isinstance(action.get("reason"), str)
            or not action["reason"].strip()
            or not isinstance(action.get("conditions"), list)
            or not action["conditions"]
            or any(
                not isinstance(v, str) or not v.strip() for v in action["conditions"]
            )
            or not isinstance(action.get("evidence_ids"), list)
            or not action["evidence_ids"]
            or any(
                not isinstance(ref, str) or ref not in evidence_map
                for ref in action["evidence_ids"]
            )
        ):
            issues.append(
                dict(
                    code="ACTION_STRUCTURE",
                    path=f"actions[{index}]",
                    detail="行动必须引用本次证据、有效检查编码、适用条件和理由。",
                )
            )
    decision_gaps = result.get("decision_gaps", [])
    all_resources = {r["id"] for r in RESOURCES}
    seen_gaps = set()
    if not isinstance(decision_gaps, list) or len(decision_gaps) > 8:
        issues.append(dict(code="GAP_STRUCTURE", path="decision_gaps", detail="缺口映射必须是最多8项的数组。"))
        decision_gaps = []
    for gap in decision_gaps:
        if (not isinstance(gap, dict) or type(gap.get("index")) is not int
                or not isinstance(missing, list) or not 0 <= gap["index"] < min(8, len(missing))
                or gap["index"] in seen_gaps
                or not isinstance(gap.get("resource_ids"), list)
                or any(not isinstance(x, str) or x not in all_resources for x in gap["resource_ids"])
                or gap.get("acquisition") not in {"patient", "record", "measurement", "clinician_review"}):
            issues.append(dict(code="GAP_STRUCTURE", path="decision_gaps", detail="缺口须关联未知项序号、有效资源与获取方式。"))
        else:
            seen_gaps.add(gap["index"])
    action_dependencies = result.get("action_dependencies", [])
    known_fact_ids = set(retrieval.get("fact_ids", []))
    mapped = set()
    if not isinstance(action_dependencies, list) or len(action_dependencies) > len(RESOURCES):
        issues.append(dict(code="DEPENDENCY_STRUCTURE", path="action_dependencies", detail="行动依赖须为资源与事实ID映射。"))
        action_dependencies = []
    for item in action_dependencies:
        if (not isinstance(item, dict) or not isinstance(item.get("resource_id"), str)
                or item["resource_id"] not in all_resources or item["resource_id"] in mapped
                or not isinstance(item.get("fact_ids"), list) or not item["fact_ids"]
                or any(not isinstance(x, str) or x not in known_fact_ids for x in item["fact_ids"])):
            issues.append(dict(code="DEPENDENCY_STRUCTURE", path="action_dependencies", detail="行动依赖不能引用不存在的事实或重复映射。"))
        else:
            mapped.add(item["resource_id"])
    if issues:
        raise ModelValidationError(issues)
    return dict(
        candidates=output,
        missing_information=missing[:8],
        summary=summary[:700],
        actions=actions,
        decision_gaps=decision_gaps,
        action_dependencies=action_dependencies,
    )


def generate(patient, retrieval, mode, on_repair=None):
    from .care import description as fact_description
    from .care import initial_facts

    retrieval = dict(retrieval, fact_ids=[f["id"] for f in initial_facts(patient)])

    allowed = retrieval["allowed_codes"]
    fallback = [
        {
            "code": code,
            "name": LABELS[code],
            "reason": "检索资料提示需要纳入鉴别，仍需结合检查核实。",
            "evidence_ids": [
                item["id"] for item in retrieval["evidence"] if code in item["codes"]
            ][:2],
        }
        for code in allowed[:5]
    ]
    if mode == "fixture":
        return {
            "candidates": fallback,
            "missing_information": ["核实病程、用药史与尚未完成的鉴别检查。"],
            "summary": "已按实际三路检索结果生成演示候选。",
            "mode": "fixture",
            "model": "本地检索回放",
            "thinking": False,
        }
    config = settings()
    if not config["DEEPSEEK_API_KEY"]:
        raise WorkflowError("尚未配置 DeepSeek API 密钥。", "MODEL_NOT_CONFIGURED", 503)
    if not allowed:
        return {
            "candidates": [],
            "missing_information": [
                "补充当前主诉、病程、伴随症状与相关检查；无证据时转人工。"
            ],
            "summary": "检索未命中足够的相关资料，请先补充患者描述。",
            "mode": "retrieval_only",
            "model": config["DEEPSEEK_MODEL"],
            "thinking": False,
        }
    instructions = """你是基层医生的多科室鉴别辅助模块。当前病例和外部专家病例为软件演示数据。只输出JSON。
依据当前患者描述与检索证据列出最多5个候选病种。code必须来自allowed_codes。
candidate_evidence 给出每个病种可引用的证据 ID。每项 evidence_ids 必须全部从该 code 对应的列表中选择，且至少包含一项。
证据的 codes 字段必须包含当前候选 code；不可把其他病种的知识条目作为当前病种的支持证据。若无法建立支持关系，删除该候选并将相关疑问放入 missing_information。
不得把历史病例的检查结果当成当前患者的事实。不得编造医院、库存或接收情况。不得输出药物剂量或完整处方。
必须依据当前主诉、明确否认的症状及跨科证据，不得沿用已经纠正的旧主诉。检索相关不等于确诊。严重疾病需注明待排和需要的现场检查。
不要给出确诊概率。输出简短临床解释，不输出思考过程。
患者事实中的未知、冲突和待核实资料不能当作已确认事实，医生修订的当前记录优先于旧记录。
actions 仅提出需要医生核实的检查与服务候选，resource_id 从 available_actions 中选择。每项给出 reason、conditions（适用条件字符串数组）、evidence_ids。不要生成处方、用药或剂量；没有依据时返回空数组。
可增加decision_gaps，把missing_information每项关联到受影响行动：index为未知项从0开始的序号，resource_ids从dependency_resources中选，acquisition为patient/record/measurement/clinician_review。无法限定影响时resource_ids为空，按全部行动阻断处理。
可增加action_dependencies，每项resource_id及非空fact_ids，明确行动依赖的患者事实ID；无法可靠限定依赖时省略此映射，系统按全部事实变化重新核实。
JSON结构为 {"candidates":[{"code":"D010","reason":"与患者表现的对应和待核实点","evidence_ids":["证据ID"]}],"missing_information":["尚需核实事项"],"summary":"一句话概括鉴别方向","actions":[]}。"""
    payload = {
        "model": config["DEEPSEEK_MODEL"],
        "thinking": {"type": "disabled"},
        "temperature": 0.1,
        "max_tokens": 1600,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": instructions},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "patient": {
                            "age": patient["age"],
                            "sex": patient["sex"],
                            "description": fact_description(patient),
                        },
                        "allowed_codes": {code: LABELS[code] for code in allowed},
                        "available_actions": {
                            r["id"]: r["name"]
                            for r in RESOURCES
                            if r["kind"] != "medicine"
                        },
                        "dependency_resources": {r["id"]: r["name"] for r in RESOURCES},
                        "facts": initial_facts(patient),
                        "candidate_evidence": {
                            code: [
                                item["id"]
                                for item in retrieval["evidence"]
                                if code in item["codes"]
                            ]
                            for code in allowed
                        },
                        "evidence": retrieval["evidence"],
                    },
                    ensure_ascii=False,
                ),
            },
        ],
    }
    attempts = []
    try:
        for attempt in range(2):
            req = urllib.request.Request(
                config["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions",
                data=json.dumps(payload, ensure_ascii=False).encode(),
                headers={
                    "Authorization": "Bearer " + config["DEEPSEEK_API_KEY"],
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=65) as response:
                raw = json.load(response)
            metadata = dict(
                attempt=attempt + 1, request_hash=digest(payload), issues=[]
            )
            if isinstance(raw, dict):
                metadata.update(
                    provider_request_id=raw.get("id"), usage=raw.get("usage", {})
                )
            attempts.append(metadata)
            try:
                result = validate_model_output(raw, retrieval)
            except ModelValidationError as error:
                metadata["issues"] = error.issues
                if attempt == 1:
                    category = (
                        "证据引用校验"
                        if any("CITATION" in issue["code"] for issue in error.issues)
                        else "JSON 结构校验"
                    )
                    raise WorkflowError(
                        f"DeepSeek 已自动纠正一次，但仍未通过{category}。本次未生成方案。",
                        "MODEL_INVALID_OUTPUT",
                        502,
                        details={"attempts": attempts},
                    ) from None
                if on_repair:
                    on_repair(error.issues)
                # Invalid text remains transient in memory; only codes and paths are persisted.
                if (
                    isinstance(raw, dict)
                    and isinstance(raw.get("choices"), list)
                    and raw["choices"]
                ):
                    choice = raw["choices"][0]
                    message = (
                        choice.get("message", {}) if isinstance(choice, dict) else {}
                    )
                    if isinstance(message, dict) and isinstance(
                        message.get("content"), str
                    ):
                        payload["messages"].append(
                            {"role": "assistant", "content": message["content"]}
                        )
                payload["messages"].append(
                    {
                        "role": "user",
                        "content": "上一次输出未通过校验。请根据下列具体问题，重新核对患者、解释和证据，返回完整 JSON。只可引用本次 candidate_evidence 对应的 ID，不要编造或机械替换引用。\n"
                        + json.dumps(error.issues, ensure_ascii=False),
                    }
                )
                payload["max_tokens"] = 2400
                continue
            return {
                **result,
                "mode": "live",
                "model": raw.get("model", config["DEEPSEEK_MODEL"]),
                "thinking": False,
                "usage": raw.get("usage", {}),
                "provider_request_id": raw.get("id"),
                "request_hash": digest(payload),
                "repair_count": attempt,
                "validation_attempts": attempts,
            }
    except urllib.error.HTTPError as error:
        messages = {
            401: "DeepSeek 密钥无效或已失效。",
            402: "DeepSeek 账户余额不足。",
            429: "DeepSeek 请求频率受限，请稍后重试。",
        }
        raise WorkflowError(
            messages.get(error.code, f"DeepSeek 返回 HTTP {error.code}，请重试。"),
            "MODEL_HTTP_ERROR",
            503,
        ) from None
    except WorkflowError:
        raise
    except (ValueError, KeyError, TypeError, IndexError):
        raise WorkflowError(
            "DeepSeek 返回的数据无法解析为有效响应，本次未生成方案。",
            "MODEL_INVALID_OUTPUT",
            502,
        ) from None
    except Exception:
        raise WorkflowError(
            "DeepSeek 连接超时或暂不可用，请重试或切换本地回放。",
            "MODEL_UNAVAILABLE",
            503,
        ) from None


def fresh(item):
    return item.get("expires_at", "") > now()


def snapshot(con, patient=None):
    from .care import resource_fingerprint

    resources = sorted(rows(con, "resource"), key=lambda item: item["id"])
    if patient and patient.get("referral_mode") == "real":
        from ruraldoc import geography

        if clinic() and (patient.get("origin_source") not in {"visit", "clinic"}
                         or not geography.inside(patient.get("origin_coord"))
                         or not geography.catalog()["available"]):
            hospitals = []
        elif not geography.catalog()["available"]:
            raise WorkflowError("真实路网资料未就绪。", "GEOGRAPHY_UNAVAILABLE", 503)
        else:
            hospitals = geography.candidates(patient.get("origin_coord"), patient["needs"])
    else:
        hospitals = sorted(rows(con, "hospital"), key=lambda item: item["id"])
    return (
        resources,
        hospitals,
        (
            resource_fingerprint(patient, resources, hospitals)
            if patient
            else digest({"resources": resources, "hospitals": hospitals})
        ),
    )


def decide(patient, resources, hospitals, excluded=()):
    needs = patient["needs"]
    lookup = {item["id"]: item for item in resources}
    local = []
    for code in needs:
        item = lookup[code]
        state = item["status"] if fresh(item) else "unknown"
        if state == "available" and item["quantity"] < 1:
            state = "unavailable"
        local.append(
            {
                "id": code,
                "name": item["name"],
                "status": state,
                "quantity": item["quantity"],
                "unit": item["unit"],
            }
        )
    ranked = []
    for hospital in hospitals:
        if hospital.get("synthetic") is False:
            reasons = list(hospital["reasons"])
            unknown = [lookup[code]["name"] for code in hospital["unknown_services"]]
            if unknown:
                reasons.append("公开资料尚未确认：" + "、".join(unknown))
            excluded_here = hospital["id"] in excluded
            if excluded_here:
                reasons.append("本次已拒收或取消联系")
            ranked.append(
                dict(
                    hospital,
                    reasons=reasons,
                    status="excluded" if excluded_here else "pending",
                )
            )
            continue
        reasons = []
        hard = False
        missing = [
            lookup[code]["name"] for code in needs if code not in hospital["services"]
        ]
        if missing:
            reasons.append("缺少 " + "、".join(missing))
            hard = True
        if hospital["id"] in excluded:
            reasons.append("本次已拒收或取消联系")
            hard = True
        if not fresh(hospital):
            reasons.append("院区动态信息已过期")
        else:
            if hospital["intake"] == "unavailable":
                reasons.append("当前无法接诊")
                hard = True
            elif hospital["intake"] == "unknown":
                reasons.append("接诊情况待核实")
            if hospital["road"] == "unreachable":
                reasons.append("模拟道路中断")
                hard = True
            elif hospital["road"] == "unknown":
                reasons.append("路况待核实")
            if hospital["transport"] != "available":
                reasons.append(
                    "运输条件待核实"
                    if hospital["transport"] == "unknown"
                    else "当前运输不可用"
                )
                hard = hard or hospital["transport"] == "unavailable"
        if patient["transport"] == "unknown":
            reasons.append("患者转运要求待确认")
        elif patient["transport"] not in hospital.get("transport_modes", ["ordinary"]):
            reasons.append("缺少已确认的医疗转运能力")
            hard = True
        ranked.append(
            dict(
                hospital,
                status="excluded" if hard else "pending" if reasons else "ready",
                reasons=reasons,
                total_minutes=hospital["minutes"] + hospital["wait_minutes"],
            )
        )
    order = {"ready": 0, "pending": 1, "excluded": 2}
    ranked.sort(
        key=lambda item: (
            order[item["status"]],
            item.get("route", {}).get("status", "found") != "found",
            -item.get("documented_match_count", 0),
            (
                item["total_minutes"]
                if item["total_minutes"] is not None
                else (
                    item.get("distance_km")
                    if item.get("distance_km") is not None
                    else math.inf
                )
            ),
            item["id"],
        )
    )
    target = None
    if patient["urgency"] == "emergency":
        disposition = "emergency"
        headline = "优先开展急救协调与现场评估"
    elif not needs or patient["urgency"] == "unknown":
        disposition = "needs_information"
        headline = "请先补充并确认患者信息与服务需求"
    elif all(item["status"] == "available" for item in local):
        disposition = "local"
        headline = "本地资源能够满足已确认的服务需求"
    elif any(item["status"] == "unavailable" for item in local):
        disposition = "refer"
        candidate = next((item for item in ranked if item["status"] == "ready"), None)
        target = candidate["id"] if candidate else None
        headline = (
            "建议联系 " + candidate["name"]
            if candidate
            else "需要转诊，目标院区仍待协调"
        )
    else:
        disposition = "needs_information"
        headline = "本地资源存在未知项，请先核实"
    return {
        "disposition": disposition,
        "headline": headline,
        "target_id": target,
        "local": local,
        "hospitals": ranked,
        "transport": patient["transport"],
        "urgency": patient["urgency"],
        "referral_mode": patient.get("referral_mode", "demo"),
        "origin_coord": patient.get("origin_coord"),
    }


def update_run(identifier, step, title):
    with db(True) as con:
        run = get(con, "run", identifier, False)
        if not run:
            return False
        run["state"] = "running"
        run["step"] = step
        run["trace"].append({"step": step, "title": title, "at": now()})
        put(con, "run", run)
        return True


def run_job(identifier):
    from .care import contract

    try:
        with db(True) as con:
            claim = get(con, "run", identifier, False)
            if not claim or claim["state"] != "queued":
                return
            claim["state"] = "running"
            put(con, "run", claim)
        with MODEL_SLOTS:
            if not update_run(identifier, "patient", "读取患者已确认信息"):
                return
            with db() as con:
                run = get(con, "run", identifier)
                patient = run["patient"]
                experiences = rows(con, "experience")
                external_evidence = rows(con, "external_evidence")
                from .dialogue import workflow_gate

                workflow_gate(con, patient)
            if patient["urgency"] == "emergency":
                rag = {
                    "candidates": [],
                    "missing_information": ["现场生命体征与急救协调结果。"],
                    "summary": "按医生选择的紧急级别优先协调。",
                    "mode": "emergency",
                    "model": "规则优先",
                    "thinking": False,
                    "evidence": [],
                    "channels": [],
                }
            elif run.get("cached_rag"):
                update_run(identifier, "rag", "复用同一患者版本的研判，重新核实资源")
                rag = run["cached_rag"]
            else:
                update_run(
                    identifier,
                    "retrieve",
                    "MedRAGPlus 独立检索医学知识、历史病例与外部专家经验",
                )
                retrieval = retrieve(patient, experiences, external_evidence)
                update_run(
                    identifier,
                    "model",
                    (
                        "调用 DeepSeek，思考模式已关闭"
                        if run["mode"] == "live"
                        else "使用本地检索回放"
                    ),
                )
                rag = dict(
                    generate(
                        patient,
                        retrieval,
                        run["mode"],
                        on_repair=lambda issues: update_run(
                            identifier,
                            "model_repair",
                            "模型输出需修正，正在自动纠正并重新校验（1/1）",
                        ),
                    ),
                    evidence=retrieval["evidence"],
                    channels=retrieval["channels"],
                )
            update_run(identifier, "resources", "查询药品、检查设备与院区交通条件")
            with db(True) as con:
                current_run = get(con, "run", identifier, False)
                current_patient = get(con, "encounter", patient["id"], False)
                if not current_run or not current_patient:
                    return
                if current_patient["revision"] != patient["revision"]:
                    current_run.update(
                        state="superseded",
                        error="患者信息已经更新，请使用新版本重新研判。",
                    )
                    put(con, "run", current_run)
                    return
                resources, hospitals, fingerprint = snapshot(con, patient)
                excluded = [
                    item["hospital_id"]
                    for item in rows(con, "referral")
                    if item["encounter_id"] == patient["id"]
                    and item["status"] in {"rejected", "cancelled"}
                ]
                plan = decide(patient, resources, hospitals, excluded)
                plan.update(
                    id=uid("plan"),
                    encounter_id=patient["id"],
                    revision=patient["revision"],
                    run_id=identifier,
                    status="draft",
                    version=1,
                    created_at=now(),
                    valid_until=min(
                        [deadline()]
                        + [
                            item["expires_at"]
                            for item in resources
                            + (hospitals if plan["disposition"] != "local" else [])
                            if item in hospitals or item["id"] in patient["needs"]
                            if fresh(item)
                        ]
                    ),
                    fingerprint=fingerprint,
                    rag=rag,
                    patient_snapshot=patient,
                    cache_key=run.get("cache_key"),
                    medical_mode=run["mode"],
                )
                plan.update(contract(patient, rag, plan))
                from .agent_state import environment_key
                plan["environment_key"] = environment_key(con, run["mode"])
                care_plans = [p for p in rows(con, "care_plan") if p["patient_id"] == patient["patient_id"]]
                plan["care_context_key"] = digest(care_plans)
            # Never hold the SQLite writer lock while waiting for a model reviewer.
            from .agent_review import review as independent_review
            update_run(identifier, "review", "独立核对事实、行动条件与照护目标")
            plan["agent_review"] = independent_review(patient, plan, care_plans)
            with db(True) as con:
                current_run = get(con, "run", identifier, False)
                current_patient = get(con, "encounter", patient["id"], False)
                if not current_run or not current_patient or current_run["state"] != "running":
                    return
                from .care import cache_key
                _, _, current_fingerprint = snapshot(con, current_patient)
                current_care = [p for p in rows(con, "care_plan") if p["patient_id"] == patient["patient_id"]]
                if (current_patient["revision"] != patient["revision"] or current_fingerprint != fingerprint
                        or digest(current_care) != plan["care_context_key"]
                        or plan["valid_until"] <= now()
                        or (rag["mode"] != "emergency" and cache_key(con, current_patient, run["mode"]) != plan["cache_key"])):
                    current_run.update(state="superseded", error="复核期间患者、依据或资源已变化，请重新研判。")
                    put(con, "run", current_run)
                    return
                put(con, "plan", plan)
                current_run.pop("cached_rag", None)
                current_run.update(
                    state="ready", step="done", plan_id=plan["id"], finished_at=now()
                )
                current_run["trace"].append(
                    {
                        "step": "done",
                        "title": "生成综合处置方案，等待医生复核",
                        "at": now(),
                    }
                )
                put(con, "run", current_run)
                audit(con, patient["id"], "plan", "形成处置方案", plan["headline"])
    except Exception as error:
        with db(True) as con:
            run = get(con, "run", identifier, False)
            if run:
                run.update(
                    state="failed",
                    error=(
                        error.message
                        if isinstance(error, WorkflowError)
                        else "运行失败，请重试。"
                    ),
                    error_code=(
                        error.code if isinstance(error, WorkflowError) else "RUN_FAILED"
                    ),
                    error_details=(
                        error.details if isinstance(error, WorkflowError) else None
                    ),
                )
                put(con, "run", run)
                audit(con, run["encounter_id"], "error", "研判未完成", run["error"])


def check_plan(con, plan):
    patient = get(con, "encounter", plan["encounter_id"])
    from .dialogue import workflow_gate

    workflow_gate(con, patient)
    if patient["revision"] != plan["revision"]:
        raise WorkflowError("患者已有新版本，请重新研判。", "STALE_PATIENT")
    from .agent_state import care_context_key
    if plan.get("care_context_key") and plan["care_context_key"] != care_context_key(con, patient["patient_id"]):
        raise WorkflowError("长期照护目标已变化，请重新核对建议。", "STALE_CARE_CONTEXT")
    from .care import cache_key

    if (
        plan.get("cache_key")
        and plan.get("medical_mode")
        and plan["rag"]["mode"] != "emergency"
    ):
        if plan["cache_key"] != cache_key(con, patient, plan["medical_mode"]):
            raise WorkflowError(
                "医学证据、规则或模型配置已变化，请重新研判。", "STALE_MEDICAL_CONTEXT"
            )
    _, _, fingerprint = snapshot(con, patient)
    if fingerprint != plan["fingerprint"] or plan["valid_until"] <= now():
        raise WorkflowError("资源或交通信息已变化，请重新规划后确认。", "STALE_PLAN")


def view(identifier):
    from .care import encounter_data, question_gaps
    from .dialogue import latest
    from .clinical_routing import (
        fields_for,
        session_scope,
        risk_ids,
        suggested_services,
    )
    from .dialogue_rules import RULE_VERSION

    with db() as con:
        patient = get(con, "encounter", identifier)
        plans = sorted(
            [item for item in rows(con, "plan") if item["encounter_id"] == identifier],
            key=lambda item: item["created_at"],
            reverse=True,
        )
        runs = sorted(
            [item for item in rows(con, "run") if item["encounter_id"] == identifier],
            key=lambda item: item["created_at"],
            reverse=True,
        )
        referrals = [
            item for item in rows(con, "referral") if item["encounter_id"] == identifier
        ]
        events = [
            dict(row)
            for row in con.execute(
                "SELECT * FROM timeline WHERE encounter_id=? ORDER BY seq DESC",
                (identifier,),
            )
        ]
        plan = plans[0] if plans else None
        if plan:
            try:
                check_plan(con, plan)
                plan["stale"] = False
            except WorkflowError as reason:
                plan["stale"] = True
                plan["stale_reason"] = reason.message
            if len(plans) > 1:
                previous = plans[1]
                old = {item["id"]: item["status"] for item in previous.get("local", [])}
                changes = [item["name"] for item in plan.get("local", [])
                           if item["id"] in old and old[item["id"]] != item["status"]]
                reasons = []
                if changes:
                    reasons.append("资源状态变化：" + "、".join(changes))
                if previous["revision"] != plan["revision"]:
                    reasons.append(f"病历从第 {previous['revision']} 版更新至第 {plan['revision']} 版")
                if previous.get("headline") != plan.get("headline"):
                    reasons.append("上次建议：" + previous.get("headline", "") + "。本次：" + plan.get("headline", ""))
                plan["change_note"] = "。".join(reasons)
        session = latest(con, identifier)
        if session:
            session.setdefault("routing", session_scope(session))
            session.setdefault("fields", fields_for(session))
            session.setdefault("required_risks", risk_ids(session["routing"]))
            session.setdefault(
                "suggested_needs", suggested_services(session["routing"])
            )
            session["legacy_policy"] = session.get("rule_version") != RULE_VERSION
            session["decision_gaps"] = question_gaps(session)
        return {
            "patient": patient,
            "plan": plan,
            "run": runs[0] if runs else None,
            "referrals": referrals,
            "timeline": events,
            "dialogue": session,
            "care": encounter_data(con, patient),
        }
