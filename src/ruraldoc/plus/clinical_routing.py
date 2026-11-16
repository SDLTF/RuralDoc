"""Chief-complaint routing and patient state for configurable specialty packs."""

import re
from .specialty_packs import PACK_VERSION, REGISTRY

SCOPE_NOTICE = "已接入 14 个成人专科方向的有限演示知识包；支持跨科问诊。儿童、孕产妇转人工评估，未覆盖情况保留未知。"
SCOPE_MESSAGE = "尚无足够的已覆盖主诉或证据，不能生成可靠候选。请补充主诉或由医生接管；不会强行套用其他科室。"
POPULATION_MESSAGE = "已保留原话。当前成人知识包不适用于儿童或孕产妇的自动研判，需相应专业医护接管；危险信号仍可立即上报。"
COURSE = r"(?:\d|[一二两三四五六七八九十半几数])[余多来个]?(?:小时|天|日|周|月|年)|昨天|今天|前天|去年|今年|最近|刚|从|起初|反复|加重|减轻|扩大|缓解|变化|开始|持续"
CORRECTION = r"我说|说的是|问的是|主诉(?:改|是)|更正|纠正|写错|填错|录入.{0,3}错|不是.+(?:而是|是)|主要问"


def chief_complaint(text):
    if text.startswith("动态问诊摘要（"):
        for prefix in ("当前主诉：", "初始主诉："):
            if prefix in text:
                return text.split(prefix, 1)[1].split("\n", 1)[0]
    return text


def concept_mentions(text, pattern):
    result = []
    for clause in re.split(
        r"[，。；;!?！？\n]|但是|不过|然而|可是|但现在|但|而是", text
    ):
        for match in re.finditer(pattern, clause, re.I):
            prefix, suffix = clause[: match.start()], clause[match.end() :]
            neg = bool(
                re.search(r"(?:没有|没|否认|未|不伴|无|不是|不)[^，。；]{0,3}$", prefix)
            )
            neg = neg or bool(re.search(r"没有|未见|不痒", match.group()))
            neg = neg or bool(re.match(r"\s*[:：]?\s*(?:没有|未见|不存在)", suffix))
            uncertain = bool(
                re.search(
                    r"不确定|不清楚|未确认|未排除|有没有|是否|可能|如果|假如|曾经|以前|过去|家人|妈妈|爸爸|母亲|父亲|朋友",
                    prefix,
                )
            )
            if re.search(r"不是没有|并非没有|不能排除", prefix):
                uncertain, neg = True, False
            result.append(
                dict(
                    status="unknown" if uncertain else "absent" if neg else "present",
                    quote=clause.strip(),
                    term=match.group(),
                )
            )
    return result


def route(text):
    text = chief_complaint(text)
    observations, specialties = [], []
    for key, p in REGISTRY.items():
        for complaint in p["complaints"]:
            for hit in concept_mentions(text, complaint["pattern"]):
                observations.append(
                    dict(
                        hit,
                        concept_id=complaint["id"],
                        label=complaint["label"],
                        specialty=key,
                    )
                )
                if hit["status"] == "present" and key not in specialties:
                    specialties.append(key)
    specialties.sort(
        key=lambda key: min(
            text.find(o["term"])
            for o in observations
            if o["specialty"] == key and o["status"] == "present"
        )
    )
    return dict(
        status="supported" if specialties else "unconfirmed",
        specialties=specialties,
        primary=specialties[0] if specialties else "general",
        observations=observations,
        current_complaint=text[:1600],
        quote=text[:350],
        version=PACK_VERSION,
    )


def assess_scope(text, *, followup=False):
    value = route(text)
    return (
        value
        if not followup or value["observations"] or re.search(CORRECTION, text)
        else None
    )


def population_guard(patient, text=""):
    if patient["age"] < 18:
        return "paediatric"
    if patient.get("pregnancy_status", "unknown") in {
        "pregnant",
        "possible",
        "postpartum",
    }:
        return "pregnancy"
    for item in concept_mentions(
        text or chief_complaint(patient["text"]), r"怀孕|妊娠|孕\d+周|孕期|产后|哺乳期"
    ):
        if item["status"] in {"present", "unknown"}:
            return "pregnancy"
    return None


