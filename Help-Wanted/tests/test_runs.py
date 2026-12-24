"""Runs that are stopped, crash or are overtaken by the applicant's own decision; continuing them; and the problem reports.
Made-up jobs, the fictional applicant, and a fake browser that can die."""
import json
import os
import threading
from collections import Counter
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from playwright.sync_api import Error as PlaywrightError
from test_modes import calls, real_daily  # noqa: F401  (fixtures)
from test_runner_safety import Page, _db, _id, _plan, _rows, home, pdf, world  # noqa: F401  (fixtures)

from jobagent import approvals, cli, config, control, daily, history, pipeline, problems
from jobagent.apply import browser, runner
from jobagent.apply.adapters import Blocked, Failed, Skip
from jobagent.db import DB

GONE = "Target page, context or browser has been closed"


@pytest.fixture
def browsers(world, monkeypatch):
    """A new fake browser for every BrowserSession; die() kills the one of the calling worker. world.names: forms opened."""
    b = SimpleNamespace(opened=0, broken=False, mine=threading.local())

    class Session:
        def __init__(self, *a, **k):
            self.live = True

        def __enter__(self):
            if b.broken:
                raise PlaywrightError("Executable doesn't exist")
            b.opened += 1
            b.mine.session = self
            return self

        def __exit__(self, *exc):
            return False

        def alive(self):
            return self.live

        def new_page(self):
            if not self.live:
                raise PlaywrightError(GONE)
            return Page(world)

    def die():
        b.mine.session.live = False
        raise PlaywrightError(GONE)
    b.die = die
    world.names, opened = [], world.open

    def open_and_note(page, row, ctx, snapshot):
        world.names.append(row["company"])
        opened(page, row, ctx, snapshot)
    world.open = open_and_note
    monkeypatch.setattr(runner, "BrowserSession", Session)
    return b


def _go(db, mode="submit", target=None, ids=None, workers=1, resume=False):
    return runner.run_apply(db, mode, target, ids, True, False, workers, SimpleNamespace(usage=Counter()), None,
                            **({"resume": True} if resume else {}))


def _mark(home, name, decision):
    """What the front end does, on its own connection."""
    other = DB(home / "jobs.db")
    try:
        pipeline.mark(other, _id(name), decision, None)
    finally:
        other.close()


def _stage(db, name):
    return db.get(_id(name))["stage"]


def _reports():
    return problems.listing()


def _statuses(results):
    return {r["company"]: o.status for r, o in results}


# 1. the applicant decides by hand while a run is going

DECISIONS = {"skip": ("skip", history.SKIPPED), "applied": ("applied", history.SUBMITTED)}


@pytest.mark.parametrize("decision", DECISIONS)
def test_a_job_decided_after_the_queue_was_read_is_never_opened(home, world, browsers, decision):
    db = _db(home, "Acme", "Globex")
    stage, csv_status = DECISIONS[decision]
    other = []

    def decide():
        if not other:
            other.append(({"Acme", "Globex"} - set(world.names)).pop())
            _mark(home, other[0], decision)
    world.during_fill = decide
    results = _go(db)
    assert world.opened == 1 and world.clicks == ["send"] and _statuses(results)[other[0]] == "not_sent"
    assert _stage(db, other[0]) == stage and [s for c, s in _rows(home) if c == other[0]] == [csv_status]
    assert _reports() == []


@pytest.mark.parametrize("ending", [None, Failed("x"), Blocked("x"), Skip("x")], ids=["at-submit", "failed", "blocked", "skip"])
@pytest.mark.parametrize("decision", DECISIONS)
def test_a_decision_made_while_the_form_is_filled_stands(home, world, browsers, decision, ending):
    db = _db(home, "Acme")
    stage, csv_status = DECISIONS[decision]

    def decide():
        _mark(home, "Acme", decision)
        if ending:
            raise ending
    world.during_fill = decide
    [(_, out)] = _go(db)
    assert world.clicks == [] and out.status == (ending and {Failed: "failed", Blocked: "blocked", Skip: "skip"}[type(ending)] or "not_sent")
    assert _stage(db, "Acme") == stage and _rows(home) == [("Acme", csv_status)]


