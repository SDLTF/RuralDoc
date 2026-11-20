"""Collect ungated clinical text sources; do not execute downloaded code.

All data defaults to E:. Public access is checked independently of reuse license.
"""
from __future__ import annotations
import argparse, concurrent.futures, hashlib, json, os, shutil, sys, time
from pathlib import Path
from urllib.parse import quote
import requests

BASE = Path('E:/RuralDocData/referral_dataset')
ROOT = Path(__file__).resolve().parents[1]
UA = {'User-Agent': 'RuralDoc-Referral-Research/0.1'}
LOCAL_URLS={
 'medchain':{'merged_cases.json':'https://huggingface.co/datasets/ljwztc/MedChain/resolve/769a6de3333bf1ab5e283d2ccbdba62029686a07/merged_cases.json'},
 'imcs21':{name:'https://raw.githubusercontent.com/lemuria-wchen/imcs21/836048f491704011dba229a5bd04db5f7f4d2bbe/'+('README.md' if name=='README.upstream.md' else 'dataset/'+name) for name in ['train.json','dev.json','README.upstream.md']},
 'pmc_patients':{'PMC-Patients.csv':'https://huggingface.co/datasets/zhengyun21/PMC-Patients/resolve/28d8836518f86d4f1e6358ea8ec09977023e5766/PMC-Patients.csv?download=true','LICENSE.txt':'https://raw.githubusercontent.com/zhao-zy15/PMC-Patients/master/LICENSE','README.upstream.md':'https://raw.githubusercontent.com/zhao-zy15/PMC-Patients/master/datasets/README.md'}
}

def write_json(p, x):
    p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_suffix(p.suffix+'.tmp')
    t.write_text(json.dumps(x, ensure_ascii=False, indent=2), encoding='utf-8')
    t.replace(p)

def sha256(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(4*1024*1024),b''): h.update(b)
    return h.hexdigest()

def download(url, dest, expected_size=None):
    dest.parent.mkdir(parents=True,exist_ok=True)
    if dest.exists() and (expected_size is None or dest.stat().st_size==expected_size):
        return {'path':str(dest),'bytes':dest.stat().st_size,'sha256':sha256(dest),'url':url,'cached':True}
    if expected_size and expected_size>512*1024*1024:
        return ranged_download(url,dest,expected_size)
    part=dest.with_suffix(dest.suffix+'.part')
    for attempt in range(4):
        try:
            # Full restart avoids silently concatenating an ignored Range response.
            with requests.get(url,headers=UA,stream=True,timeout=(25,90)) as r:
                r.raise_for_status()
                declared=int(r.headers.get('Content-Length','0'))
                with part.open('wb') as out:
                    for b in r.iter_content(2*1024*1024):
                        if b: out.write(b)
                if declared and part.stat().st_size!=declared: raise ValueError('truncated HTTP body')
            if expected_size is not None and part.stat().st_size!=expected_size: raise ValueError('size does not match source metadata')
            with part.open('rb') as f: start=f.read(200)
            if dest.suffix in ('.zip','.json','.jsonl','.csv','.parquet','.argosmodel') and start.lstrip().lower().startswith((b'<!doctype html',b'<html')):
                raise ValueError('HTML login/error page instead of data')
            part.replace(dest)
            return {'path':str(dest),'bytes':dest.stat().st_size,'sha256':sha256(dest),'url':url,'cached':False}
        except Exception:
            if attempt==3: raise
            time.sleep(2*(attempt+1))


