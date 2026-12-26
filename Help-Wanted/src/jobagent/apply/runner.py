"""Apply to shortlisted jobs: open → fill (one or more steps) → submit, or stop before submit in dry-run → record."""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import queue
import re
import sqlite3
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .. import approvals, classifier_log, config, control, history, pipeline, problems, reasons, resume, sites
from ..db import FORGET_INBOX, DB
from ..llm import LLM, Throttled
from ..report import md, md_link
from ..rules import blocked_company, canonical_key, company_title_key, csv_category, too_old
from . import answers, audit, forms
from .adapters import (Adapter, Blocked, Failed, Skip, Unconfirmed, adapter_for, already_applied_reason, click_button,
                       settle)
from .browser import BrowserSession
from .mail import Mailbox

log = logging.getLogger("jobagent")

MAX_STEPS = 25   # pages plus waits for slow pages / refreshes (J&J ran out at 12); stuck pages are caught separately
# Anything not submitted goes on the manual-apply list and is never retried automatically,
# so a job you apply to by hand can't be applied to again by the agent.
STAGE = {"submitted": "applied", "skip": "skip", "blocked": "manual", "unconfirmed": "manual", "failed": "manual"}
CSV_STATUS = {"submitted": history.SUBMITTED, "skip": history.SKIPPED, "blocked": history.FAILED,
              "unconfirmed": history.UNCONFIRMED, "failed": history.FAILED}
LABEL = {"submitted": "✅ Submitted", "dry_run": "🟡 Dry run: filled", "skip": "⏭ Skipped", "blocked": "✋ Needs you",
         "unconfirmed": "❓ Unconfirmed", "failed": "❌ Failed", "retry": "🔁 Retry later", "not_sent": "↩ Not sent",
         "unfinished": "⏸ Not finished"}
# hand_over: fill and check like a dry run, then the applicant checks the open window and clicks Submit; the program never does
HAND_OVER = "hand_over"
HAND_OVER_MINUTES = 60
CODE_MINUTES = 15  # submit mode: how long a form waits for the applicant to type an emailed code
SOURCE_LABEL = {"Simplify": "SimplifyJobs", "SpeedyApply": "SpeedyApply"}
# unknown sites that show no fillable form need a person (usually an account wall); known ATSes get retried
_MANUAL = {True: " (this site may need a login first; apply by hand)", False: ""}
# outcomes that use up one of the batch's target: an unconfirmed one may well have been sent
_COUNTED = ("submitted", "dry_run", "unconfirmed")
# "blocked" for one of these isn't the job's fault: only the attempt is recorded, under this status, and the job keeps
# its place in the queue
_HELD = {reasons.NEEDS_APPROVAL: "needs_approval", reasons.DAILY_LIMIT: "daily_limit"}
# a button that reads like sending an application: never pressed in a dry run
_SENDS = re.compile(r"(?i)submit|apply|send|finish")
# The attempts row written right before a real submit click. _record's row for the outcome supersedes it; if the run
# dies in between (killed session, crash, closed laptop, minutes into an emailed-code wait) it stays the job's latest
# attempt, and the next run must not apply again: recover_interrupted() sends the job to the manual list instead.
SUBMITTING = "submitting"
# every "the click may have gone through" reason carries the code reasons.AFTER_CLICK: report.write_manual_list lists those
# under "Possibly already submitted" (check the inbox first) instead of with the jobs to apply to by hand
INTERRUPTED = (reasons.AFTER_CLICK + ": Submit was clicked but the program stopped before seeing the result (clicked at {at}; the "
               "process was killed, crashed, or the computer slept), so it may have been submitted: run `uv run jobagent brief` or "
               "check your inbox for a confirmation first; if it did not go through, queue it again (jobagent mark <ID> apply)")
LEFT_OPEN = (reasons.AFTER_CLICK + ": the form was open for you to send (since {at}) when the program stopped, so you may have submitted it: "
             "check your inbox for a confirmation; if you did not, queue it again (jobagent mark <ID> apply)")
AFTER_CLICK = reasons.AFTER_CLICK + ": Submit was clicked but no confirmation was seen ({error}); it may have been submitted, check your inbox for a confirmation first"


BROWSER_LIVES = 3  # how often one worker opens a browser before it gives up on a run
_GONE = re.compile(r"(?i)(target|browser|context|page)\b.*\b(closed|crashed)|connection closed|pipe closed")
STOPPED = "Stopped by you before it was finished; nothing was sent"
BROWSER_GONE = "The browser stopped working before this application was finished; nothing was sent"


class Unfinished(Exception):
    """The run stops here, before Submit: the job keeps its place in the queue."""


class Decided(Exception):
    """The applicant settled this job by hand while the run was going (owner, 2026-12-23): nothing is sent."""


class Results(list):
    """What a run did, and how it ended: finished | stopped (by the applicant) | crashed."""
    ended = "finished"
    why = ""


@dataclass
class Outcome:
    status: str
    reason: str
    answers: list[dict] = field(default_factory=list)
    screenshots: list[str] = field(default_factory=list)
    url: str = ""


class _ClickBudget:
    """Submit clicks still allowed today (finding A18), shared by the workers. The apply lock keeps other runs out."""

    def __init__(self, left: int):
        self._left, self._lock = left, threading.Lock()

    def take(self) -> bool:
        """Use one click; False when none is left."""
        with self._lock:
            if self._left <= 0:
                return False
            self._left -= 1
            return True

    def spent(self) -> bool:
        with self._lock:
            return self._left <= 0


def _daily_limit(cfg: dict) -> int | None:
    """None: no limit (owner, 2026-12-23)."""
    value = cfg.get("max_per_day")
    if value is not None and (type(value) is not int or value < 0):
        raise SystemExit(f"settings.yaml: applying.max_per_day must be a whole number, 0 or more, or empty for no limit, not {value!r}")
    return value


@dataclass
class ApplyContext:
    llm: LLM
    profile: dict
    mode: str                                  # dry_run | submit | hand_over
    mailbox: Mailbox | None
    credentials: tuple[str, str] | None = field(repr=False)   # never in a log or an error
    shots_dir: Path
    accounts_in_dry_run: bool = False          # allow Workday sign-in / sign-up during dry runs
    headed: bool = False                       # a person can see the window
    workday_auth_attempts: int = 0
    workday_signin_tried: bool = False
    workday_verified: bool = False
    workday_account_created: bool = False
    create_accounts: bool = False              # the applicant allowed new Workday accounts in setup
    row: object = None                         # the job being worked on (one context per worker thread)
    answer_cache: dict = field(default_factory=dict)   # this job's LLM answers, reused when a page is re-filled
    corrections: dict = field(default_factory=dict)    # fixes from the pre-submit check: (label, nth) → value
    audit_rounds: int = 0                              # correction rounds used by the pre-submit check
    seen: list = field(default_factory=list)           # every field shown on earlier pages, with what it displayed
    field_options: dict = field(default_factory=dict)  # (label, nth) → dropdown options read while filling
    audit_settled: dict = field(default_factory=dict)  # (label, value) that stayed after re-entering the fix
    db_path: Path | None = None                        # where the "submitting" marker goes before a real submit
    submit_clicked: bool = False                       # this job's submit button was (maybe) clicked
    resume_path: Path | None = None                    # the one file this job may send
    resume_sha256: str = ""                            # its contents when the job started
    budget: _ClickBudget | None = None                 # the daily limit on Submit clicks (submit mode), if there is one
    nav_before: object = None                          # the page before the last Next / Back click
    ask: Callable[[str], str] = input                  # a question for the applicant in the terminal (hand_over)
    opened: object = None                              # the page as it was first shown (hand_over)
    handed_over: bool = False                          # the form was ready and the applicant took over
    sent_unexpectedly: bool = False                    # a Next / Back click led to a confirmation: stop the run
    doing: str = ""                                    # what this job is at, for the log and the problem report
    trail: list = field(default_factory=list)          # everything it was at, with the time
    failure: dict = field(default_factory=dict)        # the page and the error when it went wrong


def _doing(ctx, what: str) -> None:
    """Say what is happening now: in the log the applicant follows, and for a problem report. Questions, never answers."""
    what = " ".join(str(what).split())[:140]
    ctx.doing = what
    if (trail := getattr(ctx, "trail", None)) is not None:
        trail.append(f"{datetime.now():%H:%M:%S} {what}")
    log.info("   %s", what)


def _check_stop(ctx) -> None:
    """A safe point: nothing was sent yet and nothing is half-clicked."""
    if getattr(ctx, "mode", "") != HAND_OVER and not getattr(ctx, "submit_clicked", False) and control.stop_requested():
        raise Unfinished(STOPPED)


def _decided_since(db: DB, row) -> str:
    """"skip" or "applied" when the applicant marked the job after the run read it, else ""."""
    now, was = db.get(row["id"]), row["stage"] if "stage" in row.keys() else ""
    return now["stage"] if now is not None and now["stage"] in ("skip", "applied") and now["stage"] != was else ""


def _refuse_decided(db: DB, row) -> None:
    if (said := _decided_since(db, row)):
        raise Decided("You marked this job as " + ("\"never apply\"" if said == "skip" else "\"I applied myself\"") + " while the run was going; nothing was sent")


def read_credentials(path: Path) -> tuple[str, str] | None:
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    e = re.search(r"(?im)^\s*(?:email|e-mail)\s*[:=]\s*(\S+)", text)
    p = re.search(r"(?im)^\s*password\s*[:=]\s*(\S+)", text)
    return (e.group(1), p.group(1)) if e and p else None


def may_create_accounts(path: Path) -> bool:
    """`jobagent setup --workday` writes this line once the applicant agreed; anything but a plain yes means no."""
    return path.exists() and bool(re.search(r"(?im)^[ \t]*create accounts[ \t]*:[ \t]*yes[ \t]*$", path.read_text(encoding="utf-8")))


