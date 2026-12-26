"""The runner's promises about a real application: never twice, never more than the daily limit, never in a dry run.
Every job, page and adapter here is made up; nothing opens a browser."""
import csv
import hashlib
import queue
import re
import time
from collections import Counter
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from jobagent import approvals, config, history, pipeline, reasons, resume, sites
from jobagent.apply import answers, browser, forms, runner
from jobagent.apply.adapters import Blocked, Failed, Skip
from jobagent.db import DB
from jobagent.llm import Throttled
from jobagent.models import Posting
from jobagent.rules import job_id

SUBMIT = {"id": "send", "text": "Submit application"}
NEXT = {"id": "next", "text": "Next"}


class World:
    """One fake site and the adapter for it: `pages` Next pages, then a page with a Submit button."""
    name, root = "generic", None

    def __init__(self):
        self.clicks: list[str] = []
        self.opened = 0
        self.pages = 0
        self.after_submit = "confirm"      # what the page does once Submit is clicked
        self.confirm_after_next = False
        self.captcha = False
        self.errors: list[str] = []
        self.code = False
        self.done = False
        self.clock = 1000.0
        self.during_fill = lambda: None
        self.next, self.send = dict(NEXT), dict(SUBMIT)

    # the adapter
    def start_url(self, row):
        return row["url"]

    def open(self, page, row, ctx, snapshot):
        self.opened += 1
        self.done, self.captcha, self.errors, self.code, self.seen_pages = False, False, [], False, 0

    def recover(self, page, snap):
        return False

    def relevant(self, f):
        return True

    def already_applied(self, snap):
        return None

    def is_closed(self, snap):
        return False

    def handle_auth(self, page, snap, ctx):
        return False

    def prepare(self, page, ctx):
        return False

    def check(self, page, snap, ctx):
        return []

    def check_before_submit(self, page, ctx):
        self.during_fill()
        return []

    def next_button(self, snap):
        return self.next if self.seen_pages < self.pages else None

    def back_button(self, snap):
        return None

    def submit_button(self, snap):
        return None if self.seen_pages < self.pages else self.send

    def is_success(self, snap, before=None):
        return "received" in snap.text and (before is None or "received" not in before.text)

    def email_code_needed(self, page, snap, before):
        return self.code

    def email_code(self, ctx, since):
        return None

    # the page
    def snapshot(self, page, root):
        return SimpleNamespace(fields=[], captcha=self.captcha, errors=self.errors, frames=[], url=page.url,
                               text="received" if self.done else f"page {getattr(self, 'seen_pages', 0)}", buttons=[])

    def click(self, page, btn):
        self.clicks.append(btn["id"])
        if btn["id"] == "next":
            self.seen_pages += 1
            self.done = self.confirm_after_next
            return
        what = self.after_submit
        if isinstance(what, BaseException):
            raise what
        self.done = what == "confirm"
        self.captcha = what == "captcha"
        self.code = what == "code"
        self.errors = ["Something is required"] if what == "errors" else []

    def wait(self, ms):
        self.clock += ms / 1000


class Page:
    url = "https://jobs.example/apply"

    def __init__(self, world):
        self.world = world

    def evaluate(self, js):
        return self.url

    def bring_to_front(self):
        pass

    def screenshot(self, path, full_page):
        pass

    def wait_for_timeout(self, ms):
        self.world.wait(ms)

    def close(self):
        pass


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "APPLICATIONS_CSV", tmp_path / "applications.csv")
    real = sites.system_of
    monkeypatch.setattr(sites, "system_of", lambda url: "generic" if url.startswith("https://jobs.example/") else real(url))
    return tmp_path


@pytest.fixture
def pdf(home, monkeypatch):
    path = home / "cv.pdf"
    path.write_bytes(b"%PDF-1.4 fictional")
    parsed = {"source_sha1": hashlib.sha1(path.read_bytes()).hexdigest()}
    monkeypatch.setattr(resume, "of", lambda row: "SWE")
    monkeypatch.setattr(resume, "source", lambda key: path)
    monkeypatch.setattr(resume, "structured", lambda key: parsed)
    return path


class QuickQueue(queue.Queue):
    """The run's result queue without its two-second wait, so a test run ends at once."""

    def get(self, block=True, timeout=None):
        return super().get(block, timeout and 0.02)


