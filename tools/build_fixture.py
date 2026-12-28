"""Build fixtures/sample_12week.json — a synthetic 12-week training log.

Deterministic (no randomness, no clock reads). It is shaped exactly like live
Hevy API payloads (routines, routine folders, exercise templates, workouts) so
the ingestion pipeline can be exercised offline, and it is clearly labelled as
sample data everywhere it appears.

Story inside the fixture (Push A):
  * Week 1 sessions (Oct 5-9)   : Bench 3 / OHP 3 / Cable Fly 3 / Dip 3
  * Oct 12 06:00Z  snapshot v1  : Dip replaced by Triceps Pushdown
  * Oct 26 06:00Z  snapshot v2  : Bench 3 -> 4 sets, rep target 8-12 -> 5-8,
                                  weight 80 -> 82.5 kg, rest 120 -> 90 s,
                                  a second pinned note
  * Dec 23 06:00Z  snapshot v3  : routine renamed, moved to another folder,
                                  Incline Dumbbell Press added, Cable Fly removed,
                                  OHP + Triceps Pushdown supersetted,
                                  Triceps reps target 12 -> 15
Workouts: Push Mon/Wed/Fri, Pull Tue/Thu, Legs Sat -> 72 sessions over 12 weeks.
"""
from __future__ import annotations

import json
import os
from datetime import date, timedelta

START_MONDAY = date(2026, 10, 5)
WEEKS = 12

# --------------------------------------------------------------------------- #
# Templates (synthetic ids; the Bench Press id matches the OpenAPI example)
# --------------------------------------------------------------------------- #
TEMPLATES = [
    ("05293BCA", "Bench Press (Barbell)", "weight_reps", "chest", ["triceps", "shoulders"], "barbell"),
    ("0F4A7B19", "Incline Dumbbell Press", "weight_reps", "chest", ["shoulders", "triceps"], "dumbbell"),
    ("3C9E2F41", "Overhead Press (Barbell)", "weight_reps", "shoulders", ["triceps"], "barbell"),
    ("8D21A6C3", "Cable Fly (Cable)", "weight_reps", "chest", ["shoulders"], "machine"),
    ("5E7B90D2", "Triceps Pushdown", "weight_reps", "triceps", [], "machine"),
    ("A1C4E7F9", "Dip (Bodyweight)", "bodyweight_reps", "chest", ["triceps", "shoulders"], "none"),
    ("B2D5F801", "Pull Up (Bodyweight)", "bodyweight_reps", "lats", ["biceps", "upper_back"], "none"),
    ("C3E60812", "Barbell Row", "weight_reps", "upper_back", ["lats", "biceps"], "barbell"),
    ("D4F71A23", "Face Pull", "weight_reps", "shoulders", ["upper_back"], "machine"),
    ("E5082B34", "Hammer Curl (Dumbbell)", "weight_reps", "biceps", ["forearms"], "dumbbell"),
    ("F6193C45", "Squat (Barbell)", "weight_reps", "quadriceps", ["glutes", "lower_back"], "barbell"),
    ("072A4D56", "Romanian Deadlift (Barbell)", "weight_reps", "hamstrings", ["glutes", "lower_back"], "barbell"),
    ("183B5E67", "Leg Press", "weight_reps", "quadriceps", ["glutes"], "machine"),
    ("3A5D7089", "Calf Raise", "weight_reps", "calves", [], "machine"),
]

TID = {title: tid for tid, title, *_ in TEMPLATES}

FOLDER_1 = {"id": 1, "index": 0, "title": "Upper Body",
            "updated_at": "2026-09-20T10:00:00Z", "created_at": "2026-09-20T10:00:00Z"}
FOLDER_2 = {"id": 2, "index": 1, "title": "Hypertrophy Block",
            "updated_at": "2026-12-22T18:00:00Z", "created_at": "2026-12-22T18:00:00Z"}


def rset(i, weight=None, reps=None, rep_range=None, set_type="normal"):
    return {"index": i, "type": set_type, "weight_kg": weight, "reps": reps,
            "rep_range": rep_range, "distance_meters": None, "duration_seconds": None,
            "custom_metric": None}


def wset(i, weight=None, reps=None, rpe=None, set_type="normal"):
    return {"index": i, "type": set_type, "weight_kg": weight, "reps": reps,
            "distance_meters": None, "duration_seconds": None, "rpe": rpe, "custom_metric": None}


