"""Hardening tests for db, store, library, tts, narration, ingest, uploads API, and cli."""

import asyncio
import concurrent.futures
import io
import math
import sqlite3
import struct
import subprocess
import sys
import wave
import zipfile
from contextlib import closing
from pathlib import Path

import openpyxl
import pytest
from openpyxl.worksheet.formula import ArrayFormula

from edu import cli, config, db, ingest, narration, store, tts
from edu.jobs import JobManager, JobsLocked
from edu.library import BM25, Library, Node, _stem, content_tokens
from edu.store import Conflict, NotFound

U = db.LOCAL_USER
FIX = Path(__file__).resolve().parent / "fixtures" / "uploads"

EXPECTED_NEW_INDEXES = {
    "placements_status",
    "nodes_placement",
    "links_placement",
    "lessons_active",
    "uploads_user",
    "attempts_status",
    "set_results_user_passed",
}


# ---------------------------------------------------------------- db.py


def test_db_indexes_pragmas_and_query_plans(data_dir):
    with closing(db.connect()) as conn:
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000

        indexes = {
            r["name"]: r["sql"]
            for r in conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'index'")
            if r["sql"] is not None
        }
        assert EXPECTED_NEW_INDEXES <= set(indexes)
        assert "WHERE status IN ('queued', 'running')" in indexes["lessons_active"]

        for sql, params in (
            ("SELECT id FROM nodes WHERE placement_id = ?", (1,)),
            ("SELECT id FROM links WHERE placement_id = ?", (1,)),
            ("SELECT id FROM placements WHERE status = 'locating'", ()),
            ("SELECT id FROM attempts WHERE status = 'grading'", ()),
            ("SELECT id FROM uploads WHERE user_id = ?", (1,)),
            ("SELECT set_id FROM set_results WHERE user_id = ? AND passed = 1", (1,)),
            ("SELECT id FROM lessons WHERE status IN ('queued', 'running')", ()),
        ):
            plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, params))
            assert "USING INDEX" in plan or "USING COVERING INDEX" in plan, (sql, plan)


def test_db_adds_missing_indexes_on_existing_v2_database(tmp_path):
    path = tmp_path / "data" / "edu.sqlite"
    with closing(db.connect(path)) as conn:
        store.create_node(conn, U, "Preserved")
        with conn:
            for name in EXPECTED_NEW_INDEXES:
                conn.execute(f"DROP INDEX {name}")
        remaining = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        assert EXPECTED_NEW_INDEXES.isdisjoint(remaining)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION

    with closing(db.connect(path)) as conn:
        recreated = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        assert EXPECTED_NEW_INDEXES <= recreated
        titles = [r[0] for r in conn.execute("SELECT title FROM nodes")]
        assert titles == ["Preserved"]


def test_db_refuses_newer_schema_version_without_writing_to_it(tmp_path):
    path = tmp_path / "data" / "edu.sqlite"
    path.parent.mkdir()
    future = sqlite3.connect(path)
    future.execute("PRAGMA user_version = 99")
    future.commit()
    future.close()
    before = path.read_bytes()

    with pytest.raises(RuntimeError, match=r"version 99.*newer than supported version 2"):
        db.connect(path)
    assert path.read_bytes() == before
    assert sorted(p.name for p in path.parent.iterdir()) == ["edu.sqlite"]


def test_db_skips_wal_write_pragma_when_already_in_wal_mode(tmp_path, monkeypatch):
    path = tmp_path / "data" / "edu.sqlite"
    db.connect(path).close()

    executed: list[str] = []
    real_connect = sqlite3.connect

    def traced_connect(*args, **kwargs):
        c = real_connect(*args, **kwargs)
        c.set_trace_callback(executed.append)
        return c

    monkeypatch.setattr(sqlite3, "connect", traced_connect)
    with closing(db.connect(path)):
        pass
    assert any("PRAGMA journal_mode" in q for q in executed)
    assert not any("PRAGMA journal_mode = WAL" in q for q in executed)


# ---------------------------------------------------------------- store.py


