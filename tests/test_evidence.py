""""Did it work?" evidence calculator: known-answer and honesty tests."""
import copy
import unittest

from program_ledger.canonical import normalize_routine, normalize_workout
from program_ledger.diff import affected_exercises, diff_raw
from program_ledger.evidence import (METHOD, MIN_SESSIONS, build_evidence, iter_strings,
                                     session_exercise_metrics)
from program_ledger.language import CausalLanguageError, assert_clean, find_causal_claims

BOUNDARY = "2026-11-10T00:00:00Z"
AS_OF = "2026-11-30T12:00:00Z"


def day(n: int, month: int = 10) -> str:
    """ISO timestamp for a session day."""
    return f"2026-{month:02d}-{n:02d}T09:00:00Z"


def make_workout(wid, start, exercises, routine_id="r1"):
    raw_ex = []
    for i, item in enumerate(exercises):
        tid, title, sets = item[0], item[1], item[2]
        superset = item[3] if len(item) > 3 else None
        raw_ex.append({
            "index": i, "title": title, "exercise_template_id": tid, "superset_id": superset,
            "sets": [{"index": j, "type": (s[2] if len(s) > 2 else "normal"), "weight_kg": s[0],
                      "reps": s[1], "rpe": (s[3] if len(s) > 3 else None)} for j, s in enumerate(sets)],
        })
    return normalize_workout({
        "id": wid, "title": "W", "routine_id": routine_id,
        "start_time": start, "end_time": start.replace("T09:00", "T09:50"),
        "exercises": raw_ex,
    })


def make_routine(exercises):
    """exercises: list of (tid, title)."""
    return normalize_routine({
        "id": "r1", "title": "Push A", "folder_id": 1,
        "exercises": [{"index": i, "title": title, "exercise_template_id": tid, "rest_seconds": 90,
                       "sets": [{"index": 0, "type": "normal", "weight_kg": 80, "reps": 8}]}
                      for i, (tid, title) in enumerate(exercises)],
    })


def series(weight, reps, n=3, rpe=8.0, set_type="normal"):
    return [(weight, reps, set_type, rpe)] * n


def build(affected, before_sessions, after_sessions, *, routine=None, change_count=1,
          control_ex=None, as_of=AS_OF, boundary=BOUNDARY, excluded=None):
    """before_sessions / after_sessions: list of (date_iso, {tid: sets})."""
    titles = {a["template_id"]: a["title"] for a in affected}
    titles.update(dict(control_ex or []))
    workouts = []
    for i, (dt, exs) in enumerate(before_sessions):
        workouts.append(make_workout(f"b{i}", dt,
                                     [(tid, titles.get(tid, tid), sets) for tid, sets in exs.items()]))
    for i, (dt, exs) in enumerate(after_sessions):
        workouts.append(make_workout(f"a{i}", dt,
                                     [(tid, titles.get(tid, tid), sets) for tid, sets in exs.items()]))
    exercises = [(a["template_id"], a["title"]) for a in affected]
    if control_ex:
        exercises += control_ex
    routine = routine or make_routine(exercises)
    return build_evidence(boundary_at=boundary, as_of=as_of, workouts=workouts, routine=routine,
                          affected=affected, change_count=change_count, change_headline="test change",
                          excluded=excluded)


def six_before(bench_sets, ohp_sets=None):
    days = [day(13), day(15), day(17), day(20), day(22), day(24)]
    out = []
    for i, d in enumerate(days):
        exs = {"BENCH": bench_sets, "OHP": ohp_sets or series(45, 8)}
        out.append((d, exs))
    return out


def six_after(bench_sets, ohp_sets=None):
    days = [day(10, 11), day(12, 11), day(14, 11), day(17, 11), day(19, 11), day(21, 11)]
    out = []
    for i, d in enumerate(days):
        exs = {"BENCH": bench_sets, "OHP": ohp_sets or series(45, 8)}
        out.append((d, exs))
    return out


BENCH_AFFECTED = [{"template_id": "BENCH", "title": "Bench", "kinds": ["weight_target_changed"]}]


