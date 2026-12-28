"""Deterministic routine diff engine.

``diff_routines(prev, next) -> list[Change]`` compares two canonical routines
(see ``canonical.normalize_routine``) and returns the ordered list of changes.

Design notes
------------
* Exercises are matched by a unique key: ``exercise_template_id`` plus an
  occurrence ordinal for repeated templates. A key present in both versions is
  the same exercise, so additions, removals and re-orderings are separated
  cleanly from target edits.
* Re-ordering is reported for the minimal set of exercises that moved (those
  outside a Longest Increasing Subsequence of matched positions).
* Supersets are compared by group membership, never by the arbitrary
  ``superset_id`` number.
* Pinned notes are compared by their text only (Hevy recreates note IDs on
  every routine update).
* The engine only ever sees routine *targets*. Performed weights and reps live
  in workouts; increases there are *progression*, which the reconstruction and
  evidence modules track separately. Performed data can never produce a
  program change here.
"""
from __future__ import annotations

import bisect

from .canonical import canonical_json, normalize_routine, sha256_hex
from .format import fmt_num, occurrence_title

# significance per Hevy-relevant change kind
MINOR_KINDS = {
    "routine_renamed",
    "folder_moved",
    "exercise_title_changed",
    "set_type_changed",
    "rest_changed",
    "note_added",
    "note_removed",
    "note_changed",
}
MAJOR_KINDS = {
    "exercise_added",
    "exercise_removed",
    "exercise_reordered",
    "superset_changed",
    "sets_added",
    "sets_removed",
    "weight_target_changed",
    "reps_target_changed",
    "rep_range_changed",
    "distance_target_changed",
    "duration_target_changed",
    "custom_metric_changed",
    "set_field_changed",
}

# Change kinds that alter what an exercise asks for -> used by the evidence card.
# Structural-only edits (rename, folder, notes, order) do not by themselves make
# an exercise "affected".
AFFECTING_KINDS = {
    "exercise_added",
    "sets_added",
    "sets_removed",
    "set_type_changed",
    "weight_target_changed",
    "reps_target_changed",
    "rep_range_changed",
    "rest_changed",
    "distance_target_changed",
    "duration_target_changed",
    "custom_metric_changed",
    "superset_changed",
}

_SET_FIELDS = [
    ("type", "set_type_changed", "set type"),
    ("weight_kg", "weight_target_changed", "weight target"),
    ("reps", "reps_target_changed", "reps target"),
    ("rep_range", "rep_range_changed", "rep target"),
    ("distance_meters", "distance_target_changed", "distance target"),
    ("duration_seconds", "duration_target_changed", "duration target"),
    ("custom_metric", "custom_metric_changed", "custom metric"),
]


def _exercise_keys(exercises) -> list[tuple]:
    """Unique alignment key per exercise: (template_id, occurrence)."""
    counts: dict[str, int] = {}
    keys = []
    for ex in exercises:
        tid = ex["exercise_template_id"]
        occ = counts.get(tid, 0)
        counts[tid] = occ + 1
        keys.append((tid, occ))
    return keys


# --- alignment ------------------------------------------------------------- #
# Keys are unique per routine ((template_id, occurrence)), so a key present in
# both versions is the same exercise. Matching by key (rather than by a single
# LCS) keeps a moved exercise reported as a re-order, never as remove + add.


def _lis_member_indices(seq) -> set[int]:
    """Indices of one longest strictly increasing subsequence (deterministic)."""
    if not seq:
        return set()
    tails: list = []
    tail_idx: list[int] = []
    prev = [-1] * len(seq)
    for k, value in enumerate(seq):
        pos = bisect.bisect_left(tails, value)
        if pos == len(tails):
            tails.append(value)
            tail_idx.append(k)
        else:
            tails[pos] = value
            tail_idx[pos] = k
        prev[k] = tail_idx[pos - 1] if pos > 0 else -1
    out = set()
    k = tail_idx[-1]
    while k != -1:
        out.add(k)
        k = prev[k]
    return out


def _superset_groups(exercises, keys) -> dict[tuple, list | None]:
    """key -> list of member keys when in a superset, else None (membership, not ID)."""
    groups: dict[tuple, list] = {}
    for key, ex in zip(keys, exercises):
        sid = ex.get("superset_id")
        if sid is not None:
            groups.setdefault(sid, []).append(key)
    out: dict[tuple, list | None] = {}
    for key, ex in zip(keys, exercises):
        sid = ex.get("superset_id")
        if sid is None:
            out[key] = None
        else:
            members = groups[sid]
            # A superset needs at least two exercises to mean anything.
            out[key] = list(members) if len(members) >= 2 else None
    return out


