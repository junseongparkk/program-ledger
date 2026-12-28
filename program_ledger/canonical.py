"""Canonical JSON and SHA-256 snapshot identity.

The normalised shapes are a schema-aligned canonical representation of the fields used by the ledger (Hevy Public API, OpenAPI 0.0.1):

* Routine  -> ``id, title, folder_id, exercises[index, title, exercise_template_id,
  superset_id, rest_seconds, pinned_notes[content], sets[index, type, weight_kg,
  reps, rep_range{start,end}, distance_meters, duration_seconds, custom_metric]]``
* Workout  -> ``id, title, routine_id, description, start_time, end_time,
  exercises[... sets[index, type, weight_kg, reps, distance_meters,
  duration_seconds, rpe, custom_metric]]``. ``media`` is never stored.

Rules
-----
* Object keys are sorted by Unicode code point (``json.dumps(sort_keys=True)``).
  Array order is meaningful (exercise order, set order) and is preserved.
* Missing fields and ``null`` normalise to the same value (``null``).
* Numbers must be finite. NaN / Infinity raise ``CanonicalError`` (fail closed).
  Values are rounded to 0.001 with round-half-up; integral values are stored as
  integers and ``-0`` becomes ``0``. Numeric strings are parsed defensively.
* Strings are NFC-normalised and trimmed. Empty string and ``null`` stay distinct.
* Volatile fields are excluded: ``updated_at``, ``created_at``,
  ``pinned_notes[].id`` and ``pinned_notes[].created_at`` (Hevy recreates note IDs
  on every routine update), the deprecated merged ``notes`` string, ``media``.
* ``v`` (schema version) is part of the hashed payload so future rule changes
  produce a different hash namespace.
"""
from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .format import iso, parse_ts

SCHEMA_VERSION = 1

SET_TYPES = ("normal", "warmup", "dropset", "failure")

_QUANT = Decimal("0.001")


class CanonicalError(ValueError):
    """Input cannot be represented as a canonical routine/workout."""


# --------------------------------------------------------------------------- #
# Scalar normalisers
# --------------------------------------------------------------------------- #

def _text(value, field: str, *, required: bool = False):
    if value is None:
        if required:
            raise CanonicalError(f"{field} is required")
        return None
    if not isinstance(value, str):
        raise CanonicalError(f"{field} must be a string, got {type(value).__name__}")
    return unicodedata.normalize("NFC", value).strip()