@pytest.mark.parametrize("decision", DECISIONS)
def test_it_is_too_late_to_decide_while_submit_is_being_clicked(home, world, browsers, monkeypatch, decision):
    db, refused = _db(home, "Acme"), []

    def click(page, btn):
        try:
            _mark(home, "Acme", decision)
        except SystemExit as e:
            refused.append(str(e))
        world.click(page, btn)
    monkeypatch.setattr(runner, "click_button", click)
    [(_, out)] = _go(db)
    assert len(refused) == 1 and "being sent right now" in refused[0]
    assert out.status == "submitted" and _stage(db, "Acme") == "applied" and _rows(home) == [("Acme", history.SUBMITTED)]


def test_a_marker_left_by_a_dead_run_does_not_block_a_decision(home):
    db = _db(home, "Acme")
    assert not pipeline.apply_running()
    runner._mark_submitting(home / "jobs.db", db.get(_id("Acme")), [], [], "", "submit")
    pipeline.mark(db, _id("Acme"), "skip", None)
    assert _stage(db, "Acme") == "skip"


@pytest.mark.parametrize("status", ["unconfirmed", "failed"])
def test_a_later_result_does_not_overwrite_i_applied_myself(home, status):
    db = _db(home, "Acme")
    row = db.get(_id("Acme"))   # read before the decision, as a run does
    pipeline.mark(db, row["id"], "applied", None)
    runner._record(db, row, runner.Outcome(status, "made up"), "submit")
    assert _stage(db, "Acme") == "applied"


# 2. a browser that dies

def test_a_dead_browser_is_replaced_and_the_job_tried_again(home, world, browsers):
    db, died = _db(home, "Acme"), []
    world.during_fill = lambda: None if died else (died.append(1), browsers.die())
    results = _go(db)
    assert _statuses(results) == {"Acme": "submitted"} and results.ended == "finished"
    assert browsers.opened == 2 and world.opened == 2 and world.clicks == ["send"]


@pytest.mark.parametrize("mode", ["dry_run", "submit"])
def test_a_browser_that_keeps_dying_ends_the_run_and_keeps_the_job(home, world, browsers, mode):
    db = _db(home, "Acme")
    world.during_fill = browsers.die
    results = _go(db, mode)
    assert results.ended == "crashed" and results.why == runner.BROWSER_GONE and _statuses(results) == {"Acme": "unfinished"}
    assert browsers.opened == runner.BROWSER_LIVES and world.clicks == [] and _rows(home) == []
    assert _stage(db, "Acme") == "eligible" and [r["company"] for r in runner.candidates(db, None, mode)] == ["Acme"]
    last = db.last_run()
    assert last["state"] == "crashed" and [j["finished"] for j in db.run_jobs(last["id"])] == [0]


def test_a_browser_that_never_starts_ends_the_run_as_crashed(home, world, browsers):
    db = _db(home, "Acme")
    browsers.broken = True
    results = _go(db)
    assert results == [] and results.ended == "crashed" and "Executable" in results.why and _stage(db, "Acme") == "eligible"


@pytest.mark.parametrize("workers", [1, 3])
@pytest.mark.parametrize("how", ["browser", "apply_job"])
def test_one_job_that_breaks_the_worker_does_not_hold_up_the_others(home, world, browsers, monkeypatch, how, workers):
    real = runner.apply_job

    def breaking(session, row, ctx):
        if row["company"] == "Acme":
            if how == "apply_job":
                raise RuntimeError("made-up crash")
            session.live = False
        return real(session, row, ctx)
    monkeypatch.setattr(runner, "apply_job", breaking)
    done = {}

    def run():
        db = _db(home, "Acme", "Globex", "Initech", "Hooli")   # sqlite stays on the thread that opened it
        results = _go(db, "dry_run", workers=workers)
        done.update(statuses=_statuses(results), ended=results.ended, stage=_stage(db, "Acme"))
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout=30)
    assert not thread.is_alive(), "the run never returned"
    assert done == {"statuses": {"Acme": "unfinished", "Globex": "dry_run", "Initech": "dry_run", "Hooli": "dry_run"},
                    "ended": "crashed", "stage": "eligible"}
    assert {r["job"]["company"] for r in _reports()} == {"Acme"}