class TestVerdicts(unittest.TestCase):
    def test_improved_known_answer(self):
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(87.5, 8)))
        ex = r["exercises"][0]
        self.assertEqual(ex["e1rm"]["before"], 106.7)
        self.assertEqual(ex["e1rm"]["after"], 110.8)
        self.assertEqual(ex["e1rm"]["delta_pct"], 3.8)
        self.assertEqual(ex["verdict"], "improved")
        self.assertEqual(r["overall"]["verdict"], "improved")
        self.assertEqual(r["overall"]["delta_pct"], 3.8)
        self.assertIn("Improved +3.8%", r["overall"]["headline"])
        self.assertEqual(r["overall"]["coverage"], "1 of 1 affected lift measured; 0 Too early")
        self.assertEqual(r["overall"]["measured_lifts"], 1)
        self.assertEqual(r["overall"]["too_early_lifts"], 0)
        self.assertEqual(ex["routine_sessions"], {"before": 6, "after": 6})
        self.assertEqual(ex["exercise_sessions"], {"before": 6, "after": 6})
        self.assertEqual(ex["eligible_e1rm_sessions"], {"before": 6, "after": 6})

    def test_regressed_known_answer(self):
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(70, 10)))
        self.assertEqual(r["exercises"][0]["e1rm"]["delta_pct"], -12.6)
        self.assertEqual(r["exercises"][0]["verdict"], "regressed")
        self.assertEqual(r["overall"]["verdict"], "regressed")
        self.assertIn("Regressed −12.6%", r["overall"]["headline"])

    def test_flat_within_threshold(self):
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(82.5, 9)))
        self.assertEqual(r["exercises"][0]["e1rm"]["after"], 107.3)
        self.assertEqual(r["exercises"][0]["e1rm"]["delta_pct"], 0.6)
        self.assertEqual(r["exercises"][0]["verdict"], "flat")
        self.assertEqual(r["overall"]["verdict"], "flat")
        self.assertIn("No clear change", r["overall"]["headline"])

    def test_threshold_boundary_exactly_two_percent_is_improved(self):
        # 80 kg x 10 -> 106.7 ; 81.6 kg x 10 -> 108.8 -> +2.0%
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(81.6, 10)))
        self.assertEqual(r["exercises"][0]["e1rm"]["after"], 108.8)
        self.assertEqual(r["exercises"][0]["e1rm"]["delta_pct"], 2.0)
        self.assertEqual(r["exercises"][0]["verdict"], "improved")

    def test_just_below_threshold_is_flat(self):
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(81.5, 10)))
        self.assertEqual(r["exercises"][0]["e1rm"]["delta_pct"], 1.9)
        self.assertEqual(r["exercises"][0]["verdict"], "flat")

    def test_mixed_when_two_affected_lifts_disagree(self):
        affected = [{"template_id": "BENCH", "title": "Bench", "kinds": ["weight_target_changed"]},
                    {"template_id": "OHP", "title": "OHP", "kinds": ["rep_range_changed"]}]
        before = [(d, {"BENCH": series(80, 10), "OHP": series(45, 10)}) for d, _ in six_before(series(80, 10))]
        after = [(d, {"BENCH": series(87.5, 8), "OHP": series(40, 10)}) for d, _ in six_after(series(87.5, 8))]
        r = build(affected, before, after, control_ex=None)
        self.assertEqual(r["exercises"][0]["verdict"], "improved")
        self.assertEqual(r["exercises"][1]["verdict"], "regressed")
        self.assertEqual(r["overall"]["verdict"], "mixed")
        self.assertIn("Mixed across affected lifts", r["overall"]["headline"])
        self.assertEqual(r["overall"]["label"], "Mixed across affected lifts")
        self.assertEqual(r["overall"]["coverage"],
                         "2 of 2 affected lifts measured (1 Improved, 1 Regressed); 0 Too early")
        self.assertIsNone(r["overall"]["delta_pct"])

    def test_improved_plus_flat_overall_is_improved(self):
        affected = [{"template_id": "BENCH", "title": "Bench", "kinds": ["weight_target_changed"]},
                    {"template_id": "OHP", "title": "OHP", "kinds": ["rest_changed"]}]
        before = [(d, {"BENCH": series(80, 10), "OHP": series(45, 10)}) for d, _ in six_before(series(80, 10))]
        after = [(d, {"BENCH": series(87.5, 8), "OHP": series(45, 10)}) for d, _ in six_after(series(87.5, 8))]
        r = build(affected, before, after)
        self.assertEqual([e["verdict"] for e in r["exercises"]], ["improved", "flat"])
        self.assertEqual(r["overall"]["verdict"], "improved")
        self.assertEqual(r["overall"]["primary_template_id"], "BENCH")

    def test_partial_coverage_improved_says_on_measured_lifts(self):
        affected = [{"template_id": "BENCH", "title": "Bench", "kinds": ["weight_target_changed"]},
                    {"template_id": "OHP", "title": "OHP", "kinds": ["rest_changed"]}]
        before = [(d, {"BENCH": series(80, 10), "OHP": series(45, 10)}) for d, _ in six_before(series(80, 10))]
        after = []
        for i, (d, _) in enumerate(six_after(series(87.5, 8))):
            exs = {"BENCH": series(87.5, 8)}
            if i < 2:
                exs["OHP"] = series(45, 10)
            after.append((d, exs))
        r = build(affected, before, after)
        self.assertEqual([e["verdict"] for e in r["exercises"]], ["improved", "too_early"])
        self.assertEqual(r["overall"]["verdict"], "improved")
        self.assertEqual(r["overall"]["label"], "Improved on measured lifts")
        self.assertEqual(r["overall"]["coverage"], "1 of 2 affected lifts measured; 1 Too early")
        self.assertEqual(r["overall"]["headline"],
                         "Improved on measured lifts +3.8% estimated 1RM · Bench · "
                         "1 of 2 affected lifts measured; 1 Too early")

    def test_partial_coverage_mixed_says_across_measured_lifts(self):
        affected = [{"template_id": "BENCH", "title": "Bench", "kinds": ["weight_target_changed"]},
                    {"template_id": "OHP", "title": "OHP", "kinds": ["rep_range_changed"]},
                    {"template_id": "ROW", "title": "Row", "kinds": ["rest_changed"]}]
        before = [(d, {"BENCH": series(80, 10), "OHP": series(45, 10), "ROW": series(60, 10)})
                  for d, _ in six_before(series(80, 10))]
        after = []
        for i, (d, _) in enumerate(six_after(series(87.5, 8))):
            exs = {"BENCH": series(87.5, 8), "OHP": series(40, 10)}
            if i < 2:
                exs["ROW"] = series(60, 10)
            after.append((d, exs))
        r = build(affected, before, after)
        self.assertEqual([e["verdict"] for e in r["exercises"]], ["improved", "regressed", "too_early"])
        self.assertEqual(r["overall"]["verdict"], "mixed")
        self.assertEqual(r["overall"]["label"], "Mixed across measured lifts")
        self.assertEqual(r["overall"]["coverage"],
                         "2 of 3 affected lifts measured (1 Improved, 1 Regressed); 1 Too early")
        self.assertTrue(r["overall"]["headline"].startswith("Mixed across measured lifts ("))
        self.assertNotIn("Mixed across affected lifts", r["overall"]["headline"])


class TestTooEarly(unittest.TestCase):
    def test_fewer_than_three_sessions_after(self):
        before = [(d, {"BENCH": series(80, 10)}) for d, _ in six_before(series(80, 10))]
        after = [(day(10, 11), {"BENCH": series(87.5, 8)}), (day(12, 11), {"BENCH": series(87.5, 8)})]
        r = build(BENCH_AFFECTED, before, after, control_ex=None)
        self.assertEqual(r["exercises"][0]["verdict"], "too_early")
        self.assertEqual(r["overall"]["verdict"], "too_early")
        self.assertEqual(r["overall"]["headline"],
                         "Too early: Bench has 2 eligible e1RM sessions after the change (need at least 3)."
                         " · 0 of 1 affected lift measurable")
        self.assertEqual(r["overall"]["coverage"], "0 of 1 affected lift measurable")
        self.assertEqual(r["windows"]["sample_sessions"], {"before": 6, "after": 2})

    def test_fewer_than_three_sessions_before(self):
        before = [(day(20), {"BENCH": series(80, 10)}), (day(22), {"BENCH": series(80, 10)})]
        after = [(d, {"BENCH": series(87.5, 8)}) for d, _ in six_after(series(87.5, 8))]
        r = build(BENCH_AFFECTED, before, after)
        self.assertEqual(r["overall"]["verdict"], "too_early")
        self.assertEqual(r["overall"]["headline"],
                         "Too early: Bench has 2 eligible e1RM sessions before the change (need at least 3)."
                         " · 0 of 1 affected lift measurable")

    def test_new_exercise_explains_no_baseline(self):
        affected = [{"template_id": "INC", "title": "Incline", "kinds": ["exercise_added"]}]
        before = [(d, {"BENCH": series(80, 10)}) for d, _ in six_before(series(80, 10))]
        after = [(d, {"BENCH": series(80, 10), "INC": series(30, 10)}) for d, _ in six_after(series(80, 10))]
        r = build(affected, before, after, control_ex=[("BENCH", "Bench")])
        ex = r["exercises"][0]
        self.assertEqual(ex["verdict"], "too_early")
        self.assertIn("Incline is new in this change", ex["reason"])
        self.assertIsNone(ex["e1rm"]["before"])
        self.assertEqual(ex["e1rm"]["after"], 40.0)
        # The control candidate (Bench) is compared and reported
        self.assertEqual(r["control"]["titles"], ["Bench"])
        self.assertEqual(r["control"]["median_delta_pct"], 0.0)

    def test_bodyweight_only_exercise_is_too_early_with_reason(self):
        affected = [{"template_id": "PULLUP", "title": "Pull Up", "kinds": ["sets_added"]}]
        bw = [(None, 10, "normal", None)] * 3
        before = [(d, {"PULLUP": bw}) for d, _ in six_before(bw)]
        after = [(d, {"PULLUP": bw}) for d, _ in six_after(bw)]
        r = build(affected, before, after)
        ex = r["exercises"][0]
        self.assertEqual(ex["verdict"], "too_early")
        self.assertIn("no eligible weighted working sets", ex["reason"])
        self.assertEqual(ex["volume"]["before"], 0.0)

    def test_working_set_minimum(self):
        affected = [{"template_id": "BENCH", "title": "Bench", "kinds": ["sets_added"]}]
        one_set = [(80, 10, "normal", 8.0)]
        # three sessions before, but Bench was logged in only one of them, with one set
        before = [(day(13), {"BENCH": one_set}), (day(15), {"OHP": series(45, 8)}),
                  (day(17), {"OHP": series(45, 8)})]
        after = [(d, {"BENCH": series(80, 10)}) for d, _ in six_after(None)]
        r = build(affected, before, after)
        self.assertEqual(r["exercises"][0]["verdict"], "too_early")
        self.assertIn("working set", r["exercises"][0]["reason"])
        self.assertIn("need at least 2", r["exercises"][0]["reason"])

    def test_no_affected_exercises(self):
        r = build([], six_before(series(80, 10)), six_after(series(80, 10)))
        self.assertEqual(r["overall"]["verdict"], "too_early")
        self.assertEqual(r["exercises"], [])