def ranged_download(url,dest,size):
    """Bounded validated ranges avoid a single multi-GB proxy response stalling forever."""
    folder=dest.parent/(dest.name+'.ranges');folder.mkdir(parents=True,exist_ok=True);step=64*1024*1024
    def part(start):
        end=min(start+step,size)-1;p=folder/str(start)
        if p.exists() and p.stat().st_size==end-start+1:return p
        for attempt in range(4):
            try:
                u=url+('&' if '?' in url else '?')+'segment='+str(start)
                with requests.get(u,headers={**UA,'Range':f'bytes={start}-{end}'},stream=True,timeout=(20,60)) as r:
                    r.raise_for_status()
                    if r.status_code!=206 or r.headers.get('Content-Range')!=f'bytes {start}-{end}/{size}':raise ValueError('Incorrect range response')
                    with p.with_suffix('.part').open('wb') as f:
                        for chunk in r.iter_content(1024*1024):f.write(chunk)
                if p.with_suffix('.part').stat().st_size!=end-start+1:raise ValueError('Incomplete range')
                p.with_suffix('.part').replace(p);return p
            except Exception:
                if attempt==3:raise
                time.sleep(attempt+1)
    starts=list(range(0,size,step))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for i,_ in enumerate(ex.map(part,starts)):
            if i%8==0:print(json.dumps({'range_download':dest.name,'chunks_done':i+1,'chunks_total':len(starts)}),flush=True)
    tmp=dest.with_suffix(dest.suffix+'.part')
    with tmp.open('wb') as out:
        for start in starts:
            with (folder/str(start)).open('rb') as src:shutil.copyfileobj(src,out,4*1024*1024)
    if tmp.stat().st_size!=size:raise ValueError('Assembled size mismatch')
    tmp.replace(dest)
    # Only delete validated chunk files in this exact range folder, never recursive shell deletion.
    for start in starts:(folder/str(start)).unlink()
    folder.rmdir()
    return {'path':str(dest),'bytes':size,'sha256':sha256(dest),'url':url,'ranged':True}

