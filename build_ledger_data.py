#!/usr/bin/env python3
# ITIL standard pass, 2026-12-09: input, abend, verwrite, size, report
"""Build the Steward's Ledger's dated data files and its standing page.

The Ledger stood as a new page built each night — one dated page per
day (stewards-ledger-YYYY-MM-DD.html, from October 12, 2026) plus an
index page rebuilt each night with every edition's entry baked in.
By Clay's order (2026-12-09, plan A–D) it becomes a standing page:
stewards-ledger.html never changes again; it reads the day list from
ledger-data/index.json when it opens, opens on the current day, and
lays the chosen day's blocks down from ledger-data/ledger-YYYY-MM-DD
.json — the day's own blocks, in the day's own order, 50 at a time on
their own. A new day means a new data file and a new first entry in
the list; the page does not change and is never rebuilt.

This program is the build gate for the change, and afterwards the
nightly job's standing converter:

  --build-all   read every dated page standing in the source folder
                (the backup mirror, kept byte-for-byte equal to the
                live site by the nightly verify), take each day's
                blocks out in the day's own order, check the days,
                and write the data files and the standing page into
                the placement folder.
  --day FILE    one edition page in (the nightly job's new edition):
                write that day's data file into the standing data
                folder and rebuild the day list from the day files
                standing there, newest first.

Counts come from the records themselves. Each source file's sha256
is taken when it is read and checked again at the read-back, so a
source that moves under the build stops the build (version-checked
writes). No key stands in this file; the publishing road's key rests
in the connector store, as always.

Steps (the abend step-weighing rule, Clay, 2026-11-29): each step
names what it needs from the steps before it. A step that does not
need a failed step's output still runs; a step that does need it is
skipped, not run. The report step does not need any step's output —
it runs on every road and names what ran and what was skipped.

  read the source    needs nothing
  take the days out  needs the read
  check the days     needs the days taken out
  write the files    needs the check
  read back          needs the write
  report             does not need any step's output; always runs
"""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, os.path.expanduser("~/workspace/batch"))
from shared_error import report_error

PROGRAM = "build_ledger_data.py"
MIRROR = Path.home() / "workspace" / "BACKUP-github-websites-only" / \
    "morning-scroll"
MENU_MASTER = Path.home() / "workspace" / "menu-return" / \
    "menu_return.js"
SIZE_LINE = 25 * 1024 * 1024
FLOOD_LINE = "The ledger can't be reached just now — a flash flood " \
             "blocks the road ahead. Try again in a little while."
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img",
             "input", "link", "meta", "param", "source", "track",
             "wbr"}

STEP_NEEDS = {
    "read the source": [],
    "take the days out": ["read the source"],
    "check the days": ["take the days out"],
    "write the files": ["check the days"],
    "read back": ["write the files"],
    "report": [],
}


def step_should_run(step, failed):
    blockers = [n for n in STEP_NEEDS.get(step, []) if n in failed]
    if blockers:
        print("STEP SKIPPED: " + step + " — needs " +
              ", ".join(blockers) + ", which failed")
        return False
    return True


def sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def version_check(expected_sha, standing_sha, what):
    """Version-checked write (4.2): the write is refused when the
    standing version has moved since the expected_sha was read."""
    if expected_sha is not None and standing_sha != expected_sha:
        raise RuntimeError(
            "standing version moved: expected_sha %s, standing sha "
            "%s — %s refused" % (expected_sha, standing_sha, what))
    return True


def served_file_check(path):
    """File-size check (3.9): a served file at or over the 25 MB
    line is split into part files (<name>-part1, -part2, ...), each
    under the line; returns the list of files that stand after the
    check. A data file split into parts cannot be read by the page,
    so the write steps treat a split as a stop, not a shipment."""
    size = os.path.getsize(path)
    if size < SIZE_LINE:
        return [path]
    data = Path(path).read_bytes()
    chunk = 20 * 1024 * 1024
    parts = []
    for i in range(0, len(data), chunk):
        part = "%s-part%d" % (path, len(parts) + 1)
        Path(part).write_bytes(data[i:i + chunk])
        parts.append(part)
    Path(path).unlink()
    return parts