class TestMetricsAndExclusions(unittest.TestCase):
    def test_session_metrics_exclusion_rules(self):
        w = make_workout("x", day(1, 11), [
            ("BENCH", "Bench", [(20, 10, "warmup", 7.0), (80, 10, "normal", 8.0), (60, 15, "dropset", 9.0)]),
        ])
        ex = w["exercises"][0]
        m = session_exercise_metrics(w, ex)
        self.assertEqual(m["e1rm"], 106.7)          # 80 x 10; warmup/dropset excluded
        self.assertEqual(m["working_sets"], 1)
        self.assertEqual(m["drop_sets"], 1)
        self.assertEqual(m["warmup_sets"], 1)
        self.assertEqual(m["volume"], 80 * 10 + 60 * 15)  # drop set counted in volume only
        self.assertEqual(m["reps_over_12"], 0)       # 15 reps was a drop set, not a working set
        self.assertEqual(m["rpe_values"], [8.0, 9.0])
        self.assertEqual(m["sets_text"], ["warm-up 20×10", "80×10", "drop 60×15"])

    def test_high_reps_and_bodyweight_exclusions_with_caveats(self):
        sets = [(80, 10, "normal", 8.0), (40, 15, "normal", 8.0), (None, 8, "normal", None)]
        r = build(BENCH_AFFECTED, six_before(sets), six_after(sets))
        ex = r["exercises"][0]
        self.assertEqual(ex["e1rm"]["before"], 106.7)   # 40x15 excluded (>12 reps)
        self.assertEqual(ex["volume"]["before"], 80 * 10 + 40 * 15)  # bodyweight set excluded
        self.assertEqual(ex["working_sets"]["before"], 18)  # 3 working sets x 6 sessions
        self.assertEqual(ex["verdict"], "flat")
        caveats = " ".join(r["caveats"])
        self.assertIn("left out of the estimated 1RM", caveats)
        self.assertIn("left out of volume load", caveats)

    def test_median_rule_even_and_odd(self):
        # before: 6 sessions -> even median of middle two
        days = six_before(series(80, 10))
        exs = []
        reps_pattern = [8, 9, 10, 11, 12, 12]  # e1rm: 101.3, 104.0, 106.7, 109.3, 112.0, 112.0
        for (d, _), reps in zip(days, reps_pattern):
            exs.append((d, {"BENCH": series(80, reps)}))
        after = six_after(series(80, 10))
        r = build(BENCH_AFFECTED, exs, after)
        # sorted before: 101.3, 104.0, 106.7, 109.3, 112.0, 112.0 -> median (106.7+109.3)/2 = 108.0
        self.assertEqual(r["exercises"][0]["e1rm"]["before"], 108.0)
        self.assertEqual(r["exercises"][0]["e1rm"]["after"], 106.7)

    def test_volume_and_sets_medians(self):
        before = six_before(series(80, 10))
        after = six_after(series(87.5, 8, n=4))
        r = build(BENCH_AFFECTED, before, after)
        ex = r["exercises"][0]
        self.assertEqual(ex["volume"]["before"], 2400.0)
        self.assertEqual(ex["volume"]["after"], 2800.0)
        self.assertEqual(ex["volume"]["delta_pct"], 16.7)
        self.assertEqual(ex["sets"], {"before": 3.0, "after": 4.0})

    def test_rpe_reported_only_with_three_values(self):
        before = [(d, {"BENCH": series(80, 10, rpe=8.5)}) for d, _ in six_before(series(80, 10))]
        # Only two RPE values in the whole after-sample -> not reported
        after_two = []
        for i, (d, _) in enumerate(six_after(series(87.5, 8))):
            sets = [(87.5, 8, "normal", 9.0 if (i == 0 and s < 2) else None) for s in range(3)]
            after_two.append((d, {"BENCH": sets}))
        r = build(BENCH_AFFECTED, before, after_two, control_ex=None)
        ex = r["exercises"][0]
        self.assertEqual(ex["rpe"]["before"], 8.5)
        self.assertEqual(ex["rpe"]["n_before"], 18)
        self.assertIsNone(ex["rpe"]["after"])
        self.assertEqual(ex["rpe"]["n_after"], 2)
        self.assertTrue(any("RPE" in c for c in r["caveats"]))

        # Three RPE values in the first after session -> median reported
        after_three = [(d, {"BENCH": series(87.5, 8, rpe=(9.0 if i == 0 else None))})
                       for i, (d, _) in enumerate(six_after(series(87.5, 8)))]
        r2 = build(BENCH_AFFECTED, before, after_three, control_ex=None)
        self.assertEqual(r2["exercises"][0]["rpe"]["after"], 9.0)
        self.assertFalse(any("RPE" in c for c in r2["caveats"]))

    def test_adherence(self):
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(87.5, 8)))
        ad = r["adherence"]
        self.assertEqual(ad["sessions_before"], 6)
        self.assertEqual(ad["sessions_after"], 6)
        # before: first logged session Oct 13 09:00 -> boundary Nov 10 00:00 = 27.625 days -> 6 / 3.946 wk
        self.assertEqual(ad["sessions_per_week_before"], 1.5)
        # after: Nov 10 00:00 -> as_of Nov 30 12:00 = 20.5 days -> 6 / 2.929 wk
        self.assertEqual(ad["sessions_per_week_after"], 2.0)


