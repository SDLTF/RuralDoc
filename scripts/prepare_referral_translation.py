"""Fetch the pinned local English->Chinese model into E:, without API calls."""
import json,sys,zipfile
from pathlib import Path
from collect_referral_sources import download,sha256

BASE=Path('E:/RuralDocData/referral_dataset/translation')
URL='https://huggingface.co/TiberiuCristianLeon/Argostranslate/resolve/87d203bb2f327468181aded3cfe89b2c57c5df70/translate-en_zh-1_9.argosmodel'
SHA='433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab'

def main():
    BASE.mkdir(parents=True,exist_ok=True);p=BASE/'translate-en_zh-1_9.argosmodel';info=download(URL,p,70743021)
    if sha256(p)!=SHA:raise ValueError('Translation model SHA-256 does not match pinned package')
    with zipfile.ZipFile(p) as z:
        for n in z.namelist():
            target=(BASE/n).resolve()
            try:target.relative_to(BASE.resolve())
            except ValueError:raise ValueError('Unsafe archive path')
        z.extractall(BASE)
    info['official_index']='https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json'
    info['mirror_note']='官方包入口返回 403，使用公开镜像的固定提交并校验包哈希。'
    (BASE/'model_source.json').write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Local translation model ready:',str(BASE))

if __name__=='__main__':sys.stdout.reconfigure(encoding='utf-8');main()
