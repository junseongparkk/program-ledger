"""Deterministic routine diff engine."""
import copy
import unittest

from program_ledger.canonical import canonical_json, content_hash, normalize_routine
from program_ledger.diff import (affected_exercises, diff_raw, diff_routines, summarize)


def rset(weight=80, reps=None, rep_range=None, set_type="normal"):
    return {"type": set_type, "weight_kg": weight, "reps": reps, "rep_range": rep_range}


def ex(tid, title, sets, rest=90, superset=None, notes=None):
    return {"title": title, "exercise_template_id": tid, "rest_seconds": rest, "superset_id": superset,
            "pinned_notes": [{"id": "n", "content": n} for n in (notes or [])], "sets": sets}


def routine(exercises, title="Push A", folder_id=1):
    return {"id": "r1", "title": title, "folder_id": folder_id, "exercises": exercises}


RR = {"start": 8, "end": 12}


def base():
    return routine([
        ex("BENCH", "Bench Press (Barbell)", [rset(80, None, RR) for _ in range(3)], rest=120,
           notes=["Elbows tucked"]),
        ex("OHP", "Overhead Press (Barbell)", [rset(45, 8) for _ in range(3)], rest=90),
        ex("FLY", "Cable Fly (Cable)", [rset(20, 12) for _ in range(3)], rest=60),
    ])


def kinds(changes):
    return [c["kind"] for c in changes]


class TestDiffBasics(unittest.TestCase):
    def test_identical_is_empty(self):
        self.assertEqual(diff_raw(base(), base()), [])

    def test_volatile_only_changes_are_empty(self):
        nxt = base()
        nxt["updated_at"] = "2026-12-31T00:00:00Z"
        nxt["exercises"][0]["pinned_notes"] = [{"id": "different-id", "content": "Elbows tucked",
                                                "created_at": "2026-12-31T00:00:00Z"}]
        self.assertEqual(diff_raw(base(), nxt), [])

    def test_deterministic_ids_and_order(self):
        nxt = base()
        nxt["exercises"][0]["sets"] = [rset(82.5, None, {"start": 5, "end": 8})] * 4
        nxt["exercises"][0]["rest_seconds"] = 90
        a = diff_raw(base(), nxt)
        b = diff_raw(base(), nxt)
        self.assertEqual(canonical_json(a), canonical_json(b))
        self.assertEqual(len({c["id"] for c in a}), len(a))
        for c in a:
            self.assertRegex(c["id"], r"^[0-9a-f]{12}$")

    def test_change_object_shape(self):
        nxt = base()
        nxt["exercises"][1]["rest_seconds"] = 75
        (c,) = diff_raw(base(), nxt)
        for key in ("id", "kind", "path", "before", "after", "label", "short", "significance",
                    "exercise_template_id", "exercise_title"):
            self.assertIn(key, c)
        self.assertEqual(c["kind"], "rest_changed")
        self.assertEqual(c["significance"], "minor")
        self.assertEqual(c["path"], "exercises[1].rest_seconds")
        self.assertEqual((c["before"], c["after"]), (90, 75))