class PageBlocks(HTMLParser):
    """Take the top-level blocks out of an edition page's .page div,
    in the page's own order, sliced from the page's own bytes so each
    day shows again exactly as it stood."""

    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.text = text
        self.line_starts = [0]
        for m in re.finditer("\n", text):
            self.line_starts.append(m.end())
        self.blocks = []
        self.stack = []
        self.page_depth = None     # stack length while .page is open
        self.block_start = None
        self.text_start = None

    def pos(self):
        line, col = self.getpos()
        return self.line_starts[line - 1] + col

    def _flush_text(self, upto):
        if self.text_start is not None:
            chunk = self.text[self.text_start:upto]
            if chunk.strip():
                self.blocks.append(chunk.strip())
            self.text_start = None

    def handle_starttag(self, tag, attrs):
        start = self.pos()
        if self.page_depth is None:
            if tag == "div" and \
                    "page" in dict(attrs).get("class", "").split():
                self.page_depth = len(self.stack) + 1
                self.stack.append(tag)
            elif tag not in VOID_TAGS:
                self.stack.append(tag)
            return
        if len(self.stack) == self.page_depth:
            self._flush_text(start)
            self.block_start = start
        if tag not in VOID_TAGS:
            self.stack.append(tag)
        elif len(self.stack) == self.page_depth and \
                self.block_start is not None:
            raw = self.get_starttag_text() or ""
            self.blocks.append(self.text[start:start + len(raw)])
            self.block_start = None

    def handle_startendtag(self, tag, attrs):
        start = self.pos()
        if self.page_depth is not None and \
                len(self.stack) == self.page_depth:
            self._flush_text(start)
            raw = self.get_starttag_text() or ""
            self.blocks.append(self.text[start:start + len(raw)])
            self.block_start = None

    def handle_endtag(self, tag):
        start = self.pos()
        if self.page_depth is None:
            if self.stack and self.stack[-1] == tag:
                self.stack.pop()
            return
        if len(self.stack) == self.page_depth:
            # The .page div itself is closing.
            self._flush_text(start)
            self.page_depth = None
            if self.stack and self.stack[-1] == "div":
                self.stack.pop()
            return
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()
            if len(self.stack) == self.page_depth and \
                    self.block_start is not None:
                end = self.text.index(">", start) + 1
                self.blocks.append(
                    self.text[self.block_start:end])
                self.block_start = None

    def handle_data(self, data):
        if self.page_depth is not None and \
                len(self.stack) == self.page_depth and \
                self.block_start is None and data.strip() and \
                self.text_start is None:
            self.text_start = self.pos()

    def handle_entityref(self, name):
        self.handle_data("&" + name + ";")

    def handle_charref(self, name):
        self.handle_data("&#" + name + ";")


def extract_blocks(text):
    parser = PageBlocks(text)
    parser.feed(text)
    parser.close()
    if parser.page_depth is not None:
        raise ValueError("the edition page's .page div never closes")
    if not parser.blocks:
        raise ValueError("the edition page holds no blocks")
    return parser.blocks


def extract_title(text):
    m = re.search(r"<title>(.*?)</title>", text, re.S)
    if not m:
        raise ValueError("the edition page holds no title")
    return m.group(1).strip()


def day_label(title, edition):
    """The pick-list label for a day, in the standing index page's
    own form: "Edition N — <the day's own line>"."""
    rest = title
    prefix = "The Steward's Ledger — "
    if rest.startswith(prefix):
        rest = rest[len(prefix):]
    if rest.startswith("Edition "):
        return rest
    backfill = " (Backfill Edition)"
    if rest.endswith(backfill):
        rest = rest[:-len(backfill)]
        return "Edition %d — Backfill: %s" % (edition, rest)
    return "Edition %d — %s" % (edition, rest)


