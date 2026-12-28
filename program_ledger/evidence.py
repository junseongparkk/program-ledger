"""The "Did it work?" evidence card calculator.

Given a change boundary (a snapshot capture time) this compares the sessions
logged before and after it for the exercises the change touched, plus
unchanged exercises in the same routine as a control group.

Everything here is descriptive. Verdicts are pre-registered labels with public
thresholds (see ``METHOD``); the generator never writes causal phrases and
``language.assert_clean`` fails the build if one slips in.
"""
from __future__ import annotations

from datetime import timedelta

from .canonical import content_hash
from .format import fmt_num, fmt_signed, iso, median, occurrence_title, parse_ts, round_half_up
from .language import assert_clean

WINDOW_DAYS = 28
MAX_SESSIONS = 6
MIN_SESSIONS = 3  # eligible e1RM observation sessions per exercise, per side
MIN_WORKING_SETS = 2
THRESHOLD_PCT = 2.0
RPE_MIN_VALUES = 3
CONTROL_SIMILAR_FRACTION = 0.5

VERDICT_LABELS = {
    "improved": "Improved",
    "regressed": "Regressed",
    "flat": "No clear change",
    "too_early": "Too early",
    "mixed": "Mixed across affected lifts",
}

METHOD = {
    "e1rm_formula": "Epley, weight_kg × (1 + reps / 30), on the best eligible working set of a session.",
    "e1rm_eligible_sets": "Type normal or failure, weight above 0, 1 to 12 reps. Warm-up sets and drop sets are excluded from the estimated 1RM.",
    "working_sets": "Sets of type normal or failure. Drop sets are counted in volume load only. Warm-up sets are excluded from all metrics.",
    "volume_load": "Sum of weight_kg × reps over working sets and drop sets. Sets without a weight are left out and counted in the caveats.",
    "window_days": WINDOW_DAYS,
    "max_sessions_per_window": MAX_SESSIONS,
    "min_sessions_per_side": MIN_SESSIONS,
    "min_sessions_scope": "Counted per exercise: an eligible e1RM session is a routine session in the window where that exercise was logged and had at least one eligible working set (type normal or failure, weight above 0, 1 to 12 reps). The routine session count alone never qualifies a lift.",
    "exercise_key": "Routine exercises, affected exercises, evidence series, workout exercises and control-group candidates are all matched by (exercise_template_id, occurrence ordinal). When a routine lists the same template twice, each occurrence is scored and controlled separately; the second occurrence is labelled (occurrence 2). The occurrence ordinal is the position of that template within the routine, not a persistent exercise-instance ID. When a repeated template is inserted or removed before another occurrence, positions shift and historical identity can be ambiguous; the API provides no stable exercise-instance ID, so matches are reported by position and the ledger does not claim a stable identity.",
    "sample_counts": "Each exercise card reports three counts per side: routine sessions in the window sample, exercise sessions (sessions that logged that exercise), and eligible e1RM sessions (sessions with at least one eligible working set).",
    "min_working_sets_per_side": MIN_WORKING_SETS,
    "min_sample_note": "An eligible e1RM session is a session with at least one eligible working set, so three eligible e1RM sessions on a side already contain at least three working sets. The 2 working-set floor counts all working sets on that side (type normal or failure, including sets above 12 reps that do not produce an estimated 1RM) and is kept as an explicit field-level guard. It is checked before the session count and cannot trigger once the 3-session minimum is met.",
    "threshold_pct": THRESHOLD_PCT,
    "median_rule": "Odd count: the middle value. Even count: the mean of the two middle values.",
    "rounding": "Per-session estimated 1RM and volume load are rounded half-up to 0.1; window medians are rounded half-up to 0.1. Percent change = (after − before) ÷ before × 100, computed on the rounded medians and rounded half-up to 0.1. The verdict, the control-group median and the control-group flag all use those rounded figures.",
    "windows": "Before: up to the 6 most recent routine sessions in the 28 days before the change. After: the first 6 routine sessions in the 28 days after it, up to the as-of date.",
    "adherence": "Routine-linked workouts in the 28-day window divided by the weeks covered. Coverage is clipped to the first logged routine workout and to the as-of date.",
    "control": "Exercises in the same routine that were trained on both sides of the change, that the change did not touch, and that have eligible weighted sets on each side. A lift is identified by (exercise_template_id, occurrence ordinal), so an untouched first occurrence of a repeated template stays a control candidate when a later occurrence is changed. A control lift enters the control median and flag only with at least 3 eligible e1RM sessions on each side; a lift with fewer is shown as descriptive only (n=X vs n=Y) and left out of the median and flag. Flagged when the overall verdict is improved or regressed and an eligible unchanged lift moves in the same direction as the primary affected lift (the measured lift with the largest absolute change) by at least max(2.0%, 50% of that lift's percent change). A flagged control lift means the change is not isolated evidence.",
    "overall_verdict": "Across the affected lifts: too_early if no affected lift has enough data; mixed if at least one measured lift is improved and at least one other measured lift is regressed; otherwise improved or regressed if any measured lift is improved or regressed; otherwise flat (No clear change). The overall summary always states its measurement coverage and, when only some affected lifts are measured, names the result as applying to the measured lifts only: Improved +4.2% estimated 1RM · Bench Press · 1 of 1 affected lift measured; 0 Too early, Improved on measured lifts +3.8% estimated 1RM · Bench · 1 of 3 affected lifts measured; 2 Too early, Mixed across affected lifts · 2 of 2 affected lifts measured (1 Improved, 1 Regressed); 0 Too early, Mixed across measured lifts · 2 of 3 affected lifts measured (1 Improved, 1 Regressed); 1 Too early, or Too early: <reason> · 0 of 3 affected lifts measurable. A measured lift has a verdict of Improved, Regressed or No clear change; every other affected lift counts as Too early.",
    "verdicts": {
        "too_early": "Checked first for each affected lift: fewer than 3 eligible e1RM sessions for that exercise, or fewer than 2 working sets for that exercise, on one side; or no eligible weighted working sets for an estimated 1RM.",
        "improved": "Median estimated 1RM change ≥ +2.0% (evaluated after too_early is ruled out).",
        "regressed": "Median estimated 1RM change ≤ −2.0% (evaluated after too_early is ruled out).",
        "flat (No clear change)": "Median estimated 1RM change > −2.0% and < +2.0% (evaluated after too_early is ruled out).",
        "mixed": "Overall verdict only: at least one measured affected lift is improved and at least one other measured affected lift is regressed.",
    },
}


