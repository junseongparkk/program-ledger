"""Timeline reconstruction from workout history (``workout.routine_id``).

Hevy only returns the *current* routine. Workouts started from a routine carry
``routine_id``, so the structure a routine asked for in the past can be
reconstructed from what was actually performed:

* A session **signature** is the ordered list of exercises with their set count,
  set types and superset grouping. Loads and reps are deliberately excluded.
* A run of consecutive sessions with the same signature is one structural
  version.
* A boundary is only accepted when the new signature persists for a second
  session (or is the latest session), so a single odd session is not shown as a
  program change.
* Increasing weight or reps inside the same signature is **progression**, not a
  program change, and is reported on a separate lane.
"""
from __future__ import annotations

from .canonical import canonical_json, sha256_hex
from .format import fmt_num, occurrence_title, parse_ts, round_half_up

MIN_PERSIST_SESSIONS = 2
PROGRESSION_MIN_PCT = 0.5


def _keys(exs) -> list[tuple]:
    counts: dict[str, int] = {}
    out = []
    for ex in exs:
        tid = ex["exercise_template_id"]
        occ = counts.get(tid, 0)
        counts[tid] = occ + 1
        out.append((tid, occ))
    return out


def _signature_details(obj: dict) -> dict:
    """Hashable structural signature plus display data for a routine or workout."""
    exs = sorted(obj.get("exercises") or [], key=lambda e: e.get("index", 0))
    keys = _keys(exs)
    groups: dict = {}
    for key, ex in zip(keys, exs):
        sid = ex.get("superset_id")
        if sid is not None:
            groups.setdefault(sid, []).append(key)
    entries = []
    for key, ex in zip(keys, exs):
        sid = ex.get("superset_id")
        grp = tuple(groups[sid]) if sid is not None and len(groups.get(sid, [])) >= 2 else None
        set_types = tuple(s["type"] for s in sorted(ex.get("sets") or [], key=lambda s: s.get("index", 0)))
        entries.append({
            "key": key,
            "template_id": ex["exercise_template_id"],
            "title": ex.get("title") or ex["exercise_template_id"],
            "sets": len(set_types),
            "set_types": set_types,
            "superset": grp,
        })
    sig = tuple(
        (e["key"], e["sets"], e["set_types"], e["superset"]) for e in entries
    )
    return {"sig": sig, "entries": entries,
            "titles": {e["key"]: e["title"] for e in entries}}


def signature_of(obj: dict) -> tuple:
    """Structural signature tuple (order-sensitive, loads/reps excluded)."""
    return _signature_details(obj)["sig"]


def signature_hash(sig: tuple) -> str:
    parts = []
    for key, sets, set_types, superset in sig:
        parts.append({
            "key": list(key),
            "sets": sets,
            "set_types": list(set_types),
            "superset": [list(k) for k in superset] if superset else None,
        })
    return sha256_hex(canonical_json(parts))[:12]


def structure_view(obj: dict) -> list[dict]:
    """Display rows: exercise title, template id, set count, set types."""
    entries = _signature_details(obj)["entries"]
    return [{"title": e["title"], "template_id": e["template_id"], "sets": e["sets"],
             "set_types": list(e["set_types"])} for e in entries]


def _types_text(types) -> str:
    """Compact set-type summary: uniform types collapse to the type name."""
    counts: dict[str, int] = {}
    for t in types:
        counts[t] = counts.get(t, 0) + 1
    if not counts:
        return "n/a"
    if len(counts) == 1:
        return next(iter(counts))
    return ", ".join(f"{t} ×{n}" if n > 1 else t for t, n in sorted(counts.items()))


