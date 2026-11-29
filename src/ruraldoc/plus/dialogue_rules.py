"""Versioned demonstration policy, separate from the model's stopping decisions."""

import re
from .interview_language import CHEST_PAIN

RULE_VERSION = "multispecialty-dialogue-2026-11-v3"
MAX_ROUNDS = 8
MAX_NO_PROGRESS = 2
MAX_ASKS_PER_FIELD = 2

RED_FLAGS = [
    {
        "id": "airway",
        "label": "呼吸困难、喉舌突然肿胀或吞咽困难",
        "source": "https://www.nhs.uk/conditions/anaphylaxis/",
    },
    {
        "id": "consciousness",
        "label": "意识异常、叫不醒或口唇发紫",
        "source": "https://www.nhs.uk/conditions/anaphylaxis/",
    },
    {
        "id": "severe_skin",
        "label": "广泛起疱或脱皮，伴口眼黏膜损害或新药后迅速恶化",
        "source": "https://www.nhs.uk/conditions/stevens-johnson-syndrome/",
    },
    {
        "id": "infection",
        "label": "红肿热痛迅速加重，伴高热、寒战或明显全身不适",
        "source": "https://www.nhs.uk/conditions/cellulitis/",
    },
]
RED_FLAGS.extend(
    [
        {
            "id": "cardiac",
            "label": "持续不缓解的胸痛，或胸痛伴冷汗、气促或晕厥",
            "source": "https://www.nhs.uk/symptoms/chest-pain/",
        },
        {
            "id": "stroke",
            "label": "突发口角歪斜、言语不清或一侧肢体无力",
            "source": "https://www.nhs.uk/conditions/stroke/symptoms/",
        },
        {
            "id": "sudden_headache",
            "label": "突发极剧烈头痛，或伴抽搐、意识异常",
            "source": "https://www.nhs.uk/symptoms/headaches/",
        },
        {
            "id": "abdominal",
            "label": "突然严重腹痛，或腹痛伴无法排尿、无法排便排气",
            "source": "https://www.nhs.uk/symptoms/stomach-ache/",
        },
        {
            "id": "bleeding",
            "label": "呕血、大量咳血、大量便血或黑色柏油样便",
            "source": "https://www.nhs.uk/symptoms/stomach-ache/",
        },
        {
            "id": "spinal",
            "label": "腰背痛伴新发大小便障碍、会阴麻木或双腿无力",
            "source": "https://www.nhs.uk/conditions/back-pain/",
        },
        {
            "id": "vision",
            "label": "突然看不见或新发明显视力丧失",
            "source": "https://www.nhs.uk/conditions/stroke/symptoms/",
        },
        {
            "id": "limb_injury",
            "label": "受伤部位明显变形、麻木，或发青发冷",
            "source": "https://www.nhs.uk/conditions/sprains-and-strains/",
        },
        {
            "id": "self_harm",
            "label": "当前自伤、自杀想法或无法保证自身安全",
            "source": "https://www.nhs.uk/mental-health/conditions/depression-in-adults/symptoms/",
        },
    ]
)
FLAG_IDS = {item["id"] for item in RED_FLAGS}
FIELDS = {
    "course": {
        "label": "病程与变化",
        "question": "皮损从什么时候开始？最近范围、颜色或严重程度有什么变化？",
    },
    "skin": {
        "label": "部位与形态",
        "question": "皮损在哪些部位？看起来是红斑、丘疹、环形脱屑还是其他形态？",
    },
    "symptoms": {
        "label": "伴随症状",
        "question": "主要是瘙痒还是疼痛？有没有发热、渗液，或夜间加重？",
    },
    "medications": {
        "label": "用药与过敏",
        "question": "最近新增或外用过哪些药物？用了多久、效果如何，有没有已知药物过敏？",
    },
    "contacts": {
        "label": "接触与诱因",
        "question": "这次不舒服出现前，你有没有用过新的洗护品？记不清可以直接说。",
    },
    "history": {
        "label": "既往史与特殊情况",
        "question": "以前有类似皮疹或慢性病吗？是否存在免疫抑制、妊娠等需要医生特别考虑的情况？",
    },
}
SCREEN_QUESTION = "先核实下方与当前主诉相关的危险信号。请逐项选择“有”“未见”或“不确定”；如果出现紧急危险表现，不要等待模型继续回答。"
EMERGENCY_MESSAGE = "已停止常规问诊：发现需立即评估的危险信号。请立即联系现场医护或当地急救服务，不要等待模型继续回答。系统仅记录风险与交接，不自动拨号或安排真实转运。"

