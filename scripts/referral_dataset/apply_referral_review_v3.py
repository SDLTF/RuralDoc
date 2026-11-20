"""Validate and apply the submitted user decisions; never execute file content."""
from __future__ import annotations
import argparse,collections,contextlib,copy,gzip,hashlib,io,json,shutil,sqlite3,sys
from datetime import datetime,timezone,timedelta
from pathlib import Path

BASE=Path('E:/RuralDocData/referral_dataset')
VERSION='0.3.0'
LABELS={'transfer':'转院','referral':'一般转诊','exclude':'剔除','defer':'暂缓',None:'未处理'}
FILES={'all':'referral_zh_all.jsonl.gz','active':'referral_active_zh.jsonl.gz','转院':'hospital_transfer_zh.jsonl.gz',
       '一般转诊':'general_referral_zh.jsonl.gz','剔除':'excluded_by_user_review_zh.jsonl.gz',
       '搁置':'held_out_destination_unverified_zh.jsonl.gz','reviewed_retained':'reviewed_retained_zh.jsonl.gz'}

def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(4*1024*1024),b''):h.update(b)
    return h.hexdigest()

def dump(p,obj):p.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')

def require(condition,msg):
    if not condition:raise ValueError(msg)

def validate_review(d,meta):
    require(d.get('format')=='ruraldoc-review-decisions-v1','Unknown review format')
    for k in ['dataset_id','source_sha256']:
        require(d.get(k)==meta[k],'Mismatched '+k)
    require(d.get('grouping_version')==meta['grouping_version'],'Mismatched grouping version')
    kept={r['record_id']:r for r in meta['records']};removed={r['record_id']:r for r in meta.get('excluded_records',[])}
    expected=kept|removed
    rows=d.get('records',[]);require(len(rows)==len(expected),'Record count mismatch')
    require(len({r['record_id'] for r in rows})==len(rows),'Duplicate record IDs')
    actual={r['record_id']:r for r in rows}
    require(set(actual)==set(expected),'Missing or unknown record IDs')
    groups={g['id']:g for g in meta['groups']}
    state=d.get('state',{});defaults=state.get('groupDefaults',{});overrides=state.get('overrides',{});notes=state.get('notes',{})
    require(set(defaults)<=set(groups),'Unknown group default')
    require(set(overrides)<=set(kept),'Invalid/removed record override')
    require(set(notes)<=set(expected),'Unknown note record')
    require(all(a in LABELS and a is not None for a in list(defaults.values())+list(overrides.values())),'Invalid action in state')
    require(all(isinstance(n,str) for n in notes.values()),'Invalid note type')
    counted=collections.Counter();origins=collections.Counter();counts={'done':0,'defer':0,'pending':0,'overrides':len(overrides),'active_records':len(kept),'policy_excluded':len(removed),'source_records':len(expected)}
    by_group=collections.Counter()
    for rid,r in actual.items():
        original=expected[rid]
        for field in ['group_id','source_id']:
            require(r.get(field)==original[field],'Source/group mismatch: '+rid)
        require(r.get('original_event_status')==original['event_status'],'Event status mismatch: '+rid)
        require(r.get('note','')==notes.get(rid,''),'Note state mismatch: '+rid)
        if rid in removed:
            action='exclude';origin='user_question_exclusion_policy'
        else:
            action=overrides.get(rid,defaults.get(original['group_id']))
            origin='record' if rid in overrides else 'group' if original['group_id'] in defaults else 'pending'
            counts['done' if action in ('transfer','referral','exclude') else 'defer' if action=='defer' else 'pending']+=1
        require(r.get('action')==action,'Action conflicts with state: '+rid)
        require(r.get('decision_origin')==origin,'Decision origin mismatch: '+rid)
        require(r.get('action_label')==LABELS[action],'Action label mismatch: '+rid)
        counted[action]+=1;origins[origin]+=1;by_group[(r['group_id'],action)]+=1
    require(counts==d.get('counts'),'Declared counts do not reconcile')
    require(counts['defer']==0 and counts['pending']==0,'Unfinished decisions; refuse to treat as complete')
    exported_groups=d.get('groups',[])
    require(len(exported_groups)==len(groups) and {g['id'] for g in exported_groups}==set(groups),'Group coverage mismatch')
    for g in exported_groups:
        require(g.get('count')==groups[g['id']]['count'],'Group record count mismatch')
        require(g.get('default_action')==defaults.get(g['id']),'Group action mismatch')
    if removed:
        require(d.get('exclusion_policy')==meta.get('exclusion_policy'),'Question exclusion policy mismatch')
    return actual,{'status':'passed','input_records':len(actual),'counts':counts,'actions':dict(counted),'origins':dict(origins),
        'by_group':[{'group_id':gid,'group_name':groups[gid]['name'],'action':action,'count':n} for (gid,action),n in sorted(by_group.items())],
        'checks':['数据版本与来源哈希一致','记录编号唯一且完整','分组与原来源一致','逐条意见符合分组默认及例外','原执行状态一致','问句剔除规则一致','汇总数量与逐条意见一致','全部意见已完成']}

