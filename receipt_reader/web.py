"""
The web app: upload receipts, review what the AI read, download Excel.

Runs on this computer only (127.0.0.1). Pages are plain HTML + JavaScript in
templates/ and static/; everything else goes through the JSON API below.
"""

import os
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from .checks import check
from .engines import make_engine
from .export import Entry, to_excel
from .files import MAX_BYTES, UploadError, prepare
from .schema import Receipt
from .store import DONE, FAILED, QUEUED, READING, Row, Store
from .worker import Worker, page_file, page_files

HERE = Path(__file__).resolve().parent
DEFAULT_ENGINE = "ollama:qwen2.5vl:7b"   # measured best on CORD validation (see README)
ENGINES = {
    "ollama:qwen2.5vl:7b": "Local AI: Qwen2.5-VL 7B (private, free)",
    "ollama:qwen3-vl:8b-instruct": "Local AI: Qwen3-VL 8B (private, free)",
    "gemini:gemini-2.5-flash": "Google Gemini 2.5 Flash (cloud)",
}


class SettingsIn(BaseModel):
    engine: str


def create_app(data_dir: Path, engine_for=None, start_worker: bool = True) -> FastAPI:
    data_dir = Path(data_dir)
    images = data_dir / "images"
    images.mkdir(parents=True, exist_ok=True)
    store = Store(data_dir / "receipts.db")

    engines: dict[str, object] = {}

    def current_engine():
        spec = store.get_setting("engine", os.getenv("RECEIPT_ENGINE", DEFAULT_ENGINE))
        if spec not in engines:
            engines[spec] = make_engine(spec)
        return engines[spec]

    worker = Worker(store, images, engine_for or current_engine)

    @asynccontextmanager
    async def lifespan(_app):
        if start_worker:
            worker.start()
        yield

    app = FastAPI(title="Receipt Reader", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.store, app.state.worker, app.state.images = store, worker, images
    templates = Jinja2Templates(directory=HERE / "templates")
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    # ── pages ──────────────────────────────────────────────

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        return templates.TemplateResponse(request, "index.html")

    @app.get("/receipts/{receipt_id}", response_class=HTMLResponse)
    def review_page(request: Request, receipt_id: int):
        if store.get(receipt_id) is None:
            raise HTTPException(404, "No such receipt")
        return templates.TemplateResponse(request, "review.html", {"receipt_id": receipt_id})

    # ── API ────────────────────────────────────────────────

    @app.get("/api/receipts")
    def list_receipts():
        rows = store.all()
        return {"receipts": [describe(r, rows, images) for r in rows]}

    @app.post("/api/receipts")
    async def upload(files: Annotated[list[UploadFile], File()]):
        added, rejected = [], []
        for f in files:
            name = Path(f.filename or "upload").name[:200]
            data = await f.read(MAX_BYTES + 1)
            try:
                prepared = prepare(data)
            except UploadError as e:
                rejected.append({"filename": name, "reason": str(e)})
                continue
            receipt_id = store.add(name, prepared.kind, prepared.pages, prepared.sha256)
            if receipt_id is None:     # the same file is already there (the database decides, so no race)
                same = store.find_by_hash(prepared.sha256)
                where = f"#{same.id} ({same.filename})" if same else "another receipt"
                rejected.append({"filename": name, "reason": f"Already uploaded as {where}"})
                continue
            for page, image in enumerate(prepared.images, start=1):
                page_file(images, receipt_id, page).write_bytes(image)
            worker.submit(receipt_id)
            added.append(receipt_id)
        rows = store.all()
        return {"added": [describe(r, rows, images) for r in rows if r.id in added], "rejected": rejected}

    @app.get("/api/receipts/{receipt_id}")
    def get_receipt(receipt_id: int):
        row = _get(store, receipt_id)
        return describe(row, store.all(), images)

    @app.put("/api/receipts/{receipt_id}")
    def save_receipt(receipt_id: int, receipt: Receipt):
        row = _get(store, receipt_id)
        if row.status != DONE:
            raise HTTPException(409, "This receipt hasn't been read yet")
        store.save_review(receipt_id, receipt)
        return describe(_get(store, receipt_id), store.all(), images)

    @app.post("/api/receipts/{receipt_id}/check")
    def check_draft(receipt: Receipt):
        """Run the maths check on an unsaved edit, for live feedback."""
        return {"issues": [{"field": i.field, "message": i.message} for i in check(receipt)]}

    @app.post("/api/receipts/{receipt_id}/retry")
    def retry(receipt_id: int):
        row = _get(store, receipt_id)
        if row.status in (QUEUED, READING):
            raise HTTPException(409, "Already waiting to be read")
        worker.submit(receipt_id)
        return describe(_get(store, receipt_id), store.all(), images)

    @app.delete("/api/receipts/{receipt_id}")
    def delete(receipt_id: int):
        _get(store, receipt_id)
        store.delete(receipt_id)
        for path in page_files(images, receipt_id):
            path.unlink(missing_ok=True)
        return {"deleted": receipt_id}

    @app.get("/api/receipts/{receipt_id}/image")
    def image(receipt_id: int, page: int = 1):
        _get(store, receipt_id)
        path = page_file(images, receipt_id, page) if page >= 1 else None
        if path is None or not path.exists():
            raise HTTPException(404, "Image missing")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/api/settings")
    def settings():
        chosen = store.get_setting("engine", os.getenv("RECEIPT_ENGINE", DEFAULT_ENGINE))
        return {"engine": chosen, "engines": [
            {"id": spec, "label": label, **_availability(spec)} for spec, label in ENGINES.items()]}

    @app.put("/api/settings")
    def save_settings(body: SettingsIn):
        if body.engine not in ENGINES:
            raise HTTPException(400, "Unknown engine")
        available = _availability(body.engine)
        if not available["available"]:
            raise HTTPException(400, available["hint"])
        store.set_setting("engine", body.engine)
        return settings()

    @app.get("/export.xlsx")
    def export():
        entries = []
        for r in store.all():
            if r.status == DONE and r.receipt is not None:
                entries.append(Entry(f"#{r.id} {r.filename}", r.receipt, check(r.receipt)))
        name = f"receipts-{datetime.now():%Y-%m-%d}.xlsx"
        return Response(
            to_excel(entries),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    return app


def _get(store: Store, receipt_id: int) -> Row:
    row = store.get(receipt_id)
    if row is None:
        raise HTTPException(404, "No such receipt")
    return row


def describe(row: Row, rows: list[Row], images: Path | None = None) -> dict:
    """A receipt for the page: its reading, the maths check and a one-word state."""
    issues = [{"field": i.field, "message": i.message} for i in check(row.receipt)] if row.receipt else []
    twin = duplicate_of(row, rows)
    if twin:
        issues.append({"field": "duplicate",
                       "message": f"Same date and total as #{twin.id} ({twin.filename}): uploaded twice?"})
    if row.status == QUEUED:
        state = "waiting"
    elif row.status == READING:
        state = "reading"
    elif row.status == FAILED:
        state = "failed"
    elif row.reviewed:
        state = "reviewed"
    else:
        state = "check" if issues else "ok"
    return {
        "id": row.id, "filename": row.filename, "kind": row.kind, "pages": row.pages,
        "pages_read": len(page_files(images, row.id)) if images else 1,
        "created_at": row.created_at, "status": row.status, "state": state, "error": row.error,
        "engine": row.engine, "seconds": row.seconds, "reviewed": row.reviewed,
        "receipt": row.receipt.model_dump() if row.receipt else None, "issues": issues,
    }


def duplicate_of(row: Row, rows: list[Row]) -> Row | None:
    """An earlier receipt with the same date and total (and store, when both have one)."""
    r = row.receipt
    if not r or r.total is None or not r.date:
        return None
    for other in rows:
        o = other.receipt
        if other.id >= row.id or not o:
            continue
        same_store = not (r.merchant and o.merchant) or r.merchant.strip().lower() == o.merchant.strip().lower()
        if o.total == r.total and o.date == r.date and same_store:
            return other
    return None


def _availability(spec: str) -> dict:
    kind, _, model = spec.partition(":")
    if kind == "gemini":
        if os.getenv("GEMINI_API_KEY"):
            return {"available": True, "hint": "Sends the receipt image to Google"}
        return {"available": False, "hint": "Add GEMINI_API_KEY to .env (free at aistudio.google.com/apikey)"}
    try:
        host = (os.getenv("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
        names = [m["name"] for m in httpx.get(f"{host}/api/tags", timeout=1.5).json().get("models", [])]
    except Exception:
        return {"available": False, "hint": "Ollama isn't running"}
    if model not in names and f"{model}:latest" not in names:
        return {"available": False, "hint": f"Not downloaded: run  ollama pull {model}"}
    return {"available": True, "hint": "Runs on this computer; nothing leaves it"}
