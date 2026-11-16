"""Versioned, small adult demonstration packs; not complete specialty guidelines.

Reference cards are short authored Chinese summaries of the linked public pages.
Questions, routing aliases and service mappings are demo workflow configuration.
No real hospital cases, automatic prescriptions or calibrated probabilities.
"""

PACK_VERSION = "multispecialty-demo-2026-11-v1"
REVIEWED_ON = "2026-11-12"

# Complaint-specific prompts override a specialty's general feature question.
COMPLAINT_QUESTIONS = {
    "咳嗽": "咳嗽是干咳还是有痰？何时更明显，是否影响睡眠？",
    "咳痰": "痰的颜色、量和黏稠程度如何，是否带血？",
    "喘息": "喘息在什么情况下出现？持续多久，是否影响说话或活动？",
    "腹痛": "腹痛在什么位置，是什么感觉，程度如何，是否向别处转移？",
    "腹泻": "每天排便几次，粪便是水样、黏液样还是带血？饮水和尿量如何？",
    "反酸": "反酸或烧心与进食、平躺有什么关系，有没有吞咽不适？",
    "胸部不适": "胸部哪个位置不适，持续多久，与活动或休息有什么关系？",
    "心悸": "心跳是变快还是不齐，每次持续多久？有没有测过当时心率？",
    "血压异常": "测得的血压具体是多少，测量条件和复测结果如何？",
    "头痛": "头痛在什么位置，是什么感觉和程度，与以往头痛有何不同？",
    "头晕": "头晕是旋转感还是发飘，与体位有关吗，发作时能否正常行走？",
    "肢体麻木": "麻木在哪个部位，是一侧还是两侧，是否伴无力或活动障碍？",
    "尿痛": "排尿时哪个部位不适，是什么感觉，尿液颜色有何变化？",
    "尿频": "每天和夜间分别排尿几次，每次量如何，是否伴尿急？",
    "血尿": "尿液颜色、血量和出现时间如何，是否有血块或排尿困难？",
    "腰背痛": "腰背哪个部位疼痛，是否向腿部放射，活动或休息有何影响？",
    "关节痛": "哪些关节疼痛，是一侧还是两侧，是否肿胀或活动受限？",
    "扭伤": "哪里受伤、怎样受伤，是否能负重，有没有变形、麻木或局部发冷？",
}


def card(code, name, keywords, summary, source):
    return dict(code=code, name=name, keywords=keywords, summary=summary, source=source)


def pack(
    identifier, name, complaints, features, symptoms, contacts, services, risks, cards
):
    return dict(
        id=identifier,
        name=name,
        version=PACK_VERSION,
        status="adult_demo",
        clinically_validated=False,
        complaints=[
            dict(
                id=f"{identifier}_{i}",
                label=label,
                pattern=pattern,
                question=COMPLAINT_QUESTIONS.get(label, features),
            )
            for i, (label, pattern) in enumerate(complaints)
        ],
        features=features,
        symptoms=symptoms,
        contacts=contacts,
        services=services,
        risks=risks,
        cards=cards,
    )