class TestWindowsAndControl(unittest.TestCase):
    def test_windows_cap_at_six_sessions(self):
        before_days = [(14, 10), (16, 10), (18, 10), (20, 10), (22, 10), (24, 10), (26, 10), (28, 10),
                       (2, 11), (4, 11), (6, 11), (8, 11)]
        before = [(day(d, m), {"BENCH": series(80, 10)}) for d, m in before_days]
        after = [(day(d, 11), {"BENCH": series(87.5, 8)}) for d in (10, 12, 14, 16, 18, 20, 22, 24, 26, 28)]
        r = build(BENCH_AFFECTED, before, after, as_of="2026-12-15T00:00:00Z")
        self.assertEqual(r["windows"]["sample_sessions"], {"before": 6, "after": 6})
        # last six before = Oct 26, 28, Nov 2, 4, 6, 8 ; first six after = Nov 10..20
        self.assertEqual(r["windows"]["samples"]["before"]["start"], "2026-10-26T09:00:00Z")
        self.assertEqual(r["windows"]["samples"]["before"]["end"], "2026-11-08T09:00:00Z")
        self.assertEqual(r["windows"]["samples"]["after"]["start"], "2026-11-10T09:00:00Z")
        self.assertEqual(r["windows"]["samples"]["after"]["end"], "2026-11-20T09:00:00Z")
        self.assertEqual(r["adherence"]["sessions_before"], 12)
        self.assertEqual(r["adherence"]["sessions_after"], 10)

    def test_control_not_similar(self):
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(87.5, 8)),
                  control_ex=[("OHP", "OHP")])
        self.assertEqual(r["control"]["titles"], ["OHP"])
        self.assertEqual(r["control"]["median_delta_pct"], 0.0)
        self.assertFalse(r["control"]["similar_move_detected"])
        self.assertIn("moved a median of 0%", r["control"]["note"])
        self.assertNotIn("not isolated evidence", r["control"]["note"])

    def test_control_similar_move_flags_isolation(self):
        before = six_before(series(80, 10), ohp_sets=series(45, 10))
        after = six_after(series(87.5, 8), ohp_sets=series(50, 9))
        r = build(BENCH_AFFECTED, before, after, control_ex=[("OHP", "OHP")])
        self.assertEqual(r["exercises"][0]["verdict"], "improved")
        self.assertTrue(r["control"]["similar_move_detected"])
        self.assertIn("not isolated evidence", r["control"]["note"])
        self.assertIn("same direction", r["control"]["note"])

    def test_no_control_group(self):
        before = [(d, {"BENCH": series(80, 10)}) for d, _ in six_before(series(80, 10))]
        after = [(d, {"BENCH": series(87.5, 8)}) for d, _ in six_after(series(87.5, 8))]
        r = build(BENCH_AFFECTED, before, after)
        self.assertEqual(r["control"]["titles"], [])
        self.assertIn("no group to compare against", r["control"]["note"])

    def test_control_candidate_without_weight_is_listed_as_left_out(self):
        bw = [(None, 10, "normal", None)] * 3
        before = [(d, {"BENCH": series(80, 10), "PULLUP": bw}) for d, _ in six_before(series(80, 10))]
        after = [(d, {"BENCH": series(87.5, 8), "PULLUP": bw}) for d, _ in six_after(series(87.5, 8))]
        r = build(BENCH_AFFECTED, before, after, control_ex=[("PULLUP", "Pull Up")])
        self.assertEqual(r["control"]["titles"], [])
        self.assertEqual([s["title"] for s in r["control"]["skipped"]], ["Pull Up"])
        self.assertIn("Pull Up", r["control"]["note"])
        self.assertEqual(r["overall"]["verdict"], "improved")

    def test_window_clipped_at_as_of(self):
        before = six_before(series(80, 10))
        after = [(day(10, 11), {"BENCH": series(87.5, 8)}), (day(12, 11), {"BENCH": series(87.5, 8)}),
                 (day(2, 12), {"BENCH": series(87.5, 8)})]  # last one is after as_of -> ignored
        r = build(BENCH_AFFECTED, before, after, as_of="2026-11-15T00:00:00Z")
        self.assertEqual(r["windows"]["sample_sessions"]["after"], 2)
        self.assertEqual(r["overall"]["verdict"], "too_early")