def _range_text(r) -> str:
    if r is None:
        return "n/a"
    start, end = r.get("start"), r.get("end")
    if start is not None and end is not None:
        return f"{fmt_num(start)}–{fmt_num(end)}"
    if start is not None:
        return f"{fmt_num(start)}+"
    if end is not None:
        return f"up to {fmt_num(end)}"
    return "n/a"


def _field_text(field: str, value) -> str:
    if value is None:
        return "n/a"
    if field == "weight_kg":
        return f"{fmt_num(value)} kg"
    if field == "rep_range":
        return _range_text(value)
    if field == "distance_meters":
        return f"{fmt_num(value)} m"
    if field == "duration_seconds":
        return f"{fmt_num(value)} s"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        return fmt_num(value)
    return str(value)


def _set_target_text(s: dict) -> str:
    parts = []
    if s.get("weight_kg") is not None:
        parts.append(f"{fmt_num(s['weight_kg'])} kg")
    if s.get("rep_range") is not None:
        parts.append(f"{_range_text(s['rep_range'])} reps")
    elif s.get("reps") is not None:
        parts.append(f"{fmt_num(s['reps'])} reps")
    if s.get("duration_seconds") is not None:
        parts.append(f"{fmt_num(s['duration_seconds'])} s")
    if s.get("distance_meters") is not None:
        parts.append(f"{fmt_num(s['distance_meters'])} m")
    if s.get("custom_metric") is not None:
        parts.append(f"{fmt_num(s['custom_metric'])} custom")
    prefix = {"warmup": "warm-up ", "dropset": "drop ", "failure": "failure "}.get(s.get("type"), "")
    if not parts:
        return prefix + "no targets"
    return prefix + " · ".join(parts)