PACKS = [
    pack(
        "respiratory",
        "呼吸",
        [
            ("咳嗽", r"咳嗽|干咳|一直咳|cough"),
            ("咳痰", r"咳痰|有痰|痰多"),
            ("喘息", r"喘息|哮鸣|气喘|哮喘"),
        ],
        "咳嗽是干咳还是有痰？若有痰，颜色和量如何，何时更明显？",
        "除了当前主诉，有没有发热、鼻部或咽部不适、胸部不适或喘息？",
        "近期有感冒接触、吸烟、粉尘接触吗？与运动、冷空气或进食有关系吗？",
        ["general_exam", "pulse_oximetry", "chest_xray"],
        ["cardiac", "bleeding"],
        [
            card(
                "R001",
                "呼吸道感染相关咳嗽",
                "咳嗽 咳痰 发热 感冒 鼻涕 咽痛",
                "感冒、流感和支气管炎等感染可伴咳嗽；需结合病程和现场检查鉴别。",
                "https://www.nhs.uk/symptoms/cough/",
            ),
            card(
                "R002",
                "哮喘",
                "咳嗽 干咳 喘息 哮鸣 夜间 运动 冷空气",
                "哮喘可出现反复咳嗽、喘息和胸闷；问诊不能替代呼吸功能等评估。",
                "https://www.nhs.uk/conditions/asthma/",
            ),
        ],
    ),
    pack(
        "digestive",
        "消化",
        [
            ("腹痛", r"腹痛|肚子疼|肚子痛|胃痛|胃疼"),
            ("腹泻", r"腹泻|拉肚子|稀便"),
            ("反酸", r"反酸|烧心|胃灼热"),
        ],
        "腹部哪个位置不适，是什么感觉、程度如何？排便次数和性状有变化吗？",
        "有没有恶心、呕吐、发热、腹胀或食欲变化？是否还能正常进食和饮水？",
        "症状与进食、排便或月经有关系吗？近期是否吃过可疑食物或外出旅行？",
        ["general_exam", "abdominal_exam", "abdominal_ultrasound"],
        ["abdominal", "bleeding"],
        [
            card(
                "G001",
                "胃肠炎 / 食源性疾病待鉴别",
                "腹痛 腹泻 稀便 恶心 呕吐 饮食",
                "腹部不适伴水样便和呕吐可见于胃肠感染或食源性疾病，仍需核实其他原因。",
                "https://www.nhs.uk/symptoms/stomach-ache/",
            ),
            card(
                "G002",
                "胃食管反流相关症状",
                "反酸 烧心 胃痛 咳嗽 饭后 平卧",
                "反流可伴烧心，也可出现反复咳嗽；需要结合症状与进食、体位的关系。",
                "https://www.nhs.uk/conditions/heartburn-and-acid-reflux/",
            ),
            card(
                "G003",
                "阑尾炎待排",
                "腹痛 右下腹 恶心 呕吐",
                "右下腹痛需要考虑阑尾炎等原因；明显加重或急性严重腹痛需现场评估。",
                "https://www.nhs.uk/symptoms/stomach-ache/",
            ),
        ],
    ),
    pack(
        "cardiology",
        "心血管",
        [
            ("胸部不适", r"胸痛|胸疼|胸闷"),
            ("心悸", r"心悸|心慌|心跳快|心跳不齐"),
            ("血压异常", r"血压高|血压升高|高血压|血压低"),
        ],
        "胸部或心跳不适每次持续多久，与活动、休息或体位有什么关系？若测过血压和心率，请给出数值与时间。",
        "发作时还有哪些不适？有没有头晕、乏力或活动耐受变化？",
        "近期睡眠、运动、咖啡或饮酒情况如何？有无相关家族史？",
        ["general_exam", "ecg"],
        ["cardiac", "stroke"],
        [
            card(
                "C001",
                "心律失常待鉴别",
                "心悸 心慌 心跳快 心跳不齐",
                "心悸有多种诱因，心律失常是其中之一；心电图可帮助进一步判断。",
                "https://www.nhs.uk/symptoms/heart-palpitations/",
            ),
            card(
                "C002",
                "心绞痛 / 冠脉相关胸痛待排",
                "胸痛 胸闷 活动 压迫感",
                "心绞痛和心肌梗死可有相似胸部症状；危险表现应优先急救评估。",
                "https://www.nhs.uk/symptoms/chest-pain/",
            ),
            card(
                "C003",
                "高血压待确认",
                "血压高 血压升高 高血压",
                "高血压常无明显症状，需实际测量及必要的复测，不能仅由头痛判定。",
                "https://www.nhs.uk/conditions/high-blood-pressure/",
            ),
            card(
                "C004",
                "低血压相关症状待确认",
                "血压低 低血压 头晕 发飘 晕厥",
                "低血压有时没有症状，也可伴头晕或乏力；需核实实际读数、症状和原因。",
                "https://www.nhs.uk/conditions/low-blood-pressure-hypotension/",
            ),
        ],
    ),
    pack(
        "neurology",
        "神经",
        [
            ("头痛", r"头痛|头疼|偏头痛"),
            ("头晕", r"头晕|眩晕|天旋地转"),
            ("肢体麻木", r"手麻|脚麻|肢体麻木"),
        ],
        "不适在什么部位、是什么感觉？头晕是旋转感还是发飘，发作时能否正常行走？",
        "是否伴恶心、视听变化或其他神经症状？日常活动受到什么影响？",
        "与睡眠、压力、体位或经期是否有关？近期有没有外伤？",
        ["general_exam", "neurological_exam"],
        ["stroke", "sudden_headache"],
        [
            card(
                "N001",
                "偏头痛待鉴别",
                "头痛 头疼 偏头痛 头晕 恶心",
                "严重或反复头痛可与偏头痛有关，需要结合发作特点并排查危险信号。",
                "https://www.nhs.uk/symptoms/headaches/",
            ),
            card(
                "N002",
                "体位性低血压待鉴别",
                "头晕 发飘 起身 站立 血压低",
                "突然起立时出现头晕，可考虑体位相关血压下降，需要实际检查。",
                "https://www.nhs.uk/symptoms/dizziness/",
            ),
            card(
                "N003",
                "内耳相关眩晕待鉴别",
                "眩晕 天旋地转 头晕 耳鸣 听力",
                "旋转感或失衡伴听力变化可能涉及内耳，需要结合检查与其他原因鉴别。",
                "https://www.nhs.uk/symptoms/dizziness/",
            ),
            card(
                "N004",
                "肢体感觉异常 / 神经受压等原因待鉴别",
                "手麻 脚麻 肢体麻木 针刺感 受压",
                "麻木和针刺感可与神经受压等多种原因有关；持续或反复出现需检查原因，不能仅凭问诊确定。",
                "https://www.nhs.uk/symptoms/pins-and-needles/",
            ),
        ],
    ),
    pack(
        "urology",
        "泌尿",
        [
            ("尿痛", r"尿痛|排尿疼|小便疼|排尿灼热"),
            ("尿频", r"尿频|尿急|小便频繁"),
            ("血尿", r"血尿|尿血|尿里有血"),
        ],
        "排尿不适具体是什么感觉？次数、尿量、颜色或尿流有何变化？",
        "有没有发热、寒战、腰腹痛或恶心？症状是否正在加重？",
        "是否反复发生，有无尿路结石、留置导尿管或相关检查史？",
        ["general_exam", "urinalysis", "urinary_ultrasound"],
        ["abdominal"],
        [
            card(
                "U001",
                "尿路感染待鉴别",
                "尿痛 尿频 尿急 小便疼 排尿灼热 血尿",
                "尿路感染可伴排尿痛、尿频、尿急等；需医生评估，必要时进行尿液检查。",
                "https://www.nhs.uk/conditions/urinary-tract-infections-utis/",
            ),
            card(
                "U002",
                "泌尿系结石待鉴别",
                "腰痛 腹痛 尿频 血尿 绞痛 腹股沟",
                "结石可引起腰腹部疼痛并向腹股沟放射；严重疼痛、发热需要及时现场评估。",
                "https://www.nhs.uk/conditions/kidney-stones/",
            ),
        ],
    ),
    pack(
        "orthopaedics",
        "骨科",
        [
            ("腰背痛", r"腰痛|腰疼|背痛|背疼"),
            ("关节痛", r"关节痛|膝痛|膝盖疼|肩痛"),
            ("扭伤", r"扭伤|拉伤|崴脚"),
        ],
        "疼痛或受伤在什么部位？是否向其他部位放射，活动或负重受到什么影响？",
        "有没有肿胀、发热、麻木或无力？大小便和会阴感觉有无新变化？",
        "是否有搬重物、跌倒、扭伤或其他外伤？休息和活动分别有什么影响？",
        ["general_exam", "musculoskeletal_exam", "bone_xray"],
        ["spinal", "limb_injury"],
        [
            card(
                "O001",
                "肌肉拉伤 / 机械性腰背痛待鉴别",
                "腰痛 背痛 拉伤 扭伤 搬重物",
                "肌肉拉伤是腰背痛的一种常见原因；需核实损伤机制及神经系统表现。",
                "https://www.nhs.uk/conditions/back-pain/",
            ),
            card(
                "O002",
                "腰椎间盘或坐骨神经相关症状待鉴别",
                "腰痛 背痛 腿痛 放射 麻木",
                "椎间盘问题或坐骨神经受累可与背痛有关；有大小便或会阴感觉改变时需立即评估。",
                "https://www.nhs.uk/conditions/back-pain/",
            ),
            card(
                "O003",
                "骨关节炎待鉴别",
                "关节痛 膝痛 膝盖疼 僵硬 活动受限",
                "骨关节炎可有疼痛、僵硬和活动困难，需要医生结合检查确认。",
                "https://www.nhs.uk/conditions/osteoarthritis/",
            ),
            card(
                "O004",
                "扭伤 / 软组织拉伤待鉴别",
                "扭伤 崴脚 拉伤 肿胀 瘀青 负重",
                "扭伤或拉伤可有疼痛、肿胀和负重困难；变形、麻木或局部发冷等需要立即现场评估。",
                "https://www.nhs.uk/conditions/sprains-and-strains/",
            ),
        ],
    ),
    pack(
        "ent",
        "耳鼻喉",
        [
            ("咽痛", r"咽痛|喉(?:咙|喽|部)?[疼痛]|嗓子[疼痛]"),
            ("耳痛", r"耳痛|耳朵疼|耳鸣"),
            ("鼻部不适", r"鼻塞|流鼻涕|流涕|打喷嚏|鼻痒"),
        ],
        "主要不适在耳、鼻还是咽喉？哪一侧、程度如何，有无分泌物或声音变化？",
        "有没有发热、咳嗽、听力变化或吞咽不适？是否影响饮水？",
        "近期有感冒接触、过敏原、游泳、耳部操作或较多用嗓吗？",
        ["general_exam", "ent_exam"],
        [],
        [
            card(
                "E001",
                "咽喉炎 / 扁桃体炎待鉴别",
                "咽痛 喉咙疼 嗓子疼 咳嗽 发热 吞咽",
                "病毒感染常可引起咽痛，也需结合检查鉴别喉炎、扁桃体炎等。",
                "https://www.nhs.uk/symptoms/sore-throat/",
            ),
            card(
                "E002",
                "耳部感染待鉴别",
                "耳痛 耳朵疼 发热 耳分泌物 听力",
                "耳痛可与耳部感染有关，也有其他原因；听力变化或分泌物需要检查。",
                "https://www.nhs.uk/symptoms/earache/",
            ),
            card(
                "E003",
                "过敏性鼻炎待鉴别",
                "鼻塞 流鼻涕 鼻痒 打喷嚏 咳嗽 过敏",
                "过敏性鼻炎可伴鼻痒、喷嚏、流涕及咳嗽，需核实诱因和伴随症状。",
                "https://www.nhs.uk/conditions/allergic-rhinitis/",
            ),
        ],
    ),
    pack(
        "dermatology",
        "皮肤",
        [
            ("皮疹", r"皮疹|皮损|红斑|丘疹|脱屑|湿疹|皮炎|癣|疥疮"),
            ("瘙痒", r"瘙痒|身上.{0,4}痒|皮肤.{0,4}痒"),
            ("色素皮损", r"色素斑|色素痣|黑痣|颜色深浅不均"),
        ],
        "皮损在哪些部位？看起来是什么形态，有无颜色或范围变化？",
        "主要是瘙痒还是疼痛？有没有发热、渗液或夜间加重？",
        "同住者是否有类似症状？有没有新洗护品、动物或其他接触？",
        ["skin_exam"],
        ["severe_skin", "infection"],
        [],
    ),
    pack(
        "endocrinology",
        "内分泌",
        [
            ("多饮多尿", r"多饮|多尿|总是口渴|一直口渴|血糖高"),
            ("怕热消瘦", r"怕热|手抖|不明原因消瘦|体重下降"),
        ],
        "饮水、排尿、食欲和体重怎样变化？有测过血糖或甲状腺功能吗？",
        "有没有明显乏力、心悸、怕热、手抖或视力变化？",
        "有无相关家族史，近期饮食、用药或生活方式有何变化？",
        ["general_exam", "blood_glucose", "thyroid_test"],
        ["cardiac"],
        [
            card(
                "M001",
                "糖尿病待排",
                "多饮 多尿 口渴 血糖高 乏力 体重下降",
                "持续口渴、尿量增加、疲劳和非主动减重可见于糖尿病，需医学检查。",
                "https://www.nhs.uk/conditions/diabetes/",
            ),
            card(
                "M002",
                "甲状腺功能亢进待鉴别",
                "怕热 手抖 心悸 心慌 体重下降 多汗",
                "甲亢可伴怕热、心悸、震颤和体重下降；需要结合相关检查鉴别。",
                "https://www.nhs.uk/conditions/overactive-thyroid-hyperthyroidism/symptoms/",
            ),
        ],
    ),
    pack(
        "rheumatology",
        "风湿免疫",
        [
            ("晨僵", r"晨僵|早晨.{0,4}僵硬"),
            ("多关节肿痛", r"多关节|双手.{0,4}肿|关节肿胀"),
        ],
        "哪些关节受累、是否对称？晨起僵硬持续多久，活动后怎样变化？",
        "有没有发热、乏力、皮肤或眼部变化？活动受到什么影响？",
        "有无类似发作或家族史，近期感染或用药情况如何？",
        ["general_exam", "musculoskeletal_exam", "inflammation_test"],
        [],
        [
            card(
                "F001",
                "类风湿关节炎待鉴别",
                "晨僵 多关节 关节肿胀 对称 双手 疼痛",
                "类风湿关节炎可有疼痛、肿胀和晨僵，常涉及手足小关节，需要专科评估。",
                "https://www.nhs.uk/conditions/rheumatoid-arthritis/symptoms/",
            ),
        ],
    ),
    pack(
        "ophthalmology",
        "眼科",
        [("眼红", r"眼红|眼睛红|眼分泌物"), ("眼干", r"眼干|眼睛干|眼涩|视物模糊")],
        "是一只还是两只眼不适？有无分泌物、异物感或视力变化？",
        "有没有眼痛、畏光、头痛或恶心？症状是否突然出现？",
        "是否戴隐形眼镜、长时间看屏幕，或有外伤、化学品接触？",
        ["general_exam", "eye_exam"],
        ["vision"],
        [
            card(
                "V001",
                "结膜炎待鉴别",
                "眼红 眼睛红 眼分泌物 流泪 眼痒",
                "结膜炎可伴眼红、异物感、分泌物或流泪；感染与过敏等原因需要鉴别。",
                "https://www.nhs.uk/conditions/conjunctivitis/",
            ),
            card(
                "V002",
                "干眼相关症状待鉴别",
                "眼干 眼涩 眼睛干 异物感 视物模糊",
                "干眼可有干涩、异物感、红眼或视物模糊，需结合用眼与检查情况判断。",
                "https://www.nhs.uk/symptoms/dry-eyes/",
            ),
        ],
    ),
    pack(
        "dentistry",
        "口腔",
        [("牙痛", r"牙痛|牙疼|牙齿疼"), ("牙龈肿痛", r"牙龈肿|牙龈痛|牙龈出血")],
        "哪颗牙或哪一侧疼痛？冷热、甜食或咬合会不会诱发，有无面颊肿胀？",
        "有没有发热、口中异味、张口或吞咽困难？",
        "近期是否有牙科治疗、牙齿外伤或类似发作？",
        ["general_exam", "dental_exam"],
        [],
        [
            card(
                "T001",
                "龋齿待鉴别",
                "牙痛 牙疼 冷热 甜食 牙洞",
                "龋齿可能导致牙痛和冷热甜食刺激痛，需要牙科检查。",
                "https://www.nhs.uk/conditions/tooth-decay/",
            ),
            card(
                "T002",
                "牙源性脓肿待排",
                "牙痛 牙龈肿 牙龈痛 面颊肿 发热",
                "牙源性脓肿可伴明显牙痛、肿胀和发热，需要及时牙科处理。",
                "https://www.nhs.uk/conditions/dental-abscess/",
            ),
        ],
    ),
    pack(
        "gynaecology",
        "妇科",
        [
            ("经期疼痛", r"痛经|经期疼痛|月经.{0,3}痛"),
            ("分泌物异常", r"白带|阴道分泌物|外阴瘙痒|阴道痒"),
        ],
        "症状与月经有何关系？是否有异常出血或分泌物的颜色、气味变化？",
        "有没有下腹痛、发热或排尿不适？目前是否可能怀孕或处于产后？",
        "近期是否使用新清洁用品、药物，或有相关检查和治疗？",
        ["general_exam", "gynaecology_exam"],
        ["abdominal", "bleeding"],
        [
            card(
                "W001",
                "痛经相关症状待鉴别",
                "痛经 经期疼痛 月经 腹痛",
                "经期疼痛可能与月经相关，也可能有其他妇科原因，需要结合症状和检查。",
                "https://www.nhs.uk/symptoms/period-pain/",
            ),
            card(
                "W002",
                "阴道炎相关症状待鉴别",
                "白带 阴道分泌物 外阴瘙痒 阴道痒",
                "阴道炎可有瘙痒、疼痛或分泌物变化；感染、刺激等原因需要鉴别。",
                "https://www.nhs.uk/conditions/vaginitis/",
            ),
        ],
    ),
    pack(
        "mental_health",
        "精神心理",
        [("焦虑", r"焦虑|过度担心|紧张不安"), ("情绪低落", r"情绪低落|抑郁|失去兴趣")],
        "这些感受持续多久、出现多频繁？对工作、社交和日常生活有何影响？",
        "睡眠、食欲、精力和注意力有什么变化？现在是否有伤害自己的想法或安全担忧？",
        "近期有哪些压力或生活变化？是否有可信任的人提供支持？",
        ["general_exam", "mental_health_assessment"],
        ["self_harm"],
        [
            card(
                "P001",
                "焦虑相关症状待评估",
                "焦虑 过度担心 紧张不安 失眠 心悸",
                "难以控制的持续担忧及生活影响需要专业评估；一时焦虑并不等于焦虑障碍。",
                "https://www.nhs.uk/mental-health/conditions/generalised-anxiety-disorder-gad/",
            ),
            card(
                "P002",
                "抑郁相关症状待评估",
                "情绪低落 抑郁 失去兴趣 睡眠 精力",
                "持续低落、兴趣减少及功能影响需要专业评估；自伤想法需要优先处理。",
                "https://www.nhs.uk/mental-health/conditions/depression-in-adults/symptoms/",
            ),
        ],
    ),
]