def test_undo_ops_refuses_when_original_parent_was_deleted_or_moved_into_subtree(conn):
    p = store.create_node(conn, U, "Original Parent")
    child = store.create_node(conn, U, "Child", parent_id=p)
    other = store.create_node(conn, U, "Other")
    pid = store.start_placement(conn, U, "topic", "reorg")
    store.apply_ops(conn, U, pid, [{"op": "move", "id": child, "to": other}])

    # Delete original parent -> undoable must be False and undo_placement must raise Conflict (not IntegrityError)
    store.delete_subtree(conn, U, p)
    listed = {row["id"]: row for row in store.list_placements(conn, U)}
    assert listed[pid]["undoable"] is False
    with pytest.raises(Conflict, match="original parent"):
        store.undo_placement(conn, U, pid)

    # Also guard when original parent is moved inside the moved node's own subtree (would form a cycle on undo)
    p2 = store.create_node(conn, U, "Parent 2")
    child2 = store.create_node(conn, U, "Child 2", parent_id=p2)
    pid2 = store.start_placement(conn, U, "topic", "reorg2")
    store.apply_ops(conn, U, pid2, [{"op": "move", "id": child2, "to": other}])
    store.patch_node(conn, U, p2, {"parent_id": child2})
    listed2 = {row["id"]: row for row in store.list_placements(conn, U)}
    assert listed2[pid2]["undoable"] is False
    with pytest.raises(Conflict, match="moved inside its subtree"):
        store.undo_placement(conn, U, pid2)


def test_undo_ops_batches_queries_instead_of_n_plus_1(conn):
    moved_a = store.create_node(conn, U, "Existing A")
    store.create_node(conn, U, "Existing A1", parent_id=moved_a)
    moved_b = store.create_node(conn, U, "Existing B")
    ops = [
        {"op": "create", "key": "root", "parent": None, "title": "Umbrella"},
        {"op": "move", "id": moved_a, "to": "root"},
        {"op": "move", "id": moved_b, "to": "root"},
    ]
    for i in range(5):
        ops.append({"op": "create", "key": f"b{i}", "parent": "root", "title": f"Branch {i}"})
        for j in range(4):
            ops.append({"op": "create", "key": f"b{i}_{j}", "parent": f"b{i}", "title": f"Leaf {i}-{j}"})
    pid = store.start_placement(conn, U, "topic", "big umbrella")
    store.apply_ops(conn, U, pid, ops)

    queries: list[str] = []
    conn.set_trace_callback(queries.append)
    try:
        listed = store.list_placements(conn, U)
    finally:
        conn.set_trace_callback(None)

    assert listed[0]["id"] == pid and listed[0]["undoable"] is True
    # 1 query for list_placements + <= 4 batched queries inside _undo_ops (instead of 50+ N+1 queries)
    assert len(queries) <= 6, f"expected batched queries, saw {len(queries)}: {queries}"


def test_node_detail_calls_node_stages_and_ancestors_once(conn, monkeypatch):
    root = store.create_node(conn, U, "Root")
    mid = store.create_node(conn, U, "Mid", parent_id=root)
    leaf = store.create_node(conn, U, "Leaf", parent_id=mid)
    store.create_lesson(conn, U, "les000000001", leaf)

    counts = {"_node": 0, "stages": 0, "ancestor_ids": 0}
    orig_node = store._node
    orig_stages = store.stages
    orig_ancestors = store.ancestor_ids

    def spy_node(*args, **kwargs):
        counts["_node"] += 1
        return orig_node(*args, **kwargs)

    def spy_stages(*args, **kwargs):
        counts["stages"] += 1
        return orig_stages(*args, **kwargs)

    def spy_ancestors(*args, **kwargs):
        counts["ancestor_ids"] += 1
        return orig_ancestors(*args, **kwargs)

    monkeypatch.setattr(store, "_node", spy_node)
    monkeypatch.setattr(store, "stages", spy_stages)
    monkeypatch.setattr(store, "ancestor_ids", spy_ancestors)

    detail = store.node_detail(conn, U, mid)
    assert counts == {"_node": 1, "stages": 1, "ancestor_ids": 1}

    monkeypatch.undo()
    view = store.node_view(conn, U, mid)
    assert {k: detail[k] for k in list(detail)[:14]} == view
    assert detail["path"] == [{"id": root, "title": "Root"}]
    assert [c["id"] for c in detail["children"]] == [leaf]