@pytest.fixture
def world(home, pdf, monkeypatch):
    w = World()
    monkeypatch.setattr(runner, "adapter_for", lambda ats: w)
    monkeypatch.setattr(forms, "snapshot", w.snapshot)
    monkeypatch.setattr(runner, "click_button", w.click)
    monkeypatch.setattr(runner, "settle", lambda page, ms=0: None)
    monkeypatch.setattr(runner, "_final_audit", lambda *a: None)
    monkeypatch.setattr(runner, "time", SimpleNamespace(time=lambda: w.clock, monotonic=time.monotonic))
    monkeypatch.setattr(runner, "queue", SimpleNamespace(Queue=QuickQueue, Empty=queue.Empty))
    monkeypatch.setattr(runner, "BrowserSession", lambda *a, **k: nullcontext(SimpleNamespace(new_page=lambda: Page(w))))
    monkeypatch.setattr(runner, "read_credentials", lambda path: None)
    monkeypatch.setattr(runner.Mailbox, "from_env", staticmethod(lambda email: None))
    monkeypatch.setattr(pipeline, "score_fit", lambda db, llm=None: 0)
    monkeypatch.setattr(pipeline, "screen_pending", lambda db, *a, **k: pipeline.ScreenStats())
    return w


def _db(home, *companies):
    db = DB(home / "jobs.db")
    for name in companies:
        _add(db, name, f"https://jobs.example/{name}")
    return db


def _add(db, company, url):
    db.upsert(Posting("Simplify", company, "SWE Intern", url, ["Ann Arbor, MI"], "Software", int(time.time())))
    db.update(job_id(url), stage="eligible")
    db.commit()
    return job_id(url)


def _id(name):
    return job_id(f"https://jobs.example/{name}")


def _run(db, mode="submit", target=None, ids=None, workers=1, headless=True):
    return runner._run_apply(db, mode, target, ids, headless, False, workers, SimpleNamespace(usage=Counter()), None)


def _rows(home):
    if not (home / "applications.csv").exists():
        return []
    with (home / "applications.csv").open(encoding="utf-8-sig", newline="") as f:
        return [(r["company"], r["status"]) for r in csv.DictReader(f)]


def _limit(monkeypatch, **applying):
    cfg = {**config.settings(), "applying": {**config.settings()["applying"], **applying}}
    monkeypatch.setattr(config, "settings", lambda: cfg)


@pytest.mark.parametrize("after, headless", [
    ("captcha", True), ("captcha", False), ("code", True), ("errors", True), ("nothing", True),
    (Blocked("blocked"), True), (Failed("failed"), True), (Skip("skip"), True),
    (Throttled("busy"), True), (RuntimeError("boom"), True),
])
def test_after_the_click_only_unconfirmed_and_never_again(home, world, after, headless):
    db = _db(home, "Acme")
    world.after_submit = after
    [(_, out)] = _run(db, headless=headless)
    assert out.status == "unconfirmed" and out.reason.startswith("AFTER_CLICK: "), out.reason
    assert _rows(home) == [("Acme", "unconfirmed")] and world.clicks == ["send"]
    db.update(_id("Acme"), stage="eligible")  # even if the queue lost track of it, the history holds it back
    db.commit()
    assert _run(db) == [] and _run(db, ids=[_id("Acme")]) == [] and world.clicks == ["send"]


def test_the_page_before_the_click_is_no_confirmation(home, world, monkeypatch):
    db = _db(home, "Acme")
    world.done, world.after_submit = True, "confirm"
    monkeypatch.setattr(world, "open", lambda *a: setattr(world, "seen_pages", 0))  # "received" is there beforehand
    [(_, out)] = _run(db)
    assert out.status == "unconfirmed"


def test_target_zero_means_zero_and_negative_is_refused(home, world):
    db = _db(home, "Acme")
    assert _run(db, target=0) == [] and world.opened == 0
    with pytest.raises(SystemExit, match="negative"):
        _run(db, target=-1)


@pytest.mark.parametrize("bad", [-1, "5", True, 1.5])
def test_a_bad_daily_limit_stops_the_program(home, world, monkeypatch, bad):
    _limit(monkeypatch, max_per_day=bad)
    with pytest.raises(SystemExit, match="max_per_day"):
        _run(_db(home, "Acme"))
    assert world.opened == 0


