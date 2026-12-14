"""Authenticated loopback-only service used by the Windows desktop shell."""
from contextlib import asynccontextmanager
import hmac
import os
from pathlib import Path
import urllib.request
import urllib.error

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from ruraldoc.runtime import ROOT, VERSION, clinic
from ruraldoc import desktop_store as store
from ruraldoc.plus import engine as e
from ruraldoc.plus.api import router
from ruraldoc.plus.care_api import router as care_router


@asynccontextmanager
async def lifespan(app):
    store.daily_backup(os.environ["RURALDOC_PROFILE"])
    e.initialize()
    yield


app = FastAPI(title="RuralDoc Desktop", version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router)
app.include_router(care_router)


@app.middleware("http")
async def protect_local_service(request: Request, call_next):
    token = os.environ.get("RURALDOC_DESKTOP_TOKEN", "")
    supplied = request.headers.get("x-ruraldoc-token", "")
    origin = request.headers.get("origin")
    expected_origin = os.environ.get("RURALDOC_ORIGIN", "")
    if not token or not hmac.compare_digest(token, supplied) or (origin and origin != expected_origin) or str(request.base_url).rstrip("/") != expected_origin:
        return JSONResponse({"error": "请通过 RuralDoc 桌面应用访问。"}, status_code=403)
    path = request.url.path
    if path.startswith("/api/") and request.method not in {"GET", "HEAD"}:
        if clinic() and (path in {"/api/v1/demo/reset", "/api/v1/experiences", "/api/v1/knowledge/external", "/api/v1/referrals"} or path.startswith("/api/v1/referrals/")):
            return JSONResponse({"error": "诊所空间不接受演示数据操作。"}, status_code=403)
        try:
            body = await request.json()
        except ValueError:
            body = {}
        if isinstance(body, dict):
            if "mode" in body and body["mode"] in {"live", "fixture"}:
                required = "live" if clinic() else "fixture"
                if body["mode"] != required:
                    return JSONResponse({"error": "当前数据空间与模型模式不一致。"}, status_code=409)
                if clinic() and not store.model_settings()["DEEPSEEK_API_KEY"]:
                    return JSONResponse({"error": "请先在设置中填写密钥并确认云端模型调用。"}, status_code=409)
            if clinic() and (path == "/api/v1/encounters" or path.endswith("/revisions")):
                if body.get("referral_mode") != "real" or body.get("scenario_id") not in {"custom", "general", None}:
                    return JSONResponse({"error": "诊所空间请新建接诊，模拟病例请在练习空间使用。"}, status_code=409)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://*.tile.openstreetmap.org; connect-src 'self'; object-src 'none'; frame-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    return response


@app.exception_handler(e.WorkflowError)
async def workflow_error(request, exc):
    return JSONResponse({"error": exc.message, "code": exc.code}, status_code=exc.status)


@app.get("/desktop/status")
def status():
    return store.public_settings()


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clinic_name: str = Field(min_length=1, max_length=60)
    api_key: str = Field(default="", max_length=512)
    clear_key: bool = False
    base_url: str = Field(default="https://api.deepseek.com", max_length=512)
    model: str = Field(default="deepseek-flash", min_length=1, max_length=100)
    origin_coord: list[float] | None = Field(default=None, min_length=2, max_length=2)
    review_model: str = Field(default="", max_length=100)
    cloud_consent: bool = False
    acknowledged: bool = False


@app.post("/desktop/settings")
def settings(body: Settings):
    try:
        return store.save_settings(body.model_dump())
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@app.post("/desktop/test-model")
def test_model():
    saved = store.read_settings()
    if not saved.get("api_key"):
        return JSONResponse({"error": "请先保存密钥。"}, status_code=422)
    request = urllib.request.Request(saved["base_url"] + "/models", headers={"Authorization": "Bearer " + saved["api_key"]})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=12) as result:
            result.read(1024)
        return {"message": "服务认证成功。实际模型调用仍取决于模型名称、账户额度和服务状态。"}
    except urllib.error.HTTPError as exc:
        return JSONResponse({"error": f"服务返回 HTTP {exc.code}，请核对地址、密钥与访问权限。"}, status_code=502)
    except (OSError, ValueError):
        return JSONResponse({"error": "未能连接模型服务，请检查网络与服务地址。"}, status_code=502)


@app.get("/desktop/backup")
def backup():
    profile = os.environ["RURALDOC_PROFILE"]
    target = store.data_home() / "exports" / (profile + ".zip")
    store.create_backup(e.DB_PATH, target, profile)
    return FileResponse(target, media_type="application/zip", filename="RuralDoc-backup.zip")


@app.get("/desktop")
def setup():
    return FileResponse(ROOT / "app/static/desktop.html")


@app.get("/workbench")
def workbench():
    return FileResponse(ROOT / "app/static/workbench.html")


app.mount("/static", StaticFiles(directory=ROOT / "app/static"), name="static")
