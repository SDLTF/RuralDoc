"""Translate mined evidence locally, with resumable SQLite cache on E:."""
from __future__ import annotations
import argparse,collections,hashlib,json,os,re,sqlite3,sys,time
from pathlib import Path

BASE=Path('E:/RuralDocData/referral_dataset')
MODEL='argos-en_zh-1_9:433e7c4f034d87fb:beam2'

def key(s):return hashlib.sha256(s.encode('utf-8')).hexdigest()

def qa(original,translated):
    flags=[]
    if not re.search(r'[\u3400-\u9fff]',translated):flags.append('未检出中文')
    # Numeral differences are a review flag, not an automatic assertion of mistranslation.
    a=collections.Counter(re.findall(r'\d+(?:\.\d+)?',original));b=collections.Counter(re.findall(r'\d+(?:\.\d+)?',translated))
    if a!=b:flags.append('数字表达需核对')
    if re.search(r'\b(?:not|never|no|without|refused|declined|unable|cannot)\b',original,re.I) and not re.search(r'不|无|未|没|拒|否|无法',translated):flags.append('否定表达需核对')
    if re.search(r'(.{4,30})\1\1',translated):flags.append('疑似重复生成')
    if len(translated)<max(2,len(original)*0.12):flags.append('译文过短')
    return flags

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--base',default=str(BASE));ap.add_argument('--device',default='auto',choices=['auto','cuda','cpu']);a=ap.parse_args();base=Path(a.base)
    if base.drive.upper()!='E:':raise ValueError('Data must stay on E:')
    handles=[]
    # Optional DLL discovery; no account credentials or remote translation calls.
    candidates=[Path(sys.prefix)/'Lib/site-packages/nvidia/cublas/bin',Path.home()/'miniconda3/Lib/site-packages/torch/lib']
    for p in candidates:
        if (p/'cublas64_12.dll').exists():
            os.environ['PATH']=str(p)+os.pathsep+os.environ['PATH'];handles.append(os.add_dll_directory(str(p)))
    import ctranslate2,sentencepiece
    md=base/'translation/translate-en_zh-1_9';sp=sentencepiece.SentencePieceProcessor(model_file=str(md/'sentencepiece.model'))
    device='cuda' if a.device=='auto' and ctranslate2.get_cuda_device_count()>0 else ('cpu' if a.device=='auto' else a.device)
    try:
        t=ctranslate2.Translator(str(md/'model'),device=device,compute_type='float16' if device=='cuda' else 'int8',inter_threads=2,intra_threads=4)
        t.translate_batch([sp.encode('Hello.',out_type=str)],beam_size=1)
    except RuntimeError:
        if a.device!='auto':raise
        device='cpu';t=ctranslate2.Translator(str(md/'model'),device='cpu',compute_type='int8',inter_threads=4,intra_threads=4)
    db=sqlite3.connect(base/'translation/cache.sqlite');db.execute('CREATE TABLE IF NOT EXISTS translations(hash TEXT PRIMARY KEY,original TEXT,zh TEXT,flags TEXT,model TEXT)')
    done={x[0] for x in db.execute('SELECT hash FROM translations WHERE model=?',(MODEL,))};pending={}
    for p in sorted((base/'staging').glob('*.jsonl')):
        stat=p.with_suffix('.stats.json')
        if not stat.exists() or json.loads(stat.read_text(encoding='utf-8'))['status']!='complete':continue
        for line in p.open(encoding='utf-8'):
            r=json.loads(line)
            if r['original_language']=='en' and not r.get('text_zh'):
                s=r['text_original'];k=key(s)
                if k not in done:pending[k]=s
    print(json.dumps({'translation_device':device,'pending_unique_texts':len(pending),'cached':len(done)}),flush=True)
    start=time.time();items=list(pending.items());total=len(items)
    for offset in range(0,total,512):
        batch=items[offset:offset+512];chunks=[];owners=[]
        for j,(_,s) in enumerate(batch):
            tokens=sp.encode(s,out_type=str)
            # No silent CT2 default input truncation. A long evidence window is translated in chunks.
            for n in range(0,len(tokens),220):chunks.append(tokens[n:n+220]);owners.append(j)
        outputs=t.translate_batch(chunks,beam_size=2,max_batch_size=128,batch_type='examples',max_input_length=0,max_decoding_length=512)
        parts=collections.defaultdict(list);limit_flags=set()
        for j,res in zip(owners,outputs):
            parts[j].append(sp.decode(res.hypotheses[0]).replace('▁',' ').strip())
            if len(res.hypotheses[0])>=510:limit_flags.add(j)
        for j,(k,s) in enumerate(batch):
            zh=' '.join(parts[j]);flags=qa(s,zh)
            if j in limit_flags:flags.append('触及译文长度限制')
            db.execute('INSERT OR REPLACE INTO translations VALUES(?,?,?,?,?)',(k,s,zh,json.dumps(flags,ensure_ascii=False),MODEL))
        db.commit()
        completed=min(offset+512,total)
        progress={'completed':completed,'total':total,'seconds':round(time.time()-start,1),'device':device,'model':MODEL}
        (base/'translation/progress.json').write_text(json.dumps(progress,ensure_ascii=False,indent=2),encoding='utf-8')
        if offset%4096==0 or completed==total:print(json.dumps(progress),flush=True)
    db.close()

if __name__=='__main__':sys.stdout.reconfigure(encoding='utf-8');main()
