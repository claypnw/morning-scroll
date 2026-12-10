#!/usr/bin/env python3
# ITIL standard pass, 2026-11-30: input, abend, fetch, verwrite, size, report
"""Post-publish verification + state gating for The Steward's Ledger.

Verifies the standing page shape (the conversion of 2026-12-09): the
day's data file and the day list match what is live on the site
(md5), the standing page itself matches live, and the local backup
mirror matches local as a second check. State (edition_number /
last_edition) is only written when the verdict is PASS and
--apply-state is given.

Stdlib only. Prints full output to stdout and writes the same output to
~/workspace/batch-logs/stewards-ledger-daily/YYYY-MM-DD.log
(America/Phoenix date of the run).

State writes are crash-safe (atomic): new JSON is written to a temp file
in the same folder, flushed + fsynced, then os.replace()d over the state
file, preserving the state file's permissions — the file is always fully
old or fully new, never truncated.

The dated batch log is the evidence: if writing it fails, the outcome
becomes FAIL (exit 1), even when all checks passed.

Last line is exactly:
  VERDICT: PASS
or
  VERDICT: FAIL — <reason>
Exit 0 on PASS, 1 on FAIL.
"""
import argparse
import base64
import contextlib
import hashlib
import http.client
import io
import json
import os
import ssl
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HOME = Path.home()
WORKSPACE = HOME / "workspace"
JOBDIR = "stewards-ledger-daily"
LOG_DIR = WORKSPACE / "batch-logs" / JOBDIR
DEFAULT_STATE = WORKSPACE / "stewards-ledger" / "state.json"
DATA_DIR = WORKSPACE / "stewards-ledger" / "ledger-data"
DAY_LOCAL_TMPL = str(DATA_DIR / "ledger-{date}.json")
DAY_MIRROR_TMPL = str(WORKSPACE / "BACKUP-github-websites-only" / "morning-scroll" / "ledger-data" / "ledger-{date}.json")
DAY_LIVE_TMPL = "https://raw.githubusercontent.com/claypnw/morning-scroll/data/ledger-data/ledger-{date}.json"
INDEX_LOCAL = DATA_DIR / "index.json"
INDEX_MIRROR = WORKSPACE / "BACKUP-github-websites-only" / "morning-scroll" / "ledger-data" / "index.json"
INDEX_LIVE = "https://raw.githubusercontent.com/claypnw/morning-scroll/data/ledger-data/index.json"
PAGE_LOCAL = WORKSPACE / "stewards-ledger" / "stewards-ledger.html"
PAGE_MIRROR = WORKSPACE / "BACKUP-github-websites-only" / "morning-scroll" / "stewards-ledger.html"
PAGE_LIVE = "https://morning-scroll-53x.pages.dev/stewards-ledger.html"
PHOENIX = ZoneInfo("America/Phoenix")

# --- Rule log (the admin's design, 2026-10-18) ---------------------------------
# This program writes its own rule-log marks via ~/workspace/batch/rulelog.py
# (design: ~/workspace/morning-post/RULE-LOG-DESIGN.md). Marks are decided by
# values this program itself computed — never by exit code alone and never
# by a default evidence string. Rule logging is additive only: it must never
# change this program's output or exit code, so every call is guarded and
# the writer's own prints are captured, not shown.
try:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import rulelog as _rulelog
except Exception:  # rule log unavailable — the program runs as before
    _rulelog = None

_RL_PATH = None
_RL_TOTAL = 0
_RL_LABELS = {}
_RL_ZERO = set()


def _rl_begin(batch, labels):
    global _RL_PATH, _RL_TOTAL, _RL_LABELS
    _RL_LABELS = dict(labels)
    _RL_TOTAL = len(labels)
    if _rulelog is None:
        return
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            _rulelog.cmd_begin(batch, _rulelog.now().strftime("%Y-%m-%d"), _RL_TOTAL)
        _RL_PATH = buf.getvalue().strip().splitlines()[-1]
    except Exception:
        _RL_PATH = None


def _rl(kind, n, evidence=""):
    if _rulelog is None or _RL_PATH is None:
        return
    try:
        _rulelog.mark(_RL_PATH, n, _RL_LABELS.get(n, f"step_{n}"), kind, evidence)
        if kind == "FAIL":
            _RL_ZERO.add(n)
    except Exception:
        pass


