# RuralDoc 应用说明

## 推荐入口：基层接诊与转诊工作台

从项目根目录启动本机服务：

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.server:app --host 127.0.0.1 --port 8765
```

打开 <http://127.0.0.1:8765/workbench>。Windows 也可双击项目根目录的 `Start-MedRAGPlus.cmd`。

工作台采用“并排接诊”布局：左侧是接诊队列，中间是当前患者记录，右侧是接诊助手。助手依据问诊、风险、复核和建议的实际状态突出当前事项。

患者工作区只保留三个入口：

1. **本次接诊**：查看主诉、病程及信息来源；在当前页面补充、核实或修订记录。问诊在右侧继续，结束后进入统一复核。处置安排跟随病历显示。
2. **安排与随访**：创建任务、记录进展、维护长期照护计划；医院与路线从这里打开。
3. **历次记录**：查看同一患者的接诊记录，核实历史背景并建立复诊。

事实、任务进展、任务重核和照护计划表单在当前工作区展开。后台更新保留未提交输入；重新打开同一项可恢复同版本草稿。草稿绑定患者、病历版本和任务/计划版本，过期表单保留参考内容并禁用提交。风险和行动确认类表单重新打开时需要再次选择确认项。

顶部提供接诊、患者、随访、资源和设置。候选判断、证据、历史核对结果与修订记录通过详情入口查看。过期建议的系统核对结果明确标为历史，不再显示为当前通过。旧步骤链接继续兼容，刷新与浏览器返回保留同一病例。窄屏改为单列，并提供“切换患者”和“查看助手”。

安装、模型配置、数据范围与操作流程见 [使用手册](../DEMO.md)。

## 其他入口

| 地址 | 用途 |
| --- | --- |
| `/` | 原有皮肤科图像与文本研究演示，现已提供中文界面 |
| `/referral` | 历史转诊演示，使用行政中心锚点及模拟关系线 |
| `/docs` | 服务自动生成的接口文档，接口字段名称与请求格式供开发使用 |

原有皮肤科模块支持 12 类疾病候选。文本输入通过知识图谱和医学参考资料检索；图片输入还需要 DINOv2 特征索引。原始参考数据包含英文医学资料，来源原文与接口标识保持可追溯。

原有模块的真实模型配置使用 `OPENAI_API_KEY` 等字段；当前接诊工作台使用 `DEEPSEEK_API_KEY`。没有相应密钥时使用本地模式。图片检索需要 `data/processed/images/` 中的向量索引，可运行 `python scripts/build_embeddings.py` 生成。

## 主要文件

| 文件 | 职责 |
| --- | --- |
| `app/server.py` | 网页路由、原有皮肤科接口和工作台接口挂载 |
| `app/static/workbench.html` | 中文工作台页面结构 |
| `app/static/workbench.js` | 接诊、研判、资料侧栏与状态交互 |
| `app/static/workflow.js` | 路由、旧步骤链接兼容、接诊草稿与复核表单 |
| `app/static/workflow.css` | 复用表单、资源列表和旧页面组件样式 |
| `app/static/quiet-workbench.css` | 地图、详情侧栏及基础视觉样式 |
| `app/static/real-geography.js` | 真实医院列表、道路绘制与起点编辑 |
| `app/static/input-assist.js` | 快捷点选、原话复用与问诊复核草稿 |
| `app/static/care-workbench.js` | 持续照护、逐项事实、任务、档案、服务端草稿和医生试用记录 |
| `app/static/care-workbench.css` | 持续照护工作区的桌面和窄屏布局 |
| `src/ruraldoc/plus/care.py` | 事实来源、行动契约、任务状态、照护计划与缓存依赖 |
| `src/ruraldoc/plus/care_api.py` | 带版本和幂等校验的持续照护接口 |
| `src/ruraldoc/plus/agent_state.py` | 共享患者状态、行动依赖、任务重核与重复执行约束 |
| `src/ruraldoc/plus/consultation.py` | 候选与证据缺口规划、问诊阶段和交接规则 |
| `src/ruraldoc/plus/agent_review.py` | 独立请求复核，异常及关键问题阻断行动 |
| `src/ruraldoc/plus/longitudinal.py` | 跨次结果归属、随访节奏和照护复核 |
| `app/static/agent-workbench.js` | 判断依据、独立复核、历史导入及行动重核 |
| `app/static/workspace.js` | 并排接诊组件、下一步状态、页内编辑和版本隔离草稿 |
| `app/static/workspace.css` | 工作区视觉、三栏布局、表单和响应式适配 |
| `app/static/dialogue.js` | 动态问诊、风险核实与医生复核 |
| `app/static/index.html` | 原有皮肤科演示界面 |

工作台保留未知状态与医生确认环节。当前转诊记录仅保存在本机，不会向真实医院发送申请。
