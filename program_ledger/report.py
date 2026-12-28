"""One-click demo report: a self-contained HTML page rendered from the ledger.

The page is static HTML (no external requests, no fonts or scripts from a CDN),
with a small inline script only for switching views, copying/downloading the
summary, and recomputing a snapshot hash in the browser (pure-JS SHA-256).
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime

from .canonical import content_hash, short_hash
from .evidence import METHOD
from .format import fmt_num, fmt_signed, occurrence_title, parse_ts, round_half_up


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _slug(routine_id: str) -> str:
    """URL-safe, unique fragment for a routine id: 'pl-push-a' -> 'push-a'."""
    s = str(routine_id).lower()
    if s.startswith("pl-"):
        s = s[3:]
    s = re.sub(r"[^a-z0-9-]+", "-", s).strip("-")
    return s or "routine"


def _dt(iso_str: str | None, *, with_time: bool = False) -> str:
    if not iso_str:
        return "n/a"
    d = parse_ts(iso_str)
    base = f"{d.strftime('%b')} {d.day}, {d.year}"
    if with_time:
        return f"{base} · {d.strftime('%H:%M')} UTC"
    return base


def _group_num(x, digits: int = 1) -> str:
    if x is None:
        return "n/a"
    if float(x).is_integer():
        return f"{int(x):,}"
    return f"{x:,.{digits}f}"


def _delta_class(v) -> str:
    if v is None or v == 0:
        return "flat"
    return "up" if v > 0 else "down"


def _range_text(r) -> str:
    if r is None:
        return "n/a"
    s, e = r.get("start"), r.get("end")
    if s is not None and e is not None:
        return f"{fmt_num(s)}–{fmt_num(e)}"
    if s is not None:
        return f"{fmt_num(s)}+"
    if e is not None:
        return f"up to {fmt_num(e)}"
    return "n/a"


_FIELD_BY_KIND = {
    "weight_target_changed": "weight_kg",
    "reps_target_changed": "reps",
    "rep_range_changed": "rep_range",
    "distance_target_changed": "distance_meters",
    "duration_target_changed": "duration_seconds",
    "custom_metric_changed": "custom_metric",
    "set_type_changed": "type",
    "rest_changed": "duration_seconds",
}


def _value_text(field: str, value, folders: dict) -> str:
    if value is None:
        return "n/a"
    if field == "folder_id":
        return folders.get(value) or f"Folder {fmt_num(value)}"
    if field == "weight_kg":
        return f"{fmt_num(value)} kg"
    if field == "rep_range":
        return _range_text(value)
    if field == "distance_meters":
        return f"{fmt_num(value)} m"
    if field == "duration_seconds":
        return f"{fmt_num(value)} s"
    if field in ("superset_id",):
        if isinstance(value, list):
            return " + ".join(value) if value else "none"
        return str(value)
    if field in ("title", "exercise_title_changed", "note"):
        return f"“{value}”"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return fmt_num(value)
    return str(value)


def change_columns(change: dict, folders: dict) -> tuple[str, str, str]:
    """(before text, after text, detail text) for the diff table."""
    kind = change["kind"]
    b, a = change.get("before"), change.get("after")
    detail = change.get("detail") or ""
    if kind == "routine_renamed":
        return _value_text("title", b, folders), _value_text("title", a, folders), ""
    if kind == "folder_moved":
        return _value_text("folder_id", b, folders), _value_text("folder_id", a, folders), ""
    if kind == "exercise_added":
        n = a.get("sets") if isinstance(a, dict) else None
        return "n/a", f"Added · {n} sets" if n is not None else "Added", detail
    if kind == "exercise_removed":
        n = b.get("sets") if isinstance(b, dict) else None
        return (f"{n} sets" if n is not None else "Present") + (f" · {detail}" if detail else ""), "n/a", ""
    if kind == "exercise_reordered":
        return f"Position {int(b) + 1}", f"Position {int(a) + 1}", ""
    if kind == "superset_changed":
        return _value_text("superset_id", b, folders), _value_text("superset_id", a, folders), ""
    if kind in ("sets_added", "sets_removed"):
        return f"{fmt_num(b)} sets", f"{fmt_num(a)} sets", detail
    if kind in ("note_added", "note_removed", "note_changed"):
        return (_value_text("note", b, folders), _value_text("note", a, folders), "")
    if kind == "exercise_title_changed":
        return _value_text("title", b, folders), _value_text("title", a, folders), ""
    field = _FIELD_BY_KIND.get(kind, "value")
    return _value_text(field, b, folders), _value_text(field, a, folders), detail


def _kind_chip(kind: str) -> str:
    label = kind.replace("_", " ")
    return f'<span class="kind">{esc(label)}</span>'


# --------------------------------------------------------------------------- #
# Demo payload
# --------------------------------------------------------------------------- #

def build_demo(ledger, meta: dict, routine_order: list[str] | None = None) -> dict:
    order = routine_order or ledger.routine_ids()
    routines = []
    for rid in order:
        tl = ledger.timeline(rid)
        snaps = ledger.routines.get(rid, {}).get("snapshots", [])
        routines.append({
            "id": rid,
            "title": tl["routine_title"],
            "folder_title": tl["folder_title"],
            "timeline": tl,
            "snapshots": [
                {"version": s["version"], "hash": s["hash"], "captured_at": s["captured_at"],
                 "canonical": s["canonical"]}
                for s in snaps
            ],
        })
    demo = {
        "meta": meta,
        "folders": {str(k): v for k, v in ledger.folder_titles().items()},
        "routines": routines,
        "method": METHOD,
        "syncs": ledger.syncs,
    }
    demo["digest"] = content_hash({k: demo[k] for k in ("meta", "folders", "routines", "method", "syncs")})
    return demo


# --------------------------------------------------------------------------- #
# Rendering: timeline
# --------------------------------------------------------------------------- #

def _verdict_badge(overall: dict) -> str:
    if not overall:
        return ""
    v = overall["verdict"]
    text = overall["headline"]
    return f'<span class="verdict {esc(v)}">{esc(text)}</span>'


def _render_timeline_entry(routine: dict, entry: dict) -> str:
    folders = routine["_folders"]
    src = entry["source"]
    if src == "snapshot":
        source_badge = '<span class="source-badge solid">Snapshot</span>'
    else:
        conf = entry.get("confidence", "possible")
        source_badge = f'<span class="source-badge dashed">Reconstructed from workouts · {esc(conf)} confidence</span>'
    date = _dt(entry["at"])
    if entry["source"] == "snapshot":
        title = entry.get("title") or routine["title"]
    else:
        title = "Structure from logged workouts (no stored snapshot)"
    headline = entry["summary"]["headline"]
    chips = []
    if entry["source"] == "snapshot":
        chips.append(f'<span class="chip hash-chip" title="{esc(entry["hash_full"])}">SHA-256 <code>{esc(entry["hash_short"])}…</code></span>')
        chips.append(f'<span class="chip">{entry["exercise_count"]} exercises · {entry["set_count"]} sets</span>')
    else:
        chips.append(f'<span class="chip">{entry["session_count"]} session{"s" if entry["session_count"] != 1 else ""} in this block</span>')
    actions = []
    if entry["source"] == "snapshot" and entry["version"] > 1:
        actions.append(f'<button type="button" class="btn small" data-goto-view="diff" data-boundary="{esc(entry["key"])}">View diff</button>')
        actions.append(f'<button type="button" class="btn small" data-goto-view="evidence" data-boundary="{esc(entry["key"])}">Did it work?</button>')
    ev = entry.get("evidence_overall")
    ev_html = ""
    if ev:
        ev_html = (f'<button type="button" class="verdict-link {esc(ev["verdict"])}" data-goto-view="evidence" '
                   f'data-boundary="{esc(entry["key"])}">{esc(ev["headline"])} →</button>')
    payload_note = ""
    if entry.get("payload_changed_no_structural_diff"):
        payload_note = ('<p class="tl-detail">The snapshot hash is new: the raw routine payload changed '
                        '(for example a re-issued superset_id). Exercises, sets and superset groups are unchanged, '
                        'so there is no structural diff.</p>')
    current = '<span class="chip current">Current</span>' if entry.get("is_current") else ""
    return f"""
    <li class="tl-item {esc(src)}" data-entry="{esc(entry['key'])}">
      <span class="tl-dot" aria-hidden="true"></span>
      <div class="tl-card">
        <div class="tl-head">
          <span class="tl-version">{esc(entry['label'])}</span>
          <span class="tl-date">{esc(date)}</span>
          {source_badge}{current}
        </div>
        <p class="tl-title">{esc(title)}</p>
        <p class="tl-headline">{esc(headline)}</p>
        {payload_note}
        <div class="chips">{''.join(chips)}</div>
        <div class="tl-actions">{ev_html}{''.join(actions)}</div>
      </div>
    </li>"""


def _render_progressions(tl: dict, slug: str) -> str:
    items = tl["progressions"]
    if not items:
        return ""
    recent = tl["recent_progressions"]
    rows = "".join(
        f'<li><time>{esc(_dt(p["at"]))}</time> <span>{esc(p["label"])}</span> '
        f'<span class="delta up">{esc(fmt_signed(p["e1rm_delta_pct"]))}</span></li>'
        for p in reversed(recent)
    )
    h3_id = f"{slug}-prog-h"
    return f"""
    <section class="progression-lane" aria-labelledby="{esc(h3_id)}">
      <h3 id="{esc(h3_id)}">Progression <span class="count">{tl['progression_count']}</span></h3>
      <p class="lane-note">Higher weight or reps with the same session structure are progression, not a program change.
      Showing the latest {len(recent)} of {tl['progression_count']}.</p>
      <ul class="prog-list">{rows}</ul>
    </section>"""


def render_timeline_panel(routine: dict, slug: str | None = None) -> str:
    slug = slug or _slug(routine["id"])
    tl = routine["timeline"]
    entries = "".join(_render_timeline_entry(routine, e) for e in tl["entries"])
    match_note = ""
    if tl["current_matches_last_session"] is True:
        match_note = ("The latest logged session has the same tracked structural signature as the current snapshot. "
                      "Workout history does not verify every routine target, note, or setting.")
    elif tl["current_matches_last_session"] is False:
        match_note = "Current routine differs from the last performed session; the latest snapshot captures it."
    folder_line = ""
    if tl.get("folder_title"):
        folder_line = f'{esc(tl["folder_title"])} · '
    return f"""
    <div class="panel-head">
      <div>
        <h2 class="routine-name">{esc(tl['routine_title'])}</h2>
        <p class="routine-sub">{folder_line}{tl['snapshot_count']} snapshot{'s' if tl['snapshot_count'] != 1 else ''} · {tl['sessions_total']} routine sessions · last session {esc(_dt(tl['last_session_at']))} · as of {esc(_dt(tl['as_of'], with_time=True))}</p>
      </div>
      <p class="match-note">{esc(match_note)}</p>
    </div>
    <ol class="timeline" aria-label="Routine versions">{entries}</ol>
    {_render_progressions(tl, slug)}
    """


# --------------------------------------------------------------------------- #
# Rendering: diff
# --------------------------------------------------------------------------- #

def render_diff_panel(routine: dict, entry: dict, slug: str | None = None) -> str:
    slug = slug or _slug(routine["id"])
    folders = routine["_folders"]
    tl = routine["timeline"]
    prev = None
    for e in tl["entries"]:
        if e["source"] == "snapshot" and e["version"] == entry["version"] - 1:
            prev = e
    prev_at = prev["at"] if prev else None
    changes = entry["changes"]
    summary = entry["summary"]
    group_order: list[str] = []
    groups: dict[str, list[dict]] = {}
    for c in changes:
        title = c.get("exercise_title")
        key = occurrence_title(title, c.get("exercise_occurrence") or 0) if title else "Routine"
        if key not in groups:
            groups[key] = []
            group_order.append(key)
        groups[key].append(c)
    blocks = []
    for key in group_order:
        rows = []
        for c in groups[key]:
            before, after, detail = change_columns(c, folders)
            detail_html = f'<div class="row-detail">{esc(detail)}</div>' if detail else ""
            sig = "major" if c["significance"] == "major" else "minor"
            rows.append(
                f'<tr class="{sig}"><td class="change-cell"><span class="row-label">{esc(c.get("short") or c["label"])}</span> {_kind_chip(c["kind"])}{detail_html}</td>'
                f'<td class="before">{esc(before)}</td><td class="after">{esc(after)}</td>'
                f'<td class="sig"><span class="sig-dot {sig}" title="{sig}"></span><span class="sr">{sig}</span></td></tr>'
            )
        blocks.append(
            f'<section class="diff-group"><h4>{esc(key)}</h4>'
            f'<table class="diff-table"><thead><tr><th scope="col">Change</th><th scope="col">Before</th><th scope="col">After</th><th scope="col"><span class="sr">Significance</span></th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></section>'
        )
    empty_diff = ""
    if not changes:
        empty_diff = ('<div class="empty-state empty-diff"><h3>Snapshot payload changed; no structural diff</h3>'
                      '<p>The snapshot hash records the raw routine payload observed at sync time. '
                      'The exercises, sets, notes and superset groups the diff compares did not change '
                      '(for example a re-issued superset_id gives a new hash while both supersets keep the same members). '
                      'The snapshot stays in the timeline, and the evidence card has no affected lift to score.</p></div>')
    window_note = (f'Change happened between {esc(_dt(prev_at, with_time=True))} and '
                   f'{esc(_dt(entry["captured_at"], with_time=True))} (captured at snapshot v{entry["version"]}).')
    copy_lines = [f"{entry.get('title') or routine['title']} · v{entry['version'] - 1} → v{entry['version']} · "
                  f"{_dt(entry['captured_at'], with_time=True)} · {summary['total']} change"
                  f"{'s' if summary['total'] != 1 else ''} · SHA-256 {entry['hash_full']}"]
    copy_lines += [f"- {c['label']}" for c in changes]
    export_text = "\n".join(copy_lines)
    return f"""
    <div class="diff-head">
      <div>
        <p class="kicker">Diff</p>
        <h3>{esc(entry.get('title') or routine['title'])} · v{entry['version'] - 1} → v{entry['version']} <span class="source-badge solid">Snapshot</span></h3>
      </div>
      <div class="hashbox">
        <span class="hash-label">SHA-256</span>
        <code class="hash-short">{esc(entry['hash_short'])}…</code>
        <code class="hash-long">{esc(entry['hash_full'])}</code>
        <button type="button" class="btn small verify-btn" data-verify="v{entry['version']}">Verify ✓</button>
        <span class="verify-status" role="status" aria-live="polite" data-verify-status="v{entry['version']}"></span>
      </div>
    </div>
    <p class="verify-note">Verify checks that the exported canonical JSON matches its SHA-256 digest. It does not independently prove who captured the snapshot or when.</p>
    <p class="window-note">{window_note}</p>
    <div class="chips">
      <span class="chip strong">{summary['total']} change{'s' if summary['total'] != 1 else ''}</span>
      <span class="chip">{summary['major']} major</span>
      <span class="chip">{summary['minor']} minor</span>
    </div>
    {empty_diff}
    <div class="diff-groups">{''.join(blocks)}</div>
    <div class="diff-actions">
      <button type="button" class="btn" data-copy-summary="{esc(slug)}-{esc(entry['key'])}">Copy summary</button>
      <button type="button" class="btn" data-download-routine="{esc(routine['id'])}">Download JSON</button>
      <button type="button" class="btn" data-goto-view="evidence" data-boundary="{esc(entry['key'])}">Did it work? →</button>
    </div>
    <p class="copy-status" role="status" aria-live="polite"></p>
    <textarea class="sr" id="summary-{esc(slug)}-{esc(entry['key'])}" readonly aria-hidden="true" tabindex="-1">{esc(export_text)}</textarea>
    """


# --------------------------------------------------------------------------- #
# Rendering: evidence
# --------------------------------------------------------------------------- #

def _rpe_text(rpe: dict, side: str) -> str:
    value = rpe.get(side)
    n = rpe[f"n_{side}"]
    if value is None:
        return f"n/a (n={n}, needs 3)"
    return f"{fmt_num(value)} (n={n} sets)"


def _win_label(sample: dict, n: int) -> str:
    if not sample.get("start") or n == 0:
        return "no sessions"
    start, end = _dt(sample["start"]), _dt(sample["end"])
    if sample["start"] == sample["end"]:
        return f"{start} · 1 routine session"
    return f"{start} – {end} · {n} routine session{'s' if n != 1 else ''}"


def _render_control_box(control: dict) -> str:
    counts = control.get("counts") or {}
    rows = []
    for c in control.get("details") or []:
        rows.append(
            f'<tr data-control="eligible"><th scope="row">{esc(c["title"])}</th>'
            f'<td>{c["n_before"]} / {c["n_after"]}</td>'
            f'<td class="{_delta_class(c["delta_pct"])}">{esc(fmt_signed(c["delta_pct"]))}</td>'
            f'<td>Eligible · in control median and flag</td></tr>')
    for c in control.get("descriptive") or []:
        rows.append(
            f'<tr data-control="descriptive"><th scope="row">{esc(c["title"])}</th>'
            f'<td>{c["n_before"]} / {c["n_after"]}</td>'
            f'<td class="{_delta_class(c["delta_pct"])}">{esc(fmt_signed(c["delta_pct"]))}</td>'
            f'<td>{esc(c["reason"])}</td></tr>')
    for s in control.get("skipped") or []:
        elig = s.get("eligible_e1rm_sessions") or {}
        rows.append(
            f'<tr data-control="excluded"><th scope="row">{esc(s["title"])}</th>'
            f'<td>{elig.get("before", 0)} / {elig.get("after", 0)}</td>'
            f'<td>n/a</td>'
            f'<td>{esc(s["reason"])}</td></tr>')
    table = ""
    if rows:
        table = (
            '<div class="table-scroll"><table class="control-table">'
            '<caption>Control lifts · eligible e1RM sessions before / after</caption>'
            '<thead><tr><th scope="col">Exercise</th>'
            '<th scope="col">Eligible e1RM sessions<br><span class="win">before / after</span></th>'
            '<th scope="col">Change</th><th scope="col">Status</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')
    return f"""
    <section class="control-box">
      <h4>Control group</h4>
      <p class="control-counts">Candidates {counts.get('candidates', 0)} · in control median {counts.get('eligible', 0)} · descriptive only {counts.get('descriptive_only', 0)} · excluded {counts.get('excluded', 0)}</p>
      {table}
      <p>{esc(control['note'])}</p>
    </section>"""


def render_evidence_panel(routine: dict, entry: dict) -> str:
    ev = entry["evidence"]
    overall = ev["overall"]
    verdict = overall["verdict"]
    samples = ev["windows"].get("samples") or {"before": {}, "after": {}}
    before_label = _win_label(samples["before"], ev["windows"]["sample_sessions"]["before"])
    after_label = _win_label(samples["after"], ev["windows"]["sample_sessions"]["after"])
    exercises_html = []
    for ex in ev["exercises"]:
        v = ex["verdict"]
        e1 = ex["e1rm"]
        vol = ex["volume"]
        sets = ex["sets"]
        sets_change = "n/a"
        if sets["before"] is not None and sets["after"] is not None:
            diff = sets["after"] - sets["before"]
            sign = "+" if diff > 0 else ("−" if diff < 0 else "")
            sets_change = f"{sign}{fmt_num(abs(diff))}" if diff != 0 else "0"
        e1_change = fmt_signed(e1["delta_pct"]) if e1["delta_pct"] is not None else "n/a"
        vol_change = fmt_signed(vol["delta_pct"]) if vol["delta_pct"] is not None else "n/a"
        if v == "too_early":
            # No change figures until there is enough data for a verdict.
            e1_change = vol_change = sets_change = "n/a"
            e1_cls = vol_cls = "flat"
        else:
            e1_cls = _delta_class(e1["delta_pct"])
            vol_cls = _delta_class(vol["delta_pct"])
        reason_html = ""
        if ex.get("reason"):
            reason_html = f'<p class="too-early-note">{esc(ex["reason"])}</p>'
        rs = ex["routine_sessions"]
        es = ex["exercise_sessions"]
        elig = ex["eligible_e1rm_sessions"]
        samples_html = (
            '<p class="ex-samples" aria-label="Session counts before and after the change">'
            f'<span class="sample-chip" data-sample="routine">Routine sessions <b>{rs["before"]}</b> before / <b>{rs["after"]}</b> after</span>'
            f'<span class="sample-chip" data-sample="exercise">{esc(ex["title"])} sessions logged <b>{es["before"]}</b> before / <b>{es["after"]}</b> after</span>'
            f'<span class="sample-chip sample-cutoff" data-sample="eligible">Eligible e1RM sessions <b>{elig["before"]}</b> before / <b>{elig["after"]}</b> after</span>'
            '</p>')
        rows = ex["evidence_rows"]
        ev_rows = "".join(
            f'<tr><td>{esc("Before" if r["window"] == "before" else "After")}</td>'
            f'<td><time>{esc(_dt(r["date"]))}</time></td>'
            f'<td class="sets-cell">{esc(" · ".join(r["sets_text"]))}</td></tr>'
            for r in rows
        )
        exercises_html.append(f"""
        <article class="ex-report" data-verdict="{esc(v)}">
          <div class="ex-title-row">
            <h4>{esc(ex['title'])}</h4>
            <span class="verdict-chip {esc(v)}">{esc(ex['verdict_label'])}</span>
            <span class="ex-change-kinds">{esc(', '.join(k.replace('_', ' ') for k in ex['change_kinds']))}</span>
          </div>
          {reason_html}
          {samples_html}
          <div class="table-scroll">
          <table class="metrics">
            <caption>Median of per-session values · estimated 1RM uses Epley on the best eligible working set</caption>
            <thead><tr><th scope="col">Metric</th>
              <th scope="col">Before<br><span class="win">{esc(before_label)}</span></th>
              <th scope="col">After<br><span class="win">{esc(after_label)}</span></th>
              <th scope="col">Change</th></tr></thead>
            <tbody>
              <tr><th scope="row">Est. 1RM (median)</th><td>{esc(fmt_num(e1['before'])) + ' kg' if e1['before'] is not None else 'n/a'}</td><td>{esc(fmt_num(e1['after'])) + ' kg' if e1['after'] is not None else 'n/a'}</td><td class="{e1_cls}">{esc(e1_change)}</td></tr>
              <tr><th scope="row">Volume load (median)</th><td>{esc(_group_num(vol['before'])) + ' kg' if vol['before'] is not None else 'n/a'}</td><td>{esc(_group_num(vol['after'])) + ' kg' if vol['after'] is not None else 'n/a'}</td><td class="{vol_cls}">{esc(vol_change)}</td></tr>
              <tr><th scope="row">Working sets / session</th><td>{esc(fmt_num(sets['before']))}</td><td>{esc(fmt_num(sets['after']))}</td><td>{esc(sets_change)}</td></tr>
              <tr><th scope="row">RPE (median)</th><td>{esc(_rpe_text(ex['rpe'], 'before'))}</td><td>{esc(_rpe_text(ex['rpe'], 'after'))}</td><td>n/a</td></tr>
            </tbody>
          </table>
          </div>
          <details class="evidence-details">
            <summary>Evidence · sets logged ({len(rows)} exercise sessions, {ex['working_sets']['before']} working sets before · {ex['working_sets']['after']} after)</summary>
            <div class="table-scroll"><table class="ev-table">
              <thead><tr><th scope="col">Window</th><th scope="col">Date</th><th scope="col">Sets (weight × reps)</th></tr></thead>
              <tbody>{ev_rows}</tbody>
            </table></div>
          </details>
        </article>""")
    adherence = ev["adherence"]
    control = ev["control"]
    caveats = "".join(f"<li>{esc(c)}</li>" for c in ev["caveats"])
    excluded_html = ""
    if ev.get("excluded_exercises"):
        names = ", ".join(x["title"] for x in ev["excluded_exercises"])
        excluded_html = (f'<p class="excluded-note">Not scored: {esc(names)} (removed in this change, so there is nothing '
                         f'to measure after it).</p>')
    change_line = f'{ev["change"]["count"]} change{"s" if ev["change"]["count"] != 1 else ""} in this snapshot · '
    affected_n = len(ev["exercises"])
    heading_subject = overall['primary_title'] or (f"{affected_n} affected exercise{'s' if affected_n != 1 else ''}" if affected_n else entry.get("title") or routine["title"])
    return f"""
    <div class="ev-head">
      <div>
        <p class="kicker">Did it work?</p>
        <h3>{esc(heading_subject)} · change captured {esc(_dt(ev['boundary_at'], with_time=True))}</h3>
      </div>
      <span class="verdict {esc(verdict)}">{esc(overall['headline'])}</span>
    </div>
    <p class="ev-meta">{esc(change_line)}{esc(ev['windows']['sample_sessions']['before'])} routine sessions before vs {esc(ev['windows']['sample_sessions']['after'])} after ·
    sessions per week {esc(fmt_num(adherence['sessions_per_week_before']))} → {esc(fmt_num(adherence['sessions_per_week_after']))} ·
    confidence: descriptive, not causal</p>
    {excluded_html}
    {''.join(exercises_html)}
    {_render_control_box(control)}
    <section class="caveats-box">
      <h4>What this can't tell you</h4>
      <ul>{caveats}</ul>
    </section>
    <div class="diff-actions">
      <button type="button" class="btn" data-goto-view="methods">How we calculated this</button>
      <button type="button" class="btn" data-goto-view="diff" data-boundary="{esc(entry['key'])}">← Back to diff</button>
      <button type="button" class="btn" data-goto-view="timeline">Back to timeline</button>
    </div>
    """


# --------------------------------------------------------------------------- #
# Rendering: Open methods
# --------------------------------------------------------------------------- #

def render_methods_panel() -> str:
    m = METHOD
    verdicts = "".join(f"<li><strong>{esc(k)}</strong>: {esc(v)}</li>" for k, v in m["verdicts"].items())
    return f"""
    <div class="panel-head">
      <div>
        <p class="kicker">Open methods</p>
        <h2 class="routine-name">How Program Ledger decides what changed and what it can say</h2>
      </div>
    </div>
    <div class="methods-grid">
      <section>
        <h3>Snapshot identity</h3>
        <ul>
          <li>Program Ledger normalises the routine fields it tracks into a schema-aligned canonical representation based on the Hevy Public API Routine schema. Fields excluded as volatile, unsupported, or outside the ledger's scope are not part of snapshot identity.</li>
          <li>Object keys are sorted by code point; array order (exercise order, set order) is kept. Missing fields and null are the same. Strings are NFC-normalised and trimmed.</li>
          <li>Numbers are finite and rounded to 0.001. NaN or Infinity fails the snapshot instead of hashing a wrong value.</li>
          <li>The version id is the SHA-256 of the canonical JSON (64 lowercase hex characters). A routine gets a new snapshot only when its hash is new, so re-syncing unchanged data adds nothing.</li>
          <li>Snapshot identity keeps the raw superset_id number from the API payload. Re-numbering a superset without changing its members (for example 0 → 42) therefore produces a new snapshot hash. The diff compares superset group membership only, so that snapshot shows zero changes. The timeline and diff view label that snapshot “Snapshot payload changed; no structural diff” so an empty diff is not read as a routine change. Snapshot identity and diff answer different questions: the hash records the routine field values observed at sync time, and the diff reports what changed in the routine's meaning.</li>
          <li>Scope: Program Ledger preserves every distinct routine version it observes at sync time. Edits between two syncs (including edits reverted before the next sync) and edits outside the workout-visible structure (rep ranges, rest, notes) are not recovered from workouts.</li>
        </ul>
        <div class="table-scroll">
        <table class="field-scope">
          <caption>Fields in and out of snapshot identity</caption>
          <thead><tr><th scope="col">Included</th><th scope="col">Excluded</th></tr></thead>
          <tbody><tr>
            <td>id, title, folder_id; exercises: index, title, exercise_template_id, superset_id, rest_seconds, pinned_notes[].content; sets: index, type, weight_kg, reps, rep_range (start, end), distance_meters, duration_seconds, custom_metric</td>
            <td>updated_at, created_at, pinned_notes[].id, pinned_notes[].created_at (Hevy recreates note ids on every update); the deprecated merged notes string (used only when pinned_notes is absent or empty); workout media; any routine field the ledger does not track</td>
          </tr></tbody>
        </table>
        </div>
      </section>
      <section>
        <h3>Diff rules</h3>
        <ul>
          <li>Exercises are matched by key: exercise_template_id plus an occurrence number for repeated templates. A key present in both versions is the same exercise, so additions, removals and re-orderings are reported apart from target edits.</li>
          <li>Re-ordering is reported for the smallest set of exercises that moved (outside a longest increasing subsequence of matched positions).</li>
          <li>Supersets are compared by group membership, never by the superset_id number. A superset whose ID number was re-issued but whose members are unchanged is an empty diff even though the snapshot hash changes: the hash keeps the raw superset_id value (see Snapshot identity). The timeline marks it “Snapshot payload changed; no structural diff”.</li>
          <li>Each change carries its exercise_template_id and occurrence ordinal. Affected exercises, evidence series, workout exercises and control-group candidates are matched by that same (exercise_template_id, occurrence) key, so two occurrences of one template stay two separate lifts. The second occurrence is shown with an “(occurrence 2)” label in its change rows and evidence card.</li>
          <li>When a target change applies to every set in the same way, the sets are merged into one row: “weight target 80 kg → 82.5 kg (sets 1–3)”.</li>
          <li>Only routine targets are diffed. Weights and reps performed in workouts never create a program change; they are shown as progression in the timeline.</li>
        </ul>
      </section>
      <section>
        <h3>Reconstruction from workouts</h3>
        <ul>
          <li>Workouts started from a routine carry routine_id. Their session signature is the ordered list of exercises with set count, set types and superset grouping; loads and reps are excluded.</li>
          <li>A new signature is accepted as a version only if it persists for a second session or is the latest session.</li>
          <li>Reconstructed versions show structure only. Rep ranges, rest targets and notes exist only from the first snapshot onward.</li>
          <li>A reconstructed boundary within 7 days of a snapshot with the same signature is dropped; the snapshot records it exactly.</li>
        </ul>
      </section>
      <section>
        <h3>“Did it work?” metrics</h3>
        <ul>
          <li><strong>Estimated 1RM</strong>: {esc(m['e1rm_formula'])}</li>
          <li><strong>Eligible sets</strong>: {esc(m['e1rm_eligible_sets'])}</li>
          <li><strong>Working sets</strong>: {esc(m['working_sets'])}</li>
          <li><strong>Volume load</strong>: {esc(m['volume_load'])}</li>
          <li><strong>Windows</strong>: {esc(m['windows'])}</li>
          <li><strong>Median</strong>: {esc(m['median_rule'])}</li>
          <li><strong>Rounding</strong>: {esc(m['rounding'])}</li>
          <li><strong>Adherence</strong>: {esc(m['adherence'])}</li>
          <li><strong>Minimum sample</strong>: {esc(m['min_sessions_scope'])}</li>
          <li><strong>Working-set floor</strong>: {esc(m['min_sample_note'])}</li>
          <li><strong>Sample counts shown on each card</strong>: {esc(m['sample_counts'])}</li>
          <li><strong>Repeated exercise templates</strong>: {esc(m['exercise_key'])}</li>
          <li><strong>Control group</strong>: {esc(m['control'])}</li>
          <li><strong>Threshold for a verdict</strong>: {esc(fmt_num(m['threshold_pct']))}% on the median estimated 1RM, with at least {m['min_sessions_per_side']} eligible e1RM sessions for that exercise and {m['min_working_sets_per_side']} working sets on each side.</li>
          <li><strong>Overall verdict</strong>: {esc(m['overall_verdict'])}</li>
        </ul>
        <h4>Verdicts</h4>
        <ul>{verdicts}</ul>
      </section>
      <section>
        <h3>What we will not say</h3>
        <ul>
          <li>No causal wording. A card says a lift “is up” or “improved” between two windows and calls it “consistent with” the change at most; it never says the edit is what did it.</li>
          <li>Every card lists what the data cannot show: sample size, other changes in the same snapshot, missing sleep, nutrition, stress or heart-rate data (Hevy's API does not provide them), self-selected loads and the lack of a controlled trial.</li>
          <li>When the data is thin the card says “Too early” with the numbers that are missing, instead of a verdict.</li>
          <li>If eligible unchanged lifts (at least 3 eligible e1RM sessions on each side) in the same routine moved in the same direction as the primary lift by at least max(2.0%, 50% of its change), the card flags them and says the change is not isolated evidence.</li>
        </ul>
      </section>
      <section>
        <h3>Data, privacy and API use</h3>
        <ul>
          <li>Read-only scopes only: <code>read-routine</code>, <code>read-workout</code>, <code>read-exercise</code>, <code>read-profile</code>. Program Ledger never writes to Hevy.</li>
          <li>No AI model or LLM is used. This offline demo stores no personal data: body measurements, sleep, nutrition and media URLs are never requested or stored.</li>
          <li>The offline client treats refresh tokens as single-use and rotating: the new refresh token is saved before the new access token is used, and concurrent refreshes share one request. These behaviours are tested against a stub transport; the live Hevy token endpoint is not called by this demo.</li>
          <li>Hevy's API documentation says a rate-limited request gets HTTP 429 with an empty body and no Retry-After header. The offline client backs off 30 s, 60 s, 120 s and then pauses syncing with a retry time on screen; this is offline-tested.</li>
          <li>This demo is built from one synthetic account. In the planned hosted service, each account's data sits in its own Ledger instance and nothing is aggregated across users, sold or shared; multi-tenant access control is not implemented in this offline package.</li>
          <li>This offline demo stores nothing and has no account connection. Account deletion and in-app Disconnect endpoints are not implemented or deployed yet; disconnecting from Hevy's “Apps and AI plugins” ends an app's access on Hevy's side.</li>
        </ul>
      </section>
      <section>
        <h3>Reproduce this page</h3>
        <ul>
          <li>Offline pipeline: <code>python3 -m program_ledger.cli demo</code> rebuilds this report from <code>fixtures/sample_12week.json</code>.</li>
          <li>Determinism check: <code>python3 -m program_ledger.cli replay</code> prints a digest of every timeline, diff and evidence card; two runs match.</li>
          <li>Hash check in this page: press <em>Verify</em> on a diff; the canonical JSON is hashed with SHA-256 in your browser and compared with the stored snapshot hash. Verify checks that the exported canonical JSON matches its SHA-256 digest. It does not independently prove who captured the snapshot or when.</li>
          <li>All numbers on this page come from the sample fixture. No Hevy account is connected.</li>
        </ul>
      </section>
    </div>
    """


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #

_CSS = """
:root{
  --paper:#f7f5ef; --paper-2:#fffdf8; --ink:#14181c; --ink-2:#3f4a53; --muted:#58616c;
  --rule:#d8d2c4; --rule-strong:#b9b2a2; --accent:#1f4e79; --accent-soft:#e6eef6;
  --up:#0f6b5c; --up-soft:#e2f2ee; --down:#a4571a; --down-soft:#fbeee0;
  --early:#6b5a8a; --early-soft:#efeaf7; --minor:#8b8474;
  --mono: ui-monospace, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace;
  --sans: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  --serif: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font-family:var(--sans);font-size:16px;line-height:1.5;
  font-variant-numeric:tabular-nums;}
.wrap{max-width:1080px;margin:0 auto;padding:0 20px}
.sr{position:absolute!important;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0;padding:0;margin:-1px}
.skip{position:absolute;left:-999px;top:0;background:var(--ink);color:#fff;padding:8px 12px;z-index:10}
.skip:focus{left:8px}
a{color:var(--accent)}
button{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.top{background:var(--ink);color:#f7f5ef;border-bottom:3px double #f7f5ef}
.top-inner{display:flex;align-items:baseline;justify-content:space-between;gap:12px;padding:14px 20px;flex-wrap:wrap}
.brand{font-family:var(--serif);font-size:22px;letter-spacing:.02em}
.brand .mark{color:#9ec5e8;margin-right:6px}
.tag{font-size:13px;color:#c9d2da;letter-spacing:.04em;text-transform:uppercase}
.sample-banner{background:#fbeee0;color:#5b3a12;border-bottom:1px solid #e6c79f;font-size:14px;text-align:center;padding:8px 16px}
.hero{padding:34px 0 10px;border-bottom:1px solid var(--rule)}
.hero h1{font-family:var(--serif);font-weight:600;font-size:clamp(30px,4.4vw,46px);line-height:1.08;margin:0 0 12px;letter-spacing:-.01em}
.hero .sub{font-size:18px;color:var(--ink-2);max-width:64ch;margin:0 0 16px}
.facts{list-style:none;display:flex;flex-wrap:wrap;gap:8px;padding:0;margin:0 0 20px}
.facts li{background:var(--paper-2);border:1px solid var(--rule);border-radius:3px;padding:4px 9px;font-size:13px;color:var(--ink-2)}
code{font-family:var(--mono);font-size:.92em;background:#ece8dd;padding:1px 5px;border-radius:2px}
.routines{display:flex;gap:6px;flex-wrap:wrap;padding:18px 0 0}
.routine-btn{border:1px solid var(--rule-strong);background:var(--paper-2);padding:8px 14px;border-radius:3px;cursor:pointer;font-weight:600}
.routine-btn[aria-selected="true"]{background:var(--ink);color:var(--paper);border-color:var(--ink)}
.views{display:flex;gap:0;flex-wrap:wrap;border-bottom:2px solid var(--ink);margin-top:14px}
.view-tab{background:none;border:1px solid transparent;border-bottom:none;padding:10px 16px;cursor:pointer;font-weight:600;color:var(--ink-2);margin-bottom:-2px}
.view-tab[aria-selected="true"]{border-color:var(--ink);border-bottom:2px solid var(--paper);background:var(--paper);color:var(--ink)}
[data-view-panel],#view-methods{padding:22px 0 40px;outline:none}
.panel-head{display:flex;justify-content:space-between;gap:16px;align-items:flex-end;flex-wrap:wrap;margin-bottom:18px}
.routine-name{font-family:var(--serif);font-size:28px;margin:0 0 4px;font-weight:600}
.routine-sub{margin:0;color:var(--muted);font-size:14px}
.match-note{margin:0;font-size:13px;color:var(--ink-2);text-align:right;max-width:38ch}
.kicker{text-transform:uppercase;letter-spacing:.12em;font-size:12px;color:var(--muted);margin:0 0 4px;font-weight:700}
.timeline{list-style:none;margin:0;padding:0 0 0 26px;border-left:2px solid var(--rule-strong);position:relative}
.tl-item{position:relative;padding:0 0 22px}
.tl-dot{position:absolute;left:-34px;top:6px;width:14px;height:14px;border-radius:50%;background:var(--ink);border:3px solid var(--paper)}
.tl-item.reconstructed .tl-dot{background:var(--paper);border:2px dashed var(--ink-2)}
.tl-card{background:var(--paper-2);border:1px solid var(--rule);border-radius:4px;padding:14px 16px}
.tl-item.reconstructed .tl-card{border-style:dashed;background:transparent}
.tl-head{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px}
.tl-version{font-family:var(--mono);font-weight:700;font-size:15px;background:var(--ink);color:var(--paper);padding:1px 7px;border-radius:2px}
.tl-item.reconstructed .tl-version{background:var(--ink-2)}
.tl-date{font-weight:600;color:var(--ink-2)}
.tl-title{margin:0;font-size:14px;color:var(--muted)}
.tl-headline{margin:4px 0 10px;font-size:17px;font-weight:600;line-height:1.35}
.tl-detail{margin:0 0 8px;font-size:13px;color:var(--ink-2)}
.source-badge{display:inline-block;font-size:12px;padding:1px 7px;border-radius:2px;border:1px solid var(--ink-2);color:var(--ink-2);font-weight:600}
.source-badge.solid{background:var(--accent-soft);border-color:var(--accent);color:var(--accent)}
.source-badge.dashed{border-style:dashed}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.chip{font-size:12px;color:var(--ink-2);border:1px solid var(--rule);background:var(--paper);padding:2px 7px;border-radius:2px;max-width:100%;overflow-wrap:anywhere}
.hash-chip code{word-break:break-all}
.chip.strong{font-weight:700;color:var(--ink);border-color:var(--rule-strong)}
.chip.current{background:var(--ink);color:var(--paper);border-color:var(--ink);font-weight:600}
.tl-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
.btn{background:var(--ink);color:var(--paper);border:1px solid var(--ink);border-radius:3px;padding:7px 12px;cursor:pointer;font-weight:600;font-size:14px}
.btn:hover{background:#2b343c}
.btn.small{padding:4px 9px;font-size:13px;background:var(--paper-2);color:var(--ink)}
.btn.small:hover{background:var(--accent-soft)}
.verdict-link{border:1px solid var(--rule-strong);background:var(--paper-2);border-radius:3px;padding:4px 9px;cursor:pointer;font-size:13px;font-weight:700}
.verdict-link.improved{color:var(--up);border-color:var(--up)}
.verdict-link.too_early{color:var(--early);border-color:var(--early)}
.verdict-link.regressed{color:var(--down);border-color:var(--down)}
.verdict{display:inline-block;font-weight:700;padding:5px 10px;border-radius:3px;border:1px solid;font-size:14px}
.verdict.improved{background:var(--up-soft);color:var(--up);border-color:var(--up)}
.verdict.regressed{background:var(--down-soft);color:var(--down);border-color:var(--down)}
.verdict.flat{background:#ece8dd;color:var(--ink-2);border-color:var(--rule-strong)}
.verdict.too_early{background:var(--early-soft);color:var(--early);border-color:var(--early);border-style:dashed}
.verdict.mixed{background:#ece8dd;color:var(--ink);border-color:var(--ink-2)}
.progression-lane{margin-top:26px;border-top:1px solid var(--rule);padding-top:16px}
.progression-lane h3{margin:0 0 4px;font-size:18px}
.count{font-family:var(--mono);background:#ece8dd;padding:1px 6px;border-radius:2px;font-size:14px}
.lane-note{margin:0 0 8px;color:var(--muted);font-size:13px}
.prog-list{list-style:none;padding:0;margin:0;font-size:14px}
.prog-list li{display:flex;gap:10px;padding:6px 0;border-bottom:1px dotted var(--rule);flex-wrap:wrap}
.prog-list time{font-family:var(--mono);color:var(--muted);min-width:96px}
.delta.up{color:var(--up);font-weight:700}.delta.down{color:var(--down);font-weight:700}
.diff-head,.ev-head{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:6px}
.diff-head h3,.ev-head h3{font-family:var(--serif);font-size:24px;margin:0;font-weight:600}
.hashbox{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:13px}
.hash-long{font-size:11px;word-break:break-all;max-width:420px;line-height:1.3}
.hash-label{text-transform:uppercase;letter-spacing:.08em;color:var(--muted);font-size:11px;font-weight:700}
.hash-short{font-size:13px}
.verify-status{font-size:13px;font-weight:700}
.verify-status.ok{color:var(--up)}.verify-status.bad{color:var(--down)}
.verify-note{color:var(--ink-2);font-size:13px;margin:4px 0 2px}
.window-note{color:var(--ink-2);font-size:14px;margin:4px 0 8px}
.diff-group{background:var(--paper-2);border:1px solid var(--rule);border-radius:4px;margin:14px 0;overflow:hidden}
.diff-group h4{margin:0;padding:10px 14px;background:#efece3;border-bottom:1px solid var(--rule);font-size:15px}
.table-scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:14px}
.diff-table th,.diff-table td{padding:9px 12px;text-align:left;vertical-align:top;border-bottom:1px solid var(--rule)}
.diff-table thead th{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
.diff-table td.before{color:var(--ink-2);width:22%;white-space:nowrap}
.diff-table td.after{font-weight:700;width:26%}
.diff-table tr.minor .row-label{color:var(--muted)}
.diff-table tr:last-child td{border-bottom:none}
.row-label{display:block;font-weight:600}
.row-detail{font-size:12px;color:var(--muted);margin-top:2px}
.kind{font-size:11px;color:var(--muted);font-family:var(--mono);background:#ece8dd;padding:0 4px;border-radius:2px;white-space:nowrap}
.sig{width:28px;text-align:center}
.sig-dot{display:inline-block;width:8px;height:8px;border-radius:50%}
.sig-dot.major{background:var(--ink)}.sig-dot.minor{background:var(--rule-strong)}
.diff-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:16px}
.copy-status{font-size:13px;color:var(--up);min-height:1.2em}
.ev-meta{color:var(--muted);font-size:14px;margin:2px 0 14px}
.ex-report{background:var(--paper-2);border:1px solid var(--rule);border-radius:4px;padding:16px;margin:14px 0}
.ex-title-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:6px}
.ex-title-row h4{margin:0;font-size:18px}
.ex-change-kinds{font-size:12px;color:var(--muted);font-family:var(--mono)}
.verdict-chip{font-size:12px;font-weight:700;padding:2px 8px;border-radius:2px;border:1px solid}
.verdict-chip.improved{background:var(--up-soft);color:var(--up);border-color:var(--up)}
.verdict-chip.regressed{background:var(--down-soft);color:var(--down);border-color:var(--down)}
.verdict-chip.flat{background:#ece8dd;color:var(--ink-2);border-color:var(--rule-strong)}
.verdict-chip.too_early{background:var(--early-soft);color:var(--early);border-color:var(--early);border-style:dashed}
.too-early-note{margin:6px 0 10px;padding:8px 10px;border-left:3px solid var(--early);background:var(--early-soft);font-weight:600;color:var(--early)}
.metrics caption{caption-side:top;text-align:left;font-size:12px;color:var(--muted);padding:0 0 6px}
.metrics th,.metrics td{padding:8px 10px;border-bottom:1px solid var(--rule);text-align:right}
.metrics thead th{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);vertical-align:bottom}
.metrics tbody th{text-align:left;font-weight:600}
.metrics .win{font-weight:400;text-transform:none;letter-spacing:0;font-size:11px}
.metrics td.up{color:var(--up);font-weight:700}.metrics td.down{color:var(--down);font-weight:700}.metrics td.flat{color:var(--ink-2)}
.evidence-details{margin-top:12px}
.evidence-details summary{cursor:pointer;font-weight:600;color:var(--accent)}
.ev-table th,.ev-table td{padding:6px 10px;border-bottom:1px solid var(--rule);text-align:left;font-size:13px}
.ev-table thead th{font-size:11px;text-transform:uppercase;color:var(--muted);letter-spacing:.05em}
.ev-table .sets-cell{font-family:var(--mono);font-size:12.5px}
.control-box,.caveats-box{margin:14px 0;padding:14px 16px;border:1px solid var(--rule);border-radius:4px;background:var(--paper-2)}
.control-box h4,.caveats-box h4{margin:0 0 6px;font-size:15px}
.control-box p{margin:0}
.ex-samples{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 12px}
.sample-chip{font-size:12.5px;color:var(--ink-2);background:#efece3;border:1px solid var(--rule);border-radius:3px;padding:3px 8px;max-width:100%;overflow-wrap:anywhere}
.sample-chip b{font-family:var(--mono);font-weight:700}
.sample-cutoff{background:var(--accent-soft);border-color:var(--accent);color:var(--ink)}
.control-counts{font-size:13px;color:var(--ink-2);font-weight:600;margin:0 0 8px!important}
.control-table{margin:0 0 10px;font-size:13px}
.control-table caption{caption-side:top;text-align:left;font-size:12px;color:var(--muted);padding:0 0 6px}
.control-table th,.control-table td{padding:6px 10px;border-bottom:1px solid var(--rule);text-align:left;vertical-align:top}
.control-table thead th{font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.control-table tbody th{font-weight:600}
.control-table td.up{color:var(--up);font-weight:700}.control-table td.down{color:var(--down);font-weight:700}.control-table td.flat{color:var(--ink-2)}
.control-table .win{font-weight:400;text-transform:none;letter-spacing:0;font-size:11px}
.caveats-box ul{margin:0;padding-left:18px}
.caveats-box li{margin:4px 0}
.excluded-note{font-size:13px;color:var(--muted)}
.methods-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px 28px}
.methods-grid section{background:var(--paper-2);border:1px solid var(--rule);border-radius:4px;padding:14px 16px}
.methods-grid h3{font-family:var(--serif);margin:0 0 6px;font-size:19px}
.methods-grid h4{margin:10px 0 4px}
.methods-grid ul{margin:0;padding-left:18px}
.methods-grid li{margin:4px 0;font-size:14px}
.field-scope{width:100%;border-collapse:collapse;margin:4px 0 10px;font-size:13px;table-layout:fixed}
.field-scope caption{caption-side:top;text-align:left;font-size:12px;color:var(--muted);padding:0 0 4px}
.field-scope th,.field-scope td{padding:6px 8px;border:1px solid var(--rule);text-align:left;vertical-align:top;overflow-wrap:anywhere}
.field-scope thead th{background:var(--paper);font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);width:50%}
.empty-state{background:var(--paper-2);border:1px dashed var(--rule-strong);border-radius:4px;padding:22px;color:var(--ink-2)}
.empty-state h3{margin:0 0 6px;font-family:var(--serif)}
footer{border-top:3px double var(--rule-strong);padding:18px 0 36px;color:var(--muted);font-size:13px}
footer p{margin:4px 0}
@media (max-width:760px){
  .hash-long{display:none}
  .hash-full{display:none}
  .methods-grid{grid-template-columns:1fr}
  .hero .sub{font-size:16px}
  .match-note{text-align:left}
  .diff-table td.before,.diff-table td.after{white-space:normal}
  .view-tab{padding:9px 11px}
  .wrap{padding:0 14px}
  .timeline{padding-left:18px}
  .tl-dot{left:-26px}
}
@media (prefers-reduced-motion: reduce){ *{scroll-behavior:auto;transition:none!important;animation:none!important} }
@media print{ .top,.sample-banner,footer{position:static} .views,.routines,.diff-actions,button{display:none!important} [hidden]{display:none!important} }
"""

_JS = r"""
(function(){
  "use strict";
  var data = JSON.parse(document.getElementById("demo-data").textContent);
  var state = {routine: data.routines[0].id, view: "timeline", boundary: null};

  function qsa(sel, root){ return Array.prototype.slice.call((root||document).querySelectorAll(sel)); }
  function routinePanel(id){ return document.querySelector('[data-routine-panel="' + id + '"]'); }

  function defaultBoundary(routineId){
    var r = data.routines.filter(function(x){ return x.id === routineId; })[0];
    var candidates = r.timeline.entries.filter(function(e){ return e.source === "snapshot" && e.version > 1; });
    if(!candidates.length) return null;
    var improved = candidates.filter(function(e){ return e.evidence_overall && e.evidence_overall.verdict === "improved"; });
    return (improved.length ? improved[improved.length - 1] : candidates[candidates.length - 1]).key;
  }

  function apply(moveFocus){
    qsa(".routine-btn").forEach(function(b){
      var selected = b.getAttribute("data-routine") === state.routine;
      b.setAttribute("aria-selected", selected ? "true" : "false");
      b.tabIndex = selected ? 0 : -1;
    });
    qsa(".routine-panel").forEach(function(p){
      p.hidden = p.getAttribute("data-routine-panel") !== state.routine;
    });
    var panel = routinePanel(state.routine);
    qsa(".view-tab").forEach(function(t){
      var v = t.getAttribute("data-view");
      t.setAttribute("aria-selected", v === state.view ? "true" : "false");
      t.tabIndex = v === state.view ? 0 : -1;
      if(v !== "methods" && panel){
        var vp = panel.querySelector('[data-view-panel="' + v + '"]');
        if(vp && vp.id) t.setAttribute("aria-controls", vp.id);
      }
    });
    var isMethods = state.view === "methods";
    var tlRoot = document.getElementById("view-timeline");
    var mRoot = document.getElementById("view-methods");
    if(tlRoot) tlRoot.hidden = isMethods;
    if(mRoot) mRoot.hidden = !isMethods;
    qsa("[data-view-panel]", panel).forEach(function(vp){
      vp.hidden = isMethods || vp.getAttribute("data-view-panel") !== state.view;
    });
    // A routine with a single snapshot has no comparison boundary; the empty
    // states use the sentinel "none", so normalise null/undefined to match.
    var boundaryKey = state.boundary || "none";
    qsa("[data-diff-for]", panel).forEach(function(el){
      el.hidden = el.getAttribute("data-diff-for") !== boundaryKey;
    });
    qsa("[data-evidence-for]", panel).forEach(function(el){
      el.hidden = el.getAttribute("data-evidence-for") !== boundaryKey;
    });
    // View tabs keep focus on the active tab when chosen by click or keyboard.
    // Only a transition started outside the tab list (a "View diff" or "Did it
    // work?" button inside a panel) moves focus to the main landmark.
    if(moveFocus){
      var main = document.getElementById("main");
      if(main) main.focus({preventScroll:true});
    }
  }

  function go(view, boundary, moveFocus){
    state.view = view;
    if(boundary) state.boundary = boundary;
    if(!state.boundary) state.boundary = defaultBoundary(state.routine);
    apply(moveFocus);
    var heading = document.querySelector('[data-routine-panel="' + state.routine + '"] [data-view-panel="' + view + '"]');
    if(heading && heading.scrollIntoView) heading.scrollIntoView({block:"start"});
  }

  qsa(".routine-btn").forEach(function(b){
    b.addEventListener("click", function(){
      state.routine = b.getAttribute("data-routine");
      state.boundary = defaultBoundary(state.routine);
      if(state.view !== "methods") state.view = "timeline";
      apply();
    });
    b.addEventListener("keydown", function(ev){
      var tabs = qsa(".routine-btn"); var i = tabs.indexOf(b); var n = null;
      if(ev.key === "ArrowRight"){ n = tabs[(i + 1) % tabs.length]; }
      else if(ev.key === "ArrowLeft"){ n = tabs[(i - 1 + tabs.length) % tabs.length]; }
      else if(ev.key === "Home"){ n = tabs[0]; }
      else if(ev.key === "End"){ n = tabs[tabs.length - 1]; }
      if(n){ ev.preventDefault(); n.focus(); n.click(); }
    });
  });
  qsa(".view-tab").forEach(function(t){
    t.addEventListener("click", function(){ go(t.getAttribute("data-view")); });
    t.addEventListener("keydown", function(ev){
      var tabs = qsa(".view-tab"); var i = tabs.indexOf(t);
      if(ev.key === "ArrowRight"){ ev.preventDefault(); tabs[(i+1)%tabs.length].focus(); tabs[(i+1)%tabs.length].click(); }
      if(ev.key === "ArrowLeft"){ ev.preventDefault(); tabs[(i-1+tabs.length)%tabs.length].focus(); tabs[(i-1+tabs.length)%tabs.length].click(); }
      if(ev.key === "Home"){ ev.preventDefault(); tabs[0].focus(); tabs[0].click(); }
      if(ev.key === "End"){ ev.preventDefault(); tabs[tabs.length-1].focus(); tabs[tabs.length-1].click(); }
    });
  });
  document.addEventListener("click", function(ev){
    var t = ev.target.closest ? ev.target.closest("[data-goto-view]") : null;
    if(t){ ev.preventDefault(); go(t.getAttribute("data-goto-view"), t.getAttribute("data-boundary"), true); return; }
    var c = ev.target.closest ? ev.target.closest("[data-copy-summary]") : null;
    if(c){
      var key = c.getAttribute("data-copy-summary");
      var ta = document.getElementById("summary-" + key);
      var text = ta ? ta.value : "";
      var status = c.closest("[data-diff-for]").querySelector(".copy-status");
      function done(ok){ if(status) status.textContent = ok ? "Summary copied." : "Copy is blocked here. Use Download JSON instead."; }
      if(navigator.clipboard && navigator.clipboard.writeText){
        navigator.clipboard.writeText(text).then(function(){ done(true); }, function(){ done(legacyCopy()); });
      } else { done(legacyCopy()); }
      function legacyCopy(){
        if(!ta) return false;
        try {
          ta.focus(); ta.select();
          var ok = document.execCommand("copy");
          ta.blur();
          return ok;
        } catch (e) { return false; }
      }
      return;
    }
    var d = ev.target.closest ? ev.target.closest("[data-download-routine]") : null;
    if(d){
      var rid = d.getAttribute("data-download-routine");
      var payload = JSON.stringify(exportFor(rid), null, 2);
      var blob = new Blob([payload], {type: "application/json"});
      var a = document.createElement("a");
      a.href = URL.createObjectURL(blob); a.download = "program-ledger-" + rid + ".json";
      document.body.appendChild(a); a.click(); document.body.removeChild(a);
      setTimeout(function(){ URL.revokeObjectURL(a.href); }, 1000);
      return;
    }
    var v = ev.target.closest ? ev.target.closest("[data-verify]") : null;
    if(v){
      var ver = v.getAttribute("data-verify");
      var scope = v.closest("[data-diff-for]") || document;
      var r = data.routines.filter(function(x){ return x.id === state.routine; })[0];
      var snap = r.snapshots.filter(function(s){ return "v" + s.version === ver; })[0];
      var st = scope.querySelector('[data-verify-status="' + ver + '"]');
      if(!snap || !st) return;
      try {
        var got = sha256Hex(snap.canonical);
        if(got === snap.hash){
          st.textContent = "Match ✓ " + got.slice(0, 8) + "… (recomputed in your browser)";
          st.className = "verify-status ok";
        } else {
          st.textContent = "Mismatch: " + got.slice(0, 8) + "… ≠ " + snap.hash.slice(0, 8) + "…";
          st.className = "verify-status bad";
        }
      } catch (e) {
        st.textContent = "Could not verify in this browser";
        st.className = "verify-status bad";
      }
    }
  });

  function exportFor(rid){
    var r = data.routines.filter(function(x){ return x.id === rid; })[0];
    return {
      routine_id: rid, as_of: data.meta.as_of, digest: data.digest,
      snapshots: r.snapshots.map(function(s){
        return {version: s.version, captured_at: s.captured_at, hash: s.hash, canonical_json: s.canonical};
      }),
      timeline: r.timeline
    };
  }

  // Pure-JS SHA-256 (UTF-8 input) for the in-page Verify button.
  var K = new Uint32Array([
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
    0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
    0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
  ]);
  function rotr(x, n){ return (x >>> n) | (x << (32 - n)); }
  function sha256Hex(str){
    var bytes = new TextEncoder().encode(str);
    var H = new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19]);
    var l = bytes.length;
    var padded = Math.ceil((l + 9) / 64) * 64;
    var buf = new Uint8Array(padded);
    buf.set(bytes); buf[l] = 0x80;
    var dv = new DataView(buf.buffer);
    var bitLenHi = Math.floor(l / 0x20000000);
    var bitLenLo = (l << 3) >>> 0;
    dv.setUint32(padded - 8, bitLenHi);
    dv.setUint32(padded - 4, bitLenLo);
    var W = new Uint32Array(64);
    for(var off = 0; off < padded; off += 64){
      for(var i = 0; i < 16; i++) W[i] = dv.getUint32(off + i * 4);
      for(var i2 = 16; i2 < 64; i2++){
        var s0 = rotr(W[i2-15],7) ^ rotr(W[i2-15],18) ^ (W[i2-15] >>> 3);
        var s1 = rotr(W[i2-2],17) ^ rotr(W[i2-2],19) ^ (W[i2-2] >>> 10);
        W[i2] = (W[i2-16] + s0 + W[i2-7] + s1) >>> 0;
      }
      var a=H[0], b=H[1], c=H[2], d=H[3], e=H[4], f=H[5], g=H[6], h=H[7];
      for(var j = 0; j < 64; j++){
        var S1 = rotr(e,6) ^ rotr(e,11) ^ rotr(e,25);
        var ch = (e & f) ^ (~e & g);
        var t1 = (h + S1 + ch + K[j] + W[j]) >>> 0;
        var S0 = rotr(a,2) ^ rotr(a,13) ^ rotr(a,22);
        var maj = (a & b) ^ (a & c) ^ (b & c);
        var t2 = (S0 + maj) >>> 0;
        h = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
      }
      H[0]=(H[0]+a)>>>0; H[1]=(H[1]+b)>>>0; H[2]=(H[2]+c)>>>0; H[3]=(H[3]+d)>>>0;
      H[4]=(H[4]+e)>>>0; H[5]=(H[5]+f)>>>0; H[6]=(H[6]+g)>>>0; H[7]=(H[7]+h)>>>0;
    }
    var out = "";
    for(var k = 0; k < 8; k++){ out += ("00000000" + H[k].toString(16)).slice(-8); }
    return out;
  }
  window.__pl_sha256 = sha256Hex;
  window.__pl_state = state;
  window.__pl_go = go;

  state.boundary = defaultBoundary(state.routine);
  apply();
})();
"""


def render_demo_html(demo: dict) -> str:
    meta = demo["meta"]
    folders = demo["folders"]
    # Work on copies: rendering must never mutate the demo payload (it is hashed).
    routines = [dict(r, _folders=folders) for r in demo["routines"]]

    routine_buttons = "".join(
        f'<button type="button" class="routine-btn" role="tab" id="rtab-{_slug(r["id"])}" '
        f'aria-selected="{"true" if i == 0 else "false"}" aria-controls="rpanel-{_slug(r["id"])}" '
        f'tabindex="{"0" if i == 0 else "-1"}" data-routine="{esc(r["id"])}">{esc(r["title"])}</button>'
        for i, r in enumerate(routines)
    )
    timeline_ids = " ".join(f"{_slug(r['id'])}-timeline" for r in routines)
    diff_ids = " ".join(f"{_slug(r['id'])}-diff" for r in routines)
    evidence_ids = " ".join(f"{_slug(r['id'])}-evidence" for r in routines)

    panels_html = []
    for idx, r in enumerate(routines):
        slug = _slug(r["id"])
        tl = r["timeline"]
        boundaries = [e for e in tl["entries"] if e["source"] == "snapshot" and e["version"] > 1]
        improved = [e for e in boundaries if e.get("evidence_overall") and e["evidence_overall"]["verdict"] == "improved"]
        default_key = (improved[-1] if improved else (boundaries[-1] if boundaries else None))
        default_key = default_key["key"] if default_key else None

        diff_blocks = []
        evidence_blocks = []
        for e in boundaries:
            diff_blocks.append(
                f'<div class="boundary-block" data-diff-for="{esc(e["key"])}"{" hidden" if e["key"] != default_key else ""}>'
                f'{render_diff_panel(r, e, slug)}</div>'
            )
            evidence_blocks.append(
                f'<div class="boundary-block" data-evidence-for="{esc(e["key"])}"{" hidden" if e["key"] != default_key else ""}>'
                f'{render_evidence_panel(r, e)}</div>'
            )
        if not boundaries:
            empty = ('<div class="empty-state"><h3>No snapshot changes yet</h3>'
                     f'<p>This routine has one snapshot (v1). In the connected app, edit the routine in Hevy and run Re-sync. Program Ledger will '
                     f'record the differences between the routine snapshots it observes. Workout history can help reconstruct some structural '
                     f'changes, but it cannot recover every edit or intermediate version.</p>'
                     f'<p>Until then the timeline shows structure reconstructed from your workouts and the progression '
                     f'lane (higher weights or reps with the same structure).</p></div>')
            diff_blocks.append(f'<div class="boundary-block" data-diff-for="none">{empty}</div>')
            evidence_blocks.append(
                f'<div class="boundary-block" data-evidence-for="none"><div class="empty-state"><h3>No change to score yet</h3>'
                f'<p>Evidence cards appear after the second snapshot of a routine. This routine has one snapshot so far.</p>'
                f'</div></div>')

        panels_html.append(f"""
        <div class="routine-panel" id="rpanel-{slug}" role="tabpanel" aria-labelledby="rtab-{slug}" data-routine-panel="{esc(r['id'])}"{' hidden' if idx != 0 else ''}>
          <div data-view-panel="timeline" id="{slug}-timeline" role="tabpanel" aria-labelledby="tab-timeline">{render_timeline_panel(r, slug)}</div>
          <div data-view-panel="diff" id="{slug}-diff" role="tabpanel" aria-labelledby="tab-diff" hidden>{''.join(diff_blocks)}
            <p class="lane-note">JSON download includes the canonical snapshot JSON so the SHA-256 can be recomputed elsewhere.</p>
          </div>
          <div data-view-panel="evidence" id="{slug}-evidence" role="tabpanel" aria-labelledby="tab-evidence" hidden>{''.join(evidence_blocks)}</div>
        </div>""")

    data_json = json.dumps(demo, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    data_json = data_json.replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Program Ledger · the changelog for your Hevy routine (sample data)</title>
<meta name="description" content="Program Ledger preserves every distinct Hevy routine version it observes at sync time, shows what changed between the snapshots it observes, and compares training before and after the change with stated limits.">
<style>{_CSS}</style>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="top">
  <div class="wrap top-inner">
    <div class="brand"><span class="mark" aria-hidden="true">▤</span>Program Ledger</div>
    <span class="tag">Independent companion for Hevy</span>
  </div>
</header>
<div class="sample-banner" role="note"><strong>Sample data</strong> · Synthetic data · offline demo · no Hevy account connected · 12-week synthetic training log ({esc(meta['start'])} → {esc(meta['as_of'][:10])}). No personal data is shown.</div>
<main id="main" class="wrap" tabindex="-1">
  <section class="hero">
    <h1>The changelog for your Hevy routine.</h1>
    <p class="sub">See what changed in your Hevy routine, when, and whether it worked. Hevy overwrites a routine when you edit it; Program Ledger preserves every distinct routine version it observes at sync time and shows what changed before and after, with the limits stated. Routine-linked workouts can help reconstruct some structural changes between snapshots, but they cannot recover every edit or every intermediate version. This page is an offline core demo; hosted sync not included.</p>
    <ul class="facts">
      <li>Read-only: <code>read-routine</code> <code>read-workout</code> <code>read-exercise</code> <code>read-profile</code></li>
      <li>No AI model or LLM</li>
      <li>No body measurements</li>
      <li>Same data → same hash, same change list</li>
    </ul>
    <nav class="routines" role="tablist" aria-label="Routines">{routine_buttons}</nav>
    <nav class="views" role="tablist" aria-label="Views">
      <button type="button" class="view-tab" role="tab" id="tab-timeline" data-view="timeline" aria-selected="true" aria-controls="{timeline_ids}">Timeline</button>
      <button type="button" class="view-tab" role="tab" id="tab-diff" data-view="diff" aria-selected="false" aria-controls="{diff_ids}" tabindex="-1">Diff</button>
      <button type="button" class="view-tab" role="tab" id="tab-evidence" data-view="evidence" aria-selected="false" aria-controls="{evidence_ids}" tabindex="-1">Did it work?</button>
      <button type="button" class="view-tab" role="tab" id="tab-methods" data-view="methods" aria-selected="false" aria-controls="view-methods" tabindex="-1">Open methods</button>
    </nav>
  </section>
  <div id="view-timeline">{''.join(panels_html)}</div>
  <div id="view-methods" role="tabpanel" aria-labelledby="tab-methods" hidden>{render_methods_panel()}</div>
</main>
<footer>
  <div class="wrap">
    <p><strong>Program Ledger</strong> · an independent companion for Hevy. Not affiliated with or endorsed by Hevy.</p>
    <p>Sample data only. The hosted app requests the four read-only scopes above, never writes to your Hevy account, and deletes your data when you ask.</p>
    <p>Page digest <code>{esc(demo.get('digest', '')[:16])}…</code> · generated offline from <code>fixtures/sample_12week.json</code>.</p>
  </div>
</footer>
<script id="demo-data" type="application/json">{data_json}</script>
<script>{_JS}</script>
</body>
</html>
"""
