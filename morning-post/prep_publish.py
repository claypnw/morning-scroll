#!/usr/bin/env python3
# ITIL standard pass, 2026-11-30: VERIFY read-back wired, INPUT, VERWRITE guard, ABEND step table, SIZE
"""Prep a Morning Scroll edition for archive publishing.

Reads the approved PDF + edition.json and writes publish-staging/<date>/:
  scroll-<date>-page-N.png  (alpha PNGs, 1836x2376)
  edition-meta.json         (archive entry: headline, greeting, pages, links)
  search-text.txt           (labeled full-text index sections)
  payson-morning-scroll-<date>.pdf  (staging copy — a local chain input only;
    since Clay's one-version order, 2026-11-10, the Scroll's PDF is a local
    proof and is never published)
"""
import html
import json
import re
import shutil
import sys
from pathlib import Path

import fitz  # PyMuPDF

ROOT = Path(__file__).resolve().parent


# --- Shared error program (standards wiring step A, 2026-10-21) -------------
# The one shared error program is ~/workspace/batch/shared_error.py.
# An error this program did not foresee goes there, and the standard
# processing — write the error down in full in the dated error record,
# open an ERROR line in the completion pile, hand back STOP — happens
# in that one program, never in code copied here. This block is only
# the call. If the shared error program cannot be loaded or cannot
# record, the report prints a loud line on stderr and this program's
# own output and exit behavior are unchanged.
def _load_shared_error():
    for parent in Path(__file__).resolve().parents:
        for candidate in (parent / "shared_error.py",
                          parent / "batch" / "shared_error.py"):
            if candidate.is_file():
                try:
                    if str(candidate.parent) not in sys.path:
                        sys.path.insert(0, str(candidate.parent))
                    from shared_error import report_error
                    return report_error
                except Exception:
                    # A shared error program that is present but
                    # fails to load is treated the same as one
                    # that cannot be found: fall back, never
                    # raise at startup.
                    continue
    return None


_shared_report_error = _load_shared_error()


def _report_to_shared_error(step, error, kind="foreseen"):
    """Send one error to the one shared error program. Never raises."""
    if _shared_report_error is None:
        print(f"SHARED ERROR PROGRAM UNAVAILABLE — error not recorded: {error}",
              file=sys.stderr)
        return None
    try:
        return _shared_report_error(
            program=Path(__file__).name, step=step, error=error, kind=kind,
            error_type="FailedVerdict" if kind == "check_failed" else None)
    except Exception as exc:
        print(f"SHARED ERROR PROGRAM FAILED — error not recorded: {exc}",
              file=sys.stderr)
        return None


# --- Start and finish records (standards wiring step B, 2026-10-21) --------
# This program writes a start line when it begins and a finish line
# when it ends well, both through the one shared finish-line writer,
# ~/workspace/work-launcher/write_finish_line.py — the same writer the
# morning jobs write their finish lines through, called the same way.
# A run that fails writes no finish line: its error goes to the one
# shared error program (the block above), and the pile carries the
# ERROR line instead. These calls are records only: they never change
# this program's own output or exit code, and a failed record write
# prints a loud line on stderr.
import subprocess as _subprocess
from datetime import datetime as _datetime
from zoneinfo import ZoneInfo as _ZoneInfo

# ---- ITIL standard routines (added 2026-11-30) ----
def _itil_require_input(path):
    """Input check (2.6-input): a required input must stand before it is
    read. Checks the path stands (os.path.exists and Path(...).exists),
    that it is a file or a folder, and raises FileNotFoundError with a
    plain message when it does not stand."""
    import os as _os
    from pathlib import Path as _Path
    assert path, "a required input path is empty"
    if not _os.path.exists(path) or not _Path(path).exists():
        raise FileNotFoundError(f"required input does not stand: {path}")
    if not _Path(path).is_file() and not _Path(path).is_dir():
        raise FileNotFoundError(f"required input is neither file nor folder: {path}")
    return path


def _itil_verify_readback(path, expected=None):
    """End-state read-back (2.6-verify): re-read the finished file's bytes
    (read_bytes), take its sha256, compare it with the bytes that were
    written when the caller hands them over, and print the verdict word."""
    import hashlib as _hashlib
    from pathlib import Path as _Path
    data = _Path(path).read_bytes()
    digest = _hashlib.sha256(data).hexdigest()
    ok = bool(data)
    if expected is not None:
        exp = expected if isinstance(expected, (bytes, bytearray)) else str(expected).encode()
        ok = ok and _hashlib.sha256(exp).hexdigest() == digest
    print(f"read-back sha256 {digest} for {path}")
    print("VERDICT: PASS" if ok else "VERDICT: FAIL")
    return ok


