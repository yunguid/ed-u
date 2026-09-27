"""edu.llm.structured plus `attachments`: arbitrary content blocks (image, base64 PDF document, text document)
placed before the prompt. The proposed repo change is the same few lines inside edu.llm
(scratch patch/edu_llm_attachments.patch).

Uses edu.llm's own helpers, so the CLI flags, env stripping, semaphores and llm_calls.jsonl logging are identical.
Set EDU_DATA to a scratch dir before importing, or the log lands in the repo's data/.
"""

import asyncio
import base64
import json
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from edu import llm
from edu.llm import LLMError, _command, _log, _result_event, _run, _tail

M = TypeVar("M", bound=BaseModel)


def image_block(path: Path, media_type: str) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                        "data": base64.b64encode(path.read_bytes()).decode()}}


def pdf_block(path: Path, title: str) -> dict:
    return {"type": "document", "title": title, "source": {"type": "base64", "media_type": "application/pdf",
                                                           "data": base64.b64encode(path.read_bytes()).decode()}}


def text_block(text: str, title: str) -> dict:
    return {"type": "document", "title": title, "source": {"type": "text", "media_type": "text/plain", "data": text}}


def _stdin(prompt: str, attachments: Sequence[dict]) -> bytes:
    if not attachments:
        return prompt.encode()
    content = [*attachments, {"type": "text", "text": prompt}]
    return (json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n").encode()


async def structured(*, label: str, system: str, prompt: str, schema: type[M], effort: str = "high",
                     attachments: Sequence[dict] = (), web: bool = False, timeout_s: float = 900,
                     lesson_id: str | None = None, interactive: bool = False) -> tuple[M, dict]:
    """Like edu.llm.structured; also returns the usage record (duration, tokens) for the trials."""
    stream = bool(attachments)
    cmd = _command(system, schema, effort, web, stream)
    stdin = _stdin(prompt, attachments)
    kinds = [a["type"] + (":" + a["source"]["media_type"] if a["type"] == "document" else "") for a in attachments]
    record: dict = {"label": label, "lesson_id": lesson_id, "effort": effort, "web": web, "attachments": kinds,
                    "stdin_bytes": len(stdin)}
    async with llm._INTERACTIVE_SEMAPHORE if interactive else llm._SEMAPHORE:
        started = time.monotonic()
        record["ts"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        event: dict | None = None
        try:
            try:
                code, stdout, stderr = await _run(cmd, stdin, timeout_s)
            except TimeoutError:
                raise LLMError("timeout", f"{label}: no result within {timeout_s:.0f} s") from None
            event = _result_event(stdout, stream)
            if event is None:
                raise LLMError("cli_error", f"{label}: claude exited {code} without a result event", _tail(stderr))
            if event.get("stop_reason") == "refusal":
                raise LLMError("refusal", f"{label}: the model refused: {str(event.get('result'))[:500]}")
            if event.get("is_error") or event.get("subtype") != "success":
                raise LLMError("cli_error", f"{label}: subtype={event.get('subtype')} result={str(event.get('result'))[:500]}",
                               _tail(stderr))
            output = event.get("structured_output")
            if output is None:
                raise LLMError("no_structured_output", f"{label}: result had no structured_output", _tail(stderr))
            try:
                parsed = schema.model_validate(output)
            except ValidationError as e:
                raise LLMError("no_structured_output", f"{label}: structured_output failed validation: {e}") from None
            record.update(ok=True, error_kind=None)
            return parsed, record
        except BaseException as e:
            record.update(ok=False, error_kind=getattr(e, "kind", type(e).__name__))
            raise
        finally:
            usage = (event or {}).get("usage") or {}
            record.update(duration_s=round(time.monotonic() - started, 2), cost_usd=(event or {}).get("total_cost_usd"),
                          input_tokens=usage.get("input_tokens"),
                          cache_read_input_tokens=usage.get("cache_read_input_tokens"),
                          cache_creation_input_tokens=usage.get("cache_creation_input_tokens"),
                          output_tokens=usage.get("output_tokens"), num_turns=(event or {}).get("num_turns"))
            _log(record)


def run(coro):
    return asyncio.run(coro)
