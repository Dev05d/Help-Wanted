"""What the local pages read and change, on a small made-up database (fictional applicant, made-up companies)."""
import json
import sqlite3
import sys
import time

import pytest

from jobagent import approvals, config, history, pipeline, problems, reasons, resume
from jobagent.db import DB
from jobagent.models import Posting
from jobagent.rules import job_id
from jobagent.ui import data

YN = ["Yes", "No"]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    root = tmp_path / "Help-Wanted"
    (root / "materials/tailored").mkdir(parents=True)
    for name, path in (("ROOT", root), ("DATA_DIR", root / "data"), ("DB_PATH", root / "data/jobagent.db"),
                       ("APPLICATIONS_CSV", root / "applications.csv"), ("SHORTLIST_DIR", root / "shortlists")):
        monkeypatch.setattr(config, name, path)
    monkeypatch.setattr(resume, "DIR", root / "config/resumes")
    monkeypatch.setattr(resume, "_cache", {})
    return root


def add(company, title="Software Intern", stage="eligible", reason="", active=True, locations=("Austin, TX",)):
    url = f"https://boards.greenhouse.io/{company.lower().replace(' ', '')}/jobs/{abs(hash((company, title))) % 10**8}"
    db = DB(config.DB_PATH)
    db.upsert(Posting(source="Simplify", company=company, title=title, url=url, locations=list(locations),
                      category="Software", date_posted=int(time.time()), active=active, sponsorship="", degrees=[], terms=[]))
    db.update(job_id(url), stage=stage, reason=reason, resume="SWE")
    db.close()
    return job_id(url)


def job_id_of(company):
    return next(j["id"] for j in data.jobs(q=company)["jobs"])


def attempt(jid, status, mode="dry_run", reason="", answers=(), shots=()):
    db = DB(config.DB_PATH)
    db.add_attempt(jid, mode, status, reason, list(answers), list(shots), "")
    db.close()


def ask(jid, label, kind="radio", options=YN, value="", source="none"):
    return approvals.propose({"label": label, "kind": kind, "options": list(options)}, "Acme", "Intern", jid, value, source)


def test_an_essay_job_waits_in_its_own_list_and_not_with_its_questions():
    essay, other = add("Essay Co", reason=f"{reasons.ESSAY}: kept: Why us?"), add("Other Co")
    for jid in (essay, other):
        attempt(jid, "needs_approval", reason=f"{reasons.NEEDS_APPROVAL}: 1 wait: Pick one")
    ask(essay, "Only the essay form asks this")
    ask(other, "Both ask this")
    ask(essay, "Both ask this")
    assert [(j["company"], j["group"]) for j in data.jobs(group="essay")["jobs"]] == [("Essay Co", "essay")]
    assert [e["job"]["company"] for e in data.questions()["essays"]] == ["Essay Co"]
    assert "Essay Co" not in {j["company"] for g in data.held()["groups"] for j in g["jobs"]} and "essay" not in {g["kind"] for g in data.held()["groups"]}
    assert [q["label"] for q in data.questions()["questions"]] == ["Both ask this"] and data.overview()["questions"] == 1
    assert len(data.job(essay)["questions"]) == 2   # nothing is lost: the job's own page still shows them


