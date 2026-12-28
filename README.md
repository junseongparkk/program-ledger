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
- **“Did it work?”** Epley estimated 1RM, volume load, working sets, adherence, RPE and a control group from unchanged lifts. Thin data for a lift (fewer than 3 eligible e1RM sessions or fewer than 2 working sets on a side) returns **Too early**. No causal wording; every card lists its limits.
- **One-click demo.** One self-contained HTML report built from a synthetic 12-week training log (72 sessions, Push A with three snapshots, one Improved card, one Too early card). No account, no network, no AI model, no body measurements.

The core engine, CLI, unit tests and offline QA gate run offline with the Python 3.12
standard library only; there are no third-party dependencies. The optional headless UI
check (`tools/ui_check.py`) additionally needs Playwright and Chromium.

## Live site and deployment boundary

- **Public repository:** https://github.com/junseongparkk/program-ledger (MIT, `main` branch, 38 tracked files).
- **Live static site (GitHub Pages, `gh-pages` branch):**
  - https://junseongparkk.github.io/program-ledger/ : landing page
  - https://junseongparkk.github.io/program-ledger/demo/ : this sample report (offline copy)
  - https://junseongparkk.github.io/program-ledger/connect/ : Connect with Hevy
  - https://junseongparkk.github.io/program-ledger/oauth/callback : registered redirect URI. GitHub Pages serves `/oauth/callback/`; the slash-less form gets a 301 to it with the query string preserved.
  - https://junseongparkk.github.io/program-ledger/privacy/ : privacy policy
  - https://junseongparkk.github.io/program-ledger/healthz : `{"status":"ok","service":"program-ledger"}`
- **Hevy OAuth app:** `Program Ledger` (Development; up to 10 test accounts; 0 connected).
  - Client ID: `33b7bc137ab24b15a4dbf2f8eb8c03fd`
  - Redirect URI (1 registered, up to 5 allowed): `https://junseongparkk.github.io/program-ledger/oauth/callback` (no trailing slash)
  - Scopes: `read-routine`, `read-workout`, `read-exercise`, `read-profile` (read-only)
  - Authorize endpoint: `https://hevy.com/oauth/authorize` · Token endpoint: `https://hevy.com/api/token`
- **Static vs server boundary.** The live site is static HTML on GitHub Pages. It runs no server, keeps no database and sets no cookie. `/connect/` creates a random state value in the browser and sends the visitor to Hevy's consent screen. `/oauth/callback` is a static page that reports the outcome: access declined, an error, or "Hevy approved: one more step". It does not exchange the authorization code for tokens and stores nothing.
- **Not deployed:** the hosted OAuth server (server-side code exchange at `/oauth/callback`, state storage, encrypted token storage, session cookie, sync pipeline, "Delete my data" and "Disconnect" endpoints, Postgres) is designed but not implemented or deployed yet, and it is not part of this repository.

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

