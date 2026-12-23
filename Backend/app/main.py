"""AI Ticket Analysis & Resolution.

Phase 1: read tickets from Excel.  Phase 2: analyse each ticket with Claude (or demo mode).

Run from the Backend folder:  .venv\\Scripts\\python -m uvicorn app.main:app --port 8000
Settings come from Backend/.env (see .env.example).
"""

from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from urllib.parse import quote  # noqa: E402

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse, StreamingResponse  # noqa: E402
import httpx  # noqa: E402

from . import ai, auth, components, settings  # noqa: E402
from .excel_export import build_export, export_file_name  # noqa: E402
from .excel_reader import ExcelReadError, read_tickets  # noqa: E402
from .models import (  # noqa: E402
    AIStatus, AnalyzeRequest, AnalyzeResponse, ExcelReadResult, ExportRequest, LoginRequest, LoginResponse,
)

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

app = FastAPI(title="AI Ticket Analysis & Resolution", version="0.3.0")

MAX_UPLOAD_MB = settings.max_upload_mb()
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
ALLOWED_EXTENSIONS = (".xlsx", ".xlsm", ".csv")


@app.middleware("http")
async def require_sign_in(request: Request, call_next):
    """When APP_PASSWORD is set, every API call except health/login needs a valid token."""
    path = request.url.path
    if auth.required() and path.startswith("/api/") and path not in auth.OPEN_PATHS and request.method != "OPTIONS":
        header = request.headers.get("authorization", "")
        token = header[7:] if header.lower().startswith("bearer ") else None
        if not auth.token_valid(token):
            return JSONResponse({"detail": "Please sign in."}, status_code=401)
    return await call_next(request)


# Added after require_sign_in so that it runs first (the last middleware added is the outermost):
# every reply, including "Please sign in", then carries the CORS header. Otherwise a frontend on
# another address (such as a Render Static Site) sees a CORS error instead of the sign-in form.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins(),  # add the deployed frontend with CORS_ORIGINS in .env
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    return {"status": "ok", "sign_in_required": auth.required()}


@app.post("/api/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request):
    if not auth.required():
        return LoginResponse(token="", expires_in_hours=0)
    client = auth.client_id(request.headers, request.client.host if request.client else None)
    if auth.blocked(client):
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.")
    if not auth.check_password(client, body.password):
        raise HTTPException(401, "Wrong password.")
    return LoginResponse(token=auth.issue_token(), expires_in_hours=auth.TOKEN_HOURS)


@app.post("/api/excel/read", response_model=ExcelReadResult)
async def read_excel(file: UploadFile = File(...), sheet: str | None = Form(None)):
    name = file.filename or "upload.xlsx"
    if not name.lower().endswith(ALLOWED_EXTENSIONS):
        raise HTTPException(400, "Please choose an Excel or CSV file (.xlsx, .xlsm or .csv). Older .xls files must be saved as .xlsx first.")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"The file is larger than {MAX_UPLOAD_MB} MB.")
    if not content:
        raise HTTPException(400, "The file is empty.")
    try:
        return await run_in_threadpool(read_tickets, content, name, sheet or None)
    except ExcelReadError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/excel/export")
async def export_excel(request: ExportRequest):
    if not request.items:
        raise HTTPException(400, "There are no tickets to export.")
    content = await run_in_threadpool(build_export, request)
    name = export_file_name(request.file_name)
    return Response(content, media_type=XLSX_TYPE,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.get("/api/components/status")
async def components_status():
    return await components.status()


@app.get("/api/components/files/{file_id}/download")
async def component_file_download(file_id: int):
    """Stream a component file from the Reusable Component Assistant (which reads it from Oracle)."""
    try:
        client = components.client(httpx.Timeout(120, connect=5))
    except components.ComponentsUnavailable as exc:
        raise HTTPException(404, str(exc)) from exc
    try:
        upstream = await client.send(client.build_request("GET", f"/api/files/{file_id}/download"), stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        raise HTTPException(503, "The Reusable Component Assistant is not running.") from exc
    if upstream.status_code != 200:
        content = await upstream.aread()
        await upstream.aclose()
        await client.aclose()
        try:
            detail = httpx.Response(200, content=content).json().get("detail")
        except ValueError:
            detail = None
        status = upstream.status_code if 400 <= upstream.status_code < 500 else 502
        raise HTTPException(status, detail or f"The file couldn't be downloaded ({upstream.status_code}).")

    async def body():
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    headers = {k: upstream.headers[k] for k in ("content-disposition", "content-length") if k in upstream.headers}
    return StreamingResponse(body(), media_type=upstream.headers.get("content-type", "application/octet-stream"),
                             headers=headers)


@app.get("/api/ai/status", response_model=AIStatus)
def ai_status():
    return ai.status()


@app.post("/api/ai/analyze", response_model=AnalyzeResponse)
async def analyze_ticket(request: AnalyzeRequest):
    t = request.ticket
    if not (t.subject.strip() or t.description.strip()):
        raise HTTPException(400, "The ticket has no subject or description to analyse.")
    try:
        return await ai.analyze(t)
    except ai.AIError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