class TestExerciseAlignment(unittest.TestCase):
    def test_exercise_added(self):
        nxt = base()
        nxt["exercises"].insert(1, ex("INC", "Incline Press", [rset(30, None, RR)] * 3))
        changes = diff_raw(base(), nxt)
        self.assertEqual(kinds(changes), ["exercise_added"])
        c = changes[0]
        self.assertEqual(c["exercise_title"], "Incline Press")
        self.assertEqual(c["significance"], "major")
        self.assertEqual(c["after"], {"exercise_template_id": "INC", "sets": 3})
        self.assertIn("added (3 sets)", c["label"])

    def test_exercise_removed(self):
        nxt = base()
        del nxt["exercises"][2]
        changes = diff_raw(base(), nxt)
        self.assertEqual(kinds(changes), ["exercise_removed"])
        self.assertIsNone(changes[0]["after"])
        self.assertEqual(changes[0]["before"]["sets"], 3)

    def test_reorder_reports_minimal_moved_set(self):
        nxt = base()
        nxt["exercises"] = [nxt["exercises"][1], nxt["exercises"][0], nxt["exercises"][2]]
        changes = diff_raw(base(), nxt)
        self.assertEqual(kinds(changes), ["exercise_reordered"])
        self.assertEqual(changes[0]["significance"], "major")

    def test_move_last_to_front_is_one_move(self):
        nxt = base()
        nxt["exercises"] = [nxt["exercises"][2], nxt["exercises"][0], nxt["exercises"][1]]
        changes = diff_raw(base(), nxt)
        self.assertEqual(kinds(changes), ["exercise_reordered"])
        self.assertEqual(changes[0]["before"], 2)
        self.assertEqual(changes[0]["after"], 0)

    def test_duplicate_template_occurrence_alignment(self):
        prev = routine([ex("BENCH", "Bench 1", [rset(80, 8)]),
                        ex("BENCH", "Bench 2", [rset(70, 8)]),
                        ex("OHP", "OHP", [rset(45, 8)])])
        nxt = routine([ex("BENCH", "Bench 1", [rset(80, 8)]),
                       ex("OHP", "OHP", [rset(45, 8)])])
        changes = diff_raw(prev, nxt)
        self.assertEqual(kinds(changes), ["exercise_removed"])
        # the second Bench is aligned as the removed occurrence
        self.assertEqual(changes[0]["before"]["exercise_template_id"], "BENCH")

    def test_add_and_remove_together(self):
        nxt = base()
        nxt["exercises"] = [nxt["exercises"][0], ex("INC", "Incline Press", [rset(30, 8)]), nxt["exercises"][2]]
        changes = diff_raw(base(), nxt)
        self.assertEqual(sorted(kinds(changes)), ["exercise_added", "exercise_removed"])


class TestSetChanges(unittest.TestCase):
    def test_sets_added_with_detail(self):
        nxt = base()
        nxt["exercises"][0]["sets"] = [rset(80, None, RR)] * 4
        (c,) = diff_raw(base(), nxt)
        self.assertEqual(c["kind"], "sets_added")
        self.assertEqual((c["before"], c["after"]), (3, 4))
        self.assertIn("3 → 4 sets (+1)", c["label"])
        self.assertIn("80 kg", c["detail"])

    def test_sets_removed(self):
        nxt = base()
        nxt["exercises"][1]["sets"] = [rset(45, 8)] * 2
        (c,) = diff_raw(base(), nxt)
        self.assertEqual(c["kind"], "sets_removed")
        self.assertIn("−1", c["label"])

    def test_uniform_target_change_merged_across_sets(self):
        nxt = base()
        nxt["exercises"][0]["sets"] = [rset(82.5, None, RR)] * 3
        (c,) = diff_raw(base(), nxt)
        self.assertEqual(c["kind"], "weight_target_changed")
        self.assertEqual((c["before"], c["after"]), (80, 82.5))
        self.assertEqual(c["path"], "exercises[0].sets[0..2].weight_kg")
        self.assertIn("(sets 1–3)", c["label"])

    def test_single_set_change_not_merged(self):
        nxt = base()
        nxt["exercises"][0]["sets"][1] = rset(85, None, RR)
        (c,) = diff_raw(base(), nxt)
        self.assertEqual(c["kind"], "weight_target_changed")
        self.assertEqual(c["path"], "exercises[0].sets[1].weight_kg")
        self.assertIn("set 2", c["label"])
        self.assertEqual(c["before"], 80)

    def test_reps_target_changed(self):
        nxt = base()
        for s in nxt["exercises"][1]["sets"]:
            s["reps"] = 10
        (c,) = diff_raw(base(), nxt)
        self.assertEqual(c["kind"], "reps_target_changed")
        self.assertIn("8 → 10", c["short"])

    def test_rep_range_changed(self):
        nxt = base()
        for s in nxt["exercises"][0]["sets"]:
            s["rep_range"] = {"start": 5, "end": 8}
        (c,) = diff_raw(base(), nxt)
        self.assertEqual(c["kind"], "rep_range_changed")
        self.assertEqual(c["before"], {"start": 8, "end": 12})
        self.assertEqual(c["after"], {"start": 5, "end": 8})
        self.assertIn("8–12 → 5–8", c["label"])

    def test_rep_range_to_reps_target_transition(self):
        nxt = base()
        for s in nxt["exercises"][0]["sets"]:
            s["rep_range"] = None
            s["reps"] = 6
        changes = diff_raw(base(), nxt)
        self.assertEqual(sorted(kinds(changes)), ["rep_range_changed", "reps_target_changed"])

    def test_set_type_changed(self):
        nxt = base()
        nxt["exercises"][1]["sets"][2]["type"] = "failure"
        (c,) = diff_raw(base(), nxt)
        self.assertEqual(c["kind"], "set_type_changed")
        self.assertEqual(c["significance"], "minor")
        self.assertEqual(c["path"], "exercises[1].sets[2].type")

    def test_duration_distance_custom_metric(self):
        prev = routine([ex("RUN", "Run", [{"type": "normal", "distance_meters": 1000, "duration_seconds": 300,
                                            "custom_metric": 10, "weight_kg": None, "reps": None}])])
        nxt = copy.deepcopy(prev)
        nxt["exercises"][0]["sets"][0].update({"distance_meters": 1200, "duration_seconds": 330, "custom_metric": 12})
        changes = diff_raw(prev, nxt)
        self.assertEqual(sorted(kinds(changes)),
                         ["custom_metric_changed", "distance_target_changed", "duration_target_changed"])
        for c in changes:
            self.assertEqual(c["significance"], "major")

    def test_warmup_and_working_set_mix(self):
        nxt = base()
        nxt["exercises"][1]["sets"] = [rset(45, 8)] * 3 + [rset(20, 10, None, "warmup")]
        changes = diff_raw(base(), nxt)
        self.assertEqual(kinds(changes), ["sets_added"])
        self.assertIn("warm-up", changes[0]["detail"])