def test_there_is_no_daily_limit_unless_one_is_set(home, world, monkeypatch):
    assert runner._daily_limit({}) is None and runner._daily_limit({"max_per_day": None}) is None
    _limit(monkeypatch, max_per_day=None)
    db = _db(home, *(f"Company {n}" for n in range(12)))
    assert len(_run(db, target=12)) == 12 and len(world.clicks) == 12


def test_a_daily_limit_of_zero_submits_nothing(home, world, monkeypatch):
    _limit(monkeypatch, max_per_day=0)
    assert _run(_db(home, "Acme")) == [] and world.opened == 0


@pytest.mark.parametrize("after", ["confirm", "nothing"])  # an unconfirmed click counts like a submission
def test_the_daily_limit_holds_across_runs(home, world, monkeypatch, after):
    _limit(monkeypatch, max_per_day=2)
    db = _db(home, "A", "B", "C")
    world.after_submit = after
    assert len(_run(db, target=1)) == 1
    assert len(_run(db)) == 1  # one click left, and the run stops instead of filling the third job
    assert _run(db) == [] and world.clicks == ["send", "send"] and world.opened == 2


def test_parallel_workers_cannot_pass_the_limit(home, world, monkeypatch):
    _limit(monkeypatch, max_per_day=1)
    db = _db(home, "A", "B", "C")
    meet = __import__("threading").Barrier(2)

    def both_ready():
        meet.wait(timeout=10)
    world.during_fill = both_ready
    monkeypatch.setattr(world, "open", lambda *a: setattr(world, "seen_pages", 0))
    results = _run(db, workers=2, target=3)
    assert world.clicks == ["send"]
    held = [(r, o) for r, o in results if o.reason.startswith("DAILY_LIMIT: ")]
    assert len(held) == 1 and len(_rows(home)) == 1
    assert db.get(held[0][0]["id"])["stage"] == "eligible"  # still queued for another day


def test_unconfirmed_counts_toward_the_target(home, world):
    db = _db(home, "A", "B")
    world.after_submit = "nothing"
    assert [o.status for _, o in _run(db, target=1)] == ["unconfirmed"] and world.clicks == ["send"]


def test_naming_a_sent_job_is_refused_except_in_a_dry_run(home, world, capsys):
    db = _db(home, "Acme")
    assert [o.status for _, o in _run(db)] == ["submitted"]
    world.clicks.clear()
    again = _add(db, "Acme", "https://jobs.example/other-link")  # same company and title
    assert _run(db, ids=[_id("Acme")]) == [] and _run(db, ids=[again]) == [] and world.clicks == []
    assert "applications.csv says submitted" in capsys.readouterr().out
    assert [o.status for _, o in _run(db, "dry_run", ids=[_id("Acme")])] == ["dry_run"] and world.clicks == []


@pytest.mark.parametrize("decision", ["apply", "next"])
def test_queuing_again_by_hand_clears_unconfirmed_but_not_submitted(home, world, decision):
    db = _db(home, "Acme")
    world.after_submit = "nothing"
    _run(db)
    pipeline.mark(db, _id("Acme"), decision, None)
    assert ("Acme", history.REQUEUED) in _rows(home)
    world.after_submit = "confirm"
    assert [o.status for _, o in _run(db)] == ["submitted"]
    pipeline.mark(db, _id("Acme"), decision, None)
    assert _run(db) == []


@pytest.mark.parametrize("mode", ["dry_run", "submit"])
def test_a_captcha_hands_the_job_over_before_anything_is_filled_or_clicked(home, world, mode, monkeypatch):
    db, opened = _db(home, "Acme"), world.open
    filled = []
    monkeypatch.setattr(runner, "_fill_step", lambda *a: filled.append(1))
    world.pages = 1

    def open_on_a_challenge(*a):
        opened(*a)
        world.captcha = True
    world.open = open_on_a_challenge
    [(_, out)] = _run(db, mode)
    assert out.status == "blocked" and "CAPTCHA" in out.reason and world.clicks == [] and not filled


def test_a_page_that_moves_to_another_site_stops_the_job(home, world, monkeypatch):
    db = _db(home, "Acme")
    world.pages = 1
    monkeypatch.setattr(Page, "url", property(
        lambda self: "https://evil.example/apply" if self.world.clicks else "https://jobs.example/apply"))
    [(_, out)] = _run(db, "dry_run")
    assert out.status == "blocked" and "evil.example" in out.reason and world.clicks == ["next"]


