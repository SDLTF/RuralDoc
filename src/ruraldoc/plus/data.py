"""Explicitly synthetic operational data and cited dermatology knowledge."""

from pathlib import Path
import csv
from .specialty_packs import CARDS, PACKS, SERVICE_NAMES, reference_cards

from ruraldoc.runtime import ROOT
LABELS = {
    "D008": "湿疹",
    "D011": "接触性皮炎",
    "D009": "银屑病",
    "D010": "体癣 / 皮肤真菌感染",
    "D012": "疥疮",
    "D001": "黑素细胞痣",
    "D002": "黑色素瘤",
    "D003": "基底细胞癌",
    "D006": "日光性角化病",
    "D007": "鳞状细胞癌",
    "D004": "脂溢性角化病",
    "D005": "皮肤纤维瘤",
}
FEATURES = {
    "D008": "瘙痒 干燥 反复 红斑 脱屑 屈侧 湿疹 eczema itchy dry recurrent",
    "D011": "接触 清洁剂 洗涤剂 手部 新产品 皮炎 contact dermatitis irritant",
    "D009": "边界清楚 斑块 银白 鳞屑 肘膝 银屑病 psoriasis plaques",
    "D010": "环形 红斑 边缘 隆起 脱屑 中央变淡 真菌 镜检 体癣 tinea annular scale",
    "D012": "夜间 瘙痒 同住 家人 指缝 腕部 丘疹 隧道 疥疮 scabies nocturnal contacts",
    "D001": "色素 痣 稳定 均匀 nevus stable pigmented",
    "D002": "色素 不对称 边界不规则 颜色 变化 增大 黑色素瘤 melanoma changing asymmetry",
    "D003": "结节 溃疡 珍珠样 不愈合 basal cell carcinoma",
    "D006": "日晒 粗糙 角化 脱屑 actinic keratosis",
    "D007": "结节 溃疡 出血 鳞状细胞 carcinoma ulcer",
    "D004": "蜡样 贴附 褐色 脂溢性角化 seborrhoeic keratosis",
    "D005": "坚实 结节 皮肤纤维瘤 dermatofibroma firm",
}

RESOURCES = [
    {
        "id": "skin_exam",
        "name": "皮肤科初步检查",
        "kind": "service",
        "status": "available",
        "quantity": 1,
        "unit": "项",
    },
    {
        "id": "microscopy",
        "name": "皮屑真菌镜检",
        "kind": "service",
        "status": "unavailable",
        "quantity": 0,
        "unit": "项",
    },
    {
        "id": "dermoscopy",
        "name": "皮肤镜检查",
        "kind": "equipment",
        "status": "unavailable",
        "quantity": 0,
        "unit": "项",
    },
    {
        "id": "biopsy",
        "name": "皮肤活检与病理",
        "kind": "service",
        "status": "unavailable",
        "quantity": 0,
        "unit": "项",
    },
    {
        "id": "emollient",
        "name": "润肤剂（模拟品规）",
        "kind": "medicine",
        "status": "available",
        "quantity": 12,
        "unit": "支",
        "barcode": "6901234567892",
    },
    {
        "id": "antifungal",
        "name": "外用抗真菌制剂（模拟品规）",
        "kind": "medicine",
        "status": "available",
        "quantity": 8,
        "unit": "支",
        "barcode": "6901234567809",
    },
]

