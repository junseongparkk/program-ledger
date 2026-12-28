"""Canonical JSON + SHA-256 snapshot identity."""
import copy
import unittest

from program_ledger.canonical import (CanonicalError, canonical_json, content_hash, normalize_routine,
                                      normalize_workout, sha256_hex, short_hash, strict_json_loads)

BASE = {
    "id": "r1", "title": "Push  A", "folder_id": 1, "updated_at": "2026-01-01T00:00:00Z",
    "created_at": "2025-12-01T00:00:00Z",
    "exercises": [
        {
            "index": 0, "title": "Bench Press (Barbell)", "exercise_template_id": "05293BCA",
            "rest_seconds": 120, "superset_id": None, "notes": "Legacy note",
            "pinned_notes": [{"id": "x", "content": "Elbows tucked",
                              "created_at": "2026-01-01T00:00:00Z"}],
            "sets": [{"index": 0, "type": "normal", "weight_kg": 80.0, "reps": 8,
                      "rep_range": {"start": 8, "end": 12}}],
        }
    ],
}

BASE_JSON = ('{"exercises":[{"exercise_template_id":"05293BCA","index":0,"pinned_notes":["Elbows tucked"],'
             '"rest_seconds":120,"sets":[{"custom_metric":null,"distance_meters":null,"duration_seconds":null,'
             '"index":0,"rep_range":{"end":12,"start":8},"reps":8,"type":"normal","weight_kg":80}],'
             '"superset_id":null,"title":"Bench Press (Barbell)"}],"folder_id":1,"id":"r1","title":"Push  A",'
             '"type":"routine","v":1}')
BASE_HASH = "ea88d166a95e5dc84602826a46cda55234498feb4ac28dd486bc2bb1ea506aa2"

WORKOUT_JSON = ('{"description":null,"end_time":"2026-10-05T09:50:00Z","exercises":[{"exercise_template_id":'
                '"05293BCA","index":0,"pinned_notes":[],"sets":[{"custom_metric":null,"distance_meters":null,'
                '"duration_seconds":null,"index":0,"reps":8,"rpe":8.5,"type":"normal","weight_kg":80}],'
                '"superset_id":null,"title":"Bench Press (Barbell)"}],"id":"w1","routine_id":"r1",'
                '"start_time":"2026-10-05T09:00:00Z","title":"Push","type":"workout","v":1}')
WORKOUT_HASH = "886ccfbf2fa3e5f037418c0fdfadfa2d98ee0dfb9a0d6b2f9860490297d93fe2"


def raw(extra=None):
    r = copy.deepcopy(BASE)
    if extra:
        for k, v in extra.items():
            r[k] = v
    return r


class TestCanonicalVectors(unittest.TestCase):
    def test_known_answer_routine(self):
        n = normalize_routine(BASE)
        self.assertEqual(canonical_json(n), BASE_JSON)
        self.assertEqual(content_hash(n), BASE_HASH)
        self.assertEqual(short_hash(BASE_HASH), "ea88d166")
        self.assertEqual(len(BASE_HASH), 64)

    def test_known_answer_workout(self):
        w = normalize_workout({
            "id": "w1", "title": "Push", "routine_id": "r1",
            "start_time": "2026-10-05T09:00:00Z", "end_time": "2026-10-05T09:50:00Z",
            "updated_at": "ignored", "media": [{"type": "image", "url": "https://example.invalid/x.jpg"}],
            "exercises": [{"index": 0, "title": "Bench Press (Barbell)", "exercise_template_id": "05293BCA",
                           "sets": [{"index": 0, "type": "normal", "weight_kg": 80, "reps": 8, "rpe": 8.5}]}],
        })
        self.assertEqual(canonical_json(w), WORKOUT_JSON)
        self.assertEqual(content_hash(w), WORKOUT_HASH)

    def test_canonical_json_is_sorted_compact_utf8(self):
        text = canonical_json({"b": 1, "a": "é", "c": {"z": 1, "y": 2}})
        self.assertEqual(text, '{"a":"é","b":1,"c":{"y":2,"z":1}}')
        self.assertNotIn(" ", text)


