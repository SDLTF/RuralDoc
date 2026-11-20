"""Validate partition completeness, source immutability and exact evidence spans."""
import argparse
import collections
import gzip
import json
import sqlite3
import sys
from pathlib import Path
from reclassify_referrals_v2 import sha, dump, HELD, ACTIVE, REVIEW, FILES

def validate(parent, output):
    report = json.loads((output / 'reclassification_report.json').read_text(encoding='utf-8'))
    source = sqlite3.connect((parent / 'referral_zh.sqlite').as_uri()+'?mode=ro',uri=True)
    target = sqlite3.connect((output / 'referral_zh.sqlite').as_uri()+'?mode=ro',uri=True)
    assert target.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    seen = {}; original_count = 0; span_count = 0; held = 0
    sq = source.execute('SELECT record_id,json FROM records ORDER BY record_id')
    tq = target.execute('SELECT record_id,referral_class,reclassification_status,json FROM records ORDER BY record_id')
    for sr, tr in zip(sq, tq, strict=True):
        sid, old_raw = sr; tid, main, status, new_raw = tr
        assert sid == tid
        before = json.loads(old_raw); after = json.loads(new_raw)
        if status == HELD:
            assert before['referral_scope'] == '去向待核实'
            assert old_raw == new_raw
            assert main is None
            held += 1
        else:
            cl = after.pop('classification_v2')
            assert cl['main_class'] == main and cl['status'] == status
            assert before['referral_scope'] != '去向待核实'
            assert before == after, 'Original content changed: '+sid
            assert status in (ACTIVE, REVIEW)
            assert (main in ('转院','一般转诊')) == (status == ACTIVE)
            for e in cl['evidence']:
                a,b = e['span']; assert 0 <= a < b <= len(before['text_original'])
                assert before['text_original'][a:b] == e['text'], ('Evidence mismatch',sid,e)
                span_count += 1
        seen[sid] = main if status == ACTIVE else status
        original_count += 1
    source.close(); target.close()
    assert held == report['counts'][HELD] == 30141
    assert original_count == report['input_records'] == 136827
    assert sha(parent / 'referral_zh.sqlite') == report['parent_sha256_before'] == report['parent_sha256_after']
    partition_seen = set(); file_counts = {}; all_seen = set()
    for key, name in FILES.items():
        count = 0
        with gzip.open(output / name,'rt',encoding='utf-8') as f:
            for line in f:
                r = json.loads(line); rid = r['record_id']
                assert rid in seen
                if key == 'all':
                    assert rid not in all_seen; all_seen.add(rid)
                else:
                    assert seen[rid] == key
                    assert rid not in partition_seen; partition_seen.add(rid)
                count += 1
        file_counts[name] = count
        assert count == (original_count if key == 'all' else report['counts'].get(key,0))
    assert all_seen == partition_seen == set(seen)
    assert sum(row['count'] for row in report['transitions']) == original_count
    result = {'status':'passed','records_checked':original_count,'held_original_json_unchanged':held,
              'source_fields_unchanged':True,'event_status_unchanged':True,'source_kinds_and_splits_unchanged':True,
              'source_hash_unchanged':True,'evidence_spans_checked':span_count,
              'sqlite_integrity':'ok','partition_ids_disjoint_and_complete':True,'file_counts':file_counts,
              'scope':'工程一致性验证；非临床准确率验证'}
    dump(output / 'validation_report.json',result)
    print(json.dumps(result,ensure_ascii=False),flush=True)
    return result

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    p=argparse.ArgumentParser();p.add_argument('--parent',type=Path,default=Path('E:/RuralDocData/referral_dataset/release/v0.1.0'))
    p.add_argument('--output',type=Path,required=True);a=p.parse_args();validate(a.parent.resolve(),a.output.resolve())