def fields_for(session):
    from .dialogue_rules import FIELDS

    routing = session.get("routing") or route(session["initial_text"])
    ids = routing["specialties"]
    if ids == ["dermatology"]:
        return {k: dict(v) for k, v in FIELDS.items()}
    primary = REGISTRY.get(routing["primary"])
    result = {}
    if not primary:
        result["complaint"] = dict(
            label="当前主诉",
            question="你目前最希望解决的是什么不适？请描述症状和发生部位。",
        )
    result["course"] = dict(
        label="病程与变化",
        question="这些不适从什么时候开始？是持续还是间歇出现，最近有什么变化？",
    )
    for identifier in ids:
        p = REGISTRY[identifier]
        key = "skin" if identifier == "dermatology" else "features_" + identifier
        active_concepts = {
            observation["concept_id"]
            for observation in routing.get("observations", [])
            if observation["status"] == "present"
        }
        questions = list(
            dict.fromkeys(
                complaint["question"]
                for complaint in p["complaints"]
                if complaint["id"] in active_concepts
            )
        )
        result[key] = dict(
            label=p["name"] + "相关表现",
            question=" ".join(questions[:2]) or p["features"],
        )
    result["symptoms"] = dict(
        label="伴随症状",
        question=(
            primary["symptoms"]
            if primary
            else "除了主要不适，还有哪些症状？对日常活动有什么影响？"
        ),
    )
    result["medications"] = dict(
        label="用药与过敏",
        question="近期用了哪些药或做过什么处理，效果如何？有没有已知药物过敏？",
    )
    result["contacts"] = dict(
        label="诱因与接触",
        question=(
            primary["contacts"]
            if primary
            else "最近一次不舒服开始时，你正在做什么？想不起来也没关系。"
        ),
    )
    result["history"] = dict(
        label="既往史与特殊情况",
        question="以前有类似不适、慢性病或相关检查吗？是否怀孕、可能怀孕、处于产后或有免疫抑制等特殊情况？",
    )
    return result


def risk_ids(routing):
    return list(
        dict.fromkeys(
            ["airway", "consciousness"]
            + [
                flag
                for key in routing["specialties"]
                for flag in REGISTRY[key]["risks"]
            ]
        )
    )


def suggested_services(routing):
    return list(
        dict.fromkeys(
            service
            for key in routing["specialties"]
            for service in REGISTRY[key]["services"]
        )
    )


def update_routing(session, text, message_id):
    previous = session.get("routing") or route(session["initial_text"])
    found = route(text)
    previous_concepts = {
        o["concept_id"]
        for o in previous["observations"]
        if o["specialty"] == previous["primary"] and o["status"] == "present"
    }
    denied_current = (
        previous["primary"] != "general"
        and any(
            o["concept_id"] in previous_concepts and o["status"] == "absent"
            for o in found["observations"]
        )
        and not any(
            o["specialty"] == previous["primary"] and o["status"] == "present"
            for o in found["observations"]
        )
    )
    correction = bool(re.search(CORRECTION, text)) or denied_current
    if correction or (previous["primary"] == "general" and found["specialties"]):
        updated = found
    else:
        updated = dict(previous)
        updated["specialties"] = list(
            dict.fromkeys(previous["specialties"] + found["specialties"])
        )
        updated["observations"] = previous["observations"] + found["observations"]
    if correction:
        session.setdefault("retired_facts", []).append(
            dict(message_id=message_id, routing=previous, facts=session["facts"])
        )
        session["facts"] = {}
        session["active_from"] = message_id
        session["asked"] = {}
        session["deferred_fields"] = {}
        session["no_progress"] = 0
    changed = updated["specialties"] != previous["specialties"] or correction
    if changed:
        session.setdefault("routing_history", []).append(
            dict(
                message_id=message_id,
                before=previous["specialties"],
                after=updated["specialties"],
                correction=correction,
            )
        )
    for observation in found["observations"]:
        observation["message_id"] = message_id
    session["routing"] = updated
    session["scope"] = updated
    session["fields"] = fields_for(session)
    session["suggested_needs"] = suggested_services(updated)
    for flag in risk_ids(updated):
        session["safety"].setdefault(flag, "unasked")
    session["required_risks"] = risk_ids(updated)
    return changed


def active_messages(session):
    messages = [
        m for m in session["messages"] if m["role"] == "user" and not m.get("event")
    ]
    active_from = session.get("active_from")
    if active_from:
        index = next((i for i, m in enumerate(messages) if m["id"] == active_from), 0)
        messages = messages[index:]
    return messages


def clinical_text(session):
    return "\n".join(
        dict.fromkeys(
            m["text"]
            for m in active_messages(session)
            if m.get("answers_field") != "safety"
            or not m["text"].startswith("已按选项")
        )
    )[:6000]


def session_scope(session):
    return session.get("routing") or route(clinical_text(session))


def course_answered(quote):
    return bool(re.search(COURSE, quote))
