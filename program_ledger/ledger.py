"""In-memory snapshot ledger: the sync pipeline without any network.

``Ledger.sync`` mirrors what the hosted app does after each Re-sync:

1. canonicalise every routine (and folder) returned by the Hevy API
2. hash it; store a new snapshot only when the hash is new for that routine
   (the ``(routine, content_hash)`` pair is the idempotency key)
3. ingest workouts with a content hash per workout and idempotent upserts
"""
from __future__ import annotations

from .canonical import (canonical_json, content_hash, normalize_folder, normalize_routine,
                        normalize_template, normalize_workout, short_hash)
from .format import iso, parse_ts
from .timeline import build_timeline


class Ledger:
    def __init__(self, as_of: str):
        parse_ts(as_of)  # validate early
        self.as_of = iso(parse_ts(as_of))
        self.routines: dict[str, dict] = {}
        self.folders: dict = {}
        self.templates: dict[str, dict] = {}
        self.workouts: dict[str, dict] = {}
        self.syncs: list[dict] = []

    # -- folders / templates ------------------------------------------------
    def sync_folders(self, at: str, folders_raw: list[dict] | None) -> list[dict]:
        created = []
        for raw in folders_raw or []:
            folder = normalize_folder(raw)
            h = content_hash(folder)
            current = self.folders.get(folder["id"])
            if current is None or current["hash"] != h:
                self.folders[folder["id"]] = {"title": folder["title"], "hash": h,
                                              "first_seen_at": iso(parse_ts(at))}
                created.append({"id": folder["id"], "title": folder["title"], "hash": h})
        return created

    def sync_templates(self, templates_raw: list[dict] | None) -> int:
        count = 0
        for raw in templates_raw or []:
            tpl = normalize_template(raw)
            self.templates[tpl["id"]] = tpl
            count += 1
        return count

    # -- routines -----------------------------------------------------------
    def sync(self, at: str, routines_raw: list[dict], folders_raw: list[dict] | None = None,
             templates_raw: list[dict] | None = None) -> dict:
        at_iso = iso(parse_ts(at))
        new_folders = self.sync_folders(at_iso, folders_raw)
        n_tpl = self.sync_templates(templates_raw)
        new_snapshots = []
        unchanged = []
        for raw in routines_raw:
            routine = normalize_routine(raw)
            h = content_hash(routine)
            entry = self.routines.setdefault(routine["id"], {"snapshots": [], "hashes": set()})
            if h in entry["hashes"]:
                unchanged.append(routine["id"])
                continue
            hevy_updated = raw.get("updated_at")
            snapshot = {
                "routine_id": routine["id"],
                "version": len(entry["snapshots"]) + 1,
                "hash": h,
                "hash_short": short_hash(h),
                "captured_at": at_iso,
                "hevy_updated_at": iso(parse_ts(hevy_updated)) if isinstance(hevy_updated, str) else None,
                "normalized": routine,
                "canonical": canonical_json(routine),
            }
            entry["snapshots"].append(snapshot)
            entry["hashes"].add(h)
            new_snapshots.append({"routine_id": routine["id"], "version": snapshot["version"],
                                  "hash": h, "captured_at": at_iso, "title": routine["title"]})
        record = {"at": at_iso, "new_snapshots": new_snapshots, "unchanged_routines": unchanged,
                  "new_folders": new_folders, "templates": n_tpl}
        self.syncs.append(record)
        return record

    # -- workouts -----------------------------------------------------------
    def _upsert_workout(self, raw: dict) -> str:
        w = normalize_workout(raw)
        h = content_hash(w)
        existing = self.workouts.get(w["id"])
        if existing is None:
            self.workouts[w["id"]] = {"normalized": w, "hash": h, "deleted_at": None,
                                      "start_time": w["start_time"]}
            return "added"
        if existing["hash"] != h:
            existing["normalized"] = w
            existing["hash"] = h
            existing["deleted_at"] = None
            existing["start_time"] = w["start_time"]
            return "updated"
        if existing.get("deleted_at"):
            # The same workout arrived again as an updated event: it exists again.
            existing["deleted_at"] = None
            return "updated"
        return "unchanged"

    def ingest_workouts(self, workouts_raw: list[dict]) -> dict:
        counts = {"added": 0, "updated": 0, "unchanged": 0}
        for raw in workouts_raw:
            counts[self._upsert_workout(raw)] += 1
        return counts

    def apply_events(self, at: str, events: list[dict]) -> dict:
        """Apply ``/v1/workouts/events`` payloads idempotently (newest-first order allowed)."""
        counts = {"added": 0, "updated": 0, "unchanged": 0, "deleted": 0}
        at_iso = iso(parse_ts(at))
        for ev in events:
            etype = ev.get("type")
            if etype == "updated" and isinstance(ev.get("workout"), dict):
                counts[self._upsert_workout(ev["workout"])] += 1
            elif etype == "deleted" and ev.get("id"):
                wid = ev["id"]
                existing = self.workouts.get(wid)
                if existing is None:
                    self.workouts[wid] = {"normalized": None, "hash": None,
                                          "deleted_at": ev.get("deleted_at") or at_iso, "start_time": None}
                elif not existing.get("deleted_at"):
                    existing["deleted_at"] = ev.get("deleted_at") or at_iso
                counts["deleted"] += 1
        return counts

    def workout_list(self) -> list[dict]:
        out = []
        for wid in sorted(self.workouts):
            entry = self.workouts[wid]
            if entry["normalized"] is None:
                continue
            w = dict(entry["normalized"])
            if entry.get("deleted_at"):
                w["deleted_at"] = entry["deleted_at"]
            out.append(w)
        return out

    # -- views --------------------------------------------------------------
    def folder_titles(self) -> dict:
        return {fid: f["title"] for fid, f in self.folders.items()}

    def routine_ids(self) -> list[str]:
        return list(self.routines.keys())

    def timeline(self, routine_id: str) -> dict:
        snapshots = self.routines.get(routine_id, {}).get("snapshots", [])
        return build_timeline(routine_id=routine_id, snapshots=snapshots,
                              workouts=self.workout_list(), folder_titles=self.folder_titles(),
                              as_of=self.as_of)

    def export_routine(self, routine_id: str) -> dict:
        """Portable JSON export: snapshots, timeline and evidence (for hash verification)."""
        tl = self.timeline(routine_id)
        snapshots = self.routines.get(routine_id, {}).get("snapshots", [])
        return {
            "routine_id": routine_id,
            "as_of": self.as_of,
            "snapshots": [
                {"version": s["version"], "captured_at": s["captured_at"], "hash": s["hash"],
                 "hevy_updated_at": s["hevy_updated_at"], "canonical_json": s["canonical"],
                 "routine": s["normalized"]}
                for s in snapshots
            ],
            "timeline": tl,
        }