def resolve_file(profile: dict, row, what: str, accept: str) -> Path | None:
    if what == "resume":
        path = resume.source(resume.of(row))
        a = (accept or "").lower()
        if a and not any(x in a for x in ("pdf", "*/*", "application/*")):
            raise Blocked("The form doesn't take PDF files; apply by hand")
        return path
    if what == "transcript":
        path = config.ROOT / profile["transcript"]
        if not path.is_file():
            raise Blocked(f"The form asks for a transcript and {profile['transcript']} is missing")
        return path
    return None


def _resume_for_job(row, ctx: ApplyContext) -> Path:
    """The job's resume and its parsed copy, settled before the form is opened: the final check counts the jobs and
    schools in the parsed copy, so without a current one it would pass on nothing (finding A17)."""
    key = resume.of(row)
    path = resume.source(key)
    content = path.read_bytes()
    data = resume.structured(key)
    if data is None or data.get("source_sha1") != hashlib.sha1(content).hexdigest():
        raise Blocked(f"The resume {key} isn't parsed yet or the file changed: run `uv run jobagent resume parse`")
    ctx.resume_path, ctx.resume_sha256 = path, hashlib.sha256(content).hexdigest()
    return path


def _check_resume_unchanged(ctx: ApplyContext) -> None:
    if (path := getattr(ctx, "resume_path", None)) is None:
        return
    try:
        same = resume.source(resume.of(ctx.row)) == path \
            and hashlib.sha256(path.read_bytes()).hexdigest() == ctx.resume_sha256
    except OSError:
        same = False
    if not same:
        raise Blocked("The resume file changed while the form was being filled; not submitted")


def _show(v) -> str:
    if isinstance(v, list):
        return ", ".join(map(str, v))
    if isinstance(v, bool):
        return "checked" if v else "unchecked"
    return str(v)


def _enter(page: Page, f: dict, value, ctx, row) -> str | None:
    """Fill one field; a file counts only once the site has taken it. A dry run holds uploads back (nosend.py), so there is nothing to wait for."""
    find = lambda v: resolve_file(ctx.profile, row, v, f.get("accept", ""))  # noqa: E731
    if f["kind"] != "file":
        return forms.fill_field(page, {**f, "company": row["company"]}, value, find)
    if ctx.mode == "dry_run" and not (ctx.accounts_in_dry_run and sites.system_of(page.url) == "workday"):   # nosend.py lets those through
        log.info("   Dry run: the file isn't sent to the site, so the page may show it as missing or still loading")
        return forms.fill_field(page, f, value, find)
    with forms.Upload(page) as upload:
        err = forms.fill_field(page, f, value, find) or upload.problem()
    if err:
        log.warning("   %s: %s", f["label"] or "File", err)
    return err


def _uploaded(page: Page, path: Path | None) -> bool:
    """The file's name is already listed on the page (Workday redraws the upload box after each upload)."""
    try:
        return bool(path) and page.get_by_text(path.name, exact=False).count() > 0
    except PlaywrightError:
        return False


def _note_for_classifier(ctx: ApplyContext, plan, todo: list[dict], row) -> None:
    """Log-only mode, dry runs only: the required questions the program can't answer go into the classifier's test log. The plan is
    only read, and no fault in here may touch the form."""
    if ctx.mode != "dry_run" or not classifier_log.on():
        return
    try:
        open_, about = {*plan.ask, *plan.unknown}, answers.about_others(todo)   # what the plan itself left open, nothing else
        classifier_log.record([f for f in todo if f.get("required") and (f.get("label") or f["id"]) in open_ and f["id"] not in about
                               and not answers.is_essay(f)], row)
    except Exception as e:  # noqa: BLE001 - only the note is lost
        log.warning("   The classifier's test notes couldn't be made (%s); the form isn't affected", type(e).__name__)


def _fill_step(page: Page, adapter: Adapter, snap: forms.Snapshot, row, ctx: ApplyContext, resume_pdf: Path, qa: list) -> None:
    done, handled, errors = set(), set(), []
    for pass_no in range(3):  # later passes pick up conditional questions revealed by earlier answers
        if pass_no and adapter.prepare(page, ctx):  # an upload can make Workday re-parse the resume and add entries
            snap = forms.snapshot(page, adapter.root)
        todo = [f for f in snap.fields if adapter.relevant(f) and f["id"] not in done]
        if pass_no:  # redrawn copies of fields already answered in this step aren't new questions
            todo = [f for f in todo if not ((f["kind"], f["label"], f.get("nth", 0)) in handled
                                            and (f["kind"] == "file" or not forms.is_empty(f)))]
        if not todo:
            break
        _doing(ctx, f"Reading {len(todo)} question(s) and working out the answers")
        forms.load_dropdown_options(page, todo, lambda f: answers.to_type(f, todo, ctx.profile, row, ctx.llm, ctx.answer_cache))   # noqa: B023  used at once
        ctx.field_options.update({(f["label"], f.get("nth", 0)): f["options"] for f in todo if f.get("options")})
        plan = answers.plan(todo, ctx.llm, ctx.profile, row, resume_pdf, ctx.answer_cache)
        _note_for_classifier(ctx, plan, todo, row)
        if plan.conflicts:
            raise Blocked("Stopped: a work-authorization answer doesn't match your profile: " + "; ".join(plan.conflicts[:3]))
        if plan.cover_letter_required:
            raise Skip(f"{reasons.COVER_LETTER}: the form requires a cover letter")
        if plan.essays:
            raise Skip(f"{reasons.ESSAY}: kept for you to write and submit: " + "; ".join(plan.essays[:3]))
        if plan.open_ended:
            raise Skip(f"{reasons.ESSAY_NO_AI}: the question asks for an answer written without AI, write it yourself: " + "; ".join(plan.open_ended[:3]))
        if plan.unknown and _only_extra_entries(plan.unknown, ctx) and adapter.prepare(page, ctx):
            # a re-parse after the upload added an entry the resume doesn't have (J&J: a blank Work Experience 5):
            # prepare() deleted it; read the page again instead of giving up
            log.info("   Removed the extra experience entries, reading this page again")
            page.wait_for_timeout(1500)
            snap = forms.snapshot(page, adapter.root)
            continue
        if plan.unknown:
            raise Blocked(reasons.unanswered(plan.unknown[:4]))
        if plan.ask:
            raise Blocked(f"{reasons.NEEDS_APPROVAL}: {len(plan.ask)} new question(s) wait for your approval: "
                          "run `uv run jobagent review`: " + "; ".join(plan.ask[:4]))
        for it in plan.items:  # the pre-submit check found this field wrong earlier: enter its correction instead
            if (fix := audit.correction(ctx, it.field)) is not None:
                it.value, it.basis = fix, "audit-fix"
        for it in plan.held:   # nothing to type, but worked out in this run like any other answer: the check before Submit has to know
            if not any(q["label"] == it.field["label"] and q.get("nth", 0) == it.field.get("nth", 0) and q["kind"] == it.field["kind"] and not q["error"] for q in qa):
                qa.append({"label": it.field["label"], "kind": it.field["kind"], "value": _show(it.value), "basis": it.basis, "error": None,
                           "nth": it.field.get("nth", 0)})
        retry = []
        sig = forms.page_signature(page)
        for it in sorted(plan.items, key=lambda it: it.field["kind"] != "file"):
            if forms.page_signature(page) != sig:
                if not forms.still_on_page(page, it.field):
                    log.info("   The page moved to the next step while being filled; the remaining fields are left to that step")
                    return
                sig = forms.page_signature(page)  # the same form, redrawn: keep filling
            f = it.field
            _check_stop(ctx)
            _doing(ctx, f"{'Uploading' if f['kind'] == 'file' else 'Filling'}: {f['label'] or f['kind']}")
            if f["kind"] == "file" and _uploaded(page, resolve_file(ctx.profile, row, str(it.value), f.get("accept", ""))):
                continue  # already uploaded; uploading again would attach a second copy
            err = _enter(page, f, it.value, ctx, row)
            if not err and (kept := forms.kept_number(page, f, it.value)) is not None:
                it.value = kept
            qa.append({"label": f["label"], "kind": f["kind"], "value": _show(it.value), "basis": it.basis, "error": err,
                       "nth": f.get("nth", 0)})
            if f["kind"] == "combobox":
                forms.close_list(page)  # never leave a dropdown open over the next fields
            if err and f.get("required"):
                retry.append((it, len(qa) - 1))
            if f["kind"] == "file" and not err and ctx.mode == "dry_run":
                page.wait_for_timeout(3500)  # let resume parsing finish before typing answers
        if retry:  # Workday redraws sections after a pick, so look the field up again instead of reusing a stale id
            page.keyboard.press("Escape")
            page.wait_for_timeout(600)
            fresh = {(g["kind"], g["label"], g.get("nth", 0)): g for g in forms.snapshot(page, adapter.root).fields}
        for it, qa_index in retry:  # dropdowns occasionally fail to open on the first try
            page.keyboard.press("Escape")
            page.wait_for_timeout(600)
            f = fresh.get((it.field["kind"], it.field["label"], it.field.get("nth", 0)), it.field)
            if f is not it.field and f["kind"] != "file" and isinstance(f.get("value"), str) and isinstance(it.value, str) \
                    and f["value"] and forms.best_option(it.value, [f["value"]], fuzzy=False):
                qa[qa_index]["error"] = None  # the redrawn field already holds the wanted value (e.g. auto-selected)
                continue
            if f["kind"] == "combobox" and not f.get("options"):
                # planned without its options (Salesforce, 2026-11-13: the degree list wasn't read, the planner wrote
                # "B.Eng." and the list has only GED / HS / AA / BA / BS): read them now and let the resume decide
                forms.load_dropdown_options(page, [f])
                page_fields = [g for g in fresh.values() if g is not f] + [f]
                if (fix := answers._education_by_school(page_fields, row).get(f["id"])) is not None:
                    log.info("   \"%s\": using %s from the resume (%r is not an option)", f["label"][:60], fix.value, it.value)
                    it = answers.Item(f, fix.value, fix.basis)
                    qa[qa_index].update(value=_show(it.value), basis=it.basis)
            kept_here = None
            err = _enter(page, f, it.value, ctx, row)
            if not err and (kept := forms.kept_number(page, f, it.value)) is not None:
                it.value = kept_here = kept
            qa[qa_index]["error"] = err
            if kept_here is not None:
                qa[qa_index]["value"] = _show(it.value)
            if err:
                errors.append(f"{f['label'][:60]}: {err}")
        done |= {f["id"] for f in todo}
        handled |= {(f["kind"], f["label"], f.get("nth", 0)) for f in todo}
        page.wait_for_timeout(800)
        snap = forms.snapshot(page, adapter.root)
    if errors:
        raise Failed("Required fields could not be filled: " + "; ".join(errors[:4]))
    _match_education_to_schools(page, adapter, row, ctx, qa)