class TestSupersetNotesRoutineLevel(unittest.TestCase):
    def test_superset_formed_and_reported_for_each_member(self):
        nxt = base()
        nxt["exercises"][1]["superset_id"] = 0
        nxt["exercises"][2]["superset_id"] = 0
        changes = diff_raw(base(), nxt)
        self.assertEqual(kinds(changes), ["superset_changed", "superset_changed"])
        self.assertIn("superset formed with Cable Fly (Cable)", changes[0]["label"])
        self.assertEqual(changes[0]["after"], ["Cable Fly (Cable)", "Overhead Press (Barbell)"])

    def test_superset_id_renumber_without_membership_change_is_empty(self):
        prev = base()
        prev["exercises"][1]["superset_id"] = 0
        prev["exercises"][2]["superset_id"] = 0
        nxt = copy.deepcopy(prev)
        nxt["exercises"][1]["superset_id"] = 7
        nxt["exercises"][2]["superset_id"] = 7
        self.assertEqual(diff_raw(prev, nxt), [])

    def test_lonely_superset_id_is_treated_as_none(self):
        prev = base()
        nxt = base()
        nxt["exercises"][1]["superset_id"] = 3  # only one member -> not a superset
        self.assertEqual(diff_raw(prev, nxt), [])

    def test_superset_partner_swap(self):
        prev = routine([ex("A", "A", [rset(10, 5)], superset=0), ex("B", "B", [rset(10, 5)], superset=0),
                        ex("C", "C", [rset(10, 5)])])
        nxt = copy.deepcopy(prev)
        nxt["exercises"][1]["superset_id"] = None
        nxt["exercises"][2]["superset_id"] = 0
        changes = diff_raw(prev, nxt)
        self.assertEqual(kinds(changes), ["superset_changed"] * 3)

    def test_note_added_changed_removed(self):
        nxt = base()
        nxt["exercises"][0]["pinned_notes"] = [{"id": "a", "content": "Elbows tucked"},
                                               {"id": "b", "content": "Pause on the chest"}]
        (c,) = diff_raw(base(), nxt)
        self.assertEqual(c["kind"], "note_added")
        self.assertEqual(c["significance"], "minor")

        nxt2 = base()
        nxt2["exercises"][0]["pinned_notes"] = [{"id": "a", "content": "Elbows in"}]
        (c2,) = diff_raw(base(), nxt2)
        self.assertEqual(c2["kind"], "note_changed")
        self.assertEqual(c2["before"], "Elbows tucked")

        nxt3 = base()
        nxt3["exercises"][0]["pinned_notes"] = []
        (c3,) = diff_raw(base(), nxt3)
        self.assertEqual(c3["kind"], "note_removed")

    def test_routine_renamed_and_folder_moved(self):
        nxt = base()
        nxt["title"] = "Push A · Block 2"
        nxt["folder_id"] = 2
        changes = diff_raw(base(), nxt, folder_titles={1: "Upper Body", 2: "Hypertrophy Block"})
        self.assertEqual(kinds(changes), ["routine_renamed", "folder_moved"])
        self.assertIn('"Upper Body" → "Hypertrophy Block"', changes[1]["label"])
        self.assertTrue(all(c["significance"] == "minor" for c in changes))

    def test_folder_to_none(self):
        nxt = base()
        nxt["folder_id"] = None
        (c,) = diff_raw(base(), nxt)
        self.assertEqual(c["kind"], "folder_moved")
        self.assertIn("No folder", c["label"])

    def test_exercise_title_change_is_minor(self):
        nxt = base()
        nxt["exercises"][1]["title"] = "Overhead Press (Standing)"
        (c,) = diff_raw(base(), nxt)
        self.assertEqual(c["kind"], "exercise_title_changed")
        self.assertEqual(c["significance"], "minor")