def _signature_diff(prev_details: dict, next_details: dict) -> list[dict]:
    """Human-readable structural difference between two signatures."""
    items: list[dict] = []
    prev_map = {e["key"]: e for e in prev_details["entries"]}
    next_map = {e["key"]: e for e in next_details["entries"]}
    prev_keys = [e["key"] for e in prev_details["entries"]]
    next_keys = [e["key"] for e in next_details["entries"]]

    for e in next_details["entries"]:
        if e["key"] not in prev_map:
            items.append({"kind": "exercise_added", "template_id": e["template_id"],
                          "title": e["title"],
                          "label": f"{e['title']}: added ({e['sets']} set{'s' if e['sets'] != 1 else ''})"})
    for e in prev_details["entries"]:
        if e["key"] not in next_map:
            items.append({"kind": "exercise_removed", "template_id": e["template_id"],
                          "title": e["title"],
                          "label": f"{e['title']}: removed (was {e['sets']} set{'s' if e['sets'] != 1 else ''})"})
    for e in next_details["entries"]:
        p = prev_map.get(e["key"])
        if p is None:
            continue
        if p["sets"] != e["sets"]:
            items.append({"kind": "sets_changed", "template_id": e["template_id"], "title": e["title"],
                          "label": f"{e['title']}: {p['sets']} → {e['sets']} sets"})
        if p["sets"] == e["sets"] and sorted(p["set_types"]) != sorted(e["set_types"]):
            items.append({"kind": "set_type_changed", "template_id": e["template_id"], "title": e["title"],
                          "label": f"{e['title']}: set types {_types_text(p['set_types'])} → "
                                   f"{_types_text(e['set_types'])}"})
        if p["superset"] != e["superset"]:
            def grp_text(grp, det):
                if not grp:
                    return "none"
                return " + ".join(det["titles"].get(k, k[0]) for k in grp)
            items.append({"kind": "superset_changed", "template_id": e["template_id"], "title": e["title"],
                          "label": f"{e['title']}: superset {grp_text(p['superset'], prev_details)} → "
                                   f"{grp_text(e['superset'], next_details)}"})
    common_prev = [k for k in prev_keys if k in next_map]
    common_next = [k for k in next_keys if k in prev_map]
    if common_prev != common_next:
        order = " → ".join(next_details["titles"].get(k, k[0]) for k in common_next)
        items.append({"kind": "exercise_reordered", "template_id": None, "title": None,
                      "label": f"Exercise order changed: {order}"})
    return items


def top_working_set(exercise: dict) -> dict | None:
    """Best eligible working set by Epley estimated 1RM.

    Eligibility: type normal or failure (warm-up and drop sets excluded),
    weight > 0, 1 <= reps <= 12.
    """
    best = None
    for s in exercise.get("sets") or []:
        if s.get("type") not in ("normal", "failure"):
            continue
        weight, reps = s.get("weight_kg"), s.get("reps")
        if weight is None or reps is None:
            continue
        if not (weight > 0 and 1 <= reps <= 12):
            continue
        e1rm = weight * (1 + reps / 30.0)
        cand = {"weight_kg": weight, "reps": reps, "e1rm": round_half_up(e1rm, 1)}
        if best is None or (cand["e1rm"], cand["weight_kg"], cand["reps"]) > (
                best["e1rm"], best["weight_kg"], best["reps"]):
            best = cand
    return best


def _find_exercise(workout: dict, template_id: str, occurrence: int = 0) -> dict | None:
    """Return the ``occurrence``-th exercise with this template id in a workout."""
    seen = 0
    for ex in sorted(workout.get("exercises") or [], key=lambda e: e.get("index", 0)):
        if ex["exercise_template_id"] == template_id:
            if seen == occurrence:
                return ex
            seen += 1
    return None


