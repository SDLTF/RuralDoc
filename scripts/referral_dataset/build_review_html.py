from pathlib import Path
import hashlib,json,sys

BASE=Path('E:/RuralDocData/referral_dataset')
OUT=BASE/'review/2026-11-20'
data=json.loads((OUT/'review_data.json').read_text(encoding='utf-8'))
payload=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c').replace('\u2028','\\u2028').replace('\u2029','\\u2029')
template=(BASE/'tools/referral_review_template.html').read_text(encoding='utf-8')
assert template.count('__REVIEW_DATA__')==1
target=OUT/'转诊候选人工复核.html'
target.write_text(template.replace('__REVIEW_DATA__',payload),encoding='utf-8')
assert len(data['records'])==sum(g['count'] for g in data['groups'])==data['total']
assert len({r['record_id'] for r in data['records']})==data['total']
assert data['total']+len(data.get('excluded_records',[]))==6902
source=BASE/'release/v0.2.0/reclassification_review_zh.jsonl.gz'
assert hashlib.sha256(source.read_bytes()).hexdigest()==data['source_sha256']
(OUT/'使用说明.md').write_text(f'''# 转诊候选人工复核

直接双击 `转诊候选人工复核.html`，使用 Chrome 或 Edge 打开，无需联网或启动服务。

1. 选择左侧分组，浏览不同的原文。
2. 在“全组默认”中选择转院、一般转诊、剔除或暂缓，点击应用。该操作覆盖当前组的所有记录，不受搜索筛选影响。
3. 有例外时点击单条意见。单条意见优先于全组默认；更改全组默认不会覆盖例外。可以恢复全组默认或撤销上一步。
4. 点击“导出处理结果”保存 JSON。下次用“导入进度”恢复；自动保存只适用于当前浏览器和文件位置。

原数据集保持不变。导出的文件记录处理意见，后续可据此生成下一版数据集；当前页面不会自动回写冻结版本。9 类为自动审核分组，均未经逐条人工确认。源文本、机器译文、来源性质和旧执行状态保留。

只处理本轮 6,902 条语义复核候选。已按要求剔除 {len(data.get('excluded_records',[])):,} 条含问句记录，当前主视图剩 {data['total']:,} 条。识别同时覆盖问号和无问号的直接询问；含问答混合的记录按整条剔除，本轮不拆句。纯粹的间接疑问表述，如“明确是否患病”，保留在陈述内容中。

剔除记录及命中依据另存“问句剔除清单.jsonl”，页面导出的处理意见也固定包含这些记录的剔除决定。导入旧进度不会把问句恢复到主视图；保留其他记录的单条例外与备注。同一浏览器、同一路径打开时会尝试恢复旧版进度。

原去向待核实 30,141 条和已归类主集没有在本轮修改。“不同文本优先浏览”只调整浏览顺序，不合并记录。“同文条数”按剩余记录的标准化原文计数，跨来源重复仍保留各自编号。剔除前版本保存在 history/before_question_exclusion，冻结 v0.2.0 不变。
''',encoding='utf-8')
print(json.dumps({'html':str(target),'bytes':target.stat().st_size,'records':len(data['records']),'groups':len(data['groups'])},ensure_ascii=False))
