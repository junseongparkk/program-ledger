# Program Ledger

**The changelog for your Hevy routine.**

See what changed in your Hevy routine, when, and whether it worked.

Hevy overwrites a routine when you edit it and keeps no history. Program Ledger is a
read-only companion that preserves every distinct routine version it observes at sync
time, shows what changed between versions, and compares your training before and after
the change. When snapshots are missing, routine-linked workouts can help reconstruct
some structural changes, but they cannot recover every edit or every intermediate
version. Every comparison lists its numbers and the limits behind them.

- **Snapshot identity.** Every routine is normalised to a schema-aligned canonical representation of the routine fields used by the ledger (aligned with the Hevy Public API Routine schema) and hashed with SHA-256.
- **Deterministic diff.** Exercises added, removed or re-ordered; sets, rep ranges, rest, supersets, pinned notes, folder and title.
- **Reconstruction.** Before you have two snapshots, `workout.routine_id` history shows structural changes. Higher weight or reps stays in a separate *progression* lane.
- **“Did it work?”** Epley estimated 1RM, volume load, working sets, adherence, RPE and a control group from unchanged lifts. Thin data for a lift (fewer than 3 eligible e1RM sessions on a side, where an eligible e1RM session contains at least one eligible working set) returns **Too early**. Every summary states its measurement coverage and, when only some affected lifts are measured, says so in the verdict itself: `Improved +4.2% estimated 1RM · Bench Press (Barbell) · 1 of 1 affected lift measured; 0 Too early`, `Improved on measured lifts +3.8% estimated 1RM · Bench · 1 of 3 affected lifts measured; 2 Too early`, `Mixed across measured lifts (…) · 2 of 3 affected lifts measured (1 Improved, 1 Regressed); 1 Too early`, or `Too early: <reason> · 0 of 3 affected lifts measurable`. No causal wording; every card lists its limits.
- **One-click demo.** One self-contained HTML report built from a synthetic 12-week training log (72 sessions, Push A with three snapshots, one Improved card, one Too early card). No account, no network, no AI model, no body measurements.

### Feature status

| Feature | Status | What it means |
|---|---|---|
| Offline demo | Available | One-click HTML report from a synthetic 12-week log; no account, no network |
| Core Python engine and CLI | Available offline | Local processing, determinism replay and unit tests; standard library only |
| Hevy OAuth preview | Preview only | Consent-flow preview on GitHub Pages; no account connection, code exchange or token storage |
| Hosted account sync | Not deployed | Backend, code exchange, encrypted token storage and sync pipeline are designed but not built |
| Delete my data / Disconnect | Not available yet | Hosted backend features; planned |

The core engine, CLI, unit tests and offline QA gate run offline with the Python 3.12
standard library only; there are no third-party dependencies. The optional headless UI
check (`tools/ui_check.py`) additionally needs Playwright and Chromium.

## Live site and deployment boundary

- **Public repository:** https://github.com/junseongparkk/program-ledger (MIT, `main` branch, 38 tracked files).
- **Live static site (GitHub Pages, `gh-pages` branch):**
  - https://junseongparkk.github.io/program-ledger/ : landing page
  - https://junseongparkk.github.io/program-ledger/demo/ : this sample report (offline copy)
  - https://junseongparkk.github.io/program-ledger/connect/ : Hevy authorization flow preview (connection is not yet enabled)
  - https://junseongparkk.github.io/program-ledger/oauth/callback : registered redirect URI. GitHub Pages serves `/oauth/callback/`; the slash-less form gets a 301 to it with the query string preserved.
  - https://junseongparkk.github.io/program-ledger/privacy/ : privacy policy
  - https://junseongparkk.github.io/program-ledger/healthz : static deployment marker, body `{"status":"ok","service":"program-ledger"}`
- **Hevy OAuth app:** `Program Ledger` (Development; up to 10 test accounts; 0 connected). Dashboard status checked: 2026-12-28 (UTC); the test-account limit and connected count are console state and can change.
  - Client ID: `33b7bc137ab24b15a4dbf2f8eb8c03fd`
  - Redirect URI (1 registered, up to 5 allowed): `https://junseongparkk.github.io/program-ledger/oauth/callback` (no trailing slash)
  - Scopes: `read-routine`, `read-workout`, `read-exercise`, `read-profile` (read-only)
  - Authorize endpoint: `https://hevy.com/oauth/authorize` · Token endpoint: `https://hevy.com/api/token`