def test_move_prunes_links_between_moved_subtree_and_new_ancestors(conn):
    root = store.create_node(conn, U, "Root")
    mid = store.create_node(conn, U, "Mid", parent_id=root)
    sub = store.create_node(conn, U, "Sub")
    leaf = store.create_node(conn, U, "Leaf", parent_id=sub)
    other = store.create_node(conn, U, "Other")

    # Links that become illegal (subtree <-> new ancestors)
    l_desc_anc = store.add_link(conn, U, leaf, root, "builds_on", "desc to grandparent")
    l_anc_sub = store.add_link(conn, U, mid, sub, "related", "new parent to sub")
    # Links that remain valid (subtree <-> unrelated node)
    l_keep_1 = store.add_link(conn, U, leaf, other, "related", "keep 1")
    l_keep_2 = store.add_link(conn, U, sub, other, "builds_on", "keep 2")

    store.patch_node(conn, U, sub, {"parent_id": mid})
    remaining = {r["id"] for r in conn.execute("SELECT id FROM links")}
    assert l_desc_anc["id"] not in remaining
    assert l_anc_sub["id"] not in remaining
    assert remaining == {l_keep_1["id"], l_keep_2["id"]}

    # Also verify reverse-direction builds_on (new ancestor -> moved node) via apply_ops move
    sub2 = store.create_node(conn, U, "Sub2")
    l_rev = store.add_link(conn, U, root, sub2, "builds_on", "anc builds_on sub2")
    pid = store.start_placement(conn, U, "topic", "move sub2")
    store.apply_ops(conn, U, pid, [{"op": "move", "id": sub2, "to": mid}])
    remaining2 = {r["id"] for r in conn.execute("SELECT id FROM links")}
    assert l_rev["id"] not in remaining2
    assert remaining2 == {l_keep_1["id"], l_keep_2["id"]}


def test_reveal_validates_what_and_serializes_concurrent_hints(data_dir):
    spec = {
        "title": "Task",
        "level": "apply",
        "hints": ["Hint zero", "Hint one", "Hint two"],
        "reference_solution": "42",
        "rubric": [],
        "numeric_fields": [],
    }
    with closing(db.connect()) as conn:
        node = store.create_node(conn, U, "Topic")
        sid = store.import_assignment_set(conn, U, node, "set000000001", "advanced", spec, {"title": "Task"})
        item_id = conn.execute("SELECT id FROM practice_items WHERE set_id = ?", (sid,)).fetchone()[0]

        with pytest.raises(Conflict, match="unknown reveal kind"):
            store.reveal(conn, U, item_id, "bogus")
        with pytest.raises(ValueError, match="unknown reveal kind"):
            store.reveal(conn, U, item_id, "")

    def open_hint(_: int) -> dict:
        with closing(db.connect()) as c:
            return store.reveal(c, U, item_id, "hint")

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(open_hint, range(3)))
    assert sorted(r["n"] for r in results) == [0, 1, 2]
    with closing(db.connect()) as conn, pytest.raises(NotFound, match="no more hints"):
        store.reveal(conn, U, item_id, "hint")


def test_delete_subtree_checks_active_lesson_inside_immediate_transaction(conn):
    root = store.create_node(conn, U, "Root")
    child = store.create_node(conn, U, "Child", parent_id=root)
    store.create_lesson(conn, U, "act000000001", child)

    queries: list[str] = []
    conn.set_trace_callback(queries.append)
    try:
        with pytest.raises(Conflict, match="act000000001"):
            store.delete_subtree(conn, U, root)
    finally:
        conn.set_trace_callback(None)

    begin_idx = next(i for i, q in enumerate(queries) if "BEGIN IMMEDIATE" in q)
    select_idx = next(i for i, q in enumerate(queries) if "FROM lessons" in q)
    assert begin_idx < select_idx
    assert not conn.in_transaction


# ---------------------------------------------------------------- library.py


