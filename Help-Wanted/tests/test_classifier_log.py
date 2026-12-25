"""Log-only mode: the classifier's test log is written in dry runs and never read by anything that fills a form."""
import json
import re
from types import SimpleNamespace

import pytest

from jobagent import approvals, classifier_log, config
from jobagent.apply import answers, runner

ROW = {"id": "greenhouse:1", "company": "Acme", "title": "Intern", "locations": '["Dayton, OH"]'}


def field(label, required=True, **kw):
    return {"id": label, "label": label, "kind": "text", "options": [], "value": "", "required": required, "nth": 0, **kw}


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def switch(monkeypatch):
    real = config.settings()

    def to(value):
        monkeypatch.setattr(config, "settings", lambda: {**real, "applying": {**real["applying"], "classifier": value}})
    to("log")
    return to


def note(mode, todo, plan=None):
    if plan is None:
        plan = answers.Plan()
        plan.ask += [f["label"] for f in todo]
    runner._note_for_classifier(SimpleNamespace(mode=mode, profile=config.profile()), plan, todo, ROW)


def test_only_open_required_questions_are_written_down(folder, switch):
    essay = field("Tell us why you want to work here and what drives you", kind="textarea")
    plan = answers.Plan()
    plan.ask += ["Favourite colour", "Favourite bird", essay["label"]]
    note("dry_run", [field("Favourite colour"), field("Favourite bird", required=False), field("Shoe size"), essay], plan)
    items = json.loads((folder / classifier_log.QUESTIONS).read_text())["items"]
    assert [(x["label"], x["company"], x["places"]) for x in items] == [("Favourite colour", "Acme", ["Dayton, OH"])]
    assert (folder / classifier_log.QUESTIONS).stat().st_mode & 0o777 == 0o600
    note("dry_run", [field("Favourite colour")])
    assert len(json.loads((folder / classifier_log.QUESTIONS).read_text())["items"]) == 1   # once per job


@pytest.mark.parametrize("mode, setting", [("submit", "log"), ("hand_over", "log"), ("dry_run", False), ("dry_run", True)])
def test_nothing_is_written_otherwise(folder, switch, mode, setting):
    switch(setting)
    note(mode, [field("Favourite colour")])
    assert not list(folder.iterdir())


def test_a_fault_never_reaches_the_form(folder, switch, monkeypatch):
    (folder / classifier_log.QUESTIONS).write_text("not json")
    note("dry_run", [field("Favourite colour")])
    assert (folder / classifier_log.QUESTIONS).read_text() == "not json"
    monkeypatch.setattr(answers, "about_others", lambda fields: 1 / 0)
    note("dry_run", [field("Favourite colour")])


def test_log_mode_never_answers(switch):
    """"log" isn't "on": the classifier inside the program stays out, without even being asked."""
    assert answers._understood(field("Are you allowed to work in the U.S.?", kind="radio", options=["Yes", "No"]), config.profile(), ROW, None, {}) is None


def test_nothing_that_fills_a_form_reads_the_log():
    src = config.Path(classifier_log.__file__).parent
    users = {p.relative_to(src).as_posix() for p in src.rglob("*.py") if "classifier_log" in p.read_text() and p.name != "classifier_log.py"}
    assert users == {"apply/runner.py", "cli.py", "ui/server.py"}
    assert set(re.findall(r"classifier_log\.(\w+)", (src / "apply/runner.py").read_text())) == {"on", "record"}
    assert set(re.findall(r"classifier_log\.(\w+)", (src / "cli.py").read_text())) == {"on"}


def test_marks_belong_to_the_answer_they_were_given_to(folder, switch):
    note("dry_run", [field("Favourite colour"), field("Favourite bird")])
    colour, bird = (x["id"] for x in json.loads((folder / classifier_log.QUESTIONS).read_text())["items"])
    with pytest.raises(ValueError):
        classifier_log.mark(colour, None, True)   # no answer yet
    approvals._write(classifier_log.ANSWERS, [{"id": colour, "value": "Blue", "sure": .9}, {"id": bird, "value": None}])
    with pytest.raises(ValueError, match="changed"):
        classifier_log.mark(colour, "Red", True)   # the page still showed an older answer
    classifier_log.mark(colour, "Blue", False, " Green ")
    got = {q["id"]: q for q in classifier_log.entries()["questions"]}
    assert got[colour]["mark"] == {"right": False, "answer": "Green"} and got[bird]["looked"] and got[bird]["mark"] is None
    assert classifier_log.entries()["counts"] == {"questions": 2, "answered": 1, "right": 0, "wrong": 1}
    approvals._write(classifier_log.ANSWERS, [{"id": colour, "value": "Green", "sure": .9}])
    assert classifier_log.entries()["counts"]["wrong"] == 0
    with pytest.raises(LookupError):
        classifier_log.mark("nope", "Blue", True)
    assert approvals.pending() == []


@pytest.mark.parametrize("setting, written", [("log", ["Favourite colour"]), (False, [])])
def test_a_form_ends_the_same_with_and_without_the_log(folder, switch, monkeypatch, setting, written):
    """The real step: the plan stops the form either way, and only the note differs."""
    switch(setting)
    fields = [field("First Name"), field("Favourite colour")]
    monkeypatch.setattr(runner.forms, "load_dropdown_options", lambda page, todo, wanted=None: None)
    adapter = SimpleNamespace(relevant=lambda f: True, prepare=lambda page, ctx: False, root="form")
    llm = SimpleNamespace(json_chat=lambda *a, **k: {"answers": {}})
    ctx = runner.ApplyContext(llm, config.profile(), "dry_run", None, None, folder)
    row = {**ROW, "url": "", "resume": "SWE", "category": "", "ats": "greenhouse"}
    with pytest.raises(runner.Blocked, match="Favourite colour"):
        runner._fill_step(None, adapter, SimpleNamespace(fields=fields), row, ctx, None, [])
    assert [q["label"] for q in classifier_log.entries()["questions"]] == written


@pytest.mark.parametrize("setting, headless", [("log", False), (False, None)])
def test_the_window_is_shown_in_log_mode(switch, monkeypatch, tmp_path, setting, headless):
    from jobagent import cli
    from jobagent.apply import browser
    switch(setting)
    seen = {}

    def run_apply(*args, **kw):
        seen.update(kw)
        raise SystemExit("stop here")
    monkeypatch.setattr(runner, "run_apply", run_apply)
    monkeypatch.setattr(browser, "chrome_installed", lambda: True)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "jobs.db")
    monkeypatch.setattr("sys.argv", ["jobagent", "apply", "--dry-run", "--id", "x"])
    with pytest.raises(SystemExit, match="stop here"):
        cli.main()
    assert seen["headless"] is headless