SCENARIOS = [
    {
        "id": "tinea",
        "name": "环形皮疹 · 检查缺口",
        "age": 36,
        "sex": "男",
        "name_alias": "患者 A",
        "text": "36岁男性，小腿出现瘙痒性环形红斑约2周，边缘脱屑、略隆起，中央颜色较淡。自行使用不明止痒药膏后范围扩大。未诉发热，尚未做真菌镜检。",
        "needs": ["skin_exam", "microscopy"],
        "urgency": "routine",
        "transport": "ordinary",
        "goal": "诊所缺少真菌镜检，比较医院与交通并完成一次转诊。",
    },
    {
        "id": "eczema",
        "name": "干燥瘙痒 · 本地处置",
        "age": 28,
        "sex": "女",
        "name_alias": "患者 B",
        "text": "28岁女性，双侧肘窝反复干燥瘙痒半年，近期洗澡后加重，可见红斑及细小脱屑。未见明显环形隆起边缘，无同住者类似症状。基层医生已完成初步检查，拟进行本地皮肤护理并随访。",
        "needs": ["skin_exam", "emollient"],
        "urgency": "routine",
        "transport": "ordinary",
        "goal": "核实药品和检查可用，记录本地处置并扣减演示库存。",
    },
    {
        "id": "scabies",
        "name": "夜间瘙痒 · 专家经验",
        "age": 42,
        "sex": "男",
        "name_alias": "患者 C",
        "text": "42岁男性，指缝及腕部瘙痒性丘疹3周，夜间更明显，同住家人近期也出现瘙痒。是否有隧道样皮损尚未明确。希望通过进一步皮肤检查明确原因。",
        "needs": ["skin_exam", "dermoscopy"],
        "urgency": "routine",
        "transport": "ordinary",
        "goal": "查看外部专家病例如何提供鉴别线索，并办理专科检查转诊。",
    },
    {
        "id": "pigmented",
        "name": "色素皮损 · 专科评估",
        "age": 57,
        "sex": "女",
        "name_alias": "患者 D",
        "text": "57岁女性，背部原有色素斑近3个月增大，边界不规则、颜色深浅不均，偶有破溃。尚未接受皮肤镜与病理检查，基层医生建议尽快专科评估。",
        "needs": ["dermoscopy", "biopsy"],
        "urgency": "urgent",
        "transport": "ordinary",
        "goal": "比较院区诊疗能力，观察更近医院因缺少病理服务而被排除。",
    },
    {
        "id": "incomplete",
        "name": "信息不足 · 补充问诊",
        "age": 33,
        "sex": "未知",
        "name_alias": "患者 E",
        "text": "33岁患者自述最近身上有点痒，部位、病程、皮损表现、接触史和同住者情况尚未明确。",
        "needs": [],
        "urgency": "unknown",
        "transport": "unknown",
        "goal": "总控列出补充事项，修改患者信息后生成新版本。",
    },
]

HOSPITALS = [
    {
        "id": "H1",
        "name": "河谷县医院",
        "level": "县域综合医院",
        "coord": [29.65, 94.36],
        "services": ["skin_exam", "microscopy", "emollient", "antifungal"],
        "minutes": 35,
        "wait_minutes": 15,
        "intake": "available",
        "road": "reachable",
        "transport": "available",
        "distance_km": 24,
        "route_points": [[29.62, 94.31], [29.63, 94.33], [29.65, 94.36]],
    },
    {
        "id": "H2",
        "name": "区域皮肤病诊疗中心",
        "level": "专科协作医院",
        "coord": [29.69, 94.43],
        "services": [
            "skin_exam",
            "microscopy",
            "dermoscopy",
            "biopsy",
            "emollient",
            "antifungal",
        ],
        "minutes": 65,
        "wait_minutes": 20,
        "intake": "available",
        "road": "reachable",
        "transport": "available",
        "distance_km": 58,
        "route_points": [
            [29.62, 94.31],
            [29.64, 94.36],
            [29.67, 94.39],
            [29.69, 94.43],
        ],
    },
    {
        "id": "H3",
        "name": "高原综合医院",
        "level": "区域综合医院",
        "coord": [29.57, 94.47],
        "services": [
            "skin_exam",
            "microscopy",
            "dermoscopy",
            "biopsy",
            "emollient",
            "antifungal",
        ],
        "minutes": 95,
        "wait_minutes": 10,
        "intake": "available",
        "road": "reachable",
        "transport": "available",
        "distance_km": 86,
        "route_points": [
            [29.62, 94.31],
            [29.60, 94.37],
            [29.58, 94.42],
            [29.57, 94.47],
        ],
    },
]

# These simulated capabilities are distinct from a vehicle's current availability.
for hospital in HOSPITALS:
    hospital["transport_modes"] = (
        ["ordinary"] if hospital["id"] == "H1" else ["ordinary", "medical_transport"]
    )

