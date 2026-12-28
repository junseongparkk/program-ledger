"""Hevy API client building blocks — fully offline-testable.

Implements the API behaviours that the public docs and the OpenAPI spec (0.0.1)
describe, and that the app has to survive:

* ``pageSize`` caps: 10 for routines / routine folders / workouts / workout
  events, 100 for exercise templates / pinned notes.
* ``429`` responses arrive with an empty body and **no** ``Retry-After`` header.
  The rate window is a fixed 5-minute window anchored on the first request.
  We back off 30s → 60s → 120s (3 retries) and then pause until 300s later.
* Refresh tokens are single-use and rotate on every refresh: the new refresh
  token is persisted *before* the new access token is used, and concurrent
  401s share one refresh (single flight) so a token is never redeemed twice.
* Non-finite JSON numbers are rejected (``strict_json_loads``).
"""
from __future__ import annotations

import threading
import time

from .canonical import CanonicalError, strict_json_loads


class HevyClientError(Exception):
    code = "hevy_error"


class HevyApiError(HevyClientError):
    def __init__(self, status: int, message: str = ""):
        super().__init__(f"Hevy API returned HTTP {status}: {message}"[:300])
        self.status = status


class ReconnectRequired(HevyClientError):
    code = "reconnect_required"


class SyncPaused(HevyClientError):
    """Raised after the retry schedule is exhausted; ``retry_at`` (epoch seconds) is when to try again."""
    code = "sync_paused"

    def __init__(self, retry_at: float):
        super().__init__("Hevy asked us to pause syncing")
        self.retry_at = retry_at


class RateWindowExhausted(HevyClientError):
    code = "rate_window_exhausted"

    def __init__(self, retry_at: float):
        super().__init__("Local rate budget for this 5-minute window is used up")
        self.retry_at = retry_at


class SyncError(HevyClientError):
    code = "sync_error"


PAGE_SIZE_CAPS = {
    "workouts": 10,
    "workout_events": 10,
    "routines": 10,
    "routine_folders": 10,
    "body_measurements": 10,
    "exercise_templates": 100,
    "pinned_notes": 100,
}

RATE_LIMIT_REQUESTS = 1000
RATE_WINDOW_SECONDS = 300
BACKOFF_SECONDS = (30, 60, 120, 300)  # 3 retries, then pause for the 4th interval


def clamp_page_size(endpoint: str, requested: int | None) -> int:
    """Force pageSize to the documented maximum for the endpoint."""
    cap = PAGE_SIZE_CAPS.get(endpoint)
    if cap is None:
        raise ValueError(f"unknown endpoint {endpoint!r}")
    if requested is None:
        return cap
    if isinstance(requested, bool) or not isinstance(requested, int):
        raise TypeError("pageSize must be an integer")
    if requested < 1:
        raise ValueError("pageSize must be >= 1")
    return min(requested, cap)


def _int_field(payload: dict, key: str) -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise SyncError(f"malformed pagination field {key!r}")
    return value


def parse_paginated(payload, list_key: str) -> dict:
    """Validate a ``{page, page_count, <list_key>: [...]}`` response."""
    if not isinstance(payload, dict):
        raise SyncError("pagination payload is not an object")
    page = _int_field(payload, "page")
    page_count = _int_field(payload, "page_count")
    items = payload.get(list_key)
    if not isinstance(items, list):
        raise SyncError(f"pagination payload has no {list_key!r} array")
    if page_count < 0 or page < 1:
        raise SyncError("pagination numbers out of range")
    return {"page": page, "page_count": page_count, "items": items}


def parse_workout_events(payload) -> dict:
    """Validate ``PaginatedWorkoutEvents``: updated events carry a workout, deleted carry an id."""
    base = parse_paginated(payload, "events")
    events, ignored = [], []
    for i, ev in enumerate(base["items"]):
        if not isinstance(ev, dict):
            ignored.append({"index": i, "reason": "not an object"})
            continue
        etype = ev.get("type")
        if etype == "updated":
            workout = ev.get("workout")
            if not isinstance(workout, dict) or not workout.get("id"):
                ignored.append({"index": i, "reason": "updated event without workout.id"})
                continue
            events.append({"type": "updated", "workout": workout})
        elif etype == "deleted":
            if not ev.get("id"):
                ignored.append({"index": i, "reason": "deleted event without id"})
                continue
            events.append({"type": "deleted", "id": ev["id"], "deleted_at": ev.get("deleted_at")})
        else:
            ignored.append({"index": i, "reason": f"unknown event type {etype!r}"})
    return {"page": base["page"], "page_count": base["page_count"], "events": events, "ignored": ignored}