class TestControlNoteForTooEarlyCard(unittest.TestCase):
    """A control figure inside a Too early card is descriptive only."""

    def test_thin_control_sample_is_descriptive_only_not_a_verdict(self):
        # OHP has 6 eligible sessions before and 2 after: fewer than 3 on one side.
        before = six_before(series(80, 10), ohp_sets=series(45, 10))
        after = [(day(10, 11), {"BENCH": series(87.5, 8), "OHP": series(45, 10)}),
                 (day(12, 11), {"BENCH": series(87.5, 8), "OHP": series(45, 10)})]
        r = build(BENCH_AFFECTED, before, after, control_ex=[("OHP", "OHP")])
        self.assertEqual(r["overall"]["verdict"], "too_early")
        control = r["control"]
        self.assertEqual(control["details"], [])
        self.assertEqual(control["titles"], [])
        self.assertEqual([(d["title"], d["n_before"], d["n_after"]) for d in control["descriptive"]],
                         [("OHP", 6, 2)])
        self.assertEqual(control["counts"],
                         {"candidates": 1, "eligible": 0, "descriptive_only": 1, "excluded": 0})
        self.assertIsNone(control["median_delta_pct"])
        self.assertFalse(control["similar_move_detected"])
        self.assertEqual(control["note"],
                         "No control lift has at least 3 eligible e1RM sessions on each side, "
                         "so there is no control median or flag. Descriptive only: OHP 0% "
                         "(n=6 vs n=2 eligible e1RM sessions).")
        self.assertNotIn("not isolated evidence", control["note"])

    def test_thin_pre_change_control_sample_is_descriptive_only(self):
        before = [(day(20), {"BENCH": series(80, 10), "OHP": series(45, 10)}),
                  (day(22), {"BENCH": series(80, 10), "OHP": series(45, 10)})]
        after = six_after(series(87.5, 8), ohp_sets=series(45, 10))
        r = build(BENCH_AFFECTED, before, after, control_ex=[("OHP", "OHP")])
        self.assertEqual(r["overall"]["verdict"], "too_early")
        control = r["control"]
        self.assertEqual(control["details"], [])
        self.assertEqual([(d["n_before"], d["n_after"]) for d in control["descriptive"]], [(2, 6)])
        self.assertEqual(control["descriptive"][0]["reason"],
                         "descriptive only · n=2 vs n=6 (fewer than 3 eligible e1RM sessions on the before side)")
        self.assertIn("OHP 0% (n=2 vs n=6 eligible e1RM sessions)", control["note"])

    def test_both_windows_thin_is_descriptive_only(self):
        before = [(day(20), {"BENCH": series(80, 10), "OHP": series(45, 10)}),
                  (day(22), {"BENCH": series(80, 10), "OHP": series(45, 10)})]
        after = [(day(10, 11), {"BENCH": series(87.5, 8), "OHP": series(45, 10)}),
                 (day(12, 11), {"BENCH": series(87.5, 8), "OHP": series(45, 10)})]
        r = build(BENCH_AFFECTED, before, after, control_ex=[("OHP", "OHP")])
        self.assertEqual(r["overall"]["verdict"], "too_early")
        control = r["control"]
        self.assertEqual(control["descriptive"][0]["reason"],
                         "descriptive only · n=2 vs n=2 (fewer than 3 eligible e1RM sessions on both sides)")
        self.assertIn("OHP 0% (n=2 vs n=2 eligible e1RM sessions)", control["note"])

    def test_too_early_control_with_enough_sessions_is_still_not_a_verdict(self):
        # Affected lift has no eligible e1RM after (reps above 12); the unchanged
        # lift has 6 vs 6 eligible sessions, so it stays in details but the card is Too early.
        before = six_before(series(80, 10), ohp_sets=series(45, 10))
        after = [(d, {"BENCH": series(80, 15), "OHP": series(45, 10)}) for d, _ in six_after(series(80, 15))]
        r = build(BENCH_AFFECTED, before, after, control_ex=[("OHP", "OHP")])
        self.assertEqual(r["overall"]["verdict"], "too_early")
        control = r["control"]
        self.assertEqual(control["titles"], ["OHP"])
        self.assertEqual(control["counts"]["eligible"], 1)
        self.assertEqual(control["note"],
                         "Descriptive only: OHP 0% (6 eligible e1RM sessions before, 6 after); "
                         "the affected lifts have too few eligible e1RM sessions for a verdict, "
                         "so this is not a control verdict.")


class TestPerExerciseSampleFeedback(unittest.TestCase):
    """Feedback 8.4/10 P1: the minimum sample is the exercise's own eligible e1RM sessions."""

    def test_repro_before_one_eligible_session_after_three_is_too_early(self):
        # Feedback reproduction: 3 routine sessions before, but Bench appears in only one
        # of them (2 working sets) -> 1 eligible e1RM session before vs 3 after.
        before = [(day(13), {"BENCH": series(80, 10, n=2)}),
                  (day(15), {"OHP": series(45, 8)}),
                  (day(17), {"OHP": series(45, 8)})]
        after = [(day(10, 11), {"BENCH": series(87.5, 8, n=2)}),
                 (day(12, 11), {"BENCH": series(87.5, 8, n=2)}),
                 (day(14, 11), {"BENCH": series(87.5, 8, n=2)})]
        r = build(BENCH_AFFECTED, before, after)
        ex = r["exercises"][0]
        self.assertEqual(ex["verdict"], "too_early")
        self.assertEqual(r["overall"]["verdict"], "too_early")
        self.assertEqual(ex["routine_sessions"], {"before": 3, "after": 3})
        self.assertEqual(ex["exercise_sessions"], {"before": 1, "after": 3})
        self.assertEqual(ex["eligible_e1rm_sessions"], {"before": 1, "after": 3})
        self.assertEqual(ex["reason"],
                         "Too early: Bench has 1 eligible e1RM session before the change (need at least 3).")
        self.assertEqual(r["overall"]["headline"], ex["reason"] + " · 0 of 1 affected lift measurable")
        self.assertEqual(r["overall"]["coverage"], "0 of 1 affected lift measurable")
        self.assertIsNone(r["overall"]["delta_pct"])
        # The raw figures stay in the JSON, but the verdict is refused.
        self.assertEqual(ex["e1rm"]["delta_pct"], 3.8)

    def test_exercise_missing_from_before_sessions_is_too_early(self):
        days = [day(13), day(15), day(17), day(20), day(22), day(24)]
        before = [(d, {"OHP": series(45, 8)}) for d in days]
        after = six_after(series(87.5, 8))
        r = build(BENCH_AFFECTED, before, after)
        ex = r["exercises"][0]
        self.assertEqual(ex["verdict"], "too_early")
        self.assertEqual(ex["routine_sessions"], {"before": 6, "after": 6})
        self.assertEqual(ex["exercise_sessions"], {"before": 0, "after": 6})
        self.assertEqual(ex["eligible_e1rm_sessions"], {"before": 0, "after": 6})
        self.assertIn("was not logged in any session before the change", ex["reason"])
        self.assertEqual(r["overall"]["verdict"], "too_early")

    def test_exercise_missing_from_after_sessions_is_too_early(self):
        before = six_before(series(80, 10))
        after = [(d, {"OHP": series(45, 8)}) for d, _ in six_after(series(45, 8))]
        r = build(BENCH_AFFECTED, before, after)
        ex = r["exercises"][0]
        self.assertEqual(ex["verdict"], "too_early")
        self.assertEqual(ex["routine_sessions"], {"before": 6, "after": 6})
        self.assertEqual(ex["exercise_sessions"], {"before": 6, "after": 0})
        self.assertIn("was not logged in any session after the change", ex["reason"])

    def test_reps_above_12_only_is_too_early(self):
        before = six_before(series(80, 15))
        after = six_after(series(80, 15))
        r = build(BENCH_AFFECTED, before, after)
        ex = r["exercises"][0]
        self.assertEqual(ex["verdict"], "too_early")
        self.assertEqual(ex["routine_sessions"], {"before": 6, "after": 6})
        self.assertEqual(ex["exercise_sessions"], {"before": 6, "after": 6})
        self.assertEqual(ex["eligible_e1rm_sessions"], {"before": 0, "after": 0})
        self.assertEqual(ex["working_sets"], {"before": 18, "after": 18})
        self.assertIn("no eligible weighted working sets", ex["reason"])

    def test_one_sided_high_reps_is_too_early(self):
        before = six_before(series(80, 10))
        after = six_after(series(80, 15))
        r = build(BENCH_AFFECTED, before, after)
        ex = r["exercises"][0]
        self.assertEqual(ex["verdict"], "too_early")
        self.assertEqual(ex["eligible_e1rm_sessions"], {"before": 6, "after": 0})
        self.assertIn("after: 0 of 3 eligible e1RM sessions", ex["reason"])

    def test_missing_weight_on_one_side_is_too_early(self):
        bw = [(None, 10, "normal", None)] * 3
        before = six_before(series(80, 10))
        after = six_after(bw)
        r = build(BENCH_AFFECTED, before, after)
        ex = r["exercises"][0]
        self.assertEqual(ex["verdict"], "too_early")
        self.assertEqual(ex["exercise_sessions"], {"before": 6, "after": 6})
        self.assertEqual(ex["eligible_e1rm_sessions"], {"before": 6, "after": 0})
        self.assertIn("no eligible weighted working sets", ex["reason"])

    def test_two_eligible_after_sessions_inside_six_routine_sessions_is_too_early(self):
        # Routine sessions are fine (6 vs 6) but Bench is logged with eligible sets in
        # only 2 of the 6 after sessions -> Too early.
        before = six_before(series(80, 10))
        after_days = [day(10, 11), day(12, 11), day(14, 11), day(17, 11), day(19, 11), day(21, 11)]
        after = []
        for i, d in enumerate(after_days):
            exs = {"OHP": series(45, 8)}
            if i < 2:
                exs["BENCH"] = series(87.5, 8)
            after.append((d, exs))
        r = build(BENCH_AFFECTED, before, after)
        ex = r["exercises"][0]
        self.assertEqual(ex["verdict"], "too_early")
        self.assertEqual(ex["routine_sessions"], {"before": 6, "after": 6})
        self.assertEqual(ex["exercise_sessions"], {"before": 6, "after": 2})
        self.assertEqual(ex["eligible_e1rm_sessions"], {"before": 6, "after": 2})
        self.assertEqual(ex["reason"],
                         "Too early: Bench has 2 eligible e1RM sessions after the change (need at least 3).")
        self.assertEqual(r["windows"]["routine_sessions"], {"before": 6, "after": 6})
        self.assertEqual(r["overall"]["verdict"], "too_early")

    def test_three_eligible_sessions_on_each_side_still_qualifies(self):
        before = [(day(13), {"BENCH": series(80, 10, n=2)}), (day(15), {"BENCH": series(80, 10, n=2)}),
                  (day(17), {"BENCH": series(80, 10, n=2)})]
        after = [(day(10, 11), {"BENCH": series(87.5, 8, n=2)}), (day(12, 11), {"BENCH": series(87.5, 8, n=2)}),
                 (day(14, 11), {"BENCH": series(87.5, 8, n=2)})]
        r = build(BENCH_AFFECTED, before, after)
        ex = r["exercises"][0]
        self.assertEqual(ex["eligible_e1rm_sessions"], {"before": 3, "after": 3})
        self.assertEqual(ex["verdict"], "improved")


