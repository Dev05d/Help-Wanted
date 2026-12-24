"""Fetch → hard filter → LLM screen. Each step updates the DB; report.py turns it into files."""
from __future__ import annotations

import fcntl
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime

from . import config, control, history, reasons
from .db import DB, row_to_posting
from .llm import LLM
from .rules import (DAY, applicant_schools, apply_order, blocked_company, company_title_key, coop_title, csv_category,
                    hard_filter, pick_resume, too_old)
from .screen import fit_score, rate_fit, screen
from .sources import simplify, speedyapply

log = logging.getLogger("jobagent")

# Stages recomputed from scratch on every fetch; everything else is a settled decision.
REEVALUATED = ("new", "filtered", "duplicate", "pending", "error")
# Settled stages that still lead somewhere (the apply queue, the manual list): a blocklisted company, a posting
# older than max_age_days, or a co-op is pulled out of them.
QUEUED = ("eligible", "unsure", "manual", "blocked", "failed")
SOURCE_LABEL = {"Simplify": "SimplifyJobs", "SpeedyApply": "SpeedyApply"}


@dataclass
class FetchStats:
    per_source: dict[str, int] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    new: int = 0
    stages: dict[str, int] = field(default_factory=dict)


@dataclass
class ScreenStats:
    attempted: int = 0
    outcomes: dict[str, int] = field(default_factory=dict)

    def merge(self, other: "ScreenStats") -> None:
        self.attempted += other.attempted
        for k, v in other.outcomes.items():
            self.outcomes[k] = self.outcomes.get(k, 0) + v


def fetch(db: DB) -> FetchStats:
    cfg, stats = config.settings(), FetchStats()
    term = cfg["term"]
    # SpeedyApply first so Simplify's richer fields (active flag, sponsorship, degrees) win on overlap.
    for name, module in (("SpeedyApply", speedyapply), ("Simplify", simplify)):
        key = name.lower()
        try:
            postings = module.fetch(cfg["sources"][key], term)
        except Exception as e:  # one broken source shouldn't stop the other
            log.error("Fetching %s failed: %s", name, e)
            stats.errors[name] = str(e)
            continue
        stats.per_source[name] = len(postings)
        stats.new += sum(db.upsert(p) for p in postings)
    db.commit()
    stats.stages = refilter(db)
    return stats


def refilter(db: DB) -> dict[str, int]:
    """Apply hard rules, applications.csv history, and company+title dedup to every unsettled row."""
    cfg = config.settings()
    hist = history.load(config.APPLICATIONS_CSV)
    term, max_failures = cfg["term"], cfg["applying"]["max_failures"]
    blocklist = cfg.get("blocked_companies")
    max_age, now, pins = cfg.get("max_age_days"), time.time(), set(pinned(db))
    prof = config.profile()
    who = {"level": config.applicant_level(prof), "schools": applicant_schools(prof),
           "citizen": bool(prof["work_authorization"]["us_citizen_or_permanent_resident"])}

    def stale(r) -> str | None:  # a job you pinned is applied to whatever its age
        return None if r["id"] in pins else too_old(r["date_posted"], max_age, now)

    for r in db.rows(f"stage IN ({','.join('?' * len(QUEUED))})", QUEUED):
        if reason := blocked_company(r["company"], blocklist) or stale(r) or coop_title(r["title"]):
            db.update(r["id"], stage="filtered", reason=reason)  # back in REEVALUATED: returns once the rule lets it

    marks = ",".join("?" * len(REEVALUATED))
    taken: dict[str, str] = {}
    for r in db.rows(f"stage NOT IN ({marks})", REEVALUATED, order="date_posted DESC"):
        if reasons.closed(r["reason"]) or not r["active"] and r["stage"] in QUEUED and not reasons.has(r["reason"], reasons.AFTER_CLICK):
            continue   # closed before anything was sent: the same job posted again is looked at afresh
        taken.setdefault(company_title_key(r["company"], r["title"]), r["id"])

    counts: dict[str, int] = {}
    for r in db.rows(f"stage IN ({marks})", REEVALUATED, order="date_posted DESC"):
        p = row_to_posting(r)
        key = company_title_key(p.company, p.title)
        reason = blocked_company(p.company, blocklist) or hard_filter(p, term, **who) or stale(r)  # keep the original reason
        if reason:
            stage = "filtered"
        elif blocked := hist.blocking_status(p.url, p.company, p.title, max_failures):
            stage, reason = "done", f"applications.csv already has a record ({blocked})"
        elif taken.get(key, r["id"]) != r["id"]:
            stage, reason = "duplicate", f"same company and job as {taken[key]}"
        else:
            taken[key] = r["id"]
            # keep an earlier error visible until the retry actually runs
            stage = "error" if r["stage"] == "error" else "pending"
            reason = r["reason"] if stage == "error" else None
        if stage != r["stage"] or reason != r["reason"] or r["resume"] is None:
            db.update(r["id"], stage=stage, reason=reason, resume=pick_resume(p.title, p.category))
        counts[stage] = counts.get(stage, 0) + 1
    db.commit()
    return counts