def apply_workout_events(workouts: dict, events: list[dict]) -> dict:
    """Idempotent merge of workout events into a ``{workout_id: {...}}`` cache.

    Events arrive newest → oldest and timestamps may tie; ordering is resolved by
    ``updated_at`` / ``deleted_at`` so replaying the same batch twice changes nothing.
    """
    from .format import parse_ts
    counts = {"added": 0, "updated": 0, "unchanged": 0, "deleted": 0}
    for ev in events:
        if ev.get("type") == "updated":
            w = ev["workout"]
            wid = w["id"]
            stamp = parse_ts(w.get("updated_at") or w.get("start_time"))
            cur = workouts.get(wid)
            if cur is None:
                workouts[wid] = {"workout": w, "updated_at": w.get("updated_at"), "deleted_at": None}
                counts["added"] += 1
            elif cur.get("deleted_at") and parse_ts(cur["deleted_at"]) >= stamp:
                counts["unchanged"] += 1
            elif cur.get("updated_at") and parse_ts(cur["updated_at"]) > stamp:
                counts["unchanged"] += 1
            elif cur.get("workout") is not None and cur.get("updated_at") and parse_ts(cur["updated_at"]) == stamp \
                    and not cur.get("deleted_at"):
                counts["unchanged"] += 1
            else:
                workouts[wid] = {"workout": w, "updated_at": w.get("updated_at"), "deleted_at": None}
                counts["updated"] += 1
        elif ev.get("type") == "deleted":
            wid = ev["id"]
            del_at = ev.get("deleted_at") or "1970-01-01T00:00:00Z"
            stamp = parse_ts(del_at)
            cur = workouts.get(wid)
            if cur is None:
                workouts[wid] = {"workout": None, "updated_at": None, "deleted_at": del_at}
                counts["deleted"] += 1
            elif cur.get("deleted_at") is None or parse_ts(cur["deleted_at"]) < stamp:
                cur["deleted_at"] = del_at
                counts["deleted"] += 1
            else:
                counts["unchanged"] += 1
    return counts


class RateWindow:
    """Process-local fixed 5-minute window holding at most 1000 requests."""

    def __init__(self, limit: int = RATE_LIMIT_REQUESTS, window: int = RATE_WINDOW_SECONDS):
        self.limit = limit
        self.window = window
        self._start: float | None = None
        self._count = 0
        self._lock = threading.Lock()

    def acquire(self, now: float) -> None:
        with self._lock:
            if self._start is None or now - self._start >= self.window:
                self._start = now
                self._count = 0
            if self._count >= self.limit:
                raise RateWindowExhausted(self._start + self.window)
            self._count += 1

    def snapshot(self, now: float) -> dict:
        with self._lock:
            if self._start is None or now - self._start >= self.window:
                return {"used": 0, "remaining": self.limit, "resets_at": now}
            return {"used": self._count, "remaining": self.limit - self._count,
                    "resets_at": self._start + self.window}


class TokenStore:
    """Minimal token store interface. ``save`` receives the rotated refresh token first."""

    def __init__(self):
        self._lock = threading.Lock()
        self.access_token: str | None = None
        self.refresh_token: str | None = None

    def load(self) -> tuple[str | None, str | None]:
        with self._lock:
            return self.access_token, self.refresh_token

    def save(self, access_token: str, refresh_token: str) -> None:
        # Persist the new refresh token before anything uses the new access token.
        with self._lock:
            self.refresh_token = refresh_token
            self.access_token = access_token


