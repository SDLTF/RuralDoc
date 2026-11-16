# RuralDoc Demo UI

A calm, accessible patient-facing web interface for the RuralDoc pipeline.
Describe symptoms (and optionally add a skin photo) → get ranked possible
conditions, plain-language reasoning, treatment guidance, follow-up questions,
and referral advice.

## Run it

From the repo root, with your `.env` (containing `OPENAI_API_KEY`) in place:

```bash
python -m uvicorn app.server:app --port 8000
```

Then open **http://localhost:8000** in your browser.

## Design

Built on researched medical-UI best practices: a calming teal/blue palette,
large readable type, high-contrast text, big touch targets, plain (non-jargon)
language, generous whitespace, and a prominent safety disclaimer that this is
guidance — not a diagnosis.

## How it works

- `app/server.py` — a small FastAPI backend that wraps `RuralDocPipeline`.
  - Text only → the KG + LLM reason over all 12 diseases.
  - With a photo → DINOv2 image retrieval proposes candidate diseases first.
- `app/static/index.html` — the self-contained front end (HTML/CSS/JS).

Requires the image embedding index for the photo path
(`python scripts/build_embeddings.py`) and a valid `OPENAI_API_KEY`.
