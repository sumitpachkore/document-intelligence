"""Web API and static UI. Run: uvicorn app.main:app --port 8020"""

from __future__ import annotations

import os
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import llm, store
from app.reader import MAX_BYTES, ReadProblem

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
SAMPLES = ROOT / "samples"
SAMPLE_FILES = {
    "invoice_clean.pdf": "Clean invoice (PDF)",
    "invoice_wrong_total.pdf": "Total doesn't add up (PDF)",
    "invoice_bad_gstin.pdf": "Bad GSTIN and due date (PDF)",
    "invoice_scanned.png": "Photo of an invoice (needs AI)",
    "purchase_order.pdf": "Purchase order (not an invoice)",
}
UPLOADS_PER_MINUTE = int(os.getenv("UPLOADS_PER_MINUTE", "6"))
_hits: dict[str, deque] = defaultdict(deque)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    store.cleanup()
    yield


SHOW_API_DOCS = os.getenv("SHOW_API_DOCS", "1") != "0"
app = FastAPI(title="Document Intelligence", docs_url="/api/docs" if SHOW_API_DOCS else None, redoc_url=None,
              openapi_url="/openapi.json" if SHOW_API_DOCS else None, lifespan=lifespan)

# The page only loads its own files; uploaded PDFs are shown in a same-origin frame.
CSP = ("default-src 'self'; img-src 'self' data: blob:; frame-src 'self'; object-src 'none'; base-uri 'none'; "
       "form-action 'self'; frame-ancestors 'self'")


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if not request.url.path.startswith("/api/docs"):
        response.headers["Content-Security-Policy"] = CSP
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def _limited(ip: str) -> bool:
    """Reading a document can call the model twice, so uploads are limited per address."""
    now = time.monotonic()
    if len(_hits) > 5000:  # forget addresses idle for a minute, so the table can't grow without end
        for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60]:
            del _hits[k]
    q = _hits[ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= UPLOADS_PER_MINUTE:
        return True
    q.append(now)
    return False


def _ws(x_workspace: str | None) -> str:
    try:
        return store.check_workspace(x_workspace)
    except store.NotFound as e:
        raise HTTPException(400, str(e)) from None


def _process(request: Request, ws: str, raw: bytes, name: str) -> dict:
    if _limited(request.client.host if request.client else "?"):
        raise HTTPException(429, f"Up to {UPLOADS_PER_MINUTE} documents a minute. Wait a moment and try again.")
    try:
        return store.create(ws, raw, name)
    except (ReadProblem, store.LimitReached) as e:
        raise HTTPException(400, str(e)) from None


class UpdateIn(BaseModel):
    doc_type: str | None = None
    fields: dict[str, str | float | None] | None = None
    items: list[dict] | None = Field(default=None, max_length=200)


class ApproveIn(BaseModel):
    override: bool = False


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.post("/api/documents/approve-ready")
def approve_ready(x_workspace: str | None = Header(None)) -> dict:
    return {"approved": store.approve_ready(_ws(x_workspace))}


@app.get("/api/status")
def status() -> dict:
    return {"ai": llm.provider() is not None, "ttl_hours": store.TTL_HOURS, "samples": SAMPLE_FILES}


@app.get("/api/documents")
def documents(x_workspace: str | None = Header(None)) -> list[dict]:
    return store.list_docs(_ws(x_workspace))


@app.post("/api/documents")
async def upload(request: Request, file: UploadFile = File(...), x_workspace: str | None = Header(None)) -> dict:
    ws = _ws(x_workspace)
    raw = await file.read(MAX_BYTES + 1)
    return _process(request, ws, raw, file.filename or "document")


@app.post("/api/samples/{name}")
def use_sample(name: str, request: Request, x_workspace: str | None = Header(None)) -> dict:
    if name not in SAMPLE_FILES:
        raise HTTPException(404, "Unknown sample.")
    return _process(request, _ws(x_workspace), (SAMPLES / name).read_bytes(), name)


def _doc_call(fn, *args):
    try:
        return fn(*args)
    except store.NotFound as e:
        raise HTTPException(404, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/documents/{doc_id}")
def document(doc_id: str, x_workspace: str | None = Header(None)) -> dict:
    return _doc_call(store.get, _ws(x_workspace), doc_id)


@app.get("/api/documents/{doc_id}/file")
def document_file(doc_id: str, w: str = "") -> FileResponse:
    # Sent as a query parameter because an <iframe> or <img> can't send headers.
    path, mime = _doc_call(store.file_of, w, doc_id)
    return FileResponse(path, media_type=mime, headers={"Content-Disposition": "inline", "Cache-Control": "private, no-store"})


@app.put("/api/documents/{doc_id}")
def document_update(doc_id: str, body: UpdateIn, x_workspace: str | None = Header(None)) -> dict:
    return _doc_call(store.update, _ws(x_workspace), doc_id, body.doc_type, body.fields, body.items)


@app.post("/api/documents/{doc_id}/approve")
def document_approve(doc_id: str, body: ApproveIn, x_workspace: str | None = Header(None)) -> dict:
    return _doc_call(store.approve, _ws(x_workspace), doc_id, body.override)


@app.delete("/api/documents/{doc_id}")
def document_delete(doc_id: str, x_workspace: str | None = Header(None)) -> dict:
    _doc_call(store.delete, _ws(x_workspace), doc_id)
    return {"deleted": True}


@app.get("/api/export.csv")
def export(w: str = "") -> Response:
    try:
        text = store.export_csv(w)
    except store.NotFound as e:
        raise HTTPException(400, str(e)) from None
    return Response("\ufeff" + text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="approved_invoices.csv"'})


@app.get("/samples/{name}")
def sample_file(name: str) -> FileResponse:
    if name not in SAMPLE_FILES:
        raise HTTPException(404, "Unknown sample.")
    return FileResponse(SAMPLES / name, filename=name)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
