"""Deterministic referral demo. No diagnosis, live capacity or dispatch claims."""
from __future__ import annotations

import json
from copy import deepcopy
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

CATALOG_PATH = Path(__file__).resolve().parents[2] / "data" / "referral" / "catalog.json"
CATALOG = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
CONDITIONS = {c["id"]: c for c in CATALOG["conditions"]}
ORIGINS = {o["id"]: o for o in CATALOG["origins"]}
SEVERITIES = {"mild", "moderate", "severe", "critical"}
RED_FLAGS = {f["id"] for f in CATALOG["red_flags"]}


def catalog() -> dict:
    return deepcopy(CATALOG)


def distance_km(a: dict, b: dict) -> float:
    """Great-circle distance between administrative anchors, never road mileage."""
    lat1, lat2 = radians(a["lat"]), radians(b["lat"])
    delta_lat = lat2 - lat1
    delta_lon = radians(b["lng"] - a["lng"])
    h = sin(delta_lat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(delta_lon / 2) ** 2
    return 6371 * 2 * asin(min(1, sqrt(h)))


def recommend(*, condition: str, origin_id: str, severity: str,
              age: int, pregnant: bool = False, red_flags: list[str] | None = None) -> dict:
    red_flags = list(dict.fromkeys(red_flags or []))
    if condition not in CONDITIONS or origin_id not in ORIGINS or severity not in SEVERITIES:
        raise ValueError("病情类别、所在地区或严重程度无效。")
    if type(age) is not int or not 0 <= age <= 120:
        raise ValueError("年龄须为0至120岁的整数。")
    if not set(red_flags) <= RED_FLAGS:
        raise ValueError("存在未知危险表现。")
    if condition == "pediatrics" and age >= 18:
        raise ValueError("儿童疾病场景须使用18岁以下年龄。")
    if condition == "obstetrics" and not pregnant:
        raise ValueError("孕产期异常场景须勾选孕产期患者。")

    origin = ORIGINS[origin_id]
    disease = CONDITIONS[condition]
    cap = disease["capability"]
    emergency = bool(red_flags) or severity == "critical" or condition in {"chest", "stroke"}
    emergency |= severity == "severe" and condition in {"altitude", "trauma", "obstetrics", "pediatrics"}
    local_mild = severity == "mild" and not emergency and condition in {"skin", "trauma", "pediatrics"}
    distances = {h["id"]: distance_km(origin, ORIGINS[h["origin_id"]]) for h in CATALOG["hospitals"]}
    # All entries have documented emergency/general assessment. The order only
    # applies to this small demo catalog, not the complete local care network.
    nearest = min(CATALOG["hospitals"], key=lambda h: (
        distances[h["id"]], -(cap in h["capabilities"]), h["tier"], h["id"]))
    eligible = [h for h in CATALOG["hospitals"] if cap in h["capabilities"]]
    if local_mild:
        eligible = list(CATALOG["hospitals"])
    # Capability is a hard filter. Geography then orders the eligible candidates.
    # Severe stable cases prefer the regional multi-specialty referral node.
    ordered = sorted(eligible, key=lambda h: (
        0 if not (severity == "severe" and not emergency) or h["tier"] == 3 else 1,
        distances[h["id"]], h["id"]))
    target = ordered[0] if ordered else None
    initial = nearest if emergency or local_mild or (target and distances[target["id"]] > 50) else target
    initial = initial or nearest
    needs_transfer = target is not None and initial["id"] != target["id"]

    def item(h: dict) -> dict:
        specialty = cap in h["capabilities"]
        evidence = h["capabilities"].get(cap) if specialty else h["capabilities"].get("basic")
        d = distances[h["id"]]
        return {
            "hospital_id": h["id"], "specialty_documented": specialty,
            "distance_km_approx": round(d / 10) * 10 if d >= 10 else None,
            "distance_label": "同一市 / 县城示意锚点" if d < 10 else f"约{round(d / 10) * 10} km · 区域直线",
            "reasons": [
                f"公开资料列有{CATALOG['capability_labels'][cap]}相关科室或中心。" if specialty
                else "公开资料支持综合门诊初评；未确认该病种的专科能力。",
                "与患者使用相同市 / 县城锚点，建议先确认当地实际首诊点。" if d < 10
                else "按行政中心直线距离比较，实际道路与转运时长须另行核定。",
                "当前床位、人员、设备运行及接诊状态均待接收医院确认。",
            ], "evidence_source": evidence,
            "status": "awaiting_confirmation",
        }

    if emergency:
        urgency = "立即急救"
        headline = "先就近急救，再由救治团队决定转运"
        action = "立即拨打120，报告患者实际位置与危险表现；由急救调度确认首诊医院，不应自行长途转院。"
    elif local_mild:
        urgency = "本地评估"
        headline = "先在本地评估，按需转专科"
        action = "先由本地医生完成初诊；如治疗无改善或出现危险表现，应重新评估并升级转诊。"
    elif needs_transfer:
        urgency = "评估后上转"
        headline = "当地完成初评，确认接收后转专科"
        action = "先完成当地检查与病情稳定性评估，必要时远程会诊；接收医院同意后再制定转运方案。"
    else:
        urgency = "专科评估"
        headline = "优先考虑本区域具备相关科室的医院"
        action = "联系接收医院确认相应科室和就诊安排；病情变化时立即重新评估急救需求。"

    steps = [{"kind":"initial", "hospital_id":initial["id"],
              "title":"就近急诊候选 · 由120核定" if emergency else "首诊 / 当地评估",
              "description":"核对实际位置、生命体征及当前救治能力。" if emergency else "由医生完成必要检查，确认病情及是否需要上转。"}]
    if needs_transfer:
        steps.append({"kind":"consult", "hospital_id":None, "title":"会诊与接收确认",
                      "description":"核实专科人员、设备、床位及转运风险；联系接收医院。"})
        steps.append({"kind":"transfer", "hospital_id":target["id"], "title":"病情允许后 · 专科上转候选",
                      "description":"须由临床团队确认，连线仅为转诊关系示意。"})
    else:
        steps.append({"kind":"confirm", "hospital_id":None, "title":"确认接诊与后续方案",
                      "description":"是否住院、治疗或跨区域转诊，由接诊医生进一步决定。"})

    notes = ["演示规则未经临床验证，输出是待确认的候选建议，不构成诊断、接收承诺或救护车调度。",
             "只比较当前收录的10家医院；附近可能有更合适、尚未收录的医疗机构。",
             CATALOG["position_note"]]
    if condition == "altitude":
        notes.append("疑似重症高原病：由急救团队评估及时供氧及安全下降海拔，地图连线不代表下降海拔方案。")
    if condition == "stroke":
        notes.append("记录最后正常时间；卒中中心建成不代表当日可溶栓或取栓，须急救团队即时确认。")
    if pregnant and condition != "obstetrics":
        notes.append("孕产期患者须共同确认产科支持、检查与转运安全性。")
    if age < 18:
        notes.append("未成年患者须确认儿科支持；新生儿及小婴儿需要单独的年龄分层评估。")
    if red_flags and severity in {"mild", "moderate"}:
        notes.append("已因危险表现覆盖所选严重程度，升级为立即急救。")
    excluded = [{"hospital_id":h["id"], "reason":"本轮资料未确认相应专科能力，未纳入专科候选；可承担的初评需另行确认。"}
                for h in CATALOG["hospitals"] if h not in eligible]
    return {"rule_version":CATALOG["version"], "emergency":bool(emergency), "urgency":urgency,
            "headline":headline, "action":action, "condition":disease, "origin":origin,
            "patient":{"age":age,"pregnant":pregnant,"severity":severity,"red_flags":red_flags},
            "initial":item(initial), "target":item(target) if target else None,
            "needs_transfer":needs_transfer, "candidates":[item(h) for h in ordered[:3]],
            "steps":steps, "notes":notes, "excluded":excluded,
            "clinical_sources":["altitude_guide"] if condition == "altitude" else ["stroke_guide"] if condition == "stroke" else [],
            "logic":"危险表现优先 → 公开能力筛选 → 就近初评 → 核实接收与转运。距离仅为行政中心直线。"}