def screen_pending(db: DB, limit: int | None = None, llm: LLM | None = None, ids: list[str] | None = None,
                   posted_after: float | None = None, workers: int | None = None) -> ScreenStats:
    """LLM-screen the newest pending jobs posted within max_age_days, or only those posted after `posted_after`
    (or exactly `ids`, if they are still pending)."""
    cfg = config.settings()
    sc, term = cfg["screening"], cfg["term"]
    limit = sc["per_run"] if limit is None else limit
    if ids:
        rows = [r for r in (db.get(i) for i in ids) if r is not None and r["stage"] in ("pending", "error")]
    else:
        where, params = "stage IN ('pending', 'error') AND active = 1", ()
        if posted_after:
            where, params = where + " AND date_posted >= ?", (posted_after,)
        elif max_age := cfg.get("max_age_days"):
            where, params = where + " AND (date_posted = 0 OR date_posted >= ?)", (time.time() - max_age * DAY,)
        rows = db.rows(where, params, order="date_posted DESC", limit=limit)
    rows = [r for r in rows if not blocked_company(r["company"], cfg.get("blocked_companies"))]
    stats = ScreenStats(attempted=len(rows))
    if not rows:
        return stats

    llm, profile = llm or LLM(private=False), config.profile()
    csv_rows = []
    with ThreadPoolExecutor(max_workers=workers or sc["workers"]) as pool:
        futures = {pool.submit(screen, r, llm, profile, term, sc["jd_max_chars"]): r for r in rows}
        for fut in as_completed(futures):
            if control.stop_requested():   # the rest stays unscreened, for the next time
                for f in futures:
                    f.cancel()
            if fut.cancelled():
                stats.attempted -= 1
                continue
            r = futures[fut]
            attempts = r["screen_attempts"] + 1
            now = datetime.now().isoformat(timespec="seconds")
            try:
                res = fut.result()
            except Exception as e:
                stage = "unsure" if attempts >= sc["max_attempts"] else "error"
                reason = f"JD/LLM error, {attempts} attempt(s): {type(e).__name__}: {str(e)[:160]}"
                db.update(r["id"], stage=stage, reason=reason, screen_attempts=attempts, screened_at=now)
                db.commit()  # not held until the next LLM reply: a submit marker on another connection waits on it
                stats.outcomes[stage] = stats.outcomes.get(stage, 0) + 1
                log.warning("[%s] %s — %s: %s", stage, r["company"], r["title"], reason)
                continue
            db.update(r["id"], stage=res.stage, reason=res.reason, screen_attempts=attempts,
                      screen_json=json.dumps(res.data, ensure_ascii=False), screened_at=now,
                      fit=fit_score(res.data.get("llm") or {}))
            stats.outcomes[res.stage] = stats.outcomes.get(res.stage, 0) + 1
            log.info("[%s] %s — %s: %s", res.stage, r["company"], r["title"], res.reason)
            if res.stage == "skip":
                csv_rows.append({
                    "applied_at": history.now_str(), "company": r["company"], "title": r["title"],
                    "category": csv_category(r["category"] or ""), "resume": r["resume"] or "",
                    "url": r["url"], "source": SOURCE_LABEL.get(r["source"], r["source"]),
                    "status": history.SKIPPED, "failure_reason": f"screening rule: {res.reason}",
                })
            db.commit()
    history.append(config.APPLICATIONS_CSV, csv_rows)
    return stats


class BacklogScreen(threading.Thread):
    """Screens older pending jobs on its own DB connection while today's applications run (user, 2026-11-01:
    today's applications and the older backlog at the same time). Shares the run's LLM, so both stay within one rate limit, with fewer threads than
    the applications so today's jobs get most of it (a pre-submit check starved of the LLM once failed a job)."""

    def __init__(self, db_path, limit: int, llm: LLM) -> None:
        super().__init__(name="screen-backlog", daemon=True)
        self.db_path, self.limit, self.llm, self.stats = db_path, limit, llm, ScreenStats()

    def run(self) -> None:
        db = DB(self.db_path)
        try:
            workers = (config.settings().get("daily") or {}).get("backlog_workers", 2)
            self.stats = screen_pending(db, self.limit, self.llm, workers=workers)
        except Exception:
            log.exception("Background screening failed")
        finally:
            db.close()