def _num(value, field: str):
    """Finite number or None. Fails closed on NaN/Infinity and non-numeric input."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise CanonicalError(f"{field} must be a number, got a boolean")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CanonicalError(f"{field} is not finite ({value!r})")
        d = Decimal(str(value))
    elif isinstance(value, str):
        text = value.strip()
        if text == "":
            return None
        try:
            d = Decimal(text)
        except InvalidOperation as exc:
            raise CanonicalError(f"{field} is not a number: {value!r}") from exc
        if not d.is_finite():
            raise CanonicalError(f"{field} is not finite ({value!r})")
    elif isinstance(value, Decimal):
        if not value.is_finite():
            raise CanonicalError(f"{field} is not finite ({value!r})")
        d = value
    else:
        raise CanonicalError(f"{field} must be a number, got {type(value).__name__}")

    q = d.quantize(_QUANT, rounding=ROUND_HALF_UP)
    if q == 0:
        return 0
    if q == q.to_integral_value():
        return int(q)
    return float(q)


def _int(value, field: str):
    n = _num(value, field)
    if n is None:
        return None
    if isinstance(n, float) and n != int(n):
        raise CanonicalError(f"{field} must be a whole number, got {value!r}")
    return int(n)


def _bool(value, field: str):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    raise CanonicalError(f"{field} must be a boolean")


def _list(value, field: str):
    if value is None:
        return []
    if not isinstance(value, list):
        raise CanonicalError(f"{field} must be an array")
    return value


def _dict(value, field: str):
    if not isinstance(value, dict):
        raise CanonicalError(f"{field} must be an object")
    return value


def _order_index(item: dict, position: int, field: str) -> int:
    idx = _int(item.get("index"), field)
    return position if idx is None else idx


def _pinned_contents(ex: dict, field: str) -> list:
    """pinned_notes[].content, with the deprecated merged ``notes`` as fallback.

    Hevy recreates note IDs on every routine update, so only the text survives
    into the canonical form. The legacy ``notes`` string is used only when
    ``pinned_notes`` is absent, null, or empty.
    """
    raw_notes = ex.get("pinned_notes")
    contents: list[str] = []
    if raw_notes is not None:
        for i, note in enumerate(_list(raw_notes, f"{field}.pinned_notes")):
            note = _dict(note, f"{field}.pinned_notes[{i}]")
            content = _text(note.get("content"), f"{field}.pinned_notes[{i}].content", required=True)
            contents.append(content)
    if not contents:
        legacy = _text(ex.get("notes"), f"{field}.notes")
        if legacy:
            contents = [legacy]
    return contents


# --------------------------------------------------------------------------- #
# Routine / folder / template normalisers (Hevy API shapes)
# --------------------------------------------------------------------------- #

def _normalize_rep_range(value, field: str):
    if value is None:
        return None
    d = _dict(value, field)
    start = _num(d.get("start"), f"{field}.start")
    end = _num(d.get("end"), f"{field}.end")
    if start is None and end is None:
        return None
    return {"start": start, "end": end}


def _normalize_set(raw: dict, field: str, *, workout: bool) -> dict:
    set_type = _text(raw.get("type"), f"{field}.type")
    if set_type is None:
        set_type = "normal"
    if set_type not in SET_TYPES:
        raise CanonicalError(f"{field}.type is not a Hevy set type: {set_type!r}")
    out = {
        "index": 0,  # assigned after sorting
        "type": set_type,
        "weight_kg": _num(raw.get("weight_kg"), f"{field}.weight_kg"),
        "reps": _num(raw.get("reps"), f"{field}.reps"),
        "distance_meters": _num(raw.get("distance_meters"), f"{field}.distance_meters"),
        "duration_seconds": _num(raw.get("duration_seconds"), f"{field}.duration_seconds"),
        "custom_metric": _num(raw.get("custom_metric"), f"{field}.custom_metric"),
    }
    if workout:
        out["rpe"] = _num(raw.get("rpe"), f"{field}.rpe")
    else:
        out["rep_range"] = _normalize_rep_range(raw.get("rep_range"), f"{field}.rep_range")
    return out


def _normalize_exercise(raw: dict, field: str, *, workout: bool) -> dict:
    template_id = _text(raw.get("exercise_template_id"), f"{field}.exercise_template_id", required=True)
    if not template_id:
        raise CanonicalError(f"{field}.exercise_template_id is empty")
    out = {
        "index": 0,
        "title": _text(raw.get("title"), f"{field}.title", required=True),
        "exercise_template_id": template_id,
        "superset_id": _num(raw.get("superset_id"), f"{field}.superset_id"),
        "pinned_notes": _pinned_contents(raw, field),
    }
    if not workout:
        out["rest_seconds"] = _int(raw.get("rest_seconds"), f"{field}.rest_seconds")
    out["sets"] = [
        _normalize_set(_dict(s, f"{field}.sets[{i}]"), f"{field}.sets[{i}]", workout=workout)
        for i, s in enumerate(_list(raw.get("sets"), f"{field}.sets"))
    ]
    return out


def _ordered_exercises(raw_exercises, field: str, *, workout: bool) -> list:
    """Normalise exercises and sets, ordering them by Hevy's ``index`` (dense 0..n-1 out)."""
    entries = []
    for i, raw_ex in enumerate(raw_exercises):
        ex_dict = _dict(raw_ex, f"{field}[{i}]")
        ex_key = _order_index(ex_dict, i, f"{field}[{i}].index")
        ex = _normalize_exercise(ex_dict, f"{field}[{i}]", workout=workout)
        raw_sets = _list(ex_dict.get("sets"), f"{field}[{i}].sets")
        set_entries = []
        for j, raw_set in enumerate(raw_sets):
            set_dict = _dict(raw_set, f"{field}[{i}].sets[{j}]")
            set_key = _order_index(set_dict, j, f"{field}[{i}].sets[{j}].index")
            set_entries.append((set_key, j, ex["sets"][j]))
        set_entries.sort(key=lambda t: (t[0], t[1]))
        ex["sets"] = [t[2] for t in set_entries]
        for j, s in enumerate(ex["sets"]):
            s["index"] = j
        entries.append((ex_key, i, ex))
    entries.sort(key=lambda t: (t[0], t[1]))
    ordered = [t[2] for t in entries]
    for i, ex in enumerate(ordered):
        ex["index"] = i
    return ordered