def classification(r,old_class,old_status,decisions,input_sha,exported_at):
    rid=r['record_id']
    if rid in decisions:
        d=decisions[rid];a=d['action'];origin=d['decision_origin']
        basis={'group':'用户按组复核','record':'用户单条复核','user_question_exclusion_policy':'用户问句剔除规则'}[origin]
        return {'version':VERSION,'main_class':LABELS[a] if a in ('transfer','referral') else None,
            'dataset_status':'保留' if a in ('transfer','referral') else '剔除','decision_basis':basis,
            'review_action':a,'review_origin':origin,'review_group_id':d['group_id'],'review_note':d.get('note',''),
            'decision_artifact_sha256':input_sha,'decision_exported_at':exported_at,
            'meaning':'用户对语料类别及是否纳入的处理意见；不改变原临床复核状态'}
    if old_status=='按要求搁置':
        return {'version':VERSION,'main_class':None,'dataset_status':'搁置','decision_basis':'用户指定暂不处理'}
    require(old_class in ('转院','一般转诊') and old_status=='已按新口径分类','Unexpected unreviewed parent record: '+rid)
    return {'version':VERSION,'main_class':old_class,'dataset_status':'保留','decision_basis':'沿用v0.2.0自动分类'}

def build(input_path,parent,review_metadata,out):
    require(out.resolve().drive.upper()=='E:','Data output must be on E:')
    require(not out.exists(),'Output exists; use a new directory')
    d=json.loads(input_path.read_text(encoding='utf-8-sig'));meta=json.loads(review_metadata.read_text(encoding='utf-8'))
    decisions,checked=validate_review(d,meta)
    require(sha(parent/'reclassification_review_zh.jsonl.gz')==d['source_sha256'],'Frozen review subset hash mismatch')
    dbpath=parent/'referral_zh.sqlite';parent_sha=sha(dbpath);input_sha=sha(input_path)
    source=sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True);source.execute('PRAGMA query_only=ON')
    pool={rid for rid, in source.execute("SELECT record_id FROM records WHERE reclassification_status='需复核转介语义'")}
    require(pool==set(decisions),'Decisions do not match frozen pending subset')
    out.mkdir(parents=True)
    shutil.copy2(input_path,out/'用户提交处理意见.json')
    shutil.copy2(review_metadata,out/'审核页数据快照.json')
    target=sqlite3.connect(out/'referral_zh.sqlite')
    target.executescript('''CREATE TABLE records (
        record_id TEXT PRIMARY KEY,case_group_id TEXT,source_id TEXT,source_kind TEXT,data_tier TEXT,
        event_status TEXT,referral_scope TEXT,split TEXT,referral_class TEXT,dataset_status TEXT,
        decision_basis TEXT,text_zh TEXT,text_original TEXT,json TEXT NOT NULL);
        CREATE TABLE sources(source_id TEXT PRIMARY KEY,json TEXT NOT NULL);
        CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);''')
    for row in source.execute('SELECT source_id,json FROM sources'):target.execute('INSERT INTO sources VALUES (?,?)',row)
    totals=collections.Counter();status_counts=collections.Counter();basis_counts=collections.Counter();kind_counts=collections.Counter()
    reviewed_retained=0
    with contextlib.ExitStack() as stack:
        streams={}
        for key,name in FILES.items():
            raw=stack.enter_context((out/name).open('wb'))
            gz=stack.enter_context(gzip.GzipFile(filename='',fileobj=raw,mode='wb',mtime=0,compresslevel=6))
            streams[key]=stack.enter_context(io.TextIOWrapper(gz,encoding='utf-8',newline='\n'))
        for i,(rid,old_class,old_status,raw) in enumerate(source.execute('SELECT record_id,referral_class,reclassification_status,json FROM records ORDER BY record_id'),1):
            r=json.loads(raw);cl=classification(r,old_class,old_status,decisions,input_sha,d['exported_at'])
            if cl['dataset_status']!='搁置':
                r['classification_v3']=cl;raw=json.dumps(r,ensure_ascii=False,separators=(',',':'))
            bucket=cl['main_class'] if cl['dataset_status']=='保留' else cl['dataset_status']
            totals[bucket]+=1;status_counts[cl['dataset_status']]+=1;basis_counts[cl['decision_basis']]+=1;kind_counts[(bucket,r['source_kind'])]+=1
            streams['all'].write(raw+'\n');streams[bucket].write(raw+'\n')
            if cl['dataset_status']=='保留':
                streams['active'].write(raw+'\n')
                if rid in decisions:streams['reviewed_retained'].write(raw+'\n');reviewed_retained+=1
            target.execute('INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(
                rid,r['case_group_id'],r['source_id'],r['source_kind'],r['data_tier'],r['event_status'],r['referral_scope'],r['split'],
                cl['main_class'],cl['dataset_status'],cl['decision_basis'],r['text_zh'],r['text_original'],raw))
            if i%25000==0:target.commit();print(json.dumps({'processed':i,'counts':dict(totals)},ensure_ascii=False),flush=True)
    target.executescript('''CREATE INDEX by_class ON records(referral_class);CREATE INDEX by_status ON records(dataset_status);
        CREATE INDEX by_source ON records(source_id);CREATE INDEX by_group ON records(case_group_id);''')
    for k,v in {'version':VERSION,'parent_version':'0.2.0','parent_sha256':parent_sha,'decision_artifact_sha256':input_sha}.items():
        target.execute('INSERT INTO metadata VALUES (?,?)',(k,v))
    target.commit();target.close();source.close()
    require(sha(dbpath)==parent_sha,'Parent database changed')
    require(sha(input_path)==input_sha,'Submitted review changed')
    dump(out/'review_import_validation.json',checked)
    report={'version':VERSION,'built_at':datetime.now(timezone(timedelta(hours=8))).isoformat(),'parent_version':'0.2.0',
        'input_records':sum(totals.values()),'counts':dict(totals),'active_records':status_counts['保留'],'status_counts':dict(status_counts),
        'previous_active_records':99784,'newly_retained':reviewed_retained,'review_actions':checked['actions'],'review_origins':checked['origins'],
        'by_review_group':checked['by_group'],'decision_basis_counts':dict(basis_counts),
        'by_source_kind':[{'bucket':bucket,'source_kind':kind,'count':n} for (bucket,kind),n in sorted(kind_counts.items())],
        'review_exported_at':d['exported_at'],'review_exported_at_beijing':datetime.fromisoformat(d['exported_at'].replace('Z','+00:00')).astimezone(timezone(timedelta(hours=8))).isoformat(),
        'parent_db_sha256':parent_sha,'decision_artifact_sha256':input_sha,'source_review_subset_sha256':d['source_sha256'],
        'clinical_review_status_policy':'原clinical_review_status全部保留；用户按组/单条的语料分类不自动视作临床逐条核验',
        'question_exclusion_scope':'问句剔除仅应用于本轮6,902条复核候选；沿用的主集未重新筛问句','files':FILES}
    dump(out/'review_application_report.json',report)
    shutil.copy2(parent/'source_catalog.json',out/'source_catalog.json')
    shutil.copy2(Path(__file__),out/Path(__file__).name)
    print(json.dumps({'out':str(out),'counts':dict(totals),'active':report['active_records']},ensure_ascii=False),flush=True)
    return report

