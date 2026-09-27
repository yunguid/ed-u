"""Structured calls to Claude through the Claude Code CLI (`claude -p`) on the user's Max login.

The API key is stripped from the child environment so the CLI uses the subscription, never the API.
"""

import asyncio
import base64
import json
import mimetypes
import os
import signal
import tempfile
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from edu import config

M = TypeVar("M", bound=BaseModel)

INTERACTIVE_CONCURRENCY = 2
_SEMAPHORE = asyncio.Semaphore(config.LLM_CONCURRENCY)
_INTERACTIVE_SEMAPHORE = asyncio.Semaphore(INTERACTIVE_CONCURRENCY)
_STRIPPED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
_TAIL_LINES = 20


class LLMError(Exception):
    """A failed `claude -p` call; `kind` is timeout | cli_error | no_structured_output | refusal."""

    def __init__(self, kind: str, message: str, stderr_tail: str = ""):
        super().__init__(f"{kind}: {message}" + (f"\n--- stderr ---\n{stderr_tail}" if stderr_tail else ""))
        self.kind = kind
        self.stderr_tail = stderr_tail


def _tail(data: bytes) -> str:
    return "\n".join(data.decode(errors="replace").strip().splitlines()[-_TAIL_LINES:])


def _command(system: str, schema: type[BaseModel], effort: str, web: bool, stream: bool) -> list[str]:
    cmd = [
        "claude", "-p",
        "--model", config.MODEL,
        "--effort", effort,
        "--safe-mode",
        "--no-session-persistence",
        "--system-prompt", system,
        "--json-schema", json.dumps(schema.model_json_schema()),
    ]
    cmd += ["--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch WebFetch"] if web else ["--tools", ""]
    if stream:
        cmd += ["--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
    else:
        cmd += ["--output-format", "json"]
    return cmd


def _stdin(prompt: str, images: Sequence[Path], attachments: Sequence[dict] = ()) -> bytes:
    if not images and not attachments:
        return prompt.encode()
    content: list[dict] = []
    for path in images:
        media_type = mimetypes.guess_type(path.name)[0] or "image/png"
        data = base64.b64encode(Path(path).read_bytes()).decode()
        content.append({"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}})
    content.extend(attachments)
    content.append({"type": "text", "text": prompt})
    return (json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n").encode()


def _result_event(stdout: bytes, stream: bool) -> dict | None:
    text = stdout.decode(errors="replace")
    lines = text.splitlines() if stream else [text]
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return event
    return None


async def _run(cmd: list[str], stdin: bytes, timeout_s: float) -> tuple[int, bytes, bytes]:
    env = {k: v for k, v in os.environ.items() if k not in _STRIPPED_ENV}
    with tempfile.TemporaryDirectory(prefix="edu-llm-") as cwd:
        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=cwd, env=env, start_new_session=True,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(stdin), timeout_s)
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
            raise
    return proc.returncode, stdout, stderr


def _log(record: dict) -> None:
    config.LLM_LOG.parent.mkdir(parents=True, exist_ok=True)
    with config.LLM_LOG.open("a") as f:
        f.write(json.dumps(record) + "\n")


async def structured(
    *,
    label: str,
    system: str,
    prompt: str,
    schema: type[M],
    effort: str = "high",
    images: Sequence[Path] = (),
    attachments: Sequence[dict] = (),
    web: bool = False,
    timeout_s: float = 900,
    lesson_id: str | None = None,
    interactive: bool = False,
) -> M:
    """Run one `claude -p` call whose output must validate against `schema`; return the parsed model.

    `attachments` are ready-made content blocks placed after `images` and before the prompt: {"type": "image", ...},
    {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", ...}} or a text document
    ({"type": "document", "source": {"type": "text", ...}, "title": ...}). All three pass through claude -p
    --input-format stream-json (measured).

    Calls share a semaphore of config.LLM_CONCURRENCY. interactive=True is for a call a learner is waiting on
    (grading): it takes a slot from its own semaphore of INTERACTIVE_CONCURRENCY instead, so it never queues
    behind lesson generation.
    """
    stream = bool(images or attachments)
    cmd = _command(system, schema, effort, web, stream)
    stdin = _stdin(prompt, images, attachments)
    record: dict = {"label": label, "lesson_id": lesson_id, "effort": effort, "web": web, "images": len(images),
                    "attachments": [a["type"] for a in attachments]}
    async with _INTERACTIVE_SEMAPHORE if interactive else _SEMAPHORE:
        started = time.monotonic()
        record["ts"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        event: dict | None = None
        try:
            try:
                code, stdout, stderr = await _run(cmd, stdin, timeout_s)
            except TimeoutError:
                raise LLMError("timeout", f"{label}: no result within {timeout_s:.0f} s") from None
            except OSError as e:
                raise LLMError(
                    "cli_error", f"{label}: cannot start the claude CLI ({e}); is `claude` on this process's PATH?"
                ) from None
            event = _result_event(stdout, stream)
            if event is None:
                raise LLMError("cli_error", f"{label}: claude exited {code} without a result event", _tail(stderr))
            if event.get("stop_reason") == "refusal":
                raise LLMError("refusal", f"{label}: the model refused: {str(event.get('result'))[:500]}")
            if event.get("is_error") or event.get("subtype") != "success":
                raise LLMError(
                    "cli_error",
                    f"{label}: subtype={event.get('subtype')} api_error_status={event.get('api_error_status')} "
                    f"result={str(event.get('result'))[:500]}",
                    _tail(stderr),
                )
            output = event.get("structured_output")
            if output is None:
                raise LLMError("no_structured_output", f"{label}: result had no structured_output", _tail(stderr))
            try:
                parsed = schema.model_validate(output)
            except ValidationError as e:
                raise LLMError("no_structured_output", f"{label}: structured_output failed validation: {e}") from None
            record.update(ok=True, error_kind=None)
            return parsed
        except LLMError as e:
            record.update(ok=False, error_kind=e.kind)
            raise
        except asyncio.CancelledError:
            record.update(ok=False, error_kind="cancelled")
            raise
        except BaseException as e:
            record.update(ok=False, error_kind=type(e).__name__)
            raise
        finally:
            usage = (event or {}).get("usage") or {}
            record.update(
                duration_s=round(time.monotonic() - started, 2),
                cost_usd=(event or {}).get("total_cost_usd"),
                input_tokens=usage.get("input_tokens"),
                cache_read_input_tokens=usage.get("cache_read_input_tokens"),
                cache_creation_input_tokens=usage.get("cache_creation_input_tokens"),
                output_tokens=usage.get("output_tokens"),
                num_turns=(event or {}).get("num_turns"),
            )
            _log(record)