REGISTRY = {item["id"]: item for item in PACKS}
CARDS = {c["code"]: dict(c, specialty=p["id"]) for p in PACKS for c in p["cards"]}
SERVICE_NAMES = {
    "general_exam": "全科查体与生命体征",
    "pulse_oximetry": "血氧测量",
    "chest_xray": "胸部影像检查",
    "abdominal_exam": "腹部查体",
    "abdominal_ultrasound": "腹部超声",
    "ecg": "心电图",
    "neurological_exam": "神经系统查体",
    "urinalysis": "尿液检查",
    "urinary_ultrasound": "泌尿系超声",
    "musculoskeletal_exam": "肌骨检查",
    "bone_xray": "骨关节影像检查",
    "ent_exam": "耳鼻喉检查",
    "blood_glucose": "血糖检测",
    "thyroid_test": "甲状腺功能检查",
    "inflammation_test": "炎症指标检查",
    "eye_exam": "眼科检查",
    "dental_exam": "口腔检查",
    "gynaecology_exam": "妇科检查",
    "mental_health_assessment": "精神心理专业评估",
}


def public_registry():
    return [
        dict(
            id=p["id"],
            name=p["name"],
            version=p["version"],
            status=p["status"],
            complaints=[c["label"] for c in p["complaints"]],
            services=p["services"],
            candidate_count=len(p["cards"]) if p["id"] != "dermatology" else 12,
            clinically_validated=False,
        )
        for p in PACKS
    ]


def reference_cards():
    return [
        dict(
            id="kg-" + code,
            channel="kg",
            codes=[code],
            title=c["name"] + " · 医学参考摘要",
            presentation=c["keywords"],
            judgment=c["summary"],
            management="由医生结合现场检查决定处置和是否转诊，不提供自动处方。",
            preconditions="限成人演示；非完整诊疗指南，不适用于自动确诊。",
            source_url=c["source"],
            source_label="NHS 公开资料 · 人工编写中文摘要",
            reviewed_on=REVIEWED_ON,
            specialty=c["specialty"],
            pack_version=PACK_VERSION,
            synthetic=False,
            clinically_validated=False,
        )
        for code, c in CARDS.items()
    ]
