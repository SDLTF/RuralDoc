"""Reclassify the frozen v0.1.0 evidence, without changing its clinical content.

User taxonomy, 2026-11-20: explicit hospital destination/change -> 转院;
other clinical referral/specialty directions -> 一般转诊. Keep event status
separate. Do not reassess any legacy 去向待核实 record.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import gzip
import hashlib
import io
import json
import re
import shutil
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path

VERSION = '0.2.0'
BASE = Path('E:/RuralDocData/referral_dataset')
HELD = '按要求搁置'
ACTIVE = '已按新口径分类'
REVIEW = '需复核转介语义'
FILES = {
    'all': 'referral_zh_all.jsonl.gz',
    '转院': 'hospital_transfer_zh.jsonl.gz',
    '一般转诊': 'general_referral_zh.jsonl.gz',
    HELD: 'held_out_destination_unverified_zh.jsonl.gz',
    REVIEW: 'reclassification_review_zh.jsonl.gz',
}

def rx(s):
    return re.compile(s, re.I)

ZSPAN = r'[^，,。！？；;\n]{0,32}'
ESPAN = r'[^.!?;\n]{0,140}'
ZACTION = r'(?:转诊|转介|转送|转往|转至|转入|转到|转院|建议|推荐|需要|应当|最好|考虑|选择|到|去|赴|来|送|就诊|看病)'
ZHOSP = r'(?:(?:上级|大|三甲|三级|专科|其他|另一家|别的|外地|省级|市级|县级|县|省|市|人民|正规|综合|中心|当地|本地|我|本)医院|(?:三甲|三级|二级|上级|大型|正规|当地)[^，。！？；\n]{0,10}医院|上级医疗(?:机构|中心)|其他医疗机构)'
ZDEPT = r'(?:[\u4e00-\u9fff]{1,10}(?:内科|外科|专科|科室|门诊)|心内科|耳鼻喉科|眼科|儿科|妇科|产科|皮肤科|我科|本科|该科|病房|病区|重症监护|ICU|MICU|SICU|CCU|IMCU|急诊科)'
EACTION = r'\b(?:referr?(?:ed|al|als|ing|s)?|transferr?(?:ed|ing|s)?|transfer|sent|send|see|consult|visit|attend|go|went|going|seek|recommend(?:ed)?|advis(?:e|ed)|present(?:ed)?|admit(?:ted)?)\b'
ESPECIAL = r'\b(?:specialist|cardiolog\w*|neurolog\w*|surgeon|dermatolog\w*|psychiatr\w*|oncolog\w*|urolog\w*|gastroenterolog\w*|pediatric\w*|paediatric\w*|ophthalm\w*|otolaryng\w*|ENT|dentist|orthop\w*|nephrolog\w*|rheumatolog\w*|endocrinolog\w*|pulmonolog\w*|gyn[ae]+colog\w*|physician|doctor|GP)\b'
EDEPT = r'\b(?:department|ward|unit|ICU|MICU|SICU|CCU|IMCU|PACU|clinic|outpatient|inpatient|specialty|speciality|team)\b'
HOSPITAL_RULES = [
    ('zh_explicit_hospital_change', rx(r'转院|转医院|换(?:一家|家|个)?医院')),
    ('zh_hospital_destination', rx(ZACTION + ZSPAN + ZHOSP)),
    ('zh_transfer_to_named_hospital', rx(r'(?:转诊|转送|转往|转至|转入|转到|送往|送至|送到)[^，,。！？；;\n]{0,24}(?:医院|医疗中心|我院|本院)')),
    ('zh_external_origin', rx(r'(?:外院|当地医院|其他医院|基层医院|乡镇卫生院)[^。！？；\n]{0,120}(?:来我院|至我院|到我院|转入|转至|转诊|转院)')),
    ('zh_hospital_to_care', rx(ZHOSP + r'[^，,。！？；;\n]{0,20}(?:就诊|诊治|治疗|检查|救治|看病)')),
    ('en_hospital_destination', rx(EACTION + r'[^.!?;\n]{0,100}\b(?:to|at|in)\s+(?:the\s+)?(?!(?:\w+\s+){0,5}(?:department|ward|unit)\b)[^.!?;\n]{0,65}\bhospital\b(?![’\x27]s?\s+(?:\w+\s+){0,5}(?:department|ward|unit|clinic)\b)(?!\s+(?:\w+\s+){0,3}(?:department|ward|unit|clinic)\b)')),
    ('en_external_hospital_origin', rx(r'\b(?:referred|transferred|sent)\b' + ESPAN + r'\bfrom\s+[^.!?;\n]{0,55}\bhospital\b')),
    ('en_tertiary_or_other_facility', rx(EACTION + r'[^.!?;\n]{0,90}\b(?:to|at|in)\s+[^.!?;\n]{0,30}\b(?:tertiary|higher[- ]level|another|other|outside)\s+(?:\w+\s+){0,3}(?:hospital|medical cent(?:er|re)|care cent(?:er|re)|facility)\b')),
    ('en_interhospital', rx(r'\binter[- ]?hospital\s+transfer\b|\btransfer(?:red)?\s+between\s+hospitals\b')),
]
GENERAL_RULES = [
    ('zh_referral_action', rx(r'转诊|转介|转科|转送|转往|转至|转来|转入|转出|转到')),
    ('zh_specialty_visit', rx(ZACTION + ZSPAN + ZDEPT)),
    ('en_referral_action', rx(r'\b(?:referred|referral|referrals|transferred|transfer|transferring|refer)\b')),
    ('en_specialty_visit', rx(EACTION + r'[^.!?;\n]{0,70}' + ESPECIAL)),
    ('en_department_visit', rx(EACTION + r'[^.!?;\n]{0,70}' + EDEPT)),
]
NOISE = [
    ('zh_nonclinical_transfer', rx(r'(?:心理|精神|病情|状态)[^。！？；]{0,10}转至(?:良好|正常)|转入(?:肾功能不全|尿毒症|慢性期|恢复期|血液|血流|细胞)|好转出(?:院|医)')),
    ('en_nonclinical_transfer', rx(r'\b(?:embryo|blastocyst|gene|electron|nuclear|energy|heat|oxygen|protein|DNA|RNA)\s+transfer\b|\btransfer\s+caps?\b|\breferred\s+pain\b|\breferr?\w*\s+to\s+as\b|\breferring\s+to\s+the\s+(?:egg|protein|word|term)\b')),
    ('en_physical_transfer', rx(r'\btransfer\w*\s+(?:\w+\s+){0,3}(?:to|onto|into)\s+(?:a|an|the)?\s*(?:chair|wheelchair|table|couch|bed)\b')),
]
SAME_HOSPITAL = rx(r'院内转|同一(?:家)?医院|本院[^。！？；]{0,24}(?:科|病房)[^。！？；]{0,15}转|\b(?:within\s+(?:the\s+)?(?:same\s+)?hospital|intra[- ]?hospital)\b')
WARD = rx(r'ICU|MICU|SICU|CCU|IMCU|PACU|重症监护|病房|病区|手术室|恢复室|\b(?:ward|unit|intensive care|operating room|recovery room)\b')
DEPT = rx(ZDEPT + '|' + EDEPT + '|' + ESPECIAL)

def evidence(rule, match):
    return {'rule_id': rule, 'field': 'text_original', 'span': list(match.span()), 'text': match.group()}

def hits(rules, text):
    return [evidence(name, m) for name, pattern in rules if (m := pattern.search(text))]

def result(main=None, subtype=None, relation='未知', evidence_items=None, flags=None, status=ACTIVE):
    return {'version': VERSION, 'status': status, 'main_class': main, 'subtype': subtype,
            'institution_relation': relation, 'evidence': evidence_items or [], 'flags': flags or [],
            'method': '原文规则重分类，未经临床复核'}

def classify(rec):
    if rec['referral_scope'] == '去向待核实':
        return result(status=HELD, flags=['用户指定暂不重分类；原记录保持不变'])
    text = rec['text_original']
    if rec.get('source_kind') == 'structured_ehr':
        field, _, val = text.partition('=')
        ev = [{'rule_id': 'structured_field_mapping', 'field': 'text_original', 'span': [0, len(text)], 'text': text}]
        if val in {'Other Hospital', 'TRANSFER FROM HOSPITAL', 'ACUTE HOSPITAL'}:
            return result('转院', '医院之间转入转出', '跨机构', ev)
        if val in {'Skilled Nursing Facility', 'Nursing Home', 'Rehabilitation', 'REHAB', 'SKILLED NURSING FACILITY', 'TRANSFER FROM SKILLED NURSING FACILITY', 'HOSPICE', 'PSYCH FACILITY', 'CHRONIC/LONG TERM ACUTE CARE'}:
            return result('一般转诊', '护理或康复等机构转介', '跨机构', ev, ['目标为护理、康复等机构；未直接写明换医院'])
        if val in {'PHYSICIAN REFERRAL', 'CLINIC REFERRAL'}:
            return result('一般转诊', '医生或门诊转介', '未知', ev)
        same = rec['source_id'] == 'mimic_iv_demo' or val == 'Other Internal'
        return result('一般转诊', '科室或病区流转', '同一机构' if same else '未知', ev,
                      [] if same else ['单元来源或去向字段未单独证明同院关系'])
    hospital = hits(HOSPITAL_RULES, text)
    general = hits(GENERAL_RULES, text)
    # 'Transferred to the ICU at our hospital' names the hospital as the
    # department's location, not as the destination of an institution change.
    unit_destination = rx(r'\b(?:referred|transferred|sent)\s+(?:\w+\s+){0,3}(?:to|into)\s+(?:the\s+)?(?:ICU|MICU|SICU|CCU|IMCU|PACU|(?:\w+\s+){0,4}(?:ward|unit|department))\b')
    if unit_destination.search(text):
        hospital = [e for e in hospital if e['rule_id'] != 'en_hospital_destination']
    noise = hits(NOISE, text)
    # A nonclinical use of a trigger is not sufficient. Keep a genuine, separate
    # clinical referral in the same evidence window if it has independent support.
    if noise:
        masked = list(text)
        for e in noise:
            a, b = e['span']; masked[a:b] = ' ' * (b-a)
        clean = ''.join(masked)
        hospital = hits(HOSPITAL_RULES, clean)
        general = hits(GENERAL_RULES, clean)
        for e in hospital + general:
            a, b = e['span']; e['text'] = text[a:b]
        if unit_destination.search(clean):
            hospital = [e for e in hospital if e['rule_id'] != 'en_hospital_destination']
        if not hospital and not general:
            return result(status=REVIEW, evidence_items=noise, flags=['疑似非转介语义，移入单独复核文件'])
    if hospital:
        flags = ['只判定原文所述医院去向；保留原执行状态，不表示实际完成或成功']
        if SAME_HOSPITAL.search(text):
            # Same-hospital department transfer must not become interhospital
            # transfer just because the hospital is mentioned.
            explicit = [e for e in hospital if e['rule_id'] in {'zh_explicit_hospital_change', 'zh_external_origin', 'en_external_hospital_origin', 'en_interhospital', 'en_tertiary_or_other_facility'}]
            if not explicit:
                return result('一般转诊', '院内科室或病区流转', '同一机构', general or hospital)
            flags.append('同一证据段同时有院内与跨机构线索，主类按明确转院归类')
        return result('转院', '明确医院去向', '跨机构指向', hospital, flags)
    if general:
        if WARD.search(text):
            sub = '科室或病区流转'
        elif DEPT.search(text):
            sub = '专科就诊或转介'
        else:
            sub = '一般转介'
        return result('一般转诊', sub, '同一机构' if SAME_HOSPITAL.search(text) else '未知', general,
                      ['含非转介关键词，同时存在其他转介线索，建议抽查'] if noise else [])
    return result(status=REVIEW, flags=['原标签有去向，但本轮未匹配明确转介动作；保留原文待复核'])

def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')

def build(parent, out):
    if out.exists():
        raise FileExistsError('Output already exists; use a new output directory: ' + str(out))
    if out.resolve().drive.upper() != 'E:':
        raise ValueError('Dataset output must remain on E:')
    out.mkdir(parents=True)
    original_db = parent / 'referral_zh.sqlite'
    before = sha(original_db)
    source = sqlite3.connect(original_db.as_uri() + '?mode=ro', uri=True)
    source.execute('PRAGMA query_only=ON')
    target = sqlite3.connect(out / 'referral_zh.sqlite')
    target.executescript('''CREATE TABLE records (
        record_id TEXT PRIMARY KEY, case_group_id TEXT, source_id TEXT, source_kind TEXT,
        data_tier TEXT, event_status TEXT, referral_scope TEXT, split TEXT,
        referral_class TEXT, reclassification_status TEXT, referral_subtype TEXT,
        institution_relation TEXT, text_zh TEXT, text_original TEXT, json TEXT NOT NULL);
        CREATE TABLE sources (source_id TEXT PRIMARY KEY, json TEXT NOT NULL);
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);''')
    for row in source.execute('SELECT source_id,json FROM sources'):
        target.execute('INSERT INTO sources VALUES (?,?)', row)
    counts = collections.Counter(); transitions = collections.Counter(); by_source = collections.Counter()
    by_status = collections.Counter(); by_kind = collections.Counter(); subtypes = collections.Counter()
    examples = collections.defaultdict(list)
    with contextlib.ExitStack() as stack:
        streams = {}
        for key, name in FILES.items():
            raw = stack.enter_context((out / name).open('wb'))
            gz = stack.enter_context(gzip.GzipFile(filename='', fileobj=raw, mode='wb', mtime=0, compresslevel=6))
            streams[key] = stack.enter_context(io.TextIOWrapper(gz, encoding='utf-8', newline='\n'))
        for i, (raw,) in enumerate(source.execute('SELECT json FROM records ORDER BY record_id'), 1):
            r = json.loads(raw); cl = classify(r)
            # For the explicitly held-out group the stored JSON is byte-for-byte
            # identical to v0.1.0. The SQLite status column tracks exclusion only.
            if cl['status'] != HELD:
                r['classification_v2'] = cl
                raw = json.dumps(r, ensure_ascii=False, separators=(',', ':'))
            dest = cl['main_class'] if cl['status'] == ACTIVE else cl['status']
            streams['all'].write(raw + '\n'); streams[dest].write(raw + '\n')
            target.execute('INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                r['record_id'], r['case_group_id'], r['source_id'], r['source_kind'], r['data_tier'],
                r['event_status'], r['referral_scope'], r['split'], cl['main_class'], cl['status'],
                cl['subtype'], cl['institution_relation'], r['text_zh'], r['text_original'], raw))
            counts[dest] += 1; transitions[(r['referral_scope'], dest)] += 1
            by_source[(r['source_id'], dest)] += 1; by_kind[(r['source_kind'], dest)] += 1
            by_status[(dest, r['event_status'])] += 1; subtypes[(dest, cl['subtype'])] += 1
            key = (r['referral_scope'], dest)
            if len(examples[key]) < 5:
                examples[key].append({'record_id': r['record_id'], 'source_id': r['source_id'],
                                     'text_original': r['text_original'], 'text_zh': r['text_zh'],
                                     'classification_v2': cl})
            if i % 20000 == 0:
                target.commit(); print(json.dumps({'processed': i, 'counts': dict(counts)}, ensure_ascii=False), flush=True)
    target.executescript('''CREATE INDEX by_class ON records(referral_class);
        CREATE INDEX by_status ON records(reclassification_status);
        CREATE INDEX by_source ON records(source_id);
        CREATE INDEX by_legacy_scope ON records(referral_scope);
        CREATE INDEX by_group ON records(case_group_id);''')
    target.execute('INSERT INTO metadata VALUES (?,?)', ('classification_version', VERSION))
    target.execute('INSERT INTO metadata VALUES (?,?)', ('parent_sha256', before))
    target.commit()
    total = source.execute('SELECT COUNT(*) FROM records').fetchone()[0]
    assert total == sum(counts.values())
    target.close(); source.close()
    after = sha(original_db)
    assert before == after, 'Frozen source changed'
    def grouped(counter, keys):
        return [dict(zip(keys, k), count=v) for k, v in sorted(counter.items(), key=lambda kv: str(kv[0]))]
    report = {'version': VERSION, 'built_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
              'parent_version': '0.1.0', 'input_records': total,
              'records_considered': total - counts[HELD], 'counts': dict(counts),
              'classified_records': counts['转院'] + counts['一般转诊'],
              'parent_sha256_before': before, 'parent_sha256_after': after,
              'source_content_preserved': True, 'clinical_reviewed_records': 0,
              'classification_basis': '原文及结构化原字段；不依赖机器译文；不重新抓取或生成病例',
              'event_status_policy': '完全保留v0.1.0自动标签，本轮不重新判断时态、否定、询问或完成状态',
              'transitions': grouped(transitions, ['legacy_scope', 'destination']),
              'by_source': grouped(by_source, ['source_id', 'destination']),
              'by_source_kind': grouped(by_kind, ['source_kind', 'destination']),
              'by_event_status': grouped(by_status, ['destination', 'event_status']),
              'by_subtype': grouped(subtypes, ['destination', 'subtype']), 'files': FILES}
    dump(out / 'reclassification_report.json', report)
    with (out / 'audit_samples.jsonl').open('w', encoding='utf-8') as f:
        for (old, dest), items in sorted(examples.items()):
            for item in items:
                f.write(json.dumps({'legacy_scope': old, 'destination': dest, **item}, ensure_ascii=False) + '\n')
    shutil.copy2(parent / 'source_catalog.json', out / 'source_catalog.json')
    shutil.copy2(Path(__file__), out / Path(__file__).name)
    print(json.dumps({'output': str(out), 'counts': dict(counts), 'classified': report['classified_records']}, ensure_ascii=False), flush=True)
    return report

if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser()
    parser.add_argument('--parent', type=Path, default=BASE / 'release/v0.1.0')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build(args.parent.resolve(), args.output.resolve())