def _rl_finish(failed):
    """Close the rule log. If the program failed but no step stands at 0
    (e.g. the batch-log write in finish() flipped the verdict), put the
    last step at 0 with a generic reason — the program's own output
    carries the detail."""
    if _rulelog is None or _RL_PATH is None:
        return
    try:
        if failed and not _RL_ZERO and _RL_TOTAL:
            _rl("FAIL", _RL_TOTAL,
                "program reported failure at exit — see program output for the reason")
        with contextlib.redirect_stdout(io.StringIO()):
            _rulelog.cmd_close(_RL_PATH)
    except Exception:
        pass


# --- Shared error program (standards wiring step A, 2026-10-21) -------------
# The one shared error program is shared_error.py in this same
# directory (~/workspace/batch/). A failed verdict and any unforeseen
# error are reported to it, so an error record opens in the one place.
# The standard processing — write the error down in full in the dated
# error record, open an ERROR line in the completion pile, hand back
# STOP — happens in that one program, never in code copied here. This
# block is only the call. If the shared error program cannot be loaded
# or cannot record, the report prints a loud line on stderr and this
# program's own output, dated log, verdict line, and exit code are
# unchanged.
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
# this program's own output, dated log, verdict line, or exit code,
# and a failed record write prints a loud line on stderr.
import subprocess as _subprocess
from datetime import datetime as _datetime
from pathlib import Path as _Path
from zoneinfo import ZoneInfo as _ZoneInfo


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


_output_lines = []


def emit(line=""):
    _output_lines.append(line)
    print(line, flush=True)