class HevyClient:
    """Offline-testable client. Inject ``transport``, ``clock`` and ``sleep``.

    ``transport(method, path, params, headers) -> {"status": int, "body": str, "headers": dict}``
    ``refresher(refresh_token) -> {"access_token", "refresh_token", "expires_in"}``
    """

    def __init__(self, *, transport, token_store: TokenStore, refresher,
                 clock=time.time, sleep=time.sleep, rate_window: RateWindow | None = None):
        self.transport = transport
        self.tokens = token_store
        self.refresher = refresher
        self.clock = clock
        self.sleep = sleep
        self.rate_window = rate_window or RateWindow()
        self._refresh_lock = threading.Lock()
        self.refresh_calls = 0

    # -- refresh (single flight) --------------------------------------------
    def _refresh(self, stale_access: str | None) -> str:
        with self._refresh_lock:
            access, refresh = self.tokens.load()
            # Another thread may have refreshed while we waited for the lock.
            if access and access != stale_access:
                return access
            if not refresh:
                raise ReconnectRequired("No refresh token is stored; reconnect with Hevy.")
            try:
                result = self.refresher(refresh)
            except Exception as exc:  # 400/401 from the token endpoint or network
                raise ReconnectRequired("Hevy access expired; reconnect with Hevy.") from exc
            self.refresh_calls += 1
            new_access = result.get("access_token")
            new_refresh = result.get("refresh_token")
            if not new_access or not new_refresh:
                raise ReconnectRequired("Token response was incomplete; reconnect with Hevy.")
            self.tokens.save(new_access, new_refresh)  # refresh first, inside save()
            return new_access

    # -- core request -------------------------------------------------------
    def get(self, path: str, params: dict | None = None) -> object:
        refreshed_once = False
        server_retried = False
        attempt_429 = 0
        while True:
            self.rate_window.acquire(self.clock())
            access, _ = self.tokens.load()
            if not access:
                access = self._refresh(None)
            try:
                resp = self.transport("GET", path, params or {}, {"Authorization": f"Bearer {access}"})
            except (OSError, TimeoutError) as exc:
                if not server_retried:
                    server_retried = True
                    self.sleep(2)
                    continue
                raise SyncError("Hevy didn't respond. Try again.") from exc
            status = resp.get("status")
            if status == 200:
                try:
                    return strict_json_loads(resp.get("body") or "")
                except CanonicalError as exc:
                    raise SyncError(f"Hevy returned malformed JSON: {exc}") from exc
            if status == 401:
                if refreshed_once:
                    raise ReconnectRequired("Hevy rejected the access token; reconnect with Hevy.")
                refreshed_once = True
                self._refresh(access)
                continue
            if status == 429:
                # Documented: empty body, no Retry-After header. Use the fixed schedule.
                if attempt_429 >= len(BACKOFF_SECONDS) - 1:
                    raise SyncPaused(self.clock() + BACKOFF_SECONDS[-1])
                delay = BACKOFF_SECONDS[attempt_429]
                attempt_429 += 1
                self.sleep(delay)
                continue
            if isinstance(status, int) and 500 <= status < 600:
                if not server_retried:
                    server_retried = True
                    self.sleep(2)
                    continue
                raise HevyApiError(status, "server error")
            raise HevyApiError(status if isinstance(status, int) else 0, str(resp.get("body") or "")[:120])

    # -- typed endpoints ----------------------------------------------------
    def get_all_pages(self, path: str, list_key: str, endpoint: str, params: dict | None = None,
                      max_pages: int = 500) -> list:
        items: list = []
        page = 1
        while True:
            query = dict(params or {})
            query["page"] = page
            query["pageSize"] = clamp_page_size(endpoint, query.get("pageSize"))
            payload = self.get(path, query)
            parsed = parse_paginated(payload, list_key)
            items.extend(parsed["items"])
            if page >= parsed["page_count"] or parsed["page_count"] == 0:
                break
            page += 1
            if page > max_pages:
                raise SyncError("pagination did not terminate")
        return items

    def get_profile(self) -> dict:
        payload = self.get("/v1/user/info")
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
            raise SyncError("user info payload is malformed")
        return payload["data"]

    def get_workout_count(self) -> int:
        payload = self.get("/v1/workouts/count")
        if not isinstance(payload, dict) or isinstance(payload.get("workout_count"), bool) \
                or not isinstance(payload.get("workout_count"), int):
            raise SyncError("workout count payload is malformed")
        return payload["workout_count"]

    def get_all_routines(self) -> list:
        return self.get_all_pages("/v1/routines", "routines", "routines")

    def get_all_routine_folders(self) -> list:
        return self.get_all_pages("/v1/routine_folders", "routine_folders", "routine_folders")

    def get_all_workouts(self) -> list:
        return self.get_all_pages("/v1/workouts", "workouts", "workouts")

    def get_all_exercise_templates(self) -> list:
        return self.get_all_pages("/v1/exercise_templates", "exercise_templates", "exercise_templates")

    def get_workout_events(self, since: str, page_size: int = 10) -> dict:
        """All event pages since the cursor (newest → oldest)."""
        events: list = []
        ignored: list = []
        page = 1
        while True:
            payload = self.get("/v1/workouts/events", {"since": since, "page": page,
                                                       "pageSize": clamp_page_size("workout_events", page_size)})
            parsed = parse_workout_events(payload)
            events.extend(parsed["events"])
            ignored.extend(parsed["ignored"])
            if page >= parsed["page_count"] or parsed["page_count"] == 0:
                break
            page += 1
        return {"events": events, "ignored": ignored}
