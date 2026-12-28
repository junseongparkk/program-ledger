#!/usr/bin/env python3
"""Offline QA gate for Program Ledger.

Runs, in order:
  1. unit tests (unittest discovery over every suite in tests/)
  2. fixture rebuild check (tools/build_fixture.py) + demo regeneration comparison
  3. determinism replay (two independent builds -> identical digest)
  4. headless Chromium UI checks (tools/ui_check.py; skipped if no browser)
  5. hard-rule scan: internal-work tokens, place names, causal text in the page, external refs

Exit code 0 and a closing "ALL PASS" line only when everything passes and the UI
check actually ran. When the UI check is skipped (exit code 2 from tools/ui_check.py)
the closing line is "ALL PASS (UI SKIPPED)"; pass --require-ui to make a skipped UI
check a failure (release gate).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser

REPO = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, REPO)
sys.dont_write_bytecode = True
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}

from program_ledger.cli import demo_from_fixture, load_fixture  # noqa: E402
from program_ledger.report import render_demo_html  # noqa: E402
from program_ledger.language import find_causal_claims  # noqa: E402

# Patterns are assembled at runtime so this gate file itself stays clean.
BANNED = [
    ("work-token-1", "pick" + "le"),
    ("work-token-2", r"\bdra" + "ft\b"),
    ("work-token-3", r"\bfin" + "al\b"),
    ("place-a", "kyung" + "nam"),
    ("place-b", "경남" + "대"),
    ("place-c", "chang" + "won"),
    ("place-d", "창" + "원"),
    ("place-e", "se" + "jong"),
    ("place-f", "세" + "종"),
    ("tool-a", "open" + "ai"),
    ("tool-b", "anthro" + "pic"),
    ("tool-c", "chat" + "gpt"),
    ("tool-d", "clau" + "de"),
    ("tool-e", "copi" + "lot"),
    ("tool-f", "assis" + "tant"),
]

SCAN_DIRS = ["program_ledger", "tools", "fixtures", "demo"]
SCAN_FILES = ["README.md", "LICENSE", "qa_check.py"]


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.tags = set()
        self.attrs = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        self.attrs.extend((tag, k, v) for k, v in attrs)
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Offline QA gate for Program Ledger.")
    ap.add_argument("--require-ui", action="store_true",
                    help="release gate: fail when the headless Chromium UI check is skipped")
    args = ap.parse_args(argv)

    failures: list[str] = []
    notes: list[str] = []
    ui_skipped = False

    def report(name: str, ok: bool, detail: str = ""):
        print(f"[{'PASS' if ok else 'FAIL'}] {name}{(': ' + detail) if detail else ''}")
        if not ok:
            failures.append(f"{name}: {detail}")

    # 1) unit tests ---------------------------------------------------------
    suite = unittest.defaultTestLoader.discover(os.path.join(REPO, "tests"), top_level_dir=REPO)
    result = unittest.TestResult()
    import time
    started = time.time()
    suite.run(result)
    total = result.testsRun
    report("unit tests", result.wasSuccessful(),
           f"{total} tests, {len(result.failures)} failures, {len(result.errors)} errors "
           f"in {time.time() - started:.2f}s")
    for case, tb in result.failures + result.errors:
        failures.append(f"{case}: {tb.strip().splitlines()[-1]}")

    # 2) demo report is current --------------------------------------------
    fixture_path = os.path.join(REPO, "fixtures", "sample_12week.json")
    with open(fixture_path, "rb") as fh:
        fixture_before = fh.read()
    fixt = subprocess.run([sys.executable, os.path.join("tools", "build_fixture.py")], cwd=REPO,
                          capture_output=True, text=True, env=ENV)
    with open(fixture_path, "rb") as fh:
        fixture_after = fh.read()
    report("fixture rebuilds byte-identically", fixt.returncode == 0 and fixture_before == fixture_after,
           (fixt.stderr or "").strip()[:200])

    demo_path = os.path.join(REPO, "demo", "program-ledger-demo.html")
    generated = render_demo_html(demo_from_fixture(load_fixture()))
    with open(demo_path, "r", encoding="utf-8") as fh:
        committed = fh.read()
    report("demo report matches generator", generated == committed,
           "" if generated == committed else "run: python3 -m program_ledger.cli demo")

    # 3) replay determinism -------------------------------------------------
    proc = subprocess.run([sys.executable, "-m", "program_ledger.cli", "replay"], cwd=REPO,
                          capture_output=True, text=True, env=ENV)
    report("replay determinism", proc.returncode == 0 and "reproducible  : yes" in proc.stdout,
           proc.stdout.strip().splitlines()[0] if proc.stdout else proc.stderr[:200])

    # 4) UI check (headless Chromium) --------------------------------------
    ui = subprocess.run([sys.executable, os.path.join("tools", "ui_check.py")], cwd=REPO,
                        capture_output=True, text=True, env=ENV)
    ui_lines = ui.stdout.strip().splitlines()
    last = ui_lines[-1] if ui_lines else ""
    skip_line = next((ln for ln in ui_lines if ln.startswith("UI CHECK SKIPPED")), last)
    if ui.returncode == 0:
        report("UI check (headless Chromium)", True, last)
    elif ui.returncode == 2:
        ui_skipped = True
        if args.require_ui:
            report("UI check (headless Chromium, required)", False,
                   f"{skip_line[:160]} | UI check skipped and --require-ui is set")
        else:
            notes.append("UI check skipped (no browser in this environment)")
            print(f"[SKIP] UI check: {skip_line[:160]}")
    else:
        report("UI check (headless Chromium)", False, last + " | " + ui.stderr.strip()[:200])

    # 5) hard-rule scan -----------------------------------------------------
    paths: list[str] = []
    for d in SCAN_DIRS:
        for root, _dirs, files in os.walk(os.path.join(REPO, d)):
            if "__pycache__" in root:
                continue
            for f in sorted(files):
                if f.endswith(".pyc"):
                    continue
                paths.append(os.path.join(root, f))
    paths += [os.path.join(REPO, f) for f in SCAN_FILES if os.path.exists(os.path.join(REPO, f))]

    hits = []
    for p in paths:
        with open(p, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        for label, pattern in BANNED:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                hits.append(f"{os.path.relpath(p, REPO)}:{label}")
    report("no internal-work tokens or place names in deliverables", not hits, "; ".join(hits[:5]))

    parser = _Text()
    parser.feed(committed)
    visible = re.sub(r"\s+", " ", " ".join(parser.parts))
    claims = find_causal_claims(visible)
    report("zero causal phrases in the visible page text", not claims, ", ".join(sorted(set(claims))[:5]))

    external = [f"{t}.{k}={v}" for t, k, v in parser.attrs
                if k in ("src", "href", "action") and v and (v.startswith("http") or v.startswith("//"))]
    external += ["inline http://"] if "http://" in committed else []
    external += ["inline https://"] if "https://" in committed else []
    report("demo page makes no external references", not external, "; ".join(external[:3]))

    report("demo page is read-only HTML (no form/input/img/iframe)",
           not ({"form", "input", "img", "iframe"} & parser.tags))

    # sanity: sample data labelled, scopes read-only
    report("sample data labelled and read-only scopes stated",
           "Sample data" in visible and "read-routine" in visible and "read-workout" in visible)

    print()
    if failures:
        print(f"QA CHECK FAILED ({len(failures)} failure(s))")
        for f in failures:
            print("  -", f)
        return 1
    if notes:
        for n in notes:
            print("NOTE:", n)
    if ui_skipped:
        print("ALL PASS (UI SKIPPED)")
    else:
        print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