READER_SCRIPT = r"""
/* The Steward's Ledger (2026-12-09): the Ledger stands as this one
   page. The days stand in ledger-data/ beside this page — one file
   per day, its blocks in the day's own order — and the day list in
   ledger-data/index.json, newest first. This page reads the list
   when it opens, opens on the current day, and lays the chosen
   day's blocks down 50 at a time — the first 50 at once, then the
   next 50 on their own — and never sorts. A new day now means a
   new data file and a new first entry in the list; this page does
   not change. The reads carry a per-day version stamp, so a
   returning reader never silently gets a stale day. A day can be
   named in the address (?date=YYYY-MM-DD); the page opens on it. */
(function () {
  var pickEl = document.getElementById('ledger-day');
  var contentEl = document.getElementById('ledger-content');
  if (!pickEl || !contentEl) return;
  var PAGE_SIZE = 50;
  var blocks = [];
  var shown = 0;
  var chain = 0;
  var now = new Date();
  var stamp = '' + now.getFullYear() +
    ('0' + (now.getMonth() + 1)).slice(-2) + ('0' + now.getDate()).slice(-2);

  function showReadError() {
    contentEl.innerHTML = "<p>The ledger can't be reached just now — a flash flood blocks the road ahead. Try again in a little while.</p>";
  }

  function renderMore(myChain) {
    var stop = Math.min(shown + PAGE_SIZE, blocks.length);
    while (shown < stop) {
      contentEl.insertAdjacentHTML('beforeend', blocks[shown]);
      shown++;
    }
    if (shown < blocks.length && myChain === chain) {
      window.setTimeout(function () { renderMore(myChain); }, 50);
    }
  }

  function loadDay(date) {
    chain++;
    var my = chain;
    blocks = [];
    shown = 0;
    contentEl.innerHTML = '';
    fetch('ledger-data/ledger-' + date + '.json?v=' + stamp)
      .then(function (r) {
        if (!r.ok) throw new Error('read failed');
        return r.json();
      }).then(function (data) {
        if (my !== chain) return;
        if (data.title) document.title = data.title;
        blocks = data.blocks || [];
        if (!blocks.length) { showReadError(); return; }
        renderMore(my);
      }).catch(function () { if (my === chain) showReadError(); });
  }

  fetch('ledger-data/index.json?v=' + stamp).then(function (r) {
    if (!r.ok) throw new Error('read failed');
    return r.json();
  }).then(function (data) {
    var days = data.days || [];
    if (!days.length) { showReadError(); return; }
    for (var i = 0; i < days.length; i++) {
      var opt = document.createElement('option');
      opt.value = days[i].date;
      opt.textContent = days[i].label;
      pickEl.appendChild(opt);
    }
    var wanted = new URLSearchParams(window.location.search).get('date');
    var start = days[0].date;
    for (var j = 0; j < days.length; j++) {
      if (days[j].date === wanted) { start = wanted; break; }
    }
    pickEl.value = start;
    pickEl.addEventListener('change', function () {
      loadDay(pickEl.value);
    });
    loadDay(start);
  }).catch(showReadError);
})();
"""

PICK_CSS = """
  .day-pick { max-width:680px; margin:0 auto 16px; text-align:center; }
  .day-pick label { font-weight:600; color:#5a4a28; margin-right:8px; }
  .day-pick select { font:inherit; font-size:.95rem; padding:8px 10px;
    border:1px solid #c9bda4; border-radius:8px; background:#fff8e6;
    color:#26221c; max-width:100%; }
  @media print { .day-pick { display:none; } }
"""


def build_page(main_css, back_css, menu_script):
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
<title>The Steward's Ledger</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Alegreya+SC:wght@500;600;700&family=Source+Sans+3:wght@400;500;600;700&display=swap" rel="stylesheet" />
<style>
""" + main_css + """
</style>
<style>
""" + back_css + PICK_CSS + """</style>
</head>
<body>
<a class="menu-back" href="https://claypnw.github.io/menu/hearth-menu.html">&larr; Back</a>
<div class="day-pick">
  <label for="ledger-day">Day:</label>
  <select id="ledger-day" aria-label="Choose a day of the Ledger"></select>
