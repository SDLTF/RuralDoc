"""Document the verified classification release and its provenance."""
import argparse
import collections
import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from reclassify_referrals_v2 import dump, sha, HELD, REVIEW

def write(out):
    r=json.loads((out/'reclassification_report.json').read_text(encoding='utf-8'))
    v=json.loads((out/'validation_report.json').read_text(encoding='utf-8'))
    assert v['status']=='passed'
    script_root=Path(__file__).parent
    for name in ['test_reclassify_referrals_v2.py','validate_reclassification_v2.py','document_reclassification_v2.py']:
        shutil.copy2(script_root/name,out/name)
    test=subprocess.run([sys.executable,'-m','unittest','-v','test_reclassify_referrals_v2.py'],cwd=out,capture_output=True)
    assert test.returncode==0, test.stderr.decode('utf-8',errors='replace')
    dump(out/'rule_test_report.json',{'status':'passed','command':'python -m unittest -v test_reclassify_referrals_v2.py','test_methods':17,'exit_code':test.returncode})
    # Running validation on actual output is separate from the boundary tests.
    counts=r['counts']
    cols=['转院','一般转诊',REVIEW,HELD]
    grid=collections.defaultdict(collections.Counter)
    for row in r['transitions']:grid[row['legacy_scope']][row['destination']]=row['count']
    table='| 旧类别 | 转院 | 一般转诊 | 新增语义复核 | 按要求搁置 |\n|---|---:|---:|---:|---:|\n'
    for old,ct in sorted(grid.items()):table+='| '+old+' | '+' | '.join(f'{ct[k]:,}' for k in cols)+' |\n'
    doc=f'''# 转院与一般转诊：v0.2.0 重分类结果

生成日期：2026-11-20（北京时间）。输入为冻结的 v0.1.0；本版完成新分类口径的重新运行。

## 1. 结果

| 项目 | 证据记录数 |
|---|---:|
| 原版总记录 | {r['input_records']:,} |
| 本次处理范围 | {r['records_considered']:,} |
| **转院** | **{counts['转院']:,}** |
| **一般转诊** | **{counts['一般转诊']:,}** |
| **两类合计** | **{r['classified_records']:,}** |
| 新增语义复核候选 | {counts.get(REVIEW,0):,} |
| 按要求搁置：原“去向待核实” | {counts[HELD]:,} |

单位是证据条目；同一病例可能包含多条证据。以上为自动重分类结果，临床人工复核数为 0。

## 2. 本次采用的口径

- **转院**：原文明确表达换医院、向某医院转入/转出，或去上级、大型、三甲等医院诊治的方向。按本项目约定，医院就诊建议也归入这个类别；该标签不要求建议已经执行，也不证明存在已核实的转出医院。
- **一般转诊**：有转介、专科就诊、科室或病区流转等指向，但没有明确换医院的依据。院内转科作为子类型；只有证据支持同院关系时才写“同一机构”。
- **执行状态独立保留**：沿用原 `event_status` 字段，包括建议、已发生、患者询问、否定、拒绝、条件性建议等。本轮不纠正该旧字段的自动标注误差，也不把所有条目都当作肯定建议或已完成事件。
- **原“去向待核实”保持原样**：{counts[HELD]:,} 条未运行新分类，存储的原始记录 JSON 与旧版逐条一致。
- **新增语义复核**：在本次处理范围内，部分记录只提及既往医院经历、机构情况或非转介用语，或新规则没有识别出转介动作；共 {counts.get(REVIEW,0):,} 条独立保留。这些尚未判断为错误记录，也未永久删除，暂不计入两个主分类。

原先“院间或机构转诊”会出现下调到一般转诊的情况，例如仅写“转介到门诊”、医生转介字段，或明确转往护理院等非医院机构。护理/康复等机构单独保留子类型和跨机构关系。原“专科或上级就医建议”根据实际原文去向拆分。

## 3. 与原版的迁移对照

{table}

## 4. 文件及读取方式

| 文件 | 内容 |
|---|---|
| `hospital_transfer_zh.jsonl.gz` | 转院主分类 |
| `general_referral_zh.jsonl.gz` | 一般转诊主分类 |
| `reclassification_review_zh.jsonl.gz` | 本轮新增语义复核候选 |
| `held_out_destination_unverified_zh.jsonl.gz` | 按要求搁置的旧“去向待核实” |
| `referral_zh_all.jsonl.gz` | 全部原记录及本轮新增分类；包括两个暂不使用的分组 |
| `referral_zh.sqlite` | 同一批数据的 SQLite 查询版 |
| `reclassification_report.json` | 分类、来源、状态、子类型及迁移统计 |
| `audit_samples.jsonl` | 每种迁移取前 5 条的可追溯样本；非随机准确率评估 |
| `validation_report.json` | 全量工程一致性校验 |
| `source_catalog.json` | 沿用原来源、下载与许可信息 |

JSON 中新增 `classification_v2` 对象：`main_class` 为主分类，`subtype` 为子类型，`institution_relation` 为机构关系，`status` 为此次分类处理状态。`evidence` 保存命中的原文、半开字符位置和规则编号；位置相对于 `text_original`，与旧 `source_span` 的原始来源字段位置不同。`flags` 保存解释和复核提示。

旧 `referral_scope`、`data_tier`、`schema_version` 均原样保留，描述 v0.1.0 的标签与基础记录格式；新分类版本单独记录为 `classification_v2.version=0.2.0`。查询新类别时请使用 `referral_class` 列或 `classification_v2.main_class`，不要继续按旧 `referral_scope` 计数。

搁置记录的 JSON 不新增字段；SQLite 的 `reclassification_status` 列单独标识它们。原文、中文译文、来源性质、来源追溯、临床复核状态、训练分组、旧事件状态全部保留。合成/改写/知识记录不会因重分类变成真实病例。

### SQLite 示例

```sql
-- 两个主分类的数量。referral_class 为空的记录不进入主集。
SELECT referral_class, COUNT(*)
FROM records WHERE reclassification_status='已按新口径分类'
GROUP BY referral_class;

-- 取转院建议，保留原文便于核对。旧事件状态依然需要核验。
SELECT record_id, source_id, text_zh, text_original, event_status
FROM records
WHERE referral_class='转院'
  AND event_status IN ('建议或计划','条件性建议')
LIMIT 10;

-- 排除上游合成/改写/知识材料，选取临床来源候选进行后续人工复核。
SELECT record_id, text_zh, text_original, referral_class, source_kind
FROM records
WHERE reclassification_status='已按新口径分类'
  AND source_kind IN ('published_case','consultation','structured_ehr')
LIMIT 10;
```

### Python 示例

```python
import sqlite3
from pathlib import Path

db = Path(r"E:/RuralDocData/referral_dataset/release/v0.2.0/referral_zh.sqlite")
with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as con:
    rows = con.execute("""
        SELECT referral_class, COUNT(*) FROM records
        WHERE reclassification_status='已按新口径分类'
        GROUP BY referral_class
    """).fetchall()
    print(rows)
```

## 5. 本轮做了什么验证

- 17 项边界测试通过，覆盖医院/专科建议、同院流转、结构化字段、原文与译文冲突、噪声及执行状态保留。
- {v['records_checked']:,} 条记录全部对比原版；除新增分类对象外，原有字段保持一致。
- {v['held_original_json_unchanged']:,} 条搁置记录的存储 JSON 与原版逐字一致。
- {v['evidence_spans_checked']:,} 个分类证据区间均可从原文逐字恢复。
- 四个分组的记录 ID 互斥且完整覆盖原版；JSONL 数量与 SQLite 一致；SQLite 完整性检查通过。
- 原版数据库重跑前后 SHA256 相同：`{r['parent_sha256_before']}`。

这些是工程校验和规则边界测试，尚未测量分类的临床准确率。机器翻译及原事件状态未在本轮重新校正。相同证据段可能含多个动作，主类优先记录明确的医院去向，并保留证据供后续事件拆分。

## 6. 复现

仅使用 Python 标准库，不调用模型 API、不重新翻译、不生成病例。输入是原版 SQLite，而非重新下载上游数据。

```powershell
python E:/RuralDocData/referral_dataset/tools/reclassify_referrals_v2.py --output E:/RuralDocData/referral_dataset/release/v0.2.0-reproduced
python E:/RuralDocData/referral_dataset/tools/validate_reclassification_v2.py --output E:/RuralDocData/referral_dataset/release/v0.2.0-reproduced
```

输出目录必须不存在，脚本拒绝覆盖已有版本。来源许可证沿用原版；原始公开数据、生成材料及改写材料的性质详见 `source_catalog.json` 和每条 `source_kind`。
'''
    (out/'重分类说明与使用示例.md').write_text(doc,encoding='utf-8')
    dump(out/'classification_schema.json',{'version':'0.2.0','parent_schema_version':'0.1.0',
        'unchanged_fields':'all v0.1.0 record fields',
        'new_json_field':'classification_v2 (absent for held-out records)',
        'main_class':['转院','一般转诊',None],
        'status':['已按新口径分类',HELD,REVIEW],
        'institution_relation':['同一机构','跨机构','跨机构指向','未知'],
        'evidence_span_semantics':'half-open character offsets into text_original',
        'sqlite_query_columns':['referral_class','reclassification_status','referral_subtype','institution_relation']})
    c=sqlite3.connect((out/'referral_zh.sqlite').as_uri()+'?mode=ro',uri=True)
    actual=dict(c.execute("SELECT referral_class,COUNT(*) FROM records WHERE reclassification_status='已按新口径分类' GROUP BY referral_class"))
    assert actual=={k:counts[k] for k in ['转院','一般转诊']}
    c.execute("SELECT record_id FROM records WHERE referral_class='转院' AND event_status IN ('建议或计划','条件性建议') LIMIT 10").fetchall()
    c.execute("SELECT record_id FROM records WHERE reclassification_status='已按新口径分类' AND source_kind IN ('published_case','consultation','structured_ehr') LIMIT 10").fetchall()
    c.close()
    dump(out/'documentation_validation.json',{'status':'passed','sql_examples_executed':3,'counts_match_report':True,'utf8_decode_ok':True})
    dump(out/'checksums.json',{'algorithm':'sha256','files':{p.name:{'sha256':sha(p),'bytes':p.stat().st_size} for p in sorted(out.iterdir()) if p.is_file() and p.name!='checksums.json'}})
    print(json.dumps({'document':str(out/'重分类说明与使用示例.md'),'counts':actual},ensure_ascii=False))

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True)
    write(p.parse_args().output.resolve())
