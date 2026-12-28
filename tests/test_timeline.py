"""Timeline merge: snapshot vs reconstructed de-duplication rules."""
import unittest

from program_ledger.ledger import Ledger
from tests.test_reconstruct import W, bench, ohp


def raw_routine(exercises, updated="2026-10-01T00:00:00Z"):
    """exercises: list of (template_id, title, set_count) or (..., superset_id)."""
    out = []
    for i, item in enumerate(exercises):
        tid, title, n = item[0], item[1], item[2]
        sup = item[3] if len(item) > 3 else None
        out.append({
            "index": i, "title": title, "exercise_template_id": tid, "superset_id": sup,
            "rest_seconds": 90, "pinned_notes": [],
            "sets": [{"index": j, "type": "normal", "weight_kg": 50, "reps": 8} for j in range(n)],
        })
    return {"id": "r1", "title": "Push A", "folder_id": 1, "updated_at": updated, "exercises": out}


BASE = raw_routine([("BENCH", "Bench Press", 3), ("OHP", "Overhead Press", 3)])
BENCH4 = raw_routine([("BENCH", "Bench Press", 4), ("OHP", "Overhead Press", 3)], "2026-10-02T00:00:00Z")
BENCH4_FLY = raw_routine([("BENCH", "Bench Press", 4), ("OHP", "Overhead Press", 3),
                          ("FLY", "Cable Fly", 3)], "2026-10-02T00:00:00Z")


def workouts():
    """Days 1-2 base structure; days 3-5 four-set bench structure."""
    ws = [W("w1", 1, [bench(), ohp()]), W("w2", 2, [bench(), ohp()]),
          W("w3", 3, [bench(n=4), ohp()]), W("w4", 4, [bench(n=4), ohp()]), W("w5", 5, [bench(n=4), ohp()])]
    for i, w in enumerate(ws):
        w["routine_id"] = "r1"
    return ws


class TestTimelineDedupe(unittest.TestCase):
    def make(self, syncs):
        ledger = Ledger(as_of="2026-10-20T00:00:00Z")
        ledger.ingest_workouts(workouts())
        for at, routine in syncs:
            ledger.sync(at, [routine])
        return ledger.timeline("r1")

    def test_boundary_covered_by_snapshot_with_same_signature(self):
        tl = self.make([("2026-10-01T06:00:00Z", BASE), ("2026-10-03T06:00:00Z", BENCH4)])
        self.assertEqual([e["label"] for e in tl["entries"]], ["v1", "v2"])
        covered = tl["covered_reconstructed"]
        self.assertTrue(any(c["kind"] == "boundary" and c["by_snapshot"] == 2 for c in covered))
        self.assertTrue(tl["current_matches_last_session"])
        self.assertEqual(tl["transient"], [])

    def test_boundary_kept_when_snapshot_differs(self):
        tl = self.make([("2026-10-01T06:00:00Z", BASE), ("2026-10-03T06:00:00Z", BENCH4_FLY)])
        self.assertEqual([e["label"] for e in tl["entries"]], ["v1", "v2", "Reconstructed"])
        rec = tl["entries"][-1]
        self.assertEqual(rec["at"], "2026-10-03T09:00:00Z")
        self.assertEqual(rec["changes"], ["Bench Press: 3 → 4 sets"])
        self.assertFalse(tl["current_matches_last_session"])
        self.assertEqual([c["by_snapshot"] for c in tl["covered_reconstructed"]], [1])

    def test_boundary_kept_when_snapshot_far_away(self):
        tl = self.make([("2026-10-01T06:00:00Z", BASE), ("2026-10-15T06:00:00Z", BENCH4)])
        labels = [e["label"] for e in tl["entries"]]
        self.assertEqual(labels, ["v1", "Reconstructed", "v2"])
        rec = tl["entries"][1]
        self.assertEqual(rec["confidence"], "high")
        check = [e for e in tl["entries"] if e["label"] == "v2"][0]
        self.assertIsNotNone(check["evidence_overall"])

    def test_initial_reconstructed_shown_when_not_covered(self):
        tl = self.make([("2026-10-15T06:00:00Z", BENCH4)])
        entries = tl["entries"]
        self.assertEqual(entries[0]["label"], "Log start")
        self.assertEqual(entries[0]["at"], "2026-10-01T09:00:00Z")
        self.assertEqual(entries[0]["session_count"], 2)
        self.assertEqual(entries[0]["confidence"], "high")
        self.assertIn("Bench Press", entries[0]["summary"]["headline"])

    def test_no_snapshots_yet_is_all_reconstructed(self):
        ledger = Ledger(as_of="2026-10-20T00:00:00Z")
        ledger.ingest_workouts(workouts())
        tl = ledger.timeline("r1")
        self.assertEqual(tl["snapshot_count"], 0)
        self.assertEqual([e["source"] for e in tl["entries"]], ["reconstructed", "reconstructed"])
        self.assertIsNone(tl["current_matches_last_session"])
        self.assertEqual(tl["entries"][1]["changes"], ["Bench Press: 3 → 4 sets"])

    def test_resync_same_signature_ignores_volatile_fields(self):
        ledger = Ledger(as_of="2026-10-20T00:00:00Z")
        ledger.sync("2026-10-01T06:00:00Z", [BASE])
        same_but_new_timestamp = raw_routine([("BENCH", "Bench Press", 3), ("OHP", "Overhead Press", 3)],
                                             "2026-10-09T00:00:00Z")
        rec = ledger.sync("2026-10-09T06:00:00Z", [same_but_new_timestamp])
        self.assertEqual(rec["new_snapshots"], [])
        self.assertEqual(rec["unchanged_routines"], ["r1"])

    def test_progressions_are_separate_from_versions(self):
        tl = self.make([("2026-10-01T06:00:00Z", BASE), ("2026-10-03T06:00:00Z", BENCH4)])
        self.assertEqual(tl["snapshot_count"], 2)
        self.assertGreaterEqual(tl["progression_count"], 0)
        # progression events come only from sessions with identical structure
        self.assertEqual(len([e for e in tl["entries"] if e["source"] == "reconstructed" and not e.get("is_initial")]), 0)


if __name__ == "__main__":
    unittest.main()