class _Builder:
    def __init__(self, prev: dict, next: dict, folder_titles: dict | None):
        self.prev = prev
        self.next = next
        self.folder_titles = folder_titles or {}
        self.changes: list[dict] = []

    def add(self, kind: str, path: str, before, after, label: str, *,
            exercise_template_id=None, exercise_title=None, exercise_occurrence=None,
            detail: str | None = None):
        if kind not in MINOR_KINDS and kind not in MAJOR_KINDS:
            raise ValueError(f"unknown change kind {kind!r}")
        significance = "minor" if kind in MINOR_KINDS else "major"
        ident = sha256_hex(canonical_json({
            "kind": kind, "path": path, "before": before, "after": after,
            "exercise": exercise_template_id, "occurrence": exercise_occurrence,
        }))[:12]
        change = {
            "id": ident,
            "kind": kind,
            "path": path,
            "before": before,
            "after": after,
            "label": label,
            "short": _short_label(label, occurrence_title(exercise_title, exercise_occurrence or 0)
                                  if exercise_title else exercise_title),
            "significance": significance,
            "exercise_template_id": exercise_template_id,
            "exercise_title": exercise_title,
            "exercise_occurrence": exercise_occurrence,
        }
        if detail:
            change["detail"] = detail
        self.changes.append(change)

    # -- routine level ------------------------------------------------------
    def routine_level(self):
        p, n = self.prev, self.next
        if p["title"] != n["title"]:
            self.add("routine_renamed", "title", p["title"], n["title"],
                     f'Routine renamed "{p["title"]}" → "{n["title"]}"')
        if p.get("folder_id") != n.get("folder_id"):
            def folder_name(fid):
                if fid is None:
                    return "No folder"
                title = self.folder_titles.get(fid)
                return f'"{title}"' if title else f"Folder {fmt_num(fid)}"
            self.add("folder_moved", "folder_id", p.get("folder_id"), n.get("folder_id"),
                     f"Folder {folder_name(p.get('folder_id'))} → {folder_name(n.get('folder_id'))}")

    # -- exercise level -----------------------------------------------------
    def compare_exercise(self, i: int, j: int, prev_ex: dict, next_ex: dict, moved: bool,
                         sup_prev, sup_next, occurrence: int):
        tid = next_ex["exercise_template_id"]
        title = next_ex["title"]
        # Repeated templates are labelled by occurrence so two Bench Press
        # entries do not read as the same row (the first keeps the plain title).
        label_title = occurrence_title(title, occurrence)
        if moved:
            self.add("exercise_reordered", f"exercises[{j}].index", i, j,
                     f"{label_title}: position {i + 1} → {j + 1}",
                     exercise_template_id=tid, exercise_title=title,
                     exercise_occurrence=occurrence)
        if sup_prev != sup_next:
            def grp_text(grp, self_key, titles_by_key):
                if grp is None:
                    return None
                return [titles_by_key[k] for k in grp]
            prev_titles = grp_text(sup_prev, None, self._prev_titles) if sup_prev else None
            next_titles = grp_text(sup_next, None, self._next_titles) if sup_next else None
            if sup_prev is None and sup_next is not None:
                others = [t for k, t in zip(sup_next, next_titles) if k != self._next_key(j)]
                label = f"{label_title}: superset formed with {', '.join(others)}"
            elif sup_prev is not None and sup_next is None:
                others = [t for k, t in zip(sup_prev, prev_titles) if k != self._prev_key(i)]
                label = f"{label_title}: superset with {', '.join(others)} removed"
            else:
                label = (f"{label_title}: superset group {' + '.join(prev_titles)} → "
                         f"{' + '.join(next_titles)}")
            self.add("superset_changed", f"exercises[{j}].superset_id",
                     sorted(t for t in (prev_titles or [])), sorted(t for t in (next_titles or [])),
                     label, exercise_template_id=tid, exercise_title=title,
                     exercise_occurrence=occurrence)
        if prev_ex["title"] != next_ex["title"]:
            self.add("exercise_title_changed", f"exercises[{j}].title",
                     prev_ex["title"], next_ex["title"],
                     f'{label_title}: "{prev_ex["title"]}" → "{next_ex["title"]}"',
                     exercise_template_id=tid, exercise_title=title,
                     exercise_occurrence=occurrence)
        if prev_ex.get("rest_seconds") != next_ex.get("rest_seconds"):
            b, a = prev_ex.get("rest_seconds"), next_ex.get("rest_seconds")
            self.add("rest_changed", f"exercises[{j}].rest_seconds", b, a,
                     f"{label_title}: rest {_field_text('duration_seconds', b)} → "
                     f"{_field_text('duration_seconds', a)}",
                     exercise_template_id=tid, exercise_title=title,
                     exercise_occurrence=occurrence)
        self.compare_notes(j, prev_ex, next_ex, tid, title, label_title, occurrence)
        self.compare_sets(j, prev_ex, next_ex, tid, title, label_title, occurrence)

    def compare_notes(self, j: int, prev_ex: dict, next_ex: dict, tid: str, title: str,
                      label_title: str, occurrence: int):
        b = prev_ex.get("pinned_notes") or []
        a = next_ex.get("pinned_notes") or []
        common = min(len(a), len(b))
        for k in range(common):
            if b[k] != a[k]:
                self.add("note_changed", f"exercises[{j}].pinned_notes[{k}]", b[k], a[k],
                         f'{label_title}: note {k + 1} changed "{b[k]}" → "{a[k]}"',
                         exercise_template_id=tid, exercise_title=title,
                         exercise_occurrence=occurrence)
        for k in range(common, len(a)):
            self.add("note_added", f"exercises[{j}].pinned_notes[{k}]", None, a[k],
                     f'{label_title}: note added "{a[k]}"',
                     exercise_template_id=tid, exercise_title=title,
                     exercise_occurrence=occurrence)
        for k in range(common, len(b)):
            self.add("note_removed", f"exercises[{j}].pinned_notes[{k}]", b[k], None,
                     f'{label_title}: note removed "{b[k]}"',
                     exercise_template_id=tid, exercise_title=title,
                     exercise_occurrence=occurrence)

    def compare_sets(self, j: int, prev_ex: dict, next_ex: dict, tid: str, title: str,
                     label_title: str, occurrence: int):
        b_sets = prev_ex.get("sets") or []
        a_sets = next_ex.get("sets") or []
        if len(a_sets) > len(b_sets):
            added = a_sets[len(b_sets):]
            detail = "; ".join(_set_target_text(s) for s in added)
            self.add("sets_added", f"exercises[{j}].sets", len(b_sets), len(a_sets),
                     f"{label_title}: {len(b_sets)} → {len(a_sets)} sets (+{len(a_sets) - len(b_sets)})",
                     exercise_template_id=tid, exercise_title=title,
                     exercise_occurrence=occurrence, detail=detail)
        elif len(a_sets) < len(b_sets):
            removed = b_sets[len(a_sets):]
            detail = "; ".join(_set_target_text(s) for s in removed)
            self.add("sets_removed", f"exercises[{j}].sets", len(b_sets), len(a_sets),
                     f"{label_title}: {len(b_sets)} → {len(a_sets)} sets (−{len(b_sets) - len(a_sets)})",
                     exercise_template_id=tid, exercise_title=title,
                     exercise_occurrence=occurrence, detail=detail)
        common = min(len(a_sets), len(b_sets))
        known = {f for f, _, _ in _SET_FIELDS} | {"index"}
        extras = sorted({k for k in list(b_sets[:common]) + list(a_sets[:common]) for k in k} - known)
        fields = [(f, kind, name, f) for f, kind, name in _SET_FIELDS]
        fields += [(f, "set_field_changed", f, f) for f in extras]
        for field, kind, name, _label_field in fields:
            entries = [(k, b_sets[k].get(field), a_sets[k].get(field))
                       for k in range(common) if b_sets[k].get(field) != a_sets[k].get(field)]
            if not entries:
                continue
            # Merge a contiguous run of sets whose values moved identically.
            span = [entries[0]]
            for item in entries[1:] + [None]:
                if item is not None and item[0] == span[-1][0] + 1 and item[1] == span[0][1] \
                        and item[2] == span[0][2]:
                    span.append(item)
                    continue
                k0, before, after = span[0]
                k1 = span[-1][0]
                if len(span) > 1:
                    label = (f"{label_title}: {name} {_field_text(field, before)} → "
                             f"{_field_text(field, after)} (sets {k0 + 1}–{k1 + 1})")
                    path = f"exercises[{j}].sets[{k0}..{k1}].{field}"
                else:
                    label = (f"{label_title} · set {k0 + 1}: {name} "
                             f"{_field_text(field, before)} → {_field_text(field, after)}")
                    path = f"exercises[{j}].sets[{k0}].{field}"
                self.add(kind, path, before, after, label,
                         exercise_template_id=tid, exercise_title=title,
                         exercise_occurrence=occurrence)
                span = [item] if item is not None else []

    def run(self) -> list[dict]:
        prev_ex = self.prev["exercises"]
        next_ex = self.next["exercises"]
        keys_prev = _exercise_keys(prev_ex)
        keys_next = _exercise_keys(next_ex)
        self._prev_titles = dict(zip(keys_prev, (e["title"] for e in prev_ex)))
        self._next_titles = dict(zip(keys_next, (e["title"] for e in next_ex)))

        def _key(obj, idx):
            return obj["exercises"][idx]

        prev_index = {k: i for i, k in enumerate(keys_prev)}
        next_index = {k: j for j, k in enumerate(keys_next)}
        self._prev_key = lambda i: keys_prev[i]
        self._next_key = lambda j: keys_next[j]
        pairs = sorted((prev_index[k], next_index[k]) for k in keys_next if k in prev_index)
        matched_prev = {i for i, _ in pairs}
        matched_next = {j for _, j in pairs}
        pair_by_prev = dict(pairs)
        moved_next = set()
        if pairs:
            next_positions = [j for _, j in pairs]
            keep = _lis_member_indices(next_positions)
            for k, (_, j) in enumerate(pairs):
                if k not in keep:
                    moved_next.add(j)

        sup_prev = _superset_groups(prev_ex, keys_prev)
        sup_next = _superset_groups(next_ex, keys_next)

        self.routine_level()
        pairs_by_next = {j: i for i, j in pairs}
        for j, ex in enumerate(next_ex):
            if j not in matched_next:
                n_sets = len(ex.get("sets") or [])
                detail = "; ".join(_set_target_text(s) for s in (ex.get("sets") or []))
                self.add("exercise_added", f"exercises[{j}]", None,
                         {"exercise_template_id": ex["exercise_template_id"], "sets": n_sets},
                         f"{occurrence_title(ex['title'], keys_next[j][1])}: added ("
                         f"{n_sets} set{'s' if n_sets != 1 else ''})",
                         exercise_template_id=ex["exercise_template_id"], exercise_title=ex["title"],
                         exercise_occurrence=keys_next[j][1], detail=detail)
                continue
            i = pairs_by_next[j]
            self.compare_exercise(i, j, prev_ex[i], ex, j in moved_next,
                                  sup_prev.get(keys_prev[i]), sup_next.get(keys_next[j]),
                                  keys_next[j][1])
        for i, ex in enumerate(prev_ex):
            if i in matched_prev:
                continue
            n_sets = len(ex.get("sets") or [])
            detail = "; ".join(_set_target_text(s) for s in (ex.get("sets") or []))
            self.add("exercise_removed", f"exercises[{i}]",
                     {"exercise_template_id": ex["exercise_template_id"], "sets": n_sets}, None,
                     f"{occurrence_title(ex['title'], keys_prev[i][1])}: removed (was "
                     f"{n_sets} set{'s' if n_sets != 1 else ''})",
                     exercise_template_id=ex["exercise_template_id"], exercise_title=ex["title"],
                     exercise_occurrence=keys_prev[i][1], detail=detail)
        return self.changes