def score_fit(db: DB, llm: LLM | None = None) -> int:
    """Give a fit score to eligible jobs that don't have one (screened before scores existed, or the reply lacked it).
    Returns how many got one; a job whose JD can't be read stays unrated and is tried again next time."""
    rows = db.rows("stage = 'eligible' AND active = 1 AND fit IS NULL")
    # a JD that couldn't be read at screening won't be readable for a score either: don't ask again every run
    rows = [r for r in rows if not json.loads(r["screen_json"] or "{}").get("jd_missing")]
    if not rows:
        return 0
    cfg = config.settings()
    sc, term = cfg["screening"], cfg["term"]
    llm, profile = llm or LLM(private=False), config.profile()
    log.info("Scoring the fit of %d eligible job(s)...", len(rows))
    scored = 0
    with ThreadPoolExecutor(max_workers=sc["workers"]) as pool:
        futures = {pool.submit(rate_fit, r, llm, profile, term, sc["jd_max_chars"]): r for r in rows}
        for fut in as_completed(futures):
            if control.stop_requested():
                for f in futures:
                    f.cancel()
            if fut.cancelled():
                continue
            r = futures[fut]
            try:
                fit = fut.result()
            except Exception as e:
                log.warning("Fit score failed for %s — %s: %s: %s", r["company"], r["title"], type(e).__name__, str(e)[:120])
                continue
            if fit is not None:
                db.update(r["id"], fit=fit)
                db.commit()
                scored += 1
    return scored


def pinned(db: DB) -> list[str]:
    """Jobs the user wants in the next run, in the order they were pinned (`jobagent mark ID next`)."""
    return json.loads(db.meta("apply_first") or "[]")


def unpin(db: DB, jid: str) -> None:
    if jid in (ids := pinned(db)):
        db.meta("apply_first", json.dumps([i for i in ids if i != jid]))


def queue_order(db: DB, rows: list) -> list:
    return apply_order(rows, time.time(), pinned(db))


def apply_running() -> bool:
    """A run holds the browser right now, started here or in a terminal (runner._apply_lock)."""
    try:
        with (config.DATA_DIR / "apply.lock").open("r") as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return False


def mark(db: DB, jid: str, decision: str, reason: str | None) -> None:
    """Manual override: queue a job again (apply), put it first in the next run (next), never apply (skip), or record
    that you applied by hand (applied)."""
    r = db.get(jid)
    if r is None:
        raise SystemExit(f"Job not found: {jid}")
    if not db.conn.in_transaction:
        db.conn.execute("BEGIN IMMEDIATE")   # one after the other with the run's own look right before Submit
    if any(a["job_id"] == jid for a in db.latest_attempts("submitting")) and apply_running():
        db.conn.rollback()
        raise SystemExit("This application is being sent right now, so it is too late to change that. Wait for the result, then record what happened.")
    stage = {"apply": "eligible", "next": "eligible", "skip": "skip", "applied": "applied"}[decision]
    db.update(jid, stage=stage, reason=reason or f"marked by hand as {decision}")
    if decision in ("apply", "next"):  # your decision clears earlier unconfirmed / failed rows, never a submitted one
        history.append(config.APPLICATIONS_CSV, [{
            "applied_at": history.now_str(), "company": r["company"], "title": r["title"],
            "category": csv_category(r["category"] or ""), "resume": r["resume"] or "",
            "url": r["url"], "source": SOURCE_LABEL.get(r["source"], r["source"]),
            "status": history.REQUEUED, "failure_reason": reason or f"marked by hand as {decision}",
        }])
    if decision == "next" and jid not in (ids := pinned(db)):
        db.meta("apply_first", json.dumps(ids + [jid]))
    elif decision != "next":
        unpin(db, jid)
    if stage == "applied":  # you applied by hand: record it so the agent never applies again
        history.append(config.APPLICATIONS_CSV, [{
            "applied_at": history.now_str(), "company": r["company"], "title": r["title"],
            "category": csv_category(r["category"] or ""), "resume": r["resume"] or "",
            "url": r["url"], "source": history.MANUAL, "status": history.SUBMITTED, "failure_reason": "",
        }])
    if stage == "skip":
        history.append(config.APPLICATIONS_CSV, [{
            "applied_at": history.now_str(), "company": r["company"], "title": r["title"],
            "category": csv_category(r["category"] or ""), "resume": r["resume"] or "",
            "url": r["url"], "source": SOURCE_LABEL.get(r["source"], r["source"]),
            "status": history.SKIPPED, "failure_reason": reason or "marked by hand as skip",
        }])
    db.commit()