def rex(i, title, sets, rest=None, superset_id=None, pinned=None, legacy_notes=None):
    return {"index": i, "title": title, "rest_seconds": rest,
            "notes": legacy_notes, "pinned_notes": pinned or [],
            "exercise_template_id": TID[title], "superset_id": superset_id, "sets": sets}


def note(nid, content, created_at):
    return {"id": nid, "content": content, "created_at": created_at}


# --------------------------------------------------------------------------- #
# Routines
# --------------------------------------------------------------------------- #
def push_v1():
    rr = {"start": 8, "end": 12}
    return {
        "id": "pl-push-a", "title": "Push A", "folder_id": 1,
        "updated_at": "2026-10-12T05:10:00Z", "created_at": "2026-09-20T10:05:00Z",
        "exercises": [
            rex(0, "Bench Press (Barbell)", [rset(i, 80, None, rr) for i in range(3)], rest=120,
                pinned=[note("pn-a1", "Elbows tucked", "2026-09-20T10:06:00Z")],
                legacy_notes="Elbows tucked"),
            rex(1, "Overhead Press (Barbell)", [rset(i, 45, 8) for i in range(3)], rest=90),
            rex(2, "Cable Fly (Cable)", [rset(i, 20, 12, {"start": 12, "end": 15}) for i in range(3)], rest=60),
            rex(3, "Triceps Pushdown", [rset(i, 25, 12) for i in range(3)], rest=60),
        ],
    }


def push_v2():
    rr = {"start": 5, "end": 8}
    return {
        "id": "pl-push-a", "title": "Push A", "folder_id": 1,
        "updated_at": "2026-10-26T05:40:00Z", "created_at": "2026-09-20T10:05:00Z",
        "exercises": [
            rex(0, "Bench Press (Barbell)", [rset(i, 82.5, None, rr) for i in range(4)], rest=90,
                pinned=[note("pn-b1", "Elbows tucked", "2026-10-26T05:39:00Z"),
                        note("pn-b2", "Pause on the chest", "2026-10-26T05:39:00Z")],
                legacy_notes="Elbows tucked\nPause on the chest"),
            rex(1, "Overhead Press (Barbell)", [rset(i, 45, 8) for i in range(3)], rest=90),
            rex(2, "Cable Fly (Cable)", [rset(i, 20, 12, {"start": 12, "end": 15}) for i in range(3)], rest=60),
            rex(3, "Triceps Pushdown", [rset(i, 25, 12) for i in range(3)], rest=60),
        ],
    }


def push_v3():
    rr = {"start": 5, "end": 8}
    return {
        "id": "pl-push-a", "title": "Push A · Hypertrophy Block", "folder_id": 2,
        "updated_at": "2026-12-23T05:30:00Z", "created_at": "2026-09-20T10:05:00Z",
        "exercises": [
            rex(0, "Bench Press (Barbell)", [rset(i, 82.5, None, rr) for i in range(4)], rest=90,
                pinned=[note("pn-c1", "Elbows tucked", "2026-12-23T05:29:00Z"),
                        note("pn-c2", "Pause on the chest", "2026-12-23T05:29:00Z")]),
            rex(1, "Incline Dumbbell Press", [rset(i, 30, None, {"start": 8, "end": 12}) for i in range(3)], rest=90),
            rex(2, "Overhead Press (Barbell)", [rset(i, 45, 8) for i in range(3)], rest=90, superset_id=0),
            rex(3, "Triceps Pushdown", [rset(i, 25, 15) for i in range(3)], rest=60, superset_id=0),
        ],
    }


def pull_v1():
    return {
        "id": "pl-pull-a", "title": "Pull A", "folder_id": 1,
        "updated_at": "2026-10-05T12:00:00Z", "created_at": "2026-09-20T10:20:00Z",
        "exercises": [
            rex(0, "Pull Up (Bodyweight)", [rset(i, None, 8) for i in range(3)], rest=120),
            rex(1, "Barbell Row", [rset(i, 60, 10) for i in range(3)], rest=90),
            rex(2, "Face Pull", [rset(i, 25, 15) for i in range(3)], rest=60),
            rex(3, "Hammer Curl (Dumbbell)", [rset(i, 14, 12) for i in range(3)], rest=60),
        ],
    }


