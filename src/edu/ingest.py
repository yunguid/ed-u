"""Turn one untrusted upload into what the grader sees. Nothing uploaded is ever executed, served raw, or named by
the client's filename on disk.

`normalize_file(src, display_name, out_dir, file_id)` runs in a worker subprocess (`python -m edu.ingest`) under
sandbox-exec (no network, writes only to out_dir and the temp dir, exec only python, sips, osascript) with a timeout
that kills the worker's process group; `ingest()` is the entry point the server calls. POST /api/uploads calls it
with out_dir = data/uploads/<id>/ and file_id "normalized", so the grader's copy is normalized.<jpg|png|pdf|txt>.

A rejection raises UploadRejected with a message for the learner; Unsupported (a subclass) means the kind itself
is not accepted (HTTP 415), anything else means this particular file was refused (HTTP 422).

Kinds (decided by magic bytes, never by the extension or the browser's MIME type):
- image: JPEG, PNG, WebP, GIF (first frame), HEIC/HEIF (via macOS sips). Decoded with a pixel cap, EXIF
  orientation applied, EXIF/GPS stripped, re-encoded (JPEG q85, or PNG for PNG sources) at <= 2000 px long edge,
  the size the Claude CLI downsizes to anyway (measured: 4032 px and 2236 px sources both cost ~4,405 tokens).
- pdf: <= 20 pages, not encrypted; page count and text layer read by PDFKit (JXA). Sent as a base64 document block.
- spreadsheet: .xlsx, zip pre-checked, then rendered as text (formula and cached value per cell) with openpyxl.
- text: UTF-8 .txt/.md/.csv/.tsv/.json or a source file (TEXT_SUFFIXES), or .docx (paragraph text from
  word/document.xml, zip pre-checked). Plain text has no magic bytes, so it is the one kind accepted by suffix, and
  only without NUL bytes. Text is never served back, so an .html file is safe here.
"""

import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import warnings
import zipfile
from pathlib import Path

MB = 1 << 20
RAW_LIMITS = {"image": 25 * MB, "pdf": 20 * MB, "spreadsheet": 10 * MB, "text": 2 * MB}
MAX_UPLOAD_BYTES = max(RAW_LIMITS.values())  # enforced while streaming the request body
MAX_DECODED_PIXELS = 50_000_000               # 48 MP iPhone photos fit; bombs do not
IMAGE_LONG_EDGE = 2000
PDF_MAX_PAGES = 20
ZIP_MAX_ENTRIES = 1000
ZIP_MAX_TOTAL = 60 * MB                       # sum of declared uncompressed sizes
ZIP_MAX_RATIO = 100                           # per member, for members over 1 MB uncompressed
SHEET_MAX_CELLS = 20_000
TEXT_MAX_CHARS = 120_000
WORKER_TIMEOUT_S = 60
TEXT_SUFFIXES = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json",
    ".py", ".js", ".ts", ".tsx", ".java", ".c", ".cpp", ".h", ".go", ".rs", ".rb", ".swift", ".sql", ".r", ".m",
    ".sh", ".html", ".css", ".xml", ".yaml", ".toml", ".tex",
}
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"heim", b"heis", b"hevm", b"hevs", b"mif1", b"msf1", b"avif"}


class UploadRejected(ValueError):
    """The file is refused; the message is shown to the learner."""


class Unsupported(UploadRejected):
    """The kind of file is not accepted at all (as opposed to this file being damaged, too large or hostile)."""


def sniff(head: bytes, display_name: str) -> str:
    """Return image | heif | pdf | zip | text, or raise Unsupported. `head` is the first 4 KiB."""
    if head.startswith(b"\xff\xd8\xff") or head.startswith(b"\x89PNG\r\n\x1a\n") or head[:6] in (b"GIF87a", b"GIF89a"):
        return "image"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image"
    if head[4:8] == b"ftyp" and head[8:12] in HEIF_BRANDS:
        return "heif"
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if Path(display_name).suffix.lower() in TEXT_SUFFIXES and b"\x00" not in head:
        return "text"
    raise Unsupported(
        "This file type is not supported. Upload a photo (JPEG, PNG, HEIC, WebP), a PDF, an .xlsx spreadsheet, "
        "a .docx, or a text or source file (.txt, .md, .csv, .py ...). Audio, video and 3D model files cannot be "
        "graded: upload a photo of the thing or a PDF export instead."
    )


# ---- zip containers (xlsx, docx) -------------------------------------------------------------------------------

