"""Upload endpoint prototype: one file per PUT, raw body (no python-multipart), streamed with a hard byte cap.

    PUT /api/submissions/{sid}/files?name=<display name>   body = the file bytes
    -> 201 {file_id, kind, display_name, preview, ...}   | 413 too large | 415/422 rejected

Layout under DATA/submissions/<sid>/:
    uploads/<file_id>.orig      bytes as received, mode 0600, never served
    normalized/<file_id>.<ext>  what the grader sees; images are the only files the UI previews
    files.json                  [{file_id, display_name, sha256, bytes, ...ingest record}]
"""

import asyncio
import hashlib
import json
import os
import re
import secrets
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

from edu_assign.ingest import MAX_UPLOAD_BYTES, UploadRejected, ingest

DATA = Path(os.environ.get("EDU_DATA", "data")).resolve()
MAX_FILES = 8
_SID = re.compile(r"[0-9a-f]{12}")
app = FastAPI()


def _sub_dir(sid: str) -> Path:
    if not _SID.fullmatch(sid):
        raise HTTPException(404)
    return DATA / "submissions" / sid


def _display_name(name: str) -> str:
    """Only for showing the learner; never used as a path. Keep the last path segment, printable, <= 120 chars."""
    base = re.split(r"[\\/]", name)[-1]
    return "".join(ch for ch in base if ch.isprintable())[:120] or "upload"


@app.post("/api/submissions")
async def create_submission() -> dict:
    sid = secrets.token_hex(6)
    (DATA / "submissions" / sid / "uploads").mkdir(parents=True)
    return {"submission_id": sid}


@app.put("/api/submissions/{sid}/files", status_code=201)
async def upload_file(sid: str, name: str, request: Request) -> dict:
    d = _sub_dir(sid)
    if not d.exists():
        raise HTTPException(404)
    index_path = d / "files.json"
    files = json.loads(index_path.read_text()) if index_path.exists() else []
    if len(files) >= MAX_FILES:
        raise HTTPException(422, f"At most {MAX_FILES} files per submission.")
    declared = request.headers.get("content-length")
    if declared and int(declared) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"Files can be at most {MAX_UPLOAD_BYTES >> 20} MB.")
    file_id = f"f{len(files) + 1}"
    orig = d / "uploads" / f"{file_id}.orig"
    digest, size = hashlib.sha256(), 0
    fd = os.open(orig, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, f"Files can be at most {MAX_UPLOAD_BYTES >> 20} MB.")
                digest.update(chunk)
                f.write(chunk)
        if size == 0:
            raise HTTPException(422, "The file is empty.")
        record = await asyncio.to_thread(ingest, orig, _display_name(name), d / "normalized", file_id)
    except UploadRejected as e:
        orig.unlink(missing_ok=True)
        raise HTTPException(415, str(e)) from None
    except BaseException:
        orig.unlink(missing_ok=True)
        raise
    record.update(file_id=file_id, display_name=_display_name(name), sha256=digest.hexdigest(), bytes=size)
    if record["kind"] == "image":
        record["preview"] = f"/api/submissions/{sid}/preview/{file_id}"
    files.append(record)
    index_path.write_text(json.dumps(files, indent=1))
    return record


@app.get("/api/submissions/{sid}/preview/{file_id}")
async def preview(sid: str, file_id: str) -> FileResponse:
    """Serves only re-encoded images, with nosniff; PDFs, spreadsheets and originals are never served."""
    d = _sub_dir(sid)
    files = json.loads((d / "files.json").read_text()) if (d / "files.json").exists() else []
    rec = next((f for f in files if f["file_id"] == file_id and f["kind"] == "image"), None)
    if rec is None:
        raise HTTPException(404)
    return FileResponse(d / "normalized" / rec["file"], media_type=rec["media_type"],
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})
