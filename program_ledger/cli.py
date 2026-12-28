"""Command line entry points (all offline).

  python3 -m program_ledger.cli demo [--out demo/program-ledger-demo.html]
  python3 -m program_ledger.cli replay
  python3 -m program_ledger.cli timeline --routine pl-push-a
  python3 -m program_ledger.cli diff a.json b.json
  python3 -m program_ledger.cli verify routine.json
  python3 -m program_ledger.cli evidence --routine pl-push-a --version 2
  python3 -m program_ledger.cli export --routine pl-push-a --out push-a.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .canonical import canonical_json, content_hash, normalize_routine, sha256_hex, strict_json_loads
from .diff import diff_routines, summarize
from .ledger import Ledger
from .report import build_demo, render_demo_html

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_FIXTURE = os.path.join(REPO_ROOT, "fixtures", "sample_12week.json")
DEFAULT_DEMO_OUT = os.path.join(REPO_ROOT, "demo", "program-ledger-demo.html")
ROUTINE_ORDER = ["pl-push-a", "pl-pull-a", "pl-legs-a"]


def load_fixture(path: str | None = None) -> dict:
    with open(path or DEFAULT_FIXTURE, "r", encoding="utf-8") as fh:
        return strict_json_loads(fh.read())


def ledger_from_fixture(fixture: dict) -> Ledger:
    ledger = Ledger(fixture["meta"]["as_of"])
    ledger.ingest_workouts(fixture.get("workouts") or [])
    for s in fixture.get("syncs") or []:
        ledger.sync(s["at"], s.get("routines") or [], s.get("folders"), fixture.get("templates"))
    return ledger


def demo_from_fixture(fixture: dict) -> dict:
    ledger = ledger_from_fixture(fixture)
    order = [rid for rid in ROUTINE_ORDER if rid in ledger.routines]
    order += [rid for rid in ledger.routine_ids() if rid not in order]
    return build_demo(ledger, fixture["meta"], order)


def cmd_demo(args) -> int:
    fixture = load_fixture(args.fixture)
    demo = demo_from_fixture(fixture)
    html = render_demo_html(demo)
    out = args.out or DEFAULT_DEMO_OUT
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"wrote {out} ({len(html):,} bytes)")
    for r in demo["routines"]:
        tl = r["timeline"]
        print(f"  {r['title']}: {tl['snapshot_count']} snapshot(s), {len(tl['entries'])} timeline entries, "
              f"{tl['progression_count']} progression events")
        for e in tl["entries"]:
            if e.get("evidence_overall"):
                print(f"    {e['label']} {e['captured_at']}: {e['summary']['total']} changes → "
                      f"{e['evidence_overall']['headline']}")
    print(f"  demo digest: {demo['digest']}")
    return 0


def cmd_replay(args) -> int:
    fixture = load_fixture(args.fixture)
    a = demo_from_fixture(fixture)
    b = demo_from_fixture(load_fixture(args.fixture))
    html_a = render_demo_html(a)
    html_b = render_demo_html(b)
    keys = ("meta", "folders", "routines", "method", "syncs")
    ta = content_hash({k: a[k] for k in keys})
    tb = content_hash({k: b[k] for k in keys})
    same = (a["digest"] == b["digest"] == ta == tb) and (sha256_hex(html_a) == sha256_hex(html_b))
    print(f"demo digest   : {a['digest']}")
    print(f"second run    : {b['digest']}")
    print(f"report sha256 : {sha256_hex(html_a)}")
    print(f"reproducible  : {'yes' if same else 'NO'}")
    for r in a["routines"]:
        tl = r["timeline"]
        print(f"  {r['id']}: timeline={'%s' % content_hash(tl)[:16]}")
        for e in tl["entries"]:
            if e.get("evidence"):
                print(f"    evidence v{e['version']} input_hash={e['evidence']['input_hash'][:16]} "
                      f"overall={e['evidence']['overall']['verdict']}")
    return 0 if same else 1


def cmd_timeline(args) -> int:
    ledger = ledger_from_fixture(load_fixture(args.fixture))
    tl = ledger.timeline(args.routine)
    print(f"{tl['routine_title']} — {tl['snapshot_count']} snapshot(s), {tl['sessions_total']} sessions, "
          f"as of {tl['as_of']}")
    for e in tl["entries"]:
        print(f"[{e['label']}] {e['at']} ({e['source']}, {e['confidence']}) — {e['summary']['headline']}")
        if e.get("evidence_overall"):
            print(f"    did it work? → {e['evidence_overall']['headline']}")
    print(f"progressions: {tl['progression_count']}")
    return 0


def cmd_diff(args) -> int:
    with open(args.a, "r", encoding="utf-8") as fa, open(args.b, "r", encoding="utf-8") as fb:
        prev = normalize_routine(strict_json_loads(fa.read()))
        nxt = normalize_routine(strict_json_loads(fb.read()))
    changes = diff_routines(prev, nxt)
    print(canonical_json({"summary": summarize(changes), "changes": changes}))
    return 0


def cmd_verify(args) -> int:
    with open(args.routine, "r", encoding="utf-8") as fh:
        routine = normalize_routine(strict_json_loads(fh.read()))
    text = canonical_json(routine)
    digest = sha256_hex(text)
    print(text)
    print(f"sha256: {digest}")
    if args.expect:
        ok = digest == args.expect
        print("match: yes" if ok else "match: NO")
        return 0 if ok else 1
    return 0


def cmd_evidence(args) -> int:
    fixture = load_fixture(args.fixture)
    demo = demo_from_fixture(fixture)
    for r in demo["routines"]:
        if r["id"] != args.routine:
            continue
        for e in r["timeline"]["entries"]:
            if e["source"] == "snapshot" and e["version"] == args.version and e.get("evidence"):
                print(json.dumps(e["evidence"], ensure_ascii=False, indent=2, sort_keys=True))
                return 0
    print("evidence not found for that routine/version", file=sys.stderr)
    return 1


def cmd_export(args) -> int:
    ledger = ledger_from_fixture(load_fixture(args.fixture))
    payload = ledger.export_routine(args.routine)
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="program_ledger", description="Program Ledger — offline ledger core")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("demo", help="render the one-click HTML demo report")
    d.add_argument("--fixture", default=None)
    d.add_argument("--out", default=None)
    d.set_defaults(func=cmd_demo)

    r = sub.add_parser("replay", help="rebuild every view twice and print a determinism digest")
    r.add_argument("--fixture", default=None)
    r.set_defaults(func=cmd_replay)

    t = sub.add_parser("timeline", help="print a routine timeline")
    t.add_argument("--routine", default="pl-push-a")
    t.add_argument("--fixture", default=None)
    t.set_defaults(func=cmd_timeline)

    df = sub.add_parser("diff", help="diff two routine JSON files")
    df.add_argument("a")
    df.add_argument("b")
    df.set_defaults(func=cmd_diff)

    v = sub.add_parser("verify", help="print canonical JSON and SHA-256 of a routine JSON file")
    v.add_argument("routine")
    v.add_argument("--expect", default=None)
    v.set_defaults(func=cmd_verify)

    e = sub.add_parser("evidence", help="print the evidence report for a snapshot version")
    e.add_argument("--routine", default="pl-push-a")
    e.add_argument("--version", type=int, required=True)
    e.add_argument("--fixture", default=None)
    e.set_defaults(func=cmd_evidence)

    x = sub.add_parser("export", help="export snapshots, timeline and evidence as JSON")
    x.add_argument("--routine", default="pl-push-a")
    x.add_argument("--fixture", default=None)
    x.add_argument("--out", default=None)
    x.set_defaults(func=cmd_export)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
