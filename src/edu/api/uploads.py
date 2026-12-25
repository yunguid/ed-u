"""Upload routes: POST /api/uploads and GET /api/uploads/{id}/preview.

- POST /api/uploads?name=<client filename> takes the file as the raw request body (no multipart), streamed to
  data/uploads/<id>/orig (mode 0600, never served) with a MAX_UPLOAD_BYTES cap: 413 at once when Content-Length
  says more, else as soon as the stream passes it. The sandboxed worker (edu.ingest) then decides the kind from the
  bytes and writes normalized.<jpg|png|pdf|txt>; its record goes to ingest.json with the display name, sha256,
  size and learner-facing warnings. Returns {id, kind, name, bytes, preview, warnings}; 415 for a kind that is never
  accepted, 422 for a refused file (with the reason). A refused upload leaves no files behind.
- The client filename is display text only (its last path segment, printable, <= 120 chars with its suffix kept);
  it never names a file.
- GET /api/uploads/{id}/preview serves only a re-encoded image, with nosniff; 404 for any other kind.
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from edu import config, ingest
from edu.api import Conn, User

log = logging.getLogger(__name__)

router = APIRouter()


def _display_name(name: str) -> str:
    """A shortened name keeps its suffix: edu.ingest accepts plain text by suffix."""
    base = "".join(ch for ch in re.split(r"[\\/]", name)[-1] if ch.isprintable()) or "upload"
    stem, suffix = os.path.splitext(base)
    return base if len(base) <= 120 else stem[:max(0, 120 - len(suffix))] + suffix[:120]


def view(upload_id: str, kind: str, name: str, size: int, warnings: list[str]) -> dict:
    """An upload as the client sees it: the POST response, and each file of an answer in edu.api.practice."""
    return {"id": upload_id, "kind": kind, "name": name, "bytes": size, "warnings": warnings,
            "preview": f"/api/uploads/{upload_id}/preview" if kind == "image" else None}


def _warnings(record: dict) -> list[str]:
    out = []
    if record.get("formulas_without_cached_value"):
        out.append(f"{record['formulas_without_cached_value']} formulas have no saved result (the file was written "
                   "by a program that does not calculate). Open and save it in Excel or Numbers so the grader sees "
                   "the values.")
    if record["kind"] == "pdf" and record["text_chars"] == 0:
        out.append("This PDF has no text layer, so it is graded from its page images.")
    return out


@router.post("/api/uploads")
async def upload(request: Request, conn: Conn, user: User, name: str = "") -> dict:
    limit = ingest.MAX_UPLOAD_BYTES
    too_big = f"Files can be at most {limit >> 20} MB."
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise HTTPException(413, too_big)
    upload_id = secrets.token_hex(8)
    folder = config.UPLOADS_DIR / upload_id
    folder.mkdir(parents=True)
    shown = _display_name(name)
    digest, size = hashlib.sha256(), 0
    try:
        with os.fdopen(os.open(folder / "orig", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, too_big)
                digest.update(chunk)
                f.write(chunk)
        if size == 0:
            raise HTTPException(422, "The file is empty.")
        record = await asyncio.to_thread(ingest.ingest, folder / "orig", shown, folder, "normalized")
    except ingest.Unsupported as e:
        shutil.rmtree(folder)
        raise HTTPException(415, str(e)) from None
    except ingest.UploadRejected as e:
        shutil.rmtree(folder)
        raise HTTPException(422, str(e)) from None
    except BaseException:
        shutil.rmtree(folder)
        raise
    record |= {"name": shown, "sha256": digest.hexdigest(), "bytes": size, "warnings": _warnings(record)}
    (folder / "ingest.json").write_text(json.dumps(record, indent=1))
    with conn:
        conn.execute(
            "INSERT INTO uploads (id, user_id, kind, mime, bytes, sha256, name, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (upload_id, user, record["kind"], record["media_type"], size, record["sha256"], shown, time.time()),
        )
    log.info("upload %s: %s %s, %d bytes, normalized in %.2f s", upload_id, record["kind"], shown, size,
             record["seconds"])
    return view(upload_id, record["kind"], shown, size, record["warnings"])


@router.get("/api/uploads/{upload_id}/preview")
async def preview(upload_id: str, conn: Conn, user: User) -> FileResponse:
    row = conn.execute("SELECT kind, mime FROM uploads WHERE id = ? AND user_id = ?", (upload_id, user)).fetchone()
    if row is None or row["kind"] != "image":
        raise HTTPException(404, "no preview for this upload")
    try:
        record = json.loads((config.UPLOADS_DIR / upload_id / "ingest.json").read_text())
    except FileNotFoundError:
        raise HTTPException(404, "not found") from None
    image_path = config.UPLOADS_DIR / upload_id / record["file"]
    if not image_path.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(image_path, media_type=row["mime"],
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})