CASE_EVIDENCE = [
    {
        "id": "local-eczema",
        "channel": "local_cases",
        "codes": ["D008", "D011"],
        "title": "既往病例 · 屈侧反复干燥瘙痒",
        "presentation": "屈侧反复瘙痒、干燥、细小脱屑，询问接触史与同住者情况。",
        "judgment": "考虑湿疹及接触性皮炎，结合检查核实。",
        "management": "记录局部护理、本地复诊和症状变化。",
        "preconditions": "基层医生完成检查，未发现需要进一步专科检查的表现。",
    },
    {
        "id": "local-tinea",
        "channel": "local_cases",
        "codes": ["D010", "D008"],
        "title": "既往病例 · 环形红斑待镜检",
        "presentation": "环形红斑，边缘脱屑，中央变淡，基层诊所缺少真菌镜检。",
        "judgment": "体癣与湿疹需要鉴别。",
        "management": "联系可提供真菌镜检的机构进一步评估。",
        "preconditions": "镜检结果尚未知，保留原始症状和用药史。",
    },
    {
        "id": "huaxi-tinea-demo",
        "channel": "huaxi_cases",
        "codes": ["D010", "D008", "D011"],
        "title": "外部专家经验 · 环形皮疹鉴别",
        "presentation": "小腿瘙痒、环形红斑、边缘隆起脱屑，使用不明药膏后表现变化。",
        "judgment": "结合皮屑检查和接触史，鉴别真菌感染与炎症性皮炎。",
        "management": "补充既往外用药、皮损进展和真菌检查资料。",
        "preconditions": "模拟经验展示所需检查；当前患者结果须独立核实。",
    },
    {
        "id": "huaxi-scabies-demo",
        "channel": "huaxi_cases",
        "codes": ["D012", "D008"],
        "title": "外部专家经验 · 夜间瘙痒与同住者症状",
        "presentation": "指缝、腕部丘疹，夜间瘙痒明显，同住者也出现类似症状。",
        "judgment": "关注疥疮线索及其他瘙痒性皮肤病。",
        "management": "补问接触史，检查特征性皮损并评估是否需要进一步检查。",
        "preconditions": "病例中的表现和判断仅用于鉴别参考。",
    },
    {
        "id": "huaxi-pigment-demo",
        "channel": "huaxi_cases",
        "codes": ["D002", "D001", "D004"],
        "title": "外部专家经验 · 发生变化的色素皮损",
        "presentation": "色素斑增大、不对称、边界不规则、颜色深浅不均，偶有破溃。",
        "judgment": "需要专科评估并结合皮肤镜及必要的病理。",
        "management": "联系具备相应检查能力的院区，交接皮损变化时间。",
        "preconditions": "当前患者是否需活检由医生复核。",
    },
]


def knowledge():
    from ruraldoc.config import KG_EDGES_CSV
    # Only the outgoing facts are needed here; keep the desktop free of pandas.
    relations = {"has_category", "has_subcategory", "includes_disease", "has_symptom",
                 "has_visual_feature", "key_diagnostic_difference", "similar_to", "requires_referral_if"}
    facts = {}
    with KG_EDGES_CSV.open(encoding="utf-8-sig") as handle:
        for edge in csv.DictReader(handle):
            if edge.get("relation", "").strip() in relations and edge.get("target", "").strip():
                facts.setdefault(edge["source"].strip().casefold(), []).append(
                    {"relation": edge["relation"].strip(), "target": edge["target"].strip()})
    rows = []
    disease_names = {}
    with (ROOT / "data/processed/knowledge/diseases.csv").open(
        encoding="utf-8-sig"
    ) as handle:
        for row in csv.DictReader(handle):
            disease_names[row["disease_name"]] = row["disease_id"]
    with (ROOT / "data/processed/knowledge/dermnet_knowledge.csv").open(
        encoding="utf-8-sig"
    ) as handle:
        for row in csv.DictReader(handle):
            code = disease_names.get(row.get("disease_name"))
            if code not in LABELS:
                continue
            rows.append(
                {
                    "id": "kg-" + code,
                    "channel": "kg",
                    "codes": [code],
                    "title": LABELS[code] + " · 医学参考",
                    "presentation": FEATURES[code],
                    "judgment": row.get("distinguishing_features", "")[:650],
                    "management": row.get("treatment_summary", "")[:400],
                    "preconditions": row.get("referral_warning", "")[:350],
                    "graph_facts": facts.get(row["disease_name"].strip().casefold(), []),
                    "source_url": row.get("source_url", ""),
                    "synthetic": False,
                }
            )
    for item in rows:
        item["specialty"] = "dermatology"
    return (
        rows
        + reference_cards()
        + [
            dict(
                item,
                synthetic=True,
                source_url="",
                source_label=(
                    "模拟外部专家经验，非真实华西病历"
                    if item["channel"] == "huaxi_cases"
                    else "模拟历史病例"
                ),
            )
            for item in CASE_EVIDENCE
        ]
    )


