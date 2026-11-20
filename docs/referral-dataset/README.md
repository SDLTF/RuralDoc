# 转诊证据数据集

当前冻结版本为 **dataset-v0.3.0**，与工作台的软件版本独立。

[下载私有 Release](https://github.com/SDLTF/RuralDoc/releases/tag/dataset-v0.3.0)（需要仓库权限）。本地数据统一保存在 `E:/RuralDocData/referral_dataset`。

| 分区 | 证据条目数 |
|---|---:|
| 转院 | 56,862 |
| 一般转诊 | 44,443 |
| 主集合计 | **101,305** |
| 剔除归档 | 5,381 |
| 去向待核实、暂时搁置 | 30,141 |
| 完整追溯档案 | 136,827 |

这里统计的是证据条目。同一病例可能产生多条证据。主集包含自动分类记录和用户复核后保留的记录，来源性质、原文、译文和临床复核状态均保留。

## 文件与版本

- `RuralDoc_referral_zh_v0.3.0.zip`：当前数据、SQLite、复核意见、审核页数据快照、校验报告和版本说明。使用其中的 `referral_active_zh.jsonl.gz` 获取主集。
- `RuralDoc_referral_zh_v0.2.0.zip`：复现本次用户意见合并所需的父版本，日常使用只需下载 v0.3.0。
- `referral-review.html`：离线复核页面。打开后可导入 v0.3.0 包中的 `用户提交处理意见.json` 查看本轮结果；浏览器中保存的进度可能影响初始显示。
- `SHA256SUMS.txt`：Release 资产校验清单。

数据包通过 GitHub Release 保存，Git 历史保存处理代码和说明。原始下载数据、模型缓存、运行中的本机病历库和密钥均不属于本次发布。

各来源的许可不同，详见 [来源清单](source_catalog.json)。公开可下载与授权范围应分别查看；对外发布、模型训练和再分发需按对应来源许可选择子集。

## 文档

1. [来源与处理说明（v0.1.0 原始口径）](来源与处理说明_v0.1.0.md)：25 个来源、筛选、翻译、去重及使用示例；其中数量和文件路径描述历史版本。
2. [重分类说明（v0.2.0）](重分类说明_v0.2.0.md)：转院／一般转诊的新口径和待复核分区。
3. [用户复核应用说明（v0.3.0）](用户复核应用说明_v0.3.0.md)：本次意见、最终数量和当前字段用法。
4. [第一轮拟合设计草案](拟合设计草案.md)：任务、样本构造和评测安排，尚未开始训练。

历史说明中的 `E:/...` 链接指向本地冻结文件。当前使用范围以本页及 v0.3.0 说明为准。

## 代码与复现

初版采集、提取、翻译、打包代码位于 `scripts/*referral*.py`；后续重分类、人工复核页面及意见应用代码位于 `scripts/referral_dataset/`，与 E 盘工作副本一致。采集及翻译依赖见 `requirements-referral-dataset.txt`。v0.2.0／v0.3.0 分类、校验、意见应用使用 Python 标准库。

将两个数据包解压到 `E:/RuralDocData/referral_dataset/release`；压缩包自带 `v0.2.0`、`v0.3.0` 顶层目录，SQLite 文件应直接位于对应版本目录下。在仓库根目录运行：

```powershell
python scripts/referral_dataset/apply_referral_review_v3.py build --input E:/RuralDocData/referral_dataset/release/v0.3.0/用户提交处理意见.json --parent E:/RuralDocData/referral_dataset/release/v0.2.0 --review-metadata E:/RuralDocData/referral_dataset/release/v0.3.0/审核页数据快照.json --output E:/RuralDocData/referral_dataset/release/v0.3.0-reproduced
python scripts/referral_dataset/apply_referral_review_v3.py verify --output E:/RuralDocData/referral_dataset/release/v0.3.0-reproduced
python -m unittest discover -s scripts/referral_dataset -p "test_*.py"
```

重建的输出目录必须不存在。完整原始来源重采集依赖上游可用性；原冻结内容由校验清单标识。HTML 生成脚本保留原 E 盘工作目录约定，需要该目录中的审核元数据和模板。

## 拟合前的检查

目前 99,784 条主集记录沿用自动分类，本轮用户复核新增保留 1,521 条。主集中仍有标为“患者询问”的 2,562 条；先前问句剔除仅处理了本轮 6,902 条候选。训练样本需另行排除询问、背景介绍、否定和缺乏决策上下文的记录，并保留此次冻结版本用于追溯。

`转院`／`一般转诊` 是文本中的转介类别。`event_status` 单独表示建议、发生、拒绝等状态。拟合临床转诊建议还需从原始病例恢复决策前信息，补充任务级标注；当前没有临床逐条复核完成的声明。