class TestVolatileFieldsExcluded(unittest.TestCase):
    def test_updated_created_ignored(self):
        a = normalize_routine(raw({"updated_at": "2026-01-01T00:00:00Z", "created_at": "2025-01-01T00:00:00Z"}))
        b = normalize_routine(raw({"updated_at": "2026-09-09T09:09:09Z", "created_at": "2026-09-09T09:09:09Z"}))
        self.assertEqual(content_hash(a), content_hash(b))

    def test_note_ids_and_timestamps_ignored(self):
        r2 = raw()
        r2["exercises"][0]["pinned_notes"] = [{"id": "completely-new-id", "content": "Elbows tucked",
                                               "created_at": "2026-12-12T12:00:00Z"}]
        self.assertEqual(content_hash(normalize_routine(r2)), BASE_HASH)

    def test_default_key_order_ignored(self):
        reordered = {k: BASE[k] for k in reversed(list(BASE.keys()))}
        self.assertEqual(content_hash(normalize_routine(reordered)), BASE_HASH)

    def test_note_text_change_changes_hash(self):
        r2 = raw()
        r2["exercises"][0]["pinned_notes"][0]["content"] = "Elbows tucked; pause on chest"
        self.assertNotEqual(content_hash(normalize_routine(r2)), BASE_HASH)

    def test_note_whitespace_and_nfc_normalised(self):
        r2 = raw()
        r2["exercises"][0]["pinned_notes"][0]["content"] = "  Elbows tucked \n"
        self.assertEqual(content_hash(normalize_routine(r2)), BASE_HASH)
        # NFD "e" + combining accent and NFC "é" hash the same
        a = raw({"title": "Caf\u00e9"})
        b = raw({"title": "Cafe\u0301"})
        self.assertEqual(content_hash(normalize_routine(a)), content_hash(normalize_routine(b)))

    def test_legacy_notes_ignored_when_pinned_notes_present(self):
        r2 = raw()
        r2["exercises"][0]["notes"] = "completely different legacy text"
        self.assertEqual(content_hash(normalize_routine(r2)), BASE_HASH)

    def test_legacy_notes_fallback_when_pinned_notes_missing_or_empty(self):
        r2 = raw()
        r2["exercises"][0]["pinned_notes"] = []
        n = normalize_routine(r2)
        self.assertEqual(n["exercises"][0]["pinned_notes"], ["Legacy note"])
        del r2["exercises"][0]["pinned_notes"]
        self.assertEqual(normalize_routine(r2)["exercises"][0]["pinned_notes"], ["Legacy note"])

    def test_media_and_updated_at_excluded_from_workout_hash(self):
        base = {"id": "w1", "title": "Push", "routine_id": "r1",
                "start_time": "2026-10-05T09:00:00Z", "end_time": "2026-10-05T09:50:00Z",
                "updated_at": "2026-10-05T09:52:00Z", "media": [],
                "exercises": [{"index": 0, "title": "Bench Press (Barbell)", "exercise_template_id": "05293BCA",
                               "sets": [{"index": 0, "type": "normal", "weight_kg": 80, "reps": 8, "rpe": 8.5}]}]}
        other = copy.deepcopy(base)
        other["updated_at"] = "2027-01-01T00:00:00Z"
        other["media"] = [{"type": "video", "url": "https://example.invalid/v.mp4", "thumbnail_url": "t"}]
        self.assertEqual(content_hash(normalize_workout(base)), WORKOUT_HASH)
        self.assertEqual(content_hash(normalize_workout(other)), WORKOUT_HASH)
        self.assertNotIn("media", normalize_workout(other))


class TestNullEquivalenceAndOrder(unittest.TestCase):
    def test_missing_field_equals_null(self):
        a = raw()
        a["folder_id"] = None
        b = raw()
        del b["folder_id"]
        self.assertEqual(content_hash(normalize_routine(a)), content_hash(normalize_routine(b)))

    def test_empty_rep_range_equals_null(self):
        a = raw()
        b = raw()
        a["exercises"][0]["sets"][0]["rep_range"] = None
        b["exercises"][0]["sets"][0]["rep_range"] = {"start": None, "end": None}
        self.assertEqual(content_hash(normalize_routine(a)), content_hash(normalize_routine(b)))

    def test_empty_string_is_not_null(self):
        a = raw()
        b = raw()
        a["exercises"][0]["pinned_notes"] = [{"id": "1", "content": ""}]
        a["exercises"][0]["notes"] = None
        b["exercises"][0]["pinned_notes"] = []
        b["exercises"][0]["notes"] = None
        self.assertNotEqual(content_hash(normalize_routine(a)), content_hash(normalize_routine(b)))

    def test_index_field_determines_order_and_is_densified(self):
        r = {"id": "r1", "title": "T", "exercises": [
            {"index": 5, "title": "B", "exercise_template_id": "B", "sets": []},
            {"index": 2, "title": "A", "exercise_template_id": "A", "sets": [
                {"index": 9, "type": "normal", "reps": 5}, {"index": 3, "type": "warmup", "reps": 10}]},
        ]}
        n = normalize_routine(r)
        self.assertEqual([e["title"] for e in n["exercises"]], ["A", "B"])
        self.assertEqual([e["index"] for e in n["exercises"]], [0, 1])
        self.assertEqual([s["type"] for s in n["exercises"][0]["sets"]], ["warmup", "normal"])
        self.assertEqual([s["index"] for s in n["exercises"][0]["sets"]], [0, 1])

    def test_duplicate_title_with_different_spacing_is_preserved_inside_string(self):
        n = normalize_routine(raw({"title": "  Push A  "}))
        self.assertEqual(n["title"], "Push A")