- **Hevy approval gate (go-live condition).** Public account connection remains disabled until Hevy has reviewed and approved the OAuth integration. Development-mode testing is limited to the accounts and uses permitted by Hevy (up to 10 test accounts at the time of writing). Approval status will be updated here before public connection is enabled; until then `/connect/` stays labelled `Preview Hevy authorization flow` and does not enable a connection.
- **Static vs server boundary.** The live site is static HTML on GitHub Pages. It runs no server, keeps no database, sets no cookie and has no server-side storage. `/connect/` is labelled `Preview Hevy authorization flow`: it creates a random 32-byte `state` value as browser-local temporary state in the tab's `sessionStorage` and sends the visitor to Hevy's consent screen, and it states that account connection is not yet enabled. `/oauth/callback` is a static page that compares the returned `state` with the value saved in `sessionStorage` and removes the saved value after the check, so a response cannot be replayed. It reports the outcome: access declined, an error, a missing, mismatched or already-used state (refused), or `Approval received; account connection is not available in this preview`. It does not exchange the authorization code for tokens, stores no token and persists no account or workout data.
- **Release alignment.** This README and the live `gh-pages` site were published together on 2026-12-28 (KST). The matching static-site commit on `gh-pages` is `3ee55e5ee48d691989fde148238414b9b9cfee35`; the matching code and README are in the `main` commit that contains this file.
- **Not deployed:** the hosted OAuth server (server-side code exchange at `/oauth/callback`, state storage, encrypted token storage, session cookie, sync pipeline, "Delete my data" and "Disconnect" endpoints, Postgres) is designed but not implemented or deployed yet, and it is not part of this repository.

**`/healthz` is a static deployment marker** served by GitHub Pages. It confirms that the marker file is published; it does not probe a backend, database, OAuth service or sync worker. No hosted backend is currently deployed.

---

## Quick start

Run these commands from the project root (the folder that contains this README).

```bash
# 1) Rebuild the one-click demo report (writes demo/program-ledger-demo.html)
python3 -m program_ledger.cli demo

# 2) Determinism digest: rebuilds every timeline, diff and evidence card twice
python3 -m program_ledger.cli replay

# 3) Unit tests (standard library unittest)
python3 -m unittest discover -s tests -v

# 4) Full offline QA gate
python3 qa_check.py
```

Open `demo/program-ledger-demo.html` in a browser. The page is static HTML with a small inline script for tab switching, copy/download and an in-browser SHA-256 **Verify** button.

### Other commands

```bash
python3 -m program_ledger.cli timeline --routine pl-push-a        # print a routine timeline
python3 -m program_ledger.cli diff a.json b.json                 # diff two raw Hevy routines
python3 -m program_ledger.cli verify routine.json                # canonical JSON + SHA-256
python3 -m program_ledger.cli verify routine.json --expect <hex> # check a hash
python3 -m program_ledger.cli evidence --routine pl-push-a --version 2
python3 -m program_ledger.cli export --routine pl-push-a --out push-a.json
```

---

## What the demo shows

Sample data (synthetic, clearly labelled):

| Routine | Timeline |
|---|---|
| **Push A** | `Log start` (reconstructed: Bench, OHP, Cable Fly, Dip) → `v1` snapshot (Oct 12) → `v2` snapshot (Oct 26: Bench 3 → 4 sets, weight 80 → 82.5 kg, rep target 8–12 → 5–8, rest 120 → 90 s, note added) → `v3` snapshot (Dec 23: renamed, moved folder, Incline Dumbbell Press added, Cable Fly removed, OHP + Triceps supersetted, Triceps reps 12 → 15) |
| **Pull A** | one snapshot, 24 sessions, progression lane |
| **Legs A** | one snapshot, 12 sessions, progression lane |

- **Did it work? (v2, Bench Press)** → **Improved +4.2% estimated 1RM · Bench Press (Barbell) · 1 of 1 affected lift measured; 0 Too early** (108.0 → 112.5 kg; 6 routine sessions and 6 eligible e1RM sessions on each side), volume load −1.1%, working sets 3 → 4, RPE 8.5 → 8.5, control group unchanged (median 0%, 3 eligible unchanged lifts), six stated caveats.
- **Did it work? (v3, three affected lifts)** → **Too early: Overhead Press (Barbell) has 2 eligible e1RM sessions after the change (need at least 3). · 0 of 3 affected lifts measurable**. The unchanged Bench Press lift there is 6 vs 2 eligible sessions, so it is listed as descriptive only and left out of the control median and flag.
- **Descriptive, not causal.** Every evidence card shows its `confidence: descriptive, not causal` line and the eligible e1RM session counts for each lift it scores; the overall summary adds how many of the affected lifts could be measured.
- **Verify** in the diff view recomputes the snapshot SHA-256 in your browser from the canonical JSON and compares it with the stored hash. Verify checks that the exported canonical JSON matches its SHA-256 digest. It does not independently prove who captured the snapshot or when.
- **Open methods** states every formula, window, threshold, exclusion rule and API behaviour.