def test_every_group_and_held_kind():
    want = {}
    want[add("Ready Co")] = ("ready", "Ready")
    want[add("New Co", stage="new")] = ("unscreened", "Not checked yet")
    want[add("Manual Co", stage="manual", reason="NO_OPTION: no such option")] = ("held", "Apply by hand")
    want[add("Unsure Co", stage="unsure")] = ("held", "Needs a look")
    want[add("Cover Co", stage="skip", reason=f"{reasons.COVER_LETTER}: required")] = ("held", "Needs a cover letter")
    want[add("Essay Co", stage="skip", reason=f"{reasons.ESSAY}: kept: Why us?")] = ("essay", "Has an essay question")
    want[add("Inbox Co", stage="manual", reason=f"{reasons.AFTER_CLICK}: clicked")] = ("held", "Check your inbox")
    attempt(cut := add("Cut Co"), "submitting", "submit")
    want[cut] = ("held", "Check your inbox")
    dry = add("Dry Essay Co", reason="fits")
    attempt(dry, "skip", reason=f"{reasons.ESSAY_NO_AI}: write it yourself: Tell us a story; And another")
    want[dry] = ("essay", "Has an essay question")
    attempt(letter := add("Dry Cover Co", reason="fits"), "skip", reason=f"{reasons.COVER_LETTER}: the form requires a cover letter")
    want[letter] = ("held", "Needs a cover letter")
    asking, answered = add("Ask Co"), add("Answered Co")
    for jid in (asking, answered):
        attempt(jid, "needs_approval", reason=f"{reasons.NEEDS_APPROVAL}: 1 wait: run `uv run jobagent review`: Pick one")
    ask(asking, "Pick one")
    want[asking], want[answered] = ("held", "Waiting for your answers"), ("ready", "Ready")
    want[add("Old Co", stage="filtered", reason=f"{reasons.TOO_OLD}: old")] = ("dropped", "Too old")
    want[add("Gone Co", active=False)] = ("dropped", "Closed")
    want[add("Far Co", stage="filtered", locations=["Toronto, Canada"])] = ("dropped", "Not in the U.S.")
    want[add("Coop Co", title="Software Co-op", stage="filtered")] = ("dropped", "Co-op")

    got = {j["id"]: (j["group"], j["status"]) for j in data.jobs()["jobs"]}
    assert got == want
    over = data.overview()
    assert over["counts"]["found"] == len(want) and over["counts"]["open"] == len(want) - 1
    assert over["counts"]["held"] == 7 and over["counts"]["essay"] == 2 and over["counts"]["ready"] == 2
    assert {h["kind"]: h["count"] for h in over["held"]} == {
        "questions": 1, "check_inbox": 2, "unsure": 1, "cover_letter": 2, "manual": 1}
    groups = {g["kind"]: g["jobs"] for g in data.held()["groups"]}
    assert groups["questions"][0]["reason"] == "1 wait: Pick one"
    assert [e["questions"] for e in data.questions()["essays"] if e["job"]["id"] == dry] == [["Tell us a story", "And another"]]
    assert over["run"]["term"] and over["last_fetch"]
    json.dumps([over, data.held(), data.questions()])


def test_reasons_lose_codes_and_commands():
    assert data._clean(reasons.unanswered(["Shoe size?"])) == "Shoe size?"
    assert data._clean("Needs an account: create it by hand, or use `jobagent setup --workday`, then retry") \
        == "Needs an account: create it by hand, then retry"
    assert data._clean("it may have been submitted: run `uv run jobagent brief` or check your inbox first; if it did not "
                       "go through, queue it again (jobagent mark <ID> apply)") \
        == "It may have been submitted: check your inbox first; if it did not go through, queue it again"


def test_automatic_and_by_hand():
    robot = add("Robot Co", stage="applied")
    attempt(robot, "submitted", "submit")
    helped = add("Helped Co", stage="applied")
    attempt(helped, "submitted", "hand_over")
    own = add("Own Co")
    data.mark(own, "applied")
    attempt(unsure := add("Maybe Co", stage="manual"), "unconfirmed", "submit")

    out = data.submissions()
    assert [i["job"]["id"] for i in out["automatic"]] == [robot] and out["automatic"][0]["attempt_id"]
    by_hand = {i["job"]["id"]: i for i in out["by_hand"]}
    assert by_hand[helped]["attempt_id"] and by_hand[own]["attempt_id"] is None and by_hand[own]["at"]
    assert [i["job"]["id"] for i in out["unclear"]] == [unsure]
    counts = data.overview()["counts"]
    assert (counts["submitted"], counts["automatic"], counts["by_hand"]) == (3, 1, 2)
    assert data.job(robot)["job"]["how"] == "automatic" and data.job(own)["job"]["status"] == "Sent by you"

    data.mark(unsure, "applied")   # the program clicked Submit; the owner only found the confirmation
    assert data.job(unsure)["job"]["how"] == "automatic"
    assert unsure in {i["job"]["id"] for i in data.submissions()["automatic"]}


