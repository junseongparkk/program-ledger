"""UI verification for the demo report using headless Chromium (Playwright).

Checks behaviour and layout, records screenshots, and verifies that the
in-browser SHA-256 (the Verify button) matches the Python snapshot hashes.

Run:  python3 tools/ui_check.py [--html demo/program-ledger-demo.html]
If Chromium cannot start in this environment the script reports SKIPPED but
still exits 0 only when ``--allow-skip`` is passed; otherwise it exits 2.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
LIB_DIR = "/workspace/libs/root/usr/lib/x86_64-linux-gnu"
SHOTS = os.path.join(REPO_ROOT, "demo", "screenshots")


def _write_empty_diff_page() -> str:
    """Render a small demo page whose v2 snapshot only re-issued a superset_id."""
    from program_ledger.ledger import Ledger
    from program_ledger.report import build_demo, render_demo_html

    def routine(superset_id):
        return {
            "id": "r-sup", "title": "Superset Routine", "folder_id": 1,
            "exercises": [
                {"index": 0, "title": "Overhead Press", "exercise_template_id": "OHP", "rest_seconds": 60,
                 "superset_id": superset_id,
                 "sets": [{"index": 0, "type": "normal", "weight_kg": 45, "reps": 10, "rep_range": None}]},
                {"index": 1, "title": "Cable Fly", "exercise_template_id": "FLY", "rest_seconds": 60,
                 "superset_id": superset_id,
                 "sets": [{"index": 0, "type": "normal", "weight_kg": 20, "reps": 12, "rep_range": None}]},
            ],
        }

    ledger = Ledger("2026-12-27T12:00:00Z")
    ledger.sync("2026-10-26T06:00:00Z", [routine(0)])
    ledger.sync("2026-11-02T06:00:00Z", [routine(42)])
    demo = build_demo(ledger, {"label": "Sample data", "start": "2026-10-05",
                               "as_of": "2026-12-27T12:00:00Z", "weeks": 2})
    html = render_demo_html(demo)
    path = os.path.join(tempfile.mkdtemp(prefix="pl-ui-"), "empty-diff.html")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(html)
    return path


def _prepare_env():
    if os.path.isdir(LIB_DIR):
        cur = os.environ.get("LD_LIBRARY_PATH", "")
        if LIB_DIR not in cur.split(":"):
            os.environ["LD_LIBRARY_PATH"] = (LIB_DIR + ":" + cur).strip(":")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", default=os.path.join(REPO_ROOT, "demo", "program-ledger-demo.html"))
    ap.add_argument("--allow-skip", action="store_true")
    ap.add_argument("--shots", default=SHOTS)
    args = ap.parse_args(argv)

    _prepare_env()
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # pragma: no cover
        print(f"UI CHECK SKIPPED: playwright not importable: {exc}")
        return 0 if args.allow_skip else 2

    html_path = os.path.abspath(args.html)
    if not os.path.exists(html_path):
        print(f"UI CHECK FAIL: missing {html_path}")
        return 1
    os.makedirs(args.shots, exist_ok=True)
    url = "file://" + html_path
    failures: list[str] = []
    checks: list[str] = []

    def check(name: str, cond: bool, detail: str = ""):
        checks.append((name, cond, detail))
        if not cond:
            failures.append(f"{name} {detail}".strip())

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
            context = browser.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
            page = context.new_page()
            console_errors: list[str] = []
            external: list[str] = []
            page_errors: list[str] = []

            def on_request(req):
                if not req.url.startswith("file://") and not req.url.startswith("data:") and not req.url.startswith("blob:"):
                    external.append(req.url)

            page.on("request", on_request)
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.goto(url, wait_until="load")

            check("page title", "Program Ledger" in page.title())
            check("no external requests", len(external) == 0, json.dumps(external[:3]))
            check("no page errors", len(page_errors) == 0, "; ".join(page_errors[:3]))
            hero_sub = " ".join(page.locator(".hero .sub").inner_text().split())
            check("first screen states offline core demo; hosted sync not included",
                  "offline core demo; hosted sync not included" in hero_sub, hero_sub[-120:])
            page.screenshot(path=os.path.join(args.shots, "00-landing.png"), full_page=False)

            # ARIA wiring: unique ids, every aria-controls/aria-labelledby target exists
            aria = page.evaluate("""() => {
                const ids = {}; const dupes = [];
                document.querySelectorAll('[id]').forEach(el => { if(ids[el.id]) dupes.push(el.id); ids[el.id] = 1; });
                const missing = [];
                document.querySelectorAll('[aria-controls],[aria-labelledby]').forEach(el => {
                    for (const attr of ['aria-controls','aria-labelledby']) {
                        const v = el.getAttribute(attr);
                        if(!v) continue;
                        v.split(/\\s+/).forEach(id => { if(id && !ids[id]) missing.push(attr + '=' + id); });
                    }
                });
                return {dupes: dupes, missing: missing};
            }""")
            check("DOM ids are unique", len(aria["dupes"]) == 0, json.dumps(aria["dupes"][:5]))
            check("aria-controls and aria-labelledby targets exist", len(aria["missing"]) == 0,
                  json.dumps(aria["missing"][:5]))
            check("every role=tab has aria-controls", page.locator("[role='tab']:not([aria-controls])").count() == 0)

            first_card = page.locator('[data-routine-panel="pl-push-a"] .tl-item').first.bounding_box()
            check("timeline starts within the first viewport", first_card is not None and first_card["y"] < 900,
                  str(first_card))

            # 1) Timeline view (default)
            tl = page.locator('[data-routine-panel="pl-push-a"] [data-view-panel="timeline"]')
            check("timeline visible", tl.is_visible())
            check("timeline has 4 entries", tl.locator(".tl-item").count() == 4,
                  f"got {tl.locator('.tl-item').count()}")
            check("sample-data banner present", "Sample data" in page.locator(".sample-banner").inner_text())
            check("reconstructed entry present", tl.locator(".source-badge.dashed").count() == 1)
            match_note = tl.locator(".match-note").inner_text()
            check("timeline match note is scoped to the tracked structural signature",
                  "The latest logged session has the same tracked structural signature as the current snapshot." in match_note
                  and "Workout history does not verify every routine target, note, or setting." in match_note,
                  match_note)

            # Screenshot: timeline cards (scroll the timeline into view under the tabs)
            page.evaluate("""() => {
                const el = document.querySelector('[data-routine-panel="pl-push-a"] .timeline');
                window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 110);
            }""")
            page.screenshot(path=os.path.join(args.shots, "01-timeline.png"), full_page=False)
            page.evaluate("window.scrollTo(0, 0)")

            # 2) Diff view for v2
            page.locator(".view-tab[data-view='diff']").click()
            diff = page.locator('[data-routine-panel="pl-push-a"] [data-diff-for="snap-2"]')
            check("diff v2 visible", diff.is_visible())
            check("diff v2 has 5 changes", diff.locator(".diff-table tbody tr").count() == 5,
                  f"got {diff.locator('.diff-table tbody tr').count()}")
            check("diff heading uses the title at that version", "Push A · v1 → v2" in diff.locator("h3").inner_text(),
                  diff.locator("h3").inner_text())
            check("diff v2 uses full hash in the hashbox", len(diff.locator("code.hash-long").inner_text()) == 64,
                  diff.locator("code.hash-long").inner_text())
            check("copy summary text lists every change", diff.locator("textarea").input_value().count("\n- ") == 5,
                  diff.locator("textarea").input_value()[:120])
            diff.screenshot(path=os.path.join(args.shots, "02-diff.png"))

            # Download JSON button (browser download event)
            with page.expect_download() as dl_info:
                diff.locator("[data-download-routine]").click()
            download = dl_info.value
            check("download filename", download.suggested_filename == "program-ledger-pl-push-a.json",
                  download.suggested_filename)
            dl_path = download.path()
            with open(dl_path, "r", encoding="utf-8") as fh:
                exported = json.load(fh)
            check("export has 3 snapshots and timeline", len(exported["snapshots"]) == 3 and
                  exported["timeline"]["snapshot_count"] == 3)
            check("export snapshot canonical hashes match", all(
                __import__("hashlib").sha256(s["canonical_json"].encode("utf-8")).hexdigest() == s["hash"]
                for s in exported["snapshots"]))

            # 3) Verify button: in-browser SHA-256 recomputation
            diff.locator(".verify-btn").click()
            status = diff.locator('[data-verify-status="v2"]').inner_text()
            check("verify button reports match", status.startswith("Match ✓"), status)

            # 4) Evidence view for v2 (Improved)
            page.locator(".view-tab[data-view='evidence']").click()
            ev = page.locator('[data-routine-panel="pl-push-a"] [data-evidence-for="snap-2"]')
            check("evidence v2 visible", ev.is_visible())
            ev_text = ev.inner_text()
            check("evidence shows Improved", "Improved +4.2%" in ev_text)
            check("evidence shows caveats", "What this can't tell you" in ev_text)
            check("evidence shows control group", "Control group" in ev_text)
            check("evidence shows sample window dates", "Oct 12, 2026 – Oct 23, 2026" in ev_text, ev_text[:200])
            routine_chip = " ".join(ev.locator('[data-sample="routine"]').first.inner_text().split())
            exercise_chip = " ".join(ev.locator('[data-sample="exercise"]').first.inner_text().split())
            eligible_chip = " ".join(ev.locator('[data-sample="eligible"]').first.inner_text().split())
            check("v2 evidence distinguishes routine sample counts",
                  "Routine sessions 6 before / 6 after" in routine_chip, routine_chip)
            check("v2 evidence shows exercise sessions logged",
                  "Bench Press (Barbell) sessions logged 6 before / 6 after" in exercise_chip, exercise_chip)
            check("v2 evidence shows eligible e1RM sessions",
                  "Eligible e1RM sessions 6 before / 6 after" in eligible_chip, eligible_chip)
            ev2_ctrl = " ".join(ev.locator(".control-box").inner_text().split())
            check("v2 control box shows candidate/eligible/descriptive/excluded counts",
                  "Candidates 3 · in control median 3 · descriptive only 0 · excluded 0" in ev2_ctrl,
                  ev2_ctrl[:220])
            eligible_rows = ev.locator('.control-table tbody tr[data-control="eligible"]')
            check("v2 control table lists per-lift eligible session counts",
                  eligible_rows.count() == 3 and all("6 / 6" in r for r in eligible_rows.all_inner_texts()),
                  json.dumps(eligible_rows.all_inner_texts()[:2]))
            ev.screenshot(path=os.path.join(args.shots, "03-evidence.png"))

            # 5) Evidence for v3 (Too early) via the timeline button
            page.locator(".view-tab[data-view='timeline']").click()
            tl.locator('[data-goto-view="evidence"][data-boundary="snap-3"]').first.click()
            ev3 = page.locator('[data-routine-panel="pl-push-a"] [data-evidence-for="snap-3"]')
            check("evidence v3 visible", ev3.is_visible())
            ev3_text = ev3.inner_text()
            check("evidence v3 says Too early", "Too early" in ev3_text)
            check("evidence v3 new exercise explains no baseline", "is new in this change" in ev3_text)
            # Too early cards must not show change percentages in the Change column
            change_cells = ev3.locator("table.metrics td:last-child").all_inner_texts()
            check("too-early change column is hidden", len(change_cells) > 0 and all(c.strip() == "n/a" for c in change_cells),
                  json.dumps(change_cells[:6]))
            ev3_eligible = [" ".join(s.split()) for s in ev3.locator('[data-sample="eligible"]').all_inner_texts()]
            check("v3 evidence shows per-exercise eligible e1RM session counts",
                  "Eligible e1RM sessions 0 before / 2 after" in ev3_eligible
                  and "Eligible e1RM sessions 6 before / 2 after" in ev3_eligible
                  and "Eligible e1RM sessions 6 before / 0 after" in ev3_eligible,
                  json.dumps(ev3_eligible))
            check("v3 too-early reason cites the exercise's eligible e1RM sessions",
                  "2 eligible e1RM sessions after the change" in ev3_text, ev3_text[:300])
            ev3_ctrl = " ".join(ev3.locator(".control-box").inner_text().split())
            check("v3 control box marks Bench descriptive only",
                  "Candidates 1 · in control median 0 · descriptive only 1 · excluded 0" in ev3_ctrl
                  and "n=6 vs n=2" in ev3_ctrl and "not isolated evidence" not in ev3_ctrl, ev3_ctrl[:320])
            check("v3 descriptive control is not an eligible control row",
                  ev3.locator('.control-table tbody tr[data-control="descriptive"]').count() == 1
                  and ev3.locator('.control-table tbody tr[data-control="eligible"]').count() == 0)
            ev3.screenshot(path=os.path.join(args.shots, "04-evidence-too-early.png"))

            # 6) Routine switch: Pull A and Legs A have one snapshot; their Diff and
            #    Evidence empty states must actually be visible (boundary sentinel "none")
            page.locator(".routine-btn[data-routine='pl-pull-a']").click()
            pull_tl = page.locator('[data-routine-panel="pl-pull-a"] [data-view-panel="timeline"]')
            check("Pull A timeline visible", pull_tl.is_visible())
            check("Push A timeline hidden", not tl.is_visible())
            check("Pull A evidence view hidden while Timeline is active", not page.locator(
                '[data-routine-panel="pl-pull-a"] [data-view-panel="evidence"]').is_visible())
            for rid, label in (("pl-pull-a", "Pull A"), ("pl-legs-a", "Legs A")):
                page.locator(f".routine-btn[data-routine='{rid}']").click()
                page.locator(".view-tab[data-view='diff']").click()
                d_empty = page.locator(f'[data-routine-panel="{rid}"] [data-diff-for="none"]')
                d_text = d_empty.inner_text()
                check(f"{label} diff empty state visible", d_empty.is_visible())
                check(f"{label} diff empty state text", "No snapshot changes yet" in d_text)
                check(f"{label} diff empty state names the connected app and Re-sync",
                      "In the connected app, edit the routine in Hevy and run Re-sync." in d_text, d_text[:160])
                check(f"{label} diff empty state states the observed-snapshot scope",
                      "record the differences between the routine snapshots it observes" in d_text
                      and "cannot recover every edit or intermediate version" in d_text
                      and "exactly what changed" not in d_text, d_text[:200])
                e_empty = page.locator(f'[data-routine-panel="{rid}"] [data-evidence-for="none"]')
                check(f"{label} evidence empty state hidden on Diff view", not e_empty.is_visible())
                page.locator(".view-tab[data-view='evidence']").click()
                e_text = e_empty.inner_text()
                check(f"{label} evidence empty state visible", e_empty.is_visible())
                check(f"{label} evidence empty state text", "No change to score yet" in e_text)
                check(f"{label} diff empty state hidden on Evidence view", not d_empty.is_visible())
            page.locator(".routine-btn[data-routine='pl-pull-a']").click()
            check("returning to Pull A resets to Timeline with no visible diff block",
                  page.locator('[data-routine-panel="pl-pull-a"] [data-view-panel="timeline"]').is_visible() and
                  not page.locator('[data-routine-panel="pl-pull-a"] [data-diff-for="none"]').is_visible())

            # 7) Open methods + keyboard navigation on both tab lists
            page.locator(".routine-btn[data-routine='pl-push-a']").click()
            push_tab = page.locator(".routine-btn[data-routine='pl-push-a']")
            pull_tab = page.locator(".routine-btn[data-routine='pl-pull-a']")
            check("routine tabs use roving tabindex", push_tab.get_attribute("tabindex") == "0" and
                  pull_tab.get_attribute("tabindex") == "-1",
                  f"push={push_tab.get_attribute('tabindex')} pull={pull_tab.get_attribute('tabindex')}")
            push_tab.focus()
            page.keyboard.press("ArrowRight")
            check("routine ArrowRight selects next routine", pull_tab.get_attribute("aria-selected") == "true" and
                  page.locator('[data-routine-panel="pl-pull-a"]').is_visible())
            check("routine ArrowRight keeps focus on the routine tab",
                  page.evaluate("document.activeElement && document.activeElement.dataset.routine") == "pl-pull-a")
            check("view tab aria-controls follows active routine",
                  page.locator(".view-tab[data-view='timeline']").get_attribute("aria-controls") == "pull-a-timeline",
                  str(page.locator(".view-tab[data-view='timeline']").get_attribute("aria-controls")))
            page.keyboard.press("ArrowLeft")
            check("routine ArrowLeft returns to previous routine", push_tab.get_attribute("aria-selected") == "true" and
                  page.locator('[data-routine-panel="pl-push-a"]').is_visible())
            check("view tab aria-controls back to push-a-timeline",
                  page.locator(".view-tab[data-view='timeline']").get_attribute("aria-controls") == "push-a-timeline",
                  str(page.locator(".view-tab[data-view='timeline']").get_attribute("aria-controls")))

            # View tabs: roving focus stays on the active tab through Arrow/Home/End/Enter/Space
            v_tl = page.locator(".view-tab[data-view='timeline']")
            v_diff = page.locator(".view-tab[data-view='diff']")
            v_ev = page.locator(".view-tab[data-view='evidence']")
            v_me = page.locator(".view-tab[data-view='methods']")

            def focused_view():
                return page.evaluate(
                    "() => { const a = document.activeElement; return a && a.classList && "
                    "a.classList.contains('view-tab') ? a.dataset.view : (a ? (a.id || a.tagName) : null); }")

            v_tl.focus()
            page.keyboard.press("ArrowRight")
            check("view ArrowRight selects Diff", v_diff.get_attribute("aria-selected") == "true" and
                  page.locator('[data-routine-panel="pl-push-a"] [data-view-panel="diff"]').is_visible())
            check("view ArrowRight keeps focus on the Diff tab", focused_view() == "diff", str(focused_view()))
            check("view ArrowRight moves roving tabindex",
                  v_diff.get_attribute("tabindex") == "0" and v_tl.get_attribute("tabindex") == "-1",
                  f"diff={v_diff.get_attribute('tabindex')} timeline={v_tl.get_attribute('tabindex')}")
            page.keyboard.press("ArrowRight")
            check("second view ArrowRight selects Did it work? and keeps focus",
                  v_ev.get_attribute("aria-selected") == "true" and focused_view() == "evidence", str(focused_view()))
            page.keyboard.press("ArrowRight")
            check("third view ArrowRight selects Open methods and keeps focus",
                  v_me.get_attribute("aria-selected") == "true" and focused_view() == "methods" and
                  page.locator("#view-methods").is_visible(), str(focused_view()))
            page.keyboard.press("ArrowRight")
            check("view ArrowRight wraps to Timeline and keeps focus",
                  v_tl.get_attribute("aria-selected") == "true" and focused_view() == "timeline", str(focused_view()))
            page.keyboard.press("ArrowLeft")
            check("view ArrowLeft wraps to Open methods and keeps focus",
                  v_me.get_attribute("aria-selected") == "true" and focused_view() == "methods", str(focused_view()))
            page.keyboard.press("Home")
            check("view Home selects Timeline and keeps focus",
                  v_tl.get_attribute("aria-selected") == "true" and focused_view() == "timeline", str(focused_view()))
            page.keyboard.press("End")
            check("view End selects Open methods and keeps focus",
                  v_me.get_attribute("aria-selected") == "true" and focused_view() == "methods", str(focused_view()))
            page.keyboard.press("Home")
            page.keyboard.press("Enter")
            check("view Enter on the active tab keeps selection and focus",
                  v_tl.get_attribute("aria-selected") == "true" and focused_view() == "timeline", str(focused_view()))
            page.keyboard.press("Space")
            check("view Space on the active tab keeps selection and focus",
                  v_tl.get_attribute("aria-selected") == "true" and focused_view() == "timeline", str(focused_view()))
            check("focus did not fall back to main during tab navigation",
                  page.evaluate("document.activeElement && document.activeElement.id") != "main")
            v_diff.click()
            check("mouse click on a view tab keeps focus on the tab",
                  v_diff.get_attribute("aria-selected") == "true" and focused_view() == "diff", str(focused_view()))

            # A transition from inside a panel (timeline "View diff") moves focus to main
            v_tl.click()
            page.locator('[data-routine-panel="pl-push-a"] [data-goto-view="diff"][data-boundary="snap-3"]').first.click()
            check("timeline View diff link switches to Diff", v_diff.get_attribute("aria-selected") == "true" and
                  page.locator('[data-routine-panel="pl-push-a"] [data-diff-for="snap-3"]').is_visible())
            check("timeline View diff link moves focus to main",
                  page.evaluate("document.activeElement && document.activeElement.id") == "main",
                  str(page.evaluate("document.activeElement && (document.activeElement.id || document.activeElement.tagName)")))
            v_ev.click()
            page.locator('[data-routine-panel="pl-push-a"] [data-evidence-for="snap-3"] [data-goto-view="timeline"]').click()
            check("panel Back to timeline link returns to Timeline and moves focus to main",
                  v_tl.get_attribute("aria-selected") == "true" and
                  page.evaluate("document.activeElement && document.activeElement.id") == "main")

            page.locator(".view-tab[data-view='methods']").click()
            methods = page.locator("#view-methods")
            check("methods visible", methods.is_visible())
            mtext = methods.inner_text()
            check("methods mentions Epley", "Epley" in mtext)
            check("methods mentions read-only scopes", "read-routine" in mtext)
            mtext_norm = " ".join(mtext.split())
            check("methods explains the superset_id hash vs diff policy",
                  "Snapshot identity keeps the raw superset_id number" in mtext_norm
                  and "superset group membership only" in mtext_norm, mtext_norm[:200])
            check("methods scopes the minimum sample to eligible e1RM sessions per exercise",
                  "eligible e1RM sessions for that exercise and 2 working sets on each side" in mtext_norm,
                  mtext_norm[:200])
            check("methods snapshot identity matches README scope",
                  "schema-aligned canonical representation based on the Hevy Public API Routine schema" in mtext
                  and "fixed JSON shape" not in mtext)
            check("methods lists included and excluded fields",
                  "exercise_template_id" in mtext and "pinned_notes[].created_at" in mtext
                  and "workout media" in mtext)
            check("page text drops the overclaim phrase",
                  "exactly what changed" not in page.locator("body").inner_text())
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(path=os.path.join(args.shots, "06-open-methods.png"), full_page=False)

            # 8) JS SHA-256 equals the Python hashes for every snapshot
            digest = page.evaluate("""() => {
                const out = [];
                document.querySelectorAll('script#demo-data').forEach(()=>{});
                const data = JSON.parse(document.getElementById('demo-data').textContent);
                for (const r of data.routines) for (const s of r.snapshots) out.push([s.version, s.hash, window.__pl_sha256(s.canonical)]);
                return out;
            }""")
            mismatches = [d for d in digest if d[1] != d[2]]
            check("in-browser SHA-256 matches Python for all snapshots", len(mismatches) == 0, json.dumps(mismatches[:2]))
            check("snapshot hashes cover all routines", len(digest) >= 5, f"got {len(digest)}")

            # 9) Mobile layout: 390x844, no horizontal overflow
            mobile = context.new_page()
            mobile.set_viewport_size({"width": 390, "height": 844})
            m_errors: list[str] = []
            mobile.on("pageerror", lambda e: m_errors.append(str(e)))
            mobile.goto(url, wait_until="load")
            overflow = mobile.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check("mobile has no horizontal overflow", overflow <= 1, f"overflow {overflow}px")
            check("mobile page errors", len(m_errors) == 0, "; ".join(m_errors[:2]))
            mobile.screenshot(path=os.path.join(args.shots, "05-mobile-timeline.png"), full_page=True)
            mobile.locator(".view-tab[data-view='evidence']").click()
            m_ev = mobile.locator('[data-routine-panel="pl-push-a"] [data-evidence-for="snap-2"]')
            check("mobile evidence visible", m_ev.is_visible())
            overflow2 = mobile.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check("mobile evidence has no horizontal overflow", overflow2 <= 1, f"overflow {overflow2}px")
            mobile.screenshot(path=os.path.join(args.shots, "07-mobile-evidence.png"), full_page=True)

            check("no console errors", len(console_errors) == 0, "; ".join(console_errors[:3]))

            # 10) Empty-diff snapshot (re-issued superset_id, members unchanged) explains itself
            empty_path = _write_empty_diff_page()
            ep = context.new_page()
            e_errors: list[str] = []
            e_external: list[str] = []
            ep.on("pageerror", lambda e: e_errors.append(str(e)))
            ep.on("request", lambda req: e_external.append(req.url)
                  if not (req.url.startswith("file://") or req.url.startswith("data:")
                          or req.url.startswith("blob:")) else None)
            ep.goto("file://" + empty_path, wait_until="load")
            e_tl = ep.locator('[data-routine-panel="r-sup"] [data-view-panel="timeline"]')
            check("empty-diff snapshot timeline states payload changed; no structural diff",
                  "Snapshot payload changed; no structural diff" in e_tl.inner_text(),
                  e_tl.inner_text()[:200])
            check("empty-diff snapshot timeline explains the re-issued superset_id",
                  "re-issued superset_id" in e_tl.inner_text(), e_tl.inner_text()[:200])
            ep.locator(".view-tab[data-view='diff']").click()
            e_diff = ep.locator('[data-routine-panel="r-sup"] [data-diff-for="snap-2"]')
            check("empty-diff snapshot diff view explains the empty diff",
                  "Snapshot payload changed; no structural diff" in e_diff.inner_text()
                  and e_diff.locator(".diff-table tbody tr").count() == 0, e_diff.inner_text()[:200])
            ep.locator(".view-tab[data-view='evidence']").click()
            e_ev = ep.locator('[data-routine-panel="r-sup"] [data-evidence-for="snap-2"]')
            check("empty-diff snapshot evidence card says there is nothing to score",
                  "nothing to score" in e_ev.inner_text(), e_ev.inner_text()[:200])
            ep.set_viewport_size({"width": 390, "height": 844})
            e_overflow = ep.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check("empty-diff snapshot page has no mobile overflow", e_overflow <= 1, f"overflow {e_overflow}px")
            check("empty-diff snapshot page has no errors or external requests",
                  len(e_errors) == 0 and len(e_external) == 0, json.dumps(e_errors[:2] + e_external[:2]))
            ep.close()

            browser.close()
    except Exception as exc:
        msg = str(exc)
        if "Executable doesn't exist" in msg or "shared libraries" in msg or "TargetClosedError" in msg:
            print(f"UI CHECK SKIPPED: chromium unavailable: {msg[:200]}")
            return 0 if args.allow_skip else 2
        print(f"UI CHECK FAIL: {type(exc).__name__}: {msg[:400]}")
        return 1

    for name, cond, detail in checks:
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}{(': ' + detail) if detail and not cond else ''}")
    if failures:
        print(f"UI CHECK FAIL ({len(failures)} failed of {len(checks)})")
        return 1
    print(f"UI CHECK PASS ({len(checks)} checks): screenshots in {os.path.relpath(args.shots, REPO_ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