Screenshots (captured from the demo page with headless Chromium, see `tools/ui_check.py`):

| | |
|---|---|
| `demo/screenshots/00-landing.png` | First screen at 1440×900 (hero, routine and view tabs, timeline above the fold) |
| `demo/screenshots/01-timeline.png` | Timeline with Snapshot / Reconstructed badges and progression lane |
| `demo/screenshots/02-diff.png` | Diff v1 → v2 (Before → After, hash, Verify) |
| `demo/screenshots/03-evidence.png` | Did it work? · Improved |
| `demo/screenshots/04-evidence-too-early.png` | Did it work? · Too early |
| `demo/screenshots/05-mobile-timeline.png` | Mobile timeline (390 px) |
| `demo/screenshots/06-open-methods.png` | Open methods |
| `demo/screenshots/07-mobile-evidence.png` | Mobile evidence card |

---

## Repository layout

```
program_ledger/
  canonical.py     normalisation (Hevy API shapes) + canonical JSON + SHA-256
  diff.py          deterministic diff engine, summary, affected-exercise split
  reconstruct.py   signatures from workout.routine_id, progression lane
  evidence.py      "Did it work?" card: Epley e1RM, volume, sets, adherence, RPE, control, caveats
  timeline.py      merge snapshots with reconstructed versions (7-day de-duplication)
  ledger.py        in-memory sync pipeline: idempotent snapshots, workouts, events
  hevy_client.py   offline-testable client: pagination caps, 429 backoff, single-flight refresh
  language.py      causal-language guard (fail closed)
  format.py        time / number / median helpers
  report.py        the one-click HTML report
  cli.py           command line entry points
fixtures/
  sample_12week.json   synthetic 12-week log (72 workouts, 3 syncs, 14 templates)
tools/
  build_fixture.py     rebuilds the fixture deterministically
  ui_check.py          headless Chromium checks + screenshots (Playwright, optional)
demo/
  program-ledger-demo.html   generated, committed, self-contained
  screenshots/               8 captures from ui_check.py
tests/                       unittest suites (canonical, diff, reconstruct, evidence, timeline, client, ledger, openapi alignment, hard rules)
qa_check.py                  offline QA gate
LICENSE                      MIT
```

---

## How the snapshot hash works

1. Take the Hevy Routine payload (`GET /v1/routines` or `/v1/routines/{routineId}`).
2. Normalise it:

```json
{"v":1,"type":"routine","id":"pl-push-a","title":"Push A","folder_id":1,
 "exercises":[{"index":0,"title":"Bench Press (Barbell)","exercise_template_id":"05293BCA",
   "superset_id":null,"rest_seconds":120,"pinned_notes":["Elbows tucked"],
   "sets":[{"index":0,"type":"normal","weight_kg":80,"reps":null,
            "rep_range":{"start":8,"end":12},"distance_meters":null,
            "duration_seconds":null,"custom_metric":null}]}]}
```

3. Serialise with sorted keys, no whitespace, UTF-8 text; hash with SHA-256 (lowercase hex, 64 characters).
4. Store a new snapshot only when the hash is new for that routine.

**Superset IDs: snapshot identity vs diff.** The canonical routine keeps the raw `superset_id` value from the API payload, so the snapshot hash distinguishes a superset whose members are unchanged but whose `superset_id` number was re-issued (for example 0 → 42). The diff engine compares superset group membership only, so that new snapshot shows zero changes. This is intentional: the hash records the routine field values observed at sync time, and the diff reports what changed in the routine's meaning. A re-issued ID alone therefore creates a new snapshot with an empty diff, and its evidence card has no affected lift to score. The timeline, the diff view and the evidence card state this explicitly: “Snapshot payload changed; no structural diff”.

**Scope of what is preserved.** Program Ledger preserves every distinct routine version it
observes at sync time. A snapshot is recorded only when a sync sees a routine whose hash is
new. Edits made between two syncs, edits reverted before the next sync, and edits that do
not change the structural workout signature (rep ranges, rest, notes) are not recovered from
workouts: routine-linked workouts can reconstruct some structural changes, but they cannot
recover every edit or every intermediate version.