def test_a_browser_that_dies_after_submit_is_unconfirmed_and_never_tried_again(home, world, browsers, monkeypatch):
    db = _db(home, "Acme", "Globex")

    def click(page, btn):
        world.click(page, btn)
        if len(world.clicks) == 1:
            browsers.die()
    monkeypatch.setattr(runner, "click_button", click)
    results = _go(db)
    first = world.names[0]
    assert sorted(_statuses(results).values()) == ["submitted", "unconfirmed"] and _statuses(results)[first] == "unconfirmed"
    assert world.clicks == ["send", "send"] and world.names.count(first) == 1 and browsers.opened == 2
    assert _stage(db, first) == "manual" and _go(db) == [] and world.names.count(first) == 1


# 3. stopping by hand

def _stop(pid=None):
    control.ask_to_stop(pid or os.getpid())


@pytest.mark.parametrize("mode, where", [("dry_run", "during-fill"), ("submit", "during-fill"), ("submit", "at-the-final-check"),
                                         ("dry_run", "between-pages"), ("submit", "between-pages")])
def test_stopping_leaves_the_job_unfinished_and_starts_no_other(home, world, browsers, monkeypatch, where, mode):
    db = _db(home, "Acme", "Globex")
    if where == "during-fill":
        world.during_fill = _stop
    elif where == "at-the-final-check":
        monkeypatch.setattr(runner, "_final_audit", lambda *a: _stop())
    else:
        world.pages, click = 2, world.click
        monkeypatch.setattr(runner, "click_button", lambda page, btn: (click(page, btn), _stop()))
    results = _go(db, mode)
    assert [(o.status, o.reason) for _, o in results] == [("unfinished", runner.STOPPED)] and results.ended == "stopped"
    assert world.opened == 1 and world.clicks == (["next"] if where == "between-pages" else [])
    assert {_stage(db, "Acme"), _stage(db, "Globex")} == {"eligible"} and _rows(home) == [] and _reports() == []
    assert db.last_run()["state"] == "stopped" and db.latest_attempts(runner.SUBMITTING) == []


@pytest.mark.parametrize("after, status, stage", [("confirm", "submitted", "applied"), ("nothing", "unconfirmed", "manual")])
def test_a_stop_asked_after_the_click_still_records_the_result(home, world, browsers, monkeypatch, after, status, stage):
    db = _db(home, "Acme", "Globex")
    world.after_submit = after
    monkeypatch.setattr(runner, "click_button", lambda page, btn: (_stop(), world.click(page, btn)))
    results = _go(db)
    assert [o.status for _, o in results] == [status] and results.ended == "stopped" and world.opened == 1
    assert _stage(db, world.names[0]) == stage and _rows(home) == [(world.names[0], status)]


def test_a_stop_meant_for_another_run_does_nothing(home, world, browsers):
    db = _db(home, "Acme", "Globex")
    world.during_fill = lambda: _stop(os.getpid() + 1)
    results = _go(db)
    assert sorted(_statuses(results).values()) == ["submitted", "submitted"] and results.ended == "finished"
    control.clear()
    assert not (home / "stop-run").exists()


def test_a_stop_asked_before_applying_began_opens_no_form(home, world, browsers):
    db = _db(home, "Acme")
    _stop()
    _go(db)
    assert world.opened == 0


# 4. continuing a run

def _stopped_at_the_second(home, world, mode, target=None):
    db = _db(home, "Acme", "Globex", "Initech")
    world.pages = 1
    world.during_fill = lambda: len(world.names) == 2 and _stop()
    assert _go(db, mode, target).ended == "stopped"
    control.clear()
    done, begun = world.names
    world.during_fill = lambda: None
    world.names.clear()
    world.clicks.clear()
    return db, done, begun, ({"Acme", "Globex", "Initech"} - {done, begun}).pop()


