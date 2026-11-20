"""Evidence-preserving referral mining. Automatic labels are NOT clinical gold.

Stages: extract (stream sources) / translate (local CT2) / export (JSONL + SQLite).
All corpus files stay on E:. No remote LLM or credentials are used.
"""
from __future__ import annotations
import argparse, codecs, collections, csv, gzip, hashlib, html, io, json, re, sqlite3, sys, time, unicodedata, zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

BASE=Path('E:/RuralDocData/referral_dataset')
VERSION='0.1.0'
csv.field_size_limit(50_000_000)

ZH_TRIGGER=re.compile(r'转诊|转院|转介|转送|转往|转至|转来|转入|转出|转到|转科|上级医院|上级医疗|大医院|三甲医院|三级医院|专科医院|专科就诊|专科门诊|进一步诊治|进一步治疗|进一步救治|外院|当地医院|基层医院|乡镇卫生院')
EN_TRIGGER=re.compile(r'\brefer(?:ral|rals|red|ring|s)?\b|\btransfer(?:red|ring|s)?\b|\btertiary\s+(?:care|hospital|center|centre)\b|\boutside\s+hospital\b|\banother\s+hospital\b|\b(?:see|consult|visit)\s+(?:an?\s+|your\s+)?(?:specialist|cardiologist|neurologist|surgeon|dermatologist|psychiatrist|oncologist|urologist|gastroenterologist|pediatrician)\b',re.I)
ZH_DIRECT=re.compile(r'转诊|转院|转介|转送|转往|转至|转来|转入|转出|转到|转科')
ZH_SEEK=re.compile(r'(?:建议|需要|应当|应|最好|可|到|去|赴|于|至|就诊|送|转).{0,40}(?:上级医院|上级医疗|大医院|三甲医院|三级医院|专科医院|专科门诊)|(?:上级医院|大医院|三甲医院|专科医院).{0,25}(?:诊治|就诊|治疗|检查)')
ZH_EXTERNAL=re.compile(r'(?:外院|当地医院|基层医院|乡镇卫生院).{0,200}(?:转诊|转院|转至|转入|来我院|至我院|到我院|现来|遂来|不具备|能力有限)')
EN_NOISE=re.compile(r'\b(?:gene|energy|electron|embryo|nuclear|mass|oxygen|heat|charge|DNA|RNA|protein)\s+transfer|\breferred\s+(?:pain|to\s+as|to\s+(?:in|above|below|the\s+(?:table|figure|literature)))\b',re.I)