class TestSummaryAndAffected(unittest.TestCase):
    def test_summary_counts_and_grouped_headline(self):
        nxt = base()
        nxt["exercises"][0]["sets"] = [rset(82.5, None, {"start": 5, "end": 8})] * 4
        nxt["exercises"][0]["rest_seconds"] = 90
        nxt["exercises"][0]["pinned_notes"].append({"id": "n2", "content": "Pause on the chest"})
        changes = diff_raw(base(), nxt)
        s = summarize(changes)
        self.assertEqual(s["total"], 5)
        self.assertEqual(s["major"], 3)
        self.assertEqual(s["minor"], 2)
        self.assertTrue(s["headline"].startswith("Bench Press (Barbell): 3 → 4 sets (+1), weight target 80 kg → 82.5 kg"))
        self.assertEqual(len(s["sections"]), 1)

    def test_summary_empty(self):
        s = summarize([])
        self.assertEqual(s["total"], 0)
        self.assertIn("No changes", s["headline"])

    def test_affected_excludes_removed_and_structural_edits(self):
        nxt = base()
        nxt["title"] = "Push B"
        nxt["exercises"][0]["pinned_notes"] = []
        nxt["exercises"][0]["rest_seconds"] = 90
        nxt["exercises"] = [nxt["exercises"][1], ex("INC", "Incline Press", [rset(30, 8)]), nxt["exercises"][2]]
        # FLY stays, OHP moves up, Bench removed
        changes = diff_raw(base(), nxt)
        aff = affected_exercises(changes)
        self.assertEqual([a["template_id"] for a in aff["affected"]], ["INC"])
        self.assertEqual({x["template_id"] for x in aff["removed"]}, {"BENCH"})
        self.assertTrue(any(x["template_id"] == "BENCH" for x in aff["excluded"]))

    def test_removed_exercise_never_affected(self):
        nxt = base()
        del nxt["exercises"][0]  # Bench removed while its rest changed is irrelevant
        aff = affected_exercises(diff_raw(base(), nxt))
        self.assertEqual(aff["affected"], [])
        self.assertEqual([x["template_id"] for x in aff["removed"]], ["BENCH"])

    def test_rest_change_marks_affected(self):
        nxt = base()
        nxt["exercises"][2]["rest_seconds"] = 45
        aff = affected_exercises(diff_raw(base(), nxt))
        self.assertEqual([a["template_id"] for a in aff["affected"]], ["FLY"])
        self.assertEqual(aff["affected"][0]["kinds"], ["rest_changed"])

    def test_diff_requires_canonical_routines(self):
        with self.assertRaises(TypeError):
            diff_routines({"type": "workout"}, {"type": "workout"})

    def test_canonical_inputs_unchanged_by_diff(self):
        prev = normalize_routine(base())
        nxt = normalize_routine(base())
        before = content_hash(prev), content_hash(nxt)
        diff_routines(prev, nxt)
        self.assertEqual((content_hash(prev), content_hash(nxt)), before)