@pytest.mark.parametrize("mode", ["dry_run", "submit"])
def test_continuing_fills_the_unfinished_job_first_and_leaves_finished_ones(home, world, browsers, mode):
    db, done, begun, rest = _stopped_at_the_second(home, world, mode)
    pipeline.mark(db, _id(rest), "next", None)   # even a pinned job waits behind the one that was begun
    results = _go(db, mode, resume=True)
    assert world.names == [begun, rest] and results.ended == "finished"
    assert world.clicks == (["next", "send"] if mode == "submit" else ["next"]) * 2   # from a clean form
    last = db.last_run()
    assert last["state"] == "finished" and {j["finished"] for j in db.run_jobs(last["id"])} == {1}
    with pytest.raises(SystemExit, match="no unfinished run"):
        _go(db, mode, resume=True)


def test_the_target_counts_what_the_first_part_did(home, world, browsers):
    db, done, begun, rest = _stopped_at_the_second(home, world, "dry_run", target=2)
    _go(db, "dry_run", resume=True)
    assert world.names == [begun] and db.last_run()["target"] == 2


def test_starting_over_opens_everything_again_in_a_practice_run(home, world, browsers):
    db, *_ = _stopped_at_the_second(home, world, "dry_run")
    _go(db, "dry_run")
    assert sorted(world.names) == ["Acme", "Globex", "Initech"]


def test_a_real_run_never_repeats_a_submitted_job(home, world, browsers):
    db, done, begun, rest = _stopped_at_the_second(home, world, "submit")
    _go(db)
    assert sorted(world.names) == sorted([begun, rest])


@pytest.mark.parametrize("first, then, why", [("dry_run", "submit", "was a practice run"), ("submit", "dry_run", "was a real run"),
                                              (None, "dry_run", "no unfinished run")])
def test_what_cannot_be_continued_is_refused(home, world, browsers, first, then, why):
    db = _db(home, "Acme")
    if first:
        world.during_fill = _stop
        _go(db, first)
        control.clear()
    opened = world.opened
    with pytest.raises(SystemExit, match=why):
        _go(db, then, resume=True)
    assert world.opened == opened and world.clicks == []


def test_a_run_cut_off_by_a_power_cut_can_be_continued(home, world, browsers):
    db = _db(home, "Acme", "Globex")
    run = db.start_run("submit", 2)   # still "running": nothing ever ended it
    db.run_job(run, _id("Acme"), True, True)
    db.run_job(run, _id("Globex"), False)
    assert _statuses(_go(db, resume=True)) == {"Globex": "submitted"} and db.last_run()["state"] == "finished"


def test_a_job_named_by_hand_does_not_touch_the_saved_run(home, world, browsers):
    db, done, begun, rest = _stopped_at_the_second(home, world, "submit")
    before = [tuple(db.last_run()), sorted(tuple(j) for j in db.run_jobs(db.last_run()["id"]))]
    assert _statuses(_go(db, ids=[_id(rest)])) == {rest: "submitted"}
    assert [tuple(db.last_run()), sorted(tuple(j) for j in db.run_jobs(db.last_run()["id"]))] == before


@pytest.mark.parametrize("began", [True, False])
def test_daily_resume_fetches_again_only_if_applying_had_not_begun(real_daily, monkeypatch, began):  # noqa: F811
    fetched, passed = [], []
    monkeypatch.setattr(pipeline, "fetch", lambda db: fetched.append(1) or pipeline.FetchStats())
    monkeypatch.setattr(pipeline, "screen_pending", lambda *a, **k: fetched.append(2) or pipeline.ScreenStats())
    monkeypatch.setattr(runner, "run_apply", lambda db, mode, target=None, *a, **k: passed.append((target, k["resume"])) or [])
    db = DB(config.DB_PATH)
    run = db.start_run("dry_run", 5)
    db.set_run(run, "stopped")
    if began:
        db.run_job(run, "made-up", False)
    daily.run_daily(db, resume=True)
    assert fetched == ([] if began else [1, 2]) and passed == [(None, True)]   # the runner keeps the run's own target


# 5. problem reports

@pytest.mark.parametrize("what, result", [("failed", "failed"), ("blocked", "blocked"), ("error", "failed"),
                                          ("unconfirmed", "unconfirmed"), ("crash", "unfinished"), ("skip", None),
                                          ("approval", None), ("stop", None), ("fine", None)])