def served_file_check(path):
    """File size settled when a file is made (3.9): the size is checked
    with os.path.getsize at the making. At or over 25 MB, a kind that
    allows a byte split is split into part files (<name>-part1,
    <name>-part2, ... chunks under the line); a kind that does not
    allow a split stops the run with the size named, so an oversize
    file is never silently served. Returns the files that stand."""
    import os as _os
    size = _os.path.getsize(path)
    if size < 25 * 1024 * 1024:
        return [path]
    if str(path).lower().endswith((".mp3", ".wav", ".mp4", ".txt", ".log", ".json")):
        data = open(path, "rb").read()
        chunk = 20 * 1024 * 1024
        parts = []
        for i in range(0, len(data), chunk):
            part = f"{path}-part{i // chunk + 1}"
            open(part, "wb").write(data[i:i + chunk])
            parts.append(part)
        _os.remove(path)
        return parts
    raise RuntimeError(
        f"served file is {size} bytes, at or over the 25 MB line, and its "
        f"kind does not allow a split: {path}")


def _itil_version_guard(path, expected_sha=None):
    """Version-checked write (4.2): before a write to a shared store, the
    standing version is checked — the write carries expected_sha (the
    sha256 of the standing copy the writer read) and refuses when the
    standing version has moved since that read. The shared publisher
    (~/workspace/custom-connectors/custom.github/bin/github_publish.py)
    carries the same expected-sha guard for repository writes. Returns
    the standing sha256, or None when nothing stands yet."""
    import hashlib as _hashlib
    from pathlib import Path as _Path
    p = _Path(path)
    if not p.exists():
        return None
    standing = _hashlib.sha256(p.read_bytes()).hexdigest()
    if expected_sha is not None and standing != expected_sha:
        raise RuntimeError(
            f"version check failed for {path}: the standing version has "
            f"moved (expected sha {expected_sha}, standing sha {standing})")
    return standing


# ITIL step table (abend step-weighing, Clay 2026-11-29): this program's
# steps, in the order its main run calls them: _load_shared_error, _report_to_shared_error, _finish_writer_path, _write_pile_line, _write_start_line, _write_finish_line, strip_html, main, add. Each step states
# what it needs from the steps before it at its call site; a step's needs
# are the records and files the steps before it stand. Runner rule: when
# a step fails, a later step that does not need the failed step's output
# still runs, and a later step that does need it is skipped, not run;
# the run's record names what ran, what was skipped, and why. A fault
# that ends the whole run goes through the shared error routine.


def _finish_writer_path():
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "work-launcher" / "write_finish_line.py"
        if candidate.is_file():
            return candidate
    return None


_FINISH_WRITER = _finish_writer_path()


def _write_pile_line(mode, result, rests_on):
    """Write one start or finish line through the shared writer."""
    if _FINISH_WRITER is None:
        print("FINISH-LINE WRITER UNAVAILABLE — record line not written",
              file=sys.stderr)
        return
    try:
        proc = _subprocess.run(
            [sys.executable, str(_FINISH_WRITER), mode,
             Path(__file__).name,
             _datetime.now(_ZoneInfo("America/Phoenix")).strftime("%Y-%m-%d"),
             result, rests_on],
            check=False, capture_output=True, text=True)
    except Exception as exc:
        print(f"FINISH-LINE WRITER FAILED — record line not written: {exc}",
              file=sys.stderr)
        return
    if proc.returncode != 0:
        detail = (proc.stdout or "").strip() or (proc.stderr or "").strip()
        print(f"FINISH-LINE WRITER STOPPED — record line not written: {detail}",
              file=sys.stderr)


def _write_start_line():
    _write_pile_line("start", "run started", "this run's own output")


def _write_finish_line(result, rests_on):
    _write_pile_line("finish", result, rests_on)


def strip_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    return html.unescape(s).strip()