class TestOccurrenceKey(unittest.TestCase):
    """8.7/10 feedback (high): repeated templates keep their occurrence ordinal through affected_exercises."""

    @staticmethod
    def two_bench(w1, w2):
        return routine([
            ex("BENCH", "Bench Press (Barbell)", [rset(w1, 8)]),
            ex("BENCH", "Bench Press (Barbell)", [rset(w2, 8)]),
        ])

    def test_second_occurrence_change_carries_occurrence_ordinal(self):
        changes = diff_raw(self.two_bench(80, 60), self.two_bench(80, 70))
        self.assertEqual(len(changes), 1)
        c = changes[0]
        self.assertEqual(c["kind"], "weight_target_changed")
        self.assertEqual(c["exercise_template_id"], "BENCH")
        self.assertEqual(c["exercise_occurrence"], 1)
        self.assertEqual(c["path"], "exercises[1].sets[0].weight_kg")
        self.assertEqual((c["before"], c["after"]), (60, 70))
        self.assertEqual(c["exercise_title"], "Bench Press (Barbell)")
        self.assertIn("(occurrence 2)", c["label"])
        self.assertEqual(c["short"], "set 1: weight target 60 kg → 70 kg")
        aff = affected_exercises(changes)
        self.assertEqual(aff["affected"],
                         [{"template_id": "BENCH", "occurrence": 1,
                           "title": "Bench Press (Barbell)", "kinds": ["weight_target_changed"]}])

    def test_both_occurrences_changed_stay_separate_affected_entries(self):
        changes = diff_raw(self.two_bench(80, 60), self.two_bench(82.5, 70))
        self.assertEqual([(c["exercise_template_id"], c["exercise_occurrence"], c["before"], c["after"])
                          for c in changes],
                         [("BENCH", 0, 80, 82.5), ("BENCH", 1, 60, 70)])
        self.assertNotIn("(occurrence", changes[0]["label"])
        self.assertIn("(occurrence 2)", changes[1]["label"])
        aff = affected_exercises(changes)
        self.assertEqual([(a["template_id"], a["occurrence"], a["kinds"]) for a in aff["affected"]],
                         [("BENCH", 0, ["weight_target_changed"]),
                          ("BENCH", 1, ["weight_target_changed"])])
        s = summarize(changes)
        self.assertEqual([sec["title"] for sec in s["sections"]],
                         ["Bench Press (Barbell)", "Bench Press (Barbell) (occurrence 2)"])

    def test_removed_occurrence_does_not_exclude_the_other_occurrence(self):
        prev = self.two_bench(80, 60)
        nxt = routine([ex("BENCH", "Bench Press (Barbell)", [rset(85, 8)])])
        changes = diff_raw(prev, nxt)
        self.assertEqual(sorted(c["kind"] for c in changes), ["exercise_removed", "weight_target_changed"])
        removed = [c for c in changes if c["kind"] == "exercise_removed"][0]
        self.assertEqual(removed["exercise_occurrence"], 1)
        aff = affected_exercises(changes)
        self.assertEqual([(a["template_id"], a["occurrence"]) for a in aff["affected"]], [("BENCH", 0)])
        self.assertEqual([(x["template_id"], x["occurrence"]) for x in aff["excluded"]], [("BENCH", 1)])
        self.assertEqual([(x["template_id"], x["occurrence"]) for x in aff["removed"]], [("BENCH", 1)])

    def test_routine_level_change_has_no_occurrence(self):
        nxt = base()
        nxt["title"] = "Push B"
        (c,) = diff_raw(base(), nxt)
        self.assertIsNone(c["exercise_occurrence"])


if __name__ == "__main__":
    unittest.main()