# --------------------------------------------------------------------------- #
# Per-session metrics
# --------------------------------------------------------------------------- #

def _set_text(s: dict) -> str:
    weight, reps = s.get("weight_kg"), s.get("reps")
    if weight is not None and reps is not None:
        core = f"{fmt_num(weight)}×{fmt_num(reps)}"
    elif reps is not None:
        core = f"BW×{fmt_num(reps)}"
    elif s.get("duration_seconds") is not None:
        core = f"{fmt_num(s['duration_seconds'])} s"
    elif s.get("distance_meters") is not None:
        core = f"{fmt_num(s['distance_meters'])} m"
    else:
        core = "n/a"
    prefix = {"warmup": "warm-up ", "dropset": "drop ", "failure": "failure "}.get(s.get("type"), "")
    return prefix + core


def session_exercise_metrics(workout: dict, exercise: dict) -> dict:
    """Metrics for one exercise in one workout."""
    sets = sorted(exercise.get("sets") or [], key=lambda s: s.get("index", 0))
    working = [s for s in sets if s.get("type") in ("normal", "failure")]
    drop = [s for s in sets if s.get("type") == "dropset"]
    warmup = [s for s in sets if s.get("type") == "warmup"]

    e1rm = None
    reps_over_12 = 0
    for s in working:
        weight, reps = s.get("weight_kg"), s.get("reps")
        if weight is None or reps is None:
            continue
        if weight > 0 and 1 <= reps <= 12:
            est = weight * (1 + reps / 30.0)
            if e1rm is None or est > e1rm:
                e1rm = est
        elif weight > 0 and reps > 12:
            reps_over_12 += 1

    volume = 0.0
    volume_sets = 0
    bodyweight_sets = 0
    for s in working + drop:
        weight, reps = s.get("weight_kg"), s.get("reps")
        if weight is None or reps is None:
            bodyweight_sets += 1
            continue
        volume += weight * reps
        volume_sets += 1

    rpe_values = []
    for s in working + drop:
        if s.get("rpe") is not None:
            rpe_values.append(s["rpe"])

    return {
        "workout_id": workout["id"],
        "date": workout["start_time"],
        "e1rm": round_half_up(e1rm, 1) if e1rm is not None else None,
        "volume": round_half_up(volume, 1),
        "working_sets": len(working),
        "drop_sets": len(drop),
        "warmup_sets": len(warmup),
        "bodyweight_sets": bodyweight_sets,
        "reps_over_12": reps_over_12,
        "rpe_values": rpe_values,
        "sets_text": [_set_text(s) for s in sets],
    }


