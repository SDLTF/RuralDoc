"""Deduplicate, partition, validate and package a Chinese referral evidence corpus."""
from __future__ import annotations
import argparse,collections,datetime,gzip,hashlib,html,json,re,shutil,sqlite3,sys,zipfile
from pathlib import Path
import build_referral_dataset as mining
from translate_referral_dataset import MODEL,key

BASE=Path('E:/RuralDocData/referral_dataset')
SUPPLEMENT={'knowledge','synthetic','rewritten_consultation','educational','reconstructed_benchmark','mixed_qa','suspected_veterinary_case'}

def write_json(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8')
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(4*1024*1024),b''):h.update(b)
    return h.hexdigest()

class Groups:
    def __init__(self):self.parent={}
    def find(self,x):
        self.parent.setdefault(x,x)
        while self.parent[x]!=x:
            self.parent[x]=self.parent[self.parent[x]];x=self.parent[x]
        return x
    def union(self,a,b):
        a,b=self.find(a),self.find(b)
        if a!=b:self.parent[max(a,b)]=min(a,b)

def provenance(r):
    names=['source_id','source_name','source_record_id','source_group_id','source_kind','source_url','source_field','source_span','speaker_role','source_license']
    d={k:r[k] for k in names};d['source_manifest']='raw/'+r['source_id']+'/source_manifest.json';return d

