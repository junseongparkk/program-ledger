"""Field-for-field alignment with the Hevy Public API OpenAPI spec (0.0.1).

The field lists below are copied from ``hevy_openapi.json`` (components/schemas:
Routine, Exercise, Set, ExerciseNote, RoutineFolder, Workout, WorkoutMedia,
ExerciseTemplate, UserInfo). Fixture payloads must use only these fields, and
the canonical forms must carry every field the spec defines.
"""
import copy
import json
import os
import unittest

from program_ledger.canonical import (normalize_folder, normalize_routine, normalize_template,
                                      normalize_workout)
from program_ledger.cli import load_fixture

SPEC_VERSION = "0.0.1"

ROUTINE_FIELDS = {"id", "title", "folder_id", "updated_at", "created_at", "exercises"}
ROUTINE_EX_FIELDS = {"index", "title", "rest_seconds", "notes", "pinned_notes", "exercise_template_id",
                     "superset_id", "sets"}
ROUTINE_SET_FIELDS = {"index", "type", "weight_kg", "reps", "rep_range", "distance_meters",
                      "duration_seconds", "custom_metric"}
REP_RANGE_FIELDS = {"start", "end"}
NOTE_FIELDS = {"id", "content", "created_at"}
FOLDER_FIELDS = {"id", "index", "title", "updated_at", "created_at"}
WORKOUT_FIELDS = {"id", "title", "routine_id", "description", "start_time", "end_time", "updated_at",
                  "created_at", "media", "exercises"}
WORKOUT_EX_FIELDS = {"index", "title", "notes", "pinned_notes", "exercise_template_id", "superset_id", "sets"}
WORKOUT_SET_FIELDS = {"index", "type", "weight_kg", "reps", "distance_meters", "duration_seconds", "rpe",
                      "custom_metric"}
MEDIA_FIELDS = {"type", "url", "thumbnail_url"}
TEMPLATE_FIELDS = {"id", "title", "type", "primary_muscle_group", "secondary_muscle_groups", "equipment",
                   "is_custom", "thumbnail_url"}
USER_INFO_FIELDS = {"id", "username", "name", "url", "weight_unit", "distance_unit", "is_pro"}
SET_TYPES = {"normal", "warmup", "dropset", "failure"}
EXERCISE_TYPES = {"weight_reps", "reps_only", "bodyweight_reps", "bodyweight_assisted_reps", "duration",
                  "weight_duration", "distance_duration", "short_distance_weight"}
EQUIPMENT = {"none", "barbell", "dumbbell", "kettlebell", "machine", "plate", "resistance_band",
             "suspension", "other"}
MUSCLE_GROUPS = {"abdominals", "shoulders", "biceps", "triceps", "forearms", "quadriceps", "hamstrings",
                 "calves", "glutes", "abductors", "adductors", "lats", "upper_back", "traps", "lower_back",
                 "chest", "cardio", "neck", "full_body", "other"}