def test_bm25_inverted_index_matches_reference_scores_and_ordering():
    nodes = [
        Node(1, None, "Finance", "Capital markets and valuation"),
        Node(2, 1, "Corporate Finance", "Discounted cash flows and leverage"),
        Node(3, 2, "Leveraged Buyouts", "Debt schedules and returns"),
        Node(4, 1, "Capital Gains", "Portfolio returns and investment gains"),
        Node(5, None, "Cooking", "Heat transfer and Maillard browning"),
        Node(6, 5, "Branches of Pastry", "Laminated doughs and batters"),
        Node(7, None, "Computer Science", "Prefix trees and inverted indexes"),
        Node(8, 7, "Search Indexes", "Fast retrieval over text branches"),
    ]
    lib = Library(nodes, [])
    bm = BM25(lib)

    def reference_scores(query: str) -> dict[int | str, float]:
        q = content_tokens(query)
        out = {}
        for nid, tf in bm.tf.items():
            dl = len(bm.docs[nid])
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += bm.idf[t] * f * (bm.k1 + 1) / (f + bm.k1 * (1 - bm.b + bm.b * dl / bm.avgdl))
            if s > 0:
                out[nid] = s
        return out

    for query in (
        "capital returns",
        "capital capital returns",
        "search indexes branches",
        "leveraged finance valuation",
        "nonexistentterm",
    ):
        actual = bm.scores(query)
        expected = reference_scores(query)
        assert list(actual.keys()) == list(expected.keys())
        for nid in expected:
            assert actual[nid] == pytest.approx(expected[nid], abs=1e-12)
    assert "index" in bm.postings and "branch" in bm.postings


def test_bm25_guards_empty_corpus_and_zero_token_documents():
    empty_bm = BM25(Library([], []))
    assert empty_bm.scores("anything") == {}

    punct_bm = BM25(Library([Node(1, None, "---"), Node(2, None, "???")], []))
    assert punct_bm.avgdl > 0
    assert punct_bm.scores("anything") == {}
    assert punct_bm.scores("---") == {}


def test_stem_handles_ches_shes_xes_zes_and_lru_cache_bound():
    assert _stem("branches") == "branch"
    assert _stem("batches") == "batch"
    assert _stem("flashes") == "flash"
    assert _stem("prefixes") == "prefix"
    assert _stem("indexes") == "index"
    assert _stem("buzzes") == "buzz"
    assert _stem("waltzes") == "waltz"
    # 5-letter "taxes" keeps existing length guard so test_placement.py stays intact
    assert _stem("taxes") == "taxe"
    assert _stem.cache_info().maxsize == 4096


def test_library_ancestors_cycle_guard():
    lib = Library([Node(1, 2, "A"), Node(2, 1, "B"), Node(3, 999, "Orphan"), Node(4, 4, "Self")], [])
    assert lib.ancestors(1) == [2]
    assert lib.ancestors(2) == [1]
    assert lib.ancestors(3) == []
    assert lib.ancestors(4) == []


# ---------------------------------------------------------------- tts.py & narration.py


def test_tts_reuses_client_within_loop_and_isolates_env_and_loops(monkeypatch):
    async def in_one_loop():
        monkeypatch.setenv("OPENAI_API_KEY", "sk-key-1")
        monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9001/v1")
        c1 = tts._openai_client()
        c2 = tts._openai_client()
        assert c1 is c2
        monkeypatch.setenv("OPENAI_API_KEY", "sk-key-2")
        c3 = tts._openai_client()
        assert c3 is not c1
        monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9002/v1")
        c4 = tts._openai_client()
        assert c4 is not c3
        return c4

    first_loop_client = asyncio.run(in_one_loop())
    second_loop_client = asyncio.run(in_one_loop())
    assert first_loop_client is not second_loop_client


