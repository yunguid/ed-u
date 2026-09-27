"""Hostile and ordinary uploads through the sandboxed ingest worker (no Claude calls)."""

import time
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from edu.ingest import SANDBOX, Unsupported, UploadRejected, ingest

FIX = Path(__file__).resolve().parent / "fixtures" / "uploads"


def run(tmp_path: Path, name: str, display: str | None = None) -> dict:
    return ingest(FIX / name, display or name, tmp_path / "norm", "f1")


def test_phone_photo_is_downscaled_and_stripped(tmp_path):
    r = run(tmp_path, "phone_4032.jpg")
    assert r["kind"] == "image" and r["size"] == [2000, 1500] and r["source_size"] == [4032, 3024]
    out = Image.open(tmp_path / "norm" / r["file"])
    assert len(out.getexif()) == 0


def test_heic_gps_is_stripped_and_rotation_applied(tmp_path):
    r = run(tmp_path, "gps_rotated.heic", "IMG_0042.HEIC")
    out = Image.open(tmp_path / "norm" / r["file"])
    assert r["media_type"] == "image/jpeg"
    assert out.size == (200, 400)          # orientation 6 applied: 400x200 displayed as 200x400
    assert len(out.getexif()) == 0         # GPS gone


def test_pixel_bomb_rejected_quickly(tmp_path):
    t = time.monotonic()
    with pytest.raises(UploadRejected, match="too many pixels|MP is allowed"):
        run(tmp_path, "pixel_bomb.png")
    assert time.monotonic() - t < 5


def test_truncated_jpeg_rejected(tmp_path):
    with pytest.raises(UploadRejected):
        run(tmp_path, "truncated.jpg")


@pytest.mark.parametrize("name", ["evil.png", "evil.pdf"])
def test_html_with_a_trusted_extension_is_rejected(tmp_path, name):
    with pytest.raises(UploadRejected, match="not supported"):
        run(tmp_path, name)


def test_zip_bomb_rejected_before_decompression(tmp_path):
    t = time.monotonic()
    with pytest.raises(UploadRejected, match="expands to|zip bomb"):
        run(tmp_path, "bomb.xlsx")
    assert time.monotonic() - t < 5


def test_a_zip_member_compressed_over_100_to_1_is_rejected(tmp_path):
    """bomb.xlsx trips the 60 MB total first; this 2 MB member is under every limit except the per-member ratio."""
    path = tmp_path / "ratio.xlsx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr("xl/worksheets/sheet1.xml", bytes(2 << 20))
    with pytest.raises(UploadRejected, match="zip bomb"):
        ingest(path, "ratio.xlsx", tmp_path / "norm", "f1")


def test_billion_laughs_rejected(tmp_path):
    t = time.monotonic()
    with pytest.raises(UploadRejected, match="could not be read"):
        run(tmp_path, "laughs.xlsx")
    assert time.monotonic() - t < 10


def test_xxe_does_not_read_local_files(tmp_path):
    try:
        r = run(tmp_path, "xxe.xlsx")
    except UploadRejected:
        return
    assert "CANARY-XXE-9001" not in (tmp_path / "norm" / r["text_file"]).read_text()


def test_xlsx_shows_formulas_and_cached_values(tmp_path):
    r = run(tmp_path, "lbo_cached.xlsx")
    text = (tmp_path / "norm" / r["text_file"]).read_text()
    assert "B15: =B14/B6 -> 2.67332" in text
    assert "C2: =B2*2 -> 20" in text        # shared formula translated for the dependent cell
    assert r["formulas_without_cached_value"] == 0


def test_xlsx_written_by_a_library_has_no_cached_values(tmp_path):
    r = run(tmp_path, "lbo_formulas_only.xlsx")
    text = (tmp_path / "norm" / r["text_file"]).read_text()
    assert "B15: =B14/B6 -> (no cached value)" in text
    assert r["formulas_without_cached_value"] == r["formulas"] == 9


def test_pdf_text_layer_and_scan(tmp_path):
    r = run(tmp_path, "memo_text.pdf")
    assert r["pages"] == 1 and "CANARY-PDF-7319" in (tmp_path / "norm" / r["text_file"]).read_text()
    r2 = ingest(FIX / "scan_only.pdf", "scan.pdf", tmp_path / "norm2", "f2")
    assert r2["text_chars"] == 0             # image-only: quotes cannot be verified against it


def test_pdf_limits(tmp_path):
    with pytest.raises(UploadRejected, match="25 pages"):
        run(tmp_path, "p25.pdf")
    with pytest.raises(UploadRejected, match="password"):
        run(tmp_path, "encrypted.pdf")


