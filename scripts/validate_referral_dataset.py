"""Check source hashes, source-declared checksums and released record invariants."""
import argparse,collections,gzip,hashlib,json,sqlite3,sys,zipfile
from pathlib import Path

BASE=Path('E:/RuralDocData/referral_dataset')
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
    return h.hexdigest()

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--sources-only',action='store_true');a=ap.parse_args();result={'source_files':0,'source_sha256_failures':[],'upstream_lfs_checks':0,'upstream_physionet_checks':0,'zip_crc_checks':0}
    for mp in sorted((BASE/'raw').glob('*/source_manifest.json')):
        m=json.loads(mp.read_text(encoding='utf-8'));folder=mp.parent
        meta=json.loads((folder/'upstream_metadata.json').read_text(encoding='utf-8')) if (folder/'upstream_metadata.json').exists() else {}
        lfs={s['rfilename']:s.get('lfs',{}).get('sha256') for s in meta.get('siblings',[])}
        upstream={}
        sums=folder/'SHA256SUMS.txt'
        if sums.exists():
            for line in sums.read_text(encoding='utf-8').splitlines():
                pieces=line.split(maxsplit=1)
                if len(pieces)==2:upstream[pieces[1].strip().lstrip('*').removeprefix('./')]=pieces[0]
        for f in m.get('files',[]):
            p=Path(f['path']);actual=sha(p);result['source_files']+=1
            if actual!=f['sha256'] or p.stat().st_size!=f['bytes']:result['source_sha256_failures'].append(str(p))
            relative=p.relative_to(folder).as_posix()
            if lfs.get(relative):
                assert lfs[relative]==actual,('LFS',p);result['upstream_lfs_checks']+=1
            if relative in upstream:
                assert upstream[relative]==actual,('PhysioNet',p);result['upstream_physionet_checks']+=1
            if p.name=='complete_demo.zip':
                with zipfile.ZipFile(p) as z:assert z.testzip() is None
                result['zip_crc_checks']+=1
        print('verified',m['id'],flush=True)
    assert not result['source_sha256_failures']
    if not a.sources_only:
        release=BASE/'release/v0.1.0';ids=set();groups={};casegroups={};count=0;original_count=0;structured_count=0
        with gzip.open(release/'referral_zh_all.jsonl.gz','rt',encoding='utf-8') as f:
            for line in f:
                r=json.loads(line);count+=1;assert r['record_id'] not in ids;ids.add(r['record_id'])
                assert r['text_zh'] and r['text_original'] and r['provenance']
                assert groups.setdefault(r['case_group_id'],r['split'])==r['split']
                assert casegroups.setdefault(r['case_content_hash'],r['split'])==r['split']
                for p in r['provenance']:assert (BASE/p['source_manifest']).is_file()
                if r['source_kind']=='structured_ehr':
                    assert r['structured_original'] and r['source_span'] is None
                    assert r['travel_minutes'] is None and r['transport_mode'] is None;structured_count+=1
                original_count+=r['translation_status']=='原文中文'
        db=sqlite3.connect(release/'referral_zh.sqlite');assert db.execute('select count(*) from records').fetchone()[0]==count;assert db.execute('pragma integrity_check').fetchone()[0]=='ok';db.close()
        for name,h in json.loads((release/'checksums.json').read_text(encoding='utf-8')).items():assert sha(release/name)==h,name
        with zipfile.ZipFile(BASE/'release/RuralDoc_referral_zh_v0.1.0.zip') as z:assert z.testzip() is None
        result.update(released_records=count,record_ids_unique=True,case_group_split_conflicts=0,structured_records=structured_count,original_chinese_records=original_count,sqlite_integrity='ok',release_checksums_valid=True,delivery_zip_crc_valid=True)
    (BASE/'documentation/final_validation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False),flush=True)

if __name__=='__main__':sys.stdout.reconfigure(encoding='utf-8');main()