def _find_exercise(workout: dict, template_id: str, occurrence: int = 0) -> dict | None:
    """Return the ``occurrence``-th exercise with this template id in a workout.

    Workout exercises are ordered by Hevy's ``index``. Matching by
    ``(exercise_template_id, occurrence)`` mirrors the routine alignment key in
    ``diff._exercise_keys``, so a template logged twice is read per occurrence
    rather than always resolving to its first entry.
    """
    seen = 0
    for ex in sorted(workout.get("exercises") or [], key=lambda e: e.get("index", 0)):
        if ex["exercise_template_id"] == template_id:
            if seen == occurrence:
                return ex
            seen += 1
    return None


def _exercise_keys(exercises) -> list[tuple]:
    """(exercise_template_id, occurrence) for each exercise, in index order."""
    counts: dict[str, int] = {}
    keys = []
    for ex in sorted(exercises, key=lambda e: e.get("index", 0)):
        tid = ex["exercise_template_id"]
        occ = counts.get(tid, 0)
        counts[tid] = occ + 1
        keys.append((tid, occ))
    return keys


def _series(sessions: list[dict], template_id: str, occurrence: int = 0) -> list[dict]:
    out = []
    for w in sessions:
        ex = _find_exercise(w, template_id, occurrence)
        if ex is None:
            continue
        out.append(session_exercise_metrics(w, ex))
    return out


# --------------------------------------------------------------------------- #
# Exercise report
# --------------------------------------------------------------------------- #

def _metric_pair(before_vals, after_vals, *, digits=1):
    b_med = median(before_vals)
    a_med = median(after_vals)
    b_out = round_half_up(b_med, digits) if b_med is not None else None
    a_out = round_half_up(a_med, digits) if a_med is not None else None
    delta = None
    # Percent change is computed on the rounded medians so the card reconciles exactly.
    if b_out is not None and a_out is not None and b_out != 0:
        delta = round_half_up((a_out - b_out) / b_out * 100.0, 1)
    return b_out, a_out, delta