def enrich(r):
    t=r['text_original'];en=r['original_language']=='en'
    if en:
        target=bool(re.search(r'\b(?:hospital|clinic|center|centre|specialist|department|ward|ICU|intensive care|surgeon|cardiologist|neurologist|dermatologist|psychiatrist|oncologist|urologist|pediatrician|gastroenterologist|physician|doctor)\b',t,re.I))
        template=bool(re.search(r'for more information.{0,25}consult|consult.{0,40}online',t,re.I))
        resource=bool(re.search(r'(?:lack|unavailable|not available|no beds|limited resources|no facilities|no equipment|capacity)',t,re.I))
    else:
        target=bool(re.search(r'转诊|转院|转介|医院|我院|本院|ICU|病房|重症|转(?:入|至|到).{0,12}科',t,re.I))
        template=bool(re.search(r'不同病因引发不同的症状|不同病因引起不同的症状|可以上网查询|在线咨询',t))
        resource=bool(re.search(r'能力有限|条件有限|设备不足|缺乏设备|不具备|床位不足|无床位|缺药|药品不足|无法开展|不能开展|交通不便',t))
    r['quality_flags']=list(r.get('quality_flags',[]))
    if en and r['source_kind']=='published_case':
        animal=re.search(r'(?:year|month|week|day)[ -]old([\w,() -]{0,60})\b(?:dog|cat|kitten|puppy|horse|cow|rabbit)\b',t,re.I)
        if animal and not re.search(r'\b(?:man|woman|boy|girl|human|person)\b',animal.group(1),re.I):
            r['declared_source_kind']=r['source_kind'];r['source_kind']='suspected_veterinary_case';r['quality_flags'].append('疑似动物病例')
    if template:r['quality_flags'].append('通用建议或推广模板')
    if r['evidence_window_truncated']:r['quality_flags'].append('证据窗口已截短')
    if r['referral_scope']=='去向待核实':r['quality_flags'].append('转诊去向语境不明确')
    if r['source_kind']=='consultation_question_only':r['quality_flags'].append('仅患者问题，未下载链接指向的回答')
    if r['source_kind']=='transcription_example':r['quality_flags'].append('转录示例，真实患者来源未独立核实')
    if r['source_kind']=='structured_ehr':r['data_tier']='明确转诊叙述'
    elif r['source_kind'] in SUPPLEMENT:r['data_tier']='补充知识与合成资料'
    elif r['evidence_strength']!='间接就医线索' and target and not template:r['data_tier']='明确转诊叙述'
    else:r['data_tier']='间接线索与待复核'
    r['resource_constraint_cue']=resource
    r['resource_constraint_note']='文本含资源相关措辞，原因关系未经复核' if resource else None
    r['evidence_text_hash']=key(mining.normalized(t))
    return r

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--base',default=str(BASE));ap.add_argument('--allow-pending-translation',action='store_true');a=ap.parse_args();base=Path(a.base)
    if base.drive.upper()!='E:':raise ValueError('Data must stay on E:')
    out=base/'release/v0.1.0';out.mkdir(parents=True,exist_ok=True)
    sources=[json.loads(p.read_text(encoding='utf-8')) for p in sorted((base/'raw').glob('*/source_manifest.json'))]
    write_json(base/'source_catalog.json',sources);write_json(out/'source_catalog.json',sources)
    stats={p.name.removesuffix('.stats.json'):json.loads(p.read_text(encoding='utf-8')) for p in (base/'staging').glob('*.stats.json')}
    completed={sid for sid,s in stats.items() if s['status']=='complete'}
    db=sqlite3.connect(base/'translation/cache.sqlite');translations={h:(zh,json.loads(f)) for h,zh,f in db.execute('SELECT hash,zh,flags FROM translations WHERE model=?',(MODEL,))};db.close()
    correction_file=base/'translation/assistant_corrections.json'
    corrections=json.loads(correction_file.read_text(encoding='utf-8')) if correction_file.exists() else {}
    groups=Groups();records={};occurrences=0;missing=0
    for p in sorted((base/'staging').glob('*.jsonl')):
        if p.stem not in completed:continue
        for line in p.open(encoding='utf-8'):
            r=json.loads(line);occurrences+=1
            node=r['case_group_id'];groups.union(node,'content:'+r['case_content_hash']);groups.union(node,'origin:'+r['source_id']+':'+r['source_group_id'])
            rid=r['record_id'];prov=provenance(r)
            if rid in records:
                old=records[rid];groups.union(node,old['case_group_id'])
                if prov not in old['provenance']:old['provenance'].append(prov)
                continue
            r['provenance']=[prov]
            if r['original_language']=='en' and not r.get('text_zh'):
                tr=translations.get(key(r['text_original']))
                if tr:
                    r['text_zh']=tr[0];r['quality_flags']=tr[1];r['translation_status']='本地机器翻译，未经临床复核';r['translation_model']=MODEL+(';repair_beam4' if any('beam=4' in flag for flag in tr[1]) else '')
                else:
                    missing+=1
                    if not a.allow_pending_translation:raise ValueError('Missing translation: '+rid)
            else:r['translation_model']=None
            correction=corrections.get(key(r['text_original']))
            if correction:
                assert correction['text_original']==r['text_original']
                r['text_zh']=correction['text_zh'];r['translation_model']='assistant_text_correction';r['translation_status']='助手补正机译，未经临床复核';r['quality_flags']=['抽查发现的明显错译已由助手补正，仍需临床核对']
            records[rid]=enrich(r)
    texts=collections.Counter(r['evidence_text_hash'] for r in records.values())
    for r in records.values():
        group=key(groups.find(r['case_group_id']))[:24];r['case_group_id']=group
        n=int(group[:8],16)%100;r['split']='train' if n<80 else 'validation' if n<90 else 'test'
        r['same_evidence_text_records']=texts[r['evidence_text_hash']]
        if texts[r['evidence_text_hash']]>10:r['quality_flags'].append('多个病例包含相同证据措辞')
    ordered=sorted(records.values(),key=lambda r:r['record_id']);del records
    animal_cases={r['case_content_hash'] for r in ordered if r['source_kind']=='suspected_veterinary_case'}
    for r in ordered:
        if r['case_content_hash'] in animal_cases:
            r['declared_source_kind']='published_case';r['source_kind']='suspected_veterinary_case';r['data_tier']='补充知识与合成资料'
            if '疑似动物病例' not in r['quality_flags']:r['quality_flags'].append('疑似动物病例')
    database=out/'referral_zh.sqlite'
    if database.exists():database.unlink()
    db=sqlite3.connect(database)
    db.executescript('CREATE TABLE records(record_id TEXT PRIMARY KEY,case_group_id TEXT,source_id TEXT,source_kind TEXT,data_tier TEXT,event_status TEXT,referral_scope TEXT,split TEXT,text_zh TEXT,text_original TEXT,json TEXT); CREATE TABLE sources(source_id TEXT PRIMARY KEY,json TEXT);')
    for s in sources:db.execute('INSERT INTO sources VALUES(?,?)',(s['id'],json.dumps(s,ensure_ascii=False)))
    counts={k:collections.Counter() for k in ['source','tier','status','scope','kind','split','translation','quality_flags']};written=collections.Counter();group_splits={};case_splits={}
    filenames={'all':'referral_zh_all.jsonl.gz','explicit':'referral_explicit_zh.jsonl.gz','documented':'referral_documented_zh.jsonl.gz','review':'referral_review_candidates_zh.jsonl.gz','supplement':'referral_supplement_zh.jsonl.gz','native_chinese':'referral_native_zh.jsonl.gz','machine_translated':'referral_machine_zh.jsonl.gz','structured':'referral_structured_zh.jsonl.gz'}
    files={k:gzip.open(out/v,'wt',encoding='utf-8',compresslevel=6) for k,v in filenames.items()}
    try:
        for r in ordered:
            assert r['text_zh'] and re.search(r'[\u3400-\u9fff]',r['text_zh']),('No Chinese translation',r['record_id'])
            assert r['clinical_review_status']=='未经临床复核'
            assert group_splits.setdefault(r['case_group_id'],r['split'])==r['split']
            assert case_splits.setdefault(r['case_content_hash'],r['split'])==r['split']
            raw=json.dumps(r,ensure_ascii=False);files['all'].write(raw+'\n');written['all']+=1
            language_subset='structured' if r['source_kind']=='structured_ehr' else 'native_chinese' if r['original_language']=='zh' else 'machine_translated'
            files[language_subset].write(raw+'\n');written[language_subset]+=1
            subset='explicit' if r['data_tier']=='明确转诊叙述' else 'supplement' if r['data_tier']=='补充知识与合成资料' else 'review'
            files[subset].write(raw+'\n');written[subset]+=1
            if subset=='explicit' and r['event_status'] in ('文中记载已发生','结构化记录已发生') and r['source_kind'] in ('published_case','consultation','structured_ehr'):
                files['documented'].write(raw+'\n');written['documented']+=1
            db.execute('INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?,?,?)',tuple(r[k] for k in ['record_id','case_group_id','source_id','source_kind','data_tier','event_status','referral_scope','split','text_zh','text_original'])+(raw,))
            for k,field in [('source','source_id'),('tier','data_tier'),('status','event_status'),('scope','referral_scope'),('kind','source_kind'),('split','split'),('translation','translation_status')]:counts[k][r[field]]+=1
            counts['quality_flags'].update(r['quality_flags'])
        db.executescript('CREATE INDEX records_source ON records(source_id); CREATE INDEX records_tier_status ON records(data_tier,event_status); CREATE INDEX records_group ON records(case_group_id);')
        db.commit();assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    finally:
        for f in files.values():f.close()
        db.close()
    sample=[]
    for sid in sorted(counts['source']):
        candidates=[r for r in ordered if r['source_id']==sid]
        selected=sorted(candidates,key=lambda r:(r['data_tier']!='明确转诊叙述',r['event_status']!='文中记载已发生',not r['resource_constraint_cue'],r['record_id']))[:10]
        sample.extend(selected)
    with (out/'sample_zh.jsonl').open('w',encoding='utf-8') as f:
        for r in sample:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    report={'version':'0.1.0','built_at':datetime.datetime.now().astimezone().isoformat(),'source_count_downloaded':sum(s.get('status') in ('downloaded','partial') for s in sources),'source_count_scanned':len(completed),'raw_download_bytes':sum(f.get('bytes',0) for s in sources for f in s.get('files',[])),'source_records_scanned':sum(s.get('source_records_scanned',0) for s in stats.values() if s['status']=='complete'),'candidate_occurrences_before_dedup':occurrences,'unique_case_evidence_records':len(ordered),'duplicates_merged':occurrences-len(ordered),'unique_evidence_texts':len(texts),'partitions':dict(written),'counts':{k:dict(v) for k,v in counts.items()},'extraction_stats':stats,'validation':{'all_chinese_text_present':missing==0,'translation_missing':missing,'record_id_unique':True,'case_group_split_conflicts':0,'identical_case_content_split_conflicts':0,'sqlite_integrity':'ok','clinical_reviewed_records':0},'limits':['规则初标与机器翻译未经临床复核；数量不是独立患者数或成功转诊数。','同文去重保留来源；尚未完成语义近重复或跨网站患者实体消歧。','划分用于探索，不宣称患者级独立或可直接用作临床评测金标准。','原文缺少的医院名称、实时接收状态、交通、耗时、结局保留为空。','可下载与可再分发是不同权利；各来源适用各自条款，合并包没有统一开放许可。']}
    write_json(out/'quality_report.json',report)
    write_json(out/'schema.json',{'version':'0.1.0','record_unit':'同一来源病例/问答中的一条转诊相关文本证据，非独立患者','fields':{k:{'type':type(v).__name__,'example':v} for k,v in sample[0].items()},'null_fields':['source_institution','destination_institution','transport_mode','travel_minutes','acceptance_status','outcome'],'span_semantics':'source_span 为来源字段字符串中的半开字符区间；证据输出做了链接、邮箱和部分号码遮盖。部分来源字段由多段串接，见读取脚本；应回到原文件核对。','split_method':'问句文本、完整记录文本和来源记录标识合并为组后稳定哈希 80/10/10；未做患者实体消歧和语义近重复去重。'})
    lines=['RuralDoc 中文转诊证据数据集 v0.1.0','',f'数据根目录：{base}',f'已下载 {report["source_count_downloaded"]} 个来源，扫描 {report["source_records_scanned"]:,} 条来源记录。',f'去重后 {len(ordered):,} 条病例/问答证据；其中明确转诊叙述 {written["explicit"]:,} 条。',f'其中原文记载已发生、且来自病例或问诊语料的自动初标子集 {written["documented"]:,} 条。','这些数量不是独立患者数、真实转诊成功数，也不是人工标注准确率。','','先看 sample_zh.jsonl 或 预览.html。','完整数据：referral_zh_all.jsonl.gz；SQLite 查询版：referral_zh.sqlite。','优先复核：referral_explicit_zh.jsonl.gz；文中已发生子集：referral_documented_zh.jsonl.gz。','宽检索候选：referral_review_candidates_zh.jsonl.gz；知识、改写、考试与合成资料：referral_supplement_zh.jsonl.gz。','上述前三个分层（explicit/review/supplement）互斥；documented 是 explicit 的子集。','source_catalog.json 记录下载地址、文件哈希、访问状态和许可。','quality_report.json 记录逐来源扫描量、规则标签、翻译质量提示与验证结果。','','统一语言：简体中文。英文证据由本地 Argos/CTranslate2 翻译；text_original 保留原文。','每条都有来源记录号、字段、字符区间、引用地址及 provenance；重复文本合并时保留全部来源。','“文中记载已发生”只描述文字时态，不代表实际执行已独立验证，更不代表转诊正确或成功。','“院间或机构转诊”可以只记载转入某机构；“院内或科室转诊”可能只记载目标科室。起点不明时不补造。','病例、公开问诊、转录示例与合成资料的来源性质分别标记。','明确转诊叙述仍包含院内转科、专科转诊、计划、询问和拒绝，请按任务筛选。','数字、否定、重复、截短等自动质量标记帮助抽检；未标记也不代表翻译无误。','','限制与使用条件：']+['- '+s for s in report['limits']]+['','复现：','1. 在自选 Python 3.11+ 环境安装 tools/requirements.txt。','2. python tools/collect_referral_sources.py --base E:/RuralDocData/referral_dataset','3. python tools/build_referral_dataset.py extract --base E:/RuralDocData/referral_dataset','4. python tools/translate_referral_dataset.py --base E:/RuralDocData/referral_dataset','5. python tools/package_referral_dataset.py --base E:/RuralDocData/referral_dataset','已有下载及翻译缓存可复用；固定本次原始输入以 manifest 中 SHA-256 为准。','下载脚本会取上游当前版本；本次冻结原件已保存在 raw 中。','全部数据留在 E 盘。本机计算过程没有调用付费 API，也没有向 GitHub 发布原始数据。','','示例 SQLite 查询：',"SELECT text_zh, text_original, source_id FROM records WHERE data_tier='明确转诊叙述' AND event_status='文中记载已发生' LIMIT 20;",'','来源：']+[s['name']+' | '+s.get('url','')+' | '+s.get('license','未声明') for s in sources]
    lines=[s.replace('其中原文记载已发生、且来自病例或问诊语料的自动初标子集','其中病例、问诊及结构化病历记载已发生的自动整理子集') for s in lines]
    (out/'使用说明.txt').write_text('\n'.join(lines),encoding='utf-8')
    with (out/'使用说明.txt').open('a',encoding='utf-8') as f:
        f.write('\n\n结构化数据补充：\nMIMIC/eICU 仅使用无需申请的官方演示版。\n先运行 python tools/collect_structured_referrals.py，再执行翻译和打包。\nstructured_original 保留原始表行；text_zh 是字段值的确定性中文呈现。\nsource_span 在结构化记录中为空，通过表名、主键、source_field 定位。\n事件时间和住院时长不作为转运耗时；急诊到院交通方式不作为转出交通方式。\n文中已发生子集同时包含“结构化记录已发生”，请按 event_status 区分。\nsource_kind=suspected_veterinary_case 的疑似动物病例归入补充资料，另行复核。\n')
    notes=base/'documentation/acquisition_notes.json'
    if notes.exists():shutil.copyfile(notes,out/'acquisition_notes.json')
    with (out/'使用说明.txt').open('a',encoding='utf-8') as f:
        f.write('\n翻译前运行 python tools/prepare_referral_translation.py 准备固定版本本地模型。\n翻译后运行 python tools/repair_referral_translations.py 对重复生成、空译文等显著异常重译。\n重译脚本默认使用本机 NVIDIA GPU；常规翻译脚本支持 --device cpu。\n最后运行 python tools/validate_referral_dataset.py 校验原始哈希及成品完整性。\n')
        f.write('\n按语言来源分开的三个互斥子集：\nreferral_native_zh.jsonl.gz：原生中文，建议中文项目先从此子集抽检。\nreferral_machine_zh.jsonl.gz：英文证据的中文机译及少量助手补正，保留原文，医学术语仍需核对。\nreferral_structured_zh.jsonl.gz：结构化病历字段的确定性中文映射。\n以上是同一全集的另一种分组，不要重复累加到全量条数中。\n')
    if correction_file.exists():shutil.copyfile(correction_file,out/'assistant_translation_corrections.json')
    (base/'开始阅读.txt').write_text('数据已存放在本目录。\n请先打开 release/v0.1.0/使用说明.txt 或 release/v0.1.0/预览.html。\n原始来源在 raw，机器翻译缓存在 translation，可复现代码在 tools。\n',encoding='utf-8')
    rows=''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in [s['name'],stats.get(s['id'],{}).get('source_records_scanned',0),stats.get(s['id'],{}).get('candidate_events',0),s.get('license','未声明')])+'</tr>' for s in sources)
    cards=''.join('<article><small>'+html.escape(r['source_name']+' · '+r['data_tier']+' · '+r['event_status'])+'</small><p>'+html.escape(r['text_zh'])+'</p><details><summary>原文及出处</summary><p>'+html.escape(r['text_original'])+'</p><a href="'+html.escape(r['source_url'],quote=True)+'">上游来源</a><p>'+html.escape(r['source_record_id'])+'</p></details></article>' for r in sample)
    page='<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width"><title>中文转诊证据数据集</title><style>body{max-width:1080px;margin:40px auto;padding:0 24px;font:16px/1.8 system-ui;color:#263547;background:#f5f7fa}h1{font-size:28px}article{background:white;border:1px solid #dce2ea;border-radius:10px;padding:18px;margin:16px 0}small{color:#526a7e}table{border-collapse:collapse;width:100%;font-size:14px}td,th{border:1px solid #d5dce5;padding:8px;text-align:left}details{color:#536477}p{overflow-wrap:anywhere}input{padding:12px;width:95%;border:1px solid #aab9c9;border-radius:8px}</style><h1>中文转诊证据数据集 v0.1.0</h1><p>'+html.escape(f'{report["source_count_downloaded"]} 个下载来源 · {report["source_records_scanned"]:,} 条扫描记录 · {len(ordered):,} 条去重证据')+'</p><p>全部是待复核材料。规则标签与机器翻译未经临床核对；“文中记载已发生”不代表成功转诊。</p><p><a href="使用说明.txt">使用说明</a> · <a href="quality_report.json">质量报告</a> · <a href="sample_zh.jsonl">中文样例</a></p><h2>来源覆盖</h2><table><thead><tr><th>来源</th><th>扫描记录</th><th>候选证据（去重前）</th><th>条款</th></tr></thead><tbody>'+rows+'</tbody></table><h2>分来源样例</h2><p>每个来源最多展示 10 条，优先展示转诊措辞明确的记录。下方搜索只筛选这些样例。</p><input id="q" placeholder="搜索样例中的医院、疾病、转诊原因……">'+cards+'<script>document.getElementById("q").addEventListener("input",function(){for(const a of document.querySelectorAll("article"))a.hidden=!a.textContent.toLowerCase().includes(this.value.toLowerCase())})</script></html>'
    (out/'预览.html').write_text(page,encoding='utf-8')
    tools=base/'tools';tools.mkdir(exist_ok=True)
    for name in ['collect_referral_sources.py','collect_structured_referrals.py','build_referral_dataset.py','prepare_referral_translation.py','translate_referral_dataset.py','repair_referral_translations.py','package_referral_dataset.py','validate_referral_dataset.py']:
        source=Path(__file__).parent/name
        if source.resolve()!=(tools/name).resolve():shutil.copyfile(source,tools/name)
    (tools/'requirements.txt').write_text('requests==2.34.2\nijson==3.6.0\npyarrow==26.0.1\ngdown==6.5.2\nctranslate2==4.9.0\nsentencepiece==0.2.3\n',encoding='utf-8')
    test=Path(__file__).resolve().parents[1]/'tests/test_referral_dataset_pipeline.py'
    if test.exists():shutil.copyfile(test,tools/'test_referral_dataset_pipeline.py')
    # A compact portable delivery, with raw sources retained separately on E:.
    checksum={p.name:sha(p) for p in out.iterdir() if p.is_file() and p.name!='checksums.json'};write_json(out/'checksums.json',checksum)
    bundle=base/'release/RuralDoc_referral_zh_v0.1.0.zip'
    with zipfile.ZipFile(bundle,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for p in sorted(out.iterdir()):z.write(p,'v0.1.0/'+p.name)
        for p in sorted(tools.glob('*')):
            if p.is_file():z.write(p,'tools/'+p.name)
    print(json.dumps({'release':str(out),'package':str(bundle),'records':len(ordered),'partitions':dict(written),'downloaded_sources':report['source_count_downloaded'],'scanned':report['source_records_scanned']},ensure_ascii=False),flush=True)

if __name__=='__main__':sys.stdout.reconfigure(encoding='utf-8');main()