def source_specs():
    return [
      {'id':'medchain','name':'MedChain 中文病例','kind':'published_case','lang':'zh','local':[(str(Path(os.environ['TEMP'])/'ruraldoc-referral-audit-medchain.json'),'merged_cases.json')], 'url':'https://huggingface.co/datasets/ljwztc/MedChain','license':'CC-BY-NC-4.0'},
      {'id':'imcs21','name':'IMCS-21 中文儿科问诊','kind':'consultation','lang':'zh','local':[(str(ROOT/'data/raw/public_case_pilot/imcs21'/n),n) for n in ['train.json','dev.json','README.upstream.md']], 'url':'https://github.com/lemuria-wchen/imcs21','license':'未见单独数据许可；作者公开研究数据，保留原始条款'},
      {'id':'pmc_patients','name':'PMC-Patients 公开病例报告','kind':'published_case','lang':'en','local':[(str(ROOT/'data/raw/public_case_pilot/pmc'/n),n) for n in ['PMC-Patients.csv','LICENSE.txt','README.upstream.md']], 'url':'https://huggingface.co/datasets/zhengyun21/PMC-Patients','license':'CC-BY-NC-SA-4.0；各原论文条款同时保留'},
      {'id':'cmdd','name':'CMDD 中文医疗问答','kind':'consultation','lang':'zh','github':'Toyhom/Chinese-medical-dialogue-data','branch':'master','license':'以归档 LICENSE 为准'},
      {'id':'cmedqa2','name':'cMedQA2 中文医疗问答','kind':'consultation','lang':'zh','github':'zhangsheng93/cMedQA2','branch':'master','license':'非商业研究；见原 README'},
      {'id':'cmedqa1','name':'cMedQA 中文医疗问答','kind':'consultation','lang':'zh','github':'zhangsheng93/cMedQA','branch':'master','license':'非商业研究；见原 README'},
      {'id':'healthcaremagic','name':'HealthCareMagic-100k 公开问诊','kind':'consultation','lang':'en','hf':'lavita/ChatDoctor-HealthCareMagic-100k'},
      {'id':'meddg','name':'MedDG 中文胃肠问诊','kind':'consultation','lang':'zh','drive_folder':'https://drive.google.com/drive/folders/109WnXlNhmqttxYwb4EEscYGcA_-eq8Eg','url':'https://github.com/lwgkzl/MedDG','license':'作者公开研究数据，见原始条款'},
      {'id':'icliniq','name':'iCliniq-10k 公开问诊','kind':'consultation','lang':'en','drive_file':'1ZKbqgYqWc7DJHs3N9TQYQVPdDQmZaClA','filename':'icliniq.json','url':'https://github.com/Kent0n-Li/ChatDoctor','license':'作者公开研究数据；原问诊站点权利需核实'},
      {'id':'webmedqa','name':'webMedQA 中文医疗问答','kind':'consultation','lang':'zh','github':'hejunqing/webMedQA','branch':'master','license':'以归档条款为准；未确认统一数据许可'},
      {'id':'chatdoctor','name':'ChatDoctor 公开医疗对话','kind':'consultation','lang':'en','github':'Kent0n-Li/ChatDoctor','branch':'main','license':'仓库 Apache-2.0；原问诊站点文本权利需分别核实'},
      {'id':'medquad','name':'MedQuAD 医疗知识问答','kind':'knowledge','lang':'en','github':'abachaa/MedQuAD','branch':'master','license':'以归档 LICENSE/README 及 NIH 原站条款为准'},
      {'id':'lcmdc','name':'LCMDC 中文医疗对话','kind':'consultation','lang':'zh','direct':[('https://zenodo.org/records/13771008/files/dataset.zip?download=1','dataset.zip',342105000)],'url':'https://zenodo.org/records/13771008','license':'公开下载；许可待核实'},
      {'id':'huatuo_lite','name':'Huatuo26M-Lite 改写问答','kind':'rewritten_consultation','lang':'zh','hf':'FreedomIntelligence/Huatuo26M-Lite'},
      {'id':'huatuo_consultation','name':'Huatuo26M 问诊问题及回答链接','kind':'consultation_question_only','lang':'zh','hf':'FreedomIntelligence/huatuo_consultation_qa'},
      {'id':'huatuo_encyclopedia','name':'Huatuo26M 医疗百科问答','kind':'knowledge','lang':'zh','hf':'FreedomIntelligence/huatuo_encyclopedia_qa'},
      {'id':'huatuo_kg','name':'Huatuo26M 医学知识图谱问答','kind':'knowledge','lang':'zh','hf':'FreedomIntelligence/huatuo_knowledge_graph_qa'},
      {'id':'huatuo_test','name':'Huatuo26M 公开问答测试集','kind':'mixed_qa','lang':'zh','hf':'FreedomIntelligence/huatuo26M-testdatasets'},
      {'id':'cmb','name':'CMB 中文临床案例及医学考试','kind':'educational','lang':'zh','hf':'FreedomIntelligence/CMB','select':['CMB-datasets.zip','README.md']},
      {'id':'aci_bench','name':'ACI-Bench 模拟临床对话与病历','kind':'synthetic','lang':'en','github':'wyim/aci-bench','branch':'main','license':'以归档 LICENSE/README 为准'},
      {'id':'care_bench','name':'CARE-Bench 重构分诊评测病例','kind':'reconstructed_benchmark','lang':'en','github':'ningkko/CARE-bench','branch':'main','license':'CC-BY-NC-4.0（数据）；代码许可另核实'},
      {'id':'mtsamples','name':'MTSamples 医学转录示例','kind':'transcription_example','lang':'en','direct':[('https://www.kaggle.com/api/v1/datasets/download/tboyle10/medicaltranscriptions','medicaltranscriptions.zip',None)],'url':'https://www.kaggle.com/datasets/tboyle10/medicaltranscriptions','license':'以提供方声明与原站条款为准'},
    ]