# New packs augment the original skin corpus; existing identifiers remain stable.
LABELS.update({key: value["name"] for key, value in CARDS.items()})
FEATURES.update({key: value["keywords"] for key, value in CARDS.items()})
RESOURCES.extend(
    dict(
        id=key,
        name=name,
        kind="service",
        status=(
            "available"
            if key in {"general_exam", "pulse_oximetry", "abdominal_exam"}
            else "unavailable"
        ),
        quantity=1,
        unit="项",
    )
    for key, name in SERVICE_NAMES.items()
)
HOSPITALS.append(
    dict(
        id="H4",
        name="区域综合评估中心（模拟）",
        level="多科室协作医院",
        coord=[29.71, 94.51],
        services=list(SERVICE_NAMES),
        minutes=110,
        wait_minutes=20,
        intake="available",
        road="reachable",
        transport="available",
        distance_km=92,
        route_points=[[29.62, 94.31], [29.65, 94.40], [29.71, 94.51]],
        transport_modes=["ordinary", "medical_transport"],
    )
)

NEW_SCENARIO_TEXTS = {
    "respiratory": "咳嗽3天，主要干咳，夜间稍明显，没有呼吸困难。未服药，没有已知药物过敏。",
    "digestive": "肚子疼2天，肚脐周围隐痛，伴稀便每天3次，能正常饮水。没有呕血。",
    "cardiology": "心慌反复一周，每次几分钟，最近咖啡喝得多，没有胸痛或晕厥。",
    "neurology": "头痛反复一个月，近期睡眠不足，间歇发作，没有突发剧烈头痛。",
    "urology": "尿频尿痛2天，有排尿灼热，没有血尿，尚未做尿液检查。",
    "orthopaedics": "搬重物后腰痛3天，活动时加重，休息缓解，没有大小便失禁。",
    "ent": "咽痛和鼻塞3天，能正常饮水，未发现呼吸困难或吞咽困难。",
    "endocrinology": "最近一个月总是口渴，排尿增多，尚未测过血糖。",
    "rheumatology": "双手关节肿胀和晨僵2个月，活动后僵硬减轻。",
    "ophthalmology": "两只眼睛干涩一周，看屏幕后明显，没有突然看不见。",
    "dentistry": "右侧牙痛3天，遇到冷水时明显，没有面颊肿胀或吞咽困难。",
    "gynaecology": "痛经反复半年，经期开始时下腹不适，未怀孕，目前无异常出血。",
    "mental_health": "近一个月持续焦虑、过度担心，影响睡眠，没有想伤害自己的念头。",
}
SCENARIOS.insert(
    0,
    dict(
        id="general",
        name="自由主诉 · 从空白开始",
        age="",
        sex="未知",
        name_alias="新接诊",
        text="",
        needs=[],
        urgency="unknown",
        transport="unknown",
        pregnancy_status="unknown",
        goal="填写年龄及患者原话，系统自动选择问诊方向。",
    ),
)
for p in PACKS:
    if p["id"] == "dermatology":
        continue
    SCENARIOS.append(
        dict(
            id="multi_" + p["id"],
            name=p["name"] + " · 动态问诊与资源匹配",
            age=32,
            sex="女" if p["id"] == "gynaecology" else "男",
            pregnancy_status=(
                "not_pregnant" if p["id"] == "gynaecology" else "not_applicable"
            ),
            name_alias=p["name"] + "演示",
            text=NEW_SCENARIO_TEXTS[p["id"]],
            needs=p["services"],
            urgency="unknown",
            transport="unknown",
            goal="先动态问诊并复核服务需求；由医生确认紧迫程度及交通要求后完成资源匹配。",
        )
    )
    for channel, prefix in (("local_cases", "local"), ("huaxi_cases", "expert")):
        CASE_EVIDENCE.append(
            dict(
                id=f"{prefix}-{p['id']}-demo",
                channel=channel,
                codes=[c["code"] for c in p["cards"]],
                title=p["name"]
                + (
                    " · 模拟历史病例" if channel == "local_cases" else " · 模拟专家经验"
                ),
                presentation=NEW_SCENARIO_TEXTS[p["id"]],
                judgment="仅展示鉴别流程：" + "、".join(c["name"] for c in p["cards"]),
                management="先核实主诉、用药和风险，再由医生选择检查与转诊需求。",
                preconditions="人为构造的流程案例，无真实患者、华西记录或临床疗效验证。",
                specialty=p["id"],
            )
        )