def test_search_paging_and_unknown():
    add("Percent % Co")
    add("Under_score Co")
    add("Plain Co", locations=["Boise, ID"])
    for i in range(101):
        add(f"Filler {i:03}", stage="new")
    assert [j["company"] for j in data.jobs(q="%")["jobs"]] == ["Percent % Co"]
    assert [j["company"] for j in data.jobs(q="_")["jobs"]] == ["Under_score Co"]
    assert [j["company"] for j in data.jobs(q="boise")["jobs"]] == ["Plain Co"]
    assert data.jobs(q="co", group="ready")["groups"] == {"all": 3, "ready": 3, "held": 0, "essay": 0, "submitted": 0, "unscreened": 0, "dropped": 0}
    db = DB(config.DB_PATH)
    db.update(job_id_of("Plain Co"), fit=90)
    db.update(job_id_of("Under_score Co"), fit=40)
    db.close()
    assert [j["company"] for j in data.jobs(group="ready", sort="fit")["jobs"]] == ["Plain Co", "Under_score Co", "Percent % Co"]
    second = data.jobs(page=2)
    assert (second["total"], second["pages"], len(second["jobs"])) == (104, 2, 4)
    assert data.jobs(system="greenhouse", group="ready")["total"] == 3 and second["systems"] == ["greenhouse"]
    for bad in ({"page": "x"}, {"page": 0}, {"group": "everything"}, {"sort": "company"}):
        with pytest.raises(ValueError):
            data.jobs(**bad)
    with pytest.raises(LookupError):
        data.job("nope")


def test_queries_do_not_grow_with_the_jobs(monkeypatch):
    seen, connect = [], sqlite3.connect

    def traced(*args, **kwargs):
        assert "mode=ro" in args[0]
        conn = connect(*args, **kwargs)
        conn.set_trace_callback(seen.append)
        return conn

    def count():
        seen.clear()
        monkeypatch.setattr(sqlite3, "connect", traced)
        data.jobs()
        data.overview()
        monkeypatch.setattr(sqlite3, "connect", connect)
        return len(seen)

    attempt(add("First Co"), "dry_run")
    few = count()
    for i in range(30):
        attempt(add(f"Co {i}"), "dry_run")
    assert count() == few <= 8


def test_job_detail_tests_and_screenshots(home, tmp_path):
    shots = config.DATA_DIR / "screenshots/day"
    shots.mkdir(parents=True)
    (shots / "ok.png").write_bytes(b"png")
    (tmp_path / "secret.png").write_bytes(b"secret")
    (shots / "link.png").symlink_to(tmp_path / "secret.png")
    (shots / "note.txt").write_text("x")
    jid = add("Shot Co")
    attempt(jid, "failed", shots=[])
    attempt(jid, "dry_run", answers=[{"label": "Name", "value": ["Alex", "Al"], "basis": "profile", "error": None},
                                     {"label": "City", "value": "x", "basis": "model", "error": "no option"}],
            shots=[str(shots / "ok.png"), str(shots / "link.png"), str(shots / "../../../../secret.png"),
                   str(shots / "note.txt"), str(shots / "gone.png")])

    first = data.job(jid)["attempts"][0]
    assert first["screenshots"] == 5 and first["answers"][0]["error"] == "" and first["answers"][0]["value"] == "Alex, Al"
    assert data.screenshot_file(str(first["id"]), "0") == (shots / "ok.png").resolve()
    for n in (1, 2, 3, 4, 5, -1):
        with pytest.raises(LookupError):
            data.screenshot_file(first["id"], n)
    with pytest.raises(LookupError):
        data.screenshot_file(999, 0)
    with pytest.raises(ValueError):
        data.screenshot_file("../1", 0)

    got = data.tests()
    [run] = got["dry_runs"]
    assert (run["answers"], run["errors"], run["screenshots"]) == (2, 1, 5) and got["totals"] == {"dry_run": 1}
    assert got["code"]["state"] == "never"
    (config.DATA_DIR / "ui").mkdir()
    (config.DATA_DIR / "ui/code-tests.json").write_text(json.dumps({"state": "passed", "passed": 3, "failed": 0}))
    assert data.tests()["code"]["passed"] == 3