def test_a_dry_run_clicks_next_but_never_submit(home, world):
    db = _db(home, "Acme")
    world.pages = 2
    assert [o.status for _, o in _run(db, "dry_run")] == ["dry_run"]
    assert world.clicks == ["next", "next"]


@pytest.mark.parametrize("button", [{"id": "next", "text": "Submit and continue"}, {"id": "next", "text": "Apply"},
                                    {"id": "next", "text": "Send"}, {"id": "next", "text": "Finish"}])
def test_a_dry_run_refuses_a_next_button_that_reads_like_sending(home, world, button):
    db = _db(home, "Acme")
    world.pages, world.next = 1, button
    [(_, out)] = _run(db, "dry_run")
    assert out.status == "failed" and "refused to click" in out.reason and world.clicks == []


def test_a_dry_run_refuses_the_submit_button_and_unknown_buttons(home, world):
    ctx = SimpleNamespace(mode="dry_run", nav_before=None)
    world.pages, world.seen_pages, world.next = 1, 0, dict(SUBMIT)
    world.send = dict(SUBMIT)
    world.submit_button = lambda snap: world.send
    for btn in (world.send, {"id": "other", "text": "Onwards"}):
        with pytest.raises(Failed, match="refused to click"):
            runner._click(Page(world), btn, ctx, world)
    assert world.clicks == []


def test_a_confirmation_after_next_in_a_dry_run_stops_everything(home, world, caplog):
    db = _db(home, "A", "B")
    world.pages, world.confirm_after_next = 1, True
    results = _run(db, "dry_run", target=5)
    assert [o.status for _, o in results] == ["unconfirmed"] and world.opened == 1
    assert results[0][1].reason.startswith("AFTER_CLICK: ") and "may have been SENT" in caplog.text
    row = results[0][0]
    assert db.get(row["id"])["stage"] == "manual" and _rows(home) == [(row["company"], "unconfirmed")]


def _plan(monkeypatch, world, **parts):
    plan = SimpleNamespace(**{"items": [], "unknown": [], "ask": [], "open_ended": [], "essays": [], "conflicts": [],
                              "cover_letter_required": False, **parts})
    field = {"id": "q", "kind": "text", "label": "Why us?", "required": True, "value": ""}
    snapshot = world.snapshot
    monkeypatch.setattr(forms, "snapshot", lambda page, root: SimpleNamespace(
        **{**vars(snapshot(page, root)), "fields": [field]}))
    monkeypatch.setattr(forms, "load_dropdown_options", lambda page, todo, wanted=None: None)
    monkeypatch.setattr(forms, "missing_required", lambda fields: [])
    monkeypatch.setattr(forms, "is_empty", lambda f: True)
    monkeypatch.setattr(answers, "plan", lambda *a: plan)


def test_a_job_waiting_for_approval_stays_queued_and_comes_back(home, world, monkeypatch):
    db = _db(home, "Acme")
    _plan(monkeypatch, world, ask=[f"Question {i}" for i in range(6)])
    waiting = [{"id": "q0", "label": "Question 0", "kind": "text", "options": [], "jobs": [{"job_id": _id("Acme"), "title": "SWE Intern"}]}]
    monkeypatch.setattr(approvals, "pending", lambda: waiting)
    [(_, out)] = _run(db, target=5)  # once: not retried within the run
    assert out.status == "blocked" and out.reason.startswith(f"{reasons.NEEDS_APPROVAL}: 6 new question(s)")
    assert "jobagent review" in out.reason and "Question 3" in out.reason and "Question 4" not in out.reason
    assert db.get(_id("Acme"))["stage"] == "eligible" and _rows(home) == [] and world.clicks == []
    assert db.latest_attempts("needs_approval") and runner.candidates(db, None) == []
    waiting.clear()  # approved
    assert [r["company"] for r in runner.candidates(db, None)] == ["Acme"]


