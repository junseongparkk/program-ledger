"""Reconstruction of structural history from routine-linked workouts."""
import unittest

from program_ledger.canonical import normalize_workout
from program_ledger.reconstruct import (analyze, signature_hash, signature_of, structure_view,
                                        top_working_set)

DAY = "2026-10-%02dT09:00:00Z"


def W(wid, day, exercises, routine_id="r1"):
    """exercises: list of (template_id, title, [(weight, reps[, set_type])...], superset_id)."""
    raw_ex = []
    for i, item in enumerate(exercises):
        tid, title, sets = item[0], item[1], item[2]
        superset = item[3] if len(item) > 3 else None
        raw_sets = []
        for j, s in enumerate(sets):
            st = s[2] if len(s) > 2 else "normal"
            raw_sets.append({"index": j, "type": st, "weight_kg": s[0], "reps": s[1], "rpe": None})
        raw_ex.append({"index": i, "title": title, "exercise_template_id": tid, "superset_id": superset,
                       "sets": raw_sets})
    return normalize_workout({
        "id": wid, "title": "W", "routine_id": routine_id,
        "start_time": DAY % day, "end_time": (DAY % day).replace("T09:00", "T09:50"),
        "exercises": raw_ex,
    })


def bench(weight=80, reps=5, n=3, set_type="normal"):
    return ("BENCH", "Bench Press", [(weight, reps, set_type)] * n)


def ohp(weight=45, reps=8, n=3):
    return ("OHP", "Overhead Press", [(weight, reps)] * n)


class TestSignatures(unittest.TestCase):
    def test_signature_ignores_weight_and_reps(self):
        a = W("w1", 1, [bench(80, 5), ohp()])
        b = W("w2", 3, [bench(95, 8), ohp(50, 10)])
        self.assertEqual(signature_of(a), signature_of(b))
        self.assertEqual(signature_hash(signature_of(a)), signature_hash(signature_of(b)))

    def test_signature_changes_with_set_count_type_superset_and_exercise(self):
        base = W("w1", 1, [bench(), ohp()])
        more_sets = W("w2", 2, [bench(n=4), ohp()])
        type_change = W("w3", 3, [bench(set_type="failure", n=3), ohp()])
        superset = W("w4", 4, [bench()[:3] + (0,), ohp()[:3] + (0,)])
        added = W("w5", 5, [bench(), ohp(), ("FLY", "Cable Fly", [(20, 12)] * 3)])
        reordered = W("w6", 6, [ohp(), bench()])
        sigs = {signature_of(x) for x in (base, more_sets, type_change, superset, added, reordered)}
        self.assertEqual(len(sigs), 6)

    def test_structure_view_lists_titles_and_set_counts(self):
        view = structure_view(W("w1", 1, [bench(n=4), ohp()]))
        self.assertEqual([v["title"] for v in view], ["Bench Press", "Overhead Press"])
        self.assertEqual([v["sets"] for v in view], [4, 3])