def normalized(s): return re.sub(r'\W+','',unicodedata.normalize('NFKC',s)).lower()
def digest(s):return hashlib.sha256(s.encode('utf-8')).hexdigest()
def dump(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
def scrub(s):
    s=re.sub(r'https?://\S+','[链接]',str(s))
    s=re.sub(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}','[邮箱]',s)
    return re.sub(r'(?<!\d)(?:1[3-9]\d{9}|\d{17}[\dXx])(?!\d)','[标识已遮盖]',s)
def flatten(x,path=''):
    if isinstance(x,str):yield path,x
    elif isinstance(x,dict):
        for k,v in x.items():yield from flatten(v,path+'/'+str(k))
    elif isinstance(x,list):
        for i,v in enumerate(x):yield from flatten(v,path+'/'+str(i))
def seg(field,text,role='病历'):
    if not isinstance(text,str):text='；'.join(t for _,t in flatten(text))
    return {'field':field,'text':text,'role':role}
def record(cid,segments,group=None,kind=None,url=None):
    return {'id':str(cid),'segments':[s for s in segments if s['text'].strip()], 'group':str(group or cid),'kind':kind,'url':url}

def classify(text,lang,role='病历'):
    """Classify only documented wording; absence never means 'no referral needed'."""
    if lang=='zh':
        # 好转出院 is discharge after improvement, not 转出 (a transfer).
        text=re.sub(r'好转出院','好转后出院',text)
        direct=bool(ZH_DIRECT.search(text));seek=bool(ZH_SEEK.search(text));external=bool(ZH_EXTERNAL.search(text))
        if not(direct or seek or external):return None
        # Nonclinical transfers must not be interpreted as referral events.
        if not re.search(r'转诊|转院|转介',text) and re.search(r'转入(?:血液|血流|细胞|体内)|转至(?:基因|细胞)|转出(?:账户|资金)',text):return None
        scope='院间或机构转诊' if re.search(r'转诊|转院|转介|上级医院|外院|转.{0,12}(?:医院|医疗中心|我院|本院)',text) else '去向待核实'
        if re.search(r'转科|转(?:入|至|到|往|回).{0,10}(?:ICU|重症监护|病房|内科|外科|儿科|消化科)|转.{0,4}(?:我院|本院).{0,5}科',text,re.I) and not re.search(r'外院|上级|其他医院|转院',text):scope='院内或科室转诊'
        if not direct and seek:scope='专科或上级就医建议'
        status='事件状态待核实'
        if re.search(r'(?:无需|无须|不需要|不必|未予|未进行|没有).{0,8}(?:转诊|转院|转介|转送)|(?:转诊|转院).{0,6}(?:未完成|未实施)',text):status='否定或未实施'
        elif re.search(r'(?:拒绝|不愿|不同意).{0,12}(?:转诊|转院|转介)|(?:转诊|转院).{0,12}(?:拒绝|不愿|不同意)',text):status='拒绝转诊'
        elif re.search(r'(?:无法|不能|不宜|不适合).{0,8}(?:转诊|转院|转送)|(?:转诊|转院).{0,8}(?:无可能|不可能)',text):status='转诊受阻'
        elif re.search(r'是否|能否|可否|需要.*吗|用转院吗|要转院吗|需不需要|[？?]',text) and role in ('患者','提问'):status='患者询问'
        elif re.search(r'如果|若|必要时|一旦|如.{0,16}(?:加重|不好|无效|不缓解)|建议.{0,18}(?:若|如)',text):status='条件性建议'
        elif re.search(r'建议|拟|计划|准备|考虑转|需转|应转|宜转|要求转|让.{0,4}转|最好|建议到|建议去',text):status='建议或计划'
        elif direct and re.search(r'转院后|转院时|转院过程|转诊至|转入|转至|转来|转往|转送|已.{0,8}转|遂.{0,8}转|后.{0,8}转|就转院|转院到',text):status='文中记载已发生'
        elif seek:status='建议或就医经历待核实'
        strength='明确转诊措辞' if re.search(r'转诊|转院|转介',text) else ('转入转出措辞' if direct else '间接就医线索')
    else:
        if not EN_TRIGGER.search(text):return None
        # 'refers to' commonly defines a medical term, rather than referring a patient.
        if re.search(r'\brefers?\s+to\b',text,re.I) and not re.search(r'\breferred|\breferral|\btransfer|\b(?:refer|refers)\s+(?:you|him|her|me|the patient)\b',text,re.I):return None
        physical=r'\btransferr?\w*\s+(?:\w+\s+){0,3}(?:to|onto|into)\s+(?:an?\s+|the\s+)?(?:chair|wheelchair|table|couch|bed)\b'
        if re.search(physical,text,re.I) and not re.search(r'hospital|clinic|ward|department|intensive care|\bICU\b',text,re.I):return None
        if EN_NOISE.search(text) and not re.search(r'\b(?:patient|hospital|clinic|specialist|department|referral)\b',text,re.I):return None
        if re.search(r'\breferred\s+to\s+as\b|\breferred pain\b',text,re.I) and not re.search(r'\b(?:referred\s+(?:him|her|the patient)|referred\s+to\s+(?:our|a|an|the)\s+(?:hospital|clinic|center|centre)|referral|transferred)\b',text,re.I):return None
        if re.search(r'\b(?:embryo|gene|electron|nuclear|energy|heat)\s+transfer',text,re.I) and not re.search(r'\b(?:referred|referral|transferred\s+to\s+\w*\s*hospital)\b',text,re.I):return None
        if re.search(r'\brefer\b',text,re.I) and not re.search(r'\b(?:patient|doctor|physician|hospital|clinic|specialist|surgeon|center|centre|cardiologist)\b',text,re.I):return None
        scope='去向待核实'
        if re.search(r'\b(?:hospital|tertiary|medical center|medical centre|outside facility|another facility|clinic)\b',text,re.I):scope='院间或机构转诊'
        elif re.search(r'\b(?:ICU|intensive care|ward|unit|department)\b',text,re.I):scope='院内或科室转诊'
        elif re.search(r'\b(?:specialist|cardiolog\w*|neurolog\w*|surgeon|dermatolog\w*|psychiatr\w*|oncolog\w*|urolog\w*|gastroenterolog\w*)\b',text,re.I):scope='专科转诊'
        status='事件状态待核实'
        if re.search(r'\b(?:no need|not necessary|not indicated|did not|was not|never)\b.{0,35}\b(?:refer|referral|transferred|transfer)',text,re.I):status='否定或未实施'
        elif re.search(r'\b(?:declined|refused|refuses|declines)\b.{0,35}\b(?:referral|transfer)',text,re.I):status='拒绝转诊'
        elif re.search(r'\b(?:unable|cannot|could not)\b.{0,25}\btransfer',text,re.I):status='转诊受阻'
        elif '?' in text and role in ('患者','提问'):status='患者询问'
        elif re.search(r'\b(?:if|unless|in case|as needed|if necessary)\b',text,re.I):status='条件性建议'
        elif re.search(r'\b(?:recommend|suggest|should|would|will|plan|planned|planning|consider|considered|advise|advised|may need|need to)\b',text,re.I):status='建议或计划'
        elif re.search(r'\b(?:was|were|is|has been|had been|been|subsequently|then)\b.{0,30}\b(?:referred|transferred)\b|\b(?:referred|transferred)\s+(?:to|from)\b',text,re.I):status='文中记载已发生'
        strength='明确转诊措辞' if re.search(r'\brefer',text,re.I) else ('转入转出措辞' if re.search(r'\btransfer',text,re.I) else '间接就医线索')
    return {'event_status':status,'referral_scope':scope,'evidence_strength':strength}

def sentence_spans(text,lang):
    pattern=r'[^。！？\n]+[。！？\n]*' if lang=='zh' else r'.+?(?:[.!?](?=\s|\\n|$)|\\n|\n|$)'
    for m in re.finditer(pattern,text,re.S):
        a,b=m.span()
        while a<b and text[a].isspace():a+=1
        while b>a and text[b-1].isspace():b-=1
        while a<b and text[a:a+2]=='\\n':a+=2
        while b>a and text[b-2:b]=='\\n':b-=2
        if b>a:yield a,b

def mine(rec,source):
    lang=source['lang'];trigger=ZH_TRIGGER if lang=='zh' else EN_TRIGGER
    whole='\n'.join(s['text'] for s in rec['segments'])
    if not trigger.search(whole):return
    normalized_whole=normalized(scrub(whole));fullhash=digest(normalized_whole)
    patient=[s['text'] for s in rec['segments'] if s['role'] in ('患者','提问')]
    # Identical question variants stay in one partition even across QA corpora.
    grouptext=normalized(scrub('\n'.join(patient)))
    group=digest(grouptext) if len(grouptext)>=40 else fullhash
    if source['id']=='pmc_patients':group=digest('pmid:'+rec['group'])
    for s in rec['segments']:
        if not trigger.search(s['text']):continue
        for start,end in sentence_spans(s['text'],lang):
            original=s['text'][start:end];m=trigger.search(original)
            if not m:continue
            # Keep bounded evidence windows; full source remains recoverable by ID + field + offsets.
            limit=1600 if lang=='zh' else 1100
            left=max(0,m.start()-200) if len(original)>limit else 0
            right=min(len(original),left+limit);evidence=scrub(original[left:right]);lab=classify(evidence,lang,s['role'])
            if not lab:continue
            # IVF context disambiguates generic 'after the transfer' mentions.
            if lang=='en' and re.search(r'\b(?:embryo|ivf|blastocyst|oocyte)\b',whole,re.I) and re.search(r'\btransfer',evidence,re.I) and not re.search(r'\brefer|hospital|clinic|ward|department|facility|\bICU\b',evidence,re.I):continue
            eid=digest(fullhash+'|'+normalized(evidence))[:24]
            kind=rec['kind'] or source['kind']
            yield {'record_id':eid,'case_group_id':group[:24],'case_content_hash':fullhash,
              'source_id':source['id'],'source_name':source['name'],'source_record_id':rec['id'],
              'source_group_id':rec['group'],'source_kind':kind,'source_url':rec['url'] or source.get('url',''),
              'source_field':s['field'],'speaker_role':s['role'],'source_span':[start+left,start+right],
              'original_language':lang,'language':'zh','text_original':evidence,'text_zh':evidence if lang=='zh' else None,
              'translation_status':'原文中文' if lang=='zh' else '待本地机器翻译','evidence_window_truncated':left>0 or right<len(original),
              **lab,'annotation_method':'规则初标','clinical_review_status':'未经临床复核',
              'source_institution':None,'destination_institution':None,'transport_mode':None,'travel_minutes':None,
              'acceptance_status':None,'outcome':None,'source_license':source.get('license','未声明'),
              'split':('train' if int(group[:8],16)%100<80 else 'validation' if int(group[:8],16)%100<90 else 'test'),
              'schema_version':VERSION}

def ztext(z,name):
    with z.open(name) as probe:head=probe.read(8192)
    try:codecs.getincrementaldecoder('utf-8')().decode(head,final=False);encoding='utf-8-sig'
    except UnicodeDecodeError:encoding='gb18030'
    return io.TextIOWrapper(z.open(name),encoding=encoding,errors='strict',newline='')
def zip_names(z,suffix):return [n for n in z.namelist() if n.endswith(suffix) and not n.startswith('__MACOSX')]
def qasegs(row):
    result=[]
    for key in ['self_report','question','questions','input','Question','query','description','ask']:
        if row.get(key):result.append(seg(key,row[key],'患者'))
    for key in ['answer','answers','output','response','Answer','doctor_answer']:
        if row.get(key):
            t='；'.join(x for _,x in flatten(row[key])) if not isinstance(row[key],str) else row[key]
            if not re.fullmatch(r'\s*https?://\S+\s*',t):result.append(seg(key,t,'医生'))
    return result

def iter_records(source):
    """Dataset-specific readers prevent mismatched retrieval negatives and generated labels leaking in."""
    sid=source['id'];folder=BASE/'raw'/sid
    if sid=='medchain':
        import ijson
        with (folder/'merged_cases.json').open('rb') as f:
            for cid,r in ijson.kvitems(f,''):
                parts=[]
                for field in ['【病案介绍】','【诊治过程】']:
                    parts.extend(seg(field+p,t) for p,t in flatten(r.get(field)))
                yield record(cid,parts)
    elif sid=='imcs21':
        for file in ['train.json','dev.json']:
            data=json.loads((folder/file).read_text(encoding='utf-8'))
            for cid,r in data.items():
                parts=[seg('self_report',r.get('self_report',''),'患者')]
                for i,u in enumerate(r.get('dialogue',[])):
                    role='医生' if u.get('speaker') in ('医生','doctor','Doctor') else '患者'
                    parts.append(seg(f'dialogue/{i}/sentence',u.get('sentence',''),role))
                yield record(file+':'+cid,parts,group=cid)
    elif sid=='pmc_patients':
        with (folder/'PMC-Patients.csv').open(encoding='utf-8',newline='') as f:
            for r in csv.DictReader(f):yield record(r['patient_uid'],[seg('patient',r['patient'])],group=r['PMID'],url='https://pubmed.ncbi.nlm.nih.gov/'+r['PMID']+'/')
    elif sid=='cmdd':
        with zipfile.ZipFile(folder/'repository.zip') as z:
            for name in zip_names(z,'.csv'):
                if 'Data_' not in name:continue
                for i,r in enumerate(csv.DictReader(ztext(z,name))):yield record(name+':'+str(i),qasegs(r))
    elif sid in ('cmedqa1','cmedqa2'):
        qkey='que_id' if sid=='cmedqa1' else 'question_id'
        with zipfile.ZipFile(folder/'repository.zip') as z:
            names=z.namelist();qfile=next(n for n in names if n.endswith(('/question.zip','/questions.csv.zip')));afile=next(n for n in names if n.endswith(('/answer.zip','/answers.csv.zip')))
            with zipfile.ZipFile(io.BytesIO(z.read(qfile))) as zz:qs={r[qkey]:r['content'] for r in csv.DictReader(ztext(zz,zip_names(zz,'.csv')[0]))}
            with zipfile.ZipFile(io.BytesIO(z.read(afile))) as zz:
                for r in csv.DictReader(ztext(zz,zip_names(zz,'.csv')[0])):
                    qid=r[qkey];yield record(r['ans_id'],[seg('question',qs.get(qid,''),'患者'),seg('answer',r['content'],'医生')],group=qid)
    elif sid=='webmedqa':
        with zipfile.ZipFile(folder/'repository.zip') as z:
            for name in zip_names(z,'.zip'):
                payload=z.read(name)
                if payload.startswith(b'version https://git-lfs'):
                    replacement=folder/Path(name).name
                    if not replacement.exists():continue
                    payload=replacement.read_bytes()
                with zipfile.ZipFile(io.BytesIO(payload)) as zz:
                    for fn in zip_names(zz,'.txt'):
                        for i,line in enumerate(ztext(zz,fn)):
                            cols=line.rstrip('\r\n').split('\t')
                            if len(cols)>=5 and cols[1]=='1':yield record(fn+':'+str(i),[seg('question',cols[3],'患者'),seg('answer',cols[4],'医生')],group=cols[2])
    elif sid.startswith('huatuo_'):
        for p in sorted(folder.glob('*.jsonl')):
            with p.open(encoding='utf-8-sig') as f:
                for i,line in enumerate(f):
                    if not line.strip():continue
                    r=json.loads(line);yield record(p.name+':'+str(r.get('id',i)),qasegs(r))
    elif sid=='healthcaremagic':
        import pyarrow.parquet as pq
        for p in folder.rglob('*.parquet'):
            offset=0
            for batch in pq.ParquetFile(p).iter_batches(batch_size=512):
                for r in batch.to_pylist():yield record(offset,qasegs(r));offset+=1
    elif sid=='icliniq':
        data=json.loads((folder/'icliniq.json').read_text(encoding='utf-8'))
        # The archive also contains ChatGPT/ChatDoctor answers; those are not doctor evidence.
        for i,r in enumerate(data):yield record(i,[seg('input',r.get('input',''),'患者'),seg('answer_icliniq',r.get('answer_icliniq',''),'医生')])
    elif sid=='chatdoctor':
        with zipfile.ZipFile(folder/'repository.zip') as z:
            name=next(n for n in z.namelist() if n.endswith('/chatdoctor5k.json'))
            for i,r in enumerate(json.loads(z.read(name))):yield record(i,qasegs(r),kind='synthetic')
    elif sid=='medquad':
        with zipfile.ZipFile(folder/'repository.zip') as z:
            for name in zip_names(z,'.xml'):
                root=ET.fromstring(z.read(name))
                for q in root.findall('.//QAPair'):
                    question=q.findtext('Question','');answer=q.findtext('Answer','')
                    yield record(name+':'+q.get('pid',''),[seg('question',question,'提问'),seg('answer',answer,'知识资料')],url=root.get('url'))
    elif sid=='mtsamples':
        with zipfile.ZipFile(folder/'medicaltranscriptions.zip') as z:
            for name in zip_names(z,'.csv'):
                for i,r in enumerate(csv.DictReader(ztext(z,name))):yield record(i,[seg('transcription',r.get('transcription',''))])
    elif sid=='cmb':
        import ijson
        with zipfile.ZipFile(folder/'CMB-datasets.zip') as z:
            for name in zip_names(z,'.json'):
                if 'hierarchy' in name or not any(t in name for t in ['merge','Clin-qa']):continue
                with z.open(name) as f:
                    for i,r in enumerate(ijson.items(f,'item')):
                        if 'description' in r:
                            parts=[seg('description',r['description'])]
                            for j,q in enumerate(r.get('QA_pairs',[])):parts.extend([seg(f'QA/{j}/question',q.get('question',''),'提问'),seg(f'QA/{j}/solution',q.get('solution',q.get('answer','')),'参考答案')])
                        else:
                            parts=[seg('question',r.get('question',''),'提问')]
                            opts=r.get('option',{});ans=r.get('answer','')
                            if isinstance(opts,dict):parts.extend(seg('correct_option/'+a,opts[a],'参考答案') for a in str(ans) if a in opts)
                        yield record(name+':'+str(r.get('id',i)),parts)
    elif sid=='lcmdc':
        with zipfile.ZipFile(folder/'dataset.zip') as z:
            names=[n for n in z.namelist() if n.endswith('data_all_raw.csv')]
            if not names:raise ValueError('LCMDC raw table not found; inspect schema before ingesting')
            for name in names:
                for i,r in enumerate(csv.reader(ztext(z,name))):
                    if len(r)!=12:raise ValueError('Unexpected LCMDC column count')
                    yield record(str(i)+':'+r[1],[seg('column5/title',r[5],'患者'),seg('column6/question',r[6],'患者'),seg('column7/answer',r[7],'医生')],group=r[1])
    elif sid=='care_bench':
        with zipfile.ZipFile(folder/'repository.zip') as z:
            name=next(n for n in z.namelist() if n.endswith('/cases_public.jsonl'))
            for line in ztext(z,name):
                r=json.loads(line);parts=[]
                for i,turn in enumerate(r.get('extended_conversation',[])):
                    parts.extend([seg(f'round/{i}/patient',turn.get('patient_text',''),'患者'),seg(f'round/{i}/reference',turn.get('reference_clinician_response',''),'参考答案')])
                yield record(r['case_id'],parts,group=r.get('source_dataset','')+':'+r.get('source_case_id',r['case_id']))
    elif sid=='aci_bench':
        with zipfile.ZipFile(folder/'repository.zip') as z:
            for name in zip_names(z,'.csv'):
                if '/data/challenge_data/' not in name or name.endswith('_metadata.csv'):continue
                for i,r in enumerate(csv.DictReader(ztext(z,name))):
                    cid=r.get('encounter_id',str(i));yield record(name+':'+cid,[seg('dialogue',r.get('dialogue','')),seg('note',r.get('note',''))],group=cid)
    elif sid=='meddg':
        for p in sorted((folder/'read').glob('*.txt')):
            parts=[];cid=None
            with p.open(encoding='utf-8-sig') as f:
                for line in f:
                    line=line.strip()
                    if line.startswith('dialog'):
                        if cid is not None:yield record(p.name+':'+cid,parts)
                        cid=line;parts=[]
                    elif line.startswith('{'):
                        r=json.loads(line);parts.append(seg('dialogue/'+str(len(parts)),r.get('Sentence',''),'医生' if r.get('id')=='Doctor' else '患者'))
            if cid is not None:yield record(p.name+':'+cid,parts)
    else:raise NotImplementedError(sid)

def extract(only=None):
    (BASE/'staging').mkdir(parents=True,exist_ok=True)
    for mp in sorted((BASE/'raw').glob('*/source_manifest.json')):
        src=json.loads(mp.read_text(encoding='utf-8'));sid=src['id']
        if src.get('kind')=='structured_ehr':continue
        if only and sid not in only:continue
        if src['status'] not in ('downloaded','partial'):continue
        out=BASE/'staging'/(sid+'.jsonl');tmp=out.with_suffix('.jsonl.tmp');stats=collections.Counter();start=time.time()
        try:
            with tmp.open('w',encoding='utf-8') as f:
                for rec in iter_records(src):
                    stats['source_records_scanned']+=1;has=False
                    for event in mine(rec,src):
                        has=True;stats['candidate_events']+=1;stats['status:'+event['event_status']]+=1
                        f.write(json.dumps(event,ensure_ascii=False)+'\n')
                    stats['candidate_source_records']+=int(has)
            tmp.replace(out);stats=dict(stats);stats.update(status='complete',seconds=round(time.time()-start,2))
        except Exception as e:stats=dict(stats);stats.update(status='failed',error=type(e).__name__+': '+str(e))
        dump(BASE/'staging'/(sid+'.stats.json'),stats);print(json.dumps({'source':sid,**stats},ensure_ascii=False),flush=True)

def main():
    global BASE
    ap=argparse.ArgumentParser();ap.add_argument('stage',choices=['extract']);ap.add_argument('--only',nargs='*');ap.add_argument('--base',default=str(BASE));a=ap.parse_args();BASE=Path(a.base)
    if BASE.drive.upper()!='E:':raise ValueError('Corpus must stay on E:')
    extract(a.only)

if __name__=='__main__':sys.stdout.reconfigure(encoding='utf-8');main()
