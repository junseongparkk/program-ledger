"""Hevy API client building blocks: pagination, 429, single-flight refresh, parsing."""
import json
import threading
import time
import unittest

from program_ledger.hevy_client import (BACKOFF_SECONDS, HevyApiError, HevyClient, RateWindow,
                                        RateWindowExhausted, ReconnectRequired, SyncError, SyncPaused,
                                        TokenStore, apply_workout_events, clamp_page_size,
                                        parse_paginated, parse_workout_events)


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class Recorder:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def __call__(self, method, path, params, headers):
        self.calls.append({"method": method, "path": path, "params": dict(params), "headers": dict(headers)})
        return self.handler(method, path, params, headers)


def ok(payload):
    return {"status": 200, "body": json.dumps(payload), "headers": {}}


class TestPageSizes(unittest.TestCase):
    def test_caps(self):
        self.assertEqual(clamp_page_size("workouts", 50), 10)
        self.assertEqual(clamp_page_size("workouts", 3), 3)
        self.assertEqual(clamp_page_size("workouts", None), 10)
        self.assertEqual(clamp_page_size("routines", 999), 10)
        self.assertEqual(clamp_page_size("routine_folders", 11), 10)
        self.assertEqual(clamp_page_size("workout_events", 10), 10)
        self.assertEqual(clamp_page_size("exercise_templates", 250), 100)
        self.assertEqual(clamp_page_size("pinned_notes", None), 100)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            clamp_page_size("workouts", 0)
        with self.assertRaises(ValueError):
            clamp_page_size("nope", 5)
        with self.assertRaises(TypeError):
            clamp_page_size("workouts", True)


class TestParsing(unittest.TestCase):
    def test_parse_paginated(self):
        parsed = parse_paginated({"page": 1, "page_count": 2, "routines": [{"id": "a"}]}, "routines")
        self.assertEqual(parsed["items"], [{"id": "a"}])

    def test_parse_paginated_rejects_malformed(self):
        for bad in (None, [], {"page": 1, "page_count": 1}, {"page": "1", "page_count": 1, "routines": []},
                    {"page": 0, "page_count": 1, "routines": []}, {"page": 1, "page_count": True, "routines": []}):
            with self.assertRaises(SyncError, msg=repr(bad)):
                parse_paginated(bad, "routines")

    def test_parse_workout_events(self):
        payload = {"page": 1, "page_count": 1, "events": [
            {"type": "updated", "workout": {"id": "w1"}},
            {"type": "deleted", "id": "w2", "deleted_at": "2026-10-05T09:00:00Z"},
            {"type": "mystery", "id": "x"},
            {"type": "updated"},
        ]}
        parsed = parse_workout_events(payload)
        self.assertEqual([e["type"] for e in parsed["events"]], ["updated", "deleted"])
        self.assertEqual(len(parsed["ignored"]), 2)

    def test_apply_workout_events_is_idempotent_and_ordered(self):
        cache = {}
        events = [
            {"type": "deleted", "id": "w1", "deleted_at": "2026-10-05T10:00:00Z"},
            {"type": "updated", "workout": {"id": "w1", "updated_at": "2026-10-05T09:00:00Z"}},  # older than delete
            {"type": "updated", "workout": {"id": "w2", "updated_at": "2026-10-05T09:00:00Z"}},
            {"type": "updated", "workout": {"id": "w2", "updated_at": "2026-10-05T09:30:00Z"}},
            {"type": "deleted", "id": "w3", "deleted_at": "2026-10-05T10:00:00Z"},
        ]
        first = apply_workout_events(cache, events)
        snapshot = json.dumps(cache, sort_keys=True)
        second = apply_workout_events(cache, events)
        self.assertEqual(json.dumps(cache, sort_keys=True), snapshot)
        self.assertEqual(second, {"added": 0, "updated": 0, "unchanged": 5, "deleted": 0})
        self.assertEqual(cache["w1"]["deleted_at"], "2026-10-05T10:00:00Z")
        self.assertIsNone(cache["w1"]["workout"])  # the older update does not resurrect it
        self.assertEqual(cache["w2"]["workout"]["updated_at"], "2026-10-05T09:30:00Z")
        self.assertIsNone(cache["w3"]["workout"])
        self.assertEqual(first["added"], 1)
        self.assertEqual(first["updated"], 1)
        self.assertEqual(first["deleted"], 2)

    def test_deleted_event_without_timestamp_still_deletes(self):
        cache = {"w1": {"workout": {"id": "w1", "updated_at": "2026-10-05T09:00:00Z"},
                        "updated_at": "2026-10-05T09:00:00Z", "deleted_at": None}}
        counts = apply_workout_events(cache, [{"type": "deleted", "id": "w1"}])
        self.assertEqual(counts["deleted"], 1)
        self.assertIsNotNone(cache["w1"]["deleted_at"])
        again = apply_workout_events(cache, [{"type": "deleted", "id": "w1"}])
        self.assertEqual(again["unchanged"], 1)