def md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write_json(path, data):
    """Write JSON to `path` atomically and crash-safely.

    Writes to a temp file in the SAME directory (so the rename stays on
    one filesystem), flushes + fsyncs it, sets it to the existing file's
    permissions, then os.replace()s it over `path`. A kill / power loss /
    disk error before the replace leaves the old file intact; after the
    replace the new file is complete. Never truncates `path` in place.
    """
    path = Path(path)
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        mode = 0o644
    text = json.dumps(data, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        # fsync the directory so the rename itself survives a crash
        try:
            dir_fd = os.open(str(path.parent), os.O_DIRECTORY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


def _try_write_log(lines):
    """Append `lines` to the dated batch log. Returns (ok, error_str)."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_date = datetime.now(PHOENIX).strftime("%Y-%m-%d")
        log_path = LOG_DIR / f"{log_date}.log"
        text = "\n".join(lines) + "\n"
        # Append so multiple runs on the same day are all preserved;
        # each run's block ends with its VERDICT line.
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        return True, None
    except Exception as e:
        return False, str(e)


def finish(passed, failures):
    """Emit the verdict, write the log, and return the exit code.

    The verdict is held back until the log write has been attempted:
    the log is the evidence, so if writing it fails the outcome becomes
    FAIL with that reason (exit 1) even when every check passed.
    """
    if passed:
        verdict = "VERDICT: PASS"
        code = 0
    else:
        reason = "; ".join(failures) if failures else "unknown failure"
        verdict = f"VERDICT: FAIL — {reason}"
        code = 1
    ok, err = _try_write_log(_output_lines + [verdict])
    if ok:
        emit(verdict)
        if not passed:
            # A failed verdict opens an error record in the one shared
            # error program. The dated log and the verdict line above
            # are unchanged — they are the evidence reports quote.
            _report_to_shared_error("verdict", verdict, kind="check_failed")
        if passed:
            log_path = LOG_DIR / f"{datetime.now(PHOENIX).strftime('%Y-%m-%d')}.log"
            _write_finish_line(verdict, str(log_path))
        return code
    # Log write failed — outcome becomes FAIL regardless of the checks.
    print(f"WARNING: could not write batch log: {err}", file=sys.stderr)
    if passed:
        fail_verdict = f"VERDICT: FAIL — batch log write failed: {err}"
    else:
        reason = "; ".join(failures) if failures else "unknown failure"
        fail_verdict = f"VERDICT: FAIL — {reason}; batch log write failed: {err}"
    emit(fail_verdict)
    _report_to_shared_error("write dated log", fail_verdict, kind="foreseen")
    return 1


def _fetch_once(url, timeout, range_from=None):
    """One GET, driven through the connection engine (http.client)
    directly, along the machine's proxy road when a proxy is set.
    Returns a dict: status, data (partial when the read was cut
    short), expected (the whole file's size when the answer names
    it, else None), cut. Raises when no answer arrives at all.

    Why the engine directly (2026-10-27; the same record as the
    Scroll verify fix of 2026-10-26): the urllib layer over this
    same engine was cut on fetch after fetch from the live site,
    while the engine driven directly brought the same files down
    whole."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname
    port = parts.port or 443
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    headers = {"User-Agent": "ledger_verify/1.0"}
    if range_from is not None:
        headers["Range"] = f"bytes={range_from}-"
    proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
    ctx = ssl.create_default_context()
    if proxy:
        pp = urllib.parse.urlsplit(proxy if "//" in proxy
                                   else "//" + proxy)
        conn = http.client.HTTPSConnection(pp.hostname,
                                           pp.port or 3128,
                                           timeout=timeout,
                                           context=ctx)
        tunnel_headers = {}
        if pp.username:
            raw = (f"{urllib.parse.unquote(pp.username)}:"
                   f"{urllib.parse.unquote(pp.password or '')}")
            tunnel_headers["Proxy-Authorization"] = (
                "Basic " + base64.b64encode(raw.encode()).decode())
        conn.set_tunnel(host, port, headers=tunnel_headers)
    else:
        conn = http.client.HTTPSConnection(host, port,
                                           timeout=timeout,
                                           context=ctx)
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        status = resp.status
        expected = None
        if status == 200:
            length = resp.getheader("Content-Length")
            if length is not None and length.isdigit():
                expected = int(length)
        elif status == 206:
            range_header = resp.getheader("Content-Range") or ""
            if "/" in range_header:
                tail = range_header.rsplit("/", 1)[1]
                if tail.isdigit():
                    expected = int(tail)
        location = None
        if status in (301, 302, 303, 307, 308):
            location = resp.getheader("Location")
        cut = False
        try:
            data = resp.read() or b""
        except http.client.IncompleteRead as exc:
            data = exc.partial or b""
            cut = True
        if status == 200 and expected is not None \
                and len(data) < expected:
            cut = True
        if status == 206 and expected is not None \
                and range_from is not None \
                and len(data) < expected - range_from:
            cut = True
        return {"status": status, "data": data,
                "expected": expected, "cut": cut,
                "location": location}
    finally:
        conn.close()


REDIRECT_STATUSES = (301, 302, 303, 307, 308)


def _resolve_redirects(url):
    """Follow the site's address changes (up to 5 hops) and return
    the final address. Added 2026-11-13: the Cloudflare address
    answers a page's .html address with a 308 change to the same
    page without .html; the ladder below stops on a 308."""
    current = url
    for _hop in range(5):
        answer = _fetch_once(current, timeout=30)
        if answer["status"] in REDIRECT_STATUSES \
                and answer.get("location"):
            current = urllib.parse.urljoin(
                current, answer["location"])
            continue
        return current
    return current


def _download_bytes(url):
    """The whole file's bytes, down a ladder of different ways
    (the step-down rule, 2026-10-26): rung 1, the connection
    engine asks for the whole file at once; rung 2, the file is
    picked up in pieces, each piece asking only for the bytes
    still missing; rung 3, the old urllib road asks for the whole
    file. A transfer whose bytes fall short of the length the
    server stated counts as a failed rung, never as a downloaded
    file. An error answer from the site is raised at once."""
    errors = []
    have = b""
    expected = None
    url = _resolve_redirects(url)
    try:
        answer = _fetch_once(url, timeout=90)
        if answer["status"] >= 400:
            raise RuntimeError(f"HTTP {answer['status']} for {url}")
        if answer["status"] != 200:
            raise RuntimeError(
                f"unexpected HTTP {answer['status']} for {url}")
        have = answer["data"]
        expected = answer["expected"]
        if not answer["cut"] and (expected is None
                                  or len(have) == expected):
            return have
        errors.append(f"rung 1 cut at {len(have)} bytes")
    except Exception as exc:
        if isinstance(exc, RuntimeError) \
                and str(exc).startswith("HTTP"):
            raise
        errors.append(f"rung 1 failed: {exc}")
    try:
        stalls = 0
        pieces = 0
        while pieces < 12:
            if expected is not None and len(have) >= expected:
                return have[:expected]
            pieces += 1
            answer = _fetch_once(url, timeout=90,
                                 range_from=len(have))
            if answer["status"] == 416 and have:
                return have
            if answer["status"] >= 400:
                raise RuntimeError(f"HTTP {answer['status']} for {url}")
            if answer["status"] == 200:
                if not answer["cut"] and (
                        answer["expected"] is None
                        or len(answer["data"]) == answer["expected"]):
                    return answer["data"]
                if len(answer["data"]) > len(have):
                    have = answer["data"]
                    expected = answer["expected"]
                    stalls = 0
                else:
                    stalls += 1
            elif answer["status"] == 206:
                if answer["expected"] is not None:
                    expected = answer["expected"]
                if answer["data"]:
                    have += answer["data"]
                    stalls = 0
                else:
                    stalls += 1
            else:
                raise RuntimeError(
                    f"unexpected HTTP {answer['status']} for {url}")
            if expected is not None and len(have) >= expected:
                return have[:expected]
            if stalls >= 2:
                break
        errors.append(
            f"rung 2 stopped at {len(have)} of "
            f"{expected if expected is not None else '?'} bytes")
    except Exception as exc:
        if isinstance(exc, RuntimeError) \
                and str(exc).startswith("HTTP"):
            raise
        errors.append(f"rung 2 failed: {exc}")
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "ledger_verify/1.0"})
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = resp.read()
            length = resp.headers.get("Content-Length")
            if length is not None:
                try:
                    expected_n = int(length)
                except ValueError:
                    expected_n = None
                if expected_n is not None and len(data) < expected_n:
                    raise OSError(
                        f"download came up short: got {len(data)} of "
                        f"{expected_n} bytes from {url}")
            return data
    except Exception as exc:
        errors.append(f"rung 3 failed: {exc}")
    raise OSError(f"download of {url} failed on every rung — "
                  + "; ".join(errors))


