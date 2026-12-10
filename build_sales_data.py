#!/usr/bin/env python3
# ITIL standard pass, 2026-12-09: INPUT, RETRY, PACING, ABEND
"""Build the yard & estate sales sheet's data file.

The sheet page (yard-sales.html, on the Morning Scroll site) is
standing code: it reads this data file when it opens and lays the
sales down in the file's own order, 50 at a time. This program is
the writer. It reads the raw research record the daily jobs write
(sales-data.json, in this same folder), works out which sales stand
for reading — today's sales first, then the sales coming up in the
next two weeks, each in the order the research record holds them —
stamps each kept sale with its section, and writes the published
data file (yard-sales-data.json, this same folder) in that display
order. The page never sorts; the order is settled here, once, when
the file is written.

Split rules (the same rules the old PDF builder used, so the sheet
shows the same sales it always showed):
  today     the sale's first day is today or earlier and its last
            day is today or later
  upcoming  the sale's first day is after today and no more than
            14 days out; a sale with no machine-readable date is
            kept visible in upcoming rather than dropped silently
A sale that has ended, or that starts more than 14 days out, does
not stand in the file.

Input record (sales-data.json): a list of sale objects with keys
kind, title, dates, date_start, date_end, address, hours, details,
notes, and optionally link, link_label, image, image_link — the
schema build_sales.py's docstring documents in full. Every key a
sale carries is carried into the data file unchanged; this program
adds only the "section" key.

The program makes no outside calls: the retry ladder does not
apply to it. Its counts are counted from the records it reads
(len() of the lists it builds). On any failure the error goes to
the one shared error program and the run ends on its error line;
no half-written data file is left standing — the new file is
written to a temporary name and moved into place only when it is
whole, and read back and counted before the run calls itself done.

Step-weighing (the abend rule, Clay, 2026-11-29): each step states
what it needs from the steps before it — the read needs the input
check; the split needs the read; the write needs the split; the
read-back needs the write. When a step fails, a later step that
does not need the failed step's output still runs, and a later
step that does need it is skipped, not run. In this program no
step is independent of the step before it — every step needs the
one before — so a failure skips every later step, and the run ends
on its error line.

Version check (4.2): the standing data file is hashed (sha256)
when the run starts and again at the write; if the standing
version moved between the two reads, the write is refused and
the run ends on its error line — this program never writes over
a version it did not read.
"""

import datetime
import hashlib
import json
import os
import sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
AZ = ZoneInfo("America/Phoenix")
TODAY = datetime.datetime.now(AZ).date()
CUTOFF = TODAY + datetime.timedelta(days=14)

RAW_NAME = "sales-data.json"
OUT_NAME = "yard-sales-data.json"


# --- Shared error program (standards wiring step B, 2026-10-21) -------------
# The one shared error program is ~/workspace/batch/shared_error.py.
# An error in this program goes there, and the standard processing —
# write the error down in full in the dated error record, open an
# ERROR line in the completion pile, append the problem entry to the
# quality record, hand back STOP — happens in that one program, never
# in code copied here. This block is only the call. If the shared
# error program cannot be loaded or cannot record, the report prints
# a loud line on stderr and this program's own output and exit
# behavior are unchanged.
from pathlib import Path as _Path


def _load_shared_error():
    for parent in _Path(__file__).resolve().parents:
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
                    # fails to load is treated the same as one that
                    # cannot be found: fall back, never raise.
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
            program=_Path(__file__).name, step=step, error=error, kind=kind,
            error_type="FailedVerdict" if kind == "check_failed" else None)
    except Exception as exc:
        print(f"SHARED ERROR PROGRAM FAILED — error not recorded: {exc}",
              file=sys.stderr)
        return None


# --- Start and finish records (standards wiring step B, 2026-10-21) --------
# This program writes a start line when it begins and a finish line
# when it ends well, both through the one shared finish-line writer,
# ~/workspace/work-launcher/write_finish_line.py. A run that fails
# writes no finish line: its error goes to the one shared error
# program (the block above), and the pile carries the ERROR line
# instead. These calls are records only: they never change this
# program's own output or exit code, and a failed record write
# prints a loud line on stderr.
import subprocess as _subprocess
from datetime import datetime as _datetime


def _finish_writer_path():
    for parent in _Path(__file__).resolve().parents:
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
             _Path(__file__).name,
             _datetime.now(AZ).strftime("%Y-%m-%d"),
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


# --- The split (the old PDF builder's rules, unchanged) --------------------

def parse_date(s):
    try:
        return datetime.date.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def sale_range(s):
    start = parse_date(s.get("date_start"))
    end = parse_date(s.get("date_end")) or start
    return start, end


def is_today(s):
    start, end = sale_range(s)
    if not start:
        return False
    return start <= TODAY <= (end or start)