class TestControlSampleMinimum(unittest.TestCase):
    """Feedback 8.4/10 P1/P2: a control lift needs >= 3 eligible e1RM sessions per side."""

    def test_one_session_control_move_is_descriptive_only_not_a_flag(self):
        # Feedback reproduction: control lift OHP observed 1 vs 1 and moves +6.2%.
        before = [(day(18), {"BENCH": series(80, 10), "OHP": series(45, 10)}),
                  (day(20), {"BENCH": series(80, 10)}),
                  (day(22), {"BENCH": series(80, 10)})]
        after = [(day(10, 11), {"BENCH": series(87.5, 8), "OHP": series(47.8, 10)}),
                 (day(12, 11), {"BENCH": series(87.5, 8)}),
                 (day(14, 11), {"BENCH": series(87.5, 8)})]
        r = build(BENCH_AFFECTED, before, after, control_ex=[("OHP", "OHP")])
        self.assertEqual(r["exercises"][0]["verdict"], "improved")
        c = r["control"]
        self.assertEqual(c["details"], [])
        self.assertEqual(c["titles"], [])
        self.assertFalse(c["similar_move_detected"])
        self.assertIsNone(c["median_delta_pct"])
        self.assertNotIn("not isolated evidence", c["note"])
        self.assertEqual([(d["title"], d["n_before"], d["n_after"], d["delta_pct"]) for d in c["descriptive"]],
                         [("OHP", 1, 1, 6.2)])
        self.assertEqual(c["descriptive"][0]["reason"],
                         "descriptive only · n=1 vs n=1 (fewer than 3 eligible e1RM sessions on both sides)")
        self.assertIn("Descriptive only: OHP +6.2% (n=1 vs n=1 eligible e1RM sessions)", c["note"])
        self.assertEqual(c["counts"], {"candidates": 1, "eligible": 0, "descriptive_only": 1, "excluded": 0})

    def test_two_session_control_move_is_descriptive_only(self):
        days_b = [day(14), day(16), day(18), day(20)]
        days_a = [day(10, 11), day(12, 11), day(14, 11), day(17, 11)]
        before = []
        for i, d in enumerate(days_b):
            exs = {"BENCH": series(80, 10, n=2)}
            if i < 2:
                exs["OHP"] = series(45, 10)
            before.append((d, exs))
        after = []
        for i, d in enumerate(days_a):
            exs = {"BENCH": series(87.5, 8, n=2)}
            if i < 2:
                exs["OHP"] = series(47.8, 10)
            after.append((d, exs))
        r = build(BENCH_AFFECTED, before, after, control_ex=[("OHP", "OHP")])
        self.assertEqual(r["exercises"][0]["verdict"], "improved")
        c = r["control"]
        self.assertEqual(c["details"], [])
        self.assertFalse(c["similar_move_detected"])
        self.assertEqual([(d["n_before"], d["n_after"], d["delta_pct"]) for d in c["descriptive"]],
                         [(2, 2, 6.2)])
        self.assertEqual(c["counts"], {"candidates": 1, "eligible": 0, "descriptive_only": 1, "excluded": 0})

    def test_flag_and_median_use_eligible_controls_only(self):
        # OHP: 6 vs 6 eligible and moves +6.2%; SQUAT: 1 vs 1 and moves +20%.
        before = six_before(series(80, 10), ohp_sets=series(45, 10))
        before[0][1]["SQUAT"] = series(100, 8)
        after = six_after(series(87.5, 8), ohp_sets=series(47.8, 10))
        after[0][1]["SQUAT"] = series(120, 8)
        r = build(BENCH_AFFECTED, before, after, control_ex=[("OHP", "OHP"), ("SQUAT", "Squat")])
        c = r["control"]
        self.assertEqual(c["titles"], ["OHP"])
        self.assertEqual(c["median_delta_pct"], 6.2)
        self.assertTrue(c["similar_move_detected"])
        self.assertEqual([(d["title"], d["n_before"], d["n_after"]) for d in c["descriptive"]],
                         [("Squat", 1, 1)])
        self.assertEqual(c["counts"], {"candidates": 2, "eligible": 1, "descriptive_only": 1, "excluded": 0})
        self.assertIn("not isolated evidence", c["note"])
        self.assertIn("Descriptive only, left out of the control median and flag", c["note"])
        self.assertIn("Squat +20% (n=1 vs n=1 eligible e1RM sessions)", c["note"])

    def test_descriptive_only_control_never_flags_even_with_a_large_move(self):
        # Primary improved +3.8%; the only control lift moves +20% but has 1 vs 1 sessions.
        b_days = [day(13), day(15), day(17), day(20), day(22), day(24)]
        a_days = [day(10, 11), day(12, 11), day(14, 11), day(17, 11), day(19, 11), day(21, 11)]
        before = [(d, {"BENCH": series(80, 10)}) for d in b_days]
        before[0][1]["SQUAT"] = series(100, 8)
        after = [(d, {"BENCH": series(87.5, 8)}) for d in a_days]
        after[0][1]["SQUAT"] = series(120, 8)
        r = build(BENCH_AFFECTED, before, after, control_ex=[("SQUAT", "Squat")])
        c = r["control"]
        self.assertFalse(c["similar_move_detected"])
        self.assertIsNone(c["median_delta_pct"])
        self.assertNotIn("not isolated evidence", c["note"])
        self.assertEqual(c["descriptive"][0]["delta_pct"], 20.0)
        self.assertEqual(c["counts"], {"candidates": 1, "eligible": 0, "descriptive_only": 1, "excluded": 0})

    def test_counts_include_excluded_candidates_and_reasons(self):
        bw = [(None, 10, "normal", None)] * 3
        before = [(d, {"BENCH": series(80, 10), "PULLUP": bw}) for d, _ in six_before(series(80, 10))]
        after = [(d, {"BENCH": series(87.5, 8), "PULLUP": bw}) for d, _ in six_after(series(87.5, 8))]
        r = build(BENCH_AFFECTED, before, after, control_ex=[("PULLUP", "Pull Up")])
        c = r["control"]
        self.assertEqual(c["counts"], {"candidates": 1, "eligible": 0, "descriptive_only": 0, "excluded": 1})
        self.assertEqual(c["skipped"][0]["title"], "Pull Up")
        self.assertEqual(c["skipped"][0]["eligible_e1rm_sessions"], {"before": 0, "after": 0})
        self.assertEqual(c["skipped"][0]["exercise_sessions"], {"before": 6, "after": 6})
        self.assertIn("no eligible weighted working sets", c["skipped"][0]["reason"])

    def test_control_detail_records_its_own_sample_counts(self):
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(87.5, 8)),
                  control_ex=[("OHP", "OHP")])
        d = r["control"]["details"][0]
        self.assertEqual((d["n_before"], d["n_after"]), (6, 6))
        self.assertEqual(d["exercise_sessions"], {"before": 6, "after": 6})
        self.assertEqual(d["routine_sessions"], {"before": 6, "after": 6})


