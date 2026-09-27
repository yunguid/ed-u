"""edu.llm.stream_text against a stand-in `claude` on PATH that speaks the CLI's stream-json output."""

import asyncio
import base64
import json
import os
import stat
import sys
import textwrap
import time

import pytest

from edu import config, llm

FAKE_CLAUDE = textwrap.dedent(
    """\
    #!{python}
    import json, os, subprocess, sys, time
    mode = os.environ["FAKE_CLAUDE_MODE"]
    record = {{"argv": sys.argv[1:], "env_keys": sorted(os.environ), "stdin": sys.stdin.read()}}
    with open(os.environ["FAKE_CLAUDE_RECORD"], "a") as f:
        f.write(json.dumps(record) + "\\n")

    def emit(event):
        print(json.dumps(event), flush=True)

    def delta(kind, **fields):
        emit({{"type": "stream_event", "event": {{"type": "content_block_delta", "index": 0,
                                                 "delta": {{"type": kind, **fields}}}}}})

    if mode == "crash":
        print("Error: the CLI broke", file=sys.stderr)
        sys.exit(3)
    emit({{"type": "system", "subtype": "init", "tools": [], "padding": "x" * int(os.environ.get("FAKE_PAD", "0"))}})
    delta("thinking_delta", thinking="")
    delta("text_delta", text="The rule")
    open(os.environ["FAKE_CLAUDE_MARK"], "w").write(str(time.time()))
    if mode in ("hang", "slow"):
        child = subprocess.Popen(["sleep", "30"])
        open(os.environ["FAKE_CLAUDE_PIDFILE"], "w").write(str(child.pid))
        time.sleep(30 if mode == "hang" else 0.5)
    delta("text_delta", text=" is about the circle.")
    delta("text_delta", text="\\n[[see:s3b5]]")
    emit({{"type": "assistant", "message": {{"content": [{{"type": "text", "text": "The rule ..."}}]}}}})
    result = {{"type": "result", "subtype": "success", "is_error": False, "stop_reason": "end_turn",
              "total_cost_usd": 0.06, "num_turns": 1,
              "usage": {{"input_tokens": 2, "cache_read_input_tokens": 4168, "cache_creation_input_tokens": 2947,
                        "output_tokens": 436}}}}
    if mode == "refusal":
        result.update(stop_reason="refusal", result="I can't help with that.")
    if mode == "is_error":
        result.update(is_error=True, subtype="error_during_execution", result="API Error: 529 overloaded")
    if mode != "no_result":
        emit(result)
    """
)