def diff_routines(prev: dict, next: dict, folder_titles: dict | None = None) -> list[dict]:
    """Diff two *canonical* routines. Returns the ordered change list."""
    if prev.get("type") != "routine" or next.get("type") != "routine":
        raise TypeError("diff_routines expects canonical routines")
    return _Builder(prev, next, folder_titles).run()


def diff_raw(prev_raw: dict, next_raw: dict, folder_titles: dict | None = None) -> list[dict]:
    """Convenience: normalise two raw Hevy routines, then diff."""
    return diff_routines(normalize_routine(prev_raw), normalize_routine(next_raw), folder_titles)


def _short_label(label: str, title: str | None) -> str:
    """Label without its exercise-name prefix (used for grouped headlines)."""
    if title:
        for sep in (f"{title}: ", f"{title} · "):
            if label.startswith(sep):
                return label[len(sep):]
    return label


def summarize(changes: list[dict], headline_limit: int = 3) -> dict:
    major = sum(1 for c in changes if c["significance"] == "major")
    minor = len(changes) - major
    labels = [c["label"] for c in changes]
    if not changes:
        return {"total": 0, "major": 0, "minor": 0, "labels": [],
                "headline": "No changes since the last sync", "sections": []}
    # Group by exercise occurrence; major changes lead each section.
    order: list[str] = []
    grouped: dict[str, list[dict]] = {}
    for c in changes:
        title = c.get("exercise_title")
        key = occurrence_title(title, c.get("exercise_occurrence") or 0) if title else "Routine"
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(c)
    sections = []
    for key in order:
        items = sorted(grouped[key], key=lambda c: 0 if c["significance"] == "major" else 1)
        shorts = [c.get("short") or c["label"] for c in items]
        lead = [c.get("short") or c["label"] for c in items
                if c["significance"] == "major"] or shorts
        if len(lead) > headline_limit:
            text = ", ".join(lead[:headline_limit]) + f" (+{len(lead) - headline_limit} more)"
        else:
            text = ", ".join(lead)
        sections.append({"title": key, "text": text, "count": len(items)})
    head_sections = sections[:headline_limit]
    headline = " · ".join(s["text"] if s["title"] == "Routine" else f"{s['title']}: {s['text']}"
                          for s in head_sections)
    if len(sections) > headline_limit:
        headline += f" · +{len(sections) - headline_limit} more"
    return {"total": len(changes), "major": major, "minor": minor,
            "headline": headline, "labels": labels, "sections": sections}


