"""Retry visibly failed local translations; preserve original evidence verbatim."""
import collections,json,os,re,sqlite3,sys,time
from pathlib import Path
from translate_referral_dataset import BASE,MODEL,key,qa

def main():
    import ctranslate2,sentencepiece
    handles=[]
    for p in [Path(sys.prefix)/'Lib/site-packages/nvidia/cublas/bin',Path.home()/'miniconda3/Lib/site-packages/torch/lib']:
        if (p/'cublas64_12.dll').exists():os.environ['PATH']=str(p)+os.pathsep+os.environ['PATH'];handles.append(os.add_dll_directory(str(p)))
    sp=sentencepiece.SentencePieceProcessor(model_file=str(BASE/'translation/translate-en_zh-1_9/sentencepiece.model'))
    t=ctranslate2.Translator(str(BASE/'translation/translate-en_zh-1_9/model'),device='cuda',compute_type='float16')
    wanted=set()
    for p in (BASE/'staging').glob('*.jsonl'):
        for line in p.open(encoding='utf-8'):
            r=json.loads(line)
            if r['original_language']=='en' and not r.get('text_zh'):wanted.add(key(r['text_original']))
    db=sqlite3.connect(BASE/'translation/cache.sqlite');severe={'未检出中文','疑似重复生成','触及译文长度限制','译文过短'}
    items=[(h,s,zh,json.loads(flags)) for h,s,zh,flags in db.execute('select hash,original,zh,flags from translations') if h in wanted and severe.intersection(json.loads(flags))]
    print('retry_count',len(items),flush=True);log=BASE/'translation/repair_log.jsonl'
    with log.open('a',encoding='utf-8') as f:
        for start in range(0,len(items),128):
            batch=items[start:start+128];chunks=[];owners=[]
            for i,(_,s,_,_) in enumerate(batch):
                clean=re.sub(r'\\+n',' ',s);clean=clean.lstrip(' .,:;()\\\n\r\t')
                clean=re.sub(r'\b[A-Z]{5,}\b',lambda m:m.group().lower(),clean)
                ts=sp.encode(clean,out_type=str)
                for j in range(0,len(ts),100):chunks.append(ts[j:j+100]);owners.append(i)
            rs=t.translate_batch(chunks,beam_size=4,repetition_penalty=1.15,no_repeat_ngram_size=3,max_batch_size=64,max_input_length=0,max_decoding_length=300)
            parts=collections.defaultdict(list)
            for i,r in zip(owners,rs):parts[i].append(sp.decode(r.hypotheses[0]).replace('▁',' ').strip())
            for i,(h,s,previous,oldflags) in enumerate(batch):
                zh=' '.join(parts[i]);flags=qa(s,zh)+['异常译文已用分块与防重复参数重译（beam=4）']
                f.write(json.dumps({'hash':h,'previous':previous,'previous_flags':oldflags,'revised':zh,'flags':flags},ensure_ascii=False)+'\n')
                db.execute('update translations set zh=?,flags=? where hash=?',(zh,json.dumps(flags,ensure_ascii=False),h))
            db.commit();f.flush()
    db.close();print('translation_repair_complete',flush=True)

if __name__=='__main__':sys.stdout.reconfigure(encoding='utf-8');main()
