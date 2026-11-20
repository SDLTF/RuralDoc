# 转诊数据集已迁至独立仓库

采集、筛选、中文化、人工复核和拟合研究由私有仓库 [SDLTF/RuralDoc-Referral-Dataset](https://github.com/SDLTF/RuralDoc-Referral-Dataset) 独立维护。

- [当前 v0.3.0 数据下载](https://github.com/SDLTF/RuralDoc-Referral-Dataset/releases/tag/v0.3.0)
- [来源、处理方式和使用示例](https://github.com/SDLTF/RuralDoc-Referral-Dataset/tree/main/docs/referral-dataset)
- [医生建议判定口径](https://github.com/SDLTF/RuralDoc-Referral-Dataset/blob/main/docs/referral-dataset/医生建议判定口径.md)
- [拟合设计](https://github.com/SDLTF/RuralDoc-Referral-Dataset/blob/main/docs/referral-dataset/拟合设计草案.md)

迁移保持 v0.3.0 数据包和父版本校验值不变，本地数据仍位于 E 盘。原 `dataset-v0.3.0` 发布记录保留作为历史入口。

后续拟合以医生给出的建议作为标签依据，患者询问作为输入信息。数据处理测试已经迁到独立仓库，并配置 Windows 与 Linux 验证；工作台继续维护自己的接口、问诊、资源与地图测试。