- **Did it work? (v2, Bench Press)** → **Improved +4.2% estimated 1RM** (108.0 → 112.5 kg; 6 routine sessions and 6 eligible e1RM sessions on each side), volume load −1.1%, working sets 3 → 4, RPE 8.5 → 8.5, control group unchanged (median 0%, 3 eligible unchanged lifts), six stated caveats.
- **Did it work? (v3, three affected lifts)** → **Too early: Overhead Press (Barbell) has 2 eligible e1RM sessions after the change (need at least 3)**. The unchanged Bench Press lift there is 6 vs 2 eligible sessions, so it is listed as descriptive only and left out of the control median and flag.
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
| Minimum | ≥ 3 eligible e1RM observation sessions for that exercise on each side and ≥ 2 working sets for the exercise on each side; otherwise too_early (checked before any verdict). An eligible e1RM session is a window session where that exercise was logged with at least one eligible working set; the routine session count alone never qualifies a lift |
| Sample counts | Each exercise card reports three counts per side: routine sessions in the window sample, exercise sessions that logged that exercise, and eligible e1RM sessions |
| Verdict (per affected lift) | too_early first, then improved when median estimated 1RM change ≥ +2.0%; regressed when ≤ −2.0%; flat (shown as “No clear change”) when > −2.0% and < +2.0% |
| Overall verdict | too_early if no affected lift has enough data; mixed if at least one measured lift is improved and at least one other measured lift is regressed; otherwise improved or regressed if any measured lift is improved or regressed; otherwise flat (No clear change) |
| Adherence | sessions in the 28-day window ÷ weeks covered (clipped to first logged session and to as-of) |
| Control | exercises in the same routine trained on both sides of the change that the change did not touch and that have eligible weighted sets on each side; a lift is identified by `(exercise_template_id, occurrence)`, so an untouched first occurrence of a repeated template stays a control candidate when a later occurrence is changed. A control lift enters the control median and flag only with ≥ 3 eligible e1RM sessions on each side; one with fewer is shown as descriptive only (n=X vs n=Y) and left out of the median and flag. Flagged when the overall verdict is improved or regressed and an eligible unchanged lift moves in the same direction as the primary affected lift (the measured lift with the largest absolute change) by ≥ max(2.0%, 50% of that lift's percent change). A flagged control lift means the change is not isolated evidence. The card lists candidates, eligible, descriptive-only and excluded counts with the reason for each exclusion |
| Repeated templates | exercises are matched by `(exercise_template_id, occurrence)` in the diff, affected-exercise split, evidence series, workout exercises and control group. Each occurrence has its own series and sample counts; the second occurrence is labelled “(occurrence 2)”. An unchanged occurrence stays eligible for the control group |
| Language | no causal wording; the guard in `language.py` fails the build if a phrase like “proves”, “caused”, “due to”, “led to” appears |

---

## Hevy API alignment

Read-only scopes requested (never more): `read-routine`, `read-workout`, `read-exercise`, `read-profile`.

| Purpose | Endpoint | Notes |
|---|---|---|
| Profile / display units | `GET /v1/user/info` | response wrapped in `{data: …}` |
| Routines | `GET /v1/routines`, `GET /v1/routines/{routineId}` | `pageSize` max 10; no routine history from the API |
| Folders | `GET /v1/routine_folders` | `pageSize` max 10 |
| Workouts backfill | `GET /v1/workouts`, `GET /v1/workouts/count` | `pageSize` max 10, newest first |
| Incremental | `GET /v1/workouts/events?since=` | updated carries the full workout, deleted carries `id` + `deleted_at` |
| Templates | `GET /v1/exercise_templates` | `pageSize` max 100 |

Client behaviour in `hevy_client.py` (all offline-tested):

- `pageSize` is clamped to the documented cap for the endpoint.
- **429** has an empty body and no `Retry-After` header → fixed backoff 30 s → 60 s → 120 s, then `SyncPaused` with a retry time 300 s later. A `Retry-After` header is ignored rather than relied on.
- 5xx / network error → one retry, then a sync error.
- **401** → one refresh; refresh tokens are single-use: the rotated refresh token is persisted before the new access token is used, and concurrent 401s share one refresh (single flight). A failed refresh raises `ReconnectRequired`.
- Rate window: process-local fixed 5-minute window, 1,000 requests.
- JSON is parsed with NaN/Infinity rejected (`strict_json_loads`).

Not used: any write endpoint, body measurements, pinned notes endpoints (notes arrive embedded in routines), media URLs, AI/LLM services.

---

## Privacy & security notes

- Data minimised: profile display fields, routine snapshots, workout cache without `media`, exercise templates.
- No AI model or LLM; data is never used to train models; nothing is aggregated across users, sold or shared.
- Deletion: deleting a connected account removes its snapshots and tokens; disconnecting in Hevy's “Apps and AI plugins” ends access immediately.
- Secrets (client secret, tokens) are server-side only; nothing secret is stored in this repository.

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
| Deletion of workouts | `hevy_client.apply_workout_events` and `Ledger.apply_events` handle `deleted` events; deleted workouts leave timelines and evidence | `tests/test_client.py::TestParsing::test_deleted_event_without_timestamp_still_deletes`; `tests/test_ledger.py::TestFixturePipeline::test_events_delete_workout_and_shrink_evidence`. | Account-level “Delete my data” (snapshots + tokens) is a hosted-app operation; no server or token store is included here. |
| Per-account isolation | Each `Ledger` instance holds one account's snapshots and workouts in memory; nothing is aggregated across accounts | The demo is built from one synthetic account only. | Multi-tenant storage keys, server separation and access control are outside this package. |
| No AI model or LLM | Standard library only; the demo page makes no network requests | `qa_check.py` and `tools/ui_check.py` assert zero external references and zero external requests. | None. |

---

## Testing

```bash
python3 -m unittest discover -s tests -v     # 9 suites, 232 tests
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

`qa_check.py` reports the UI step separately: it ends with `ALL PASS` only when the UI check ran and passed, and with `ALL PASS (UI SKIPPED)` when the browser was absent (exit code 0). With `--require-ui` a skipped UI check is a failure (non-zero exit code), so a release gate cannot pass without Chromium.

The submission archive includes a `qa_logs/` folder with the captured console output of the unit
tests, `cli replay`, `cli demo`, `tools/ui_check.py`, `qa_check.py`, a per-snapshot SHA-256
recomputation, the environment details, and a SHA-256 manifest of the archive contents. Each log
header records the UTC start time and the SHA-256 source digest of the repository files it ran
against. The UI check log states whether headless Chromium actually ran or the check was skipped.
The archive file's own SHA-256 is recorded beside the ZIP as `Program_Ledger_Submission_JunseongPark.zip.sha256`
(it cannot be embedded inside the archive without changing its own digest).

---

## Author

Junseong Park · Independent researcher · B.B.A., Korea University

---

## License

MIT. See `LICENSE`.

Program Ledger is an independent companion for Hevy and is not affiliated with or endorsed by Hevy.