def legs_v1():
    return {
        "id": "pl-legs-a", "title": "Legs A", "folder_id": 1,
        "updated_at": "2026-10-05T12:05:00Z", "created_at": "2026-09-20T10:30:00Z",
        "exercises": [
            rex(0, "Squat (Barbell)", [rset(i, 100, None, {"start": 5, "end": 8}) for i in range(3)], rest=180),
            rex(1, "Romanian Deadlift (Barbell)", [rset(i, 80, 10) for i in range(3)], rest=120),
            rex(2, "Leg Press", [rset(i, 120, 12) for i in range(3)], rest=90),
            rex(3, "Calf Raise", [rset(i, 60, 15) for i in range(3)], rest=60),
        ],
    }


# --------------------------------------------------------------------------- #
# Workouts
# --------------------------------------------------------------------------- #
def wex(i, title, sets, superset_id=None):
    return {"index": i, "title": title, "notes": None, "pinned_notes": [],
            "exercise_template_id": TID[title], "superset_id": superset_id, "sets": sets}


def make_workout(wid, title, routine_id, day: date, exercises):
    d = day.isoformat()
    return {
        "id": wid, "title": title, "routine_id": routine_id, "description": None,
        "start_time": f"{d}T09:00:00Z", "end_time": f"{d}T09:50:00Z",
        "updated_at": f"{d}T09:52:00Z", "created_at": f"{d}T09:00:00Z",
        "media": [], "exercises": exercises,
    }


def sets_from(spec, rpes=None):
    """spec: list of (weight, reps) -> workout sets, optional RPE per set."""
    out = []
    for i, (w, r) in enumerate(spec):
        out.append(wset(i, w, r, (rpes[i] if rpes else None)))
    return out