def _exercise_report(entry: dict, before_sample, after_sample) -> dict:
    tid = entry["template_id"]
    occurrence = entry.get("occurrence") or 0
    title = occurrence_title(entry["title"], occurrence)
    kb = _series(before_sample, tid, occurrence)
    ka = _series(after_sample, tid, occurrence)

    e1rm_before_vals = [m["e1rm"] for m in kb if m["e1rm"] is not None]
    e1rm_after_vals = [m["e1rm"] for m in ka if m["e1rm"] is not None]
    vol_b, vol_a, vol_delta = _metric_pair([m["volume"] for m in kb], [m["volume"] for m in ka])
    sets_b, sets_a, _ = _metric_pair([m["working_sets"] for m in kb], [m["working_sets"] for m in ka])

    # Three separate sample counts per side (never conflated):
    #   routine_sessions       routine workouts in the window sample
    #   exercise_sessions      those that logged this exercise at all
    #   eligible_e1rm_sessions those with >= 1 eligible working set (an e1RM exists)
    routine_sessions = {"before": len(before_sample), "after": len(after_sample)}
    exercise_sessions = {"before": len(kb), "after": len(ka)}
    eligible_e1rm_sessions = {"before": len(e1rm_before_vals), "after": len(e1rm_after_vals)}

    # Verdict & reason: the minimum sample is the exercise's own eligible e1RM
    # observation session count, not the routine session count.
    verdict = "too_early"
    reason = None
    e1_b, e1_a, e1_delta = _metric_pair(e1rm_before_vals, e1rm_after_vals)
    working_before = sum(m["working_sets"] for m in kb)
    working_after = sum(m["working_sets"] for m in ka)
    if working_before == 0 and "exercise_added" in (entry.get("kinds") or []):
        reason = (f"Too early: {title} is new in this change, so there are no sessions before it "
                  f"(the comparison needs at least {MIN_SESSIONS} eligible e1RM sessions and "
                  f"{MIN_WORKING_SETS} working sets on each side).")
    elif not kb or not ka:
        side = "before" if not kb else "after"
        reason = (f"Too early: {title} was not logged in any session {side} the change "
                  f"(0 exercise sessions; need at least {MIN_SESSIONS} eligible e1RM sessions on each side).")
    elif working_before < MIN_WORKING_SETS or working_after < MIN_WORKING_SETS:
        short = min(working_before, working_after)
        reason = (f"Too early: {short} working set{'s' if short != 1 else ''} logged for {title} "
                  f"on one side (need at least {MIN_WORKING_SETS}).")
    elif not e1rm_before_vals or not e1rm_after_vals:
        side = "before" if not e1rm_before_vals else "after"
        n = eligible_e1rm_sessions[side]
        reason = (f"Too early: no eligible weighted working sets for {title} on one side "
                  f"({side}: {n} of {MIN_SESSIONS} eligible e1RM sessions; weight above 0 and "
                  f"1–12 reps are needed for an estimated 1RM).")
    elif eligible_e1rm_sessions["before"] < MIN_SESSIONS:
        n = eligible_e1rm_sessions["before"]
        reason = (f"Too early: {title} has {n} eligible e1RM session{'s' if n != 1 else ''} "
                  f"before the change (need at least {MIN_SESSIONS}).")
    elif eligible_e1rm_sessions["after"] < MIN_SESSIONS:
        n = eligible_e1rm_sessions["after"]
        reason = (f"Too early: {title} has {n} eligible e1RM session{'s' if n != 1 else ''} "
                  f"after the change (need at least {MIN_SESSIONS}).")
    else:
        # The verdict uses the same rounded figure the card displays.
        if e1_delta is not None and e1_delta >= THRESHOLD_PCT and e1_a > e1_b:
            verdict = "improved"
        elif e1_delta is not None and e1_delta <= -THRESHOLD_PCT and e1_a < e1_b:
            verdict = "regressed"
        else:
            verdict = "flat"

    # RPE over the same session sample as the other metrics, shown only with enough values
    rpe_before = [v for m in kb for v in m["rpe_values"]]
    rpe_after = [v for m in ka for v in m["rpe_values"]]
    rpe_before_med = round_half_up(median(rpe_before), 1) if len(rpe_before) >= RPE_MIN_VALUES else None
    rpe_after_med = round_half_up(median(rpe_after), 1) if len(rpe_after) >= RPE_MIN_VALUES else None

    series = (
        [{"window": "before", "date": m["date"], "workout_id": m["workout_id"],
          "e1rm": m["e1rm"], "volume": m["volume"], "working_sets": m["working_sets"]} for m in kb]
        + [{"window": "after", "date": m["date"], "workout_id": m["workout_id"],
            "e1rm": m["e1rm"], "volume": m["volume"], "working_sets": m["working_sets"]} for m in ka]
    )
    evidence_rows = (
        [{"window": "before", "workout_id": m["workout_id"], "date": m["date"],
          "exercise_title": title, "sets_text": m["sets_text"]} for m in kb]
        + [{"window": "after", "workout_id": m["workout_id"], "date": m["date"],
            "exercise_title": title, "sets_text": m["sets_text"]} for m in ka]
    )

    n_before_sets = sum(m["working_sets"] for m in kb)
    n_after_sets = sum(m["working_sets"] for m in ka)

    return {
        "template_id": tid,
        "occurrence": occurrence,
        "title": title,
        "change_kinds": entry.get("kinds", []),
        "verdict": verdict,
        "verdict_label": VERDICT_LABELS[verdict],
        "status": "ok" if verdict != "too_early" else "not_enough_data",
        "reason": reason,
        "routine_sessions": routine_sessions,
        "exercise_sessions": exercise_sessions,
        "eligible_e1rm_sessions": eligible_e1rm_sessions,
        "working_sets": {"before": n_before_sets, "after": n_after_sets},
        "e1rm": {"before": e1_b, "after": e1_a, "delta_pct": e1_delta,
                 "n_before": len(e1rm_before_vals), "n_after": len(e1rm_after_vals)},
        "volume": {"before": vol_b, "after": vol_a, "delta_pct": vol_delta},
        "sets": {"before": sets_b, "after": sets_a},
        "rpe": {"before": rpe_before_med, "after": rpe_after_med,
                "n_before": len(rpe_before), "n_after": len(rpe_after)},
        "series": series,
        "evidence_rows": evidence_rows,
        "excluded": {
            "bodyweight_sets": sum(m["bodyweight_sets"] for m in kb + ka),
            "reps_over_12": sum(m["reps_over_12"] for m in kb + ka),
            "warmup_sets": sum(m["warmup_sets"] for m in kb + ka),
            "drop_sets": sum(m["drop_sets"] for m in kb + ka),
        },
    }


# --------------------------------------------------------------------------- #
# Control group
# --------------------------------------------------------------------------- #