**What Verify checks.** Verify checks that the exported canonical JSON matches its SHA-256
digest. It does not independently prove who captured the snapshot or when: anyone who can
rewrite both the JSON and the stored hash would also get a match. Independent evidence of
capture time or origin would need a signed manifest, a server-side append-only log or an
external timestamp, none of which the demo includes.

Normalisation rules (the same in Python and in the in-page Verify button):

- Keys sorted; array order kept (exercise order, set order is defined by Hevy's `index` and densified to 0..n-1).
- Missing field = `null`. Empty range `{start: null, end: null}` = `null`.
- Numbers must be finite (NaN / Infinity raises and refuses to snapshot). Round to 0.001, half-up; integers stored as integers; `-0` → `0`. Numeric strings are parsed.
- Strings are NFC-normalised and trimmed; empty string stays distinct from `null`.
- Excluded as volatile: `updated_at`, `created_at`, `pinned_notes[].id`, `pinned_notes[].created_at` (Hevy recreates note IDs on every update), the deprecated merged `notes` string, and workout `media`.
- The deprecated `notes` string is used only when `pinned_notes` is absent or empty.

Known-answer vector used by the tests:

```
ea88d166a95e5dc84602826a46cda55234498feb4ac28dd486bc2bb1ea506aa2
```

---

## Diff engine

- Alignment: exercises keyed by `exercise_template_id` with an occurrence ordinal. A key present in both versions is the same exercise, so added / removed / matched apart come out of the key match directly.
- Occurrence key through the pipeline: every change carries `exercise_template_id` and `exercise_occurrence` (the zero-based occurrence ordinal). `affected_exercises()`, the evidence series, workout matching and the control group all use the same `(exercise_template_id, occurrence)` key. When a template appears twice in a routine, only the changed occurrence is scored, the other occurrence stays in the control group on its own, and the second occurrence is labelled “(occurrence 2)” in change rows and evidence cards.
- Occurrence ordinals are positional, not persistent IDs: `(exercise_template_id, occurrence)` distinguishes repeated templates by their order within a routine, not by a stable exercise-instance ID. When a repeated template is inserted or removed before another occurrence, positions shift and historical identity can be ambiguous. Hevy's API provides no stable exercise-instance ID, so the ledger reports matches by position and does not claim a stable identity; read an occurrence's series across such an edit with caution.
- Empty diff on a new snapshot: when the payload changed but the diff has no structural difference (for example a re-issued `superset_id`), `summarize()` reports “Snapshot payload changed; no structural diff” (`payload_changed_no_structural_diff: true`) and the timeline, diff view and evidence card say so instead of leaving an unexplained empty diff.
- Re-ordering: reported for the smallest set of exercises that moved (outside a Longest Increasing Subsequence of matched positions).
- Supersets: compared by group membership (a group needs ≥ 2 members), never by the arbitrary `superset_id` number. A re-issued `superset_id` (same members, different number) is an empty diff while the snapshot hash changes (see “How the snapshot hash works”).
- Notes: compared by text (oldest first); added / removed / changed.
- Sets: count changes (`sets_added` / `sets_removed`) plus per-field changes (`type`, `weight_kg`, `reps`, `rep_range`, `distance_meters`, `duration_seconds`, `custom_metric`). A target change that applies to every set identically is merged to one row: “weight target 80 kg → 82.5 kg (sets 1–3)”.
- Significance: major = added/removed/reordered exercise, superset, set count, any target change; minor = rename, folder, rest, set type, notes, exercise title.
- Every change has a deterministic id: first 12 hex of `SHA-256(canonical_json({kind, path, before, after, exercise, occurrence}))`.
- Only routine targets are diffed. Weights or reps performed in workouts never create a program change.

Change kinds: `routine_renamed`, `folder_moved`, `exercise_added`, `exercise_removed`, `exercise_reordered`,
`exercise_title_changed`, `superset_changed`, `sets_added`, `sets_removed`, `set_type_changed`,
`weight_target_changed`, `reps_target_changed`, `rep_range_changed`, `distance_target_changed`,
`duration_target_changed`, `custom_metric_changed`, `rest_changed`, `note_added`, `note_removed`,
`note_changed`, `set_field_changed`.

---

## Reconstruction from workouts

- Uses workouts with `routine_id` equal to the routine (deleted workouts excluded), sorted by `start_time`.
- Session signature: ordered list of `(exercise_template_id, occurrence, set count, set types, superset group)`. Loads and reps are excluded.
- A run of consecutive sessions with the same signature is one structural version.
- A boundary is accepted only when the new signature persists for a second session, or is the latest session (confidence `high` vs `possible`). Single-session anomalies are listed as `transient` and not shown as changes.
- A reconstructed boundary within 7 days of a snapshot with the same signature is dropped; the snapshot records it exactly.
- Progression lane: same signature, top working set (Epley e1RM) up ≥ 0.5% versus the previous session.

---

## “Did it work?” rules (published in Open methods)

| Rule | Value |
|---|---|
| Estimated 1RM | Epley `weight_kg × (1 + reps / 30)` on the best eligible working set of a session |
| Eligible for e1RM | type `normal` or `failure`, weight > 0, 1–12 reps (warm-up and drop sets excluded) |
| Working sets | type `normal` or `failure`; drop sets count in volume load only; warm-up sets excluded everywhere |
| Volume load | Σ `weight_kg × reps` over working sets and drop sets; sets without weight excluded and counted |
| Windows | Before: up to the 6 most recent routine sessions in the 28 days before the change. After: first 6 routine sessions in the 28 days after, up to the as-of date |
| Median | odd count → middle value; even count → mean of the two middle values |
| Rounding | per-session estimated 1RM and volume load rounded half-up to 0.1; window medians rounded half-up to 0.1. Percent change = (after − before) ÷ before × 100, computed on the rounded medians and rounded half-up to 0.1. The verdict, the control-group median and the control-group flag use those same rounded figures |
| Minimum | ≥ 3 eligible e1RM observation sessions for that exercise on each side, checked before any verdict; otherwise too_early. An eligible e1RM session is a window session where that exercise was logged with at least one eligible working set (type normal or failure, weight > 0, 1–12 reps); the routine session count alone never qualifies a lift. A separate 2-working-set floor counts all working sets on that side (set types normal or failure, including sets above 12 reps that cannot produce an estimated 1RM) and is evaluated first as an explicit field-level guard. Because every eligible e1RM session contains at least one eligible working set, 3 eligible e1RM sessions already imply at least 3 working sets: once the session minimum is met the working-set floor cannot trigger, and it only supplies a specific reason when fewer than 2 working sets were logged on a side |
| Sample counts | Each exercise card reports three counts per side: routine sessions in the window sample, exercise sessions that logged that exercise, and eligible e1RM sessions |
| Verdict (per affected lift) | too_early first, then improved when median estimated 1RM change ≥ +2.0%; regressed when ≤ −2.0%; flat (shown as “No clear change”) when > −2.0% and < +2.0% |
| Overall verdict | too_early if no affected lift has enough data; mixed if at least one measured lift is improved and at least one other measured lift is regressed; otherwise improved or regressed if any measured lift is improved or regressed; otherwise flat (No clear change). A measured lift has a verdict of Improved, Regressed or No clear change; every other affected lift counts as Too early. The summary always states its measurement coverage and, when only some affected lifts are measured, names the result as applying to the measured lifts only: `Improved +4.2% estimated 1RM · Bench Press (Barbell) · 1 of 1 affected lift measured; 0 Too early`, `Improved on measured lifts +3.8% estimated 1RM · Bench · 1 of 3 affected lifts measured; 2 Too early`, `Mixed across affected lifts (…) · 2 of 2 affected lifts measured (1 Improved, 1 Regressed); 0 Too early`, `Mixed across measured lifts (…) · 2 of 3 affected lifts measured (1 Improved, 1 Regressed); 1 Too early`, or `Too early: <reason> · 0 of 3 affected lifts measurable`. The same headline appears on the card and on the timeline |
| Adherence | sessions in the 28-day window ÷ weeks covered (clipped to first logged session and to as-of) |
| Control | exercises in the same routine trained on both sides of the change that the change did not touch and that have eligible weighted sets on each side; a lift is identified by `(exercise_template_id, occurrence)`, so an untouched first occurrence of a repeated template stays a control candidate when a later occurrence is changed. A control lift enters the control median and flag only with ≥ 3 eligible e1RM sessions on each side; one with fewer is shown as descriptive only (n=X vs n=Y) and left out of the median and flag. Flagged when the overall verdict is improved or regressed and an eligible unchanged lift moves in the same direction as the primary affected lift (the measured lift with the largest absolute change) by ≥ max(2.0%, 50% of that lift's percent change). A flagged control lift means the change is not isolated evidence. The card lists candidates, eligible, descriptive-only and excluded counts with the reason for each exclusion |
| Repeated templates | exercises are matched by `(exercise_template_id, occurrence)` in the diff, affected-exercise split, evidence series, workout exercises and control group. Each occurrence has its own series and sample counts; the second occurrence is labelled “(occurrence 2)”. An unchanged occurrence stays eligible for the control group. The occurrence ordinal is a position within the routine, not a persistent exercise-instance ID: when a repeated template is inserted or removed before another occurrence, positions shift and historical identity can be ambiguous. The API provides no stable exercise-instance ID, so the ledger matches by position and does not claim a stable identity |
| Language | no causal wording; the guard in `language.py` fails the build if a phrase like “proves”, “caused”, “due to”, “led to” appears |

---

## Hevy API alignment

Every API statement below is tagged by how it is known: an official contract, something observed in this project, or a defensive implementation assumption. Read-only scopes requested (never more): `read-routine`, `read-workout`, `read-exercise`, `read-profile`.

| Kind | What it covers here | Source and date |
|---|---|---|
| Official contract | Endpoints, response wrappers, `pageSize` caps, workout event shape, rate limits | Hevy Public API OpenAPI 0.0.1 (`https://developers.hevy.com/openapi.json`, fetched 2026-12-27 UTC; 49,523 bytes, 18 paths, SHA-256 `a1e560a1e2626b74eb0cd633289e79056596f874df957b5b7826148d96c886e3`) and the developer pages `developers.hevy.com/authentication` and `/rate-limits` (read 2026-12-27 UTC). `tests/test_openapi_alignment.py` checks the fixture and canonical forms field-for-field against schema 0.0.1 |
| Observed in this project | OAuth authorize screen for the Development app: four read-only scopes shown; Cancel returns `?error=access_denied`; 0 of 10 test accounts connected; portal authorize endpoint `https://hevy.com/oauth/authorize`, token endpoint `https://hevy.com/api/token` | Hevy OAuth console and consent screen, checked 2026-12-28 UTC. No authenticated API call has been made yet: no account is connected and no hosted server exists |
| Offline-tested behaviour | Every response-handling rule under “Client behaviour” | `program_ledger/hevy_client.py` and `tests/test_client.py`, run against a stub transport with no network |
| Defensive assumption | Clamping `pageSize`, ignoring `Retry-After` with fixed backoff, one retry on 5xx or network error | Implementation choice in `hevy_client.py`; revisit when an observed response or a contract change shows different behaviour |

Contract endpoints (OpenAPI 0.0.1, checked 2026-12-27 UTC):

| Purpose | Endpoint | Contract notes |
|---|---|---|
| Profile / display units | `GET /v1/user/info` | response wrapped in `{data: …}` |
| Routines | `GET /v1/routines`, `GET /v1/routines/{routineId}` | `pageSize` max 10; the API returns the current routine only, no history |
| Folders | `GET /v1/routine_folders` | `pageSize` max 10 |
| Workouts backfill | `GET /v1/workouts`, `GET /v1/workouts/count` | `pageSize` max 10, newest first |
| Incremental | `GET /v1/workouts/events?since=` | `updated` carries the full workout, `deleted` carries `id` + `deleted_at` |
| Templates | `GET /v1/exercise_templates` | `pageSize` max 100 |

Client behaviour in `hevy_client.py` (all offline-tested against a stub transport; the basis for each rule in brackets):

- `pageSize` is clamped to the documented cap for the endpoint. [contract]
- **429**: the rate-limits page documents an empty body and no `Retry-After` header [contract] → fixed backoff 30 s → 60 s → 120 s, then `SyncPaused` with a retry time 300 s later. A `Retry-After` header is ignored rather than relied on [defensive assumption]; the client will honour it only after an observed response or a contract change shows the header is sent.
- 5xx / network error → one retry, then a sync error. [defensive assumption]
- **401** → one refresh; refresh tokens are single-use: the rotated refresh token is persisted before the new access token is used, and concurrent 401s share one refresh (single flight). A failed refresh raises `ReconnectRequired`. [contract for the refresh flow; the rotation order is offline-tested, since the real token endpoint is never called]
- Rate window: process-local fixed 5-minute window, 1,000 requests. [contract: 1,000 requests per 5 minutes per IP, fixed window; the process-local counter is the implementation]
- JSON is parsed with NaN/Infinity rejected (`strict_json_loads`). [defensive assumption]

**Hosted rate limiter (design note for the not-yet-deployed backend).** Hevy's documented limit is 1,000 requests per 5 minutes per outbound IP address [contract], and a server calling the API for several users shares that one IP quota. The counter in `hevy_client.py` is process-local fixed-window, which is enough for the single-process offline core described here. A hosted backend that scales horizontally (several workers, processes or instances behind one shared egress IP) would need a central rate limiter keyed to the shared egress IP, or a shared-store limiter, so the combined request rate across instances stays within the limit; a process-local counter alone cannot enforce that. No hosted backend code exists in this repository.

Not used: any write endpoint, body measurements, pinned notes endpoints (notes arrive embedded in routines), media URLs, AI/LLM services.

---

## Privacy & security notes

- **Current preview does not persist account or workout data.** The static GitHub Pages preview is static HTML: no server, no database, no cookie, no server-side storage and no token storage. It keeps a short-lived OAuth `state` value in the browser's `sessionStorage` for the current tab (32 random bytes; browser-local temporary state). It does not exchange authorization codes, store access or refresh tokens, or send training data to a backend. The temporary state value is browser-local and is not an account record: the callback page compares it with the returned `state`, removes it after a single check, and refuses a response whose state is missing, mismatched or already used. No personal training data is collected.
- **Data inventory (planned hosted service).** When the hosted OAuth service is deployed, it is intended to store only: Hevy profile fields `user_id`, `username`, `name`, `profile_pic` URL, weight and distance units, and plan flag; routine and folder snapshots; a workout cache without `media`; and exercise templates. Hevy's OAuth token response returns `user_id`, `username` and `profile_pic` regardless of the requested scopes, so they are listed explicitly; they are the only token-response fields the service would keep. Any field not listed in this inventory (for example an email address or any other token-response field the service does not need) is not stored even if it is received.
- **No AI model or LLM.** Data is never used to train models; nothing is aggregated across users, sold or shared.
- **Deletion and revocation (current preview).** The current GitHub Pages preview does not exchange OAuth codes, store access or refresh tokens, or persist connected-account data; the only browser-side value is the short-lived OAuth `state` described above, which the callback page removes after the check. Account-level “Delete my data” and in-app “Disconnect” endpoints are not yet implemented or available. The synthetic demo contains no personal training data. This section will be updated when the hosted backend and its deletion workflow are deployed.
- **What the hosted service will publish before it stores data:** the deletion scope (snapshots, workout cache, refresh and access tokens, logs, backups), how soon each is removed, failure and retention exceptions, and the difference between disconnecting and deleting.
- **Secrets.** No client secret or access/refresh token is stored in this repository or by the current static preview. The future hosted OAuth service is intended to keep secrets and tokens server-side; that service has not yet been deployed.

---

## Claim-to-evidence map (what this package shows)

This repository is the offline core plus a self-contained demo. It does not include the hosted
OAuth server, storage or deployment configuration; the live site described under "Live site and
deployment boundary" is static GitHub Pages HTML from the separate `gh-pages` branch. The table
below links each claim to the file or test that backs it here, and says what is **not** covered
by this package.

| Claim | Where in this package | What the code/tests actually show | Not covered here |
|---|---|---|---|
| Read-only API use | `program_ledger/hevy_client.py` exposes only `get` / `get_all_pages` (`GET /v1/user/info`, `/v1/routines`, `/v1/routine_folders`, `/v1/workouts`, `/v1/workouts/events`, `/v1/exercise_templates`, `/v1/workouts/count`); `tests/test_hard_rules.py::TestApiAndTermsAlignment` | The offline client issues no write request and the demo names only the four read scopes. | OAuth app scope registration and the hosted server's token request are outside this package. |
| Refresh token rotation | `hevy_client.py` `TokenStore.save` (persists the rotated refresh token first) and `HevyClient._refresh` (single-flight lock) | `tests/test_client.py::TestRefresh::test_401_refreshes_once_and_retries` asserts save order `(refresh, new)` then `(access, new)`; `test_single_flight_refresh_across_threads` asserts one refresh across concurrent 401s. | The real Hevy token endpoint is never called; a transport stub is used. |
| Deletion of workouts | `hevy_client.apply_workout_events` and `Ledger.apply_events` handle `deleted` events; deleted workouts leave timelines and evidence | `tests/test_client.py::TestParsing::test_deleted_event_without_timestamp_still_deletes`; `tests/test_ledger.py::TestFixturePipeline::test_events_delete_workout_and_shrink_evidence`. | Account-level “Delete my data” (snapshots + tokens) is a hosted-app operation; it is not implemented or deployed, and no server or token store is included here. |
| In-memory single-ledger separation (offline core) | Each `Ledger` instance holds one account's snapshots and workouts in memory; nothing is aggregated across accounts | The demo is built from one synthetic account only. This shows per-instance data separation in the offline core, not hosted multi-tenant isolation. | Hosted authorization and access control (tenant storage keys, server separation, row-level access control) are not implemented or tested here; they will be added as separate test evidence when the hosted server exists. |
| Measurement coverage in the overall verdict | `evidence.py` sets `overall.coverage`, `affected_lifts`, `measured_lifts` and `too_early_lifts`, appends the coverage phrase to every overall headline, and prefixes a partial result with `on measured lifts` / `across measured lifts` | `tests/test_evidence.py::TestVerdicts` asserts the coverage string and the partial-coverage wording for improved (`Improved on measured lifts ... · 1 of 2 affected lifts measured; 1 Too early`), mixed (`Mixed across measured lifts ... · 2 of 3 affected lifts measured (1 Improved, 1 Regressed); 1 Too early`) and full-coverage mixed cards; `tests/test_ledger.py::TestFixturePipeline` asserts it for the fixture's v2 (`1 of 1 affected lift measured; 0 Too early`) and v3 (`0 of 3 affected lifts measurable`) cards | None in the offline core. |
| No AI model or LLM | Standard library only; the demo page makes no network requests | `qa_check.py` and `tools/ui_check.py` assert zero external references and zero external requests. | None. |

---

## Testing

```bash
python3 -m unittest discover -s tests -v     # 9 suites, 234 tests
python3 qa_check.py                          # unit tests + fixture/demo rebuild + replay + UI check + hard-rule scan
python3 qa_check.py --require-ui             # release gate: a skipped UI check fails
python3 tools/ui_check.py                    # headless Chromium checks + screenshots (needs Playwright)
```

`tools/ui_check.py` runs 103 checks in headless Chromium (Playwright) against the demo page and
asserts no external requests, no console errors, view and routine switching, the Verify button, the
empty states, mobile layout without horizontal overflow, and that the in-browser SHA-256 equals the
Python hash for every snapshot. It also renders a small synthetic page whose v2 snapshot only re-issued a `superset_id`
and checks that the timeline, diff view and evidence card state “Snapshot payload changed; no structural diff”.
If Chromium is not available it reports SKIPPED (use `--allow-skip` to treat that as success).

The static authorization preview on the `gh-pages` branch is checked separately with headless Chromium: 30 checks cover state creation in `sessionStorage`, a matching callback, mismatched state, missing state, reused callback, access denied, error responses, no cookies, and the wording of the connect, callback, privacy and landing pages. That check runs against the `gh-pages` site files, which are not part of this repository.

`qa_check.py` reports the UI step separately: it ends with `ALL PASS` only when the UI check ran and passed, and with `ALL PASS (UI SKIPPED)` when the browser was absent (exit code 0). With `--require-ui` a skipped UI check is a failure (non-zero exit code), so a release gate cannot pass without Chromium.

The submission archive includes a `qa_logs/` folder with the captured console output of the unit
tests, `cli replay`, `cli demo`, `tools/ui_check.py`, `qa_check.py`, a per-snapshot SHA-256
recomputation, the environment details, and a SHA-256 manifest of the archive contents. Each log
header records the UTC start time and the SHA-256 source digest of the repository files it ran
against. The environment log records the Python, Playwright and Chromium versions, the Git commit
SHA of the repository the logs were captured from, and whether the working tree was clean. The UI
check log states whether headless Chromium actually ran or the check was skipped.
The archive file's own SHA-256 is recorded beside the ZIP as `Program_Ledger_Submission_JunseongPark.zip.sha256`
(it cannot be embedded inside the archive without changing its own digest).

Release evidence is captured in this order, so a release gate cannot pass with a skipped UI check:

```bash
python3 -m unittest discover -s tests -v
python3 -m program_ledger.cli replay
python3 qa_check.py --require-ui
```

Alongside the archive, keep the Git commit SHA and clean working-tree status from the environment
log, the Python, Playwright and Chromium versions, the UTC start time and exit code in every log
header, and whether the UI step ran (`ALL PASS`) or was skipped (`ALL PASS (UI SKIPPED)`, which
`--require-ui` turns into a failure).

---

## Author

Junseong Park · Independent researcher · B.B.A., Korea University

---

## License

MIT. See `LICENSE`.

Program Ledger is an independent companion for Hevy and is not affiliated with or endorsed by Hevy.
