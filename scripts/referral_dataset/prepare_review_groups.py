"""Group v0.2.0 semantic-review records for the user's decisions; no relabeling."""
from pathlib import Path
import collections,gzip,hashlib,json,re,sys

BASE=Path('E:/RuralDocData/referral_dataset')
OUT=BASE/'review/2026-11-20'
INPUT=BASE/'release/v0.2.0/reclassification_review_zh.jsonl.gz'
GROUPS=[
 ('G01','医院就诊建议线索','有去医院诊治的建议或选择指向，表达方式没有被上一轮规则识别。','这些医院就诊建议是否统一归为转院？'),
 ('G02','专科或转介动作线索','有专科就诊、会诊或转介线索，需要确认它表达的是患者去向。','是否保留为一般转诊，或其中有明确转院？'),
 ('G03','其他医院的诊疗经历','记载在其他医院检查、诊断或治疗，片段未必交代转出与接收过程。','既往或外院诊疗经历，是否纳入转院数据？'),
 ('G04','到院或入院记录','记载到院、被送来、入院或收治，但转介来源和方式未必明确。','到院或入院记录是否纳入转诊？'),
 ('G05','医院能力、费用及背景介绍','讨论医院服务、设备、费用或治疗背景，尚需确认是否包含转介建议。','这类背景信息是保留、剔除，还是暂缓？'),
 ('G06','医院选择或就医询问','患者询问去哪家医院、医院是否合适或是否需要转介。','患者询问是否纳入转诊语料？执行状态仍保留询问。'),
 ('G07','出院、随访或结局线索','主要描述出院、随访或结局，需要判断与转介事件的关系。','是否保留为转诊后续信息，或暂不纳入？'),
 ('G08','疑似非转介用语','命中转移、指代等词，但可能是医学术语、物理转移或其他非患者转介含义。','是否剔除；有独立转介线索的记录可单独保留。'),
 ('G09','需结合上下文判断','暂时不能归入前面几种问题，需要阅读原文或回查完整来源。','逐条查看，或先统一暂缓。'),
]

def find(pattern,text):return re.search(pattern,text,re.I)
def grouping(r):
 t=r['text_original'];lang=r['original_language']
 if find(r'\b(?:embryo|gene|electron|energy|heat|oxygen|protein|nuclear|blastocyst)\s+transfer\b|transfer caps|referred pain|referring (?:him|her) as|referr\w* to .{0,30} as|转入(?:肾功能不全|血液|血流|细胞)|心理状态转至',t):
  return 'G08','疑似术语或非患者转介含义'
 if lang=='zh':
  if find(r'(?:决定|使用|选用|找|寻找|选好|挂|咨询|联系|问问|问一下).{0,25}(?:医院|专科)|(?:应|应该|可以|需要|最好|必须|建议).{0,12}在.{0,15}医院|医院.{0,16}(?:诊病|你去看看|您去看看)|医院.{0,8}(?:即可|就行)|专科医院.{0,12}去看看',t):
   return 'G01','医院目标与建议/选择用语相邻'
  if find(r'(?:是否|哪家|哪个|哪里|何处|怎么选|好吗|好一些|需要去|要不要|能否|可以吗|行吗|吗[？?]?).{0,50}(?:医院|专科)|(?:医院|专科).{0,50}(?:哪家|哪个好|哪里|如何|是否|行吗|好吗|可以吗|合适吗)|哪家.{0,8}(?:好|强)',t) or (r.get('speaker_role') in ('患者','提问') and '?' in t and find(r'医院|专科',t)):
   return 'G06','医院选择或就医条件的询问线索'
  if find(r'转院|转诊|转科|转介|转入.{0,10}(?:科|院|病房)|(?:咨询|会诊|就诊|挂号|诊治|检查).{0,10}(?:科|门诊)|(?:科|门诊).{0,10}(?:会诊|就诊|检查)',t):
   return 'G02','专科或转介动作线索'
  if find(r'出院|随访|死亡|去世|病故',t):return 'G07','出院、随访或结局措辞'
  if find(r'曾|既往|以前|之前|上次|去年|前年|年前|月前|天前|看过|看了|去了|住过|住院|诊断|做过|治疗过|医院(?:吃|打|开|查|做)|在.{0,12}医院.{0,12}(?:治疗|手术|检查)',t):
   return 'G03','已经发生的医院就诊/诊疗经历线索'
  if find(r'费用|收费|价格|多少钱|几万|[0-9]+元|设备|开展|技术|经验|水平|条件|规模|医生|一般|通常|大多|先进|检查|手术|治疗|进行',t):
   return 'G05','医院服务、能力、费用或诊疗背景'
 else:
  if find(r'\b(?:died|death|deceased|follow[- ]?up|followed up|discharged|discharge)\b',t):return 'G07','出院、随访或结局措辞'
  if find(r'\b(?:brought|transported|arrived|admitted|admission|presented|hospitalized|hospitalised)\b',t) and not find(r'\b(?:previous|previously|earlier|ago|prior|history)\b',t):
   return 'G04','到院、入院或被送来等措辞，未确认转介来源'
  if find(r'\b(?:referr\w*|transfer\w*|consult\w*|visit\w*|see|seek|sent|send)\b',t) and find(r'\b(?:doctor|physician|specialist|surgeon|cardiolog\w*|neurolog\w*|clinic|department|ward|ICU|ENT|cent(?:er|re)|institute|hospital)\b',t) and not find(r'\b(?:previous|previously|earlier|ago|prior|history)\b',t):
   return 'G02','患者转介/专科动作及医疗去向用语'
  if find(r'\b(?:another|outside|other|tertiary|referring|local|regional|district|community)\s+(?:\w+\s+){0,3}(?:hospital|cent(?:er|re)|facility)\b|\b(?:previous|previously|earlier|ago|prior|history|diagnos\w*|underwent|undergone|treated|treatment|biopsy|surgery|performed|CT|MRI)\b',t):
   return 'G03','外院或既往检查/诊断/治疗经历'
  if find(r'\b(?:cost|price|equipment|capability|service|facility)\b',t):return 'G05','机构服务或能力背景'
 return 'G09','现有片段不足以归入明确问题组'

