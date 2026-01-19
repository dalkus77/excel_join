from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import quote

import pandas as pd
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = ROOT / "frontend"
ASSETS_DIR = FRONTEND_DIR / "assets"
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
RESULT_DIR = DATA_DIR / "results"

MAX_BYTES = 1 * 1024 * 1024 * 1024  # 1GB


def ensure_dirs() -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    RESULT_DIR.mkdir(parents=True, exist_ok=True)


def safe_filename(name: str, max_len: int = 180) -> str:
    """
    Make a filename safe for Windows/macOS/Linux while preserving Unicode (e.g., Korean).
    """
    name = name.strip().replace("\x00", "")
    name = re.sub(r'[<>:"/\\|?*\r\n\t]', "_", name)
    name = re.sub(r"\s+", " ", name).strip()
    if len(name) > max_len:
        stem, dot, ext = name.rpartition(".")
        if dot:
            stem = stem[: max_len - (len(ext) + 1)]
            name = f"{stem}.{ext}"
        else:
            name = name[:max_len]
    return name or "file"


def ascii_fallback(name: str) -> str:
    # for legacy "filename=" parameter
    cleaned = "".join(ch if 32 <= ord(ch) <= 126 else "_" for ch in name)
    cleaned = re.sub(r'["\\]', "_", cleaned)
    return cleaned or "download.xlsx"


def content_disposition(filename: str) -> str:
    # RFC 5987 for UTF-8 filename*
    fn = safe_filename(filename)
    fallback = ascii_fallback(fn)
    quoted = quote(fn, safe="")
    return f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quoted}'


def save_upload_file(upload: UploadFile, dst: Path) -> int:
    dst.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    with dst.open("wb") as f:
        while True:
            chunk = upload.file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_BYTES:
                raise HTTPException(status_code=413, detail="File too large (max 1GB).")
            f.write(chunk)
    return size


def read_columns_excel(path: Path) -> List[str]:
    # header only
    df = pd.read_excel(path, engine="calamine", nrows=0)
    return [str(c) for c in df.columns.tolist()]


JoinType = Literal["inner", "left", "right", "outer"]


@dataclass
class Session:
    session_id: str
    file1_path: Path
    file2_path: Path
    file1_name: str
    file2_name: str
    cols1: List[str]
    cols2: List[str]
    common_cols: List[str]
    created_at: datetime


@dataclass
class Job:
    job_id: str
    session_id: str
    join_type: JoinType
    join_cols: List[str]
    progress: int = 0
    status: Literal["queued", "running", "done", "error"] = "queued"
    message: str = ""
    result_path: Optional[Path] = None
    result_name: Optional[str] = None
    created_at: datetime = datetime.utcnow()


SESSIONS: Dict[str, Session] = {}
JOBS: Dict[str, Job] = {}
LOCK = threading.Lock()


def cleanup_old(max_age_minutes: int = 60) -> None:
    cutoff = datetime.utcnow() - timedelta(minutes=max_age_minutes)
    with LOCK:
        old_sessions = [sid for sid, s in SESSIONS.items() if s.created_at < cutoff]
        old_jobs = [jid for jid, j in JOBS.items() if j.created_at < cutoff]
    for sid in old_sessions:
        try:
            shutil.rmtree(UPLOAD_DIR / sid, ignore_errors=True)
        finally:
            with LOCK:
                SESSIONS.pop(sid, None)
    for jid in old_jobs:
        try:
            shutil.rmtree(RESULT_DIR / jid, ignore_errors=True)
        finally:
            with LOCK:
                JOBS.pop(jid, None)


def set_job(job_id: str, **kwargs: Any) -> None:
    with LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        for k, v in kwargs.items():
            setattr(job, k, v)


def run_join_job(job_id: str) -> None:
    with LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        session = SESSIONS.get(job.session_id)
    if not session:
        set_job(job_id, status="error", message="Session not found.", progress=100)
        return

    set_job(job_id, status="running", message="Reading files...", progress=5)
    try:
        cleanup_old()

        set_job(job_id, progress=10)
        df1 = pd.read_excel(session.file1_path, engine="calamine")
        set_job(job_id, progress=30)
        df2 = pd.read_excel(session.file2_path, engine="calamine")

        set_job(job_id, message="Joining...", progress=45)
        merged = pd.merge(df1, df2, on=job.join_cols, how=job.join_type)
        set_job(job_id, progress=70)

        set_job(job_id, message="Writing output...", progress=80)
        out_dir = RESULT_DIR / job_id
        out_dir.mkdir(parents=True, exist_ok=True)

        base1 = Path(session.file1_name).stem
        base2 = Path(session.file2_name).stem
        out_name = safe_filename(f"joined_{base1}_{base2}_{job.join_type}.xlsx")
        out_path = out_dir / out_name

        merged.to_excel(out_path, index=False, engine="openpyxl")
        set_job(
            job_id,
            progress=100,
            status="done",
            message="Done",
            result_path=out_path,
            result_name=out_name,
        )
    except HTTPException:
        raise
    except Exception as e:
        set_job(job_id, status="error", message=str(e), progress=100)