class TestNumbersAndFailClosed(unittest.TestCase):
    def test_numeric_strings_accepted(self):
        r = raw()
        r["exercises"][0]["sets"][0]["weight_kg"] = "82.5"
        n = normalize_routine(r)
        self.assertEqual(n["exercises"][0]["sets"][0]["weight_kg"], 82.5)

    def test_integral_float_becomes_int_and_negative_zero(self):
        r = raw()
        r["exercises"][0]["rest_seconds"] = 120.0
        r["exercises"][0]["sets"][0]["weight_kg"] = -0.0
        n = normalize_routine(r)
        self.assertIsInstance(n["exercises"][0]["rest_seconds"], int)
        self.assertEqual(n["exercises"][0]["sets"][0]["weight_kg"], 0)
        self.assertIsInstance(n["exercises"][0]["sets"][0]["weight_kg"], int)

    def test_rounding_to_milli_half_up(self):
        r = raw()
        r["exercises"][0]["sets"][0]["weight_kg"] = 1.0005
        self.assertEqual(normalize_routine(r)["exercises"][0]["sets"][0]["weight_kg"], 1.001)
        r["exercises"][0]["sets"][0]["weight_kg"] = 2.6754
        self.assertEqual(normalize_routine(r)["exercises"][0]["sets"][0]["weight_kg"], 2.675)

    def test_nan_and_inf_fail_closed(self):
        for bad in (float("nan"), float("inf"), float("-inf"), "NaN", "Infinity", "-inf"):
            r = raw()
            r["exercises"][0]["sets"][0]["weight_kg"] = bad
            with self.assertRaises(CanonicalError, msg=repr(bad)):
                normalize_routine(r)

    def test_strict_json_loads_rejects_non_finite(self):
        self.assertEqual(strict_json_loads('{"a": 1}'), {"a": 1})
        for text in ('{"a": NaN}', '{"a": Infinity}', '{"a": -Infinity}', "not json"):
            with self.assertRaises(CanonicalError):
                strict_json_loads(text)

    def test_bool_is_not_a_number(self):
        r = raw()
        r["exercises"][0]["sets"][0]["reps"] = True
        with self.assertRaises(CanonicalError):
            normalize_routine(r)

    def test_unknown_set_type_rejected(self):
        r = raw()
        r["exercises"][0]["sets"][0]["type"] = "superSlow"
        with self.assertRaises(CanonicalError):
            normalize_routine(r)

    def test_missing_required_fields_rejected(self):
        for path in ("id", "title", "exercises"):
            r = raw()
            if path == "exercises":
                r["exercises"][0]["sets"][0].pop("type")  # default normal is allowed; drop template instead
                r["exercises"][0].pop("exercise_template_id")
                with self.assertRaises(CanonicalError):
                    normalize_routine(r)
            else:
                r.pop(path)
                with self.assertRaises(CanonicalError):
                    normalize_routine(r)

    def test_workout_bad_timestamp_rejected(self):
        w = {"id": "w1", "title": "T", "routine_id": None, "start_time": "yesterday",
             "end_time": "2026-10-05T09:50:00Z", "exercises": []}
        with self.assertRaises(CanonicalError):
            normalize_workout(w)

    def test_timestamp_offset_normalised_to_utc(self):
        w = {"id": "w1", "title": "T", "routine_id": None, "start_time": "2026-10-05T18:00:00+09:00",
             "end_time": "2026-10-05T18:50:00+09:00", "exercises": []}
        n = normalize_workout(w)
        self.assertEqual(n["start_time"], "2026-10-05T09:00:00Z")
        self.assertEqual(n["end_time"], "2026-10-05T09:50:00Z")

    def test_sha256_hex_known_vector(self):
        self.assertEqual(sha256_hex("abc"),
                         "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")


if __name__ == "__main__":
    unittest.main()
