"""Hard rules for the deliverable: clean metadata, no place names, no causal text,
read-only demo page with no external requests."""
import collections
import os
import re
import unittest
from html.parser import HTMLParser

from program_ledger.language import find_causal_claims

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(REPO, "demo", "program-ledger-demo.html")

# Internal-work traces and locations that must never appear in the deliverable.
# Patterns that are also test-data here are assembled so this file stays clean.
BANNED = [
    "pick" + "le", r"\bdra" + "ft\b", r"\bfin" + "al\b", "kyung" + "nam", "경남" + "대", "chang" + "won",
    "창" + "원", "se" + "jong", "세" + "종", "open" + "ai", "anthro" + "pic", "chat" + "gpt",
    "clau" + "de", "copi" + "lot", "assis" + "tant",
]
PLACES = ["경남" + "대", "창" + "원", "세" + "종", "kyung" + "nam", "chang" + "won", "se" + "jong"]

SCANNED_DIRS = ["program_ledger", "tools", "fixtures"]
SCANNED_FILES = ["README.md", "LICENSE", "qa_check.py", "demo/program-ledger-demo.html"]


def _scanned_paths():
    paths = []
    for d in SCANNED_DIRS:
        for root, _dirs, files in os.walk(os.path.join(REPO, d)):
            for f in sorted(files):
                if f.endswith((".pyc",)):
                    continue
                paths.append(os.path.join(root, f))
    for f in SCANNED_FILES:
        p = os.path.join(REPO, f)
        if os.path.exists(p):
            paths.append(p)
    return paths


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self._skip = 0
        self.tags = set()
        self.attrs = []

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


class TestNoInternalTraces(unittest.TestCase):
    def test_banned_tokens_absent_from_deliverable(self):
        hits = []
        for path in _scanned_paths():
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            for pattern in BANNED:
                m = re.search(pattern, text, re.IGNORECASE)
                if m:
                    hits.append((os.path.relpath(path, REPO), pattern, m.group(0)))
        self.assertEqual(hits, [])

    def test_tests_and_docs_have_no_internal_tool_names(self):
        for rel in ("tests",):
            for root, _dirs, files in os.walk(os.path.join(REPO, rel)):
                for f in sorted(files):
                    if not f.endswith(".py"):
                        continue
                    p = os.path.join(root, f)
                    with open(p, "r", encoding="utf-8") as fh:
                        text = fh.read()
                    for pattern in ["pick" + "le"] + PLACES:
                        self.assertIsNone(re.search(pattern, text, re.IGNORECASE), (f, pattern))

    def test_fixture_is_labelled_sample_data(self):
        with open(DEMO, encoding="utf-8") as fh:
            self.assertIn("Sample data", fh.read())
        with open(os.path.join(REPO, "fixtures", "sample_12week.json"), encoding="utf-8") as fh:
            self.assertIn('"label": "Sample data"', fh.read())