def test_non_utf8_text_rejected(tmp_path):
    with pytest.raises(UploadRejected, match="UTF-8"):
        run(tmp_path, "latin1.txt")


def test_client_filename_never_reaches_the_filesystem(tmp_path):
    r = ingest(FIX / "canary.png", "../../../../etc/passwd.png", tmp_path / "norm", "f1")
    assert r["file"] == "f1.png"
    assert sorted(p.name for p in (tmp_path / "norm").iterdir()) == ["f1.png"]


def test_sandbox_blocks_writes_outside_out_dir(tmp_path):
    """The worker's profile must deny writes elsewhere; prove it with the same profile and a python one-liner."""
    import subprocess
    import sys

    out_dir = (tmp_path / "norm").resolve()
    out_dir.mkdir()
    target = Path.home() / "edu_sandbox_probe.txt"
    profile = SANDBOX.format(out_dir=out_dir, home=Path.home(), python=sys.executable,
                             python_real=__import__("os").path.realpath(sys.executable))
    r = subprocess.run(["/usr/bin/sandbox-exec", "-p", profile, sys.executable, "-c",
                        f"open({str(target)!r}, 'w').write('x')"], capture_output=True, text=True)
    assert r.returncode != 0 and "Operation not permitted" in r.stderr
    assert not target.exists()
    r = subprocess.run(["/usr/bin/sandbox-exec", "-p", profile, sys.executable, "-c",
                        "import urllib.request; urllib.request.urlopen('https://example.com', timeout=5)"],
                       capture_output=True, text=True)
    assert r.returncode != 0


def test_stored_upload_names_do_not_matter(tmp_path):
    """The server stores uploads as <file_id>.orig; every kind must still be recognized from its bytes."""
    import shutil
    for i, name in enumerate(["lbo_cached.xlsx", "memo_text.pdf", "canary.heic", "phone_1024.jpg"]):
        stored = tmp_path / f"f{i}.orig"
        shutil.copyfile(FIX / name, stored)
        r = ingest(stored, name, tmp_path / "norm", f"f{i}")
        assert r["kind"] in {"spreadsheet", "pdf", "image"}


@pytest.mark.parametrize("name,content", [("solver.py", "def f(x):\n    return x * 2\n"),
                                          ("page.html", "<script>fetch('/api/graph')</script>\n")])
def test_source_files_are_accepted_as_text(tmp_path, name, content):
    """Source files are graded as text; an .html file is safe here because text is never served back."""
    src = tmp_path / "orig"
    src.write_text(content)
    r = ingest(src, name, tmp_path / "norm", "normalized")
    assert r["kind"] == "text" and r["file"] == "normalized.txt"
    assert (tmp_path / "norm" / "normalized.txt").read_text() == content


@pytest.mark.parametrize("name,head", [
    ("clip.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"),
    ("part.stl", b"solid cube\n  facet normal 0 0 1\n"),
    ("memo.m4a", b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00"),
])
def test_audio_video_and_3d_files_are_unsupported_with_advice(tmp_path, name, head):
    src = tmp_path / "orig"
    src.write_bytes(head + b"\x01" * 64)
    with pytest.raises(Unsupported, match="photo") as e:
        ingest(src, name, tmp_path / "norm", "normalized")
    assert "PDF export" in str(e.value)


def test_a_3mf_zip_is_unsupported_but_a_hostile_supported_file_is_only_rejected(tmp_path):
    """POST /api/uploads answers 415 for a kind that is never accepted and 422 for a refused file of a good kind."""
    import zipfile
    three_mf = tmp_path / "orig"
    with zipfile.ZipFile(three_mf, "w") as z:
        z.writestr("3D/3dmodel.model", "<model/>")
    with pytest.raises(Unsupported, match="3mf"):
        ingest(three_mf, "benchy.3mf", tmp_path / "norm", "normalized")
    with pytest.raises(UploadRejected, match="password") as e:
        run(tmp_path, "encrypted.pdf")
    assert not isinstance(e.value, Unsupported)


def test_a_worker_that_overruns_is_killed_and_the_file_refused(tmp_path, monkeypatch):
    import edu.ingest
    monkeypatch.setattr(edu.ingest, "WORKER_TIMEOUT_S", 0.05)
    t = time.monotonic()
    with pytest.raises(UploadRejected, match="took longer"):
        run(tmp_path, "phone_4032.jpg")
    assert time.monotonic() - t < 5