def test_resumes(home, tmp_path):
    jid = add("Paper Co")
    (home / "materials/SWE.pdf").write_bytes(b"%PDF-1.4 made up")
    (home / f"materials/tailored/{jid}.pdf").write_bytes(b"%PDF-1.4 made up")
    (tmp_path / "out.pdf").write_bytes(b"%PDF-1.4 elsewhere")
    (home / "materials/Cyber.pdf").symlink_to(tmp_path / "out.pdf")

    got = data.resumes()
    types = {t["key"]: t for t in got["types"]}
    assert types["SWE"]["exists"] and types["SWE"]["size"] and types["SWE"]["parsed"] == "missing" and not types["SWE"]["jobs"]
    assert types["Generic"]["problem"] and types["Generic"]["fallback"] and not types["Generic"]["exists"]
    assert "outside" in types["Cyber"]["problem"] and types["Cyber"]["size"] == 0
    [own] = got["tailored"]
    assert own["job"]["id"] == jid and own["jobs"] == 1
    assert data.resume_file("SWE") == home / "materials/SWE.pdf"
    for key in ("Cyber", "Generic", "../out", "tailored/../../out", "tailored/nope", "/etc/passwd", ""):
        with pytest.raises(LookupError):
            data.resume_file(key)


def test_questions_approve_and_skip():
    jid = add("Acme")
    legal_one = ask(jid, "Are you legally authorized to work in the United States?", value="No", source="model")
    relocate = ask(jid, "Are you willing to relocate?", value="Yes", source="model")
    box = ask(jid, "Pick your tools", "checkbox", ["Git", "Vim"], value="Git", source="model")
    tick = ask(jid, "Keep me posted", "checkbox_single", [], value=True, source="model")

    asked = {q["id"]: q for q in data.questions()["questions"]}
    # the saved answer, never the model's guess
    assert asked[legal_one]["legal"] and asked[legal_one]["suggestion"] == "Yes"
    assert asked[legal_one]["source"] == "setup answers"
    assert asked[relocate]["suggestion"] == "Yes" and not asked[relocate]["legal"]
    assert asked[box]["suggestion"] == ["Git"] and asked[tick]["suggestion"] == "yes"
    assert len(data.job(jid)["questions"]) == 4

    with pytest.raises(ValueError):
        data.answer_question(relocate, "approve", "Maybe", "general")
    with pytest.raises(ValueError):
        data.answer_question(relocate, "delete", "Yes", "general")
    with pytest.raises(LookupError):
        data.answer_question("nope", "skip", None, "")
    data.answer_question(relocate, "approve", "Yes", "general")
    data.answer_question(box, "skip", None, "")
    assert {q["id"] for q in data.questions()["questions"]} == {tick}   # setup answers the legal one, so it isn't asked
    assert [a["value"] for a in approvals._read("approved.json")] == ["Yes"]


def test_an_answer_stays_saved_when_the_list_cannot_be_checked_again(monkeypatch):
    from jobagent.apply import answers
    team = ask(add("Acme"), "Which team?", options=["A", "B"])
    monkeypatch.setattr(answers, "drop_answered", lambda db: 1 / 0)
    data.answer_question(team, "approve", "A", "general")
    assert [a["value"] for a in approvals._read("approved.json")] == ["A"] and approvals.pending() == []


def test_mark(home):
    jid = add("Mark Co", stage="manual")
    data.mark(jid, "apply")
    assert data.job(jid)["job"]["group"] == "ready"
    assert list(config.SHORTLIST_DIR.glob("*.md")) and (home / "manual_apply.md").exists()
    data.mark(jid, "skip")
    assert data.job(jid)["job"]["group"] == "dropped"
    data.mark(jid, "applied")
    assert data.job(jid)["job"]["how"] == "by_hand"
    rows = len(list(history.read_rows(config.APPLICATIONS_CSV)))
    for decision in ("apply", "applied", "submit"):
        with pytest.raises(ValueError):
            data.mark(jid, decision)
    assert len(list(history.read_rows(config.APPLICATIONS_CSV))) == rows
    with pytest.raises(LookupError):
        data.mark("nope", "skip")


def test_missing_database():
    assert data.overview()["counts"]["found"] == 0
    assert data.jobs()["jobs"] == [] and data.tests()["dry_runs"] == [] and data.submissions()["automatic"] == []
    assert data.questions() == {"questions": [], "essays": []}
    for call in (lambda: data.job("x"), lambda: data.mark("x", "skip"), lambda: data.screenshot_file(1, 0)):
        with pytest.raises(LookupError):
            call()
    assert not config.DB_PATH.exists()


