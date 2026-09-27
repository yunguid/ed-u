"""SSE over a real uvicorn server (TestClient buffers whole responses, so it cannot read an endless stream)."""

import http.client
import json
import threading
import time

import pytest
import uvicorn

from edu.server import create_app


@pytest.fixture
def port(ai):
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while not server.started:
        assert time.monotonic() < deadline, "uvicorn did not start"
        time.sleep(0.01)
    yield server.servers[0].sockets[0].getsockname()[1]
    server.should_exit = True
    thread.join(5)


def open_stream(port: int, headers: dict[str, str] | None = None) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", "/api/events", headers=headers or {})
    return conn, conn.getresponse()


def read_events(stream: http.client.HTTPResponse, n: int) -> list[dict]:
    events, current = [], {}
    while len(events) < n:
        line = stream.readline().decode().rstrip("\r\n")
        if line.startswith("data: "):
            current["data"] = json.loads(line.removeprefix("data: "))
        elif line.startswith("id: "):
            current["id"] = int(line.removeprefix("id: "))
        elif line == "" and current:
            events.append(current)
            current = {}
    return events


def test_events_stream_live_and_replay_after_last_event_id(port):
    conn, stream = open_stream(port)
    assert stream.status == 200 and stream.getheader("content-type").startswith("text/event-stream")
    api = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"content-type": "application/json"}
    api.request("POST", "/api/nodes", body=json.dumps({"title": "Chain rule"}), headers=headers)
    node_id = json.loads(api.getresponse().read())["id"]
    api.request("POST", f"/api/nodes/{node_id}/lesson", headers=headers)
    started = json.loads(api.getresponse().read())

    live = read_events(stream, 5)
    assert [(e["data"]["type"], e["data"].get("job_id"), e["data"]["status"]) for e in live] == [
        ("job", started["job_id"], "start"),
        ("job", started["job_id"], "progress"),
        ("lesson", None, "start"),
        ("lesson", None, "done"),
        ("job", started["job_id"], "done"),
    ]
    assert {e["data"]["lesson_id"] for e in live} == {started["lesson_id"]}
    ids = [e["id"] for e in live]
    assert ids == sorted(set(ids))
    assert all(isinstance(e["data"]["ts"], float) for e in live)
    conn.close()

    conn, stream = open_stream(port, {"Last-Event-ID": str(ids[0])})
    assert read_events(stream, 4) == live[1:]
    conn.close()
    api.close()
