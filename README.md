# RuralDoc: A Multimodal Knowledge Graph-Elicited Healthcare Copilot for Rural and Resource-Limited Regions

**v0.2.0 地图主线工作台（2026-11-16）**：默认用林芝真实医院与道路比较转诊去向；接诊按步骤展开，病历、证据和来源按需查看。Windows 双击 `Start-MedRAGPlus.cmd`，进入 <http://127.0.0.1:8765/workbench>。本机记录及回执为演示数据，医院当次接收和实时路况待确认。运行与冻结范围见 [版本说明](docs/releases/v0.2.0.md)。

**MedRAGPlus 本机工作台**：新增可配置的多科室动态问诊、证据检索和模拟转诊闭环，DeepSeek 显式关闭思考模式。当前为 14 个成人演示方向、36 类主诉；儿童和孕产妇交人工接管，尚未经临床验证。Windows 双击 `Start-MedRAGPlus.cmd`，访问 <http://127.0.0.1:8765/workbench>。安装、数据来源、范围和复现步骤见 [DEMO.md](DEMO.md)。下文介绍原有皮肤科研究管线。

RuralDoc is a proof-of-concept multimodal, knowledge-graph-elicited retrieval-augmented generation (RAG) system for skin-disease decision support. It combines a skin photo and/or a symptom description with a structured medical knowledge graph and a large language model to produce an interpretable, ranked diagnosis with treatment and referral guidance.

## Capabilities

**Input:** skin photo, symptom text (voice — future).
**Reasoning:** image retrieval → knowledge-graph matching → RAG → LLM diagnostic reasoning.
**Output:** top-*k* candidate diseases, explanations grounded in KG evidence, treatment suggestions, follow-up questions, and referral recommendations — for all **12 target diseases**.

## Pipeline

```text
skin photo   -> DINOv2 image embedding -> nearest-neighbour retrieval -> candidate diseases
symptom text -> KG scoring over candidates (symptoms / visual features / differences)
candidates + KG facts + DermNet reference -> LLM (GPT-5 or open model) -> ranked diagnosis
```

The image narrows the diagnosis to a shortlist; the knowledge graph + symptoms + LLM reason over that shortlist to pick and explain the answer. Images are stored separately from the knowledge graph and joined only by `disease_name`.

## Setup

### 1. Environment

Requires **Python 3.13**. Create a virtual environment and install dependencies:

```bash
python3 -m venv venv
source venv/bin/activate        # Windows: .\venv\Scripts\activate
pip install -r requirements.txt
```

For the API-free, text-only web demo on Windows, the smaller installation is
enough:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install fastapi uvicorn python-multipart pandas
```

The full `requirements.txt` is only needed for image encoding, evaluation, PDF
reports, and external LLM providers.

### 2. API keys (`.env`, optional)

Without an API key, the web app now runs in a conservative offline mode that
shows KG matches and bundled DermNet reference fields. To enable LLM reasoning,
copy the template and fill it in:

```bash
cp .env.example .env
```

Then edit `.env`:

```
OPENAI_API_KEY=sk-...            # required (OpenAI GPT-5)
OPENAI_MODEL=gpt-5-nano          # optional; default model
SILICONFLOW_API_KEY=sk-...       # optional; enables open models (Qwen/DeepSeek/Gemma)
```

`.env` is gitignored — your keys stay local.

### 3. Data

Processed knowledge (`data/processed/knowledge/`) and the image index (`data/processed/images/image_index.csv`) are included in the repo. The **raw images are gitignored** (too large) and must be downloaded locally into `data/raw/<dataset>/` — see **Dataset Credits** below and the `scripts/ingest_*.py` adapters.

### 4. Build the image embedding index

Required for the photo path. Encodes the reference images with DINOv2 into a searchable vector index (regenerable; the index files are gitignored):

```bash
python scripts/build_embeddings.py
```

## Run

### 西藏转诊协同 Demo

**可转发的离线版**：运行 `python scripts/build_referral_offline.py`，在 `outputs/referral-offline/` 生成单文件 HTML 和 ZIP；接收方用浏览器直接打开 HTML，无需安装和启动服务。

新增转诊地图与8个模拟患者场景，医院档案覆盖七市地的10家医院。启动以下 Web app 后访问
**http://localhost:8000/referral**。地图与规则无需外部API密钥；病例为模拟数据，医院资料附公开来源。
详情、接口和数据限制见 [docs/referral-demo.md](docs/referral-demo.md)。

### Web app (localhost)

Launch the patient-facing demo UI:

```bash
python -m uvicorn app.server:app --port 8000
```

Then open **http://localhost:8000** in your browser. Enter an English symptom
description to get the offline KG/reference result or, when an API key is set,
LLM reasoning. Keep the terminal open while using it; press `Ctrl+C` to stop.

Photo upload remains disabled until `embeddings.npy` and
`embeddings_meta.csv` exist under `data/processed/images/`.

> If port 8000 is busy, use `--port 8001` and open `localhost:8001`.

### Command line

```bash
python scripts/run_demo.py         # run the pipeline over the CSV test cases
```

## Key scripts

| Script | Purpose |
| ------ | ------- |
| `scripts/build_embeddings.py`     | Build the DINOv2 image embedding index |
| `scripts/ingest_isic.py` / `ingest_sd198.py` / `ingest_mendeley.py` | Ingest raw datasets into `image_index.csv` |
| `scripts/run_eval.py`             | Evaluate image retrieval on the held-out test set |
| `scripts/run_ablation.py`         | KG / RAG ablation (LLM vs +KG vs +KG+RAG) |
| `scripts/run_model_comparison.py` | Baseline LLM comparison (GPT-5 / Qwen / DeepSeek / Gemma) |
| `scripts/make_analysis_pdf.py`    | Regenerate the experimental-results report |

## Project layout

```
data/processed/
├── knowledge/        # disease-level knowledge (the KG side)
│   ├── diseases.csv          # the 12 diseases
│   ├── kg_edges.csv          # knowledge-graph triples
│   └── dermnet_knowledge.csv # DermNet clinical reference (RAG)
└── images/
    └── image_index.csv       # image -> disease bridge (+ derived embeddings, gitignored)
src/ruraldoc/         # pipeline: image encoder, KG reasoner, RAG, LLM client
app/                  # FastAPI backend + web UI
scripts/              # ingestion, evaluation, reporting
```

## Dataset Credits

- **ISIC** — skin-lesion images (neoplastic diseases)
- **HAM10000** — diagnosis-confirmation labels (`dx_type`)
- **SD-198** (via Kaggle) — inflammatory / infectious diseases
- **DermNet** — clinical knowledge (symptoms, treatment, referral) for the RAG reference
- **SCAB (Mendeley)** — scabies benchmark images
  Shiblu, Mrithunjoy Das; Abdul Aziz, Md Faisal Bin; Mahmud, Tanjim; Datta, Piklu; Hridi, Nabonita Paul; Zahra, Fatema (2026), "A Benchmark Image Dataset for Scabies Detection_2.0", Mendeley Data, V1, doi: 10.17632/mg6sb9b8x4.1

> **Disclaimer:** RuralDoc is a research proof-of-concept and provides general guidance only — not a medical diagnosis. Always consult a healthcare professional.