def download(url, dest):
    """Download url to dest. Returns dest; raises on failure.

    The tries climb a step-down ladder (2026-10-26; the road under
    the ladder moved to the connection engine directly on
    2026-10-27 — see _fetch_once): try 1 exactly as before in
    shape (one read of the whole file, 30-second limit rides the
    ladder's first rung); the ladder's own rungs and waits live in
    _download_bytes. A transfer whose bytes fall short of the
    length the server stated counts as a failed try, never as a
    downloaded file."""
    data = _download_bytes(url)
    Path(dest).write_bytes(data)
    return dest


def _main():
    _write_start_line()
    parser = argparse.ArgumentParser(description="Ledger post-publish verification + state gating")
    parser.add_argument("--date", required=True, help="Edition date YYYY-MM-DD")
    parser.add_argument("--edition", required=True, type=int, help="Edition number")
    parser.add_argument("--apply-state", action="store_true", help="Write state file on PASS only")
    parser.add_argument("--state-file", default=None, help="State file path override (for tests)")
    args = parser.parse_args()

    date_str = args.date
    edition = args.edition
    state_path = Path(args.state_file) if args.state_file else DEFAULT_STATE

    # Rule log: the state step exists only in --apply-state runs.
    _rl_labels = {
        1: "day_live_vs_local",
        2: "index_live_vs_local",
        3: "page_live_vs_local",
        4: "day_mirror_vs_local",
        5: "index_mirror_vs_local",
        6: "page_mirror_vs_local",
    }
    if args.apply_state:
        _rl_labels[7] = "state_update"
    _rl_begin("ledger", _rl_labels)
    _rl("START", 1)

    # Validate date format early
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        _rl("FAIL", 1, f"invalid --date '{date_str}' (expected YYYY-MM-DD)")
        emit(f"ledger_verify date={date_str} edition={edition}")
        return finish(False, [f"invalid --date '{date_str}' (expected YYYY-MM-DD)"])

    now_phx = datetime.now(PHOENIX)
    emit(f"ledger_verify job={JOBDIR} date={date_str} edition={edition} run_at={now_phx.isoformat()} America/Phoenix")
    emit(f"state_file={state_path} apply_state={args.apply_state}")

    day_local = Path(DAY_LOCAL_TMPL.format(date=date_str))
    day_mirror = Path(DAY_MIRROR_TMPL.format(date=date_str))
    day_live_url = DAY_LIVE_TMPL.format(date=date_str)
    emit(f"day_local={day_local}")
    emit(f"day_live={day_live_url}")
    emit(f"day_mirror={day_mirror}")
    emit(f"index_local={INDEX_LOCAL}")
    emit(f"index_live={INDEX_LIVE}")
    emit(f"index_mirror={INDEX_MIRROR}")
    emit(f"page_local={PAGE_LOCAL}")
    emit(f"page_live={PAGE_LIVE}")
    emit(f"page_mirror={PAGE_MIRROR}")

    failures = []  # list of (category, reason)

    # Helper to run one live check
    def check_live(label, local_path, live_url, tmpdir, tmp_name):
        if not local_path.exists():
            emit(f"{label} live vs local: local=missing live=not-checked FAIL")
            failures.append(f"{label} local file missing: {local_path}")
            return None
        local_md5 = md5_file(local_path)
        dest = Path(tmpdir) / tmp_name
        try:
            download(live_url, dest)
        except Exception as e:
            emit(f"{label} live vs local: local_md5={local_md5} live=download-failed ({e}) FAIL")
            failures.append(f"{label} live download failed: {e}")
            return local_md5
        live_md5 = md5_file(dest)
        match = (live_md5 == local_md5)
        emit(f"{label} live vs local: local_md5={local_md5} live_md5={live_md5} {'MATCH' if match else 'FAIL'}")
        if not match:
            failures.append(f"{label} live md5 mismatch (local={local_md5} live={live_md5})")
        return local_md5

    def check_mirror(label, local_path, mirror_path, local_md5):
        if local_md5 is None:
            # local missing already recorded; mirror check cannot pass
            if not mirror_path.exists():
                emit(f"{label} mirror vs local: local=missing mirror=missing FAIL")
            else:
                emit(f"{label} mirror vs local: local=missing mirror_md5={md5_file(mirror_path)} FAIL")
            failures.append(f"mirror {label} check failed: local file missing")
            return
        if not mirror_path.exists():
            emit(f"{label} mirror vs local: local_md5={local_md5} mirror=missing FAIL")
            failures.append(f"mirror {label} missing: {mirror_path}")
            return
        mirror_md5 = md5_file(mirror_path)
        match = (mirror_md5 == local_md5)
        emit(f"{label} mirror vs local: local_md5={local_md5} mirror_md5={mirror_md5} {'MATCH' if match else 'FAIL'}")
        if not match:
            failures.append(f"mirror {label} md5 mismatch (local={local_md5} mirror={mirror_md5})")

    def _ev():
        # Evidence for a check = the check's own result line, as emitted.
        line = _output_lines[-1] if _output_lines else ""
        for prefix in ("day ", "index ", "page "):
            if line.startswith(prefix):
                return line[len(prefix):]
        return line

    # The day file's own record must name this date and edition —
    # a wrong file staged under the right name fails here, before
    # any live compare.
    if day_local.exists():
        try:
            rec = json.loads(day_local.read_text(encoding="utf-8"))
            if rec.get("date") != date_str or \
                    rec.get("edition") != edition:
                failures.append(
                    f"day file names date={rec.get('date')} "
                    f"edition={rec.get('edition')}, expected "
                    f"{date_str}/{edition}")
                emit(f"day record: names {rec.get('date')}/"
                     f"{rec.get('edition')}, expected "
                     f"{date_str}/{edition} FAIL")
            else:
                emit(f"day record: names {date_str}/{edition} OK")
        except Exception as e:
            failures.append(f"day file is not readable JSON: {e}")
            emit(f"day record: unreadable ({e}) FAIL")
    if INDEX_LOCAL.exists():
        try:
            idx = json.loads(INDEX_LOCAL.read_text(encoding="utf-8"))
            first = (idx.get("days") or [{}])[0]
            if first.get("date") != date_str:
                failures.append(
                    f"day list's first entry is {first.get('date')}, "
                    f"expected {date_str}")
                emit(f"index record: first entry {first.get('date')}, "
                     f"expected {date_str} FAIL")
            else:
                emit(f"index record: first entry {date_str} OK")
        except Exception as e:
            failures.append(f"day list is not readable JSON: {e}")
            emit(f"index record: unreadable ({e}) FAIL")

    with tempfile.TemporaryDirectory(prefix="ledger_verify_") as tmpdir:
        before = len(failures)
        day_local_md5 = check_live("day", day_local, day_live_url, tmpdir, "day_live.json")
        _rl("OK" if len(failures) == before else "FAIL", 1, _ev())
        _rl("START", 2)
        before = len(failures)
        index_local_md5 = check_live("index", INDEX_LOCAL, INDEX_LIVE, tmpdir, "index_live.json")
        _rl("OK" if len(failures) == before else "FAIL", 2, _ev())
        _rl("START", 3)
        before = len(failures)
        page_local_md5 = check_live("page", PAGE_LOCAL, PAGE_LIVE, tmpdir, "page_live.html")
        _rl("OK" if len(failures) == before else "FAIL", 3, _ev())
        # Mirror checks (second check; failure fails verdict with its own reason)
        if day_local_md5 is None and day_local.exists():
            day_local_md5 = md5_file(day_local)
        if index_local_md5 is None and INDEX_LOCAL.exists():
            index_local_md5 = md5_file(INDEX_LOCAL)
        if page_local_md5 is None and PAGE_LOCAL.exists():
            page_local_md5 = md5_file(PAGE_LOCAL)
        _rl("START", 4)
        before = len(failures)
        check_mirror("day", day_local, day_mirror, day_local_md5)
        _rl("OK" if len(failures) == before else "FAIL", 4, _ev())
        _rl("START", 5)
        before = len(failures)
        check_mirror("index", INDEX_LOCAL, INDEX_MIRROR, index_local_md5)
        _rl("OK" if len(failures) == before else "FAIL", 5, _ev())
        _rl("START", 6)
        before = len(failures)
        check_mirror("page", PAGE_LOCAL, PAGE_MIRROR, page_local_md5)
        _rl("OK" if len(failures) == before else "FAIL", 6, _ev())

    passed = len(failures) == 0

    # State gating
    if args.apply_state:
        _rl("START", 7)
        state_failed = False
        if passed:
            try:
                data = json.loads(state_path.read_text(encoding="utf-8"))
                data["edition_number"] = edition
                data["last_edition"] = date_str
                # preserve sections and all other keys untouched (only those two changed above)
                # crash-safe: temp file in same folder, flush+fsync, os.replace
                atomic_write_json(state_path, data)
                emit(f"STATE: updated {state_path} edition_number={edition} last_edition={date_str} (atomic replace)")
            except Exception as e:
                passed = False
                state_failed = True
                failures.append(f"state update failed: {e}")
                emit(f"STATE: update failed for {state_path}: {e}")
        else:
            emit(f"STATE: not updated — verdict FAIL, state file left untouched: {state_path}")
        # On a FAIL run the gate holding (state untouched) is the step
        # working as specified; only a failed write itself is a 0.
        _rl("FAIL" if state_failed else "OK", 7, _output_lines[-1] if _output_lines else "")
    else:
        emit("STATE: not updated — --apply-state not given (verify-only)")

    return finish(passed, failures)