# --- Push A --------------------------------------------------------------- #
def push_session(week: int, slot: int) -> dict:
    day = START_MONDAY + timedelta(days=7 * week + slot * 2)  # Mon, Wed, Fri
    wid = f"push-{day.isoformat()}"
    if week == 0:
        # Pre-snapshot structure: Dip instead of Triceps Pushdown.
        bench = [[(75, 10), (75, 10), (75, 9)], [(75, 10), (75, 10), (75, 10)], [(75, 11), (75, 10), (75, 10)]][slot]
        ohp = [[(40, 10), (40, 10), (40, 9)], [(40, 10), (40, 9), (40, 9)], [(40, 10), (40, 10), (40, 9)]][slot]
        fly = [[(18, 14), (18, 13), (18, 12)], [(18, 14), (18, 14), (18, 13)], [(18, 15), (18, 14), (18, 13)]][slot]
        dip = [[(None, 10), (None, 9), (None, 9)], [(None, 10), (None, 10), (None, 9)], [(None, 11), (None, 10), (None, 10)]][slot]
        return make_workout(wid, "Push A", "pl-push-a", day, [
            wex(0, "Bench Press (Barbell)", sets_from(bench, [8, 8.5, 9])),
            wex(1, "Overhead Press (Barbell)", sets_from(ohp, [8, 8.5, 8.5])),
            wex(2, "Cable Fly (Cable)", sets_from(fly)),
            wex(3, "Dip (Bodyweight)", sets_from(dip)),
        ])
    if week in (1, 2):
        s = slot if week == 1 else 3 + slot
        bench = [[(80, 10), (80, 10), (80, 8)], [(80, 10), (80, 10), (80, 9)], [(80, 10), (80, 10), (80, 9)],
                 [(80, 11), (80, 10), (80, 10)], [(80, 11), (80, 11), (80, 9)], [(80, 11), (80, 11), (80, 10)]][s]
        ohp = [[(45, 10), (45, 10), (45, 9)], [(45, 10), (45, 10), (45, 10)], [(45, 10), (45, 10), (45, 9)],
               [(45, 10), (45, 10), (45, 10)], [(45, 10), (45, 10), (45, 9)], [(45, 11), (45, 10), (45, 10)]][s]
        fly = [[(20, 12), (20, 12), (20, 11)], [(20, 12), (20, 12), (20, 12)], [(20, 12), (20, 11), (20, 11)],
               [(20, 12), (20, 12), (20, 12)], [(20, 12), (20, 12), (20, 11)], [(20, 12), (20, 12), (20, 12)]][s]
        tri = [[(25, 12), (25, 12), (25, 11)], [(25, 12), (25, 12), (25, 12)], [(25, 12), (25, 12), (25, 11)],
               [(25, 12), (25, 12), (25, 12)], [(25, 12), (25, 12), (25, 11)], [(25, 12), (25, 12), (25, 12)]][s]
        return make_workout(wid, "Push A", "pl-push-a", day, [
            wex(0, "Bench Press (Barbell)", sets_from(bench, [8.5, 8.5, 9])),
            wex(1, "Overhead Press (Barbell)", sets_from(ohp, [8, 8.5, 8.5])),
            wex(2, "Cable Fly (Cable)", sets_from(fly)),
            wex(3, "Triceps Pushdown", sets_from(tri)),
        ])

    if week <= 10:
        a = (week - 3) * 3 + slot  # 0..23 after the v2 snapshot
        fixed = {
            0: [[(87.5, 8), (85, 8), (85, 7), (82.5, 7)], [(87.5, 8), (87.5, 7), (85, 7), (82.5, 6)],
                [(90, 7), (87.5, 7), (85, 6), (82.5, 6)], [(90, 8), (87.5, 7), (85, 7), (85, 6)],
                [(92.5, 7), (90, 7), (87.5, 6), (85, 6)], [(92.5, 7), (90, 7), (90, 6), (87.5, 6)]],
        }
        if a < 6:
            bench = fixed[0][a]
        else:
            # Slow wave after the first two weeks; same 4-set structure.
            cycle = [
                [(92.5, 8), (90, 7), (87.5, 7), (85, 6)],
                [(92.5, 8), (92.5, 7), (90, 7), (87.5, 6)],
                [(95, 7), (92.5, 7), (90, 6), (87.5, 6)],
                [(95, 7), (92.5, 7), (92.5, 6), (90, 6)],
                [(95, 8), (92.5, 7), (90, 7), (90, 6)],
                [(95, 8), (95, 7), (92.5, 7), (90, 6)],
            ]
            bench = cycle[(a - 6) % len(cycle)]
        # OHP: 45 kg through week 6, then 47.5 kg
        w_ohp = 45 if week <= 6 else 47.5
        ohp = [(w_ohp, 10), (w_ohp, 10), (w_ohp, 9 if (a % 3 != 1) else 10)]
        w_fly = 20 if week <= 6 else 22.5
        fly = [(w_fly, 12), (w_fly, 12), (w_fly, 11 if (a % 2 == 0) else 12)]
        w_tri = 25 if week <= 6 else 27.5
        tri = [(w_tri, 12), (w_tri, 12), (w_tri, 12 if (a % 2 == 0) else 11)]
        return make_workout(wid, "Push A", "pl-push-a", day, [
            wex(0, "Bench Press (Barbell)", sets_from(bench, [8, 8.5, 8.5, 9])),
            wex(1, "Overhead Press (Barbell)", sets_from(ohp, [8, 8.5, 8.5])),
            wex(2, "Cable Fly (Cable)", sets_from(fly)),
            wex(3, "Triceps Pushdown", sets_from(tri)),
        ])

    # Week 11 (Dec 21 / 23 / 25). The v3 snapshot is captured Dec 23 06:00Z,
    # so Monday Dec 21 still follows the v2 structure.
    if week == 11 and slot == 0:
        bench = [(95, 8), (92.5, 7), (90, 7), (90, 6)]
        return make_workout(wid, "Push A", "pl-push-a", day, [
            wex(0, "Bench Press (Barbell)", sets_from(bench, [8, 8.5, 8.5, 9])),
            wex(1, "Overhead Press (Barbell)", sets_from([(47.5, 10), (47.5, 10), (47.5, 9)], [8.5, 8.5, 9])),
            wex(2, "Cable Fly (Cable)", sets_from([(22.5, 12), (22.5, 12), (22.5, 12)])),
            wex(3, "Triceps Pushdown", sets_from([(27.5, 12), (27.5, 12), (27.5, 12)])),
        ])
    # v3 structure: Bench, Incline DB Press, OHP + Triceps as a superset.
    first = slot == 1
    if first:
        bench = [(95, 8), (92.5, 8), (92.5, 7), (90, 6)]
        inc = [(30, 10), (30, 10), (30, 9)]
        ohp = [(47.5, 9), (47.5, 9), (47.5, 8)]
        tri = [(27.5, 15), (27.5, 14), (27.5, 13)]
    else:
        bench = [(95, 8), (95, 7), (92.5, 7), (90, 6)]
        inc = [(30, 11), (30, 10), (30, 10)]
        ohp = [(47.5, 9), (47.5, 9), (47.5, 9)]
        tri = [(27.5, 15), (27.5, 15), (27.5, 14)]
    return make_workout(wid, "Push A · Hypertrophy Block", "pl-push-a", day, [
        wex(0, "Bench Press (Barbell)", sets_from(bench, [8.5, 8.5, 9, 9])),
        wex(1, "Incline Dumbbell Press", sets_from(inc, [8, 8.5, 8.5])),
        wex(2, "Overhead Press (Barbell)", sets_from(ohp, [8.5, 9, 9]), superset_id=0),
        wex(3, "Triceps Pushdown", sets_from(tri), superset_id=0),
    ])