def analyze(routine_id: str, workouts: list[dict]) -> dict:
    """Reconstruct structural versions and progression from routine-linked workouts.

    ``workouts`` are canonical workouts; an optional ``deleted_at`` key marks
    workouts removed by a Hevy event.
    """
    sessions = [w for w in workouts
                if w.get("routine_id") == routine_id and not w.get("deleted_at")]
    sessions.sort(key=lambda w: (parse_ts(w["start_time"]), w["id"]))

    runs: list[dict] = []
    for w in sessions:
        details = _signature_details(w)
        if runs and runs[-1]["sig"] == details["sig"]:
            runs[-1]["sessions"].append(w)
        else:
            runs.append({"sig": details["sig"], "details": details, "sessions": [w]})

    versions: list[dict] = []
    transient: list[dict] = []
    last_accepted_sig = runs[0]["sig"] if runs else None
    last_accepted_details = runs[0]["details"] if runs else None
    for idx, run in enumerate(runs):
        first = run["sessions"][0]
        last_run = idx == len(runs) - 1
        entry = {
            "source": "reconstructed",
            "signature": signature_hash(run["sig"]),
            "structure": [
                {"title": e["title"], "template_id": e["template_id"], "sets": e["sets"],
                 "set_types": list(e["set_types"])} for e in run["details"]["entries"]
            ],
            "at": first["start_time"],
            "confidence": "high" if len(run["sessions"]) >= MIN_PERSIST_SESSIONS else "possible",
            "session_count": len(run["sessions"]),
            "session_ids": [w["id"] for w in run["sessions"]],
            "first_workout_id": first["id"],
            "last_session_at": run["sessions"][-1]["start_time"],
            "is_initial": idx == 0,
            "changes": [],
            "change_items": [],
        }
        if idx == 0:
            versions.append(entry)
            continue
        confirmed = len(run["sessions"]) >= MIN_PERSIST_SESSIONS or last_run
        if not confirmed:
            transient.append({"at": first["start_time"], "workout_id": first["id"],
                              "signature": entry["signature"],
                              "note": "Single session with a different structure; not shown as a change."})
            continue
        if run["sig"] == last_accepted_sig:
            # A one-off session changed and the structure then returned: same version.
            continue
        items = _signature_diff(last_accepted_details, run["details"])
        entry["change_items"] = items
        entry["changes"] = [i["label"] for i in items]
        versions.append(entry)
        last_accepted_sig = run["sig"]
        last_accepted_details = run["details"]

    # Progression lane: same structure, higher top working set than the previous session.
    progressions: list[dict] = []
    for idx in range(1, len(sessions)):
        prev_w, cur_w = sessions[idx - 1], sessions[idx]
        if signature_of(prev_w) != signature_of(cur_w):
            continue
        for key, ex in zip(_keys(cur_w.get("exercises") or []), cur_w.get("exercises") or []):
            tid, occurrence = key
            prev_ex = _find_exercise(prev_w, tid, occurrence)
            if prev_ex is None:
                continue
            before = top_working_set(prev_ex)
            after = top_working_set(ex)
            if not before or not after or before["e1rm"] <= 0:
                continue
            delta_pct = (after["e1rm"] - before["e1rm"]) / before["e1rm"] * 100.0
            if delta_pct >= PROGRESSION_MIN_PCT:
                title = occurrence_title(ex.get("title") or tid, occurrence)
                progressions.append({
                    "kind": "progression",
                    "at": cur_w["start_time"],
                    "workout_id": cur_w["id"],
                    "template_id": tid,
                    "occurrence": occurrence,
                    "title": title,
                    "from": before,
                    "to": after,
                    "e1rm_delta_pct": round_half_up(delta_pct, 1),
                    "label": (f"{title}: {fmt_num(before['weight_kg'])} kg × "
                              f"{fmt_num(before['reps'])} → {fmt_num(after['weight_kg'])} kg × "
                              f"{fmt_num(after['reps'])} (estimated 1RM "
                              f"{fmt_num(before['e1rm'])} → {fmt_num(after['e1rm'])} kg)"),
                })

    return {
        "routine_id": routine_id,
        "sessions_total": len(sessions),
        "versions": versions,
        "transient": transient,
        "progressions": progressions,
        "last_session_at": sessions[-1]["start_time"] if sessions else None,
        "last_signature": signature_hash(runs[-1]["sig"]) if runs else None,
    }
