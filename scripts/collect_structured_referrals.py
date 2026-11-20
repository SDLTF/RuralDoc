"""Open-access demo EHR movement fields -> auditable Chinese records.

Only official publicly accessible demo releases are fetched, never credentialed EHR.
Templates render recorded fields; they do not invent referral reasons or outcomes.
"""
from __future__ import annotations
import collections,csv,gzip,json,sys,time
from pathlib import Path
import collect_referral_sources as c
from build_referral_dataset import digest,dump

BASE=Path('E:/RuralDocData/referral_dataset')
SPECS=[('mimic_iv_demo','mimic-iv-demo','2.2',['hosp/admissions.csv.gz','hosp/transfers.csv.gz','hosp/patients.csv.gz']),('eicu_demo','eicu-crd-demo','2.0',['patient.csv.gz']),('mimic_ed_demo','mimic-iv-ed-demo','2.2',['ed/edstays.csv.gz'])]
CARE={'Medicine':'内科','Med/Surg':'内外科','Neurology':'神经内科','Medicine/Cardiology':'内科／心脏科','Transplant':'移植科','Cardiac Surgery':'心脏外科','Discharge Lounge':'出院等候区','Medical Intensive Care Unit (MICU)':'内科重症监护室','Surgical Intensive Care Unit (SICU)':'外科重症监护室','Medical/Surgical Intensive Care Unit (MICU/SICU)':'内外科重症监护室','Cardiac Vascular Intensive Care Unit (CVICU)':'心血管重症监护室','Hematology/Oncology':'血液／肿瘤科','Emergency Department Observation':'急诊观察区','Med/Surg/Trauma':'内外科／创伤科','PACU':'麻醉后恢复室','Hematology/Oncology Intermediate':'血液／肿瘤科中间监护病区','Vascular':'血管科','Trauma SICU (TSICU)':'创伤外科重症监护室','Coronary Care Unit (CCU)':'冠心病监护室','Med/Surg/GYN':'内外科／妇科','Neuro Surgical Intensive Care Unit (Neuro SICU)':'神经外科重症监护室','Neuro Stepdown':'神经科过渡监护病区','Surgery/Trauma':'外科／创伤科','Psychiatry':'精神科','Observation':'观察区','Neuro Intermediate':'神经科中间监护病区','Unknown':'未注明','Cardiology Surgery Intermediate':'心脏外科中间监护病区','Medicine/Cardiology Intermediate':'内科／心脏科中间监护病区','Cardiology':'心脏科','Emergency Department':'急诊科'}
LOC={'Other Hospital':'其他医院','Other ICU':'其他重症监护室','ICU':'重症监护室','Floor':'普通病房','Acute Care/Floor':'急性病护理／普通病房','Step-Down Unit (SDU)':'过渡监护病区','ICU to SDU':'重症监护室至过渡监护病区','Telemetry':'心电监护病区','Other Internal':'其他院内科室','Skilled Nursing Facility':'专业护理机构','Rehabilitation':'康复机构','Nursing Home':'护理院','Operating Room':'手术室','Recovery Room':'恢复室','PACU':'麻醉后恢复室','Emergency Department':'急诊科','Chest Pain Center':'胸痛中心'}
ADM={'TRANSFER FROM HOSPITAL':'其他医院转入','PHYSICIAN REFERRAL':'医生转介','CLINIC REFERRAL':'门诊转介','TRANSFER FROM SKILLED NURSING FACILITY':'专业护理机构转入','INTERNAL TRANSFER TO OR FROM PSYCH':'院内精神科转入或转出'}
DIS={'ACUTE HOSPITAL':'急性病医院','SKILLED NURSING FACILITY':'专业护理机构','REHAB':'康复机构','CHRONIC/LONG TERM ACUTE CARE':'慢性／长期急性病护理机构','PSYCH FACILITY':'精神科机构','HOSPICE':'临终关怀机构'}

def rows(folder,file):
    with gzip.open(folder/file,'rt',encoding='utf-8',newline='') as f:yield from csv.DictReader(f)

def make(src,row,table,rid,group,field,zh,scope,from_type=None,to_type=None):
    origin=json.dumps(row,ensure_ascii=False,sort_keys=True);full=digest(src['id']+'|'+table+'|'+origin)
    text=f'{field}={row[field]}'
    return {'record_id':digest(full+'|'+field)[:24],'case_group_id':digest(group)[:24],'case_content_hash':full,'source_id':src['id'],'source_name':src['name'],'source_record_id':table+':'+rid,'source_group_id':group,'source_kind':'structured_ehr','source_url':src['url'],'source_field':table+'/'+field,'speaker_role':'结构化病历字段','source_span':None,'original_language':'en','language':'zh','text_original':text,'text_zh':zh,'translation_status':'结构化字段中文映射','translation_model':None,'evidence_window_truncated':False,'event_status':'结构化记录已发生','referral_scope':scope,'evidence_strength':'结构化转入转出字段','annotation_method':'原始字段确定性映射','clinical_review_status':'未经临床复核','source_institution':None,'destination_institution':None,'source_institution_type':from_type,'destination_institution_type':to_type,'transport_mode':None,'travel_minutes':None,'acceptance_status':None,'outcome':None,'source_license':src['license'],'split':'pending','schema_version':'0.1.0','structured_original':row,'evidence_representation':'结构化字段的中文呈现；原字段值及完整源行保留'}