def _control_group(before_sample, after_sample, affected_keys, career_titles) -> dict:
    """Control lifts split into three buckets, so thin samples cannot masquerade as signal:

    ``details``      eligible e1RM on both sides AND >= MIN_SESSIONS eligible e1RM sessions per side
                     (the only lifts that enter the control median and the isolation flag)
    ``descriptive``  eligible e1RM on both sides but fewer than MIN_SESSIONS eligible sessions on a side
                     (shown as descriptive only, n=X vs n=Y; never used in the median or flag)
    ``skipped``      no eligible weighted sets on one side (listed with the reason)

    A lift is keyed by ``(exercise_template_id, occurrence)`` so an untouched
    occurrence of a repeated template can sit in the control group while a
    changed occurrence of the same template is being scored.
    """
    observed_before = {key for w in before_sample for key in _exercise_keys(w.get("exercises") or [])}
    observed_after = {key for w in after_sample for key in _exercise_keys(w.get("exercises") or [])}
    candidates = sorted((observed_before & observed_after) - set(affected_keys))
    details = []
    descriptive = []
    skipped = []
    for tid, occurrence in candidates:
        title = occurrence_title(
            career_titles.get(tid) or _title_from_sessions(tid, occurrence, after_sample + before_sample),
            occurrence)
        kb = _series(before_sample, tid, occurrence)
        ka = _series(after_sample, tid, occurrence)
        eb = [m["e1rm"] for m in kb if m["e1rm"] is not None]
        ea = [m["e1rm"] for m in ka if m["e1rm"] is not None]
        if not eb or not ea:
            skipped.append({"template_id": tid,
                            "occurrence": occurrence,
                            "title": title,
                            "reason": "no eligible weighted working sets (weight above 0, 1–12 reps) on one side",
                            "exercise_sessions": {"before": len(kb), "after": len(ka)},
                            "eligible_e1rm_sessions": {"before": len(eb), "after": len(ea)}})
            continue
        eb_med = round_half_up(median(eb), 1)
        ea_med = round_half_up(median(ea), 1)
        delta = round_half_up((ea_med - eb_med) / eb_med * 100.0, 1)
        record = {
            "template_id": tid,
            "occurrence": occurrence,
            "title": title,
            "delta_pct": delta,
            "n_before": len(eb),
            "n_after": len(ea),
            "e1rm_before": eb_med,
            "e1rm_after": ea_med,
            "exercise_sessions": {"before": len(kb), "after": len(ka)},
            "routine_sessions": {"before": len(before_sample), "after": len(after_sample)},
        }
        short_sides = []
        if len(eb) < MIN_SESSIONS:
            short_sides.append("before")
        if len(ea) < MIN_SESSIONS:
            short_sides.append("after")
        if short_sides:
            where = ("on both sides" if len(short_sides) == 2
                     else f"on the {short_sides[0]} side")
            record["reason"] = (f"descriptive only · n={len(eb)} vs n={len(ea)} "
                                f"(fewer than {MIN_SESSIONS} eligible e1RM sessions {where})")
            descriptive.append(record)
        else:
            details.append(record)
    return {"candidates": [{"template_id": tid, "occurrence": occ} for tid, occ in candidates],
            "details": details, "descriptive": descriptive, "skipped": skipped}


def _title_from_sessions(tid: str, occurrence: int, sessions) -> str:
    for w in sessions:
        ex = _find_exercise(w, tid, occurrence)
        if ex is not None:
            return ex.get("title") or tid
    return tid