def norm(t):return re.sub(r'\W+','',t).lower()
def main():
 OUT.mkdir(parents=True,exist_ok=True)
 with gzip.open(INPUT,'rt',encoding='utf-8') as f:original=[json.loads(line) for line in f]
 assert len(original)==6902
 counts=collections.Counter();unique=collections.defaultdict(set);rows=[]
 fields=['record_id','case_group_id','source_id','source_name','source_kind','source_url','source_record_id','source_field','source_span','original_language','text_original','text_zh','event_status','referral_scope','speaker_role','translation_status','data_tier']
 for r in original:
  gid,reason=grouping(r);counts[gid]+=1;unique[gid].add(norm(r['text_original']))
  row={k:r.get(k) for k in fields};row.update(group_id=gid,group_reason=reason,prior_review_flags=r['classification_v2']['flags'])
  rows.append(row)
 assert len({r['record_id'] for r in rows})==len(rows)
 textcounts=collections.Counter(norm(r['text_original']) for r in rows)
 for row in rows:row['same_text_count']=textcounts[norm(row['text_original'])]
 groups=[dict(id=g,name=n,description=d,question=q,count=counts[g],unique_text_count=len(unique[g])) for g,n,d,q in GROUPS]
 rows.sort(key=lambda r:(r['group_id'],-r['same_text_count'],len(r['text_original']),r['record_id']))
 data={'dataset_id':'ruraldoc-v020-semantic-review-6902','grouping_version':'2026-11-20-v1','source_sha256':hashlib.sha256(INPUT.read_bytes()).hexdigest(),'total':len(rows),'groups':groups,'records':rows}
 (OUT/'review_data.json').write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
 with (OUT/'分组明细.jsonl').open('w',encoding='utf-8') as f:
  for r in rows:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 samples={g['id']:[r for r in rows if r['group_id']==g['id']][:4] for g in groups}
 (OUT/'分组统计.json').write_text(json.dumps({'total':len(rows),'groups':groups,'source_sha256':data['source_sha256']},ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({'total':len(rows),'groups':groups,'examples':{k:[r['text_original'][:160] for r in v] for k,v in samples.items()}},ensure_ascii=False,indent=2))
if __name__=='__main__':sys.stdout.reconfigure(encoding='utf-8');main()
