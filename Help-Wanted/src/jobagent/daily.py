"""The whole run (`jobagent daily`), started and stopped by hand in the front end (owner, 2026-12-23: no schedule for now):

new listings from both GitHub lists → hard rules → LLM screening → applications → daily_reports/YYYY-MM-DD.md.
Applications are a dry run unless applying.mode is submit AND the command has --submit. The inbox is read with the
model only when daily.scan_inbox is true.
Jobs posted in the last 24 hours are screened first and applied to first; older ones (up to max_age_days) are screened
in the background while the applications run.
The report ends with every job that still needs a person (link + reason), plus the questions only the user can answer.
A run that was stopped or crashed can be continued: `jobagent daily --resume`.
"""
from __future__ import annotations

import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config, control, pipeline, problems, reasons, report
from .rules import DAY
from .db import DB

log = logging.getLogger("jobagent")

REPORT_DIR = config.ROOT / "daily_reports"
_GENERIC = {"inc", "llc", "ltd", "corp", "corporation", "company", "group", "the", "and", "global", "international",
            "technologies", "technology", "systems", "services", "health", "insurance", "financial", "bank"}


def _company_words(company: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", company.lower()) if len(w) > 2 and w not in _GENERIC][:2]


def run_daily(db: DB, max_submissions: int | None = None, workers: int | None = None, mode: str = "dry_run", resume: bool = False,
              headless: bool | None = None) -> Path:
    cfg = config.settings().get("daily") or {}
    started = datetime.now(timezone.utc)
    from . import inbox
    from .llm import LLM
    scan_inbox = cfg.get("scan_inbox") is True  # off unless asked for: it sends email text to the model (finding A20)
    llm = LLM(private=False)
    mail_llm = LLM(private=True) if scan_inbox else None
    if scan_inbox:
        log.info("Daily run started: scanning the inbox for assessments, interview invitations and tasks...")
        try:
            inbox.scan(db, mail_llm)
            pending = inbox.open_items(db)
            if pending:
                log.info("The inbox has %d open task(s) (listed in today's briefing)", len(pending))
        except Exception as e:  # the inbox is a report, never a reason to skip the day's applications
            log.warning("Inbox scan failed: %s", e)
    from .apply import runner
    if resume and db.run_jobs(runner.unfinished_run(db, mode)["id"]):   # it had got as far as applying: go straight on
        fs, ss, backlog = pipeline.FetchStats(), pipeline.ScreenStats(), None
    else:
        log.info("Fetching new jobs...")
        fs = pipeline.fetch(db)
        limit = cfg.get("screen_limit", 120)
        log.info("%d new job(s); screening those posted in the last 24 hours first...", fs.new)
        ss = pipeline.screen_pending(db, limit, llm, posted_after=time.time() - DAY)
        backlog = pipeline.BacklogScreen(db.path, 0 if control.stop_requested() else max(0, limit - ss.attempted), llm)
        backlog.start()
        log.info("Applying now (jobs posted today first); older postings are screened in the background")

    note, results, review = "", [], None
    most = max_submissions if max_submissions is not None else cfg.get("max_submissions")
    if most is None and not resume:   # a continued run keeps the number it was started with
        most = sys.maxsize  # no daily limit: go on until the queue is empty
    if most is not None and most <= 0:
        note = "The daily limit is 0, so nothing was applied to."  # the runner would read 0 as "use the default"
    else:
        try:
            results = runner.run_apply(db, mode, most, workers=workers if workers is not None else cfg.get("workers"),
                                       llm=llm, screening=backlog, resume=resume, headless=headless)
            review = runner.write_review(results, mode)
            if getattr(results, "ended", "finished") != "finished":
                note = f"This run did not get to the end: {results.why}."
                if (last := db.last_run()) is not None and last["state"] in ("stopped", "crashed"):
                    note += " To go on where it stopped, press Continue on the page or run `uv run jobagent daily --resume` (with --submit if it was a real run)."
        except runner.AlreadyRunning as e:
            note = str(e)
    if backlog is not None:
        if backlog.is_alive():
            log.info("Applications finished, waiting for background screening...")
        backlog.join()
        ss.merge(backlog.stats)
    cap = config.settings()["applying"].get("batch_size", 20)
    report.write_shortlist(db, cap)
    report.write_manual_list(db)
    report.append_run_log(fs, ss, None, db, results, mode, review)

    emails = _confirmations(started)
    brief: list[str] = []
    try:
        if scan_inbox:
            inbox.scan(db, mail_llm)  # mail that arrived during the run: new tasks, and the day's confirmations
            brief = inbox.briefing(db)
        else:
            brief = ["## 📋 Daily briefing", "", "- Inbox scanning is off (settings.yaml `daily.scan_inbox`), so new "
                     "assessments, interviews and tasks are not listed here: check your email"]
            if (waiting := len(inbox.open_items(db))):
                brief.append(f"- {waiting} open task(s) from earlier scans: `uv run jobagent inbox list`")
    except Exception as e:
        log.warning("Building the daily briefing failed: %s", e)
        brief = ["## 📋 Daily briefing", "", f"- ⚠ Reading the inbox failed: {report.md(e)}"]
    return write_report(db, fs, ss, results, emails, started, review, note, brief, mode)


def _stats(db: DB) -> list[str]:
    from . import stats
    try:
        return stats.section(db)
    except Exception as e:  # the stats are a report; never fail the day's report because of them
        log.warning("Cumulative stats failed: %s", e)
        return []


def _confirmations(since: datetime) -> list[tuple[datetime, str, str]] | None:
    """(time, sender, subject) of application-confirmation emails since the run started; None without Gmail access
    (an empty list is a run that got none, which the report must not call a read failure)."""
    from .apply.mail import Mailbox
    mailbox = Mailbox.from_env(config.profile()["contact"]["email"])
    if mailbox is None:
        return None
    try:
        return mailbox.confirmations(since)
    except Exception as e:  # mail is a cross-check only; never fail the daily report because of it
        log.warning("Reading confirmation emails failed: %s", e)
        return None


def write_report(db: DB, fs, ss, results: list, emails: list | None, started: datetime, review: Path | None,
                 note: str = "", brief: list[str] | None = None, mode: str = "dry_run") -> Path:
    md, link = report.md, report.md_link
    day = datetime.now().strftime("%Y-%m-%d")
    by = {k: [(r, o) for r, o in results if o.status == k] for k in ("submitted", "skip", "blocked", "failed", "unconfirmed", "retry", "unfinished")}
    # these keep their place in the queue: applying by hand as well would send the application twice
    held = [(r, o) for r, o in by["blocked"] if reasons.has(o.reason, reasons.NEEDS_APPROVAL, reasons.DAILY_LIMIT)] + by["unfinished"]
    need = [(r, o) for r, o in by["blocked"] + by["failed"] if (r, o) not in held]
    needs_writing = (reasons.ESSAY, reasons.ESSAY_NO_AI, reasons.COVER_LETTER)
    essays = [(r, o) for r, o in by["skip"] if reasons.has(o.reason, *needs_writing)]
    other_skips = [(r, o) for r, o in by["skip"] if not reasons.has(o.reason, *needs_writing)]
    mail_text = [f"{frm} {subj}".lower() for _, frm, subj in emails or []]

    def mailed(r) -> int:
        """How many of today's confirmation emails mention this company."""
        words = _company_words(r["company"])  # every distinctive word, so "American Fidelity" ≠ "American Family"
        return sum(all(w in t for w in words) for t in mail_text) if words else 0

    # a confirmation email can only be credited to a failed job if the company sent more of them than we submitted
    submitted_at = {}
    for r, _ in by["submitted"]:
        submitted_at[r["company"]] = submitted_at.get(r["company"], 0) + 1
    # only jobs the agent actually tried to submit (failed midway / no success page); blocked ones were never sent
    possibly = [(r, o) for r, o in need if o.status == "failed"
                and mailed(r) > submitted_at.get(r["company"], 0)]
    flagged = {r["id"] for r, _ in possibly}
    need = [(r, o) for r, o in need if r["id"] not in flagged]
    questions: dict[str, list[str]] = {}
    for r, o in need:
        if reasons.has(o.reason, reasons.UNANSWERED):
            for q in reasons.unanswered_questions(o.reason):
                questions.setdefault(q.strip(), []).append(r["company"])
    unsure = db.rows(f"stage = 'unsure' AND active = 1 AND screened_at >= '{started.astimezone():%Y-%m-%dT%H:%M}'")

    outcome = " / ".join(f"{report.STAGE_LABEL.get(k, k)} {v}" for k, v in sorted(ss.outcomes.items())) or "none"
    stale = len(db.rows(f"stage = 'filtered' AND reason LIKE '{reasons.TOO_OLD}:%'"))
    src = ", ".join(f"{k} {v}" for k, v in fs.per_source.items())
    out = [
        f"# Daily application report {day}",
        "",
        *(brief or []),
        *([""] if brief else []),
        *_stats(db),
        "## This run",
        "",
        f"- New jobs: {src or '0'} in the two GitHub lists, **{fs.new} new**; LLM screened {ss.attempted}: {outcome}",
        f"- Postings older than {config.settings().get('max_age_days')} days, no longer screened or applied to: {stale}",
        f"- Applications: **{len(by['submitted'])} submitted**, {len(need) + len(possibly)} need you, "
        f"{len(essays)} need writing, {len(other_skips)} skipped for other reasons"
        + (f", {len(held)} waiting in the queue" if held else "") + (f", **{len(by['unconfirmed'])} unconfirmed** (Submit clicked, result unknown)" if by["unconfirmed"] else "") + (f", {len(by['retry'])} not reached because of rate limits (next run)" if by["retry"] else ""),
        "- Gmail confirmations: not read (not configured, or reading failed)" if emails is None else
        f"- Application confirmations received in Gmail during the run: {len(emails)}" if emails else "- No application confirmations in Gmail yet during the run",
    ]
    if mode != "submit":
        filled = sum(o.status == "dry_run" for _, o in results)
        out.append(f"- Dry run: nothing was submitted; {filled} form(s) filled on the employers' pages")
    if (broken := sum(o.status in problems.RESULTS for _, o in results if not reasons.has(o.reason, reasons.NEEDS_APPROVAL, reasons.DAILY_LIMIT))):
        out.append(f"- {broken} application(s) went wrong; what happened is on the Problems page (`uv run jobagent problems`)")
    if note:
        out.append(f"- ⚠ {md(note)}")
    for title, rows in fs.errors.items():
        out.append(f"- ⚠ Fetching {md(title)} failed: {md(rows[:160])}")
    if by["unconfirmed"]:
        out += ["", f"## ⚠ Unconfirmed: may already be sent, check your inbox before doing anything ({len(by['unconfirmed'])})", ""]
        out += [f"{i}. {link(r['company'] + ' — ' + r['title'], r['url'])} — {md(o.reason[:200])}"
                + (" (the inbox has mail that may confirm it)" if mailed(r) > submitted_at.get(r["company"], 0) else "")
                + f" (ID `{md(r['id'])}`)" for i, (r, o) in enumerate(by["unconfirmed"], 1)]

    out += ["", f"## ❗ Apply by hand ({len(need)})", ""]
    out += [f"{i}. {link(r['company'] + ' — ' + r['title'], r['url'])} — {md(o.reason[:140])} (ID `{md(r['id'])}`)"
            for i, (r, o) in enumerate(need, 1)] or ["None today."]
    if held:
        out += ["", f"## ⏳ Still in the queue, don't apply by hand ({len(held)})", "",
                "Answer the waiting questions (`uv run jobagent ui`); the program goes on with these itself.", ""]
        out += [f"- {link(r['company'] + ' — ' + r['title'], r['url'])} — {md(o.reason[:140])} (ID `{md(r['id'])}`)" for r, o in held]
    if possibly:
        out += ["", f"## ❓ Recorded as not submitted, but the inbox has a confirmation from this company ({len(possibly)}; check the inbox before deciding)", ""]
        out += [f"{i}. {link(r['company'] + ' — ' + r['title'], r['url'])} — {md(o.reason[:100])} (ID `{md(r['id'])}`)"
                for i, (r, o) in enumerate(possibly, 1)]
    if questions:
        out += ["", "## Questions for you (add the answers to config/answers.yaml and these jobs can be applied to automatically)", ""]
        out += [f"- {md(q)} ({', '.join(md(x) for x in dict.fromkeys(c))})" for q, c in questions.items()]
    if essays:
        out += ["", f"## ✍ Skipped by rule: essay or cover letter required ({len(essays)}; apply by hand if you want)", ""]
        out += [f"{i}. {link(r['company'] + ' — ' + r['title'], r['url'])} — {md(o.reason[:120])}"
                for i, (r, o) in enumerate(essays, 1)]
    if unsure:
        out += ["", f"## 🤔 Screening was unsure, please take a look ({len(unsure)})", "",
                "To apply: `uv run jobagent mark <ID> apply`; to skip: `uv run jobagent mark <ID> skip`"]
        out += [f"- {link(r['company'] + ' — ' + r['title'], r['url'])} — {md((r['reason'] or '')[:120])} (ID `{md(r['id'])}`)"
                for r in unsure]
    out += ["", f"## ✅ Submitted today ({len(by['submitted'])})", ""]
    out += [f"- {md(r['company'])} — {md(r['title'])}" for r, _ in by["submitted"]] or ["None today."]
    out += ["", "Every job collected so far that needs applying by hand is in `manual_apply.md`. After applying to one, run `uv run jobagent mark <ID> applied`."]
    if review:
        out.append(f"What was entered for each question: `{review.relative_to(config.ROOT)}`")

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"{day}.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path