def _control_note(control: dict, primary: dict | None, overall_verdict: str) -> tuple[str, bool]:
    details = control.get("details") or []
    descriptive = control.get("descriptive") or []
    descriptive_tail = ""
    descriptive_items = "; ".join(
        f"{c['title']} {fmt_signed(c['delta_pct'])} (n={c['n_before']} vs n={c['n_after']} eligible e1RM sessions)"
        for c in descriptive)
    if descriptive:
        descriptive_tail = (f" Descriptive only, left out of the control median and flag "
                            f"(fewer than {MIN_SESSIONS} eligible e1RM sessions on at least one side): "
                            f"{descriptive_items}.")
    if not details:
        if descriptive:
            return (f"No control lift has at least {MIN_SESSIONS} eligible e1RM sessions on each side, "
                    f"so there is no control median or flag. Descriptive only: {descriptive_items}."), False
        return ("No other exercise in this routine was trained on both sides of the change, "
                "so there is no group to compare against."), False
    deltas = [c["delta_pct"] for c in details]
    med = round_half_up(median(deltas), 1)
    names = ", ".join(c["title"] for c in details)
    similar = False
    primary_delta = None
    if primary is not None:
        primary_delta = primary["e1rm"]["delta_pct"] if "e1rm" in primary else primary.get("delta_pct")
    if primary is not None and overall_verdict in ("improved", "regressed") and primary_delta is not None:
        direction = 1 if primary_delta > 0 else -1
        threshold = max(THRESHOLD_PCT, CONTROL_SIMILAR_FRACTION * abs(primary_delta))
        flagged = [c for c in details
                   if c["delta_pct"] * direction > 0 and abs(c["delta_pct"]) >= threshold]
        similar = bool(flagged)
        if similar:
            names_flagged = ", ".join(f"{c['title']} ({fmt_signed(c['delta_pct'])})" for c in flagged)
            return (f"Other lifts in this routine moved in the same direction ({names_flagged}). "
                    f"Control median {fmt_signed(med)} across {len(details)} unchanged lifts; "
                    f"this change is not isolated evidence." + descriptive_tail), True
    if overall_verdict == "too_early":
        parts = "; ".join(
            f"{c['title']} {fmt_signed(c['delta_pct'])} ({c['n_before']} eligible e1RM sessions before, {c['n_after']} after)"
            for c in details)
        return (f"Descriptive only: {parts}; the affected lifts have too few eligible e1RM sessions "
                f"for a verdict, so this is not a control verdict." + descriptive_tail), False
    primary_text = ""
    if primary is not None and primary_delta is not None:
        primary_text = f" {primary['title']} moved {fmt_signed(primary_delta)}."
    return (f"{len(details)} unchanged lift{'s' if len(details) != 1 else ''} "
            f"({names}) moved a median of {fmt_signed(med)} over the same windows.{primary_text}"
            + descriptive_tail), False


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #

