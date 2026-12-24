"""Daily shortlist (shortlists/YYYY-MM-DD.md) and run-log section (run_logs/YYYY-MM-DD.md)."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import config, history, reasons
from .db import DB
from .pipeline import FetchStats, ScreenStats, pinned, queue_order
from .rules import posted_today

STAGE_LABEL = {
    "eligible": "eligible", "skip": "skipped", "unsure": "needs a look", "error": "error, will retry",
    "pending": "to screen", "filtered": "filtered by rule", "duplicate": "duplicate", "done": "already handled",
    "applied": "applied", "unconfirmed": "unconfirmed", "manual": "apply by hand", "blocked": "apply by hand", "failed": "apply by hand",
}


_SPECIAL = re.compile(r"([\\`*_~#|<>\[\]])")
_UNSAFE_URL = re.compile(r"[\s\x00-\x1f\x7f-\x9f()<>\[\]|`\\\"]")


def md(text) -> str:
    """Text from a posting, an email or a model as one harmless line of Markdown (finding A26): it can't start a
    link, an HTML tag, a table cell or a new block."""
    return _SPECIAL.sub(r"\\\1", " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(text or "")).split()))


def md_link(text, url) -> str:
    """A link only for a plain https address; anything else stays unlinked text."""
    url = str(url or "")
    try:
        ok = not _UNSAFE_URL.search(url) and urlsplit(url).scheme == "https" and bool(urlsplit(url).hostname)
    except ValueError:
        ok = False
    return f"[{md(text)}]({url})" if ok else md(text)


def _code(text) -> str:
    """An ID inside backticks."""
    return "`" + " ".join(str(text or "").replace("`", "").replace("|", "").split()) + "`"


def _age(ts: int) -> str:
    return f"{max(0, int((time.time() - ts) // 86400))}d" if ts else "?"


def _loc(locations_json: str) -> str:
    locs = json.loads(locations_json)
    if not locs:
        return ""
    return locs[0] + (f" +{len(locs) - 1}" if len(locs) > 1 else "")


def shortlist(db: DB, cap: int) -> tuple[list, int]:
    """Top `cap` eligible, still-open jobs not yet in applications.csv, in apply order; plus total eligible."""
    hist = history.load(config.APPLICATIONS_CSV)
    max_failures = config.settings()["applying"]["max_failures"]
    rows = [r for r in db.rows("stage = 'eligible' AND active = 1")
            if not hist.blocking_status(r["url"], r["company"], r["title"], max_failures)]
    rows = queue_order(db, rows)
    return rows[:cap], len(rows)


def write_shortlist(db: DB, cap: int, day: str | None = None) -> Path:
    day = day or datetime.now().strftime("%Y-%m-%d")
    top, total = shortlist(db, cap)
    unsure = db.rows("stage = 'unsure' AND active = 1", limit=30)

    out = [
        f"# Shortlist {day}",
        "",
        f"Generated {datetime.now():%H:%M} · {total} eligible (the first {len(top)} in apply order: 📌 pinned, then 🆕 posted in the last 24 hours, then by fit; daily limit {cap})"
        f" · {len(unsure)} need a look",
        "",
        "## Eligible",
        "",
        "| # | Company | Job | Location | System | Resume | Fit | Posted | ID |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    now, pins = time.time(), pinned(db)
    for i, r in enumerate(top, 1):
        fit = "?" if r["fit"] is None else str(r["fit"])
        new = " 📌" if r["id"] in pins else " 🆕" if posted_today(r["date_posted"], now) else ""
        out.append(f"| {i} | {md(r['company'])}{new} | {md_link(r['title'], r['url'])} | {md(_loc(r['locations']))} "
                   f"| {md(r['ats'])} | {md(r['resume'])} | {fit} | {_age(r['date_posted'])} | {_code(r['id'])} |")
    if unsure:
        out += ["", "## Needs a look from you", "",
                "Then run `jobagent mark <ID> apply` or `jobagent mark <ID> skip --reason ...`.", "",
                "| Company | Job | Reason | Quote | ID |", "|---|---|---|---|---|"]
        for r in unsure:
            evidence = (json.loads(r["screen_json"] or "{}").get("llm") or {}).get("evidence", "")
            out.append(f"| {md(r['company'])} | {md_link(r['title'], r['url'])} | {md(r['reason'])} "
                       f"| {md(str(evidence)[:160])} | {_code(r['id'])} |")

    config.SHORTLIST_DIR.mkdir(parents=True, exist_ok=True)
    path = config.SHORTLIST_DIR / f"{day}.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def append_run_log(fs: FetchStats | None, ss: ScreenStats | None, shortlist_path: Path | None, db: DB,
                   results: list | None = None, mode: str = "dry_run", review: Path | None = None) -> Path:
    day = datetime.now().strftime("%Y-%m-%d")
    path = config.RUN_LOG_DIR / f"{day}.md"
    title = "fetch and screen" if results is None else ("apply" if fs is None else "fetch, screen and apply")
    lines = [f"# Standalone agent · {title} ({datetime.now():%H:%M})", ""]
    if fs:
        src = ", ".join(f"{k} {v}" for k, v in fs.per_source.items())
        lines.append(f"- Fetched: {src or 'none'}; {fs.new} new")
        for k, v in fs.errors.items():
            lines.append(f"- **Fetching {md(k)} failed**: {md(v[:200])}")
        lines.append("- After the hard rules: " + ", ".join(f"{STAGE_LABEL.get(k, k)} {v}" for k, v in sorted(fs.stages.items())))
    if ss:
        outcome = " / ".join(f"{STAGE_LABEL.get(k, k)} {v}" for k, v in sorted(ss.outcomes.items())) or "none"
        lines.append(f"- LLM screened {ss.attempted} this run: {outcome}")
    totals = db.stage_counts()
    lines.append("- Database totals: " + ", ".join(f"{STAGE_LABEL.get(k, k)} {v}" for k, v in sorted(totals.items())))
    if shortlist_path:
        lines.append(f"- Today's shortlist: `{shortlist_path.relative_to(config.ROOT)}`")
    if results is None:
        lines.append("- Screening only this time, no application pages opened")
    else:
        counts: dict[str, int] = {}
        for _, o in results:
            counts[o.status] = counts.get(o.status, 0) + 1
        names = {"submitted": "submitted", "dry_run": "filled (dry run)", "skip": "skipped", "blocked": "needs you",
                 "unconfirmed": "unconfirmed", "failed": "failed", "not_sent": "not sent", "unfinished": "not finished", "retry": "to retry"}
        mode_label = {"submit": "Real submissions", "hand_over": "Filled for you to send"}.get(mode, "Dry run (nothing submitted)")
        lines.append(f"- {mode_label}, {len(results)} job(s): " + " / ".join(f"{names[k]} {v}" for k, v in counts.items()))
        need = [(r, o) for r, o in results if o.status in ("blocked", "unconfirmed", "failed")]
        if need:
            lines.append("- **Needs you**:")
            lines += [f"  - {md(r['company'])} — {md(r['title'])}: "
                      + ("unconfirmed, check your inbox first: " if o.status == "unconfirmed" else "")
                      + f"{md(o.reason)} ({md_link('link', r['url'])})" for r, o in need[:15]]
        if review:
            lines.append(f"- Every answer, with screenshots: `{review.relative_to(config.ROOT)}`")
        lines.append("- Links to the jobs that weren't submitted: `manual_apply.md`")

    config.RUN_LOG_DIR.mkdir(parents=True, exist_ok=True)
    prefix = "\n---\n\n" if path.exists() and path.stat().st_size else ""
    with path.open("a", encoding="utf-8") as f:
        f.write(prefix + "\n".join(lines) + "\n")
    return path


def write_manual_list(db: DB) -> Path:
    """manual_apply.md: every job the agent couldn't finish, with the link and why — rebuilt after each run."""
    rows = db.rows("stage IN ('manual', 'blocked', 'failed', 'unconfirmed') AND active = 1")
    unconfirmed = [r for r in rows if r["stage"] == "unconfirmed" or reasons.has(r["reason"], reasons.AFTER_CLICK)]
    todo = [r for r in rows if r not in unconfirmed]
    essays = db.rows(f"stage = 'skip' AND active = 1 AND (reason LIKE '{reasons.ESSAY}:%' OR "
                     f"reason LIKE '{reasons.ESSAY_NO_AI}:%' OR reason LIKE '{reasons.COVER_LETTER}:%')")

    out = [
        "# Jobs to apply to by hand",
        "",
        f"Updated {datetime.now():%Y-%m-%d %H:%M} · {len(todo)} to apply by hand · {len(unconfirmed)} possibly submitted · {len(essays)} need writing",
        "",
        "After applying to one, run `uv run jobagent mark <ID> applied`: it leaves this list and applications.csv records it as submitted, so "
        "the agent never applies to it again. Not interested: `uv run jobagent mark <ID> skip`.",
    ]
    if unconfirmed:
        out += ["", "## Possibly already submitted (check your inbox for a confirmation first)", "", "| Company | Job | Details | ID |", "|---|---|---|---|"]
        out += [f"| {md(r['company'])} | {md_link(r['title'], r['url'])} | {md(r['reason'])} | {_code(r['id'])} |" for r in unconfirmed]
    out += ["", "## To apply by hand", "", "| # | Company | Job | System | Resume | Why it wasn't submitted | ID |", "|---|---|---|---|---|---|---|"]
    out += [f"| {i} | {md(r['company'])} | {md_link(r['title'], r['url'])} | {md(r['ats'])} | {md(r['resume'])} "
            f"| {md(r['reason'])} | {_code(r['id'])} |" for i, r in enumerate(todo, 1)]
    if essays:
        out += ["", "## Kept for you: essay or cover letter", "",
                "| Company | Job | What it needs | ID |", "|---|---|---|---|"]
        out += [f"| {md(r['company'])} | {md_link(r['title'], r['url'])} | {md(r['reason'])} | {_code(r['id'])} |" for r in essays]
    path = config.ROOT / "manual_apply.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path
