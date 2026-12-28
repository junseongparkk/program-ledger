"""End-to-end ledger pipeline on the synthetic 12-week fixture."""
import copy
import json
import os
import unittest

from program_ledger.canonical import canonical_json, content_hash, sha256_hex, short_hash
from program_ledger.cli import demo_from_fixture, ledger_from_fixture, load_fixture
from program_ledger.report import build_demo, render_demo_html

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestFixturePipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = load_fixture()
        cls.ledger = ledger_from_fixture(cls.fx)

    def test_fixture_shape(self):
        self.assertEqual(self.fx["meta"]["label"], "Sample data")
        self.assertEqual(len(self.fx["workouts"]), 72)
        self.assertEqual(len(self.fx["syncs"]), 3)
        self.assertEqual(self.fx["meta"]["weeks"], 12)

    def test_snapshots_are_versioned_and_idempotent(self):
        push = self.ledger.routines["pl-push-a"]["snapshots"]
        self.assertEqual([s["version"] for s in push], [1, 2, 3])
        self.assertEqual(len({s["hash"] for s in push}), 3)
        for s in push:
            self.assertEqual(len(s["hash"]), 64)
            self.assertEqual(sha256_hex(s["canonical"]), s["hash"])
            self.assertEqual(canonical_json(s["normalized"]), s["canonical"])
        pull = self.ledger.routines["pl-pull-a"]["snapshots"]
        legs = self.ledger.routines["pl-legs-a"]["snapshots"]
        self.assertEqual((len(pull), len(legs)), (1, 1))

    def test_resync_with_same_data_adds_nothing(self):
        ledger = ledger_from_fixture(self.fx)
        before = {rid: len(v["snapshots"]) for rid, v in ledger.routines.items()}
        rec = ledger.sync("2026-12-27T10:00:00Z", self.fx["syncs"][-1]["routines"],
                          self.fx["syncs"][-1]["folders"], self.fx["templates"])
        self.assertEqual(rec["new_snapshots"], [])
        self.assertEqual(sorted(rec["unchanged_routines"]), ["pl-legs-a", "pl-pull-a", "pl-push-a"])
        after = {rid: len(v["snapshots"]) for rid, v in ledger.routines.items()}
        self.assertEqual(before, after)

    def test_workout_ingest_is_idempotent(self):
        ledger = ledger_from_fixture(self.fx)
        counts = ledger.ingest_workouts(self.fx["workouts"])
        self.assertEqual(counts, {"added": 0, "updated": 0, "unchanged": 72})

    def test_timeline_merged_and_deduped(self):
        tl = self.ledger.timeline("pl-push-a")
        self.assertEqual([e["label"] for e in tl["entries"]], ["Log start", "v1", "v2", "v3"])
        self.assertEqual([e["source"] for e in tl["entries"]], ["reconstructed", "snapshot", "snapshot", "snapshot"])
        self.assertEqual(tl["entries"][0]["confidence"], "high")
        self.assertEqual(tl["entries"][0]["session_count"], 3)
        self.assertEqual(len(tl["covered_reconstructed"]), 3)
        self.assertTrue(tl["current_matches_last_session"])
        self.assertEqual(tl["snapshot_count"], 3)
        self.assertEqual(tl["sessions_total"], 36)
        self.assertEqual(tl["progression_count"], 12)
        self.assertTrue(tl["entries"][-1]["is_current"])

    def test_v2_diff_and_evidence(self):
        tl = self.ledger.timeline("pl-push-a")
        v2 = [e for e in tl["entries"] if e["label"] == "v2"][0]
        self.assertFalse(v2["payload_changed_no_structural_diff"])
        self.assertEqual([c["kind"] for c in v2["changes"]],
                         ["rest_changed", "note_added", "sets_added", "weight_target_changed", "rep_range_changed"])
        self.assertEqual(v2["summary"]["headline"],
                         "Bench Press (Barbell): 3 → 4 sets (+1), weight target 80 kg → 82.5 kg (sets 1–3), "
                         "rep target 8–12 → 5–8 (sets 1–3)")
        ev = v2["evidence"]
        self.assertEqual(ev["overall"]["verdict"], "improved")
        self.assertEqual(ev["overall"]["delta_pct"], 4.2)
        self.assertEqual(ev["overall"]["primary_title"], "Bench Press (Barbell)")
        self.assertEqual(ev["overall"]["coverage"], "1 of 1 affected lift measured; 0 Too early")
        self.assertIn("1 of 1 affected lift measured; 0 Too early", ev["overall"]["headline"])
        ex = ev["exercises"][0]
        self.assertEqual(ex["e1rm"], {"before": 108.0, "after": 112.5, "delta_pct": 4.2,
                                      "n_before": 6, "n_after": 6})
        self.assertEqual(ex["sets"], {"before": 3.0, "after": 4.0})
        self.assertEqual(ev["windows"]["sample_sessions"], {"before": 6, "after": 6})
        self.assertEqual(ev["windows"]["samples"]["before"]["start"], "2026-10-12T09:00:00Z")
        self.assertEqual(ev["windows"]["samples"]["before"]["end"], "2026-10-23T09:00:00Z")
        self.assertEqual(ev["windows"]["samples"]["after"]["start"], "2026-10-26T09:00:00Z")
        self.assertEqual(ev["windows"]["samples"]["after"]["end"], "2026-11-06T09:00:00Z")
        self.assertEqual(ev["control"]["titles"],
                         ["Overhead Press (Barbell)", "Triceps Pushdown", "Cable Fly (Cable)"])
        self.assertFalse(ev["control"]["similar_move_detected"])
        self.assertEqual(ev["adherence"]["sessions_per_week_before"], 3.0)
        self.assertEqual(ev["adherence"]["sessions_per_week_after"], 3.0)

    def test_v3_diff_and_too_early(self):
        tl = self.ledger.timeline("pl-push-a")
        v3 = [e for e in tl["entries"] if e["label"] == "v3"][0]
        kinds = [c["kind"] for c in v3["changes"]]
        self.assertEqual(kinds, ["routine_renamed", "folder_moved", "exercise_added", "superset_changed",
                                 "superset_changed", "reps_target_changed", "exercise_removed"])
        ev = v3["evidence"]
        self.assertEqual(ev["overall"]["verdict"], "too_early")
        self.assertEqual(ev["overall"]["headline"],
                         "Too early: Overhead Press (Barbell) has 2 eligible e1RM sessions after the change "
                         "(need at least 3). · 0 of 3 affected lifts measurable")
        self.assertEqual(ev["overall"]["coverage"], "0 of 3 affected lifts measurable")
        self.assertEqual(ev["overall"]["affected_lifts"], 3)
        self.assertEqual(ev["overall"]["too_early_lifts"], 3)
        self.assertEqual([e["template_id"] for e in ev["exercises"]], ["0F4A7B19", "3C9E2F41", "5E7B90D2"])
        self.assertEqual([e["template_id"] for e in ev["excluded_exercises"]], ["8D21A6C3"])
        self.assertEqual(ev["exercises"][0]["verdict"], "too_early")
        self.assertIn("new in this change", ev["exercises"][0]["reason"])
        self.assertEqual(ev["windows"]["sample_sessions"], {"before": 6, "after": 2})
        self.assertEqual(ev["windows"]["routine_sessions"], {"before": 6, "after": 2})
        ohp = ev["exercises"][1]
        self.assertEqual(ohp["routine_sessions"], {"before": 6, "after": 2})
        self.assertEqual(ohp["exercise_sessions"], {"before": 6, "after": 2})
        self.assertEqual(ohp["eligible_e1rm_sessions"], {"before": 6, "after": 2})
        triceps = ev["exercises"][2]
        self.assertEqual(triceps["exercise_sessions"], {"before": 6, "after": 2})
        self.assertEqual(triceps["eligible_e1rm_sessions"], {"before": 6, "after": 0})
        # The unchanged Bench lift has only 2 eligible sessions after -> descriptive only.
        control = ev["control"]
        self.assertEqual(control["counts"],
                         {"candidates": 1, "eligible": 0, "descriptive_only": 1, "excluded": 0})
        self.assertEqual(control["details"], [])
        self.assertEqual([(d["title"], d["n_before"], d["n_after"]) for d in control["descriptive"]],
                         [("Bench Press (Barbell)", 6, 2)])
        self.assertFalse(control["similar_move_detected"])
        self.assertIn("Descriptive only: Bench Press (Barbell) +1.3% (n=6 vs n=2 eligible e1RM sessions)",
                      control["note"])
        self.assertTrue(any("left out of the estimated 1RM" in c for c in ev["caveats"]))

    def test_v2_evidence_records_three_sample_counts(self):
        tl = self.ledger.timeline("pl-push-a")
        v2 = [e for e in tl["entries"] if e["label"] == "v2"][0]
        ex = v2["evidence"]["exercises"][0]
        self.assertEqual(ex["routine_sessions"], {"before": 6, "after": 6})
        self.assertEqual(ex["exercise_sessions"], {"before": 6, "after": 6})
        self.assertEqual(ex["eligible_e1rm_sessions"], {"before": 6, "after": 6})
        self.assertNotIn("sessions", ex)
        control = v2["evidence"]["control"]
        self.assertEqual(control["counts"],
                         {"candidates": 3, "eligible": 3, "descriptive_only": 0, "excluded": 0})
        self.assertEqual(control["descriptive"], [])
        self.assertTrue(all((d["n_before"], d["n_after"]) == (6, 6) for d in control["details"]))
        self.assertEqual([d["delta_pct"] for d in control["details"]], [0.0, 0.0, 0.0])

    def test_other_routines_have_single_snapshot_timeline(self):
        for rid in ("pl-pull-a", "pl-legs-a"):
            tl = self.ledger.timeline(rid)
            self.assertEqual([e["source"] for e in tl["entries"]], ["snapshot"])
            self.assertIsNone(tl["entries"][0]["evidence"])
            self.assertTrue(tl["current_matches_last_session"])
            self.assertGreater(tl["progression_count"], 0)

    def test_events_delete_workout_and_shrink_evidence(self):
        ledger = ledger_from_fixture(self.fx)
        # Delete the Nov 6 Push session (last of the v2 after-window sample)
        deleted = ledger.apply_events("2026-12-27T10:00:00Z", [{"type": "deleted", "id": "push-2026-11-06",
                                                                "deleted_at": "2026-12-27T10:00:00Z"}])
        self.assertEqual(deleted["deleted"], 1)
        self.assertEqual(deleted["added"] + deleted["updated"], 0)
        tl = ledger.timeline("pl-push-a")
        v2 = [e for e in tl["entries"] if e["label"] == "v2"][0]
        # Nov 6 is gone, so the first six after-sessions now run to Nov 9
        self.assertEqual(v2["evidence"]["windows"]["sample_sessions"]["after"], 6)
        self.assertEqual(v2["evidence"]["windows"]["samples"]["after"]["end"], "2026-11-09T09:00:00Z")
        self.assertEqual(v2["evidence"]["adherence"]["sessions_after"], 11)
        self.assertEqual(tl["sessions_total"], 35)

    def test_events_update_then_backfill_restores(self):
        ledger = ledger_from_fixture(self.fx)
        ledger.apply_events("2026-12-27T10:00:00Z", [{"type": "deleted", "id": "push-2026-11-06"}])
        original = [w for w in self.fx["workouts"] if w["id"] == "push-2026-11-06"][0]
        updated = copy.deepcopy(original)
        updated["updated_at"] = "2026-12-27T11:00:00Z"
        ledger.apply_events("2026-12-27T11:00:00Z", [{"type": "updated", "workout": updated}])
        self.assertEqual(ledger.timeline("pl-push-a")["sessions_total"], 36)

    def test_export_roundtrip_hashes(self):
        export = self.ledger.export_routine("pl-push-a")
        self.assertEqual(len(export["snapshots"]), 3)
        for snap in export["snapshots"]:
            self.assertEqual(sha256_hex(snap["canonical_json"]), snap["hash"])
        self.assertEqual(export["timeline"]["entries"][2]["evidence"]["input_hash"],
                         self.ledger.timeline("pl-push-a")["entries"][2]["evidence"]["input_hash"])

    def test_demo_is_deterministic_and_not_mutated_by_rendering(self):
        a = demo_from_fixture(self.fx)
        b = demo_from_fixture(load_fixture())
        self.assertEqual(a["digest"], b["digest"])
        self.assertEqual(content_hash({k: a[k] for k in ("meta", "folders", "routines", "method", "syncs")}),
                         a["digest"])
        html_a = render_demo_html(a)
        self.assertNotIn('"_folders"', canonical_json(a))
        html_b = render_demo_html(b)
        self.assertEqual(sha256_hex(html_a), sha256_hex(html_b))
        self.assertEqual(html_a, html_b)

    def test_committed_demo_matches_generated(self):
        path = os.path.join(REPO, "demo", "program-ledger-demo.html")
        with open(path, "r", encoding="utf-8") as fh:
            committed = fh.read()
        generated = render_demo_html(demo_from_fixture(load_fixture()))
        self.assertEqual(committed, generated, "demo/program-ledger-demo.html is stale; run: python3 -m "
                                               "program_ledger.cli demo")

    def test_fixture_json_is_valid_and_strict(self):
        from program_ledger.canonical import strict_json_loads
        with open(os.path.join(REPO, "fixtures", "sample_12week.json"), "r", encoding="utf-8") as fh:
            data = strict_json_loads(fh.read())
        self.assertEqual(data["meta"]["label"], "Sample data")