</div>
<div class="page" id="ledger-content"></div>
""" + menu_script + """
<script>""" + READER_SCRIPT + """</script>
</body>
</html>
"""


def read_source_all(source_dir):
    """Read the standing index page and every dated edition page in
    the source folder. Returns (entries, pages): entries is the index
    page's own day list, in the order the page shows it (newest
    first) — each {date, edition, label}; pages maps date ->
    {text, sha} for each dated page standing beside it."""
    index_path = source_dir / "stewards-ledger.html"
    if not os.path.exists(str(index_path)):
        raise FileNotFoundError("the standing index page does not "
                                "stand: " + str(index_path))
    index_text = index_path.read_text(encoding="utf-8")
    entries = []
    for m in re.finditer(
            r'href="stewards-ledger-(\d{4}-\d{2}-\d{2})\.html">'
            r'Edition (\d+) — ([^<]+)</a>', index_text):
        entries.append({"date": m.group(1),
                        "edition": int(m.group(2)),
                        "label": "Edition %s — %s" % (m.group(2),
                                                      m.group(3))})
    if not entries:
        raise ValueError("the index page names no editions")
    pages = {}
    for path in sorted(source_dir.glob("stewards-ledger-????-??-??.html")):
        day = path.name[len("stewards-ledger-"):-len(".html")]
        raw = path.read_bytes()
        pages[day] = {"text": raw.decode("utf-8"),
                      "sha": sha256_bytes(raw)}
    return entries, pages


def step_read_all(source_dir):
    if not os.path.exists(str(source_dir)):
        raise FileNotFoundError("the source folder does not stand: " +
                                str(source_dir))
    if not os.path.exists(str(MENU_MASTER)):
        raise FileNotFoundError("the menu return master does not "
                                "stand: " + str(MENU_MASTER))
    return read_source_all(source_dir)


def step_extract_all(entries, pages):
    days = []
    for entry in entries:
        page = pages.get(entry["date"])
        if page is None:
            raise ValueError("the index names %s but its dated page "
                             "does not stand" % entry["date"])
        days.append({"date": entry["date"],
                     "edition": entry["edition"],
                     "label": entry["label"],
                     "title": extract_title(page["text"]),
                     "blocks": extract_blocks(page["text"])})
    return days


def step_check_all(days, entries, pages):
    counts = {"days": len(days), "blocks": 0}
    named = {e["date"] for e in entries}
    standing = set(pages)
    if named != standing:
        raise ValueError(
            "the index page and the dated pages disagree: index only "
            "%s, files only %s" % (sorted(named - standing),
                                   sorted(standing - named)))
    dates = sorted(pages)
    first = date.fromisoformat(dates[0])
    last = date.fromisoformat(dates[-1])
    span = (last - first).days + 1
    if span != len(dates):
        missing = []
        cur = first
        while cur <= last:
            if cur.isoformat() not in standing:
                missing.append(cur.isoformat())
            cur += timedelta(days=1)
        raise ValueError("the day run has gaps: %s" % missing)
    editions = sorted(d["edition"] for d in days)
    if editions != list(range(1, len(days) + 1)):
        raise ValueError("the edition numbers are not 1..%d in order"
                         % len(days))
    for d in days:
        counts["blocks"] += len(d["blocks"])
        for block in d["blocks"]:
            if "<script" in block:
                raise ValueError("a script stands inside the %s "
                                 "content" % d["date"])
    newest = pages[dates[-1]]["text"]
    styles = re.findall(r"<style>(.*?)</style>", newest, re.S)
    if len(styles) < 2:
        raise ValueError("the newest dated page does not carry its "
                         "two style blocks")
    css = styles[0] + styles[1]
    used = set()
    for d in days:
        for block in d["blocks"]:
            for cls in re.findall(r'class="([^"]+)"', block):
                used.update(cls.split())
    uncovered = sorted(c for c in used if ("." + c) not in css)
    if uncovered:
        raise ValueError("the standing page's dress does not cover "
                         "these classes: %s" % uncovered)
    counts["classes"] = len(used)
    return counts


def write_json(path, payload):
    text = json.dumps(payload, ensure_ascii=False, indent=1) + "\n"
    raw = text.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    standing = served_file_check(path)
    if standing != [path]:
        raise ValueError("the file hit the size line and was split "
                         "into parts the page cannot read: " +
                         str(path))
    return len(raw)


def step_write_all(days, pages, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    data_dir = out_dir / "ledger-data"
    sizes = {}
    for d in days:
        sizes[d["date"]] = write_json(
            data_dir / ("ledger-%s.json" % d["date"]),
            {"date": d["date"], "edition": d["edition"],
             "label": d["label"], "title": d["title"],
             "blocks": d["blocks"]})
    sizes["index"] = write_json(
        data_dir / "index.json",
        {"days": [{"date": d["date"], "edition": d["edition"],
                   "label": d["label"]} for d in days]})
    newest = pages[max(pages)]["text"]
    styles = re.findall(r"<style>(.*?)</style>", newest, re.S)
    menu_script = MENU_MASTER.read_text(encoding="utf-8")
    page = build_page(styles[0], styles[1], menu_script)
    raw = page.encode("utf-8")
    page_path = out_dir / "stewards-ledger.html"
    page_path.write_bytes(raw)
    standing = served_file_check(page_path)
    if standing != [page_path]:
        raise ValueError("the standing page hit the size line and "
                         "was split into parts")
    sizes["page"] = len(raw)
    return sizes


def step_readback_all(days, pages, out_dir, source_dir):
    # The sources are checked again (version-checked writes): a
    # source that moved under the build stops the verdict.
    _, pages_now = read_source_all(source_dir)
    for day, page in pages.items():
        version_check(page["sha"], pages_now[day]["sha"],
                      "the build's read-back for " + day)
    for d in days:
        written = json.loads(
            (out_dir / "ledger-data" / ("ledger-%s.json" % d["date"]))
            .read_text(encoding="utf-8"))
        if written["blocks"] != d["blocks"] or \
                written["title"] != d["title"] or \
                written["label"] != d["label"]:
            raise ValueError("the read-back disagrees for " + d["date"])
    index = json.loads((out_dir / "ledger-data" / "index.json")
                       .read_text(encoding="utf-8"))
    if [e["date"] for e in index["days"]] != [d["date"] for d in days]:
        raise ValueError("the read-back day list disagrees")
    page = (out_dir / "stewards-ledger.html").read_text(
        encoding="utf-8")
    if FLOOD_LINE not in page:
        raise ValueError("the standing page does not carry the "
                         "settled failed-read line word for word")
    for needle in ("ledger-data/index.json", "ledger-day",
                   "ledger-content", "menu-back", "&larr; Back",
                   "MENUS"):
        if needle not in page:
            raise ValueError("the standing page lacks: " + needle)
    return True


def run_build_all(source_dir, out_dir):
    failed, ran = [], []
    entries = pages = days = counts = sizes = None
    verdict = "FAIL"

    if step_should_run("read the source", failed):
        try:
            entries, pages = step_read_all(source_dir)
            ran.append("read the source")
        except Exception as err:
            failed.append("read the source")
            report_error(program=PROGRAM, step="read the source",
                         error=err, kind="unforeseen")
    if entries is not None and step_should_run("take the days out",
                                               failed):
        try:
            days = step_extract_all(entries, pages)
            ran.append("take the days out")
        except Exception as err:
            failed.append("take the days out")
            report_error(program=PROGRAM, step="take the days out",
                         error=err, kind="unforeseen")
    if days is not None and step_should_run("check the days", failed):
        try:
            counts = step_check_all(days, entries, pages)
            ran.append("check the days")
        except Exception as err:
            failed.append("check the days")
            report_error(program=PROGRAM, step="check the days",
                         error=err, kind="unforeseen")
    if counts is not None and step_should_run("write the files",
                                              failed):
        try:
            sizes = step_write_all(days, pages, out_dir)
            ran.append("write the files")
        except Exception as err:
            failed.append("write the files")
            report_error(program=PROGRAM, step="write the files",
                         error=err, kind="unforeseen")
    if sizes is not None and step_should_run("read back", failed):
        try:
            step_readback_all(days, pages, out_dir, source_dir)
            ran.append("read back")
        except Exception as err:
            failed.append("read back")
            report_error(program=PROGRAM, step="read back",
                         error=err, kind="unforeseen")

    if counts is not None:
        print("days: " + str(counts["days"]))
        print("blocks in all: " + str(counts["blocks"]))
        print("classes covered: " + str(counts["classes"]))
    if sizes is not None:
        print("standing page bytes: " + str(sizes["page"]))
        print("index data bytes: " + str(sizes["index"]))
    print("steps ran: " + (", ".join(ran) if ran else "none"))
    if not failed and sizes is not None:
        verdict = "PASS"
    print("VERDICT: " + verdict)
    return 0 if verdict == "PASS" else 1


def run_day(edition_path, data_dir, edition_number):
    failed, ran = [], []
    verdict = "FAIL"
    day = None
    counts = None

    # read the source
    if step_should_run("read the source", failed):
        try:
            if not os.path.exists(str(edition_path)):
                raise FileNotFoundError("the edition page does not "
                                        "stand: " + str(edition_path))
            if not os.path.exists(str(data_dir)):
                raise FileNotFoundError("the data folder does not "
                                        "stand: " + str(data_dir))
            raw = edition_path.read_bytes()
            text = raw.decode("utf-8")
            sha = sha256_bytes(raw)
            m = re.search(r"(\d{4}-\d{2}-\d{2})",
                          edition_path.name)
            if not m:
                raise ValueError("the edition page's name carries "
                                 "no date: " + edition_path.name)
            day = {"date": m.group(1), "text": text, "sha": sha}
            ran.append("read the source")
        except Exception as err:
            failed.append("read the source")
            report_error(program=PROGRAM, step="read the source",
                         error=err, kind="unforeseen")
    # take the day out
    if day is not None and step_should_run("take the days out",
                                           failed):
        try:
            title = extract_title(day["text"])
            number = edition_number
            if number is None:
                m2 = re.search(r"Edition (\d+)", title)
                if not m2:
                    raise ValueError("no edition number was given "
                                     "and the title names none")
                number = int(m2.group(1))
            day.update({"edition": number,
                        "label": day_label(title, number),
                        "title": title,
                        "blocks": extract_blocks(day["text"])})
            ran.append("take the days out")
        except Exception as err:
            failed.append("take the days out")
            report_error(program=PROGRAM, step="take the days out",
                         error=err, kind="unforeseen")
    # check the day
    if day is not None and "blocks" in day and \
            step_should_run("check the days", failed):
        try:
            if not day["blocks"]:
                raise ValueError("the edition holds no blocks")
            for block in day["blocks"]:
                if "<script" in block:
                    raise ValueError("a script stands inside the "
                                     "day's content")
            counts = {"blocks": len(day["blocks"])}
            ran.append("check the days")
        except Exception as err:
            failed.append("check the days")
            report_error(program=PROGRAM, step="check the days",
                         error=err, kind="unforeseen")
    # write the files: the day's data file, then the day list rebuilt
    # from the day files standing in the folder, newest first.
    written = None
    if counts is not None and step_should_run("write the files",
                                              failed):
        try:
            write_json(data_dir / ("ledger-%s.json" % day["date"]),
                       {"date": day["date"], "edition": day["edition"],
                        "label": day["label"], "title": day["title"],
                        "blocks": day["blocks"]})
            days = []
            for path in sorted(data_dir.glob("ledger-????-??-??.json")):
                rec = json.loads(path.read_text(encoding="utf-8"))
                days.append({"date": rec["date"],
                             "edition": rec["edition"],
                             "label": rec["label"]})
            days.sort(key=lambda r: r["date"], reverse=True)
            write_json(data_dir / "index.json", {"days": days})
            written = days
            ran.append("write the files")
        except Exception as err:
            failed.append("write the files")
            report_error(program=PROGRAM, step="write the files",
                         error=err, kind="unforeseen")
    # read back
    if written is not None and step_should_run("read back", failed):
        try:
            version_check(sha, sha256_bytes(
                edition_path.read_bytes()), "the day's read-back")
            back = json.loads(
                (data_dir / ("ledger-%s.json" % day["date"]))
                .read_text(encoding="utf-8"))
            if back["blocks"] != day["blocks"]:
                raise ValueError("the read-back disagrees for " +
                                 day["date"])
            index = json.loads((data_dir / "index.json")
                               .read_text(encoding="utf-8"))
            if index["days"][0]["date"] != max(
                    d["date"] for d in written):
                raise ValueError("the day list's first entry is not "
                                 "the newest day")
            ran.append("read back")
        except Exception as err:
            failed.append("read back")
            report_error(program=PROGRAM, step="read back",
                         error=err, kind="unforeseen")

    if day is not None:
        print("day: " + day["date"])
    if counts is not None:
        print("blocks: " + str(counts["blocks"]))
    if written is not None:
        print("days in the list: " + str(len(written)))
    print("steps ran: " + (", ".join(ran) if ran else "none"))
    if not failed and written is not None:
        verdict = "PASS"
    print("VERDICT: " + verdict)
    return 0 if verdict == "PASS" else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build-all", action="store_true",
                    help="build every day from the source folder")
    ap.add_argument("--source-dir", default=str(MIRROR))
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--day", default="",
                    help="one edition page to convert (nightly road)")
    ap.add_argument("--data-dir", default="")
    ap.add_argument("--edition-number", type=int, default=None)
    args = ap.parse_args()

    if args.build_all:
        if not args.out_dir:
            print("VERDICT: FAIL — no placement folder was given")
            return 1
        return run_build_all(Path(args.source_dir), Path(args.out_dir))
    if args.day:
        if not args.data_dir:
            print("VERDICT: FAIL — no data folder was given")
            return 1
        return run_day(Path(args.day), Path(args.data_dir),
                       args.edition_number)
    print("VERDICT: FAIL — name --build-all or --day")
    return 1


if __name__ == "__main__":
    sys.exit(main())