def check_zip(path: Path) -> zipfile.ZipFile:
    """Open a zip only if its declared sizes are sane. Reads through ZipExtFile stop at the declared size and
    fail on a CRC mismatch, so a member cannot expand past what was checked here."""
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise UploadRejected("The file is damaged (not a valid zip container).") from None
    infos = z.infolist()
    if len(infos) > ZIP_MAX_ENTRIES:
        raise UploadRejected(f"The file has {len(infos)} parts; at most {ZIP_MAX_ENTRIES} are allowed.")
    total = sum(i.file_size for i in infos)
    if total > ZIP_MAX_TOTAL:
        raise UploadRejected(f"The file expands to {total / MB:.0f} MB; at most {ZIP_MAX_TOTAL / MB:.0f} MB is allowed.")
    for i in infos:
        if i.file_size > MB and i.file_size > ZIP_MAX_RATIO * max(i.compress_size, 1):
            raise UploadRejected("The file is compressed suspiciously well (zip bomb); it was not opened.")
    return z


def xlsx_to_text(path: Path) -> tuple[str, dict]:
    import openpyxl  # new dependency, only needed here
    from openpyxl.worksheet.formula import ArrayFormula

    check_zip(path).close()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # openpyxl warns about unsupported extensions (data validation etc.)
        try:
            raw = path.read_bytes()  # a file object, because openpyxl refuses paths not ending in .xlsx
            wb_f = openpyxl.load_workbook(io.BytesIO(raw), data_only=False, read_only=False)
            wb_v = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=False)
        except Exception as e:  # malformed XML, entity-expansion limits, bad zip members...
            raise UploadRejected(f"The spreadsheet could not be read ({type(e).__name__}).") from None
    lines: list[str] = []
    cells = formulas = missing_cache = 0
    for ws in wb_f.worksheets:
        wv = wb_v[ws.title]
        lines.append(f'## Sheet "{ws.title}" ({ws.dimensions})')
        for row in ws.iter_rows():
            parts = []
            for c in row:
                val = c.value
                if val is None:
                    continue
                if isinstance(val, ArrayFormula):
                    formula = (val.text or "").strip()
                    if formula:
                        val = formula if formula.startswith("=") else f"={formula}"
                    else:
                        val = wv[c.coordinate].value
                        if val is None:
                            continue
                cells += 1
                if cells > SHEET_MAX_CELLS:
                    raise UploadRejected(f"The workbook has more than {SHEET_MAX_CELLS} filled cells.")
                if isinstance(val, str) and val.startswith("="):
                    formulas += 1
                    cached = wv[c.coordinate].value
                    if cached is None:
                        missing_cache += 1
                    parts.append(f"{c.coordinate}: {val} -> {cached if cached is not None else '(no cached value)'}")
                else:
                    parts.append(f"{c.coordinate}: {val!r}" if isinstance(val, str) else f"{c.coordinate}: {val}")
            if parts:
                lines.append(" | ".join(parts))
    text = "\n".join(lines)
    if len(text) > TEXT_MAX_CHARS:
        raise UploadRejected("The workbook is too large to grade; keep it to the cells the task needs.")
    return text, {"sheets": len(wb_f.worksheets), "cells": cells, "formulas": formulas,
                  "formulas_without_cached_value": missing_cache}


def docx_to_text(path: Path) -> str:
    import xml.etree.ElementTree as ET

    with check_zip(path) as z:
        if "word/document.xml" not in z.namelist():
            raise UploadRejected("This zip file is not a Word document or an Excel workbook.")
        try:
            root = ET.fromstring(z.read("word/document.xml"))
        except (ET.ParseError, zipfile.BadZipFile) as e:
            raise UploadRejected(f"The document could not be read ({type(e).__name__}).") from None
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paras = ["".join(t.text or "" for t in p.iter(f"{ns}t")) for p in root.iter(f"{ns}p")]
    return "\n".join(p for p in paras if p.strip())


# ---- images -----------------------------------------------------------------------------------------------------

def normalize_image(src: Path, out_dir: Path, file_id: str) -> tuple[Path, dict]:
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_DECODED_PIXELS
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            im = Image.open(src)
            fmt = im.format
            if fmt not in {"JPEG", "PNG", "WEBP", "GIF", "MPO"}:
                raise UploadRejected(f"Unsupported image format {fmt}.")
            w, h = im.size
            if w * h > MAX_DECODED_PIXELS:
                raise UploadRejected(f"The image is {w}x{h}; at most {MAX_DECODED_PIXELS // 1_000_000} MP is allowed.")
            im.seek(0)
            im = ImageOps.exif_transpose(im)  # phone photos store rotation in EXIF
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise UploadRejected("The image has too many pixels (decompression bomb); it was not opened.") from None
        except UploadRejected:
            raise
        except Exception as e:  # truncated or corrupt files raise a zoo of exception types
            raise UploadRejected(f"The image could not be read ({type(e).__name__}).") from None
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.getchannel("A"))
        im = bg
    else:
        im = im.convert("RGB")
    im.thumbnail((IMAGE_LONG_EDGE, IMAGE_LONG_EDGE), Image.LANCZOS)
    if fmt == "PNG":
        out = out_dir / f"{file_id}.png"
        im.save(out, "PNG", optimize=True)  # no exif/text chunks are copied
        media_type = "image/png"
    else:
        out = out_dir / f"{file_id}.jpg"
        im.save(out, "JPEG", quality=85)    # no exif passed, so GPS and camera data are dropped
        media_type = "image/jpeg"
    return out, {"media_type": media_type, "source_format": fmt, "source_size": [w, h], "size": list(im.size)}