@pytest.fixture
def fake_cli(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "claude"
    script.write_text(FAKE_CLAUDE.format(python=sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    record = tmp_path / "record.jsonl"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    monkeypatch.setenv("FAKE_CLAUDE_MARK", str(tmp_path / "first_delta_at"))
    monkeypatch.setenv("FAKE_CLAUDE_PIDFILE", str(tmp_path / "child.pid"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-should-never-reach-the-child")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "token-should-never-reach-the-child")
    return tmp_path


def _calls(tmp_path) -> list[dict]:
    return [json.loads(line) for line in (tmp_path / "record.jsonl").read_text().splitlines()]


def _log() -> list[dict]:
    return [json.loads(line) for line in config.LLM_LOG.read_text().splitlines()]


def _args(**kwargs) -> dict:
    return {"label": "tutor", "system": "be brief", "prefix": "the lesson", "prompt": "the question",
            "lesson_id": "L1"} | kwargs


async def _collect(**kwargs) -> list[str]:
    return [chunk async for chunk in llm.stream_text(**_args(**kwargs))]


def _gone(pid: int) -> bool:
    """True once the process no longer exists (a killed orphan is reaped by launchd shortly after)."""
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.02)
    return False


def test_yields_only_text_deltas_and_logs_the_call_as_a_stream(fake_cli, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    jpg = tmp_path / "frame.jpg"
    jpg.write_bytes(b"\xff\xd8 fake jpeg")
    chunks = asyncio.run(_collect(images=[jpg]))
    assert chunks == ["The rule", " is about the circle.", "\n[[see:s3b5]]"]

    (call,) = _calls(fake_cli)
    argv = call["argv"]
    assert "ANTHROPIC_API_KEY" not in call["env_keys"] and "ANTHROPIC_AUTH_TOKEN" not in call["env_keys"]
    assert argv[argv.index("--input-format") + 1] == "stream-json"
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert {"--include-partial-messages", "--verbose", "--safe-mode", "--no-session-persistence"} <= set(argv)
    assert "--json-schema" not in argv and argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--effort") + 1] == "low" and argv[argv.index("--system-prompt") + 1] == "be brief"
    assert json.loads(call["stdin"])["message"]["content"] == [
        {"type": "text", "text": "the lesson", "cache_control": {"type": "ephemeral", "ttl": "1h"}},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.b64encode(b"\xff\xd8 fake jpeg").decode()}},
        {"type": "text", "text": "the question"},
    ]
    (entry,) = _log()
    assert (entry["label"], entry["lesson_id"], entry["stream"], entry["ok"], entry["images"]) == (
        "tutor", "L1", True, True, 1)
    assert (entry["cache_read_input_tokens"], entry["cache_creation_input_tokens"], entry["output_tokens"]) == (
        4168, 2947, 436)


def test_a_bare_prompt_is_still_sent_as_a_stream_json_message(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    asyncio.run(_collect(prefix=None))
    assert json.loads(_calls(fake_cli)[0]["stdin"])["message"]["content"] == [{"type": "text", "text": "the question"}]


def test_text_is_yielded_while_the_cli_is_still_writing(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "slow")  # 0.5 s between the first delta and the rest

    async def first_chunk_delay() -> float:
        async for _ in llm.stream_text(**_args()):
            return time.time() - float((fake_cli / "first_delta_at").read_text())

    assert asyncio.run(first_chunk_delay()) < 0.3


def test_an_interactive_call_does_not_wait_for_background_calls(fake_cli, monkeypatch):
    # Every background slot busy (lesson codegen runs 206-402 s per scene): a tutor question still gets its answer.
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")

    async def ask_while_background_is_full() -> list[str]:
        for _ in range(config.LLM_CONCURRENCY):
            await llm._SEMAPHORE.acquire()
        try:
            return await asyncio.wait_for(_collect(interactive=True), 10)
        finally:
            for _ in range(config.LLM_CONCURRENCY):
                llm._SEMAPHORE.release()

    assert asyncio.run(ask_while_background_is_full())[0] == "The rule"


@pytest.mark.parametrize(
    "mode, kind, detail, chunks",
    [
        ("refusal", "refusal", "can't help", 3),
        ("is_error", "cli_error", "529 overloaded", 3),
        ("no_result", "cli_error", "without a result event", 3),
        ("crash", "cli_error", "the CLI broke", 0),
    ],
)
def test_failures_raise_after_the_text_already_yielded(fake_cli, monkeypatch, mode, kind, detail, chunks):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", mode)
    got: list[str] = []

    async def run():
        async for chunk in llm.stream_text(**_args()):
            got.append(chunk)

    with pytest.raises(llm.LLMError) as err:
        asyncio.run(run())
    assert err.value.kind == kind and detail in str(err.value) and len(got) == chunks
    (entry,) = _log()
    assert entry["ok"] is False and entry["error_kind"] == kind and entry["stream"] is True


def test_closing_the_stream_early_kills_the_cli_and_its_children(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "hang")

    async def read_one_then_close():
        stream = llm.stream_text(**_args())
        assert await anext(stream) == "The rule"
        while not (fake_cli / "child.pid").exists():
            await asyncio.sleep(0.02)
        started = time.monotonic()
        await stream.aclose()
        return time.monotonic() - started

    assert asyncio.run(read_one_then_close()) < 2
    assert _gone(int((fake_cli / "child.pid").read_text()))
    (entry,) = _log()
    assert entry["ok"] is False and entry["error_kind"] == "cancelled"


def test_timeout_bounds_the_whole_call_and_kills_the_cli(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "hang")
    started = time.monotonic()
    with pytest.raises(llm.LLMError) as err:
        asyncio.run(_collect(timeout_s=1))
    assert err.value.kind == "timeout" and time.monotonic() - started < 3
    assert _gone(int((fake_cli / "child.pid").read_text()))


def test_reads_event_lines_longer_than_asyncios_default_limit(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    monkeypatch.setenv("FAKE_PAD", str(300_000))
    assert asyncio.run(_collect())[0] == "The rule"