def test_which_endings_get_a_report(home, world, browsers, monkeypatch, what, result):
    db = _db(home, "Acme")

    def raising(e):
        def go():
            raise e
        return go
    world.during_fill = {"failed": raising(Failed("made up")), "blocked": raising(Blocked("made up")),
                         "error": raising(RuntimeError("made up")), "crash": browsers.die, "skip": raising(Skip("made up")),
                         "stop": _stop}.get(what, lambda: None)
    if what == "unconfirmed":
        world.after_submit = "nothing"
    if what == "approval":
        _plan(monkeypatch, world, ask=["Why us?"])
        monkeypatch.setattr(approvals, "pending", lambda: [])
    _go(db)
    assert {r["result"] for r in _reports()} == ({result} if result else set())


PRIVATE = ["Alex", "Rivera", "alex.rivera@example.com", "arivera@umich.example.edu", "010-0199", "5550100199", "123 Main St",
           "48104", "linkedin.com/in/alex-rivera-example", "alex-rivera-example", "Because I love widgets", "F-1 student"]


@pytest.fixture
def private_run(home, world, browsers, monkeypatch):
    """A job that fails on a page whose title, address, errors and question hold the applicant's details."""
    db, snapshot = _db(home, "Acme"), runner.forms.snapshot
    fields = [{"id": "q", "kind": "textarea", "label": "Why Acme, Alex Rivera?", "required": True, "value": "Because I love widgets",
               "options": []}]
    monkeypatch.setattr(runner.forms, "snapshot", lambda page, root: SimpleNamespace(**{
        **vars(snapshot(page, root)), "fields": fields, "title": "Application of Alex Rivera (+1 555.010.0199)",
        "url": "https://jobs.example/apply?email=alex.rivera@example.com&a=Because+I+love+widgets",
        "errors": []}))
    monkeypatch.setattr(runner, "_fill_step", lambda page, adapter, snap, row, ctx, pdf, qa: qa.extend(
        [] if qa else [{"label": "Why Acme?", "kind": "textarea", "value": "Because I love widgets", "basis": "llm", "error": None}]))
    monkeypatch.setattr(runner.forms, "missing_required", lambda f: [])

    def fail():
        raise RuntimeError("alex.rivera@example.com 5550100199 https://www.linkedin.com/in/alex-rivera-example 123 Main St 48104 "
                           "arivera@umich.example.edu F-1 student: could not pick \"Because I love widgets\"; Because I love widgets")
    world.during_fill = fail
    _go(db)
    [report] = _reports()
    return report


def test_a_report_names_the_step_and_the_error_but_nothing_private(home, private_run):
    text = json.dumps(private_run, ensure_ascii=False)
    assert [p for p in PRIVATE if p.lower() in text.lower()] == [] and "[private]" in text and "[answer]" in text
    assert private_run["doing"] and any("Opening" in s for s in private_run["steps"])
    assert private_run["error"]["type"] == "RuntimeError" and "Traceback" in private_run["error"]["trace"]
    [path] = (home / "problems").glob("*.json")
    assert path.stat().st_mode & 0o777 == 0o600 and path.parent.stat().st_mode & 0o777 == 0o700


def test_a_report_shows_the_page_and_its_questions(private_run):
    page = private_run["page"]
    assert page, "the page the job failed on is missing from the report"
    assert page["address"] == "https://jobs.example/apply" and page["title"].startswith("Application of [private]")
    assert page["fields"][0]["question"].startswith("Why Acme") and page["fields"][0]["kind"] == "textarea"


@pytest.mark.parametrize("secret, profile", [
    pytest.param("Kim", {"name": {"first": "Kim"}}, id="three-letter-name"),
    pytest.param("made-up-token", {}, id="query-in-a-message"),
])
def test_nothing_private_is_left_in_a_message(secret, profile):
    assert secret not in problems.hide("Kim: net::ERR_ABORTED at https://jobs.example/a?token=made-up-token", profile)


def _save(reason="made up", ats="generic", ident="job"):
    row = {"id": ident, "company": "Acme", "title": "SWE Intern", "resume": "SWE", "ats": ats, "url": "https://jobs.example/a?k=1"}
    return problems.save(row, "submit", "failed", reason, {}, error=ValueError(reason))