def heif_to_jpeg(src: Path, tmp: Path) -> Path:
    out = tmp / "heif.jpg"
    try:
        r = subprocess.run(["/usr/bin/sips", "-s", "format", "jpeg", str(src), "--out", str(out)],
                           check=False, capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise UploadRejected("The HEIC photo took too long to convert.") from None
    if r.returncode != 0 or not out.exists():
        raise UploadRejected("The HEIC photo could not be converted.")
    return out


# ---- pdf --------------------------------------------------------------------------------------------------------

_PDFKIT_JS = """
ObjC.import('PDFKit');
function run(argv) {
  const doc = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));
  if (!doc || doc.isNil()) return JSON.stringify({ok: false});
  const text = doc.string.isNil() ? '' : ObjC.unwrap(doc.string);
  return JSON.stringify({ok: true, pages: Number(doc.pageCount), encrypted: !!doc.isEncrypted, locked: !!doc.isLocked, text: text});
}
"""


def pdf_info(src: Path, tmp: Path) -> dict:
    script = tmp / "pdfinfo.js"
    script.write_text(_PDFKIT_JS)
    try:
        r = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", str(script), str(src)],
                           check=False, capture_output=True, timeout=30, text=True)
    except subprocess.TimeoutExpired:
        raise UploadRejected("The PDF took too long to inspect.") from None
    try:
        info = json.loads(r.stdout)
    except json.JSONDecodeError:
        info = {"ok": False}
    if not info.get("ok"):
        raise UploadRejected("The PDF could not be opened.")
    if info["locked"] or info["encrypted"]:
        raise UploadRejected("The PDF is password-protected; export it without a password.")
    if info["pages"] > PDF_MAX_PAGES:
        raise UploadRejected(f"The PDF has {info['pages']} pages; at most {PDF_MAX_PAGES} are allowed.")
    return info


# ---- worker -----------------------------------------------------------------------------------------------------

def normalize_file(src: Path, display_name: str, out_dir: Path, file_id: str) -> dict:
    """Runs inside the sandboxed worker. Returns the normalized record (paths relative to out_dir)."""
    size = src.stat().st_size
    with src.open("rb") as f:
        head = f.read(4096)
    kind = sniff(head, display_name)
    with tempfile.TemporaryDirectory(dir=out_dir) as t:
        tmp = Path(t)
        if kind in ("image", "heif"):
            if size > RAW_LIMITS["image"]:
                raise UploadRejected(f"Photos can be at most {RAW_LIMITS['image'] // MB} MB.")
            path, meta = normalize_image(heif_to_jpeg(src, tmp) if kind == "heif" else src, out_dir, file_id)
            return {"kind": "image", "file": path.name, **meta}
        if kind == "pdf":
            if size > RAW_LIMITS["pdf"]:
                raise UploadRejected(f"PDFs can be at most {RAW_LIMITS['pdf'] // MB} MB.")
            info = pdf_info(src, tmp)
            out = out_dir / f"{file_id}.pdf"
            shutil.copyfile(src, out)
            (out_dir / f"{file_id}.txt").write_text(info["text"])
            return {"kind": "pdf", "file": out.name, "text_file": f"{file_id}.txt", "media_type": "application/pdf",
                    "pages": info["pages"], "text_chars": len(info["text"])}
        if kind == "zip":
            if size > RAW_LIMITS["spreadsheet"]:
                raise UploadRejected(f"Office files can be at most {RAW_LIMITS['spreadsheet'] // MB} MB.")
            with check_zip(src) as z:
                names = set(z.namelist())
            if "xl/workbook.xml" in names:
                text, meta = xlsx_to_text(src)
                kind_out = "spreadsheet"
            elif "word/document.xml" in names:
                text, meta, kind_out = docx_to_text(src), {}, "text"
            else:
                raise Unsupported("Zip archives (including .numbers, .pages and .3mf files) cannot be graded; upload "
                                  "the files themselves, a PDF export, or a photo instead.")
        else:  # text
            if size > RAW_LIMITS["text"]:
                raise UploadRejected(f"Text files can be at most {RAW_LIMITS['text'] // MB} MB.")
            raw = src.read_bytes()
            if b"\x00" in raw:
                raise UploadRejected("The text file contains NUL bytes and cannot be read as plain text.")
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise UploadRejected("The text file is not UTF-8.") from None
            if "\x00" in text:
                raise UploadRejected("The text file contains NUL bytes and cannot be read as plain text.")
            meta, kind_out = {}, "text"
        if len(text) > TEXT_MAX_CHARS:
            raise UploadRejected(f"The text is longer than {TEXT_MAX_CHARS} characters.")
        out = out_dir / f"{file_id}.txt"
        out.write_text(text)
        return {"kind": kind_out, "file": out.name, "text_file": out.name, "media_type": "text/plain",
                "text_chars": len(text), **meta}