def test_progress(home):
    assert data.progress() == {"available": False, "phases": [], "requirements": {"done": 0, "total": 0},
                               "todo": [], "recent": []}
    folder = home.parent / ".planning"
    folder.mkdir()
    (folder / "ROADMAP.md").write_text(
        "## Phase Details\n\n### Phase 3.1: Trial\n**Goal**: Try **it**\n\n## Progress\n\n"
        "| Phase | Plans | Status | Completed |\n|---|---|---|---|\n| 3.1. Trial | 1/2 | In progress | - |\n")
    (folder / "REQUIREMENTS.md").write_text(
        "## v1 Requirements\n\n### A\n\n- [x] one\n- [ ] two\n\n## v2 Requirements\n\n- [ ] later\n")
    (folder / "STATE.md").write_text(
        "### Pending Todos\n\n1. Run `it` at [the site](https://example.com)\n\n### Quick Tasks Completed\n\n"
        "| # | Description | Date | Commit |\n|---|---|---|---|\n| 1 | older | 2026-01-01 | a |\n| 2 | newer | 2026-01-02 | b |\n")
    got = data.progress()
    assert got["available"] and got["phases"] == [{"number": "3.1", "name": "Trial", "goal": "Try it", "status": "In progress"}]
    assert got["requirements"] == {"done": 1, "total": 2} and got["todo"] == ["Run it at the site"]
    assert [r["description"] for r in got["recent"]] == ["newer", "older"]


def test_the_last_run_and_how_it_ended(monkeypatch):
    never = {"state": "never", "mode": "", "started": "", "ended": "", "target": None, "finished": 0, "unfinished": 0, "counted": 0}
    assert data.last_run() == never  # no database at all
    config.DATA_DIR.mkdir(parents=True)
    sqlite3.connect(config.DB_PATH).close()
    assert data.last_run() == never  # a database from before runs were kept
    db = DB(config.DB_PATH)
    assert data.last_run() == never
    run = db.start_run("submit", 5)
    db.run_job(run, "a", True, True)
    db.run_job(run, "b", False)
    got = data.last_run()  # still says running, and nothing holds the browser
    assert (got["state"], got["mode"], got["target"], got["finished"], got["unfinished"], got["counted"]) == ("interrupted", "submit", 5, 1, 1, 1)
    assert got["started"] and got["ended"] == ""
    monkeypatch.setattr(pipeline, "apply_running", lambda: True)
    assert data.last_run()["state"] == "running"
    for state in ("stopped", "crashed", "finished"):
        db.set_run(run, state)
        assert data.last_run()["state"] == state and data.last_run()["ended"]
    for target in (sys.maxsize, 2_000_000):
        db.start_run("dry_run", target)
        assert data.last_run()["target"] is None
    db.close()


@pytest.mark.parametrize("status", ["unfinished", "not_sent"])
def test_an_application_that_was_not_finished_keeps_the_job_in_its_place(status):
    jid = add("Half Co", reason="fits")
    attempt(jid, status, "submit", f"{reasons.ESSAY}: words that must not hold it")
    assert [(j["id"], j["group"]) for j in data.jobs()["jobs"]] == [(jid, "ready")]
    assert data.job(jid)["attempts"][0]["status"] == status and data.submissions()["unclear"] == []


def test_problem_reports_are_listed_and_read_by_id():
    assert data.problems() == []
    row = {"id": "j1", "company": "Made Up Co", "title": "Intern", "resume": "SWE", "ats": "ashby", "url": "https://jobs.ashbyhq.com/x/1"}
    first = problems.save(row, "dry_run", "failed", "The page changed: run `uv run jobagent daily` again", None, doing="Filling: Email",
                          trail=["Page 1: 2 question(s)"], error=RuntimeError("boom"))
    listed = data.problems()
    assert [(p["id"], p["result"], p["times"], p["job"]["company"], p["doing"]) for p in listed] == [
        (first, "failed", 1, "Made Up Co", "Filling: Email")]
    assert "jobagent" not in listed[0]["reason"] and "error" not in listed[0]
    found = data.problem(first)
    assert found["report"]["steps"] == ["Page 1: 2 question(s)"] and "boom" in found["text"]
    for bad in ("", "../credentials", "20260101-000000-none"):
        with pytest.raises(LookupError):
            data.problem(bad)