class TestSupersetIdReassignment(unittest.TestCase):
    """Snapshot identity keeps the raw superset_id (hash changes), the diff compares
    membership only (empty diff). An ID-only re-issue therefore creates a new snapshot
    with zero changes; this test pins that intended relationship end to end."""

    @staticmethod
    def _routine(superset_id):
        return {
            "id": "r1", "title": "Push A", "folder_id": 1,
            "exercises": [
                {"index": 0, "title": "Bench Press", "exercise_template_id": "BENCH", "rest_seconds": 90,
                 "superset_id": None,
                 "sets": [{"index": 0, "type": "normal", "weight_kg": 80, "reps": 8, "rep_range": None}]},
                {"index": 1, "title": "Overhead Press", "exercise_template_id": "OHP", "rest_seconds": 60,
                 "superset_id": superset_id,
                 "sets": [{"index": 0, "type": "normal", "weight_kg": 45, "reps": 10, "rep_range": None}]},
                {"index": 2, "title": "Cable Fly", "exercise_template_id": "FLY", "rest_seconds": 60,
                 "superset_id": superset_id,
                 "sets": [{"index": 0, "type": "normal", "weight_kg": 20, "reps": 12, "rep_range": None}]},
            ],
        }

    def test_id_only_reassignment_new_snapshot_empty_diff(self):
        from program_ledger.ledger import Ledger
        ledger = Ledger("2026-12-27T12:00:00Z")
        r1 = ledger.sync("2026-10-26T06:00:00Z", [self._routine(0)])
        self.assertEqual(len(r1["new_snapshots"]), 1)
        r2 = ledger.sync("2026-11-02T06:00:00Z", [self._routine(42)])
        self.assertEqual(len(r2["new_snapshots"]), 1)
        self.assertEqual(r2["unchanged_routines"], [])
        # Re-syncing the same ID-only change adds nothing (idempotent).
        r3 = ledger.sync("2026-11-03T06:00:00Z", [self._routine(42)])
        self.assertEqual(r3["new_snapshots"], [])
        self.assertEqual(r3["unchanged_routines"], ["r1"])

        snaps = ledger.routines["r1"]["snapshots"]
        self.assertEqual([s["version"] for s in snaps], [1, 2])
        self.assertNotEqual(snaps[0]["hash"], snaps[1]["hash"])
        self.assertIn('"superset_id":42', snaps[1]["canonical"])
        self.assertIn('"superset_id":0', snaps[0]["canonical"])
        self.assertEqual(sha256_hex(snaps[1]["canonical"]), snaps[1]["hash"])

        tl = ledger.timeline("r1")
        v2 = [e for e in tl["entries"] if e["source"] == "snapshot" and e["version"] == 2][0]
        self.assertEqual(v2["changes"], [])
        self.assertEqual(v2["summary"]["total"], 0)
        self.assertEqual(v2["summary"]["major"], 0)
        # 8.7/10 feedback (medium): an empty diff with a new snapshot hash says so explicitly.
        self.assertEqual(v2["summary"]["headline"], "Snapshot payload changed; no structural diff")
        self.assertTrue(v2["payload_changed_no_structural_diff"])
        # The new snapshot still exists in the timeline and is the current version.
        self.assertTrue(v2["is_current"])
        self.assertEqual(tl["snapshot_count"], 2)
        # The evidence card for a zero-change snapshot scores nothing as improved.
        self.assertEqual(v2["evidence"]["exercises"], [])
        self.assertEqual(v2["evidence"]["overall"]["verdict"], "too_early")
        self.assertEqual(v2["evidence"]["overall"]["headline"],
                         "Snapshot payload changed; no structural diff, so there is nothing to score."
                         " · 0 of 0 affected lifts measurable")
        # Timeline, diff and evidence views all state the meaning of the empty diff.
        from program_ledger.report import (render_diff_panel, render_evidence_panel,
                                           render_timeline_panel)
        routine_view = {"id": "r1", "title": tl["routine_title"], "_folders": {}, "timeline": tl}
        timeline_html = render_timeline_panel(routine_view)
        self.assertIn("Snapshot payload changed; no structural diff", timeline_html)
        self.assertIn("re-issued superset_id", timeline_html)
        diff_html = render_diff_panel(routine_view, v2)
        self.assertIn("Snapshot payload changed; no structural diff", diff_html)
        self.assertIn('class="empty-state empty-diff"', diff_html)
        self.assertNotIn("diff-table", diff_html)
        evidence_html = render_evidence_panel(routine_view, v2)
        self.assertIn("Snapshot payload changed; no structural diff, so there is nothing to score.",
                      evidence_html)

    def test_superset_membership_change_is_reported(self):
        from program_ledger.ledger import Ledger
        ledger = Ledger("2026-12-27T12:00:00Z")
        ledger.sync("2026-10-26T06:00:00Z", [self._routine(0)])
        ledger.sync("2026-11-02T06:00:00Z", [self._routine(None)])
        tl = ledger.timeline("r1")
        v2 = [e for e in tl["entries"] if e["source"] == "snapshot" and e["version"] == 2][0]
        self.assertEqual([c["kind"] for c in v2["changes"]], ["superset_changed", "superset_changed"])


if __name__ == "__main__":
    unittest.main()