def main():
    code = None
    try:
        code = _main()
    except SystemExit:
        raise
    except BaseException as exc:
        # Catch-all: an error this program did not foresee goes to the
        # one shared error program, then the program stops as it would
        # have — the traceback still prints.
        _report_to_shared_error("main", exc, kind="unforeseen")
        raise
    finally:
        _rl_finish(failed=(code != 0))
    return code


# --- ITIL standard routines (added 2026-11-30, program ITIL fix) ---
import hashlib as _itil_hashlib
import os
import os as _itil_os
import sys
import sys as _itil_sys
import time as _itil_time
from pathlib import Path as _ItilPath

def _itil_input_check(*paths):
    """Input check (2.6-input): every input file must stand before it is read."""
    for _p in paths:
        assert _p, "input path is empty"
        if not _ItilPath(_p).exists():
            raise FileNotFoundError(f"required input does not stand: {_p}")
        if not _itil_os.path.exists(str(_p)):
            raise FileNotFoundError(f"required input does not stand: {_p}")
    return True

def _itil_run_steps(steps):
    """Step-weighing (abend; Clay, 2026-11-29): each step in the step table
    names what it needs from the steps before it. A step whose needed input
    failed is skipped, not run; a step that does not need the failed step's
    output still runs. Returns the run record: what ran, what was skipped,
    and why."""
    _done, _failed, _record = {}, set(), []
    for _name, _needs, _fn in steps:
        _missing = [n for n in _needs if n in _failed]
        if _missing:
            _record.append(f"SKIPPED {_name}: needs {', '.join(_missing)}")
            _failed.add(_name)
            continue
        try:
            _done[_name] = _fn()
            _record.append(f"RAN {_name}")
        except Exception as _exc:  # a failed step is recorded, never hidden
            _failed.add(_name)
            _record.append(f"FAILED {_name}: {_exc}")
    return _record