class TestAnalyze(unittest.TestCase):
    def test_stable_structure_is_one_version_even_when_loads_rise(self):
        ws = [W("w1", 1, [bench(75, 5)]), W("w2", 3, [bench(77.5, 5)]), W("w3", 5, [bench(80, 6)])]
        r = analyze("r1", ws)
        self.assertEqual(len(r["versions"]), 1)
        self.assertTrue(r["versions"][0]["is_initial"])
        self.assertEqual(r["versions"][0]["session_count"], 3)
        self.assertEqual(r["versions"][0]["confidence"], "high")
        self.assertEqual(len(r["progressions"]), 2)

    def test_progression_distinguished_from_program_change(self):
        ws = [W("w1", 1, [bench(75, 5)]), W("w2", 3, [bench(80, 5)])]
        r = analyze("r1", ws)
        self.assertEqual(len(r["versions"]), 1)
        (p,) = r["progressions"]
        self.assertEqual(p["template_id"], "BENCH")
        self.assertEqual(p["from"]["weight_kg"], 75)
        self.assertEqual(p["to"]["weight_kg"], 80)
        self.assertEqual(p["e1rm_delta_pct"], 6.6)
        self.assertIn("75 kg × 5 → 80 kg × 5", p["label"])

    def test_reps_progression_at_same_weight(self):
        r = analyze("r1", [W("w1", 1, [bench(80, 5)]), W("w2", 3, [bench(80, 6)])])
        self.assertEqual(len(r["progressions"]), 1)
        self.assertEqual(r["progressions"][0]["e1rm_delta_pct"], 2.9)

    def test_no_progression_events_for_drop_or_warmup_or_high_reps(self):
        ws = [W("w1", 1, [("BENCH", "Bench", [(100, 5), (140, 3, "dropset"), (120, 5, "warmup")])]),
              W("w2", 3, [("BENCH", "Bench", [(100, 5), (150, 3, "dropset"), (130, 5, "warmup")])])]
        r = analyze("r1", ws)
        self.assertEqual(r["progressions"], [])

    def test_structural_boundary_confirmed_after_two_sessions(self):
        ws = [W("w1", 1, [bench(), ohp()]), W("w2", 3, [bench(), ohp()]),
              W("w3", 5, [bench(n=4), ohp()]), W("w4", 7, [bench(n=4), ohp()])]
        r = analyze("r1", ws)
        self.assertEqual(len(r["versions"]), 2)
        v = r["versions"][1]
        self.assertFalse(v["is_initial"])
        self.assertEqual(v["at"], "2026-10-05T09:00:00Z")
        self.assertEqual(v["confidence"], "high")
        self.assertEqual(v["session_count"], 2)
        self.assertEqual(v["changes"], ["Bench Press: 3 → 4 sets"])

    def test_single_session_anomaly_is_not_a_version(self):
        ws = [W("w1", 1, [bench(), ohp()]), W("w2", 3, [bench(), ohp()]),
              W("w3", 5, [bench(n=4), ohp()]),
              W("w4", 7, [bench(), ohp()]), W("w5", 9, [bench(), ohp()])]
        r = analyze("r1", ws)
        self.assertEqual(len(r["versions"]), 1)
        self.assertEqual(len(r["transient"]), 1)
        self.assertEqual(r["transient"][0]["workout_id"], "w3")

    def test_last_single_session_change_is_shown_as_possible(self):
        ws = [W("w1", 1, [bench(), ohp()]), W("w2", 3, [bench(), ohp()]),
              W("w3", 5, [bench(), ohp(), ("FLY", "Cable Fly", [(20, 12)] * 3)])]
        r = analyze("r1", ws)
        self.assertEqual(len(r["versions"]), 2)
        self.assertEqual(r["versions"][1]["confidence"], "possible")
        self.assertIn("Cable Fly: added (3 sets)", r["versions"][1]["changes"])
        self.assertEqual(r["versions"][1]["at"], "2026-10-05T09:00:00Z")

    def test_removed_exercise_and_set_types_and_superset_changes(self):
        ws = [W("w1", 1, [bench(), ohp(), ("FLY", "Cable Fly", [(20, 12)] * 3)]),
              W("w2", 3, [bench(), ohp(), ("FLY", "Cable Fly", [(20, 12)] * 3)]),
              W("w3", 5, [bench(set_type="failure"), ohp()[:3] + (0,), ("FLY", "Cable Fly", [(20, 12)] * 3)[:3] + (0,)]),
              W("w4", 7, [bench(set_type="failure"), ohp()[:3] + (0,), ("FLY", "Cable Fly", [(20, 12)] * 3)[:3] + (0,)])]
        r = analyze("r1", ws)
        changes = r["versions"][1]["changes"]
        self.assertTrue(any("set types normal → failure" in c for c in changes))
        self.assertTrue(any("superset none → Overhead Press + Cable Fly" in c for c in changes))

        ws2 = [W("w1", 1, [bench(), ohp()]), W("w2", 3, [bench(), ohp()]),
               W("w3", 5, [bench()]), W("w4", 7, [bench()])]
        r2 = analyze("r1", ws2)
        self.assertIn("Overhead Press: removed (was 3 sets)", r2["versions"][1]["changes"])

    def test_order_change_detected(self):
        ws = [W("w1", 1, [bench(), ohp()]), W("w2", 3, [bench(), ohp()]),
              W("w3", 5, [ohp(), bench()]), W("w4", 7, [ohp(), bench()])]
        r = analyze("r1", ws)
        self.assertTrue(any(c["kind"] == "exercise_reordered" for c in r["versions"][1]["change_items"]))

    def test_other_routines_and_deleted_workouts_are_excluded(self):
        ws = [W("w1", 1, [bench()]), W("w2", 3, [bench()], routine_id="other"),
              W("w3", 5, [bench(n=4)], routine_id="other"),
              W("w4", 7, [ohp()])]
        ws[3]["deleted_at"] = "2026-10-08T00:00:00Z"
        r = analyze("r1", ws)
        self.assertEqual(r["sessions_total"], 1)
        self.assertEqual(len(r["versions"]), 1)

    def test_input_order_does_not_matter(self):
        ws = [W("w1", 1, [bench()]), W("w2", 3, [bench(n=4)]), W("w3", 5, [bench(n=4)])]
        a = analyze("r1", ws)
        b = analyze("r1", list(reversed(ws)))
        self.assertEqual([v["signature"] for v in a["versions"]], [v["signature"] for v in b["versions"]])
        self.assertEqual([v["at"] for v in a["versions"]], [v["at"] for v in b["versions"]])

    def test_progression_matches_repeated_template_by_occurrence(self):
        # Two Bench Press entries: only the second one gets heavier. The first
        # occurrence's load must not be compared with the second occurrence.
        ws = [W("w1", 1, [bench(80, 5), bench(60, 5)]),
              W("w2", 3, [bench(80, 5), bench(70, 5)])]
        r = analyze("r1", ws)
        self.assertEqual(len(r["progressions"]), 1)
        p = r["progressions"][0]
        self.assertEqual((p["template_id"], p["occurrence"]), ("BENCH", 1))
        self.assertEqual(p["from"]["weight_kg"], 60)
        self.assertEqual(p["to"]["weight_kg"], 70)
        self.assertEqual(p["title"], "Bench Press (occurrence 2)")
        self.assertIn("Bench Press (occurrence 2): 60 kg × 5 → 70 kg × 5", p["label"])

    def test_empty_history(self):
        r = analyze("r1", [])
        self.assertEqual(r["versions"], [])
        self.assertIsNone(r["last_session_at"])
        self.assertIsNone(r["last_signature"])