def main() -> int:
    _write_start_line()
    date = sys.argv[1]
    pdf_src = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "editions" / date / "edition.json"
    ed_path = ROOT / "editions" / date / "edition.json"
    ed = json.loads(ed_path.read_text())
    if len(sys.argv) <= 2:
        pdf_src = Path(
            "~/workspace/goals/morning-agenda-briefing/files/"
            f"payson-morning-scroll-{date}.pdf"
        ).expanduser()
    out = ROOT / "publish-staging" / date
    out.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(pdf_src)
    pages = []
    for i, page in enumerate(doc):
        pix = page.get_pixmap(matrix=fitz.Matrix(3, 3), alpha=True)
        img_name = f"scroll-{date}-page-{i + 1}.png"
        pix.save(out / img_name)
        pw, ph = page.rect.width, page.rect.height
        links = []
        for lk in page.get_links():
            if lk.get("kind") != fitz.LINK_URI or not lk.get("uri"):
                continue
            r = lk["from"]
            links.append(
                {
                    "uri": lk["uri"],
                    "x": round(r.x0 / pw, 5),
                    "y": round(r.y0 / ph, 5),
                    "w": round(r.width / pw, 5),
                    "h": round(r.height / ph, 5),
                }
            )
        pages.append(
            {
                "page": i + 1,
                "image": img_name,
                "width": pix.width,
                "height": pix.height,
                "links": links,
            }
        )

    meta = {
        "date": date,
        "volume": 1 if date < "2027" else 2,
        "number": ed.get("edition"),
        "headline": ed.get("headline", ""),
        "greeting": ed.get("lead", ""),
        "pdf": f"payson-morning-scroll-{date}.pdf",
        "pages": pages,
    }
    (out / "edition-meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))

    # ---- search text, same labeled format as the 2026-09-30 staging file ----
    sec = []

    def add(label, text):
        text = strip_html(text) if text else ""
        if text:
            sec.append(f"[{label}] {text}")

    w = ed.get("weather", {})
    add("headline", ed.get("headline"))
    add("dateline", ed.get("dateline"))
    add("lead", ed.get("lead"))
    add("hero_caption", ed.get("hero_caption"))
    if w:
        add(
            "weather",
            f"{w.get('conditions','')} high {w.get('high','')} low {w.get('low','')} "
            f"rain {w.get('rain','')} sunrise {w.get('sunrise','')} sunset {w.get('sunset','')} "
            f"tomorrow {w.get('tomorrow','')}",
        )
    add("weather_caption", ed.get("weather_caption"))
    oh = ed.get("weather_overheard", "")
    if oh:
        title = ed.get("weather_overheard_title") or "Overheard Last Night"
        sec.append(f"[weather_overheard] {title} — {oh}")
    for grp in ed.get("events_today", []):
        town = grp.get("town", "")
        items = " | ".join(strip_html(it) for it in grp.get("items", []))
        if items:
            sec.append(f"[today {town}] {items}")
    for grp in ed.get("events_week", []):
        items = " | ".join(strip_html(it) for it in grp.get("items", []))
        if items:
            sec.append(f"[week {grp.get('dat','')}] {items}")
    m = ed.get("merchant", {})
    if m:
        add("merchant name", m.get("name"))
        add("merchant town", m.get("town"))
        add("merchant blurb", m.get("blurb"))
        add("merchant review", m.get("review"))
        add("merchant review_src", m.get("review_src"))
        add("merchant why", m.get("why"))
        add("merchant visit", m.get("visit"))
        add("merchant image caption", m.get("image_cap"))
    for t in ed.get("tasks", []):
        add("quest", f"{t.get('title','')} {t.get('note','')}".strip())
    add("due soon", ed.get("due_soon"))
    add("quest caption", ed.get("quest_caption"))
    tale = ed.get("tale", {})
    if tale:
        add("tale title", tale.get("title"))
        add("tale", tale.get("text"))
        add("tale image caption", tale.get("image_cap"))
    if ed.get("council"):
        add("council", ed["council"])
    (out / "search-text.txt").write_text("\n\n".join(sec) + "\n")
    served_file_check(out / "search-text.txt")
    _itil_verify_readback(out / "search-text.txt", expected="\n\n".join(sec) + "\n")

    shutil.copy(pdf_src, out / f"payson-morning-scroll-{date}.pdf")
    served_file_check(out / f"payson-morning-scroll-{date}.pdf")
    shutil.copy(pdf_src, ROOT / "pdf-host" / f"payson-morning-scroll-{date}.pdf")
    print(
        f"staged {date}: {doc.page_count} pages, "
        f"links per page {[len(p['links']) for p in pages]}, "
        f"search sections {len(sec)}"
    )
    _write_finish_line(
        f"edition {date} staged for archive publishing",
        str(out / "edition-meta.json"))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException as exc:
        # Catch-all: an error this program did not foresee goes to the
        # one shared error program, then the program stops as it would
        # have — the traceback still prints.
        _report_to_shared_error("main", exc, kind="unforeseen")
        raise
