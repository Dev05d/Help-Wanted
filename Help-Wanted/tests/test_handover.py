"""Hand-over: the program fills and checks a form, and only the applicant sends it. All on fake pages; a function stands in
for the applicant."""
import csv

import pytest
from test_end_to_end import _add_job, _approve, _run, world  # noqa: F401  (world is a fixture)

from jobagent import cli, config, reasons
from jobagent.apply import audit, browser, runner
from jobagent.db import DB

NAMES = ["greenhouse_simple", "ashby_simple"]


@pytest.fixture
def applicant(world, monkeypatch):  # noqa: F811
    """`steps` are done one by one whenever the program waits; `said` is typed when it asks."""
    me = type("Applicant", (), {"steps": [], "said": "", "asked": [], "waits": 0})()

    def act(page):
        me.waits += 1
        if me.steps:
            me.steps.pop(0)(page)
        page.wait_for_timeout(1000)

    def ask(question):
        me.asked.append(question)
        return me.said
    monkeypatch.setattr(runner, "_let_the_applicant_act", act)
    monkeypatch.setattr(runner, "HAND_OVER_MINUTES", 1)
    context = runner.ApplyContext
    monkeypatch.setattr(runner, "ApplyContext", lambda **kw: context(**kw, ask=ask))
    return me


def _ready(w, name):
    """A job whose questions are all approved."""
    row = _add_job(w, name)
    assert _run(w, row, "dry_run").status == "blocked"
    _approve(name)
    return row


def _rows():
    if not config.APPLICATIONS_CSV.exists():
        return []
    with config.APPLICATIONS_CSV.open(encoding="utf-8-sig") as f:
        return [(r["company"], r["status"]) for r in csv.DictReader(f)]


def _submit(page):
    page.get_by_role("button", name="Submit").last.click()


def _close(page):
    page.close()


@pytest.mark.parametrize("name", NAMES)
def test_the_applicant_sends_it_and_it_is_recorded_once(world, applicant, name):  # noqa: F811
    row = _ready(world, name)
    seen, marked = [], []

    def look(page):
        seen.append(len(world.site.submissions))
        db = DB(world.db.path)                                         # a crash from here on must not lose the job
        marked.extend(a["mode"] for a in db.latest_attempts(runner.SUBMITTING))
        db.close()
    applicant.steps = [look, _submit]
    out = _run(world, row, runner.HAND_OVER)
    assert marked == [runner.HAND_OVER]
    assert seen == [0] and world.sends is True                         # ready and waiting, nothing sent by the program
    assert out.status == "submitted" and "by you" in out.reason and len(world.site.submissions) == 1
    assert world.db.get(row["id"])["stage"] == "applied" and [r[1] for r in _rows()] == ["submitted"]
    assert _run(world, row, runner.HAND_OVER) is None                  # never a second time
    assert len(world.site.submissions) == 1 and not applicant.asked


@pytest.mark.parametrize("said, status, stage", [("no", "not_sent", "eligible"), ("", "unconfirmed", "manual"),
                                                 ("not sure", "unconfirmed", "manual"), ("yes", "unconfirmed", "manual")])
def test_a_closed_window_is_never_called_submitted(world, applicant, said, status, stage):  # noqa: F811
    row = _ready(world, "ashby_simple")
    applicant.steps, applicant.said = [_close], said
    out = _run(world, row, runner.HAND_OVER)
    assert out.status == status and len(applicant.asked) == 1 and world.site.submissions == []
    assert world.db.get(row["id"])["stage"] == stage
    if status == "unconfirmed":
        assert out.reason.startswith(reasons.AFTER_CLICK) and _run(world, row, runner.HAND_OVER) is None
    else:
        assert not _rows() and [r["id"] for r in runner.candidates(world.db, [row["id"]], runner.HAND_OVER)] == [row["id"]]


def test_submitted_without_a_confirmation_stays_unconfirmed(world, applicant):  # noqa: F811
    row = _ready(world, "greenhouse_simple")
    world.site.after_submit = "nothing"
    applicant.steps = [_submit]
    out = _run(world, row, runner.HAND_OVER)
    assert out.status == "unconfirmed" and "nothing happened for 1 minutes" in out.reason and len(world.site.submissions) == 1


def test_a_captcha_after_submit_waits_for_the_applicant(world, applicant):  # noqa: F811
    row = _ready(world, "greenhouse_simple")
    world.site.after_submit = "captcha"

    def solved(page):
        world.site.after_submit = "confirm"
        page.evaluate("document.querySelectorAll('iframe').forEach((f) => f.remove())")
        _submit(page)
    applicant.steps = [_submit, lambda page: None, solved]
    out = _run(world, row, runner.HAND_OVER)
    assert out.status == "submitted" and "after a captcha" in out.reason


@pytest.mark.parametrize("solved", [True, False])
def test_a_captcha_while_filling_waits_for_the_applicant(world, applicant, monkeypatch, solved):  # noqa: F811
    row = _ready(world, "ashby_simple")
    state, snapshot = {"captcha": True}, runner.forms.snapshot

    def with_captcha(page, root):
        snap = snapshot(page, root)
        snap.captcha = snap.captcha or state["captcha"]
        return snap
    monkeypatch.setattr(runner.forms, "snapshot", with_captcha)
    applicant.steps, applicant.said = [lambda page: state.update(captcha=False), _submit] if solved else [_close], "no"
    out = _run(world, row, runner.HAND_OVER)
    assert out.status == ("submitted" if solved else "blocked")
    assert world.db.get(row["id"])["stage"] == ("applied" if solved else "eligible")