def pull_session(week: int, slot: int) -> dict:
    day = START_MONDAY + timedelta(days=7 * week + 1 + slot * 2)  # Tue, Thu
    wid = f"pull-{day.isoformat()}"
    block = week // 3  # weight step every 3 weeks
    row = 60 + block * 2.5
    face = 25 + block * 1.25
    curl = 14 + block * 1.0
    pull_reps = 8 + (1 if week >= 6 else 0)
    return make_workout(wid, "Pull A", "pl-pull-a", day, [
        wex(0, "Pull Up (Bodyweight)", sets_from([(None, pull_reps + (1 if slot == 1 else 0)),
                                                  (None, pull_reps), (None, pull_reps - 1)])),
        wex(1, "Barbell Row", sets_from([(row, 10), (row, 10), (row, 9 if slot == 0 else 10)])),
        wex(2, "Face Pull", sets_from([(face, 15), (face, 15), (face, 14)])),
        wex(3, "Hammer Curl (Dumbbell)", sets_from([(curl, 12), (curl, 12), (curl, 11)])),
    ])


def legs_session(week: int) -> dict:
    day = START_MONDAY + timedelta(days=7 * week + 5)  # Saturday
    wid = f"legs-{day.isoformat()}"
    block = week // 3
    squat = 100 + block * 2.5
    rdl = 80 + block * 2.5
    press = 120 + block * 5
    calf = 60 + block * 2.5
    return make_workout(wid, "Legs A", "pl-legs-a", day, [
        wex(0, "Squat (Barbell)", sets_from([(squat, 8), (squat, 8), (squat, 7)])),
        wex(1, "Romanian Deadlift (Barbell)", sets_from([(rdl, 10), (rdl, 10), (rdl, 10)])),
        wex(2, "Leg Press", sets_from([(press, 12), (press, 12), (press, 11)])),
        wex(3, "Calf Raise", sets_from([(calf, 15), (calf, 15), (calf, 15)])),
    ])


def build_fixture() -> dict:
    workouts = []
    for week in range(WEEKS):
        for slot in range(3):
            workouts.append(push_session(week, slot))
        for slot in range(2):
            workouts.append(pull_session(week, slot))
        workouts.append(legs_session(week))
    workouts.sort(key=lambda w: (w["start_time"], w["id"]))
    templates = [
        {"id": tid, "title": title, "type": etype, "primary_muscle_group": primary,
         "secondary_muscle_groups": secondary, "equipment": equipment, "is_custom": False,
         "thumbnail_url": None}
        for tid, title, etype, primary, secondary, equipment in TEMPLATES
    ]
    return {
        "meta": {
            "label": "Sample data",
            "title": "Sample 12-week training log",
            "as_of": "2026-12-27T12:00:00Z",
            "start": START_MONDAY.isoformat(),
            "weeks": WEEKS,
            "note": "Synthetic training log for the demo. No real person's data.",
        },
        "profile": {"id": "sample-user", "username": "sample_lifter", "name": "Sample Lifter",
                    "url": "https://hevy.com/user/sample_lifter", "weight_unit": "kg",
                    "distance_unit": "kilometers", "is_pro": False},
        "folders": [FOLDER_1, FOLDER_2],
        "templates": templates,
        "syncs": [
            {"at": "2026-10-12T06:00:00Z", "folders": [FOLDER_1],
             "routines": [push_v1(), pull_v1(), legs_v1()]},
            {"at": "2026-10-26T06:00:00Z", "folders": [FOLDER_1],
             "routines": [push_v2(), pull_v1(), legs_v1()]},
            {"at": "2026-12-23T06:00:00Z", "folders": [FOLDER_1, FOLDER_2],
             "routines": [push_v3(), pull_v1(), legs_v1()]},
        ],
        "workouts": workouts,
    }


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(here, "..", "fixtures", "sample_12week.json")
    data = build_fixture()
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
    print(f"wrote {os.path.relpath(out)}: {len(data['workouts'])} workouts, "
          f"{len(data['syncs'])} syncs, {len(data['templates'])} templates")


if __name__ == "__main__":
    main()