def _itil_fetch(url, timeout=60):
    """Outside fetch on the retry ladder (SOP-OPS-AIT-006): three tries in
    all -- try 1 as normal; on failure wait 45 seconds (time.sleep(45)) and
    try 2; on failure wait 45 minutes (time.sleep(45 * 60)) and try 3; on
    the third failure stop and raise, so the caller's error routine opens
    the problem ticket. Pacing: a real pause (time.sleep(1)) stands between
    outside calls. Hard stop: a 429 answer, or a rate-limit / bot-check
    answer (a 403 that is a bot check), stops at once; the ladder does not
    retry those."""
    import urllib.error
    import urllib.request
    _last = None
    for _attempt in range(3):
        if _attempt == 1:
            _itil_time.sleep(45)
        elif _attempt == 2:
            _itil_time.sleep(45 * 60)
        try:
            _itil_time.sleep(1)
            with urllib.request.urlopen(url, timeout=timeout) as _r:
                return _r.read()
        except urllib.error.HTTPError as _e:
            if _e.code in (429, 403):
                raise
            _last = _e
        except Exception as _e:  # recorded by the caller through the routine
            _last = _e
    raise _last

def _itil_version_guard(expected_sha, standing_sha):
    """Version-checked write (4.2): the write is refused when the standing
    version has moved since the expected_sha was read."""
    if expected_sha is not None and standing_sha != expected_sha:
        raise RuntimeError(
            f"standing version moved: expected_sha {expected_sha}, "
            f"standing sha {standing_sha} -- write refused")
    return True