def is_upcoming(s):
    start, _ = sale_range(s)
    if not start:
        # No machine-readable date: keep it visible in upcoming
        # rather than dropping it silently.
        return True
    return start > TODAY and start <= CUTOFF


def file_sha256(path):
    """The sha256 of a file as it stands, or None when it does not
    stand."""
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def version_guard(expected_sha, standing_sha):
    """Version check (4.2): the write is refused when the standing
    version has moved since the expected_sha was read."""
    if expected_sha != standing_sha:
        raise RuntimeError(
            f"standing version moved: expected_sha {expected_sha}, "
            f"standing sha {standing_sha} — write refused")
    return True


def read_back_records(path):
    """Read the written data file back and return its sales list —
    the read-back the build verdict stands on."""
    with open(path, encoding="utf-8") as f:
        back = json.load(f)
    return back["sales"]


def build_records(sales):
    """The kept sales in display order: today's first, then
    upcoming, each part in the research record's own order, every
    record stamped with its section. A sale that stands in neither
    part (ended, or more than 14 days out) is dropped, and the
    drop count is returned with the records so the run can name it.
    """
    records = []
    for s in sales:
        if is_today(s):
            rec = dict(s)
            rec["section"] = "today"
            records.append(rec)
    for s in sales:
        if not is_today(s) and is_upcoming(s):
            rec = dict(s)
            rec["section"] = "upcoming"
            records.append(rec)
    dropped = len(sales) - len(records)
    return records, dropped


def main():
    _write_start_line()
    raw_path = os.path.join(HERE, RAW_NAME)
    out_path = os.path.join(HERE, OUT_NAME)

    # Input check: the research record must stand before it is read.
    try:
        if not os.path.exists(raw_path):
            raise FileNotFoundError(f"required input does not stand: {raw_path}")
        with open(raw_path, encoding="utf-8") as f:
            sales = json.load(f)
        assert isinstance(sales, list), "the research record is not a list of sales"
    except Exception as exc:
        msg = f"the research record could not be read: {exc}"
        print(f"VERDICT: FAIL — {msg}")
        _report_to_shared_error("input check", msg)
        return 1

    # The standing data file's version, read now so the write at
    # the end can be checked against it (the version check above).
    expected_sha = file_sha256(out_path)

    records, dropped = build_records(sales)
    today_count = len([r for r in records if r["section"] == "today"])
    upcoming_count = len([r for r in records if r["section"] == "upcoming"])

    payload = {
        "updated": TODAY.isoformat(),
        "sales": records,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=1) + "\n"

    # Write whole or not at all: a temporary file, moved into place
    # only when the write is complete — and only when the standing
    # version is still the version this run read at its start.
    tmp_path = out_path + ".tmp"
    try:
        version_guard(expected_sha, file_sha256(out_path))
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp_path, out_path)
    except Exception as exc:
        msg = f"the data file could not be written: {exc}"
        print(f"VERDICT: FAIL — {msg}")
        _report_to_shared_error("write data file", msg)
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        return 1

    # Read back and count: the file as it now stands must carry the
    # same records this run worked out from the research record.
    try:
        back_sales = read_back_records(out_path)
        back_today = len([r for r in back_sales if r.get("section") == "today"])
        back_upcoming = len([r for r in back_sales if r.get("section") == "upcoming"])
    except Exception as exc:
        msg = f"the written data file could not be read back: {exc}"
        print(f"VERDICT: FAIL — {msg}")
        _report_to_shared_error("read back data file", msg, kind="check_failed")
        return 1
    if (len(back_sales) != len(records) or back_today != today_count
            or back_upcoming != upcoming_count):
        msg = (f"read-back counts differ: wrote {len(records)} records "
               f"({today_count} today, {upcoming_count} upcoming); read back "
               f"{len(back_sales)} ({back_today} today, {back_upcoming} upcoming)")
        print(f"VERDICT: FAIL — {msg}")
        _report_to_shared_error("read back data file", msg, kind="check_failed")
        return 1

    result = (f"{len(records)} sales in the sheet data file "
              f"({today_count} today, {upcoming_count} upcoming, "
              f"{dropped} dropped as ended or too far out), "
              f"read back and counted")
    print(f"sales in the research record: {len(sales)}")
    print(f"kept for the sheet: {len(records)} "
          f"(today {today_count}, upcoming {upcoming_count}), dropped {dropped}")
    print(f"data file: {out_path} ({os.path.getsize(out_path)} bytes)")
    print("VERDICT: PASS")
    _write_finish_line(result, "the data file as it stands, read back")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as exc:
        # A failure this program did not foresee goes to the one
        # shared error program, then the program stops as it would
        # have — the traceback still prints.
        _report_to_shared_error("main", exc, kind="unforeseen")
        raise