def test_tts_duration_uses_stdlib_wave_without_ffprobe_and_falls_back(tmp_path, monkeypatch):
    wav_path = tmp_path / "half_sec.wav"
    nframes = 24000
    with wave.open(str(wav_path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(b"\x00\x00" * nframes)

    ffprobe_calls: list[tuple[str, ...]] = []

    async def spy_exec(*cmd: str) -> bytes:
        ffprobe_calls.append(cmd)
        return b"1.25\n"

    monkeypatch.setattr(tts, "_exec", spy_exec)
    assert asyncio.run(tts.duration(wav_path)) == pytest.approx(0.5, abs=1e-9)
    assert ffprobe_calls == []

    # Bogus streamed header (0xFFFFFFFF data length) or non-WAV falls back to ffprobe
    bogus = tmp_path / "bogus.wav"
    fmt = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 1, 24000, 48000, 2, 16)
    bogus.write_bytes(b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE" + fmt + b"data" + struct.pack("<I", 0xFFFFFFFF) + b"\x00" * 100)
    assert asyncio.run(tts.duration(bogus)) == pytest.approx(1.25)
    assert len(ffprobe_calls) == 1 and ffprobe_calls[0][0] == "ffprobe"


def test_tts_concurrent_identical_sentences_synthesize_once(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TTS_PROVIDER", "openai")
    monkeypatch.setattr(tts, "CACHE_DIR", tmp_path / "cache")
    calls = 0

    async def fake_openai_raw(text: str, raw: Path) -> None:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        n = 24000
        samples = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / 48000))) for i in range(n))
        with wave.open(str(raw), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(samples)

    monkeypatch.setattr(tts, "_openai_raw", fake_openai_raw)

    async def run_three():
        outs = [tmp_path / f"out_{i}.wav" for i in range(3)]
        durations = await asyncio.gather(*(tts.synthesize("Identical concurrent line.", p) for p in outs))
        return outs, durations

    outs, durations = asyncio.run(run_three())
    assert calls == 1
    assert all(d == pytest.approx(0.5, abs=0.01) for d in durations)
    blobs = [p.read_bytes() for p in outs]
    assert blobs[0] == blobs[1] == blobs[2]


def test_narration_guards_empty_beats_and_empty_sentence_lists(tmp_path):
    timing, stats = asyncio.run(narration.narrate([], tmp_path))
    assert timing == {}
    assert stats == {
        "words": 0,
        "voice_wpm": 0.0,
        "tempo": 1.0,
        "speech_wpm": 0.0,
        "narration_wpm": 0.0,
        "narration_s": 0.0,
    }

    timing2, stats2 = asyncio.run(narration.narrate([("s1b1", [])], tmp_path))
    assert timing2 == {"s1b1": {"duration": 0.0, "sentences": []}}
    assert stats2["words"] == 0 and stats2["tempo"] == 1.0 and stats2["narration_s"] == 0.0
    assert (tmp_path / "s1b1.wav").is_file()


# ---------------------------------------------------------------- ingest.py & api/uploads.py


def test_normalize_file_sniffs_only_first_4096_bytes(tmp_path, monkeypatch):
    src = tmp_path / "big.jpg"
    src.write_bytes(b"\xff\xd8\xff\xe0" + b"x" * 10_000)
    monkeypatch.setitem(ingest.RAW_LIMITS, "image", 1024)

    def fail_read_bytes(self):
        raise AssertionError("normalize_file must not read the entire file just to sniff")

    monkeypatch.setattr(Path, "read_bytes", fail_read_bytes)
    with pytest.raises(ingest.UploadRejected, match="Photos can be at most"):
        ingest.normalize_file(src, "big.jpg", tmp_path, "f1")


def test_text_file_with_nul_byte_past_4kib_is_rejected(tmp_path):
    src = tmp_path / "orig"
    src.write_bytes(b"hello " * 1000 + b"\x00" + b"trailing text\n")
    with pytest.raises(ingest.UploadRejected, match="NUL"):
        ingest.ingest(src, "notes.txt", tmp_path / "norm", "f1")


def test_xlsx_array_formula_extracts_formula_text_and_cached_value(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = 21
    ws["B1"] = ArrayFormula("B1", "=A1*2")
    raw = io.BytesIO()
    wb.save(raw)

    # Without cached value
    no_cache = tmp_path / "arr_nocache.xlsx"
    no_cache.write_bytes(raw.getvalue())
    r1 = ingest.ingest(no_cache, "arr.xlsx", tmp_path / "norm1", "f1")
    text1 = (tmp_path / "norm1" / r1["text_file"]).read_text()
    assert "B1: =A1*2 -> (no cached value)" in text1
    assert "<openpyxl" not in text1
    assert (r1["formulas"], r1["formulas_without_cached_value"]) == (1, 1)

    # With cached value injected into worksheet XML
    with_cache = tmp_path / "arr_cached.xlsx"
    with zipfile.ZipFile(io.BytesIO(raw.getvalue()), "r") as zin, zipfile.ZipFile(with_cache, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                xml = data.decode("utf-8")
                assert "<v />" in xml
                xml = xml.replace("<v />", "<v>42</v>")
                data = xml.encode("utf-8")
            zout.writestr(item, data)
    r2 = ingest.ingest(with_cache, "arr_cached.xlsx", tmp_path / "norm2", "f2")
    text2 = (tmp_path / "norm2" / r2["text_file"]).read_text()
    assert "B1: =A1*2 -> 42" in text2
    assert "<openpyxl" not in text2
    assert (r2["formulas"], r2["formulas_without_cached_value"]) == (1, 0)


def test_sips_and_osascript_timeouts_raise_upload_rejected(tmp_path, monkeypatch):
    def timed_out(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 30)

    monkeypatch.setattr(subprocess, "run", timed_out)
    with pytest.raises(ingest.UploadRejected, match="HEIC.*too long"):
        ingest.heif_to_jpeg(tmp_path / "photo.heic", tmp_path)
    with pytest.raises(ingest.UploadRejected, match="PDF.*too long"):
        ingest.pdf_info(tmp_path / "doc.pdf", tmp_path)


def test_sbpl_path_validation_and_expanded_read_denies(tmp_path):
    good_src = (tmp_path / "orig").resolve()
    good_src.write_text("hi")
    data_dir = (tmp_path / "data").resolve()
    out_dir = data_dir / "uploads" / "u1"
    other_dir = data_dir / "uploads" / "u2"
    out_dir.mkdir(parents=True)
    other_dir.mkdir(parents=True)
    own_orig = out_dir / "orig"
    own_orig.write_text("own_ok")
    (other_dir / "orig").write_text("other_secret")
    (data_dir / "edu.sqlite").write_text("db_secret")
    (tmp_path / ".env.local").write_text("env_secret")

    # Unsafe SBPL path characters are rejected
    for bad in (Path('/tmp/bad"quote'), Path("/tmp/bad\\slash"), Path("/tmp/bad\nline")):
        with pytest.raises(ValueError, match="unsafe SBPL path"):
            ingest._sandbox_profile(bad, good_src, data_dir)

    profile = ingest._sandbox_profile(out_dir, own_orig, data_dir)
    for denied in ("/.claude", "/.netrc", "/.gnupg", "/.kube", "/Library/Keychains", r"\.env"):
        assert denied in profile

    probe = f"""
import os
from pathlib import Path
def allowed(fn):
    try:
        fn()
        return True
    except PermissionError:
        return False
print({{
    "own": allowed(lambda: Path({str(own_orig)!r}).read_text()),
    "other": allowed(lambda: Path({str(other_dir / "orig")!r}).read_text()),
    "db": allowed(lambda: Path({str(data_dir / "edu.sqlite")!r}).read_text()),
    "list_data": allowed(lambda: os.listdir({str(data_dir)!r})),
    "env_local": allowed(lambda: Path({str((tmp_path / ".env.local").resolve())!r}).read_text()),
}})
"""
    r = subprocess.run(
        ["/usr/bin/sandbox-exec", "-p", profile, sys.executable, "-c", probe],
        capture_output=True, text=True, check=True,
    )
    assert r.stdout.strip() == "{'own': True, 'other': False, 'db': False, 'list_data': False, 'env_local': False}"


def test_upload_preview_missing_ingest_json_or_image_returns_404(client):
    resp = client.post(
        "/api/uploads",
        params={"name": "photo.jpg"},
        content=(FIX / "phone_1024.jpg").read_bytes(),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert resp.status_code == 200
    body = resp.json()
    folder = config.UPLOADS_DIR / body["id"]

    # Missing normalized image file -> 404
    (folder / "normalized.jpg").unlink()
    r_img = client.get(body["preview"])
    assert r_img.status_code == 404 and r_img.json()["detail"] == "not found"

    # Missing ingest.json -> 404 (not unhandled FileNotFoundError 500)
    (folder / "ingest.json").unlink()
    r_json = client.get(body["preview"])
    assert r_json.status_code == 404 and r_json.json()["detail"] == "not found"


# ---------------------------------------------------------------- cli.py


def test_cli_serve_exits_cleanly_on_jobs_locked(monkeypatch):
    # 1. Real lock held by an active JobManager
    async def run_while_locked():
        async with JobManager():
            with pytest.raises(SystemExit) as exc:
                await asyncio.to_thread(cli.main, ["serve", "--port", "0"])
            return exc.value.code

    code = asyncio.run(run_while_locked())
    assert code == f"edu: another edu process is already running jobs on {config.DATA_DIR}"

    # 2. JobsLocked raised directly during uvicorn.run startup
    import uvicorn

    def boom(*args, **kwargs):
        raise JobsLocked("lock held during startup")

    monkeypatch.setattr(uvicorn, "run", boom)
    with pytest.raises(SystemExit) as exc:
        cli.main(["serve"])
    assert exc.value.code == "edu: lock held during startup"