class TestRetryAndRateLimit(unittest.TestCase):
    def make_client(self, handler, *, clock=None, sleep=None, tokens=None, refresher=None):
        self.clock = clock or Clock()
        self.sleeps = []

        def _sleep(sec):
            self.sleeps.append(sec)

        self.transport = Recorder(handler)
        tokens = tokens or self.store_with("tok", "ref")
        return HevyClient(transport=self.transport, token_store=tokens, refresher=refresher or self.fail_refresh,
                          clock=self.clock, sleep=sleep or _sleep)

    @staticmethod
    def store_with(access, refresh):
        store = TokenStore()
        store.access_token = access
        store.refresh_token = refresh
        return store

    @staticmethod
    def fail_refresh(_):
        raise AssertionError("refresher must not be called")

    def test_429_backoff_schedule_then_success(self):
        statuses = [429, 429, 200]

        def handler(*_):
            st = statuses.pop(0)
            return {"status": st, "body": "" if st == 429 else '{"ok": true}', "headers": {}}

        c = self.make_client(handler)
        self.assertEqual(c.get("/v1/routines"), {"ok": True})
        self.assertEqual(self.sleeps, [30, 60])
        self.assertEqual(len(self.transport.calls), 3)

    def test_429_exhausted_pauses_with_retry_time(self):
        c = self.make_client(lambda *_: {"status": 429, "body": "", "headers": {}})
        with self.assertRaises(SyncPaused) as ctx:
            c.get("/v1/routines")
        self.assertEqual(self.sleeps, [30, 60, 120])
        self.assertEqual(ctx.exception.retry_at, 1000.0 + BACKOFF_SECONDS[-1])
        self.assertEqual(ctx.exception.code, "sync_paused")

    def test_retry_after_header_is_not_relied_on(self):
        calls = {"n": 0}

        def handler(*_):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"status": 429, "body": "", "headers": {"Retry-After": "1"}}
            return ok({"done": True})

        c = self.make_client(handler)
        self.assertEqual(c.get("/v1/x"), {"done": True})
        self.assertEqual(self.sleeps, [30])

    def test_5xx_retried_once(self):
        c = self.make_client(lambda *_: {"status": 503, "body": "", "headers": {}})
        with self.assertRaises(HevyApiError) as ctx:
            c.get("/v1/x")
        self.assertEqual(ctx.exception.status, 503)
        self.assertEqual(len(self.transport.calls), 2)

    def test_5xx_then_success(self):
        seq = [{"status": 500, "body": "", "headers": {}}, ok({"fine": 1})]
        c = self.make_client(lambda *_: seq.pop(0))
        self.assertEqual(c.get("/v1/x"), {"fine": 1})
        self.assertEqual(len(self.transport.calls), 2)

    def test_network_error_retried_once(self):
        calls = {"n": 0}

        def handler(*_):
            calls["n"] += 1
            if calls["n"] == 1:
                raise TimeoutError("slow")
            return ok({"ok": 1})

        c = self.make_client(handler)
        self.assertEqual(c.get("/v1/x"), {"ok": 1})

    def test_4xx_raises_api_error(self):
        c = self.make_client(lambda *_: {"status": 404, "body": "not found", "headers": {}})
        with self.assertRaises(HevyApiError) as ctx:
            c.get("/v1/routines/nope")
        self.assertEqual(ctx.exception.status, 404)

    def test_nan_json_fails_closed(self):
        c = self.make_client(lambda *_: {"status": 200, "body": '{"weight": NaN}', "headers": {}})
        with self.assertRaises(SyncError):
            c.get("/v1/x")
        c2 = self.make_client(lambda *_: {"status": 200, "body": "", "headers": {}})
        with self.assertRaises(SyncError):
            c2.get("/v1/x")

    def test_rate_window_budget(self):
        window = RateWindow(limit=3, window=300)
        for _ in range(3):
            window.acquire(100.0)
        with self.assertRaises(RateWindowExhausted) as ctx:
            window.acquire(120.0)
        self.assertEqual(ctx.exception.retry_at, 400.0)
        window.acquire(400.0)  # new window
        self.assertEqual(window.snapshot(400.0)["used"], 1)

    def test_client_enforces_rate_window(self):
        window = RateWindow(limit=2, window=300)
        c = self.make_client(lambda *_: ok({"ok": 1}))
        c.rate_window = window
        c.get("/v1/a")
        c.get("/v1/b")
        with self.assertRaises(RateWindowExhausted):
            c.get("/v1/c")