def normalize_routine(raw) -> dict:
    """Return the canonical routine object (the hash input)."""
    raw = _dict(raw, "routine")
    routine_id = _text(raw.get("id"), "routine.id", required=True)
    if not routine_id:
        raise CanonicalError("routine.id is empty")
    raw_exercises = _list(raw.get("exercises"), "routine.exercises")
    ordered = _ordered_exercises(raw_exercises, "routine.exercises", workout=False)
    return {
        "v": SCHEMA_VERSION,
        "type": "routine",
        "id": routine_id,
        "title": _text(raw.get("title"), "routine.title", required=True),
        "folder_id": _num(raw.get("folder_id"), "routine.folder_id"),
        "exercises": ordered,
    }


def normalize_workout(raw) -> dict:
    """Canonical workout content (``media``, ``updated_at`` and ``created_at`` excluded)."""
    raw = _dict(raw, "workout")
    workout_id = _text(raw.get("id"), "workout.id", required=True)
    if not workout_id:
        raise CanonicalError("workout.id is empty")
    try:
        start = iso(parse_ts(raw.get("start_time")))
        end = iso(parse_ts(raw.get("end_time")))
    except ValueError as exc:
        raise CanonicalError(f"workout {workout_id}: {exc}") from exc
    raw_exercises = _list(raw.get("exercises"), "workout.exercises")
    ordered = _ordered_exercises(raw_exercises, "workout.exercises", workout=True)
    return {
        "v": SCHEMA_VERSION,
        "type": "workout",
        "id": workout_id,
        "routine_id": _text(raw.get("routine_id"), "workout.routine_id"),
        "title": _text(raw.get("title"), "workout.title"),
        "description": _text(raw.get("description"), "workout.description"),
        "start_time": start,
        "end_time": end,
        "exercises": ordered,
    }


def normalize_folder(raw) -> dict:
    raw = _dict(raw, "folder")
    folder_id = _num(raw.get("id"), "folder.id")
    if folder_id is None:
        raise CanonicalError("folder.id is required")
    return {
        "v": SCHEMA_VERSION,
        "type": "folder",
        "id": folder_id,
        "title": _text(raw.get("title"), "folder.title", required=True),
    }


def normalize_template(raw) -> dict:
    raw = _dict(raw, "template")
    template_id = _text(raw.get("id"), "template.id", required=True)
    return {
        "v": SCHEMA_VERSION,
        "type": "exercise_template",
        "id": template_id,
        "title": _text(raw.get("title"), "template.title", required=True),
        "exercise_type": _text(raw.get("type"), "template.type"),
        "primary_muscle_group": _text(raw.get("primary_muscle_group"), "template.primary_muscle_group"),
        "secondary_muscle_groups": sorted(
            t for t in (_text(x, "template.secondary_muscle_groups[]") for x in
                        _list(raw.get("secondary_muscle_groups"), "template.secondary_muscle_groups"))
            if t is not None
        ),
        "equipment": _text(raw.get("equipment"), "template.equipment"),
        "is_custom": _bool(raw.get("is_custom"), "template.is_custom"),
    }


# --------------------------------------------------------------------------- #
# Canonical JSON + hashing
# --------------------------------------------------------------------------- #

def canonical_json(obj) -> str:
    """Deterministic JSON: sorted keys, no whitespace, UTF-8 text, no NaN/Infinity."""
    try:
        return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except ValueError as exc:
        raise CanonicalError(f"value is not canonical JSON: {exc}") from exc


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def content_hash(obj) -> str:
    """SHA-256 (lowercase hex, 64 chars) of the canonical JSON of ``obj``."""
    return sha256_hex(canonical_json(obj))


def short_hash(digest: str, length: int = 8) -> str:
    return digest[:length]


def strict_json_loads(text: str):
    """json.loads that rejects NaN / Infinity instead of silently accepting them."""
    def _reject(token: str):
        raise CanonicalError(f"non-finite JSON number: {token}")
    try:
        return json.loads(text, parse_constant=_reject)
    except json.JSONDecodeError as exc:
        raise CanonicalError(f"invalid JSON: {exc}") from exc
