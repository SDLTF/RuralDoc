"""RuralDoc demo server — wraps the pipeline behind a simple web UI.

Run from the repo root:
    python -m uvicorn app.server:app --reload --port 8000
Then open http://localhost:8000
"""

from __future__ import annotations

import csv
from contextlib import asynccontextmanager
import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictInt, StrictBool

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from ruraldoc.config import DISEASES_CSV, IMAGES_DIR  # noqa: E402
from ruraldoc.pipeline import RuralDocPipeline  # noqa: E402
from ruraldoc.referral import catalog as referral_catalog, recommend  # noqa: E402
from ruraldoc.plus.api import router as plus_router  # noqa: E402
from ruraldoc.plus.care_api import router as care_router  # noqa: E402
from ruraldoc.plus.engine import WorkflowError, initialize as initialize_plus  # noqa: E402

@asynccontextmanager
async def lifespan(app):
    initialize_plus()
    yield


app = FastAPI(title="RuralDoc", lifespan=lifespan)
app.include_router(plus_router)
app.include_router(care_router)


@app.exception_handler(WorkflowError)
async def workflow_error_handler(request, exc):
    return JSONResponse({"error": exc.message, "code": exc.code}, status_code=exc.status)


STATIC = Path(__file__).resolve().parent / "static"

# Build the pipeline once and reuse it across requests.
_pipeline = RuralDocPipeline()
_all_diseases = [r["disease_name"] for r in csv.DictReader(DISEASES_CSV.open(encoding="utf-8"))]


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/referral")
def referral_demo() -> FileResponse:
    return FileResponse(STATIC / "referral.html")


@app.get("/workbench")
def workbench() -> FileResponse:
    return FileResponse(STATIC / "workbench.html")


@app.get("/api/referral/catalog")
def get_referral_catalog() -> dict:
    return referral_catalog()


class ReferralRequest(BaseModel):
    condition: str
    origin_id: str
    severity: str
    age: StrictInt = Field(ge=0, le=120)
    pregnant: StrictBool = False
    red_flags: list[str] = Field(default_factory=list, max_length=5)


@app.post("/api/referral/recommend")
def get_referral_recommendation(patient: ReferralRequest) -> JSONResponse:
    try:
        result = recommend(**patient.model_dump())
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    return JSONResponse(result)


@app.post("/diagnose")
async def diagnose(symptoms: str = Form(""), image: UploadFile | None = None) -> JSONResponse:
    symptoms = (symptoms or "").strip()
    image_path = None
    tmp = None
    if image is not None and image.filename:
        suffix = Path(image.filename).suffix or ".jpg"
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        tmp.write(await image.read())
        tmp.flush()
        image_path = tmp.name
        # Windows does not allow another reader or unlink while the named
        # temporary file handle remains open.
        tmp.close()

    if not symptoms and image_path is None:
        return JSONResponse({"error": "Please describe your symptoms or add a photo."}, status_code=400)

    # With no photo there are no image candidates, so let the KG + LLM reason
    # over all 12 diseases from the symptom text.
    candidates = None if image_path else list(_all_diseases)

    try:
        if image_path and not (
            (IMAGES_DIR / "embeddings.npy").is_file()
            and (IMAGES_DIR / "embeddings_meta.csv").is_file()
        ):
            return JSONResponse(
                {
                    "error": (
                        "Photo mode is not installed in this copy. Remove the photo "
                        "and use an English symptom description, or add embeddings.npy "
                        "and embeddings_meta.csv under data/processed/images/."
                    )
                },
                status_code=503,
            )
        result = _pipeline.run(symptoms, candidate_diseases=candidates, image_path=image_path)
    except Exception as exc:  # noqa: BLE001 - surface a friendly message to the UI
        return JSONResponse({"error": f"Something went wrong: {exc}"}, status_code=500)
    finally:
        if tmp is not None:
            Path(tmp.name).unlink(missing_ok=True)

    llm = result.get("llm_response")
    if not llm:
        return JSONResponse(
            {"error": result.get("llm_error") or "The assistant is unavailable right now."},
            status_code=503,
        )

    image_info = result.get("image_result")
    return JSONResponse({
        "diagnosis": llm,
        "mode": result.get("response_mode"),
        "image": {
            "candidates": image_info["candidate_names"],
            "confidence": image_info["best_similarity"],
            "uncertain": image_info["uncertain"],
        } if image_info else None,
    })


app.mount("/static", StaticFiles(directory=STATIC), name="static")