def _only_extra_entries(labels: list[str], ctx: ApplyContext) -> bool:
    """Every unanswerable field belongs to an entry past the resume's count ("Work Experience 5" for 4 jobs)."""
    from .adapters import resume_targets
    targets = resume_targets(ctx)
    for label in labels:
        m = re.match(r"(?i)^(work experience|education) (\d+) —", label)
        if not m or int(m.group(2)) <= targets["work" if m.group(1).lower().startswith("work") else "edu"]:
            return False
    return bool(labels)


def _match_education_to_schools(page: Page, adapter: Adapter, row, ctx: ApplyContext, qa: list) -> None:
    """Now that every entry shows its school / company, give each the degree, major, job title and description of
    that resume entry (no LLM). The planner may have gone by position: HPE gave the bachelor's school the Master's."""
    snap = forms.snapshot(page, adapter.root)
    fields = [{**f, "options": f.get("options") or ctx.field_options.get((f.get("label"), f.get("nth", 0))) or []}
              for f in snap.fields if adapter.relevant(f)]
    fixes = {**answers._education_by_school(fields, row), **answers._experience_by_company(fields, row)}
    for f_id, it in fixes.items():
        err = forms.fill_field(page, it.field, it.value, lambda v: None)
        if err and forms.norm(it.field.get("label")) == "field of study":
            # the list may lack the major (RBC has no "Artificial Intelligence"): the nearest broader field
            for broader in forms.broader_majors(str(it.value)):
                page.keyboard.press("Escape")
                if not (err := forms.fill_field(page, it.field, broader, lambda v: None)):
                    it = answers.Item(it.field, broader, it.basis)
                    break
        if it.field["kind"] == "combobox":
            page.keyboard.press("Escape")
        log.info("   Corrected \"%s\" from the resume: %s -> %s%s", it.field.get("label"), (audit.shown(it.field) or "blank")[:40], str(it.value)[:40],
                 f" (failed: {err})" if err else "")
        qa.append({"label": it.field["label"], "kind": it.field["kind"], "value": _show(it.value), "basis": "resume",
                   "error": err, "nth": it.field.get("nth", 0)})


def _check_not_sent(page: Page, adapter: Adapter, ctx: ApplyContext, snap: forms.Snapshot) -> None:
    """A confirmation after a Next / Back click means the application may be in although Submit was never pressed."""
    if ctx.nav_before is not None and adapter.is_success(snap, ctx.nav_before):
        log.error("⛔ A confirmation page appeared after a Next / Back click: the application may have been SENT. "
                  "Stopping the run; check your inbox")
        ctx.submit_clicked = ctx.sent_unexpectedly = True
        raise Unconfirmed(f"{reasons.AFTER_CLICK}: a confirmation page appeared after a Next / Back click, so it may "
                          "have been submitted, check your inbox for a confirmation first")


def _click(page: Page, btn: dict, ctx: ApplyContext | None, adapter: Adapter) -> None:
    """Every click that moves between pages. Outside submit mode only the adapter's own Next / Back button may be
    pressed, and never one that reads like sending (finding A15)."""
    if ctx is None or ctx.mode != "submit":
        snap = forms.snapshot(page, adapter.root)
        moves = {b["id"] for b in (adapter.next_button(snap), adapter.back_button(snap)) if b}
        send = adapter.submit_button(snap)
        text = btn.get("text") or ""
        if btn["id"] not in moves or (send and send["id"] == btn["id"]) or _SENDS.search(text):
            raise Failed(f"Dry run: refused to click \"{text[:40]}\", it isn't a plain Next button")
    if ctx is not None:
        ctx.nav_before = forms.snapshot(page, None)
    click_button(page, btn)
    settle(page, 3000)
    if ctx is not None:
        _check_not_sent(page, adapter, ctx, forms.snapshot(page, None))


def _final_audit(page: Page, adapter: Adapter, ctx: ApplyContext, qa: list, shot) -> None:
    """Read back what the page displays and compare it with the facts (rules, then an LLM judge).
    Returns when everything matches. Problems that can't be corrected within audit.MAX_ROUNDS raise Failed: nothing is
    submitted."""
    found: list[audit.Problem] = []
    while True:
        snap = forms.snapshot(page, adapter.root)
        if (missing := forms.missing_required([f for f in snap.fields if adapter.relevant(f)])):
            raise Failed("These required fields are still blank: " + "; ".join(missing[:5]))
        try:
            items, found = audit.run(page, adapter, snap, ctx, qa)
        except (PlaywrightError, Throttled, Blocked):  # model not answering: the job is tried again later
            raise
        except Exception as e:  # no verdict means no submission
            shot("before-submit")
            raise Failed(f"The pre-submit check did not finish ({type(e).__name__}: {str(e)[:120]}), not submitted") from e
        found = audit.unsettled(found, ctx)  # the model's complaints; run() already did this for the rules' own
        if not found:
            log.info("   🔎 Pre-submit check passed")
            return
        log.info("   🔎 Pre-submit check found %d problem(s): %s", len(found), audit.describe(found))
        if ctx.audit_rounds >= audit.MAX_ROUNDS or any(p.fix is None for p in found):
            break
        ctx.audit_rounds += 1
        audit.remember(ctx, found)
        earlier = [p for p in found if p.item is None]
        if earlier:  # a review page: the wrong values were entered on earlier pages
            if not _fix_on_earlier_pages(page, adapter, earlier, shot, ctx.audit_settled, ctx):
                break
        if (here := [p for p in found if p.item is not None]) and not audit.fix_here(page, items, here, ctx.audit_settled, ctx.profile):
            break
        log.info("   Corrected, checking again")
    shot("before-submit")
    raise Failed("Pre-submit check failed, not submitted: " + audit.describe(found))


def _fix_on_earlier_pages(page: Page, adapter: Adapter, problems: list, shot=lambda tag: None,
                          settled: dict | None = None, ctx: ApplyContext | None = None) -> bool:
    """A review page shows wrong values entered on earlier pages. Go Back until every one of those fields has been seen,
    then forward page by page re-entering ONLY those fields, Next, … back to the review page. Nothing else on those pages
    is refilled (refilling a whole Workday page once dropped an education entry). True if every fix went in."""
    want = {(forms.norm(p.field), p.nth): p.fix for p in problems}

    def key(f: dict):
        label, nth = forms.norm(f.get("label") or ""), f.get("nth", 0)
        if (hit := next((k for k in ((label, nth), (label, None)) if k in want), None)):
            return hit
        # the same question read a little differently on another visit (a trailing note, "Required"): one label
        # starting with the other, long enough not to be a generic word like "Name"
        return next((k for k in want if k[1] in (None, nth) and min(len(k[0]), len(label)) >= 25
                     and (label.startswith(k[0]) or k[0].startswith(label))), None)

    seen, backs = set(), 0
    while seen != set(want) and backs < 8:
        back = adapter.back_button(forms.snapshot(page, adapter.root))
        if back is None:
            break
        _click(page, back, ctx, adapter)
        backs += 1
        for _ in range(7):  # Workday re-renders a step for a few seconds after Back (Elanco: fields missing at 3 s)
            fields = forms.snapshot(page, adapter.root).fields
            if any(adapter.relevant(f) for f in fields):
                break
            page.wait_for_timeout(1500)
        seen |= {k for f in fields if (k := key(f))}
    if seen != set(want):
        log.info("   Went back %d page(s) without finding the fields to change: %s", backs, "; ".join(p.field for p in problems if
                                                                (forms.norm(p.field), p.nth) not in seen)[:120])
        return False
    log.info("   Going back %d page(s) to change: %s", backs, "; ".join(p.field[:40] for p in problems))
    for n in range(backs):
        snap = forms.snapshot(page, adapter.root)
        touched = []
        for f in snap.fields:
            if (k := key(f)) and (err := forms.fill_field(page, f, want[k], lambda v: None)):
                if settled is not None and re.search(r"(?i)field of study|major|discipline|degree", f.get("label") or "") \
                        and reasons.has(err, reasons.NO_OPTION) \
                        and audit.close_enough(f.get("label"), audit.shown(f), want[k], ctx.profile if ctx else {}):
                    # the list doesn't offer it (RBC has no "Artificial Intelligence"): the current pick is the closest
                    log.info("   \"%s\": the list has no \"%s\", keeping \"%s\"", f.get("label"), want[k], audit.shown(f))
                    page.keyboard.press("Escape")
                    settled[audit.settled_key(f.get("label"), f.get("nth", 0), audit.shown(f))] = True
                    continue
                log.info("   Change failed: %s (%s)", f.get("label"), err)
                return False
            if k:
                touched.append((f.get("label"), f.get("nth", 0), want[k]))
                # Tab, not Escape: move focus on so Workday commits the pick (Elanco: an Escape-closed pick showed
                # on the page but "Save and Continue" saved the old value)
                page.keyboard.press("Tab")
                page.wait_for_timeout(500)
        if touched:  # read the fixed fields back: a pick that didn't stick must not pass as fixed
            page.wait_for_timeout(1500)
            now = {(g.get("label"), g.get("nth", 0)): audit.shown(g) for g in forms.snapshot(page, adapter.root).fields}
            for label, nth, value in touched:
                log.info("   Changed \"%s\" to \"%s\", the page now shows \"%s\"", (label or "")[:50], str(value)[:50], now.get((label, nth), "?")[:50])
                before = next((p.shown for p in problems if forms.norm(p.field) == forms.norm(label)), None)
                if ctx is not None and (label, nth) in now:   # the check reads these records: they show the page as it is now
                    for record in ctx.seen:
                        if (record.get("label"), record.get("nth", 0)) == (label, nth):
                            record["value"] = now[label, nth]
                if before and now.get((label, nth)) == before:
                    if settled is not None and re.search(r"(?i)field of study|major|discipline|degree", label or "") \
                            and audit.close_enough(label, before, str(value), ctx.profile if ctx else {}):
                        settled[audit.settled_key(label, nth, before)] = True  # nothing closer in the list
                    elif settled is not None and re.search(r"(?i)\bphone\b.*\btype\b|device type", label or "") \
                            and forms.best_option(str(value), [before]):
                        # the list's word for it: "Mobile" re-entered on NVIDIA's list picks "Home Cellular" again
                        log.info("   \"%s\": the list's \"%s\" means \"%s\", keeping it", (label or "")[:50], before[:50], str(value)[:30])
                        settled[audit.settled_key(label, nth, before)] = True
                    else:  # any other field must take the fix (RBC: school country stayed "Other" and was submitted)
                        log.info("   Change did not take effect: \"%s\" is still \"%s\"", (label or "")[:50], before[:50])
                        return False
            shot(f"fix{n + 1}")
        nxt, sig = adapter.next_button(snap), forms.page_signature(page)
        if nxt is None:
            return False
        _click(page, nxt, ctx, adapter)
        for _ in range(8):  # Workday saves the step before moving on: give it up to ~15 s
            if forms.page_signature(page) != sig:
                break
            page.wait_for_timeout(1500)
        if forms.page_signature(page) == sig:
            log.info("   Clicking Next after the change did not advance: %s", "; ".join(forms.snapshot(page, adapter.root).errors[:2]))
            return False
    return adapter.submit_button(forms.snapshot(page, adapter.root)) is not None


