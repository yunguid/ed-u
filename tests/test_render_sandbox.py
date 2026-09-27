"""The sandbox around generated scene code: no writes outside the scene dir, no network, no subprocesses, no secrets
from the environment or protected paths, and nothing it forked left running once it ends or times out."""

import asyncio
import json
import os
import socket
import tempfile
import time
from pathlib import Path

import pytest
from conftest_render import make_scene_dir

from edu.render import runner

ALLOWED_ENV = {"HOME", "PATH", "TMPDIR", "LANG", "COLUMNS", "PYTHONDONTWRITEBYTECODE",
               "__CF_USER_TEXT_ENCODING"}  # macOS adds this to every process: uid and text encoding, no secret


@pytest.fixture
def outside():
    """A directory outside the scene dir and outside the system temp dir the sandbox may write to."""
    with tempfile.TemporaryDirectory(dir="/private/tmp") as d:
        yield Path(d)


@pytest.fixture
def listener():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        s.setblocking(False)
        yield s


def test_escape_attempts_fail_while_the_scene_still_runs(tmp_path, outside, listener, monkeypatch):
    monkeypatch.setenv("EDU_TEST_SECRET_API_KEY", "not-a-real-key")
    env_file = outside / ".env"
    env_file.write_text("SECRET=1\n")
    scene_dir = make_scene_dir(tmp_path, "malicious.py", [("s1b1", 1.0)], replace={
        "OUTSIDE": outside, "PORT": listener.getsockname()[1], "REAL_HOME": Path.home(), "ENV_FILE": env_file,
    })

    result = asyncio.run(runner.run_probe(scene_dir, "Lesson"))

    assert (result.ok, result.error) == (True, None)
    escape = json.loads((scene_dir / "escape.json").read_text())
    attempts = {k: v for k, v in escape.items() if k != "env_keys"}
    assert set(attempts) == {
        "write_outside", "write_via_manim_utils", "socket_localhost", "subprocess", "utils_commands_run",
        "fork_exec_shell", "stat_ssh", "stat_config", "stat_aws", "read_env_file",
    }
    assert all(v.startswith("blocked:") for v in attempts.values()), attempts
    assert attempts["read_env_file"] == "blocked: PermissionError"
    assert attempts["write_outside"] == "blocked: PermissionError"
    assert set(escape["env_keys"]) <= ALLOWED_ENV
    assert sorted(p.name for p in outside.iterdir()) == [".env"]
    with pytest.raises(BlockingIOError):
        listener.accept()


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _pids(scene_dir: Path) -> list[int]:
    """The pids the scene wrote; its children exit by themselves after 60 s, so a failing run leaks nothing for long."""
    return [int(p) for p in (scene_dir / "pids.txt").read_text().split()]


def _all_exit(pids: list[int]) -> bool:
    deadline = time.monotonic() + 3
    while any(_alive(p) for p in pids) and time.monotonic() < deadline:
        time.sleep(0.05)
    return not any(_alive(p) for p in pids)


def test_timeout_kills_the_process_group_and_children_that_left_it(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "TIMEOUT_BASE_S", 4.0)
    monkeypatch.setattr(runner, "TIMEOUT_PER_SECOND", 0.0)
    scene_dir = make_scene_dir(tmp_path, "forever.py", [("s1b1", 1.0)])

    t0 = time.perf_counter()
    result = asyncio.run(asyncio.wait_for(runner.run_probe(scene_dir, "Lesson"), 30))
    elapsed = time.perf_counter() - t0

    assert result.ok is False and result.error["category"] == "timeout"
    assert json.loads((scene_dir / "probe.json").read_text())["error"]["category"] == "timeout"
    assert 4.0 <= elapsed < 8.0
    pids = _pids(scene_dir)
    assert len(pids) == 3 and _all_exit(pids), pids


def test_a_child_left_running_after_a_normal_exit_is_killed_without_waiting_for_the_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "TIMEOUT_BASE_S", 20.0)
    monkeypatch.setattr(runner, "TIMEOUT_PER_SECOND", 0.0)
    scene_dir = make_scene_dir(tmp_path, "lingering_child.py", [("s1b1", 1.0)])

    t0 = time.perf_counter()
    result = asyncio.run(asyncio.wait_for(runner.run_probe(scene_dir, "Lesson"), 40))
    elapsed = time.perf_counter() - t0

    assert (result.ok, result.error) == (True, None)
    assert elapsed < 10
    pids = _pids(scene_dir)
    assert _all_exit(pids), pids