class TestHonestyAndDeterminism(unittest.TestCase):
    def test_no_causal_language_in_any_report_string(self):
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(87.5, 8)),
                  control_ex=[("OHP", "OHP")], change_count=4)
        for text in iter_strings(r):
            self.assertEqual(find_causal_claims(text), [], text)
        joined = " ".join(iter_strings(r)).lower()
        for word in ("proves", "guarantee", "because", "due to", "led to"):
            self.assertNotIn(word, joined)

    def test_causal_guard_catches_common_phrases(self):
        for bad in ("This proves the change worked", "The new rep range caused the gain",
                    "It guarantees strength", "Growth due to volume", "This led to more reps",
                    "The impact of the change"):
            self.assertTrue(find_causal_claims(bad), bad)
            with self.assertRaises(CausalLanguageError):
                assert_clean(bad)
        assert_clean("Estimated 1RM is up 4.2% between the two windows.")
        # The Verify disclaimer is a negation and carries no causal claim.
        self.assertEqual(find_causal_claims(
            "It does not independently prove who captured the snapshot or when."), [])
        self.assertTrue(find_causal_claims("This does prove the change worked"))

    def test_caveats_always_present(self):
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(87.5, 8)), change_count=3)
        text = " ".join(r["caveats"])
        self.assertIn("Small sample", text)
        self.assertIn("3 changes", text)
        self.assertIn("sleep, nutrition, stress or heart rate", text)
        self.assertIn("self-selected", text)
        self.assertIn("controlled trial", text)
        self.assertIn("does not show", text)

    def test_short_after_window_adds_extrapolation_caveat(self):
        before = six_before(series(80, 10))
        after = [(day(10, 11), {"BENCH": series(87.5, 8)}), (day(11, 11), {"BENCH": series(87.5, 8)}),
                 (day(12, 11), {"BENCH": series(87.5, 8)})]
        r = build(BENCH_AFFECTED, before, after, as_of="2026-11-13T00:00:00Z")
        self.assertEqual(r["overall"]["verdict"], "improved")
        self.assertTrue(any("covers only 3 days" in c and "extrapolation" in c for c in r["caveats"]))
        long = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(87.5, 8)))
        self.assertFalse(any("extrapolation" in c for c in long["caveats"]))

    def test_single_change_has_no_multi_change_caveat(self):
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(87.5, 8)), change_count=1)
        self.assertFalse(any("changes." in c and "attributed" in c for c in r["caveats"]))

    def test_deterministic_input_hash(self):
        w_before = six_before(series(80, 10))
        w_after = six_after(series(87.5, 8))
        a = build(BENCH_AFFECTED, w_before, w_after)
        b = build(BENCH_AFFECTED, w_before, w_after)
        self.assertEqual(a["input_hash"], b["input_hash"])
        self.assertEqual(len(a["input_hash"]), 64)
        # A one-rep difference changes the hash
        changed_after = [(d, {"BENCH": series(87.5, 7), "OHP": series(45, 8)}) for d, _ in w_after]
        c = build(BENCH_AFFECTED, w_before, changed_after)
        self.assertNotEqual(a["input_hash"], c["input_hash"])

    def test_method_is_published(self):
        self.assertIn("Epley", METHOD["e1rm_formula"])
        self.assertEqual(METHOD["min_sessions_per_side"], MIN_SESSIONS)
        self.assertEqual(METHOD["threshold_pct"], 2.0)
        self.assertIn("too_early", METHOD["verdicts"])

    def test_removed_exercise_listed_but_not_scored(self):
        r = build(BENCH_AFFECTED, six_before(series(80, 10)), six_after(series(87.5, 8)),
                  excluded=[{"template_id": "FLY", "title": "Cable Fly", "reason": "removed in this change"}])
        self.assertEqual([e["template_id"] for e in r["excluded_exercises"]], ["FLY"])
        self.assertEqual([e["template_id"] for e in r["exercises"]], ["BENCH"])