def _enter_code(page: Page, snap: forms.Snapshot, before_ids: set[str], code: str) -> None:
    """Type the emailed code into the boxes that appeared after submit (one box, or one box per character)."""
    textual = ("text", "number", "tel")
    boxes = [f for f in snap.fields if f["kind"] in textual and f["id"] not in before_ids] or \
            [f for f in snap.fields if f["kind"] in textual and re.search(r"(?i)security|code", f["label"])]
    if not boxes:
        raise Failed("Received the code, but found no box on the page to type it in")
    if len(boxes) >= len(code):
        for f, ch in zip(boxes, code):
            page.locator(f'[data-ja-id="{f["id"]}"]').fill(ch)
    else:
        page.locator(f'[data-ja-id="{boxes[0]["id"]}"]').fill(code)
    page.wait_for_timeout(800)


def _mark_submitting(db_path: Path, row, qa: list, shots: list, url: str, mode: str = "submit") -> None:
    """Record that a real submit is about to be clicked, or may be by the applicant. On a connection of its own: this runs in a worker thread,
    and the run's DB connection belongs to the main thread."""
    marks = DB(db_path)
    try:
        marks.conn.execute("BEGIN IMMEDIATE")   # a decision made in the front end comes wholly before this, or is refused after it
        _refuse_decided(marks, row)
        marks.add_attempt(row["id"], mode, SUBMITTING, "clicking Submit, no result yet" if mode == "submit" else
                          "handed over, no result yet", qa, shots, url)
    finally:
        marks.close()  # close() commits


def _submit(page: Page, adapter: Adapter, sub: dict, ctx: ApplyContext, qa: list, shots: list, shot) -> Outcome:
    sites.check_page(page)
    _check_stop(ctx)
    since = datetime.now(timezone.utc)
    before = forms.snapshot(page, None)  # what the page said already: none of it proves a submission (finding A14)
    before_ids = {f["id"] for f in before.fields}
    shot("before-submit")
    _check_resume_unchanged(ctx)
    if (budget := getattr(ctx, "budget", None)) is not None and not budget.take():
        raise Blocked(f"{reasons.DAILY_LIMIT}: today's limit of Submit clicks (applying.max_per_day) is used up; "
                      "not submitted, the job stays in the queue")
    if ctx.db_path is not None:
        try:
            _mark_submitting(ctx.db_path, ctx.row, qa, shots, page.url)
        except sqlite3.Error as e:  # without the marker a crash after the click could lead to a second application
            raise Failed(f"Could not record the \"submitting\" marker ({e}); not submitted, to avoid a duplicate application after a crash") from e
    ctx.submit_clicked = True  # set before the click: a click that raised may still have reached the site
    _doing(ctx, "Clicking Submit and waiting for the confirmation")
    click_button(page, sub)
    deadline, code_done, waited_for_human, snap = time.time() + 30, False, False, None
    waited_for_code, solved = False, False
    while time.time() < deadline:
        page.wait_for_timeout(2000)
        try:
            snap = forms.snapshot(page, None)
        except PlaywrightError:
            continue  # still navigating to the confirmation page; a failure here must not hide a real submission
        if adapter.is_success(snap, before):
            shot("submitted")
            return Outcome("submitted", "Submitted (confirmation page seen" + (", after an emailed code)" if waited_for_code else ")"), qa, shots, page.url)
        if snap.captcha:
            if not ctx.headed:
                shot("captcha")
                raise Blocked("A CAPTCHA appeared on submit")
            if not waited_for_human:
                # a person completes it in the visible window, then we continue
                shot("captcha")
                log.warning("\a   ⚠ A CAPTCHA appeared: complete it in the open browser window (waiting %d minutes)", CAPTCHA_MINUTES)
                _call_applicant(page, ctx.row["company"])
                waited_for_human, give_up = True, time.time() + 60 * CAPTCHA_MINUTES
            solved, deadline = False, give_up   # also when a second round of it comes up
        elif waited_for_human and not solved:
            solved, deadline = True, time.time() + 45   # it's gone: the site takes the form now, or says why not
        if not code_done and ctx.mailbox is None and ctx.headed and adapter.email_code_needed(page, snap, before):
            # "enter the code to confirm you're a human": the applicant types it and sends the form, the program waits
            sites.check_page(page)  # never invite the applicant to type a code on another site
            shot("code-requested")
            page.bring_to_front()
            log.warning("\a   👉 %s asks for the code it emailed you: type it in the open window and click Submit there "
                        "(waiting %d minutes)", ctx.row["company"], CODE_MINUTES)
            code_done = waited_for_code = True
            deadline = time.time() + 60 * CODE_MINUTES
        if not code_done and adapter.email_code_needed(page, snap, before):
            shot("code-requested")
            _doing(ctx, "The site asks for an emailed code; looking for it in the inbox")
            code = adapter.email_code(ctx, since)
            if not code and adapter.is_success(forms.snapshot(page, None), before):
                continue   # it went through meanwhile
            if not code:
                raise Blocked("No emailed code arrived within 3 minutes")
            try:
                sites.check_page(page)  # the code took a while to arrive, and it goes only to an allowed site
                _enter_code(page, snap, before_ids, code)
                again = adapter.submit_button(forms.snapshot(page, adapter.root))
                if again:
                    click_button(page, again)
            except Blocked as e:  # Submit was already clicked, so this is not "nothing was sent"
                raise Unconfirmed(f"{reasons.AFTER_CLICK}: after Submit the page moved to another site, so the emailed code "
                                  f"was not used there. {e}") from e
            code_done, deadline = True, time.time() + 30
    shot("after-submit")
    if waited_for_human and not solved:
        raise Blocked(f"The CAPTCHA was not completed within {CAPTCHA_MINUTES} minutes; the application was not submitted, apply by hand")
    if waited_for_code:
        raise Blocked(f"The emailed code was not entered within {CODE_MINUTES} minutes, so it was probably not submitted")
    if snap and snap.errors:
        raise Failed("The page reported errors after Submit: " + "; ".join(snap.errors[:3]))
    overlays = f" (dialogs on the page: {', '.join(snap.frames)})" if snap and snap.frames else ""
    raise Unconfirmed(f"{reasons.AFTER_CLICK}: Submit was clicked but no success message appeared within 30 seconds; it may have been submitted, check your inbox" + overlays)


def _let_the_applicant_act(page: Page) -> None:
    page.wait_for_timeout(2000)


CAPTCHA_MINUTES = 10


def _call_applicant(page: Page, company: str) -> None:
    """A CAPTCHA is only ever solved by the applicant: put its window in front and say so on the desktop. Never stops the run."""
    try:
        page.bring_to_front()
    except PlaywrightError:
        pass
    _notify("A CAPTCHA needs you", f"{company}: solve it in the open browser window. The program waits {CAPTCHA_MINUTES} minutes and then goes on.")