@pytest.mark.parametrize("act, said, status", [(_submit, "", "unconfirmed"), (_close, "", "unconfirmed"), (_close, "no", "failed"),
                                               (lambda page: None, "", "failed")])
def test_sending_it_before_it_is_ready_is_noticed(world, applicant, monkeypatch, act, said, status):  # noqa: F811
    row, fill = _ready(world, "ashby_simple"), runner._fill_step

    def interrupted(page, *a):
        fill(page, *a)
        act(page)
        if not page.is_closed():
            page.wait_for_timeout(5000)
        raise runner.Failed("the form changed while it was being filled")
    monkeypatch.setattr(runner, "_fill_step", interrupted)
    applicant.said = said
    assert _run(world, row, runner.HAND_OVER).status == status and len(world.site.submissions) == (act is _submit)
    assert (_run(world, row, runner.HAND_OVER) is None) is (status == "unconfirmed")


def test_a_form_that_fails_the_check_is_not_handed_over(world, applicant, monkeypatch):  # noqa: F811
    row = _ready(world, "ashby_simple")
    monkeypatch.setattr(audit, "run", lambda page, adapter, snap, ctx, qa: ([], [audit.Problem("Email", "x", "y", None)]))
    out = _run(world, row, runner.HAND_OVER)
    assert out.status == "failed" and applicant.waits == 0 and not applicant.asked


def test_what_the_applicant_corrects_is_noted(world, applicant, caplog):  # noqa: F811
    row = _ready(world, "ashby_simple")
    applicant.steps = [lambda page: page.get_by_label("Email").first.fill("other@example.com"), lambda page: None, _submit]
    with caplog.at_level("INFO"):
        out = _run(world, row, runner.HAND_OVER)
    [note] = [a for a in out.answers if a["label"] == "Changed by you"]
    assert out.status == "submitted" and "Email" in note["value"] and "other@example.com" in note["value"]
    assert "You changed 1 answer" in caplog.text and "other@example.com" not in caplog.text


def test_a_stopped_program_leaves_the_job_as_maybe_sent(world, applicant):  # noqa: F811
    row = _ready(world, "ashby_simple")
    runner._mark_submitting(world.db.path, row, [], [], row["url"], runner.HAND_OVER)
    [(_, out)] = runner.recover_interrupted(world.db)
    assert out.status == "unconfirmed" and "open for you to send" in out.reason
    assert _run(world, row, runner.HAND_OVER) is None


@pytest.mark.parametrize("typed", [True, False])
def test_a_real_submit_waits_for_the_applicant_to_type_the_code(world, applicant, monkeypatch, typed):  # noqa: F811
    """Without Gmail set up (mailbox=None), the program clicks Submit and leaves the emailed code to the applicant. With Gmail it
    types the code itself: see _submit in runner.py."""
    row = _ready(world, "greenhouse_simple")
    world.site.after_submit = "code"
    context, codes = runner.ApplyContext, []
    monkeypatch.setattr(runner, "ApplyContext", lambda **kw: context(**{**kw, "headed": True, "mailbox": None}))
    monkeypatch.setattr(runner, "CODE_MINUTES", 1)
    monkeypatch.setattr(runner, "_enter_code", lambda *a: codes.append(a))
    needed = runner.adapter_for("greenhouse").__class__.email_code_needed

    def person(self, page, snap, before):
        if not needed(self, page, snap, before):
            return False
        if typed:
            page.evaluate("""() => { const boxes = document.querySelectorAll('#security-code input');
                                     boxes.forEach((b, i) => { b.value = 'ABCD1234'[i] || ''; }); }""")
            _submit(page)
        return True
    monkeypatch.setattr(runner.adapter_for("greenhouse").__class__, "email_code_needed", person)
    out = _run(world, row, "submit")
    assert codes == [] and len(world.site.submissions) == 1
    if typed:
        assert out.status == "submitted" and "after an emailed code" in out.reason and world.site.codes
    else:
        assert out.status == "unconfirmed" and "code was not entered" in out.reason and world.site.codes == []
        assert _run(world, row, "submit") is None


def test_a_real_submit_always_has_a_visible_window(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "DB_PATH", world.db.path)
    s = {**config.settings(), "applying": {**config.settings()["applying"], "mode": "submit", "headless": True}}
    monkeypatch.setattr(config, "settings", lambda: s)
    seen = []
    monkeypatch.setattr(runner, "run_apply", lambda *a, **kw: seen.append(kw["headless"]) or [])
    monkeypatch.setattr(browser, "chrome_installed", lambda: False)
    with pytest.raises(SystemExit, match="Chrome isn't installed"):
        cli.main(["apply", "--submit", "--id", "x"])
    assert seen == []
    monkeypatch.setattr(browser, "chrome_installed", lambda: True)
    cli.main(["apply", "--submit", "--id", "x"])
    assert seen == [False]


def test_the_command_checks_before_it_opens_anything(world, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(config, "DB_PATH", world.db.path)
    row = _add_job(world, "ashby_simple")
    monkeypatch.setattr(browser, "chrome_installed", lambda: False)
    with pytest.raises(SystemExit, match="Chrome isn't installed"):
        cli.main(["handover", "--id", row["id"]])
    with pytest.raises(SystemExit, match="Job not found"):
        cli.main(["handover", "--id", "nope"])
    world.db.update(row["id"], ats="workday")
    world.db.commit()
    with pytest.raises(SystemExit, match="Greenhouse and Ashby only"):
        cli.main(["handover", "--id", row["id"]])
    with pytest.raises(SystemExit):
        cli.main(["handover"])
    with pytest.raises(SystemExit, match="Name the jobs"):
        runner.run_apply(world.db, runner.HAND_OVER, llm=world.llm)
    assert world.opened == 0