STOP_RULES = [
    {"id": "decision_ready", "label": "当前决策资料可供复核", "action": "列出剩余未知项并交医生确认。"},
    {"id": "objective_required", "label": "需要客观信息或历史记录", "action": "停止重复追问，记录获取方式并交医生安排。"},
    {"id": "fact_conflict", "label": "患者事实存在冲突", "action": "保留原记录及新回答，交医生核实。"},
    {
        "id": "scope_mismatch",
        "label": "缺少已覆盖主诉或检索证据",
        "action": "保留原话并转人工，不强行生成候选。这不等于急救红旗。",
    },
    {
        "id": "special_population",
        "label": "儿童或孕产妇需专业接管",
        "action": "保留记录，停止使用成人知识包；风险信号仍可立即上报。",
    },
    {
        "id": "clinical_assessment",
        "label": "需要及时现场评估",
        "action": "停止普通追问，交医生确认紧迫程度与所需检查。",
    },
    {
        "id": "red_flag",
        "label": "危险信号命中",
        "action": "立即停止常规问诊，锁定急救协调，由现场医护评估。",
    },
    {
        "id": "risk_uncertain",
        "label": "危险信号无法确认",
        "action": "停止自动追问并交医生核实，不把未知视为未见。",
    },
    {
        "id": "information_ready",
        "label": "当前问诊信息已可供复核，风险排查完成",
        "action": "生成摘要，等待医生确认写入病历后再研判。",
    },
    {
        "id": "unknowns_preserved",
        "label": "可询问信息已记录，仍有患者无法回忆的项目",
        "action": "保留未知回答与原话，停止重复追问，由医生复核。",
    },
    {
        "id": "no_progress",
        "label": "连续 2 轮没有补齐新信息",
        "action": "保留未知项，停止循环追问，交医生接管。",
    },
    {
        "id": "round_limit",
        "label": "达到 8 轮回答上限",
        "action": "停止自动对话并交医生接管；这是演示流程上限。",
    },
    {
        "id": "user_stop",
        "label": "用户要求结束或医生接管",
        "action": "立即结束自动追问并保留记录。",
    },
    {
        "id": "model_error",
        "label": "模型不可用或输出校验失败",
        "action": "保留已提交的回答，转医生接管，不生成假回答。",
    },
    {
        "id": "session_expired",
        "label": "会话超过 30 分钟",
        "action": "停止自动对话，请医生重新核实患者当前状态。",
    },
    {
        "id": "patient_changed",
        "label": "问诊期间病历改变",
        "action": "停止旧版本问诊，基于新病历重新核实。",
    },
]

PATTERNS = {
    "airway": r"呼吸困难|喘不上气|喘不过气|呼吸费劲|呼吸很费力|无法呼吸|喉[咙部]?[^，。；]{0,3}肿[胀了]?|舌头?[^，。；]{0,3}肿[胀了]?|吞咽困难|嘴唇突然肿",
    "consciousness": r"意识不清|意识模糊|神志不清|叫不醒|昏迷|嘴唇发紫|口唇发紫|晕倒后未醒",
    "blisters": r"大面积[^，。；]{0,6}(?:起疱|水疱|脱皮)|全身[^，。；]{0,6}(?:起疱|水疱|脱皮)|广泛[^，。；]{0,6}(?:起疱|水疱|脱皮)|皮肤大片剥脱",
    "mucosa": r"口腔[^，。；]{0,5}(?:糜烂|溃烂|水疱)|眼[睛部]?[^，。；]{0,5}(?:糜烂|疼痛|水疱)|新药|新吃的药|刚开始服药",
    "skin_infection": r"红肿热痛|红肿[^，。；]{0,6}(?:加重|扩散)|疼痛[^，。；]{0,6}(?:剧烈|加重)|剧烈疼痛",
    "systemic": r"高热|高烧|寒战|明显全身不适|发热[^，。；]{0,3}39|体温[^，。；]{0,3}39",
}


