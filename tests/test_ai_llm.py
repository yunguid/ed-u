"""edu.llm against a stand-in `claude` executable on PATH: the real subprocess, env, parsing and logging paths."""

import asyncio
import base64
import json
import os
import stat
import sys
import textwrap
import time
from pathlib import Path

import pytest
from pydantic import BaseModel

from edu import config, grading, llm
from edu.schemas import Criterion, FinalQuestion, GradeOutput

FAKE_CLAUDE = textwrap.dedent(
    """\
    #!{python}
    import json, os, subprocess, sys, time
    record = {{"argv": sys.argv[1:], "env_keys": sorted(os.environ), "cwd": os.getcwd(),
               "cwd_entries": os.listdir("."), "stdin": sys.stdin.read(), "start": time.time()}}
    mode = os.environ["FAKE_CLAUDE_MODE"]
    if mode == "hang":
        child = subprocess.Popen(["sleep", "30"])
        open(os.environ["FAKE_CLAUDE_PIDFILE"], "w").write(str(child.pid))
        time.sleep(30)
    if mode == "slow":
        time.sleep(0.3)
    if sys.argv[sys.argv.index("--system-prompt") + 1] == "hold":
        deadline = time.time() + 30
        while not os.path.exists(os.environ["FAKE_CLAUDE_RELEASE"]) and time.time() < deadline:
            time.sleep(0.02)
    record["end"] = time.time()
    with open(os.environ["FAKE_CLAUDE_RECORD"], "a") as f:
        f.write(json.dumps(record) + "\\n")
    ok = {{"type": "result", "subtype": "success", "is_error": False, "stop_reason": "tool_use",
           "total_cost_usd": 0.0123, "num_turns": 2, "usage": {{"input_tokens": 5, "output_tokens": 7}},
           "structured_output": {{"title": "Primes", "items": [{{"text": "2", "correct": True}}]}}}}
    if mode == "crash":
        print("Error: something broke in the CLI", file=sys.stderr)
        sys.exit(3)
    if mode == "is_error":
        ok.update(is_error=True, subtype="error_during_execution", result="API Error: 529 overloaded")
    if mode == "no_structured":
        ok.pop("structured_output")
    if mode == "refusal":
        ok.update(stop_reason="refusal", structured_output=None, result="I can't help with that.")
    if mode == "invalid":
        ok["structured_output"] = {{"title": "Primes", "items": "not a list"}}
    if "FAKE_CLAUDE_OUTPUT" in os.environ:
        ok["structured_output"] = json.loads(os.environ["FAKE_CLAUDE_OUTPUT"])
    out = json.dumps(ok)
    if "--input-format" in sys.argv:
        out = json.dumps({{"type": "system", "subtype": "init"}}) + "\\n" + out
    print(out)
    """
)


class Item(BaseModel):
    text: str
    correct: bool


