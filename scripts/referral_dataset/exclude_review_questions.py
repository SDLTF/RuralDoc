"""Remove question-containing evidence records from the active 6,902 review pool.

Keep originals and a decision ledger. Does not mutate the frozen v0.2.0 corpus.
"""
from pathlib import Path
import collections,copy,hashlib,json,re,shutil,sys

BASE=Path('E:/RuralDocData/referral_dataset')
OUT=BASE/'review/2026-11-20'
POLICY='2026-11-20-question-filter-v1'

def question_signals(r):
    text=r['text_original'];role=r.get('speaker_role');lang=r.get('original_language')
    rules=[('question_mark',r'[？?]')]
    if lang=='zh':
        rules.extend([
            ('direct_request',r'请问|想问(?:问|下|一下)?|求问|请教|我想知道|想了解一下|谁能告诉我|求助|恳请|求解'),
            ('question_particle',r'吗(?!啡)|(?:呢|么)(?=[？?。.!！\s]*$)'),
            ('question_opening',r'^(?:(?:健康咨询描述|问题描述|咨询内容)[：:]\s*)?(?:请问\s*)?(?:为什么|为何|怎么办|怎么回事|哪家|哪一个|哪种|哪里|哪儿|何处|如何|怎样|什么(?:是|叫)|是否需要|要不要|能否|可否)'),
            ('question_ending',r'(?:哪家(?:最好|好|比较好)|哪里(?:最好|好)|多少钱|多少费用|怎么治疗|如何治疗|怎么办|怎么回事|怎么样|是否需要转院|要不要转院|什么科)(?:[。.!！…\s]*)$'),
        ])
        if role in ('患者','提问'):
            rules.append(('patient_interrogative',r'为什么|为何|怎么|如何|怎样|哪里|哪儿|哪家|哪个|哪一|何时|什么|多少|能否|可否|是否|是不是|能不能|可不可以|有没有|要不要|需不需要|会不会|有否|多高|多长时间|能治好不'))
            rules.append(('patient_request_for_answer',r'希望.{0,20}(?:指导|解答|告诉)|请.{0,12}(?:解答|指点|帮忙|指导)|帮(?:我|忙).{0,12}(?:看看|看下|解答)|望.{0,8}(?:回复|解答)'))
    else:
        rules.append(('english_question_opening',r'(?:^|[.!]\s*)(?:(?:hi|hello)[,\s]+)?(?:what|why|where|when|how|which|who)\s+(?:is|are|was|were|do|does|did|can|could|should|would|will|to|much|many|long|about)\b|(?:^|[.!]\s*)(?:should|could|can|would|do|does|is|are|am)\s+(?:i|we|you|he|she|it|there|this|my)\b'))
        if role in ('患者','提问'):
            rules.append(('english_patient_question',r'\b(?:please (?:tell|advise|help)|i (?:want|would like) to know|i wonder|can anyone|could someone|how (?:can|do|should)|what (?:can|do|should))\b'))
    result=[]
    for name,pat in rules:
        m=re.search(pat,text,re.I)
        if m:result.append({'rule':name,'field':'text_original','span':list(m.span()),'text':m.group()})
    return result

def run():
    backup=OUT/'history/before_question_exclusion'
    backup.mkdir(parents=True,exist_ok=True)
    files=['review_data.json','分组明细.jsonl','分组统计.json','转诊候选人工复核.html','使用说明.md','页面验证报告.json']
    for name in files:
        if not (backup/name).exists():shutil.copy2(OUT/name,backup/name)
    original=json.loads((backup/'review_data.json').read_text(encoding='utf-8'))
    assert original['total']==6902
    data=copy.deepcopy(original);kept=[];excluded=[];reasons=collections.Counter()
    for r in original['records']:
        signals=question_signals(r)
        if signals:
            excluded.append({**r,'question_exclusion':{'policy':POLICY,'action':'exclude','action_label':'剔除','reason':'用户要求剔除问句；含问句的整条证据记录移出审核主视图','signals':signals}})
            reasons.update(s['rule'] for s in signals)
        else:kept.append(r)
    assert {x['record_id'] for x in kept}.isdisjoint({x['record_id'] for x in excluded})
    assert len(kept)+len(excluded)==6902
    def norm(t):return re.sub(r'\W+','',t).lower()
    same=collections.Counter(norm(r['text_original']) for r in kept)
    for r in kept:r['same_text_count']=same[norm(r['text_original'])]
    for g in data['groups']:
        rs=[r for r in kept if r['group_id']==g['id']]
        g['count']=len(rs);g['unique_text_count']=len({norm(r['text_original']) for r in rs})
        if g['id']=='G06':
            g.update(name='原询问组中的答复或间接表述',description='直接问句已剔除；这里保留包含哪家、是否等措辞的答复或间接表述。',question='请结合原文判断这些剩余陈述是否有转介价值。')
    data.update(records=kept,total=len(kept),source_total=6902,excluded_records=excluded,
        exclusion_policy={'id':POLICY,'label':'剔除问句','count':len(excluded),'scope':'仅本轮6,902条语义复核候选','unit':'含问句的整条证据记录；问答混合记录本轮不拆句'},
        grouping_version='2026-11-20-v2-no-questions',compatible_grouping_versions=[original['grouping_version']],
        previous_storage_keys=['ruraldoc-review:'+original['dataset_id']+':'+original['grouping_version']])
    (OUT/'review_data.json').write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    for name,rows in [('分组明细.jsonl',kept),('问句剔除清单.jsonl',excluded)]:
        with (OUT/name).open('w',encoding='utf-8') as f:
            for r in rows:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    report={'policy':POLICY,'scope':'当前审核页6,902条候选','input_records':6902,'excluded_questions':len(excluded),'remaining_records':len(kept),
        'question_mark_records':sum(any(s['rule']=='question_mark' for s in r['question_exclusion']['signals']) for r in excluded),
        'without_question_mark':sum(not any(s['rule']=='question_mark' for s in r['question_exclusion']['signals']) for r in excluded),
        'by_rule':dict(reasons),'excluded_by_group':dict(collections.Counter(r['group_id'] for r in excluded)),
        'source_sha256':original['source_sha256'],'all_record_ids_preserved':True,'frozen_release_modified':False}
    (OUT/'问句剔除报告.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    (OUT/'分组统计.json').write_text(json.dumps({'total':len(kept),'source_total':6902,'excluded_questions':len(excluded),'groups':data['groups'],'source_sha256':data['source_sha256']},ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':sys.stdout.reconfigure(encoding='utf-8');run()