def _notify(title: str, text: str) -> None:
    try:
        subprocess.run(["notify-send", "--urgency=critical", "--app-name=Help Wanted", "--", title, text], timeout=5, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass   # no notifications on this computer: the window and the log still say it


def _captcha_solved(page: Page, adapter: Adapter, minutes: int = CAPTCHA_MINUTES, company: str = "") -> bool:
    """A captcha while filling: wait for the applicant to solve it in the open window. True once it is gone."""
    log.warning("\a   ⚠ A CAPTCHA appeared: please solve it in the open window (waiting %d minutes)", minutes)
    _call_applicant(page, company)
    deadline = time.time() + 60 * minutes
    while time.time() < deadline and not page.is_closed():
        try:
            _let_the_applicant_act(page)
            if not forms.snapshot(page, adapter.root).captcha:
                return True
        except PlaywrightError:
            time.sleep(0.2)
    return False


def _sent_early(page: Page, adapter: Adapter, ctx: ApplyContext) -> bool:
    """The form was never declared ready, but the window was open: could the applicant have sent it already?"""
    if page.is_closed():
        try:
            said = ctx.ask(f"\n{ctx.row['company']}: the window was closed before the form was ready. "
                           "Did you click Submit? (yes / no / not sure): ")
        except (EOFError, KeyboardInterrupt, OSError):
            said = ""
        return said.strip().casefold() not in ("no", "n")
    try:
        return ctx.opened is not None and adapter.is_success(forms.snapshot(page, None), ctx.opened)
    except PlaywrightError:
        return True


def _shown_answers(snap: forms.Snapshot, adapter: Adapter) -> dict:
    return {(f["label"], f.get("nth", 0)): audit.shown(f) for f in snap.fields
            if f["kind"] != "file" and f.get("label") and adapter.relevant(f)}


def _hand_over(page: Page, adapter: Adapter, ctx: ApplyContext, qa: list, shots: list, shot) -> Outcome:
    """The form is filled and passed every check. From here only the applicant types or clicks: this watches for the
    confirmation. Whatever is unclear counts as "may have been sent", so the job is never tried again by itself."""
    sites.check_page(page)
    _check_resume_unchanged(ctx)
    before = forms.snapshot(page, None)
    filled = _shown_answers(before, adapter)
    shot("before-submit")
    if ctx.db_path is not None:
        try:
            _mark_submitting(ctx.db_path, ctx.row, qa, shots, page.url, HAND_OVER)
        except sqlite3.Error as e:
            raise Failed(f"Could not record that the form is open for you ({e}); closed, so that it can't be sent twice") from e
    ctx.submit_clicked = ctx.handed_over = True  # the applicant may send it from now on
    page.bring_to_front()
    log.warning("\a   👉 %s — %s is ready. Check every answer in the window, then click Submit yourself. "
                "To leave it, close the tab.", ctx.row["company"], ctx.row["title"][:50])
    now, captcha, deadline = dict(filled), False, time.time() + 60 * HAND_OVER_MINUTES
    while time.time() < deadline and not page.is_closed():
        try:
            _let_the_applicant_act(page)
            snap = forms.snapshot(page, None)
        except PlaywrightError:
            time.sleep(0.2)  # moving to the next page, or just closed
            continue
        if adapter.is_success(snap, before):
            shot("submitted")
            _note_changes(qa, filled, now)
            return Outcome("submitted", "Submitted by you (confirmation page seen" + (", after a captcha)" if captcha else ")"),
                           qa, shots, page.url)
        if snap.captcha and not captcha:
            captcha = True
            log.warning("\a   ⚠ A CAPTCHA appeared: please solve it in the open window")
        now.update({k: v for k, v in _shown_answers(snap, adapter).items() if k in filled})
    _note_changes(qa, filled, now)
    how = "the window was closed" if page.is_closed() else f"nothing happened for {HAND_OVER_MINUTES} minutes"
    try:
        said = ctx.ask(f"\n{ctx.row['company']}: {how} and no confirmation page was seen. Did you click Submit? (yes / no / not sure): ")
    except (EOFError, KeyboardInterrupt, OSError):
        said = ""
    if said.strip().casefold() in ("no", "n"):
        ctx.submit_clicked = False
        return Outcome("not_sent", "Filled and checked; you closed it without submitting" + (" (a captcha appeared)" if captcha else ""),
                       qa, shots, "")
    raise Unconfirmed(f"{reasons.AFTER_CLICK}: the form was handed to you, {how} and no confirmation page was seen"
                      f"{' (a captcha appeared)' if captcha else ''}; check your inbox for a confirmation first")


def _note_changes(qa: list, filled: dict, now: dict) -> None:
    """What the applicant corrected before sending: each one is a mistake to learn from. The log gets the questions only."""
    changed = [k for k in filled if now.get(k) != filled[k]]
    if changed:
        log.info("   You changed %d answer(s): %s", len(changed), "; ".join(label[:60] for label, _ in changed))
        qa.append({"label": "Changed by you", "kind": "audit", "basis": "audit", "error": None, "nth": 0,
                   "value": "; ".join(f"{label[:80]}: \"{filled[label, n][:60]}\" to \"{now[label, n][:60]}\"" for label, n in changed)})


def apply_job(session: BrowserSession, row, ctx: ApplyContext) -> Outcome:
    """One job. The one place that guarantees finding A13: once Submit was clicked, the outcome is "submitted" (a real
    confirmation) or "unconfirmed", whatever went wrong afterwards; it is never retried or filed as not sent."""
    qa: list[dict] = []
    shots: list[str] = []
    ctx.submit_clicked = False
    try:
        out = _attempt(session, row, ctx, qa, shots)
    except Exception as e:
        if not ctx.submit_clicked:
            raise
        log.exception("Error while handling %s (Submit already clicked)", row["id"])
        out = Outcome("unconfirmed", f"{type(e).__name__}: {str(e)[:200]}", qa, shots)
    if ctx.submit_clicked and out.status != "submitted":
        if not out.reason.startswith(f"{reasons.AFTER_CLICK}: "):
            out.reason = AFTER_CLICK.format(error=out.reason)
        out.status = "unconfirmed"
    if out.status in problems.RESULTS and not any(out.reason.startswith(f"{code}: ") for code in _HELD) and out.reason != STOPPED:
        problems.save(row, ctx.mode, out.status, out.reason, ctx.profile, doing=ctx.doing, trail=ctx.trail, answers=out.answers,
                      screenshots=out.screenshots, **ctx.failure)
    return out


def _attempt(session: BrowserSession, row, ctx: ApplyContext, qa: list, shots: list) -> Outcome:
    adapter = adapter_for(row["ats"])
    ctx.doing, ctx.trail, ctx.failure = "", [], {}
    _doing(ctx, "Opening the application form")
    try:
        page = session.new_page()
    except PlaywrightError as e:
        ctx.failure = {"error": e}
        return Outcome("unfinished", BROWSER_GONE, qa, shots)
    ctx.workday_auth_attempts, ctx.row = 0, row
    ctx.workday_signin_tried = ctx.workday_verified = ctx.workday_account_created = False
    ctx.answer_cache, ctx.corrections, ctx.audit_rounds, ctx.seen, ctx.field_options = {}, {}, 0, [], {}
    ctx.audit_settled, ctx.nav_before, ctx.sent_unexpectedly = {}, None, False
    ctx.opened, ctx.handed_over = None, False
    ctx.resume_path, ctx.resume_sha256 = None, ""

    def shot(tag: str) -> None:
        # a dry run of a job that was already submitted must not overwrite the real submission's screenshots
        path = ctx.shots_dir / f"{row['id']}{'-dry' if ctx.mode == 'dry_run' else ''}-{tag}.png"
        try:
            page.screenshot(path=str(path), full_page=True)
            shots.append(str(path))
        except PlaywrightError:
            pass

    def went_wrong(e: Exception) -> None:
        """Keep the page and the error for the problem report while the page is still there."""
        ctx.failure = {"error": e}
        try:
            ctx.failure["page"] = problems.look(forms.snapshot(page, None))
        except Exception:   # the page is gone or can't be read: the error alone has to do
            pass

    try:
        if ctx.db_path is not None:
            looks = DB(ctx.db_path)
            try:
                _refuse_decided(looks, row)
            finally:
                looks.close()
        resume_pdf = _resume_for_job(row, ctx)  # before the form is opened: no file, no application
        adapter.open(page, row, ctx, forms.snapshot)
        if ctx.mode == HAND_OVER:
            ctx.opened = forms.snapshot(page, None)
        last_sig, stuck, reloads, empty_waits, relooks = None, 0, 0, 0, 0
        while True:  # Workday's "Something went wrong, refresh the page" can break a click mid-step: reload, go on
            try:
                for step in range(1, MAX_STEPS + 1):
                    _check_stop(ctx)
                    sites.check_page(page)
                    snap = forms.snapshot(page, adapter.root)
                    if ctx.nav_before is not None:  # a confirmation can render well after the click
                        _check_not_sent(page, adapter, ctx, forms.snapshot(page, None))
                    if reloads < 2 and adapter.recover(page, snap):
                        reloads += 1
                        continue
                    if snap.captcha and ctx.mode == HAND_OVER and _captcha_solved(page, adapter, company=ctx.row["company"]):
                        continue
                    if snap.captcha:
                        raise Blocked("A CAPTCHA appeared or the site refused automated access; apply by hand")
                    if not any(adapter.relevant(f) for f in snap.fields) and (when := adapter.already_applied(snap)) is not None:
                        raise Skip(already_applied_reason(when))  # only a page without a form can be an "already applied" notice
                    if adapter.is_closed(snap):
                        raise Skip(f"{reasons.CLOSED}: the job is closed or no longer accepts applications")
                    if adapter.handle_auth(page, snap, ctx):
                        continue
                    fields = [f for f in snap.fields if adapter.relevant(f)]
                    if not fields and not adapter.submit_button(snap) and empty_waits < 4:
                        # no fields yet: still loading (Workday after a refresh showed only a spinner and a Next button;
                        # clicking it saved My Information unfilled, with the parser's "Middle Name: <first name>")
                        empty_waits += 1  # single-page apps often render the form a few seconds after navigation
                        page.wait_for_timeout(5000)
                        continue
                    if fields:
                        empty_waits = 0  # the wait allowance is per page
                        _doing(ctx, f"Page {step}: {len(fields)} question(s)")
                    if not fields and not adapter.submit_button(snap) and not adapter.next_button(snap):
                        raise (Blocked if adapter.name == "generic" else Failed)("No application form found on the page" + _MANUAL[adapter.name == "generic"])
                    if fields and adapter.prepare(page, ctx):  # e.g. Workday: add missing experience / education entries
                        snap = forms.snapshot(page, adapter.root)
                    if fields:
                        try:
                            _fill_step(page, adapter, snap, row, ctx, resume_pdf, qa)
                        except Failed as e:
                            if "Timeout" not in str(e):
                                raise
                            # the page was still re-rendering (Workday autofill keeps redrawing for a few seconds): once more
                            log.info("   The page is still refreshing, refilling it in 5 seconds")
                            page.wait_for_timeout(5000)
                            _fill_step(page, adapter, forms.snapshot(page, adapter.root), row, ctx, resume_pdf, qa)
                    snap = forms.snapshot(page, adapter.root)
                    if fields and (wrong := adapter.check(page, snap, ctx)):
                        adapter.prepare(page, ctx)  # one more round: add entries, fill what is still empty
                        _fill_step(page, adapter, forms.snapshot(page, adapter.root), row, ctx, resume_pdf, qa)
                        snap = forms.snapshot(page, adapter.root)
                        if (wrong := adapter.check(page, snap, ctx)):
                            raise Failed("Experience entries are incomplete, not submitted: " + "; ".join(wrong))
                    elif fields:
                        # check() may have set something itself (Lever: "Current location" picked from its
                        # suggestions after the typed text was cleared): the required-field check reads the page now
                        snap = forms.snapshot(page, adapter.root)
                    shot(f"step{step}")
                    # what each field shows as we leave the page (incl. values the site pre-filled): the review check refers to them
                    ctx.seen.extend({"label": f.get("label"), "kind": f["kind"], "nth": f.get("nth", 0), "value": audit.shown(f),
                                     "options": f.get("options") or ctx.field_options.get((f.get("label"), f.get("nth", 0))) or []}
                                    for f in snap.fields if adapter.relevant(f) and f["kind"] != "file" and f.get("label"))
                    nxt, sub = adapter.next_button(snap), adapter.submit_button(snap)
                    if nxt and not sub:
                        sig = (snap.url, tuple(f["label"] for f in snap.fields))
                        stuck = stuck + 1 if sig == last_sig else 0
                        if stuck >= 2:
                            detail = snap.errors[:3] or forms.missing_required(snap.fields)[:3]
                            raise Failed("Clicked Next but stayed on the same page: " + "; ".join(detail))
                        last_sig = sig
                        _click(page, nxt, ctx, adapter)
                        continue
                    if not sub and reloads < 2 and adapter.recover(page, forms.snapshot(page, adapter.root)):
                        reloads += 1  # Workday's "Something went wrong" page, shown right after filling (Elanco)
                        log.info("   The page showed an error, reloaded and continuing")
                        continue
                    if not sub and not nxt and relooks < 2:
                        # the page moved on while being filled (Entrust jumped to Review, still a grey placeholder):
                        # read it again, so the wait for a page that is still loading applies
                        relooks += 1
                        log.info("   No Next or Submit button yet, the page may still be loading; reading it again")
                        page.wait_for_timeout(3000)
                        continue
                    if not sub:
                        raise (Blocked if adapter.name == "generic" else Failed)("No Next or Submit button found" + _MANUAL[adapter.name == "generic"])
                    missing = forms.missing_required([f for f in snap.fields if adapter.relevant(f)])
                    if missing:
                        raise Failed("These required fields are still blank: " + "; ".join(missing[:5]))
                    if (wrong := adapter.check_before_submit(page, ctx)):
                        shot("before-submit")
                        raise Failed("Pre-submit checks failed, not submitted: " + "; ".join(wrong))
                    _check_stop(ctx)
                    _doing(ctx, "Checking every answer on the page against your setup")
                    _final_audit(page, adapter, ctx, qa, shot)
                    if ctx.mode == HAND_OVER:
                        return _hand_over(page, adapter, ctx, qa, shots, shot)
                    if ctx.mode != "submit":
                        shot("before-submit")
                        return Outcome("dry_run", "Filled, stopped before Submit (dry run, not submitted)", qa, shots, page.url)
                    return _submit(page, adapter, sub, ctx, qa, shots, shot)
                raise Failed(f"Did not reach the Submit page within {MAX_STEPS} steps")
            except PlaywrightError:
                # never reload and fill again once submit was clicked: that would be a second application
                if not ctx.submit_clicked and reloads < 2 \
                        and adapter.recover(page, forms.snapshot(page, adapter.root)):
                    reloads += 1
                    log.info("   The page showed an error, reloaded and continuing")
                    continue
                raise
    except Decided as e:
        return Outcome("not_sent", str(e), qa, shots, page.url)
    except Unfinished as e:
        shot("end")
        return Outcome("unfinished", str(e), qa, shots, page.url)
    except (Skip, Blocked, Failed, Unconfirmed) as e:
        shot("end")
        if not isinstance(e, Skip):
            went_wrong(e)
        status = {Skip: "skip", Blocked: "blocked", Failed: "failed", Unconfirmed: "unconfirmed"}[type(e)]
        return Outcome(status, str(e), qa, shots, page.url)
    except PlaywrightError as e:
        if ctx.mode != HAND_OVER and (_GONE.search(str(e)) or page.is_closed()):   # not the job's fault: it keeps its place
            ctx.failure = {"error": e}
            return Outcome("unfinished", BROWSER_GONE, qa, shots, page.url)
        shot("error")
        went_wrong(e)
        msg = f"Browser error: {str(e).splitlines()[0][:200] if str(e) else ''}"
        return Outcome("failed", msg, qa, shots, page.url)
    except Exception as e:  # LLM/API/anything else: fail this job, keep the batch going
        shot("error")
        went_wrong(e)
        msg = f"{type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}"
        if isinstance(e, Throttled):
            return Outcome("retry", f"The model is not answering, retry later: {msg}", qa, shots, page.url)  # nothing was submitted
        log.exception("Error while handling %s", row["id"])
        return Outcome("failed", msg, qa, shots, page.url)
    finally:
        if ctx.mode == HAND_OVER and not ctx.handed_over and _sent_early(page, adapter, ctx):
            ctx.submit_clicked = True  # apply_job records it as unconfirmed
        try:
            page.close()
        except PlaywrightError:
            pass  # a tab that can't be closed must not replace the outcome


def _record(db: DB, row, out: Outcome, mode: str) -> None:
    held = next((status for code, status in _HELD.items()
                 if out.status == "blocked" and out.reason.startswith(f"{code}: ")), None)
    db.add_attempt(row["id"], mode, held or out.status, out.reason, out.answers, out.screenshots, out.url)
    # "unconfirmed" counts in any mode: a dry run that may have sent something must block the job like a real one
    real = mode == "submit" and out.status not in ("retry", "unfinished", "not_sent") and not held or mode == HAND_OVER and out.status == "submitted"
    if out.status == "unconfirmed" or real:
        said = _decided_since(db, row)
        if said and out.status not in ("submitted", "unconfirmed"):
            db.commit()   # the applicant's own decision stands
            return
        if not (said == "applied" and out.status == "unconfirmed"):
            db.update(row["id"], stage=STAGE[out.status], reason=out.reason)
        pipeline.unpin(db, row["id"])  # a pin is for one real attempt
        history.append(config.APPLICATIONS_CSV, [{
            "applied_at": history.now_str(), "company": row["company"], "title": row["title"],
            "category": csv_category(row["category"] or ""), "resume": row["resume"] or "", "url": row["url"],
            "source": SOURCE_LABEL.get(row["source"], row["source"]), "status": CSV_STATUS[out.status],
            "failure_reason": "" if out.status == "submitted" else out.reason,
        }])
    if out.status == "submitted":
        db.meta(FORGET_INBOX, "yes")  # inbox.forget_after_submit deletes them when the command ends
    db.commit()


def _note_begun(db_path: Path, run: int, row) -> None:
    """This run has begun the application, and it isn't finished. On a connection of its own, like _mark_submitting."""
    try:
        notes = DB(db_path)
        try:
            notes.run_job(run, row["id"], False)
        finally:
            notes.close()
    except sqlite3.Error as e:   # only the order of a continued run depends on it
        log.warning("   Could not note that this application was begun (%s)", e)


def recover_interrupted(db: DB) -> list[tuple[object, Outcome]]:
    """Jobs whose latest attempt is still a "submitting" marker: an earlier run died between the submit click and
    _record. The click may have gone through, so each is recorded as unconfirmed (manual list, applications.csv)
    instead of staying in the queue. Call it under the apply lock: then no other run can be mid-submit."""
    out = []
    for a in db.latest_attempts(SUBMITTING):
        row = db.get(a["job_id"])
        if row is None:
            continue
        o = Outcome("unconfirmed", (LEFT_OPEN if a["mode"] == HAND_OVER else INTERRUPTED).format(at=a["at"][:16].replace("T", " ")),
                    json.loads(a["answers"] or "[]"), json.loads(a["screenshots"] or "[]"), a["final_url"] or "")
        if row["stage"] in ("applied", "skip", "done"):  # settled by hand (jobagent mark): only close the marker
            db.add_attempt(row["id"], a["mode"], o.status, o.reason, o.answers, o.screenshots, o.url)
            db.commit()
            continue
        _record(db, row, o, a["mode"])
        log.warning("   %s %s — %s: %s", LABEL[o.status], row["company"], row["title"][:50], o.reason)
        out.append((row, o))
    return out


def _awaiting_approval(db: DB) -> set[str]:
    """Jobs stopped for approval whose questions are still pending."""
    if not (held := {a["job_id"] for a in db.latest_attempts(_HELD[reasons.NEEDS_APPROVAL])}):
        return set()
    return held & {job["job_id"] for question in approvals.pending() for job in question["jobs"]}


def _not_yet_sent(rows: list) -> list:
    """Naming a job doesn't skip the history check (finding A13): what was or may have been sent is refused."""
    hist = history.load(config.APPLICATIONS_CSV)
    max_failures = config.settings()["applying"]["max_failures"]
    keep, named = [], set()
    for r in rows:
        status = hist.blocking_status(r["url"], r["company"], r["title"], max_failures)
        keys = {("url", canonical_key(r["url"])), ("name", company_title_key(r["company"], r["title"]))}
        job = " ".join(f"{r['company']} — {r['title']} (ID {r['id']})".split())
        if status in (history.SUBMITTED, history.UNCONFIRMED):
            hint = "" if status == history.SUBMITTED else \
                f"; check your inbox, and if it did not go through run `uv run jobagent mark {r['id']} apply`"
            print(f"Not applying to {job}: applications.csv says {status}{hint}")
        elif keys & named:
            print(f"Not applying to {job}: the same job was already named")
        else:
            keep.append(r)
            named |= keys
    return keep


def candidates(db: DB, ids: list[str] | None, mode: str = "submit") -> list:
    if ids:
        rows = [db.get(i) for i in ids]
        missing = [i for i, r in zip(ids, rows) if r is None]
        if missing:
            raise SystemExit(f"Job not found: {', '.join(missing)}")
        if mode != "dry_run":
            rows = _not_yet_sent(rows)
    else:
        hist = history.load(config.APPLICATIONS_CSV)
        max_failures = config.settings()["applying"]["max_failures"]
        max_age, now, pins = config.settings().get("max_age_days"), time.time(), pipeline.pinned(db)
        answers.drop_answered(db)   # a question code has learned to answer must not hold its job
        waiting = _awaiting_approval(db)
        rows = [r for r in db.rows("stage = 'eligible' AND active = 1")
                if r["id"] not in waiting and not hist.blocking_status(r["url"], r["company"], r["title"], max_failures)
                and (r["id"] in pins or not too_old(r["date_posted"], max_age, now))]
    keep = []
    for r in rows:  # the blocklist holds even for jobs named on the command line
        if (reason := blocked_company(r["company"], config.settings().get("blocked_companies"))):
            log.warning("Skipping %s — %s: %s", r["company"], r["title"], reason)
        else:
            keep.append(r)
    return keep


SCREEN_POLL_SECONDS = 30  # while older jobs are screened in the background, how often to look for newly passed ones


class _Dispatcher:
    """Hands jobs to workers. Never two jobs at the same company at once (Workday sessions, emailed codes),
    and never more in flight than submissions still needed, so a batch can't overshoot its target."""

    def __init__(self, rows: list, target: int, max_attempts: int, low_water: int):
        self.queue, self.target, self.max_attempts, self.low_water = list(rows), target, max_attempts, low_water
        self.in_flight = self.succeeded = self.attempts = 0
        self.busy: set[str] = set()
        self.retries: dict[str, int] = {}
        self.exhausted = self.stopped = False
        self.cv = threading.Condition()

    @staticmethod
    def _key(row) -> str:
        return re.sub(r"[^a-z0-9]+", "", row["company"].lower())

    def _finished(self) -> bool:
        idle = self.in_flight == 0
        return self.succeeded >= self.target or (self.attempts >= self.max_attempts and idle) or \
            (self.exhausted and not self.queue and idle)

    def take(self):
        with self.cv:
            while not self.stopped:
                if self.succeeded + self.in_flight < self.target and self.attempts < self.max_attempts:
                    for i, r in enumerate(self.queue):
                        if self._key(r) not in self.busy:
                            self.queue.pop(i)
                            self.busy.add(self._key(r))
                            self.in_flight += 1
                            self.attempts += 1
                            return r
                if self._finished():
                    self.stopped = True
                    self.cv.notify_all()
                    break
                self.cv.wait(timeout=1.0)
            return None

    def may_retry(self, row) -> bool:
        with self.cv:
            n = self.retries.get(row["id"], 0)
            if n >= 2:
                return False
            self.retries[row["id"]] = n + 1
            return True

    def stop(self) -> None:
        """Hand out nothing more; jobs already in flight finish."""
        with self.cv:
            self.stopped = True
            self.cv.notify_all()

    def done(self, row, success: bool, requeue: bool = False) -> None:
        with self.cv:
            self.busy.discard(self._key(row))
            self.in_flight -= 1
            self.succeeded += int(success)
            if requeue:  # transient failure: back of the queue, and it doesn't use up an attempt
                self.queue.append(row)
                self.attempts -= 1
            self.stopped = self.stopped or self._finished()
            self.cv.notify_all()

    def add(self, rows: list) -> None:
        with self.cv:
            self.queue.extend(rows)
            self.cv.notify_all()

    def wants_more(self) -> bool:
        with self.cv:
            return not self.stopped and not self.exhausted and len(self.queue) <= self.low_water

    def no_more(self) -> None:
        with self.cv:
            self.exhausted = True
            self.stopped = self.stopped or self._finished()
            self.cv.notify_all()


def site_problem(row) -> str | None:
    """Why this job's form may not be opened at all: its address isn't on the allowed list, or belongs to another system."""
    adapter = adapter_for(row["ats"])
    url = adapter.start_url(row)
    return None if sites.system_of(url) == adapter.name else sites.refusal(url)


class AlreadyRunning(RuntimeError):
    """Another `jobagent apply` / `daily` holds the browser profiles."""


@contextmanager
def _apply_lock():
    f = (config.DATA_DIR / "apply.lock").open("w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        raise AlreadyRunning("Another apply run is in progress (two runs can't share the browser profiles); nothing was applied to") from None
    try:
        yield
    finally:
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()


def run_apply(db: DB, mode: str, target: int | None = None, ids: list[str] | None = None,
              headless: bool | None = None, allow_accounts: bool = False, workers: int | None = None,
              llm: LLM | None = None, screening: threading.Thread | None = None, resume: bool = False) -> Results:
    """Apply until `target` jobs are submitted (or filled, in dry-run), with parallel browser workers.
    Failures are skipped and land on the manual-apply list; the queue is topped up by screening more jobs.
    `screening` is a background screen of older jobs (pipeline.BacklogScreen): while it runs, the queue is topped up
    with what it has passed so far instead of screening here.
    `resume` goes on with the last run where it stopped: applications it finished are left alone, and one it had begun but
    not finished is filled in again from a clean form, first. Without it the run starts over with the whole queue."""
    with _apply_lock():
        return _run_apply(db, mode, target, ids, headless, allow_accounts, workers, llm, screening, resume)


def unfinished_run(db: DB, mode: str):
    """The last run, when it can be continued in this mode; otherwise the program stops with the reason."""
    last = db.last_run()
    if last is None or last["state"] == "finished":
        raise SystemExit("There is no unfinished run to continue. Start a new one.")
    if last["mode"] != mode:
        kind = "a real run" if last["mode"] == "submit" else "a practice run"
        raise SystemExit(f"The unfinished run was {kind}, so it can't be continued as {'a real' if mode == 'submit' else 'a practice'} run.")
    return last


def _run_apply(db: DB, mode: str, target: int | None, ids: list[str] | None, headless: bool | None,
               allow_accounts: bool, workers: int | None, llm: LLM | None = None,
               screening: threading.Thread | None = None, resume: bool = False) -> Results:
    cfg = config.settings()["applying"]
    begun = {}   # the run to continue: job ID → finished or not
    if resume:
        last = unfinished_run(db, mode)
        begun = {j["job_id"]: j for j in db.run_jobs(last["id"])}
        target = max(0, (last["target"] if target is None else target) - sum(j["counted"] for j in begun.values()))
    if target is None:
        target = len(ids) if ids else cfg.get("batch_size", 20)
    if mode == HAND_OVER and not ids:
        raise SystemExit("Name the jobs to hand over: each one is a real application")
    if target < 0:
        raise SystemExit(f"The number of applications can't be negative ({target})")
    limit = _daily_limit(cfg) if mode == "submit" else None
    workers = max(1, min(workers or cfg.get("workers", 1), target))
    headless = cfg.get("headless", True) if headless is None else headless
    unsupported = set(cfg.get("unsupported") or [])
    held = [forms.norm(c) for c in cfg.get("hold_companies") or []]
    profile = config.profile()
    llm = llm or LLM(private=False)  # answers.py and audit.py keep private facts out of every prompt
    mailbox = Mailbox.from_env(profile["contact"]["email"])
    credentials = read_credentials(config.ROOT / "credentials.txt")
    shots_dir = config.DATA_DIR / "screenshots" / datetime.now().strftime("%Y-%m-%d")
    shots_dir.mkdir(parents=True, exist_ok=True)

    results = Results(recover_interrupted(db))
    seen: set[str] = {r["id"] for r, _ in results}  # not even when named on the command line: check the inbox first
    budget = None
    if limit is not None:  # after the recovery, so that a click it just recorded counts
        left = max(0, limit - history.clicks_on(config.APPLICATIONS_CSV, date.today()))
        budget = _ClickBudget(left)
        if not left:
            log.warning("Today's limit of %d Submit click(s) is used up: nothing is applied to", limit)
    if target == 0 or (budget is not None and budget.spent()):
        if resume and target == 0:
            db.set_run(last["id"], "finished")
        return results
    if control.stop_requested():
        results.ended, results.why = "stopped", "You stopped it before it opened a form"
        return results
    run = None   # only runs through the queue are kept track of; a job named by hand is over when it is over
    if not ids and mode != HAND_OVER:
        run = last["id"] if resume else db.start_run(mode, target)
        db.set_run(run, "running")
        log.info("Continuing the last run: %d finished, %d to finish", sum(j["finished"] for j in begun.values()),
                 sum(not j["finished"] for j in begun.values())) if resume else None
    seen |= {i for i, j in begun.items() if j["finished"]}
    if not ids:
        try:
            pipeline.score_fit(db, llm)  # the queue is ordered by fit, so rate jobs screened before scores existed
        except Exception as e:  # unrated jobs just go after rated ones
            log.warning("Scoring the fit failed: %s", e)

    def intake(rows: list) -> list:
        """Unsupported systems go straight to the manual list; the rest are returned for the workers."""
        keep = []
        for r in rows:
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            if (why := site_problem(r)):  # also for a job named on the command line
                out = Outcome("blocked", why)
                _record(db, r, out, mode)
                results.append((r, out))
            elif r["ats"] in unsupported and not ids:
                out = Outcome("blocked", f"{r['ats']} needs an account, an emailed code, or doesn't allow automated access; apply by hand")
                _record(db, r, out, mode)
                results.append((r, out))
            elif not ids and any(forms.norm(r["company"]).startswith(h) for h in held):
                out = Outcome("blocked", "You already applied to this company outside the agent (hold_companies in settings.yaml); "
                                         "not applied to automatically, to avoid a duplicate. Decide after checking")
                _record(db, r, out, mode)
                results.append((r, out))
            else:
                keep.append(r)
        return sorted(pipeline.queue_order(db, keep), key=lambda r: r["id"] not in begun)   # begun and not finished: first

    if not ids and getattr(llm, "sort_model", ""):
        answers.drop_answered(db, llm)   # questions the classifier can tell the meaning of must not hold their jobs either
    dispatcher = _Dispatcher(intake(candidates(db, ids, mode)), target, cfg.get("max_attempts_per_batch", target * 4), workers)
    if ids:
        dispatcher.no_more()
    out_q: queue.Queue = queue.Queue()
    crashes: list[str] = []                               # one entry per worker that gave up
    waiting: dict[str, tuple[object, Outcome]] = {}       # put back in the queue: reported if nobody gets to them again

    def worker(i: int) -> None:
        ctx = ApplyContext(llm=llm, profile=profile, mode=mode, mailbox=mailbox, credentials=credentials,
                           create_accounts=may_create_accounts(config.ROOT / "credentials.txt"),
                           shots_dir=shots_dir, headed=not headless, db_path=db.path, budget=budget,
                           accounts_in_dry_run=allow_accounts or bool(cfg.get("accounts_in_dry_run", False)))
        profile_dir = config.DATA_DIR / ("browser-profile" if i == 0 else f"browser-profile-{i}")

        def settle_job(row, out: Outcome) -> None:
            stopping = control.stop_requested()
            if stopping and out.status == "retry":
                out = Outcome("unfinished", STOPPED, out.answers, out.screenshots, out.url)
            if stopping or ctx.sent_unexpectedly or (budget is not None and budget.spent()):
                dispatcher.stop()  # before done(), which would let a waiting worker take another job
            requeue = out.status in ("retry", "unfinished") and not stopping and dispatcher.may_retry(row)
            dispatcher.done(row, out.status in _COUNTED, requeue=requeue)
            out_q.put((row, out, requeue))

        why = ""
        for life in range(1, BROWSER_LIVES + 1):
            row = None
            try:
                with BrowserSession(profile_dir, headless=headless, sends=mode in ("submit", HAND_OVER),
                                    workday=ctx.accounts_in_dry_run) as session:
                    while (row := None if control.stop_requested() else dispatcher.take()) is not None:
                        log.info("→ [w%d] %s — %s (%s, %s resume)", i + 1, row["company"], row["title"], row["ats"], row["resume"])
                        if run is not None:
                            _note_begun(db.path, run, row)
                        out = apply_job(session, row, ctx)
                        settle_job(row, out)
                        row = None
                        if out.status in ("unfinished", "unconfirmed") and not session.alive():
                            why = why or BROWSER_GONE
                            break
                    else:
                        return
            except Exception as e:
                log.exception("worker %d crashed", i + 1)
                why = f"{type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}"
                if row is not None:  # never left "in flight": the other workers would wait for it forever
                    problems.save(row, mode, "unconfirmed" if ctx.submit_clicked else "unfinished", why, profile, doing=ctx.doing, trail=ctx.trail, error=e)
                    settle_job(row, Outcome("unconfirmed", AFTER_CLICK.format(error=why)) if ctx.submit_clicked else Outcome(
                        "unfinished", f"The program stopped working on this application before it was finished; nothing was sent ({why})"))
            if dispatcher.stopped:
                return
            log.warning("   The browser stopped working%s", f"; opening a new one ({life + 1} of {BROWSER_LIVES})" if life < BROWSER_LIVES else "")
        crashes.append(why)

    threads = [threading.Thread(target=worker, args=(i,), name=f"apply-{i + 1}", daemon=True) for i in range(workers)]
    for t in threads:
        t.start()

    def drain(block: bool) -> bool:
        try:
            row, out, requeued = out_q.get(timeout=2 if block else 0)
        except queue.Empty:
            return False
        if out.status == "retry" and not requeued:
            out = Outcome("failed", out.reason, out.answers, out.screenshots, out.url)  # retried enough
        _record(db, row, out, mode)
        log.info("   %s %s — %s: %s", LABEL[out.status], row["company"], row["title"][:50], out.reason)
        if run is not None:
            db.run_job(run, row["id"], not requeued and out.status not in ("retry", "unfinished") and out.reason.split(":")[0] not in _HELD,
                       out.status in _COUNTED)
        waiting.pop(row["id"], None)
        if requeued:
            waiting[row["id"]] = (row, out)
        else:
            results.append((row, out))
        return True

    refills, polled = 0, 0.0
    while any(t.is_alive() for t in threads):
        if control.stop_requested():
            dispatcher.stop()
        if drain(block=True):
            continue
        if dispatcher.wants_more():
            if screening is not None and screening.is_alive():
                if time.monotonic() - polled >= SCREEN_POLL_SECONDS:  # take what the background screen has passed
                    polled = time.monotonic()
                    if more := intake(candidates(db, None, mode)):
                        log.info("Background screening passed %d more job(s), added to the queue", len(more))
                        dispatcher.add(more)
            elif refills < cfg.get("max_refills", 6):
                refills += 1
                log.info("The queue is almost empty, screening another batch of jobs...")
                pipeline.screen_pending(db, llm=llm)
                more = intake(candidates(db, None, mode))
                dispatcher.add(more) if more else dispatcher.no_more()
            else:
                dispatcher.no_more()
    while drain(block=False):
        pass
    results += waiting.values()
    if control.stop_requested():
        results.ended, results.why = "stopped", "You stopped it"
    elif (lost := [o.reason for _, o in results if o.status == "unfinished"]) or len(crashes) == len(threads):
        results.ended, results.why = "crashed", crashes[0] if crashes else lost[0]
    if run is not None:
        db.set_run(run, results.ended)
    if llm.usage:
        log.info("LLM calls: %s", ", ".join(f"{m} x{n}" for m, n in llm.usage.most_common()))
    return results


def write_review(results: list, mode: str) -> Path:
    """Append this run to reviews/YYYY-MM-DD.md: summary table plus every answer given, with screenshots."""
    day = datetime.now().strftime("%Y-%m-%d")
    out_dir = config.ROOT / "reviews"
    out_dir.mkdir(exist_ok=True)
    path = out_dir / f"{day}.md"
    rel = lambda p: os.path.relpath(p, out_dir)  # noqa: E731
    mode_label = {"submit": "Real submissions", HAND_OVER: "Filled for you to send"}.get(mode, "Dry run (nothing submitted)")

    lines = [f"## {datetime.now():%H:%M} · {mode_label} · {len(results)} job(s)", "",
             "| # | Result | Company | Job | System | Details |", "|---|---|---|---|---|---|"]
    for i, (row, o) in enumerate(results, 1):
        lines.append(f"| {i} | {LABEL[o.status]} | {md(row['company'])} | {md_link(row['title'], row['url'])} "
                     f"| {md(row['ats'])} | {md(o.reason)} |")
    for i, (row, o) in enumerate(results, 1):
        if not o.answers and not o.screenshots:
            continue
        jid = str(row["id"]).replace("`", "")
        lines += ["", f"### {i}. {md(row['company'])} — {md(row['title'])}", "",
                  f"{LABEL[o.status]} · {md(o.reason)} · resume {md(row['resume'])} · ID `{jid}`", ""]
        if o.screenshots:
            lines.append("Screenshots: " + " · ".join(f"[{Path(p).stem.split('-', 1)[-1]}]({rel(p)})" for p in o.screenshots))
            lines.append("")
        if o.answers:
            lines += ["| Question | Answer | Basis | Problem |", "|---|---|---|---|"]
            lines += [f"| {md(a['label'][:90])} | {md(a['value'][:120])} | {md(a['basis'])} | {md(a.get('error'))} |"
                      for a in o.answers]
    header = "" if path.exists() else f"# Application record {day}\n\n"
    sep = "\n---\n\n" if path.exists() else ""
    with path.open("a", encoding="utf-8") as f:
        f.write(header + sep + "\n".join(lines) + "\n")
    return path
