"""Structured calls to Claude through the Claude Code CLI (`claude -p`) on the user's Max login.

The API key is stripped from the child environment so the CLI uses the subscription, never the API.

Content order for every call with more than a plain prompt: [prefix (cache_control ephemeral, ttl 1h), images,
attachments, prompt], sent through `--input-format stream-json`. The prefix comes first so that it, and nothing
that varies per call, is what the cache stores; a 1 h TTL because a shorter TTL after the CLI's own 1 h
system-prompt cache is rejected.

`structured` returns one validated pydantic model; `stream_text` yields plain text as the model writes it.
"""

import asyncio
import base64
import json
import mimetypes
import os
import signal
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from edu import config

M = TypeVar("M", bound=BaseModel)

INTERACTIVE_CONCURRENCY = 3
_SEMAPHORE = asyncio.Semaphore(config.LLM_CONCURRENCY)
_INTERACTIVE_SEMAPHORE = asyncio.Semaphore(INTERACTIVE_CONCURRENCY)
_STRIPPED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
_TAIL_LINES = 20
_STREAM_LINE_LIMIT = 16 * 1024 * 1024  # stream-json lines carry whole messages; asyncio's default limit is 64 KiB


class LLMError(Exception):
    """A failed `claude -p` call; `kind` is timeout | cli_error | no_structured_output | refusal."""

    def __init__(self, kind: str, message: str, stderr_tail: str = ""):
        super().__init__(f"{kind}: {message}" + (f"\n--- stderr ---\n{stderr_tail}" if stderr_tail else ""))
        self.kind = kind
        self.stderr_tail = stderr_tail


def _tail(data: bytes) -> str:
    return "\n".join(data.decode(errors="replace").strip().splitlines()[-_TAIL_LINES:])


def _base_command(system: str, effort: str) -> list[str]:
    return [
        "claude", "-p",
        "--model", config.MODEL,
        "--effort", effort,
        "--safe-mode",
        "--no-session-persistence",
        "--system-prompt", system,
    ]


def _command(system: str, schema: type[BaseModel], effort: str, web: bool, stream: bool) -> list[str]:
    cmd = _base_command(system, effort) + ["--json-schema", json.dumps(schema.model_json_schema())]
    cmd += ["--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch WebFetch"] if web else ["--tools", ""]
    if stream:
        cmd += ["--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
    else:
        cmd += ["--output-format", "json"]
    return cmd


def _stdin(prompt: str, images: Sequence[Path], attachments: Sequence[dict], prefix: str | None) -> bytes:
    if not images and not attachments and prefix is None:
        return prompt.encode()
    return _user_message(prompt, images, attachments, prefix)


def _user_message(prompt: str, images: Sequence[Path], attachments: Sequence[dict], prefix: str | None) -> bytes:
    """One stream-json user message whose content follows the module's order."""
    content: list[dict] = []
    if prefix is not None:
        content.append({"type": "text", "text": prefix, "cache_control": {"type": "ephemeral", "ttl": "1h"}})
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


def _child_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in _STRIPPED_ENV}


async def _run(cmd: list[str], stdin: bytes, timeout_s: float) -> tuple[int, bytes, bytes]:
    with tempfile.TemporaryDirectory(prefix="edu-llm-") as cwd:
        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=cwd, env=_child_env(), start_new_session=True,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(stdin), timeout_s)
        except BaseException:
            await _kill(proc)
            raise
    return proc.returncode, stdout, stderr


