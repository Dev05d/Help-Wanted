"""Cumulative application stats for the daily report (the user, 2026-11-04): since the day applying started
(settings.yaml `daily.stats_since`), how many applications in total, how many the agent sent, and how many online
assessments, interviews and rejections came back. Everything is recomputed from the stored inbox items and
applications.csv on every run, so the totals grow as new mail is scanned.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from . import config, history
from .db import DB
from .inbox import _company_key, _tenant_companies, applied_mails, sender_company

_GENERIC = {"inc", "llc", "ltd", "corp", "corporation", "company", "group", "the", "and", "global", "international",
            "technologies", "technology", "systems", "services", "holdings", "co"}
ROWS = [("total", "Applications"), ("agent", "Sent by the agent"), ("oa", "Assessments"), ("interview", "Interviews"),
        ("rejection", "Rejections")]


def since_date() -> date:
    raw = str((config.settings().get("daily") or {}).get("stats_since") or "").strip()
    return date.fromisoformat(raw) if raw else date.min


def _words(company: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9]+", company.lower()) if w not in _GENERIC]
    return [w for w in words if len(w) > 2][:2] or words[:1]  # "HP Inc." → hp


def agent_submissions(since: date) -> list[tuple[datetime, str]]:
    """(time, company) of every application the agent itself submitted (not ones you recorded with `mark applied`)."""
    out = []
    for r in history.read_rows(config.APPLICATIONS_CSV):  # unconfirmed rows are not submissions
        if r.get("status") != history.SUBMITTED or r.get("source") == history.MANUAL:
            continue
        try:
            t = datetime.strptime(r["applied_at"][:16], "%Y-%m-%d %H:%M")
        except (KeyError, TypeError, ValueError):
            continue
        if t.date() >= since:
            out.append((t, r.get("company", "")))
    return sorted(out)


def _distinct(db: DB, kind: str, since: date, before: date | None) -> int:
    """Companies that sent this kind of mail: an assessment and its reminders count once."""
    rows = db.conn.execute("select company, subject, received from inbox_items where kind=? and substr(received, 1, 10) >= ?",
                           (kind, since.isoformat())).fetchall()
    keys = {_company_key(c) or re.sub(r"\W+", "", (s or "").lower())[:40]
            for c, s, r in rows if before is None or r[:10] < before.isoformat()}
    return len(keys)


def _rejections(db: DB, since: date, before: date | None) -> int:
    rows = db.conn.execute("select company, subject, received from inbox_items where kind='rejection' "
                           "and substr(received, 1, 10) >= ?", (since.isoformat(),)).fetchall()
    return len({(_company_key(c), re.sub(r"\W+", "", (s or "").lower())[:40], r[:10])
                for c, s, r in rows if before is None or r[:10] < before.isoformat()})


def cumulative(db: DB, since: date | None = None, before: date | None = None) -> dict[str, int]:
    """The counts, from `since` up to (not including) `before`; `before=None` means up to now.
    Total applications = confirmation emails, plus agent submissions for which no confirmation came (Vizient sends none)."""
    since = since or since_date()
    mails = [m for m in applied_mails(db, since=since) if before is None or m[0].date() < before]
    agent = [a for a in agent_submissions(since) if before is None or a[0].date() < before]
    tenants = _tenant_companies(db)  # gaig@myworkday.com is Great American
    texts = [f"{sender} {subject} {sender_company(sender, subject, tenants)}".lower() for _, sender, subject in mails]
    used: set[int] = set()
    unmatched = 0
    for t, company in agent:  # each confirmation email accounts for at most one submission
        words = _words(company)
        hit = next((i for i, (mt, _, _) in enumerate(mails) if i not in used and words
                    and all(re.search(rf"\b{re.escape(w)}", texts[i]) for w in words)
                    and t - timedelta(minutes=15) <= mt.replace(tzinfo=None) <= t + timedelta(days=2)), None)
        if hit is None:
            unmatched += 1
        else:
            used.add(hit)
    return {"total": len(mails) + unmatched, "agent": len(agent), "oa": _distinct(db, "assessment", since, before),
            "interview": _distinct(db, "interview", since, before), "rejection": _rejections(db, since, before)}


def section(db: DB, today: date | None = None) -> list[str]:
    """Markdown for the daily report."""
    today = today or date.today()
    since = since_date()
    now, before = cumulative(db, since), cumulative(db, since, before=today)
    start = "the first record" if since == date.min else f"{since:%Y-%m-%d}"
    out = [f"## 📊 Cumulative stats (since {start})", "", "| Item | Total | New today |", "|---|---|---|"]
    out += [f"| {label} | **{now[k]}** | +{now[k] - before[k]} |" for k, label in ROWS]
    out += ["", "Applications are counted by confirmation email, plus agent submissions for which no confirmation came; \"Sent by the agent\" counts the agent's own rows in applications.csv. "
            "Assessments and interviews count once per company, so reminders aren't counted again. The totals update after each run's inbox scan. Saved emails are deleted after a submission, so assessments, interviews and rejections count from the last deletion.", ""]
    return out