def mentions(text, pattern):
    """Conservative clause handling; never use keyword absence to clear a screen."""
    found = []
    for clause in re.split(r"[，。；;!?！？\n]|但是|但现在|但|不过|然而|可是", text):
        for match in re.finditer(pattern, clause):
            prefix, suffix = clause[: match.start()], clause[match.end() :]
            uncertain = bool(
                re.search(
                    r"不确定|不清楚|有没有|是否|可能|如果|假如|曾经|以前|过去|家人|妈妈|爸爸|母亲|父亲|朋友",
                    prefix,
                )
            )
            negated = bool(
                re.search(
                    r"没有|否认|未诉|未见|未发现|没发现|未出现|不伴|不存在|无", prefix
                )
            )
            negated = negated or bool(
                re.match(r"\s*[:：]?\s*(?:没有|未见|不存在|无)", suffix)
            )
            if re.search(r"不是没有|并非没有|否认没有|不能排除", prefix):
                uncertain, negated = True, False
            if uncertain:
                found.append({"status": "unknown", "quote": clause.strip()[:300]})
            elif not negated:
                found.append({"status": "present", "quote": clause.strip()[:300]})
    return found


def scan_red_flags(text):
    matches = {key: mentions(text, pattern) for key, pattern in PATTERNS.items()}
    hits = []
    for key in ("airway", "consciousness"):
        for item in matches[key]:
            hits.append(dict(item, id=key, origin="text_rule"))
    for flag, left, right in (
        ("severe_skin", "blisters", "mucosa"),
        ("infection", "skin_infection", "systemic"),
    ):
        if matches[left] and matches[right]:
            positive = all(
                any(x["status"] == "present" for x in matches[key])
                for key in (left, right)
            )
            hits.append(
                dict(
                    id=flag,
                    status="present" if positive else "unknown",
                    quote=matches[left][0]["quote"] + "；" + matches[right][0]["quote"],
                    origin="text_rule",
                )
            )
    extra = {
        "stroke": r"突然[^，。；]{0,6}(?:口齿不清|说话不清|一侧无力|半边无力|嘴歪)|口角歪斜|突然[^，。；]{0,4}(?:左|右)(?:手|腿|侧)[^，。；]{0,4}无力",
        "sudden_headache": r"突然[^，。；]{0,5}(?:剧烈头痛|头痛欲裂)|突发[^，。；]{0,5}剧烈头痛|这辈子最严重的头痛",
        "abdominal": r"突然[^，。；]{0,5}(?:剧烈腹痛|剧烈肚子痛|肚子剧痛)|突发[^，。；]{0,5}剧烈腹痛",
        "bleeding": r"呕血|吐血|大量咳血|大量便血|柏油样便",
        "vision": r"突然看不见|突然失明|突发视力丧失",
        "self_harm": r"想自杀|想结束生命|想伤害自己|正在自残|无法保证自己安全",
        "cardiac": rf"(?:{CHEST_PAIN})[^，。；]{{0,6}}(?:持续不缓解|一直不缓解)|持续不缓解的(?:{CHEST_PAIN})",
    }
    for key, pattern in extra.items():
        hits.extend(
            dict(item, id=key, origin="text_rule") for item in mentions(text, pattern)
        )
    for flag, left, right in (
        ("cardiac", CHEST_PAIN, r"冷汗|大汗|气促|呼吸困难|晕厥"),
        ("spinal", r"腰痛|背痛|腰疼|背疼", r"会阴麻木|大小便失禁|双腿无力|尿不出来"),
        ("abdominal", r"腹痛|肚子痛|肚子疼", r"无法排尿|尿不出来|无法排便排气"),
        (
            "limb_injury",
            r"扭伤|崴脚|受伤|摔伤",
            r"明显变形|已经变形|受伤部位麻木|脚麻木|手麻木|局部发冷|受伤部位发青",
        ),
    ):
        a, b = mentions(text, left), mentions(text, right)
        if a and b:
            positive = any(x["status"] == "present" for x in a) and any(
                x["status"] == "present" for x in b
            )
            hits.append(
                dict(
                    id=flag,
                    status="present" if positive else "unknown",
                    quote=a[0]["quote"] + "；" + b[0]["quote"],
                    origin="text_rule",
                )
            )
    # These symptoms warrant clinician assessment, not an automatic emergency diagnosis.
    for item in mentions(text, r"咳血|咯血|血尿|尿血|" + CHEST_PAIN):
        hits.append(
            dict(item, id="clinical_assessment", severity="urgent", origin="text_rule")
        )
    return hits


def policy():
    from .dialogue_scope import SCOPE_NOTICE

    return dict(
        version=RULE_VERSION,
        max_rounds=MAX_ROUNDS,
        max_no_progress=MAX_NO_PROGRESS,
        fields=FIELDS,
        red_flags=RED_FLAGS,
        stop_rules=STOP_RULES,
        scope_notice=SCOPE_NOTICE,
        note="成人多科室演示；不是完整急诊筛查，未命中不代表排除风险。儿童与孕产妇转专业接管。规则与轮数阈值未经临床验证。",
    )