def affected_exercises(changes: list[dict]) -> dict:
    """Split exercises into evidence-eligible (affected) and removed ones.

    Affected and removed lifts are keyed by ``(exercise_template_id, occurrence)``,
    the same key the diff engine aligns exercises with. Two occurrences of the
    same template therefore stay two separate evidence cards, and the unchanged
    occurrence remains eligible for the control group on its own.
    """
    order: list[tuple] = []
    titles: dict[tuple, str] = {}
    kinds: dict[tuple, list[str]] = {}
    removed: dict[tuple, str] = {}
    removed_order: list[tuple] = []
    for c in changes:
        tid = c.get("exercise_template_id")
        if not tid:
            continue
        key = (tid, c.get("exercise_occurrence") or 0)
        if c["kind"] == "exercise_removed":
            if key not in removed:
                removed[key] = c.get("exercise_title") or tid
                removed_order.append(key)
            continue
        if c["kind"] in AFFECTING_KINDS:
            if key not in kinds:
                order.append(key)
                kinds[key] = []
                titles[key] = c.get("exercise_title") or tid
            if c["kind"] not in kinds[key]:
                kinds[key].append(c["kind"])
    # A removed occurrence cannot be measured after the change.
    affected = [{"template_id": tid, "occurrence": occ, "title": titles[(tid, occ)],
                 "kinds": kinds[(tid, occ)]}
                for (tid, occ) in order if (tid, occ) not in removed]
    excluded = [{"template_id": tid, "occurrence": occ, "title": titles[(tid, occ)],
                 "reason": "removed in this change"}
                for (tid, occ) in order if (tid, occ) in removed]
    for key in removed_order:
        if key not in order:
            tid, occ = key
            excluded.append({"template_id": tid, "occurrence": occ, "title": removed[key],
                             "reason": "removed in this change"})
    return {"affected": affected, "excluded": excluded,
            "removed": [{"template_id": tid, "occurrence": occ, "title": removed[(tid, occ)]}
                        for (tid, occ) in removed_order]}