class TestRefresh(unittest.TestCase):
    @staticmethod
    def store_with(access, refresh):
        return TestRetryAndRateLimit.store_with(access, refresh)

    def test_401_refreshes_once_and_retries(self):
        saved = []

        class RecordingStore(TokenStore):
            def save(self, access_token, refresh_token):
                saved.append(("refresh", refresh_token))
                saved.append(("access", access_token))
                super().save(access_token, refresh_token)

        store = RecordingStore()
        store.access_token, store.refresh_token = "old-access", "old-refresh"
        refresher_calls = []

        def refresher(refresh):
            refresher_calls.append(refresh)
            return {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 3600}

        def handler(method, path, params, headers):
            if headers["Authorization"] == "Bearer new-access":
                return ok({"ok": 1})
            return {"status": 401, "body": "", "headers": {}}

        sleeps = []
        client = HevyClient(transport=Recorder(handler), token_store=store, refresher=refresher,
                            clock=Clock(), sleep=sleeps.append)
        self.assertEqual(client.get("/v1/user/info"), {"ok": 1})
        self.assertEqual(refresher_calls, ["old-refresh"])
        self.assertEqual(saved, [("refresh", "new-refresh"), ("access", "new-access")])
        self.assertEqual(store.refresh_token, "new-refresh")
        self.assertEqual(store.access_token, "new-access")

    def test_single_flight_refresh_across_threads(self):
        store = TokenStore()
        store.access_token, store.refresh_token = "old", "old-r"
        calls = {"n": 0}
        lock = threading.Lock()

        def refresher(refresh):
            time.sleep(0.05)
            with lock:
                calls["n"] += 1
            return {"access_token": "new", "refresh_token": "new-r"}

        def handler(method, path, params, headers):
            if headers["Authorization"] == "Bearer new":
                return ok({"ok": 1})
            return {"status": 401, "body": "", "headers": {}}

        client = HevyClient(transport=Recorder(handler), token_store=store, refresher=refresher,
                            clock=Clock(), sleep=lambda s: None)
        results, errors = [], []

        def worker():
            try:
                results.append(client.get("/v1/routines"))
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 6)
        self.assertEqual(calls["n"], 1)          # one refresh redeemed across all threads
        self.assertEqual(client.refresh_calls, 1)
        self.assertEqual(store.refresh_token, "new-r")

    def test_refresh_failure_requires_reconnect(self):
        store = self.store_with("old", "old-r")

        def refresher(_):
            raise RuntimeError("invalid_grant")

        client = HevyClient(transport=Recorder(lambda *_: {"status": 401, "body": "", "headers": {}}),
                            token_store=store, refresher=refresher, clock=Clock(), sleep=lambda s: None)
        with self.assertRaises(ReconnectRequired):
            client.get("/v1/routines")

    def test_second_401_after_refresh_requires_reconnect(self):
        store = self.store_with("old", "old-r")
        client = HevyClient(transport=Recorder(lambda *_: {"status": 401, "body": "", "headers": {}}),
                            token_store=store,
                            refresher=lambda r: {"access_token": "a2", "refresh_token": "r2"},
                            clock=Clock(), sleep=lambda s: None)
        with self.assertRaises(ReconnectRequired):
            client.get("/v1/routines")
        self.assertEqual(client.refresh_calls, 1)

    def test_missing_tokens_requires_reconnect(self):
        client = HevyClient(transport=Recorder(lambda *_: ok({})), token_store=TokenStore(),
                            refresher=lambda r: self.fail(), clock=Clock(), sleep=lambda s: None)
        with self.assertRaises(ReconnectRequired):
            client.get("/v1/routines")

    @staticmethod
    def fail():
        raise AssertionError("should not be called")