def collect(spec):
    started=time.time();folder=BASE/'raw'/spec['id'];folder.mkdir(parents=True,exist_ok=True)
    out={**spec,'access':'anonymous_direct_download','downloaded_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'files':[],'errors':[]}
    try:
        if 'local' in spec:
            for src,name in spec['local']:
                p=Path(src);dest=folder/name
                url=LOCAL_URLS.get(spec['id'],{}).get(name,spec['url'])
                if not dest.exists():
                    if p.exists():shutil.copyfile(p,dest)
                    else:
                        out['files'].append(download(url,dest));continue
                out['files'].append({'path':str(dest),'bytes':dest.stat().st_size,'sha256':sha256(dest),'url':url,'reused_local':True})
        elif 'hf' in spec:
            meta=requests.get('https://huggingface.co/api/datasets/'+spec['hf']+'?blobs=true',headers=UA,timeout=30);meta.raise_for_status();m=meta.json()
            if m.get('gated'): raise ValueError('gated dataset excluded')
            out['revision']=m['sha'];out['license']=m.get('cardData',{}).get('license','未声明');out['url']='https://huggingface.co/datasets/'+spec['hf']
            write_json(folder/'upstream_metadata.json',m)
            for item in m.get('siblings',[]):
                name=item['rfilename']
                if 'select' in spec:
                    if name not in spec['select']:continue
                elif not name.endswith(('.jsonl','.csv','.parquet','.zip','.json','.md','.txt')) or name.startswith('assets/'):continue
                u=f'https://huggingface.co/datasets/{spec["hf"]}/resolve/{m["sha"]}/'+quote(name,safe='/')+'?download=true'
                try:
                    file=download(u,folder/name,item.get('size'))
                    if item.get('lfs',{}).get('sha256') and item['lfs']['sha256']!=file['sha256']:raise ValueError('Upstream LFS SHA-256 mismatch')
                    out['files'].append(file)
                except Exception as e:out['errors'].append(name+': '+str(e))
        elif 'github' in spec:
            out['url']='https://github.com/'+spec['github']
            u=f'https://codeload.github.com/{spec["github"]}/zip/refs/heads/{spec["branch"]}'
            out['files'].append(download(u,folder/'repository.zip'))
            if spec['id']=='webmedqa':out['files'].append(download('https://media.githubusercontent.com/media/hejunqing/webMedQA/master/train.zip',folder/'train.zip'))
        elif 'drive_folder' in spec or 'drive_file' in spec:
            import gdown
            if 'drive_folder' in spec:
                gdown.download_folder(spec['drive_folder'],output=str(folder)+'/',quiet=True,use_cookies=False)
                files=[p for p in folder.rglob('*') if p.is_file() and p.name!='source_manifest.json'];url=spec['drive_folder']
            else:
                p=folder/spec['filename'];url='https://drive.google.com/file/d/'+spec['drive_file']+'/view'
                if not p.exists():gdown.download(id=spec['drive_file'],output=str(p),quiet=True,use_cookies=False)
                files=[p]
            for p in files:out['files'].append({'path':str(p),'bytes':p.stat().st_size,'sha256':sha256(p),'url':url})
        else:
            for u,name,size in spec['direct']:
                # Zenodo's displayed size is rounded; validate HTTP length + hash instead.
                out['files'].append(download(u,folder/name,None))
        out['status']='downloaded' if out['files'] and not out['errors'] else ('partial' if out['files'] else 'failed')
    except Exception as e:out['status']='failed';out['errors'].append(type(e).__name__+': '+str(e))
    out['seconds']=round(time.time()-started,1);write_json(folder/'source_manifest.json',out)
    print(json.dumps({'source':spec['id'],'status':out['status'],'files':len(out['files']),'bytes':sum(f['bytes'] for f in out['files']),'errors':out['errors']},ensure_ascii=False),flush=True)
    return out

def main():
    global BASE
    ap=argparse.ArgumentParser();ap.add_argument('--base',default=str(BASE));ap.add_argument('--only',nargs='*');ap.add_argument('--workers',type=int,default=4);args=ap.parse_args();BASE=Path(args.base)
    if BASE.drive.upper()!='E:': raise ValueError('User requires dataset storage on E:')
    specs=source_specs();specs=[s for s in specs if not args.only or s['id'] in args.only]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        list(ex.map(collect,specs))
    manifests=[json.loads(p.read_text(encoding='utf-8')) for p in sorted((BASE/'raw').glob('*/source_manifest.json'))]
    write_json(BASE/'source_catalog.json',manifests)

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');main()