def test_only_the_last_200_reports_are_kept(home):
    (home / "problems").mkdir()
    for n in range(205):
        (home / "problems" / f"20200101-000000-old{n:03}.json").write_text("{}")
    new = _save()
    names = sorted(p.stem for p in (home / "problems").glob("*.json"))
    assert len(names) == problems.KEEP == 200 and new in names and "20200101-000000-old005" not in names


def test_listing_counts_look_alikes_and_skips_broken_files(home, capsys):
    _save("Timeout 30000ms exceeded", ident="a")
    _save("Timeout 15000ms exceeded", ident="b")
    last = _save("Something else", ident="c")
    for n, junk in enumerate(("{", "[]", "{}")):
        (home / "problems" / f"20990101-000000-broken{n}.json").write_text(junk)
    assert sorted((r["job"]["id"], r["times"]) for r in _reports()) == [("a", 2), ("b", 2), ("c", 1)]
    cli.main(["problems"])
    out = capsys.readouterr().out
    assert "3 report(s)" in out and "(seen 2 times)" in out and "Acme" in out
    cli.main(["problems", last])
    out = capsys.readouterr().out
    assert f"Problem report {last}" in out and "Something else" in out and "ValueError" in out


@pytest.mark.parametrize("ident", ["../x", "20200101-000000-../x", "20200101-000000-none", "x"])
def test_only_a_report_id_is_read(home, ident):
    (home / "x.json").write_text("{}")
    (home / "problems").mkdir()
    with pytest.raises(LookupError):
        problems.read(ident)
    with pytest.raises(SystemExit, match="No such report"):
        cli.main(["problems", ident])


def test_a_report_that_cannot_be_saved_does_not_break_the_run(home, world, browsers):
    db = _db(home, "Acme", "Globex")
    (home / "problems").write_text("in the way")
    world.during_fill = lambda: (_ for _ in ()).throw(Failed("made up"))
    results = _go(db)
    assert sorted(_statuses(results).values()) == ["failed", "failed"] and results.ended == "finished" and _save() == ""


# 6. the command line

@pytest.fixture
def cli_daily(calls, monkeypatch, tmp_path):  # noqa: F811
    seen = SimpleNamespace(kw=[], state=None)

    def run_daily(db, most, workers, mode, **kw):
        seen.kw.append(kw)
        if seen.state:
            db.set_run(db.start_run(mode, 1), seen.state)
        path = tmp_path / "d.md"
        path.write_text("report")
        return path
    monkeypatch.setattr(daily, "run_daily", run_daily)
    monkeypatch.setattr(browser, "chrome_installed", lambda: True)
    return seen


@pytest.mark.parametrize("flags, resume, headless", [([], False, None), (["--resume"], True, None),
                                                     (["--hidden"], False, True), (["--headed", "--resume"], True, False)])
def test_daily_passes_resume_and_the_window_choice(cli_daily, flags, resume, headless):
    cli.main(["daily", *flags])
    assert cli_daily.kw == [{"resume": resume, "headless": headless}]


def test_a_visible_window_needs_chrome(cli_daily, monkeypatch):
    monkeypatch.setattr(browser, "chrome_installed", lambda: False)
    with pytest.raises(SystemExit, match="Chrome isn't installed"):
        cli.main(["daily", "--headed"])
    assert cli_daily.kw == []


@pytest.mark.parametrize("state", ["finished", "stopped", "crashed"])
def test_a_crashed_daily_run_exits_with_an_error(cli_daily, state):
    cli_daily.state = state
    with pytest.raises(SystemExit, match="browser kept failing") if state == "crashed" else nullcontext():
        cli.main(["daily"])


@pytest.mark.parametrize("ended", ["finished", "stopped", "crashed"])
def test_a_crashed_apply_exits_with_an_error(calls, monkeypatch, ended):  # noqa: F811
    results = runner.Results()
    results.ended, results.why = ended, "made-up reason"
    monkeypatch.setattr(runner, "run_apply", lambda *a, **k: results)
    with pytest.raises(SystemExit, match="made-up reason") if ended == "crashed" else nullcontext():
        cli.main(["apply"])
