"""Timeline assembly: snapshot versions + reconstructed structural history."""
from __future__ import annotations

from datetime import timedelta

from .canonical import short_hash
from .diff import affected_exercises, diff_routines, summarize
from .evidence import build_evidence
from .format import iso, parse_ts
from .reconstruct import analyze, signature_hash, signature_of, structure_view

SNAPSHOT_DEDUPE_DAYS = 7


def _totals(routine: dict) -> tuple[int, int]:
    exercises = routine.get("exercises") or []
    return len(exercises), sum(len(e.get("sets") or []) for e in exercises)


def build_timeline(*, routine_id: str, snapshots: list[dict], workouts: list[dict],
                   folder_titles: dict, as_of: str) -> dict:
    """Merge exact snapshots with workout-reconstructed structure versions.

    A reconstructed boundary is dropped when a snapshot within 7 days carries
    the same structure signature: the snapshot already records it exactly.
    """
    A = parse_ts(as_of)
    rec = analyze(routine_id, workouts)

    snap_sigs = [(snap, signature_hash(signature_of(snap["normalized"]))) for snap in snapshots]

    def covered_by_snapshot(sig_hash: str, start_iso: str, end_iso: str):
        start, end = parse_ts(start_iso), parse_ts(end_iso)
        for snap, sh in snap_sigs:
            if sh != sig_hash:
                continue
            cap = parse_ts(snap["captured_at"])
            if start - timedelta(days=SNAPSHOT_DEDUPE_DAYS) <= cap <= end + timedelta(days=SNAPSHOT_DEDUPE_DAYS):
                return snap["version"]
        return None

    entries: list[dict] = []
    covered: list[dict] = []
    for idx, snap in enumerate(snapshots):
        routine = snap["normalized"]
        n_ex, n_sets = _totals(routine)
        if idx == 0:
            changes: list[dict] = []
            summary = {
                "total": 0, "major": 0, "minor": 0, "labels": [],
                "headline": f"First snapshot captured: {n_ex} exercises · {n_sets} sets",
            }
            evidence = None
            evidence_overall = None
        else:
            prev = snapshots[idx - 1]["normalized"]
            changes = diff_routines(prev, routine, folder_titles)
            summary = summarize(changes)
            if not changes:
                # The snapshot hash is new, so the raw payload changed (for example a
                # re-issued superset_id), but the diff has no structural change to show.
                summary["headline"] = "Snapshot payload changed; no structural diff"
            aff = affected_exercises(changes)
            evidence = build_evidence(
                boundary_at=snap["captured_at"],
                as_of=as_of,
                workouts=workouts,
                routine=routine,
                affected=aff["affected"],
                excluded=aff["excluded"],
                change_count=summary["total"],
                change_headline=summary["headline"],
                previous_capture_at=snapshots[idx - 1]["captured_at"],
            )
            evidence_overall = evidence["overall"]
        entries.append({
            "key": f"snap-{snap['version']}",
            "label": f"v{snap['version']}",
            "version": snap["version"],
            "source": "snapshot",
            "at": snap["captured_at"],
            "captured_at": snap["captured_at"],
            "confidence": "exact",
            "hash": snap["hash"],
            "hash_short": short_hash(snap["hash"]),
            "hash_full": snap["hash"],
            "hevy_updated_at": snap.get("hevy_updated_at"),
            "title": routine.get("title"),
            "exercise_count": n_ex,
            "set_count": n_sets,
            "changes": changes,
            "summary": summary,
            "payload_changed_no_structural_diff": bool(idx > 0 and not changes),
            "evidence": evidence,
            "evidence_overall": evidence_overall,
            "structure": structure_view(routine),
        })

    for v_idx, v in enumerate(rec["versions"]):
        if v["is_initial"]:
            cover = covered_by_snapshot(v["signature"], v["at"], v["last_session_at"])
            if cover is not None:
                covered.append({"kind": "initial", "at": v["at"], "by_snapshot": cover})
                continue
            names = " · ".join(f"{e['title']} ({e['sets']} sets)" for e in v["structure"])
            entries.append({
                "key": f"rec-{v_idx}",
                "label": "Log start",
                "version": None,
                "source": "reconstructed",
                "at": v["at"],
                "confidence": v["confidence"],
                "hash": v["signature"],
                "hash_short": v["signature"],
                "hash_full": None,
                "title": None,
                "session_count": v["session_count"],
                "session_ids": v["session_ids"],
                "structure": v["structure"],
                "changes": [],
                "change_items": [],
                "summary": {
                    "total": 0, "major": 0, "minor": 0, "labels": [],
                    "headline": f"Structure seen in the first {v['session_count']} logged sessions: {names}",
                },
                "payload_changed_no_structural_diff": False,
                "evidence": None,
                "evidence_overall": None,
            })
            continue
        cover = covered_by_snapshot(v["signature"], v["at"], v["at"])
        if cover is not None:
            covered.append({"kind": "boundary", "at": v["at"], "by_snapshot": cover})
            continue
        entries.append({
            "key": f"rec-{v_idx}",
            "label": "Reconstructed",
            "version": None,
            "source": "reconstructed",
            "at": v["at"],
            "confidence": v["confidence"],
            "hash": v["signature"],
            "hash_short": v["signature"],
            "hash_full": None,
            "title": None,
            "session_count": v["session_count"],
            "session_ids": v["session_ids"],
            "structure": v["structure"],
            "changes": v["changes"],
            "change_items": v["change_items"],
            "summary": {
                "total": len(v["change_items"]),
                "major": len(v["change_items"]),
                "minor": 0,
                "labels": v["changes"],
                "headline": " · ".join(v["changes"]) if v["changes"] else "Structure changed",
            },
            "payload_changed_no_structural_diff": False,
            "evidence": None,
            "evidence_overall": None,
        })

    entries.sort(key=lambda e: (parse_ts(e["at"]), 0 if e["source"] == "snapshot" else 1, e["key"]))
    for i, e in enumerate(entries):
        e["position"] = i

    latest_sig = None
    if snapshots:
        latest = snapshots[-1]
        latest_sig = signature_hash(signature_of(latest["normalized"]))
        for e in entries:
            if e["source"] == "snapshot" and e["version"] == latest["version"]:
                e["is_current"] = True
    current_matches = None
    if latest_sig is not None and rec["last_signature"] is not None:
        current_matches = latest_sig == rec["last_signature"]

    routine_title = snapshots[-1]["normalized"].get("title") if snapshots else routine_id
    folder_id = snapshots[-1]["normalized"].get("folder_id") if snapshots else None
    folder_title = folder_titles.get(folder_id) if folder_id is not None else None

    progressions = rec["progressions"]
    return {
        "routine_id": routine_id,
        "routine_title": routine_title,
        "folder_id": folder_id,
        "folder_title": folder_title,
        "as_of": iso(A),
        "latest_version": snapshots[-1]["version"] if snapshots else 0,
        "snapshot_count": len(snapshots),
        "entries": entries,
        "covered_reconstructed": covered,
        "progressions": progressions,
        "progression_count": len(progressions),
        "recent_progressions": progressions[-6:],
        "sessions_total": rec["sessions_total"],
        "last_session_at": rec["last_session_at"],
        "current_matches_last_session": current_matches,
        "transient": rec["transient"],
    }