class TestRepeatedTemplateOccurrences(unittest.TestCase):
    """8.7/10 feedback (high): a repeated exercise_template_id is scored per occurrence.

    Diff, affected_exercises, evidence series and the control group all use the
    (exercise_template_id, occurrence ordinal) key, and workouts are matched in
    occurrence order. Before this fix the evidence path collapsed both Bench
    Press occurrences onto the first one.
    """

    BEFORE_DAYS = [day(13), day(15), day(17), day(20), day(22), day(24)]
    AFTER_DAYS = [day(10, 11), day(12, 11), day(14, 11), day(17, 11), day(19, 11), day(21, 11)]

    @staticmethod
    def _routine(weights):
        return {
            "id": "r1", "title": "Push A", "folder_id": 1,
            "exercises": [
                {"index": i, "title": "Bench Press (Barbell)", "exercise_template_id": "BENCH",
                 "rest_seconds": 90,
                 "sets": [{"index": 0, "type": "normal", "weight_kg": w, "reps": 8}]}
                for i, w in enumerate(weights)
            ],
        }

    @staticmethod
    def _sessions(days, occ0_sets, occ1_sets, prefix):
        return [make_workout(f"{prefix}{i}", d, [
            ("BENCH", "Bench Press (Barbell)", occ0_sets),
            ("BENCH", "Bench Press (Barbell)", occ1_sets),
        ]) for i, d in enumerate(days)]

    def _evidence(self, prev_raw, next_raw, workouts):
        changes = diff_raw(prev_raw, next_raw)
        aff = affected_exercises(changes)
        return build_evidence(boundary_at=BOUNDARY, as_of=AS_OF, workouts=workouts,
                              routine=normalize_routine(next_raw), affected=aff["affected"],
                              excluded=aff["excluded"], change_count=len(changes),
                              change_headline="test change")

    def test_second_occurrence_only_gets_its_own_evidence_and_first_is_control(self):
        prev_raw = self._routine([80, 60])
        next_raw = self._routine([80, 70])          # only the 2nd occurrence target changes
        changes = diff_raw(prev_raw, next_raw)
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["exercise_occurrence"], 1)
        aff = affected_exercises(changes)
        self.assertEqual([(a["template_id"], a["occurrence"]) for a in aff["affected"]],
                         [("BENCH", 1)])

        # Different performed logs per occurrence: 1st stays 80x10; 2nd goes 60x10 -> 70x8.
        workouts = (self._sessions(self.BEFORE_DAYS, series(80, 10), series(60, 10), "b")
                    + self._sessions(self.AFTER_DAYS, series(80, 10), series(70, 8), "a"))
        r = self._evidence(prev_raw, next_raw, workouts)

        self.assertEqual(len(r["exercises"]), 1)
        ex = r["exercises"][0]
        self.assertEqual((ex["template_id"], ex["occurrence"]), ("BENCH", 1))
        self.assertEqual(ex["title"], "Bench Press (Barbell) (occurrence 2)")
        # Occurrence 2's own logs: 60 kg x 10 -> 70 kg x 8 (never the 80 kg x 10 first occurrence).
        self.assertEqual(ex["e1rm"], {"before": 80.0, "after": 88.7, "delta_pct": 10.9,
                                      "n_before": 6, "n_after": 6})
        self.assertEqual(ex["verdict"], "improved")
        self.assertEqual([s["e1rm"] for s in ex["series"]], [80.0] * 6 + [88.7] * 6)
        self.assertEqual(r["overall"]["primary_title"], "Bench Press (Barbell) (occurrence 2)")

        # The untouched first occurrence of the same template is its own control lift.
        c = r["control"]
        self.assertEqual(c["counts"],
                         {"candidates": 1, "eligible": 1, "descriptive_only": 0, "excluded": 0})
        self.assertEqual([(d["template_id"], d["occurrence"], d["title"]) for d in c["details"]],
                         [("BENCH", 0, "Bench Press (Barbell)")])
        self.assertEqual((c["details"][0]["n_before"], c["details"][0]["n_after"]), (6, 6))
        self.assertEqual(c["details"][0]["delta_pct"], 0.0)
        self.assertEqual(c["median_delta_pct"], 0.0)
        self.assertFalse(c["similar_move_detected"])
        self.assertIn("Bench Press (Barbell) (occurrence 2) moved +10.9%", c["note"])

    def test_both_occurrences_changed_are_scored_independently(self):
        prev_raw = self._routine([80, 60])
        next_raw = self._routine([90, 70])
        aff = affected_exercises(diff_raw(prev_raw, next_raw))
        self.assertEqual([(a["template_id"], a["occurrence"]) for a in aff["affected"]],
                         [("BENCH", 0), ("BENCH", 1)])
        workouts = (self._sessions(self.BEFORE_DAYS, series(80, 10), series(60, 10), "b")
                    + self._sessions(self.AFTER_DAYS, series(90, 8), series(70, 8), "a"))
        r = self._evidence(prev_raw, next_raw, workouts)

        self.assertEqual([(e["occurrence"], e["title"]) for e in r["exercises"]],
                         [(0, "Bench Press (Barbell)"),
                          (1, "Bench Press (Barbell) (occurrence 2)")])
        # 80x10 -> 90x8 = 106.7 -> 114.0 kg (+6.8%); 60x10 -> 70x8 = 80.0 -> 88.7 kg (+10.9%).
        self.assertEqual([e["e1rm"]["delta_pct"] for e in r["exercises"]], [6.8, 10.9])
        self.assertEqual([e["verdict"] for e in r["exercises"]], ["improved", "improved"])
        # Both occurrences are affected, so neither can serve as a control lift.
        self.assertEqual(r["control"]["counts"],
                         {"candidates": 0, "eligible": 0, "descriptive_only": 0, "excluded": 0})
        self.assertEqual(r["overall"]["primary_title"], "Bench Press (Barbell) (occurrence 2)")

    def test_second_occurrence_without_its_own_logs_is_too_early_not_first_occurrence_data(self):
        prev_raw = self._routine([80, 60])
        next_raw = self._routine([80, 70])
        # Workouts log only one Bench Press entry (the first occurrence) on both sides.
        workouts = ([make_workout(f"b{i}", d, [("BENCH", "Bench Press (Barbell)", series(80, 10))])
                     for i, d in enumerate(self.BEFORE_DAYS)]
                    + [make_workout(f"a{i}", d, [("BENCH", "Bench Press (Barbell)", series(80, 10))])
                       for i, d in enumerate(self.AFTER_DAYS)])
        r = self._evidence(prev_raw, next_raw, workouts)
        ex = r["exercises"][0]
        self.assertEqual(ex["occurrence"], 1)
        self.assertEqual(ex["exercise_sessions"], {"before": 0, "after": 0})
        self.assertEqual(ex["verdict"], "too_early")
        # The untouched first occurrence still has its own 6 vs 6 control series.
        self.assertEqual([(d["template_id"], d["occurrence"]) for d in r["control"]["details"]],
                         [("BENCH", 0)])


if __name__ == "__main__":
    unittest.main()