SANDBOX = """(version 1)
(allow default)
(deny network*)
(deny file-write*)
(allow file-write* (subpath "{out_dir}") (subpath "/private/var/folders") (literal "/dev/null"))
(deny file-read*
    (subpath "{home}/.ssh")
    (subpath "{home}/.config")
    (subpath "{home}/.aws")
    (subpath "{home}/.claude")
    (subpath "{home}/.netrc")
    (subpath "{home}/.gnupg")
    (subpath "{home}/.kube")
    (subpath "{home}/Library/Keychains")
    (regex #"(^|/)\\.env($|\\.)")
)
(deny process-exec*)
(allow process-exec* (literal "{python}") (literal "{python_real}") (literal "/usr/bin/sips") (literal "/usr/bin/osascript"))
"""


def _check_sbpl_path(label: str, value: str) -> str:
    if any(ch in value for ch in ('"', "\\", "\n", "\r", "\x00")):
        raise ValueError(f"unsafe SBPL path for {label}: {value!r}")
    return value


def _sandbox_profile(out_dir: Path, src: Path, data_dir: Path) -> str:
    out_s = _check_sbpl_path("out_dir", str(out_dir))
    home_s = _check_sbpl_path("home", str(Path.home().resolve()))
    python_s = _check_sbpl_path("python", sys.executable)
    python_real_s = _check_sbpl_path("python_real", os.path.realpath(sys.executable))
    data_s = _check_sbpl_path("data_dir", str(data_dir))
    src_s = _check_sbpl_path("src", str(src))
    base = SANDBOX.format(out_dir=out_s, home=home_s, python=python_s, python_real=python_real_s)
    # Allow stat() (file-read-metadata) on ancestor directories between data_dir and out_dir/src so macOS tools
    # (sips, PDFKit) can resolve paths inside DATA_DIR/uploads/<id>/ without permitting listing or reading DATA_DIR.
    ancestors: list[str] = []
    for target in (out_dir, src):
        if target != data_dir and target.is_relative_to(data_dir):
            cur = target.parent
            while cur != data_dir and cur.is_relative_to(data_dir):
                ancestors.append(_check_sbpl_path("data_ancestor", str(cur)))
                cur = cur.parent
            ancestors.append(data_s)
    rules = [base, f'(deny file-read* (subpath "{data_s}"))\n']
    if ancestors:
        unique = " ".join(f'(literal "{a}")' for a in dict.fromkeys(ancestors))
        rules.append(f"(allow file-read-metadata {unique})\n")
    rules.append(f'(allow file-read* (subpath "{out_s}") (literal "{src_s}"))\n')
    return "".join(rules)


def ingest(src: Path, display_name: str, out_dir: Path, file_id: str) -> dict:
    """Normalize `src` into out_dir in a sandboxed, time-limited worker. Raises UploadRejected (Unsupported for a
    kind that is never accepted), or RuntimeError when the worker crashed without a verdict."""
    from edu import config

    src = src.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    python = sys.executable
    profile = _sandbox_profile(out_dir, src, config.DATA_DIR.resolve())
    cmd = ["/usr/bin/sandbox-exec", "-p", profile, python, "-m", "edu.ingest", str(src), display_name, str(out_dir),
           file_id]
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
           "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(out_dir), "TMPDIR": str(out_dir)}
    started = time.monotonic()
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env=env, start_new_session=True)
    try:
        stdout, stderr = proc.communicate(timeout=WORKER_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)  # sips or osascript children go with it
        proc.communicate()
        raise UploadRejected(f"Processing the file took longer than {WORKER_TIMEOUT_S} s; it was not accepted.") \
            from None
    try:
        result = json.loads(stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        raise RuntimeError(f"ingest worker exited {proc.returncode}: {stderr[-800:]}") from None
    if "rejected" in result:
        raise (Unsupported if result["unsupported"] else UploadRejected)(result["rejected"])
    result["seconds"] = round(time.monotonic() - started, 3)
    return result


if __name__ == "__main__":
    _src, _name, _out, _id = sys.argv[1:5]
    try:
        print(json.dumps(normalize_file(Path(_src), _name, Path(_out), _id)))
    except UploadRejected as e:
        print(json.dumps({"rejected": str(e), "unsupported": isinstance(e, Unsupported)}))