class TestDemoHtml(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(DEMO, "r", encoding="utf-8") as fh:
            cls.html = fh.read()
        cls.parser = _TextExtractor()
        cls.parser.feed(cls.html)
        cls.text = " ".join(cls.parser.parts)
        cls.text = re.sub(r"\s+", " ", cls.text)

    def test_visible_text_has_no_causal_claims(self):
        self.assertEqual(find_causal_claims(self.text), [])

    def test_read_only_page_no_forms_or_inputs(self):
        tags = self.parser.tags
        self.assertNotIn("form", tags)
        self.assertNotIn("input", tags)
        self.assertNotIn("img", tags)
        self.assertNotIn("iframe", tags)
        self.assertNotIn("<form", self.html.lower())
        for tag, k, v in self.parser.attrs:
            if k in ("src", "href", "action") and v:
                self.assertFalse(v.startswith("http"), (tag, k, v))
                self.assertFalse(v.startswith("//"), (tag, k, v))
        self.assertNotIn("http://", self.html)
        self.assertNotIn("https://", self.html)

    def test_required_product_statements_present(self):
        for phrase in ("Sample data", "Independent companion for Hevy", "Not affiliated with or endorsed by Hevy",
                       "read-routine", "read-workout", "read-exercise", "read-profile",
                       "No AI model or LLM", "No body measurements", "Open methods",
                       "What this can't tell you", "Control group", "Too early", "Verify"):
            self.assertIn(phrase, self.text, phrase)
        # The diff section must describe the key-based matching that the engine uses.
        self.assertIn("matched by key", self.text)
        self.assertNotIn("longest common subsequence", self.text.lower())

    def test_page_has_single_document_structure(self):
        self.assertTrue(self.html.startswith("<!DOCTYPE html>"))
        self.assertIn('<html lang="en">', self.html)
        self.assertEqual(self.html.count("<h1>"), 1)
        self.assertIn('name="viewport"', self.html)
        self.assertIn("prefers-reduced-motion", self.html)

    def test_no_inline_event_handlers(self):
        self.assertIsNone(re.search(r"\son[a-z]+\s*=\s*['\"]", self.html))

    def test_lang_and_title(self):
        self.assertIn("<title>Program Ledger", self.html)


class TestApiAndTermsAlignment(unittest.TestCase):
    def test_only_read_scopes_are_referenced(self):
        with open(DEMO, encoding="utf-8") as fh:
            html = fh.read()
        for scope in ("modify-workout", "modify-routine", "modify-exercise", "modify-body-measurement",
                      "read-body-measurement"):
            self.assertNotIn(scope, html)

    def test_methods_document_api_quirks(self):
        with open(DEMO, encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn("Retry-After", html)       # 429 has none
        self.assertIn("single-use", html)        # refresh rotation
        self.assertIn("Apps and AI plugins", html)
        self.assertIn("read-only", html.lower())


class TestFeedbackP1P2(unittest.TestCase):
    """Regression tests for the accessibility, scope-wording and methodology feedback."""

    @classmethod
    def setUpClass(cls):
        with open(DEMO, "r", encoding="utf-8") as fh:
            cls.html = fh.read()
        with open(os.path.join(REPO, "README.md"), "r", encoding="utf-8") as fh:
            cls.readme = re.sub(r"\s+", " ", fh.read())
        cls.parser = _TextExtractor()
        cls.parser.feed(cls.html)
        cls.text = re.sub(r"\s+", " ", " ".join(cls.parser.parts))

        class _Refs(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.ids = []
                self.refs = []
                self.tabs = []
                self.panels = []

            def handle_starttag(self, tag, attrs):
                d = {k: v for k, v in attrs}
                if d.get("id"):
                    self.ids.append(d["id"])
                for attr in ("aria-controls", "aria-labelledby"):
                    for tok in (d.get(attr) or "").split():
                        self.refs.append((attr, tok))
                if d.get("role") == "tab":
                    self.tabs.append(d)
                if d.get("role") == "tabpanel":
                    self.panels.append(d)

        cls.refs = _Refs()
        cls.refs.feed(cls.html)

    def test_ids_are_unique(self):
        dupes = {k: v for k, v in collections.Counter(self.refs.ids).items() if v > 1}
        self.assertEqual(dupes, {})

    def test_aria_references_resolve(self):
        ids = set(self.refs.ids)
        missing = [(a, t) for a, t in self.refs.refs if t not in ids]
        self.assertEqual(missing, [])

    def test_tabs_and_tabpanels_are_linked(self):
        panel_ids = {d["id"] for d in self.refs.panels if d.get("id")}
        for tab in self.refs.tabs:
            self.assertTrue(tab.get("aria-controls"), tab)
            for tok in tab["aria-controls"].split():
                self.assertIn(tok, panel_ids, (tab.get("id"), tok))
        for panel in self.refs.panels:
            self.assertTrue(panel.get("aria-labelledby"), panel)

    def test_routine_panels_and_progression_headings_are_unique(self):
        ids = set(self.refs.ids)
        self.assertNotIn("prog-h", ids)
        for slug in ("push-a", "pull-a", "legs-a"):
            for suffix in ("timeline", "diff", "evidence", "prog-h"):
                self.assertIn(f"{slug}-{suffix}", ids)
            self.assertIn(f"rpanel-{slug}", ids)
            self.assertIn(f"rtab-{slug}", ids)

    def test_scope_wording_and_demo_line(self):
        phrase = "preserves every distinct routine version it observes at sync time"
        self.assertIn(phrase, self.text)
        self.assertIn(phrase, self.readme)
        self.assertIn("cannot recover every edit or every intermediate version", self.text)
        self.assertIn("cannot recover every edit or every intermediate version", self.readme)
        self.assertIn("Synthetic data · offline demo · no Hevy account connected", self.text)

    def test_verify_disclaimer_present(self):
        sentence = ("Verify checks that the exported canonical JSON matches its SHA-256 digest. "
                    "It does not independently prove who captured the snapshot or when.")
        self.assertIn(sentence, self.text)
        self.assertIn(sentence, self.readme)

    def test_methods_verdicts_match_readme(self):
        for phrase in ("≥ +2.0%", "≤ −2.0%", "> −2.0% and < +2.0%", "max(2.0%, 50% of",
                       "rounded half-up to 0.1", "mixed"):
            self.assertIn(phrase, self.text, "HTML: " + phrase)
            self.assertIn(phrase, self.readme, "README: " + phrase)
        self.assertNotIn("otherwise No clear change", self.readme)
        self.assertNotIn("max(2%, 50%", self.readme)


class TestFeedbackV2Residuals(unittest.TestCase):
    """Regression tests for the two residual UI bugs and the two wording fixes from v2 feedback."""

    @classmethod
    def setUpClass(cls):
        with open(DEMO, "r", encoding="utf-8") as fh:
            cls.html = fh.read()
        with open(os.path.join(REPO, "README.md"), "r", encoding="utf-8") as fh:
            cls.readme = re.sub(r"\s+", " ", fh.read())
        parser = _TextExtractor()
        parser.feed(cls.html)
        cls.text = re.sub(r"\s+", " ", " ".join(parser.parts))
        with open(os.path.join(REPO, "program_ledger", "canonical.py"), "r", encoding="utf-8") as fh:
            cls.canonical_src = fh.read()

    def test_single_snapshot_routines_render_empty_state_sentinels(self):
        self.assertEqual(self.html.count('data-diff-for="none"'), 2)
        self.assertEqual(self.html.count('data-evidence-for="none"'), 2)
        self.assertIn("No snapshot changes yet", self.text)
        self.assertIn("No change to score yet", self.text)

    def test_js_normalises_missing_boundary_to_empty_state_sentinel(self):
        self.assertIn('var boundaryKey = state.boundary || "none";', self.html)
        self.assertIn('el.getAttribute("data-diff-for") !== boundaryKey', self.html)
        self.assertIn('el.getAttribute("data-evidence-for") !== boundaryKey', self.html)
        self.assertNotIn('getAttribute("data-diff-for") !== state.boundary', self.html)

    def test_js_does_not_steal_focus_from_view_tabs(self):
        self.assertNotIn('classList.contains("view-tab")', self.html)
        self.assertIn("function apply(moveFocus){", self.html)
        self.assertIn('go(t.getAttribute("data-goto-view"), t.getAttribute("data-boundary"), true)', self.html)

    def test_empty_state_distinguishes_offline_demo_from_connected_app(self):
        self.assertIn("In the connected app, edit the routine in Hevy and run Re-sync.", self.text)
        self.assertNotIn("Edit it in Hevy, then tap Re-sync", self.text)

    def test_too_early_control_note_states_sample_sizes(self):
        self.assertIn("Descriptive only: Bench Press (Barbell) +1.3% (n=6 vs n=2 eligible e1RM sessions)",
                      self.text)
        self.assertIn("No control lift has at least 3 eligible e1RM sessions on each side, "
                      "so there is no control median or flag.", self.text)
        self.assertNotIn("The comparison is shown once enough sessions are logged.", self.text)

    def test_readme_schema_wording_is_bounded(self):
        self.assertIn("schema-aligned canonical representation of the routine fields used by the ledger",
                      self.readme)
        self.assertNotIn("field for field", self.readme)
        self.assertNotIn("field for field", self.canonical_src)


class TestFeedbackV3Wording(unittest.TestCase):
    """Regression tests for the v3 feedback wording: UI copy matches the README's stated scope."""

    @classmethod
    def setUpClass(cls):
        with open(DEMO, "r", encoding="utf-8") as fh:
            cls.html = fh.read()
        with open(os.path.join(REPO, "README.md"), "r", encoding="utf-8") as fh:
            cls.readme = re.sub(r"\s+", " ", fh.read())
        parser = _TextExtractor()
        parser.feed(cls.html)
        cls.text = re.sub(r"\s+", " ", " ".join(parser.parts))

    def test_empty_state_no_longer_promises_every_edit(self):
        self.assertNotIn("exactly what changed", self.html.lower())
        self.assertNotIn("exactly what changed", self.text.lower())
        sentence = ("In the connected app, edit the routine in Hevy and run Re-sync. Program Ledger will record the "
                    "differences between the routine snapshots it observes. Workout history can help reconstruct some "
                    "structural changes, but it cannot recover every edit or intermediate version.")
        self.assertEqual(self.text.count(sentence), 2)  # Pull A and Legs A
        self.assertNotIn("with a before-and-after", self.text)

    def test_open_methods_snapshot_identity_matches_readme_scope(self):
        self.assertNotIn("fixed JSON shape", self.html)
        sentence = ("Program Ledger normalises the routine fields it tracks into a schema-aligned canonical "
                    "representation based on the Hevy Public API Routine schema. Fields excluded as volatile, "
                    "unsupported, or outside the ledger's scope are not part of snapshot identity.")
        self.assertIn(sentence, self.text)
        self.assertIn("schema-aligned canonical representation of the routine fields used by the ledger", self.readme)
        for field in ("exercise_template_id", "pinned_notes[].content", "custom_metric",
                      "pinned_notes[].created_at", "workout media"):
            self.assertIn(field, self.text, field)

    def test_match_note_is_limited_to_tracked_structural_signature(self):
        sentence = ("The latest logged session has the same tracked structural signature as the current snapshot. "
                    "Workout history does not verify every routine target, note, or setting.")
        self.assertEqual(self.text.count(sentence), 3)  # Push A, Pull A, Legs A
        self.assertNotIn("Current snapshot matches the structure of the latest logged session", self.html)


class TestFeedbackP1V4(unittest.TestCase):
    """Feedback 8.4/10 (P1/P2/P3): per-exercise sample minimum, control sample minimum,
    superset_id policy, UI SKIPPED separation and the demo first-screen scope note."""

    @classmethod
    def setUpClass(cls):
        with open(DEMO, "r", encoding="utf-8") as fh:
            cls.html = fh.read()
        with open(os.path.join(REPO, "README.md"), "r", encoding="utf-8") as fh:
            cls.readme = re.sub(r"\s+", " ", fh.read())
        parser = _TextExtractor()
        parser.feed(cls.html)
        cls.text = re.sub(r"\s+", " ", " ".join(parser.parts))
        with open(os.path.join(REPO, "qa_check.py"), "r", encoding="utf-8") as fh:
            cls.qa = fh.read()

    def test_demo_first_screen_states_offline_core_demo(self):
        self.assertIn("offline core demo; hosted sync not included", self.html)
        self.assertIn("offline core demo; hosted sync not included", self.text)

    def test_demo_shows_three_separate_session_counts(self):
        self.assertIn("Routine sessions", self.text)
        self.assertIn("sessions logged", self.text)
        self.assertIn("Eligible e1RM sessions", self.text)
        self.assertIn("Eligible e1RM sessions 6 before / 2 after", self.text)
        self.assertIn("Candidates 1 · in control median 0 · descriptive only 1 · excluded 0", self.text)
        self.assertIn("descriptive only · n=6 vs n=2", self.text)

    def test_methods_and_readme_state_superset_id_policy(self):
        self.assertIn("Snapshot identity keeps the raw superset_id number", self.text)
        self.assertIn("The canonical routine keeps the raw `superset_id` value", self.readme)
        self.assertIn("superset group membership only", self.text)

    def test_methods_and_readme_scope_minimum_to_eligible_e1rm_sessions(self):
        self.assertIn("eligible e1RM sessions for that exercise", self.text)
        self.assertIn("≥ 3 eligible e1RM observation sessions for that exercise on each side", self.readme)
        self.assertIn("descriptive only (n=X vs n=Y)", self.readme)

    def test_qa_check_separates_ui_skip_and_supports_require_ui(self):
        self.assertIn("ALL PASS (UI SKIPPED)", self.qa)
        self.assertIn("--require-ui", self.qa)
        self.assertIn("ALL PASS (UI SKIPPED)", self.readme)
        self.assertIn("--require-ui", self.readme)


class TestFeedbackOccurrenceV5(unittest.TestCase):
    """8.7/10 feedback (high/medium): occurrence key policy and the empty-diff snapshot wording."""

    @classmethod
    def setUpClass(cls):
        with open(DEMO, "r", encoding="utf-8") as fh:
            cls.html = fh.read()
        with open(os.path.join(REPO, "README.md"), "r", encoding="utf-8") as fh:
            cls.readme = re.sub(r"\s+", " ", fh.read())
        parser = _TextExtractor()
        parser.feed(cls.html)
        cls.text = re.sub(r"\s+", " ", " ".join(parser.parts))

    def test_methods_state_occurrence_key_policy(self):
        self.assertIn("matched by (exercise_template_id, occurrence ordinal)", self.text)
        self.assertIn("occurrence 2", self.text)
        self.assertIn("affected_exercises()", self.readme)
        self.assertIn("(exercise_template_id, occurrence)", self.readme)

    def test_methods_and_readme_state_empty_diff_snapshot_wording(self):
        self.assertIn("Snapshot payload changed; no structural diff", self.text)
        self.assertIn("Snapshot payload changed; no structural diff", self.readme)


if __name__ == "__main__":
    unittest.main()
