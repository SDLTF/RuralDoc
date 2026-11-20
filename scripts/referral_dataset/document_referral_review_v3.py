"""Write the release guide and checksum manifest for applied user decisions."""
from pathlib import Path
import argparse,collections,json,shutil,subprocess,sys
from apply_referral_review_v3 import sha,dump

def document(out):
    r=json.loads((out/'review_application_report.json').read_text(encoding='utf-8'))
    v=json.loads((out/'validation_report.json').read_text(encoding='utf-8'))
    require=lambda condition: condition or (_ for _ in ()).throw(AssertionError())
    require(v['status']=='passed')
    shutil.copy2(Path(__file__),out/Path(__file__).name)
    shutil.copy2(Path(__file__).with_name('test_apply_referral_review_v3.py'),out/'test_apply_referral_review_v3.py')
    tests=subprocess.run([sys.executable,'-m','unittest','-v','test_apply_referral_review_v3.py'],cwd=out,capture_output=True)
    require(tests.returncode==0)
    dump(out/'import_rule_test_report.json',{'status':'passed','test_methods':9,'exit_code':tests.returncode})
    rows=collections.defaultdict(collections.Counter);names={}
    for x in r['by_review_group']:rows[x['group_id']][x['action']]=x['count'];names[x['group_id']]=x['group_name']
    table='| 审核分组 | 转院 | 一般转诊 | 剔除 |\n|---|---:|---:|---:|\n'
    for key,ct in sorted(rows.items()):table+=f"| {names[key]} | {ct['transfer']:,} | {ct['referral']:,} | {ct['exclude']:,} |\n"
    text=f'''# 用户复核应用结果 · v0.3.0

本版将用户提交的 `转诊候选处理意见_2026-11-20.json` 应用于 v0.2.0 的 6,902 条语义复核候选。
导出时间（北京时间）：{r['review_exported_at_beijing']}。

## 本轮意见

| 处理 | 记录数 |
|---|---:|
| 保留为转院 | 1,520 |
| 保留为一般转诊 | 1 |
| 剔除 | 5,381 |
| 未处理／暂缓 | 0 |
| 合计 | 6,902 |

剔除的 5,381 条中，390 条来自此前“剔除问句”的用户指令，4,991 条来自本次组默认或单条意见。6,512 条页面可见记录均已有处理意见，其中 66 条采用单条设置，6,446 条沿用分组默认。用户是按分组及单条例外确认语料用途；这不新增临床专家逐条核验的声明。

{table}

表格覆盖原 6,902 条，因此含 390 条在页面主视图隐藏的问句；分组名称取用户提交文件，旧组编号保留。

## 合并后的数据

| 分区 | v0.2.0 | 本轮变化 | v0.3.0 |
|---|---:|---:|---:|
| 转院 | 55,342 | +1,520 | **56,862** |
| 一般转诊 | 44,442 | +1 | **44,443** |
| 两类主集合计 | 99,784 | +1,521 | **101,305** |
| 语义复核待处理 | 6,902 | −6,902 | 0 |
| 剔除归档 | 0 | +5,381 | 5,381 |
| 原去向待核实、按要求搁置 | 30,141 | 0 | 30,141 |

主集、剔除归档、搁置归档共 136,827 条，记录编号没有丢失或增加。数量单位是证据条目，不是独立患者数。原数据集 v0.1.0、v0.2.0 均保留。

## 文件

- **`referral_active_zh.jsonl.gz`**：后续使用的两类主集，101,305 条。
- `hospital_transfer_zh.jsonl.gz`：转院 56,862 条。
- `general_referral_zh.jsonl.gz`：一般转诊 44,443 条。
- `reviewed_retained_zh.jsonl.gz`：本次新增保留的 1,521 条，便于单独研究复核带来的变化。
- `excluded_by_user_review_zh.jsonl.gz`：剔除的 5,381 条，仅作追溯归档。
- `held_out_destination_unverified_zh.jsonl.gz`：搁置的 30,141 条。
- `referral_zh_all.jsonl.gz`、`referral_zh.sqlite`：完整档案，含保留、剔除、搁置；使用时应按状态筛选。
- `用户提交处理意见.json`：提交文件的逐字节副本；`审核页数据快照.json` 保留本轮分组及记录范围。
- `review_import_validation.json`、`review_application_report.json`：导入校验、意见来源、分组统计及合并统计。
- `validation_report.json`：全量工程校验；`source_catalog.json`：沿用的数据来源和许可。

## 标签与使用方式

对于本版处理的记录，JSON 新增 `classification_v3`：`main_class` 是当前主类，`dataset_status` 为“保留”或“剔除”，`decision_basis` 区分沿用自动分类、用户按组复核、用户单条复核及用户问句剔除规则。复核记录同时保存意见文件哈希、导出时间、组编号和备注。

原搁置记录不增加 JSON 字段，存储内容与 v0.2.0 逐字一致；SQLite 的 `dataset_status='搁置'` 标识它们。其他原字段也全部保持原值，包括原文、译文、`source_kind`、`event_status`、`clinical_review_status`、`referral_scope`、`classification_v2` 和原训练/验证/测试分组。

新类别查询以 SQLite 的 `referral_class` 和 `dataset_status` 为准，或读取 JSON 的 `classification_v3`。旧 `classification_v2` 与 `referral_scope` 留作历史，不用于本版汇总。

```sql
-- 当前主集数量
SELECT referral_class, COUNT(*) FROM records
WHERE dataset_status='保留' GROUP BY referral_class;

-- 只取本轮用户复核后保留的记录
SELECT record_id, referral_class, decision_basis, text_zh, text_original
FROM records WHERE dataset_status='保留'
AND decision_basis IN ('用户按组复核','用户单条复核');

-- 后续拟合时可进一步限定临床来源类别，但仍需任务级质量核验
SELECT record_id, referral_class, text_zh, text_original, event_status
FROM records WHERE dataset_status='保留'
AND source_kind IN ('published_case','consultation','structured_ehr');
```

## 验证与适用范围

已核对来源哈希、数据版本、全部 6,902 个唯一编号、每条记录的组归属及原执行状态；逐条导出意见与组默认、单条设置一致，所有统计可重新计算。已执行 9 项导入边界测试，并对全部 136,827 条记录逐条比较原有字段。所有分区互斥且覆盖完整，主集与 SQLite 数量一致，SQLite 完整性检查通过。

本次依据用户明确意见改类别及是否纳入，不重新解释医学内容，不改写病例，不重译英文，不扩展到其他病例。此前问句剔除仅覆盖本轮 6,902 条复核候选，沿用的主集没有在本轮重新筛问句。自动分类主集仍有 99,784 条；原有临床复核状态没有提升。来源许可证及真实/改写/合成等材料属性沿用原版。

输入意见 SHA256：`{r['decision_artifact_sha256']}`。

## 复现

```powershell
python E:/RuralDocData/referral_dataset/tools/apply_referral_review_v3.py build --input E:/RuralDocData/referral_dataset/release/v0.3.0/用户提交处理意见.json --review-metadata E:/RuralDocData/referral_dataset/release/v0.3.0/审核页数据快照.json --output E:/RuralDocData/referral_dataset/release/v0.3.0-reproduced
python E:/RuralDocData/referral_dataset/tools/apply_referral_review_v3.py verify --output E:/RuralDocData/referral_dataset/release/v0.3.0-reproduced
```

使用 Python 标准库；输出目录必须不存在。数据处理全程在本地完成，文件继续存放在 E 盘。
'''
    (out/'用户复核应用说明.md').write_text(text,encoding='utf-8')
    dump(out/'classification_schema.json',{'version':'0.3.0','parent_version':'0.2.0','new_json_object':'classification_v3 (absent for held-out originals)',
        'current_sql_columns':['referral_class','dataset_status','decision_basis'],'main_class':['转院','一般转诊',None],
        'dataset_status':['保留','剔除','搁置'],'unchanged':'all original v0.2.0 fields','clinical_review_status':'unchanged'})
    import sqlite3
    con=sqlite3.connect((out/'referral_zh.sqlite').as_uri()+'?mode=ro',uri=True)
    require(dict(con.execute("SELECT referral_class,COUNT(*) FROM records WHERE dataset_status='保留' GROUP BY referral_class"))=={'转院':56862,'一般转诊':44443})
    require(con.execute("SELECT COUNT(*) FROM records WHERE dataset_status='保留' AND decision_basis IN ('用户按组复核','用户单条复核')").fetchone()[0]==1521)
    con.execute("SELECT record_id FROM records WHERE dataset_status='保留' AND source_kind IN ('published_case','consultation','structured_ehr') LIMIT 10").fetchall();con.close()
    dump(out/'documentation_validation.json',{'status':'passed','sql_examples_checked':3,'utf8_valid':True})
    dump(out/'checksums.json',{'algorithm':'sha256','files':{p.name:{'sha256':sha(p),'bytes':p.stat().st_size} for p in sorted(out.iterdir()) if p.is_file() and p.name!='checksums.json'}})
    print(json.dumps({'document':str(out/'用户复核应用说明.md'),'status':'passed'},ensure_ascii=False))

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True)
    document(p.parse_args().output.resolve())