def verify(parent,out):
    report=json.loads((out/'review_application_report.json').read_text(encoding='utf-8'))
    a=sqlite3.connect((parent/'referral_zh.sqlite').as_uri()+'?mode=ro',uri=True)
    b=sqlite3.connect((out/'referral_zh.sqlite').as_uri()+'?mode=ro',uri=True)
    require(b.execute('PRAGMA integrity_check').fetchone()[0]=='ok','SQLite integrity failure')
    expected={};held=0;reviewed=0
    decisions=json.loads((out/'用户提交处理意见.json').read_text(encoding='utf-8-sig'))
    dm={r['record_id']:r for r in decisions['records']}
    aq=a.execute('SELECT record_id,referral_class,reclassification_status,json FROM records ORDER BY record_id')
    bq=b.execute('SELECT record_id,referral_class,dataset_status,decision_basis,json FROM records ORDER BY record_id')
    for old,new in zip(aq,bq,strict=True):
        rid,oc,os,oj=old;nid,nc,ns,nb,nj=new
        require(rid==nid,'ID order/content mismatch')
        original=json.loads(oj);result=json.loads(nj)
        expected_cl=classification(original,oc,os,dm,report['decision_artifact_sha256'],decisions['exported_at'])
        require((nc,ns,nb)==(expected_cl['main_class'],expected_cl['dataset_status'],expected_cl['decision_basis']),'Effective label mismatch')
        if ns=='搁置':require(oj==nj,'Held original JSON changed');held+=1
        else:require(result.pop('classification_v3')==expected_cl,'Classification evidence mismatch')
        require(result==original,'Original source fields changed: '+rid)
        if rid in dm:reviewed+=1
        expected[rid]=nc if ns=='保留' else ns
    a.close();b.close()
    require(held==30141 and reviewed==6902,'Group counts changed')
    require(sha(parent/'referral_zh.sqlite')==report['parent_db_sha256'],'Parent SHA mismatch')
    require(sha(out/'用户提交处理意见.json')==report['decision_artifact_sha256'],'Review artifact SHA mismatch')
    primary=set();active=set();all_ids=set();reviewed_ids=set();file_counts={}
    for key,name in FILES.items():
        ids=set()
        with gzip.open(out/name,'rt',encoding='utf-8') as f:
            for line in f:
                r=json.loads(line);rid=r['record_id'];require(rid in expected and rid not in ids,'Unknown/duplicate export ID');ids.add(rid)
                if key=='all':all_ids.add(rid)
                elif key=='active':require(expected[rid] in ('转院','一般转诊'),'Nonactive row in main');active.add(rid)
                elif key=='reviewed_retained':require(rid in dm and dm[rid]['action'] in ('transfer','referral'),'Invalid reviewed subset');reviewed_ids.add(rid)
                else:require(expected[rid]==key and rid not in primary,'Incorrect/overlapping partition');primary.add(rid)
        file_counts[name]=len(ids)
    require(all_ids==primary==set(expected),'Missing export records')
    require(len(active)==report['active_records']==101305,'Active count mismatch')
    require(len(reviewed_ids)==report['newly_retained']==1521,'Retained reviewed count mismatch')
    v={'status':'passed','records_checked':len(expected),'held_original_json_unchanged':held,'submitted_decisions_applied':reviewed,
       'original_fields_preserved':True,'event_status_and_source_kind_preserved':True,'parent_hash_unchanged':True,
       'source_input_copy_hash_verified':True,'sqlite_integrity':'ok','partitions_disjoint_and_complete':True,'file_counts':file_counts,
       'scope':'工程一致性与用户意见应用校验，不是临床准确率评测'}
    dump(out/'validation_report.json',v);print(json.dumps(v,ensure_ascii=False),flush=True)
    return v

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');p=argparse.ArgumentParser()
    p.add_argument('command',choices=['build','verify']);p.add_argument('--input',type=Path)
    p.add_argument('--parent',type=Path,default=BASE/'release/v0.2.0')
    p.add_argument('--review-metadata',type=Path,default=BASE/'review/2026-11-20/review_data.json')
    p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    if args.command=='build':require(args.input is not None,'--input required');build(args.input.resolve(),args.parent.resolve(),args.review_metadata.resolve(),args.output.resolve())
    else:verify(args.parent.resolve(),args.output.resolve())