async def _kill(proc: asyncio.subprocess.Process) -> None:
    """Kill the CLI and everything it started (its own process group), then reap it."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    await proc.wait()


def _log(record: dict) -> None:
    config.LLM_LOG.parent.mkdir(parents=True, exist_ok=True)
    with config.LLM_LOG.open("a") as f:
        f.write(json.dumps(record) + "\n")


def _check_result(label: str, event: dict | None, code: int | None, stderr: bytes) -> None:
    """Raise the LLMError a missing, refused or failed result event stands for."""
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


def _log_call(record: dict, event: dict | None, started: float) -> None:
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


async def structured(
    *,
    label: str,
    system: str,
    prompt: str,
    schema: type[M],
    effort: str = "high",
    images: Sequence[Path] = (),
    attachments: Sequence[dict] = (),
    prefix: str | None = None,
    web: bool = False,
    timeout_s: float = 900,
    lesson_id: str | None = None,
    interactive: bool = False,
) -> M:
    """Run one `claude -p` call whose output must validate against `schema`; return the parsed model.

    `prefix` is text that stays the same across calls (a lesson, a library), sent first as a cached block.
    `attachments` are ready-made content blocks placed after `images` and before the prompt: {"type": "image", ...},
    {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", ...}} or a text document
    ({"type": "document", "source": {"type": "text", ...}, "title": ...}).

    Calls share a semaphore of config.LLM_CONCURRENCY. interactive=True is for a call a learner is waiting on
    (grading, placement, the tutor): it takes a slot from its own semaphore of INTERACTIVE_CONCURRENCY instead, so it never queues
    behind lesson generation.
    """
    stream = bool(images or attachments) or prefix is not None
    cmd = _command(system, schema, effort, web, stream)
    stdin = _stdin(prompt, images, attachments, prefix)
    record: dict = {"label": label, "lesson_id": lesson_id, "effort": effort, "web": web, "images": len(images),
                    "attachments": [a["type"] for a in attachments], "stream": False}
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
            _check_result(label, event, code, stderr)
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
            _log_call(record, event, started)


async def stream_text(
    *,
    label: str,
    system: str,
    prefix: str | None,
    prompt: str,
    images: Sequence[Path] = (),
    effort: str = "low",
    interactive: bool = True,
    timeout_s: float = 120,
    lesson_id: str | None = None,
) -> AsyncIterator[str]:
    """Run one `claude -p` call without a schema and yield its answer text as the model writes it (text_delta
    chunks; thinking is not yielded). Content order and semaphores as in `structured`.

    Usage and duration come from the final result event and are logged like `structured` with "stream": true. A
    refusal or failed result raises LLMError after the text already yielded; `timeout_s` bounds the whole call.
    Closing or cancelling the iterator kills the CLI's process group.
    """
    cmd = _base_command(system, effort) + [
        "--tools", "",
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--include-partial-messages",
        "--verbose",
    ]
    stdin = _user_message(prompt, images, (), prefix)
    record: dict = {"label": label, "lesson_id": lesson_id, "effort": effort, "web": False, "images": len(images),
                    "attachments": [], "stream": True}
    async with _INTERACTIVE_SEMAPHORE if interactive else _SEMAPHORE:
        started = time.monotonic()
        record["ts"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        event: dict | None = None

        async def within_timeout(step: Awaitable):
            try:
                return await asyncio.wait_for(step, max(0.0, started + timeout_s - time.monotonic()))
            except TimeoutError:
                raise LLMError("timeout", f"{label}: no result within {timeout_s:.0f} s") from None

        try:
            with tempfile.TemporaryDirectory(prefix="edu-llm-") as cwd:
                try:
                    proc = await asyncio.create_subprocess_exec(
                        *cmd, cwd=cwd, env=_child_env(), start_new_session=True, limit=_STREAM_LINE_LIMIT,
                        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    )
                except OSError as e:
                    raise LLMError(
                        "cli_error", f"{label}: cannot start the claude CLI ({e}); is `claude` on this process's PATH?"
                    ) from None
                stderr_task = asyncio.create_task(proc.stderr.read())
                try:
                    try:
                        proc.stdin.write(stdin)
                        await within_timeout(proc.stdin.drain())
                        proc.stdin.close()
                    except (BrokenPipeError, ConnectionResetError):
                        pass  # the CLI exited early; its missing result event and stderr say why
                    while line := await within_timeout(proc.stdout.readline()):
                        try:
                            message = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(message, dict):
                            continue
                        if message.get("type") == "result":
                            event = message
                        elif message.get("type") == "stream_event":
                            delta = message.get("event", {}).get("delta", {})
                            if delta.get("type") == "text_delta" and delta.get("text"):
                                yield delta["text"]
                    await within_timeout(proc.wait())
                finally:
                    if proc.returncode is None:
                        await _kill(proc)
                    stderr = await stderr_task
            _check_result(label, event, proc.returncode, stderr)
            record.update(ok=True, error_kind=None)
        except LLMError as e:
            record.update(ok=False, error_kind=e.kind)
            raise
        except (asyncio.CancelledError, GeneratorExit):
            record.update(ok=False, error_kind="cancelled")
            raise
        except BaseException as e:
            record.update(ok=False, error_kind=type(e).__name__)
            raise
        finally:
            _log_call(record, event, started)