class TestTypedEndpoints(unittest.TestCase):
    def client(self, handler):
        return HevyClient(transport=Recorder(handler), token_store=TestRetryAndRateLimit.store_with("t", "r"),
                          refresher=TestRetryAndRateLimit.fail_refresh, clock=Clock(), sleep=lambda s: None)

    def test_get_all_pages_paginates_and_clamps(self):
        def handler(method, path, params, headers):
            page = params["page"]
            if page == 1:
                return ok({"page": 1, "page_count": 3, "routines": [{"id": 1}, {"id": 2}]})
            if page == 2:
                return ok({"page": 2, "page_count": 3, "routines": [{"id": 3}]})
            return ok({"page": 3, "page_count": 3, "routines": [{"id": 4}]})

        c = self.client(handler)
        items = c.get_all_pages("/v1/routines", "routines", "routines", params={"pageSize": 50})
        self.assertEqual([i["id"] for i in items], [1, 2, 3, 4])
        self.assertEqual([call["params"]["pageSize"] for call in c.transport.calls], [10, 10, 10])
        self.assertEqual([call["params"]["page"] for call in c.transport.calls], [1, 2, 3])

    def test_get_all_pages_empty(self):
        c = self.client(lambda *_: ok({"page": 1, "page_count": 0, "exercise_templates": []}))
        self.assertEqual(c.get_all_pages("/v1/exercise_templates", "exercise_templates", "exercise_templates"), [])
        self.assertEqual(len(c.transport.calls), 1)
        self.assertEqual(c.transport.calls[0]["params"]["pageSize"], 100)

    def test_get_workout_events_pages(self):
        def handler(method, path, params, headers):
            if params["page"] == 1:
                return ok({"page": 1, "page_count": 2, "events": [
                    {"type": "updated", "workout": {"id": "w1"}}, {"type": "deleted", "id": "w2"}]})
            return ok({"page": 2, "page_count": 2, "events": [{"type": "updated", "workout": {"id": "w3"}}]})

        c = self.client(handler)
        res = c.get_workout_events("2026-10-01T00:00:00Z")
        self.assertEqual(len(res["events"]), 3)
        self.assertEqual(res["ignored"], [])
        self.assertEqual(c.transport.calls[0]["params"]["since"], "2026-10-01T00:00:00Z")

    def test_profile_and_count(self):
        c = self.client(lambda method, path, params, headers: ok({"data": {"id": "u1", "weight_unit": "kg"}})
                        if path == "/v1/user/info" else ok({"workout_count": 42}))
        self.assertEqual(c.get_profile()["id"], "u1")
        self.assertEqual(c.get_workout_count(), 42)

    def test_profile_and_count_malformed(self):
        c = self.client(lambda method, path, params, headers: ok({"data": None})
                        if path == "/v1/user/info" else ok({"workout_count": "42"}))
        with self.assertRaises(SyncError):
            c.get_profile()
        with self.assertRaises(SyncError):
            c.get_workout_count()


if __name__ == "__main__":
    unittest.main()