class Quiz(BaseModel):
    title: str
    items: list[Item]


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
    monkeypatch.setenv("FAKE_CLAUDE_PIDFILE", str(tmp_path / "child.pid"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-should-never-reach-the-child")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "token-should-never-reach-the-child")
    monkeypatch.setattr(config, "LLM_LOG", tmp_path / "data" / "llm_calls.jsonl")

    def calls() -> list[dict]:
        return [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []

    return calls


def _call(**kwargs):
    args = dict(label="test", system="sys prompt", prompt="make a quiz", schema=Quiz, lesson_id="L1")
    return asyncio.run(llm.structured(**{**args, **kwargs}))


def test_success_parses_model_strips_keys_and_logs(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    quiz = _call()
    assert quiz == Quiz(title="Primes", items=[Item(text="2", correct=True)])

    (call,) = fake_cli()
    assert "ANTHROPIC_API_KEY" not in call["env_keys"] and "ANTHROPIC_AUTH_TOKEN" not in call["env_keys"]
    assert call["cwd_entries"] == [] and Path(call["cwd"]).resolve() != Path.cwd().resolve()
    argv = call["argv"]
    assert argv[argv.index("--model") + 1] == config.MODEL
    assert argv[argv.index("--tools") + 1] == ""
    assert {"-p", "--safe-mode", "--no-session-persistence"} <= set(argv)
    assert argv[argv.index("--system-prompt") + 1] == "sys prompt"
    schema = json.loads(argv[argv.index("--json-schema") + 1])
    assert schema["$defs"]["Item"]["required"] == ["text", "correct"]
    assert call["stdin"] == "make a quiz"

    (entry,) = [json.loads(line) for line in config.LLM_LOG.read_text().splitlines()]
    assert entry["label"] == "test" and entry["lesson_id"] == "L1" and entry["ok"] is True
    assert entry["cost_usd"] == 0.0123 and entry["output_tokens"] == 7 and entry["error_kind"] is None


def test_prefix_images_attachments_and_prompt_go_in_one_order_with_the_prefix_cached(fake_cli, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    jpg = tmp_path / "frame.jpg"
    jpg.write_bytes(b"\xff\xd8 fake jpeg")
    pdf = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": "JVBERi0xLjc="}}
    sheet = {"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": "B15: =B14/B6 -> 2.67"},
             "title": "f1: model.xlsx"}
    _call(prefix="the whole lesson, word for word", images=[jpg], attachments=[pdf, sheet])
    call = fake_cli()[0]
    assert call["argv"][call["argv"].index("--input-format") + 1] == "stream-json"
    assert json.loads(call["stdin"])["message"]["content"] == [
        {"type": "text", "text": "the whole lesson, word for word", "cache_control": {"type": "ephemeral", "ttl": "1h"}},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.b64encode(b"\xff\xd8 fake jpeg").decode()}},
        pdf,
        sheet,
        {"type": "text", "text": "make a quiz"},
    ]
    (entry,) = [json.loads(line) for line in config.LLM_LOG.read_text().splitlines()]
    assert (entry["images"], entry["attachments"], entry["stream"], entry["ok"]) == (1, ["document", "document"], False, True)

    _call(prefix="the library outline")  # a prefix alone still goes first, as its own cached block
    content = json.loads(fake_cli()[1]["stdin"])["message"]["content"]
    assert [block.get("cache_control") for block in content] == [{"type": "ephemeral", "ttl": "1h"}, None]
    assert content[1] == {"type": "text", "text": "make a quiz"}


def test_three_learner_facing_calls_run_at_once(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "slow")

    async def many():
        await asyncio.gather(*[llm.structured(label="i", system="s", prompt="p", schema=Quiz, interactive=True)
                               for _ in range(5)])

    asyncio.run(many())
    spans = [(c["start"], c["end"]) for c in fake_cli()]
    peak = max(sum(1 for s, e in spans if s <= t < e) for t, _ in spans)
    assert len(spans) == 5 and peak == 3


def test_web_enables_only_search_and_fetch(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    _call(web=True)
    argv = fake_cli()[0]["argv"]
    assert argv[argv.index("--tools") + 1] == "WebSearch,WebFetch"
    assert argv[argv.index("--allowedTools") + 1] == "WebSearch WebFetch"


def test_images_go_through_stream_json(fake_cli, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    png = tmp_path / "frame.png"
    png.write_bytes(b"\x89PNG fake bytes")
    _call(images=[png])
    call = fake_cli()[0]
    assert call["argv"][call["argv"].index("--input-format") + 1] == "stream-json"
    message = json.loads(call["stdin"])
    image, text = message["message"]["content"]
    assert image["source"]["media_type"] == "image/png" and image["source"]["data"] == "iVBORyBmYWtlIGJ5dGVz"
    assert text == {"type": "text", "text": "make a quiz"}


@pytest.mark.parametrize(
    "mode, kind, detail",
    [
        ("crash", "cli_error", "something broke in the CLI"),
        ("is_error", "cli_error", "529 overloaded"),
        ("no_structured", "no_structured_output", "no structured_output"),
        ("refusal", "refusal", "can't help"),
        ("invalid", "no_structured_output", "failed validation"),
    ],
)
def test_error_kinds(fake_cli, monkeypatch, mode, kind, detail):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", mode)
    with pytest.raises(llm.LLMError) as err:
        _call()
    assert err.value.kind == kind
    assert detail in str(err.value)
    (entry,) = [json.loads(line) for line in config.LLM_LOG.read_text().splitlines()]
    assert entry["ok"] is False and entry["error_kind"] == kind


def test_missing_cli_is_a_cli_error(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(config, "LLM_LOG", tmp_path / "llm_calls.jsonl")
    with pytest.raises(llm.LLMError) as err:
        _call()
    assert err.value.kind == "cli_error" and "PATH" in str(err.value)
    (entry,) = [json.loads(line) for line in config.LLM_LOG.read_text().splitlines()]
    assert entry["ok"] is False and entry["error_kind"] == "cli_error"


def test_timeout_kills_the_whole_process_group(fake_cli, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "hang")
    started = time.monotonic()
    with pytest.raises(llm.LLMError) as err:
        _call(timeout_s=1.5)
    assert err.value.kind == "timeout"
    assert time.monotonic() - started < 10
    grandchild = int((tmp_path / "child.pid").read_text())
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(grandchild, 0)


def test_concurrency_is_bounded_by_the_semaphore(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "slow")
    monkeypatch.setattr(llm, "_SEMAPHORE", asyncio.Semaphore(2))

    async def many():
        await asyncio.gather(*[llm.structured(label="c", system="s", prompt="p", schema=Quiz) for _ in range(5)])

    asyncio.run(many())
    spans = [(c["start"], c["end"]) for c in fake_cli()]
    peak = max(sum(1 for s, e in spans if s <= t < e) for t, _ in spans)
    assert len(spans) == 5 and peak == 2


_QUESTION = FinalQuestion(
    question="Why does the chain rule multiply?", reference_answer="Rates multiply.",
    criteria=[Criterion(id="k1", kind="required", description="rates multiply", weight=1.0, critical=True)],
)
_VERDICT = {"id": "k1", "verdict": "met", "evidence_quote": "rates multiply", "rationale": "Stated."}


@pytest.mark.parametrize("call, output, schema", [
    (lambda: grading.grade(_QUESTION, "The rates multiply.", lesson_id="L1"),
     {"verdicts": [_VERDICT], "feedback": "Right."}, GradeOutput),
], ids=["grading"])
def test_learner_facing_calls_do_not_wait_for_lesson_calls_holding_every_slot(
        fake_cli, monkeypatch, tmp_path, call, output, schema):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    monkeypatch.setenv("FAKE_CLAUDE_RELEASE", str(tmp_path / "release"))
    monkeypatch.setenv("FAKE_CLAUDE_OUTPUT", json.dumps(output))
    monkeypatch.setattr(llm, "_SEMAPHORE", asyncio.Semaphore(config.LLM_CONCURRENCY))

    async def scenario():
        codegens = [
            asyncio.create_task(llm.structured(label="codegen", system="hold", prompt="p", schema=schema))
            for _ in range(config.LLM_CONCURRENCY)
        ]
        while not llm._SEMAPHORE.locked():
            await asyncio.sleep(0.01)
        try:
            await asyncio.wait_for(call(), 10)
            held = not any(t.done() for t in codegens)
        finally:
            (tmp_path / "release").touch()
        await asyncio.gather(*codegens)
        return held

    assert asyncio.run(scenario())
    first, *codegen_calls = fake_cli()
    assert len(codegen_calls) == config.LLM_CONCURRENCY
    assert first["end"] < min(c["end"] for c in codegen_calls)