def run_source(sid,remote,version,files):
    folder=BASE/'raw'/sid;root=f'https://physionet.org/files/{remote}/{version}/'
    spec={'id':sid,'name':remote+' 公开演示版','kind':'structured_ehr','lang':'en','url':f'https://physionet.org/content/{remote}/{version}/','direct':[(root+n,n,None) for n in files+['LICENSE.txt','SHA256SUMS.txt']]+[(f'https://physionet.org/content/{remote}/get-zip/{version}/','complete_demo.zip',None)],'license':'Open Data Commons Open Database License v1.0','coverage':'公开演示版完整压缩包；转诊相关表另存便于处理'}
    src=c.collect(spec)
    if not all((folder/f).exists() for f in files):raise ValueError('Missing structured input tables')
    events=[];scanned=0;candidate_ids=set()
    if sid=='mimic_iv_demo':
        for row in rows(folder,'hosp/admissions.csv.gz'):
            scanned+=1;rid=row['hadm_id'];group='mimic:'+row['subject_id']
            val=row['admission_location']
            if val in ADM:
                events.append(make(src,row,'hosp/admissions.csv.gz',rid,group,'admission_location','入院来源字段记载：'+ADM[val]+'。','院内或科室转诊' if val.startswith('INTERNAL') else '院间或机构转诊',from_type=ADM[val]));candidate_ids.add('admissions:'+rid)
            val=row['discharge_location']
            if val in DIS:
                events.append(make(src,row,'hosp/admissions.csv.gz',rid,group,'discharge_location','出院去向字段记载：转往'+DIS[val]+'。','院间或机构转诊',to_type=DIS[val]));candidate_ids.add('admissions:'+rid)
        for row in rows(folder,'hosp/transfers.csv.gz'):
            scanned+=1
            if row['eventtype']!='transfer':continue
            val=row['careunit'];label=CARE.get(val)
            if not label:raise ValueError('Unmapped care unit '+val)
            if val in ('Discharge Lounge','Unknown'):continue
            events.append(make(src,row,'hosp/transfers.csv.gz',row['transfer_id'],'mimic:'+row['subject_id'],'careunit','院内转移记录的目标病区为：'+label+'。','院内或科室转诊',to_type=label));candidate_ids.add('transfer:'+row['transfer_id'])
    elif sid=='eicu_demo':
        # Repeated hospital fields across several ICU stays are one stay-level observation.
        seen=set()
        for row in rows(folder,'patient.csv.gz'):
            scanned+=1;rid=row['patientunitstayid'];group='eicu:'+row['uniquepid']
            for field in ['hospitaladmitsource','unitadmitsource','hospitaldischargelocation','unitdischargelocation']:
                val=row[field]
                if val not in LOC:continue
                if field=='hospitaladmitsource' and val!='Other Hospital':continue
                tag=(row['patienthealthsystemstayid'] if field.startswith('hospital') else rid,field,val)
                if tag in seen:continue
                seen.add(tag);label=LOC[val];external=val in ('Other Hospital','Skilled Nursing Facility','Rehabilitation','Nursing Home')
                direction='转入来源' if 'admitsource' in field else '转出去向'
                zh=('住院' if field.startswith('hospital') else '监护单元')+direction+'字段记载：'+label+'。'
                events.append(make(src,row,'patient.csv.gz',rid,group,field,zh,'院间或机构转诊' if external else '院内或科室转诊',from_type=label if direction=='转入来源' else None,to_type=label if direction=='转出去向' else None));candidate_ids.add(rid)
    else:
        for row in rows(folder,'ed/edstays.csv.gz'):
            scanned+=1
            if row['disposition']!='TRANSFER':continue
            events.append(make(src,row,'ed/edstays.csv.gz',row['stay_id'],'mimic:'+row['subject_id'],'disposition','急诊处置去向字段记载为“转出”，目标机构及转出方式未在该字段说明。','去向待核实'));candidate_ids.add(row['stay_id'])
    with (BASE/'staging'/(sid+'.jsonl')).open('w',encoding='utf-8') as f:
        for r in events:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    stats={'source_records_scanned':scanned,'candidate_source_records':len(candidate_ids),'candidate_events':len(events),'status':'complete','note':'结构化转移字段映射；扫描单位为相关表行数，不含未使用表。'}
    dump(BASE/'staging'/(sid+'.stats.json'),stats);print(json.dumps({'source':sid,**stats},ensure_ascii=False),flush=True)

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    for spec in SPECS:run_source(*spec)