app = FastAPI()

ensure_dirs()

if ASSETS_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(ASSETS_DIR)), name="assets")


@app.get("/", response_class=HTMLResponse)
def index() -> Response:
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>Missing frontend</h1>", status_code=500)
    return FileResponse(index_file)


@app.post("/api/upload")
async def api_upload(files: List[UploadFile] = File(...)) -> Dict[str, Any]:
    if len(files) != 2:
        raise HTTPException(status_code=400, detail="Please upload exactly 2 files.")

    for f in files:
        if not f.filename:
            raise HTTPException(status_code=400, detail="Missing filename.")
        if not f.filename.lower().endswith((".xlsx", ".xlsm", ".xlsb", ".xls")):
            raise HTTPException(status_code=400, detail="Only Excel files are supported.")

    session_id = str(uuid.uuid4())
    sdir = UPLOAD_DIR / session_id
    sdir.mkdir(parents=True, exist_ok=True)

    f1, f2 = files[0], files[1]
    name1 = safe_filename(f1.filename)
    name2 = safe_filename(f2.filename)

    path1 = sdir / name1
    path2 = sdir / name2

    # stream to disk (do not read whole file into memory)
    save_upload_file(f1, path1)
    save_upload_file(f2, path2)

    cols1 = read_columns_excel(path1)
    cols2 = read_columns_excel(path2)
    common = sorted(list(set(cols1).intersection(set(cols2))))

    session = Session(
        session_id=session_id,
        file1_path=path1,
        file2_path=path2,
        file1_name=name1,
        file2_name=name2,
        cols1=cols1,
        cols2=cols2,
        common_cols=common,
        created_at=datetime.utcnow(),
    )
    with LOCK:
        SESSIONS[session_id] = session

    return {
        "session_id": session_id,
        "file1": name1,
        "file2": name2,
        "common_columns": common,
    }


class JoinRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    join_type: JoinType
    join_columns: List[str] = Field(..., min_length=1)


@app.post("/api/join")
async def api_join(req: JoinRequest) -> Dict[str, Any]:
    with LOCK:
        session = SESSIONS.get(req.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    if not set(req.join_columns).issubset(set(session.common_cols)):
        raise HTTPException(status_code=400, detail="join_columns must be a subset of common_columns.")

    job_id = str(uuid.uuid4())
    job = Job(
        job_id=job_id,
        session_id=req.session_id,
        join_type=req.join_type,
        join_cols=req.join_columns,
        progress=0,
        status="queued",
        message="Queued",
        created_at=datetime.utcnow(),
    )
    with LOCK:
        JOBS[job_id] = job

    t = threading.Thread(target=run_join_job, args=(job_id,), daemon=True)
    t.start()

    return {"job_id": job_id}


@app.get("/api/progress/{job_id}")
async def api_progress(job_id: str) -> StreamingResponse:
    async def event_stream():
        # Simple SSE loop
        while True:
            with LOCK:
                job = JOBS.get(job_id)
                payload = None
                if job:
                    payload = {
                        "job_id": job.job_id,
                        "status": job.status,
                        "progress": job.progress,
                        "message": job.message,
                    }
            if not payload:
                yield f"data: {json.dumps({'status': 'error', 'progress': 100, 'message': 'Job not found'})}\n\n"
                return

            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            if payload["status"] in ("done", "error"):
                return
            await asyncio_sleep(0.5)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


async def asyncio_sleep(seconds: float) -> None:
    # small helper to avoid importing asyncio at module import time for tooling
    import asyncio

    await asyncio.sleep(seconds)


@app.get("/api/result/{job_id}")
def api_result(job_id: str) -> Response:
    with LOCK:
        job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status != "done" or not job.result_path or not job.result_name:
        raise HTTPException(status_code=409, detail="Result not ready.")
    if not job.result_path.exists():
        raise HTTPException(status_code=500, detail="Result file missing.")

    headers = {"Content-Disposition": content_disposition(job.result_name)}
    return FileResponse(job.result_path, headers=headers, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