class TestFixtureMatchesSpec(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = load_fixture()
        cls.routines = [r for s in cls.fx["syncs"] for r in s["routines"]]

    def test_routine_fields(self):
        for r in self.routines:
            self.assertLessEqual(set(r), ROUTINE_FIELDS)
            for ex in r["exercises"]:
                self.assertLessEqual(set(ex), ROUTINE_EX_FIELDS, ex.get("title"))
                for note in ex["pinned_notes"]:
                    self.assertLessEqual(set(note), NOTE_FIELDS)
                for s in ex["sets"]:
                    self.assertLessEqual(set(s), ROUTINE_SET_FIELDS)
                    self.assertIn(s["type"], SET_TYPES)
                    if s["rep_range"] is not None:
                        self.assertLessEqual(set(s["rep_range"]), REP_RANGE_FIELDS)

    def test_workout_fields(self):
        for w in self.fx["workouts"]:
            self.assertLessEqual(set(w), WORKOUT_FIELDS)
            for m in w.get("media") or []:
                self.assertLessEqual(set(m), MEDIA_FIELDS)
            for ex in w["exercises"]:
                self.assertLessEqual(set(ex), WORKOUT_EX_FIELDS)
                for s in ex["sets"]:
                    self.assertLessEqual(set(s), WORKOUT_SET_FIELDS)
                    self.assertIn(s["type"], SET_TYPES)

    def test_folder_template_profile_fields(self):
        for f in self.fx["folders"]:
            self.assertLessEqual(set(f), FOLDER_FIELDS)
        for t in self.fx["templates"]:
            self.assertLessEqual(set(t), TEMPLATE_FIELDS)
            self.assertIn(t["type"], EXERCISE_TYPES)
            self.assertIn(t["equipment"], EQUIPMENT)
            self.assertIn(t["primary_muscle_group"], MUSCLE_GROUPS)
            self.assertLessEqual(set(t["secondary_muscle_groups"]), MUSCLE_GROUPS)
        self.assertLessEqual(set(self.fx["profile"]), USER_INFO_FIELDS)

    def test_every_workout_exercise_has_a_template(self):
        ids = {t["id"] for t in self.fx["templates"]}
        for w in self.fx["workouts"]:
            for ex in w["exercises"]:
                self.assertIn(ex["exercise_template_id"], ids)
        for r in self.routines:
            for ex in r["exercises"]:
                self.assertIn(ex["exercise_template_id"], ids)

    def test_fixture_syncs_reuse_identical_versions_until_a_change(self):
        # Pull A and Legs A appear identical in every sync (idempotent), Push A changes twice
        per = {}
        for s in self.fx["syncs"]:
            for r in s["routines"]:
                per.setdefault(r["id"], []).append(json.dumps(r, sort_keys=True))
        self.assertEqual(len(set(per["pl-pull-a"])), 1)
        self.assertEqual(len(set(per["pl-legs-a"])), 1)
        self.assertEqual(len(set(per["pl-push-a"])), 3)


class TestCanonicalCarriesSpecFields(unittest.TestCase):
    def test_normalized_routine_shape(self):
        r = normalize_routine(load_fixture()["syncs"][0]["routines"][0])
        self.assertEqual(set(r), {"v", "type", "id", "title", "folder_id", "exercises"})
        ex = r["exercises"][0]
        self.assertEqual(set(ex), {"index", "title", "exercise_template_id", "superset_id", "rest_seconds",
                                   "pinned_notes", "sets"})
        self.assertEqual(set(ex["sets"][0]), ROUTINE_SET_FIELDS | {"index"})
        # every spec set field is present, even when null
        self.assertEqual(set(ex["sets"][0]), ROUTINE_SET_FIELDS)
        self.assertEqual(set(ex["sets"][0]["rep_range"]), REP_RANGE_FIELDS)

    def test_normalized_workout_shape(self):
        w = normalize_workout(load_fixture()["workouts"][0])
        self.assertEqual(set(w), {"v", "type", "id", "routine_id", "title", "description", "start_time",
                                  "end_time", "exercises"})
        ex = w["exercises"][0]
        self.assertEqual(set(ex), {"index", "title", "exercise_template_id", "superset_id", "pinned_notes",
                                   "sets"})
        self.assertEqual(set(ex["sets"][0]), WORKOUT_SET_FIELDS)

    def test_folder_and_template_normalisation(self):
        f = normalize_folder({"id": 1, "index": 0, "title": " Upper Body ", "updated_at": "x",
                              "created_at": "y"})
        self.assertEqual(f, {"v": 1, "type": "folder", "id": 1, "title": "Upper Body"})
        t = normalize_template({"id": "X", "title": "Bench", "type": "weight_reps",
                                "primary_muscle_group": "chest",
                                "secondary_muscle_groups": ["triceps", "shoulders"],
                                "equipment": "barbell", "is_custom": False,
                                "thumbnail_url": "https://example.invalid/t.png"})
        self.assertEqual(t["secondary_muscle_groups"], ["shoulders", "triceps"])
        self.assertNotIn("thumbnail_url", t)

    def test_unknown_fields_are_ignored_not_hashed(self):
        r = copy.deepcopy(load_fixture()["syncs"][0]["routines"][0])
        r["future_field"] = {"anything": True}
        r["exercises"][0]["future_flag"] = 1
        r["exercises"][0]["sets"][0]["future_metric"] = 9.9
        clean = normalize_routine(load_fixture()["syncs"][0]["routines"][0])
        self.assertEqual(normalize_routine(r), clean)


if __name__ == "__main__":
    unittest.main()