def build_evidence(*, boundary_at: str, as_of: str, workouts: list[dict], routine: dict,
                   affected: list[dict], change_count: int = 0, change_headline: str = "",
                   excluded: list[dict] | None = None, previous_capture_at: str | None = None) -> dict:
    """Build the complete evidence report for one change boundary."""
    T = parse_ts(boundary_at)
    A = parse_ts(as_of)
    routine_id = routine["id"]
    sessions = [w for w in workouts
                if w.get("routine_id") == routine_id and not w.get("deleted_at")
                and parse_ts(w["start_time"]) <= A]
    sessions.sort(key=lambda w: (parse_ts(w["start_time"]), w["id"]))

    window_start = T - timedelta(days=WINDOW_DAYS)
    coverage_start = max(window_start, parse_ts(sessions[0]["start_time"])) if sessions else window_start
    before_all = [w for w in sessions if coverage_start <= parse_ts(w["start_time"]) < T]
    before_sample = before_all[-MAX_SESSIONS:]
    after_end = min(T + timedelta(days=WINDOW_DAYS), A)
    after_all = [w for w in sessions if T <= parse_ts(w["start_time"]) <= after_end]
    after_sample = after_all[:MAX_SESSIONS]

    before_weeks = (T - coverage_start).total_seconds() / 86400.0 / 7.0 if before_all else 0.0
    after_weeks = (after_end - T).total_seconds() / 86400.0 / 7.0 if after_end > T else 0.0
    rate_before = round_half_up(len(before_all) / before_weeks, 1) if before_weeks > 0 else 0.0
    rate_after = round_half_up(len(after_all) / after_weeks, 1) if after_weeks > 0 else 0.0

    titles: dict[str, str] = {}
    for w in after_sample + before_sample:
        for ex in w.get("exercises") or []:
            titles.setdefault(ex["exercise_template_id"], ex.get("title") or ex["exercise_template_id"])

    exercise_reports = [
        _exercise_report(entry, before_sample, after_sample)
        for entry in affected
    ]

    verdicts = [e["verdict"] for e in exercise_reports]
    measured = [e for e in exercise_reports if e["verdict"] in ("improved", "regressed", "flat")]
    affected_total = len(exercise_reports)
    measured_count = len(measured)
    too_early_count = affected_total - measured_count
    lift_word = "lift" if affected_total == 1 else "lifts"
    if not exercise_reports:
        overall_verdict = "too_early"
    elif not measured:
        overall_verdict = "too_early"
    elif any(e["verdict"] == "improved" for e in measured) and any(e["verdict"] == "regressed" for e in measured):
        overall_verdict = "mixed"
    else:
        non_flat = [e for e in measured if e["verdict"] in ("improved", "regressed")]
        if non_flat:
            overall_verdict = non_flat[0]["verdict"]
        else:
            overall_verdict = "flat"

    primary = None
    if overall_verdict in ("improved", "regressed", "flat"):
        def key(e):
            return (abs(e["e1rm"]["delta_pct"] or 0.0), e["title"])
        primary = sorted(measured, key=key, reverse=True)[0]

    # Overall headline (descriptive, never causal). A Too early headline comes from
    # the affected lifts' own sample counts: the routine session count alone is never
    # the reason a lift is refused a verdict. Every headline ends with the measurement
    # coverage so a verdict based on part of the affected lifts cannot read as a
    # result for the whole change.
    coverage = (f"{measured_count} of {affected_total} affected {lift_word} measured; "
                f"{too_early_count} Too early")
    partial_coverage = 0 < measured_count < affected_total
    overall_label = VERDICT_LABELS[overall_verdict]
    if partial_coverage:
        overall_label = ("Mixed across measured lifts" if overall_verdict == "mixed"
                         else f"{VERDICT_LABELS[overall_verdict]} on measured lifts")
    if overall_verdict == "too_early":
        reasons = [e["reason"] for e in exercise_reports if e.get("reason")]
        non_new = [e["reason"] for e in exercise_reports
                   if e.get("reason") and "is new in this change" not in e["reason"]]
        reason = (non_new or reasons or [None])[0]
        if reason is None:
            if change_count == 0:
                reason = "Snapshot payload changed; no structural diff, so there is nothing to score."
            else:
                reason = (f"Too early: no affected exercise has at least {MIN_SESSIONS} eligible e1RM sessions "
                          f"on each side.")
        coverage = f"{measured_count} of {affected_total} affected {lift_word} measurable"
        headline = f"{reason} · {coverage}"
    elif overall_verdict == "mixed":
        parts = ", ".join(f"{e['title']} {fmt_signed(e['e1rm']['delta_pct'])}" for e in measured)
        n_imp = sum(1 for e in measured if e["verdict"] == "improved")
        n_reg = sum(1 for e in measured if e["verdict"] == "regressed")
        n_flat = sum(1 for e in measured if e["verdict"] == "flat")
        breakdown = [f"{n_imp} Improved", f"{n_reg} Regressed"]
        if n_flat:
            breakdown.append(f"{n_flat} No clear change")
        coverage = (f"{measured_count} of {affected_total} affected {lift_word} measured "
                    f"({', '.join(breakdown)}); {too_early_count} Too early")
        headline = f"{overall_label} ({parts}) · {coverage}"
    else:
        title = primary["title"] if primary else routine.get("title", routine_id)
        delta = primary["e1rm"]["delta_pct"] if primary else None
        word = {"improved": "Improved", "regressed": "Regressed", "flat": "No clear change"}[overall_verdict]
        if partial_coverage:
            word = f"{word} on measured lifts"
        if delta is None:
            headline = f"{word} · {title} · {coverage}"
        else:
            headline = f"{word} {fmt_signed(delta)} estimated 1RM · {title} · {coverage}"

    control = _control_group(before_sample, after_sample,
                             [(e["template_id"], e["occurrence"]) for e in exercise_reports], titles)
    control_note, similar = _control_note(control, primary, overall_verdict)
    if control["skipped"]:
        skipped_names = ", ".join(s["title"] for s in control["skipped"])
        if control["details"] or control["descriptive"]:
            control_note += (f" Left out of the control group for lack of eligible weighted sets: {skipped_names}.")
        else:
            control_note = (f"No exercise in this routine had eligible weighted sets on both sides of the change, "
                            f"so there is no control group (left out: {skipped_names}).")

    # Caveats (assembled from what the data actually supports)
    caveats: list[str] = []
    caveats.append(f"Small sample: {len(before_sample)} routine session{'s' if len(before_sample) != 1 else ''} before "
                   f"vs {len(after_sample)} after. Each window holds at most {MAX_SESSIONS} sessions; each exercise "
                   f"card lists its own eligible e1RM session counts.")
    if change_count and change_count > 1:
        caveats.append(f"This snapshot contains {change_count} changes. A difference after it cannot be "
                       f"attributed to a single edit on its own.")
    min_rpe_n = min([e["rpe"]["n_before"] for e in exercise_reports]
                    + [e["rpe"]["n_after"] for e in exercise_reports] or [0])
    if min_rpe_n < RPE_MIN_VALUES:
        caveats.append(f"RPE was recorded on fewer than {RPE_MIN_VALUES} sets in at least one window, "
                       f"so no RPE median is reported.")
    bw = sum(e["excluded"]["bodyweight_sets"] for e in exercise_reports)
    if bw:
        caveats.append(f"{bw} set{'s' if bw != 1 else ''} without a weight logged "
                       f"{'were' if bw != 1 else 'was'} left out of volume load.")
    over12 = sum(e["excluded"]["reps_over_12"] for e in exercise_reports)
    if over12:
        caveats.append(f"{over12} working set{'s' if over12 != 1 else ''} above 12 reps "
                       f"{'were' if over12 != 1 else 'was'} left out of the estimated 1RM.")
    drop = sum(e["excluded"]["drop_sets"] for e in exercise_reports)
    if drop:
        caveats.append(f"{drop} drop set{'s were' if drop != 1 else ' was'} counted in volume load only, "
                       f"not in the estimated 1RM.")
    caveats.append("Hevy's API does not include sleep, nutrition, stress or heart rate, so none of those are adjusted for.")
    if after_end > T and (after_end - T).total_seconds() < 7 * 86400:
        after_days = int(round((after_end - T).total_seconds() / 86400.0))
        caveats.append(f"The after window covers only {after_days} day{'s' if after_days != 1 else ''}, so sessions per week "
                       f"is a rough extrapolation.")
    caveats.append("Loads and reps are self-selected, and sessions are not a controlled trial.")
    caveats.append("Medians summarise the sessions; they are not a significance test, and with a sample this small noise can move them.")
    caveats.append("This card describes what was logged before and after the change. It does not show that the "
                   "edit is what produced the difference.")

    evidence_rows: list[dict] = []
    for rep in exercise_reports:
        evidence_rows.extend(rep["evidence_rows"])

    windows = {
        "before": {"start": iso(coverage_start), "end": iso(T)},
        "after": {"start": iso(T), "end": iso(after_end)},
        "sample_sessions": {"before": len(before_sample), "after": len(after_sample)},
        "routine_sessions": {"before": len(before_sample), "after": len(after_sample)},
        "samples": {
            "before": {"start": before_sample[0]["start_time"] if before_sample else None,
                       "end": before_sample[-1]["start_time"] if before_sample else None},
            "after": {"start": after_sample[0]["start_time"] if after_sample else None,
                      "end": after_sample[-1]["start_time"] if after_sample else None},
        },
    }
    report = {
        "schema": "evidence/1",
        "routine_id": routine_id,
        "routine_title": routine.get("title"),
        "boundary_at": iso(T),
        "previous_capture_at": previous_capture_at,
        "as_of": iso(A),
        "windows": windows,
        "change": {"count": change_count, "headline": change_headline},
        "exercises": exercise_reports,
        "excluded_exercises": excluded or [],
        "overall": {
            "verdict": overall_verdict,
            "label": overall_label,
            "headline": headline,
            "coverage": coverage,
            "affected_lifts": affected_total,
            "measured_lifts": measured_count,
            "too_early_lifts": too_early_count,
            "primary_template_id": primary["template_id"] if primary else None,
            "primary_title": primary["title"] if primary else None,
            "delta_pct": primary["e1rm"]["delta_pct"] if primary else None,
        },
        "adherence": {
            "sessions_before": len(before_all),
            "sessions_after": len(after_all),
            "weeks_before": round_half_up(before_weeks, 2),
            "weeks_after": round_half_up(after_weeks, 2),
            "sessions_per_week_before": rate_before,
            "sessions_per_week_after": rate_after,
        },
        "control": {
            "template_ids": [c["template_id"] for c in control["details"]],
            "titles": [c["title"] for c in control["details"]],
            "candidates": control["candidates"],
            "counts": {
                "candidates": len(control["candidates"]),
                "eligible": len(control["details"]),
                "descriptive_only": len(control["descriptive"]),
                "excluded": len(control["skipped"]),
            },
            "details": control["details"],
            "descriptive": control["descriptive"],
            "skipped": control["skipped"],
            "median_delta_pct": round_half_up(median([c["delta_pct"] for c in control["details"]]), 1)
            if control["details"] else None,
            "median_includes": (f"eligible control lifts only: at least {MIN_SESSIONS} eligible e1RM sessions "
                                f"on each side"),
            "similar_move_detected": similar,
            "note": control_note,
        },
        "caveats": caveats,
        "evidence": evidence_rows,
        "method": METHOD,
    }
    report["input_hash"] = content_hash(report)
    assert_clean_report(report)
    return report


def iter_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k in sorted(obj):
            yield from iter_strings(obj[k])
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from iter_strings(v)


def assert_clean_report(obj) -> None:
    for text in iter_strings(obj):
        assert_clean(text, "evidence report")