class TestTopWorkingSet(unittest.TestCase):
    def test_epley_known_answers(self):
        self.assertEqual(top_working_set({"sets": [{"type": "normal", "weight_kg": 100, "reps": 5}]}),
                         {"weight_kg": 100, "reps": 5, "e1rm": 116.7})
        self.assertEqual(top_working_set({"sets": [{"type": "normal", "weight_kg": 80, "reps": 10}]}),
                         {"weight_kg": 80, "reps": 10, "e1rm": 106.7})

    def test_best_set_chosen_and_ineligible_sets_skipped(self):
        ex = {"sets": [
            {"type": "warmup", "weight_kg": 200, "reps": 5},
            {"type": "dropset", "weight_kg": 200, "reps": 5},
            {"type": "normal", "weight_kg": 80, "reps": 10},
            {"type": "failure", "weight_kg": 90, "reps": 8},
            {"type": "normal", "weight_kg": 60, "reps": 15},
            {"type": "normal", "weight_kg": None, "reps": 8},
        ]}
        self.assertEqual(top_working_set(ex), {"weight_kg": 90, "reps": 8, "e1rm": 114.0})
        self.assertIsNone(top_working_set({"sets": [{"type": "normal", "weight_kg": None, "reps": 5}]}))


if __name__ == "__main__":
    unittest.main()