@pytest.mark.parametrize("parts, status, code", [
    ({"conflicts": ["c"], "open_ended": ["o"], "ask": ["a"]}, "blocked", "Stopped: a work-authorization"),
    ({"open_ended": ["o"], "ask": ["a"]}, "skip", reasons.ESSAY_NO_AI),
    ({"essays": ["Why us?"]}, "skip", f"{reasons.ESSAY}: kept for you"),
    ({"unknown": ["u"], "ask": ["a"]}, "blocked", reasons.UNANSWERED),  # not only approval: apply by hand
])
def test_order_of_the_stops(home, world, monkeypatch, parts, status, code):
    db = _db(home, "Acme")
    _plan(monkeypatch, world, **parts)
    [(_, out)] = _run(db)
    assert out.status == status and out.reason.startswith(code) and world.clicks == []


def test_an_unparsed_resume_stops_before_the_page_is_opened(home, world, monkeypatch):
    monkeypatch.setattr(resume, "structured", lambda key: None)
    for mode in ("dry_run", "submit"):
        [(_, out)] = _run(_db(home, "Acme"), mode, ids=[_id("Acme")])
        assert out.status == "blocked" and "resume parse" in out.reason
    assert world.opened == 0


def test_a_resume_swapped_during_the_job_is_not_submitted(home, world, pdf):
    db = _db(home, "Acme")
    world.during_fill = lambda: pdf.write_bytes(b"%PDF-1.4 someone else's")
    [(_, out)] = _run(db)
    assert out.status == "blocked" and "resume file changed" in out.reason and world.clicks == []


def test_the_review_escapes_what_pages_say(home):
    row = {"company": "Evil [x](http://bad.example)", "title": "a|b", "url": "javascript:alert(1)", "ats": "lever",
           "resume": "SWE", "id": "1"}
    out = runner.Outcome("blocked", "<img src=x>", [{"label": "[l](http://bad.example)", "value": "v|w",
                                                     "basis": "profile", "error": None}])
    text = runner.write_review([(row, out)], "dry_run").read_text(encoding="utf-8")
    assert not re.search(r"(?<!\\)\]\((http|javascript)|(?<!\\)<img|(?<!\\)\|w", text)


def test_the_browser_takes_no_downloads_and_keeps_default_launch_options(tmp_path, monkeypatch):
    seen = {}
    chromium = SimpleNamespace(launch_persistent_context=lambda **opts: seen.update(opts) or SimpleNamespace(
        set_default_timeout=lambda ms: None, close=lambda: None, route=lambda *a: None, route_web_socket=lambda *a: None))
    monkeypatch.setattr(browser, "sync_playwright", lambda: SimpleNamespace(
        start=lambda: SimpleNamespace(chromium=chromium, stop=lambda: None)))
    with browser.BrowserSession(tmp_path / "profile"):
        pass
    assert seen["accept_downloads"] is False and seen["permissions"] == []
    assert not {"user_agent", "args", "ignore_default_args", "extra_http_headers"} & set(seen)


@pytest.mark.parametrize("solved_after, then, status", [(400, "confirm", "submitted"), (400, "nothing", "unconfirmed"), (None, "nothing", "unconfirmed")])
def test_a_captcha_in_a_visible_window_calls_the_applicant_and_waits(home, world, monkeypatch, solved_after, then, status):
    db, told, start = _db(home, "Acme"), [], world.clock
    monkeypatch.setattr(runner, "_notify", lambda title, text: told.append((title, text)))
    world.after_submit, wait = "captcha", world.wait

    def later(ms):
        wait(ms)
        if world.captcha and solved_after and world.clock - start > solved_after:   # the applicant solves it, well after two minutes
            world.captcha, world.done = False, then == "confirm"
    monkeypatch.setattr(world, "wait", later)
    [(_, out)] = _run(db, headless=False)
    assert out.status == status and world.clicks == ["send"]
    assert len(told) == 1 and "CAPTCHA" in told[0][0] and "Acme" in told[0][1]
    if status == "unconfirmed":
        assert ("CAPTCHA was not completed" in out.reason) is (solved_after is None)


def test_a_hidden_window_never_waits_for_a_captcha(home, world, monkeypatch):
    told = []
    monkeypatch.setattr(runner, "_notify", lambda *a: told.append(a))
    world.after_submit = "captcha"
    [(_, out)] = _run(_db(home, "Acme"), headless=True)
    assert out.status == "unconfirmed" and told == [] and "CAPTCHA appeared" in out.reason