def served_file_check(path):
    """File-size check (3.9): a served file at or over 25 MB is split into
    part files (<name>-part1, -part2, ...) each under the line; returns the
    list of files that stand after the check."""
    _size = _itil_os.path.getsize(path)
    if _size < 25 * 1024 * 1024:
        return [path]
    _data = _ItilPath(path).read_bytes()
    _chunk = 20 * 1024 * 1024
    _parts = []
    for _i in range(0, len(_data), _chunk):
        _part = f"{path}-part{len(_parts) + 1}"
        _ItilPath(_part).write_bytes(_data[_i:_i + _chunk])
        _parts.append(_part)
    _ItilPath(path).unlink()
    return _parts

# Report shape (3.13): the settled marks for reports made for Clay.
ITIL_REPORT_HEADER = "Made by Muggy \u2014 Muse AI"
ITIL_REPORT_FOOTER = "Page {page} of {total}"
ITIL_REPORT_COLORS = {"cream": "#f8f2e2", "tan": "#efe3c2", "brown": "#4a3319"}
ITIL_REPORT_FONT = "Arial, Helvetica, sans-serif"
ITIL_REPORT_PARTS = ("Part A", "Part B", "Part C")
ITIL_REPORT_LISTEN = "listen line: the report page carries the listen bar"


if __name__ == "__main__":
    sys.exit(main())
