"""The whole front end in a real browser: server, data and pages together, with a made-up applicant and jobs."""
import json
import shutil
import threading
import time

import pytest

from jobagent import approvals, config, problems, reasons, resume
from jobagent.db import DB
from jobagent.models import Posting
from jobagent.rules import job_id
from jobagent.ui import accounts, runs, server
from tests.conftest import HOME, REPO

HOSTILE = "<img src=x onerror=\"document.title='run'\">"
PASSWORD = "Made-up-Passw0rd!"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c49444154789c63f8cfc0000003010100c9fe92ef0000000049454e44ae426082")


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def site(tmp_path, monkeypatch):
    root = tmp_path / "Help-Wanted"
    shutil.copytree(HOME / "config", root / "config")
    shutil.copytree(HOME / "materials", root / "materials")
    shutil.copyfile(REPO / "credentials.example.txt", root / "credentials.txt")
    shutil.copyfile(REPO / ".env.example", root / ".env")
    for name, path in (("ROOT", root), ("CONFIG_DIR", root / "config"), ("DATA_DIR", root / "data"), ("DB_PATH", root / "data/jobagent.db"),
                       ("APPLICATIONS_CSV", root / "applications.csv"), ("SHORTLIST_DIR", root / "shortlists")):
        monkeypatch.setattr(config, name, path)
    monkeypatch.setattr(resume, "DIR", root / "config/resumes")
    monkeypatch.setattr(resume, "_cache", {})
    planning = tmp_path / ".planning"
    planning.mkdir()
    (planning / "ROADMAP.md").write_text("### Phase 3: Dry run\n**Goal**: Fill forms\n\n## Progress\n\n| Phase | Plans | Status | Completed |\n"
                                         "|---|---|---|---|\n| 3. Dry run | 1/2 | In progress | - |\n")
    (planning / "REQUIREMENTS.md").write_text("## v1 Requirements\n\n- [x] **A**: one\n- [ ] **B**: two\n")
    (planning / "STATE.md").write_text("### Pending Todos\n\n1. Write **more** tests\n\n### Quick Tasks Completed\n\n| # | Description | Date |\n|---|---|---|\n")
    ids = {}
    db = DB(config.DB_PATH)
    shot = config.DATA_DIR / "screenshots" / "a.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(PNG)
    for company, stage, reason in (("Ready Co", "eligible", "fits"), (HOSTILE, "eligible", HOSTILE), ("Sent Co", "applied", ""),
                                   ("Inbox Co", "manual", f"{reasons.AFTER_CLICK}: clicked"), ("Essay Co", "eligible", "fits")):
        url = f"https://jobs.ashbyhq.com/x/{len(ids)}"
        db.upsert(Posting(source="Simplify", company=company, title=f"{company} intern", url=url, locations=["Austin, TX"], category="Software",
                          date_posted=int(time.time()), active=True, sponsorship="", degrees=[], terms=[]))
        ids[company] = jid = job_id(url)
        db.update(jid, stage=stage, reason=reason, resume="SWE", fit=80)
    db.add_attempt(ids["Sent Co"], "submit", "submitted", "Submitted", [{"label": HOSTILE, "value": "Yes", "basis": "fact", "error": None}], [str(shot)], "")
    db.add_attempt(ids["Inbox Co"], "submit", "unconfirmed", f"{reasons.AFTER_CLICK}: clicked", [], [], "")
    db.add_attempt(ids["Essay Co"], "dry_run", "skip", f"{reasons.ESSAY}: kept for you to write and submit: Why us?", [], [], "")
    db.close()
    s = server.make(0)
    s.jobs = ids
    threading.Thread(target=s.serve_forever, args=(0.05,), daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


@pytest.fixture
def page(browser, site):
    context = browser.new_context()
    page, page.problems, asked = context.new_page(), [], []
    page.on("console", lambda m: page.problems.append(m.text) if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: page.problems.append(str(e)))
    page.on("request", lambda r: asked.append(r.url))
    page.goto(site.url)
    yield page
    assert page.problems == []
    assert all(u.startswith(f"http://127.0.0.1:{site.server_port}/") for u in asked)   # nothing from the network
    context.close()


def go(page, view, text):
    page.locator("main h1").wait_for(timeout=5000)
    page.evaluate("(h) => { document.querySelector('main h1').dataset.old = 1; location.hash = h }", f"#/{view}")
    page.locator("main:has(h1:not([data-old]))", has_text=text).wait_for(timeout=5000)   # the new page, not the one before it
    return page.locator("main").inner_text()


def test_every_page_opens_and_hostile_text_stays_text(page, site):
    page.locator("main", has_text="What needs you").wait_for()
    assert "key=" not in page.url
    for view, text in (("jobs", "5 jobs"), ("needs?tab=check_inbox", "Inbox Co"), ("essays", "Why us?"), ("sent", "Sent by the program"),
                       ("tests", "Essay Co"), ("problems", "No problems recorded"), ("resumes", "SWE.pdf"), ("progress", "1 of 2 requirements done"), ("settings", "Workday"),
                       ("home", "Where your jobs stand")):
        assert "Try again" not in go(page, view, text)
    assert HOSTILE in go(page, "jobs?group=ready", "2 jobs")
    assert HOSTILE in go(page, f"job/{site.jobs['Sent Co']}", "Your setup")
    page.locator("main img").scroll_into_view_if_needed()
    assert page.locator("main img").count() == 1 and page.locator("main img").evaluate("(i) => i.decode().then(() => i.naturalWidth)") == 1
    assert "run" != page.title()


def test_essays_are_apart_from_what_needs_you(page):
    page.locator("main", has_text="What needs you").wait_for()
    menu = page.locator("#menu")
    assert menu.locator("a[href='#/essays']").count() == 1 and menu.locator("a[href*='tab=essay']").count() == 0
    waiting = page.locator("section", has=page.get_by_role("heading", name="What needs you", exact=True)).inner_text()
    assert "essay" not in waiting.lower()
    assert "Essay Co" in go(page, "essays", "Why us?") and "Essay Co" in go(page, "jobs?group=essay", "Essay Co")
    assert "Essay Co" not in go(page, "needs?tab=check_inbox", "Inbox Co")


def test_old_addresses_lead_to_the_new_pages(page):
    for old, heading in (("overview", "Home"), ("submitted", "Sent"), ("held?kind=essay", "Essays"), ("needs?tab=essay", "Essays"), ("questions", "Questions"), ("nonsense", "Home")):
        page.evaluate("(h) => { location.hash = h }", f"#/{old}")
        page.get_by_role("heading", level=1, name=heading, exact=True).wait_for(timeout=5000)


def test_questions_come_one_at_a_time_and_a_legal_one_is_never_filled_in(page, site):
    ask = lambda label, options, value, source, company="Ready Co": approvals.propose(
        {"label": label, "kind": "radio", "options": options}, company, "Intern", site.jobs["Ready Co"], value, source)
    ask("Which office do you prefer?", ["Austin", "Boston"], "Austin", "model")
    ask("Are you legally authorized to work in the United States?", ["Yes", "No"], "Yes", "setup answers")
    go(page, "needs?tab=questions", "Question 1 of 2")
    texts = {}
    for _ in range(2):
        heading = page.locator(".needs-question").inner_text()
        texts[heading] = page.locator("main input:checked").count()
        assert page.locator(".needs-question").count() == 1
        page.get_by_role("button", name="Later").click()
    assert texts == {"Which office do you prefer?": 1, "Are you legally authorized to work in the United States?": 0}
    assert len(approvals.pending()) == 2   # putting a question off changes nothing


def test_a_question_is_answered_on_the_page(page, site):
    label = "Which office do you prefer?"
    approvals.propose({"label": label, "kind": "radio", "options": ["Austin", "Boston"]}, "Ready Co", "Intern", site.jobs["Ready Co"], "", "none")
    go(page, "needs?tab=questions", label)
    page.get_by_label("Boston").check()
    save = page.get_by_role("button", name="Save and next")
    save.click()
    page.locator(".note.bad", has_text="use this answer again").wait_for()   # how widely it may be used isn't chosen yet
    assert len(approvals.pending()) == 1
    page.get_by_label("Only for Ready Co").check()
    save.click()
    page.get_by_role("heading", name="All done, thank you").wait_for()
    assert approvals.pending() == []
    assert [(a["value"], a["scope"]) for a in json.loads((config.DATA_DIR / "approved.json").read_text())["items"]] == [("Boston", "company")]


def test_search_finds_jobs_while_typing_and_back_brings_the_list_again(page, site):
    go(page, "jobs", "5 jobs")
    page.get_by_label("Search company, title or place").press_sequentially("sent")
    page.locator("main", has_text="1 job").get_by_role("link", name="Sent Co intern", exact=True).wait_for()
    page.locator(".jobs .job").nth(1).wait_for(state="detached")
    assert page.evaluate("location.hash") == "#/jobs?q=sent"
    page.get_by_role("link", name="Sent Co intern", exact=True).click()
    page.get_by_role("heading", level=1, name="Sent Co intern").wait_for()
    page.go_back()
    page.get_by_role("heading", level=1, name="All jobs").wait_for()
    assert page.get_by_label("Search company, title or place").input_value() == "sent" and page.locator(".jobs .job").count() == 1


def test_the_workday_password_is_saved_and_never_shown(page, site):
    go(page, "settings", "No password yet")
    form = page.locator("section", has=page.get_by_role("heading", name="Workday"))
    form.get_by_label("Email", exact=True).fill("alex@example.com")
    form.get_by_label("New password").fill(PASSWORD)
    form.get_by_label("Type it again").fill(PASSWORD)
    form.get_by_role("button", name="Save Workday settings").click()
    form.get_by_text("Workday settings saved.").wait_for()
    assert accounts._workday() == ("alex@example.com", PASSWORD) and accounts.read()["workday"]["create_accounts"] is False
    assert "Password saved" in form.inner_text()
    assert page.evaluate("[...document.querySelectorAll('input')].every((i) => i.type !== 'password' || i.value === '')")
    page.reload()
    page.locator("main", has_text="Password saved").wait_for()
    assert PASSWORD not in page.content() and PASSWORD not in page.evaluate("fetch('/api/settings').then((r) => r.text())")


def test_a_job_that_may_be_sent_already_is_not_queued_with_one_click(page, site):
    go(page, f"job/{site.jobs['Inbox Co']}", "Put back in the queue")
    assert page.locator("main button").all_inner_texts()[0] == "It was sent"   # deciding comes before anything else
    page.get_by_role("button", name="Put back in the queue").click()
    page.get_by_text("may already have been sent. Check your inbox first").wait_for()
    db = DB(config.DB_PATH)
    assert db.get(site.jobs["Inbox Co"])["stage"] == "manual"
    page.get_by_role("button", name="Yes, it was not sent").click()
    page.locator("main .note", has_text="Put back in the queue").wait_for()
    assert db.get(site.jobs["Inbox Co"])["stage"] == "eligible"
    db.close()


def test_nothing_on_a_job_page_submits(page, site, monkeypatch):
    started = []
    monkeypatch.setattr(runs, "start_dry_run", lambda *a: started.append(a))
    go(page, f"job/{site.jobs['Ready Co']}", "Record a decision")
    names = page.locator("main button").all_inner_texts()
    assert names == ["Try a practice run", "I applied myself", "Put back in the queue", "Do this one next", "Never apply"]
    page.get_by_role("button", name="Try a practice run").click()
    page.get_by_text("Practice run started").wait_for()
    assert started == [(site.jobs["Ready Co"], False, "Ready Co: Ready Co intern")]


@pytest.fixture
def fake_runs(monkeypatch):
    """The background runs as the page sees them; nothing is ever started."""
    state = {"running": False, "kind": "", "title": "", "started": "", "exit": None, "stopping": False, "log": []}
    calls = []

    def began(kind, title):
        state.update(running=True, kind=kind, title=title, started="2026-01-01T10:00:00+00:00", exit=None, stopping=False,
                     log=["Filling: Email", HOSTILE])

    def start_run(real, show, resume, most):
        calls.append(("start", real, show, resume, most))
        began("run", "Real run" if real else "Practice run")

    def ask_stop():
        calls.append(("stop",))
        state["stopping"] = True

    def force_stop():
        calls.append(("force",))
        state.update(running=False, stopping=True, exit=-15)

    monkeypatch.setattr(runs, "status", lambda: dict(state))
    monkeypatch.setattr(runs, "start_run", start_run)
    monkeypatch.setattr(runs, "start_dry_run", lambda job, show, title: calls.append(("dry", job)) or began("dry_run", title))
    monkeypatch.setattr(runs, "ask_stop", ask_stop)
    monkeypatch.setattr(runs, "force_stop", force_stop)
    return state, calls


def test_a_run_is_started_and_stopped_from_home(page, fake_runs):
    state, calls = fake_runs
    panel = page.locator("section", has=page.get_by_role("heading", name="Run the program"))
    assert panel.get_by_label("Practice", exact=False).first.is_checked()
    assert panel.get_by_label("How many applications").input_value() == "5"
    panel.get_by_label("How many applications").fill("lots")
    panel.get_by_role("button", name="Start", exact=True).click()
    panel.get_by_text("Enter a whole number").wait_for()
    panel.get_by_label("How many applications").fill("3")
    panel.get_by_label("Real Sends").check()
    panel.get_by_role("button", name="Start", exact=True).click()
    panel.get_by_text("clicks Submit and sends up to 3 applications").wait_for()
    assert calls == []   # a real run asks first
    panel.get_by_role("button", name="Cancel").click()
    panel.get_by_label("Practice Forms").check()
    panel.get_by_label("Show the browser window").check()
    panel.get_by_role("button", name="Start", exact=True).click()
    log = panel.locator("pre.log")
    log.wait_for()
    assert calls == [("start", False, True, False, 3)]
    assert log.inner_text() == f"Filling: Email\n{HOSTILE}" and page.locator("main img").count() == 0
    page.get_by_text("A practice run is going.").wait_for()
    panel.get_by_role("button", name="Stop", exact=True).click()
    panel.get_by_text("Stopping at the next safe point…").wait_for()
    panel.get_by_role("button", name="Stop at once").click()
    panel.get_by_text("Check your inbox list").wait_for()
    assert calls[-1] == ("stop",)
    panel.get_by_role("button", name="Yes, stop at once").click()
    page.locator("#announce", has_text="The run was stopped.").wait_for()
    panel.get_by_role("button", name="Start", exact=True).wait_for()
    assert calls[-1] == ("force",) and panel.locator("details").filter(has=page.locator("pre.log")).get_attribute("open") is None   # kept, folded


def test_an_unfinished_run_is_continued_or_started_over(page, fake_runs):
    state, calls = fake_runs
    db = DB(config.DB_PATH)
    run = db.start_run("submit", 4)
    db.run_job(run, "a", True, True)
    db.run_job(run, "b", False)
    db.set_run(run, "stopped")
    db.close()
    page.reload()
    page.get_by_text("The last real run was stopped: 1 finished, 1 not finished.").wait_for()
    for name, said, call in (("Continue where it stopped", "up to 3 more applications", ("start", True, False, True, None)),
                             ("Start over", "up to 5 applications", ("start", True, False, False, 5))):
        page.get_by_role("button", name=name).click()
        page.get_by_text(said).wait_for()
        assert calls[-1:] != [call]
        page.get_by_role("button", name="Yes, send applications").click()
        page.get_by_text("A real run is going").wait_for()
        assert calls[-1] == call
        state.update(running=False, exit=0)
        page.get_by_role("button", name=name).wait_for()


@pytest.mark.parametrize("kind", ["dry_run", "run"])
def test_a_run_that_crashed_is_not_announced_as_finished(page, site, fake_runs, kind):
    state, calls = fake_runs
    if kind == "run":
        page.get_by_role("button", name="Start", exact=True).click()
        page.get_by_text("A practice run is going.").wait_for()
    else:
        go(page, f"job/{site.jobs['Ready Co']}", "Record a decision")
        page.get_by_role("button", name="Try a practice run").click()
        page.get_by_text("Practice run started").wait_for()
    state.update(running=False, exit=1, log=["Browser crashed"])
    page.locator("#announce", has_text="stopped with an error").wait_for()
    main = page.locator("main")
    main.get_by_text("stopped with an error", exact=False).first.wait_for()
    main.locator("pre.log", has_text="Browser crashed").wait_for()
    assert main.get_by_role("link", name="See Problems").count() == 1
    assert "has finished" not in main.inner_text() + page.locator("#announce").inner_text()


def test_problems_are_listed_with_details_to_copy(page, site):
    row = {"id": site.jobs["Ready Co"], "company": HOSTILE, "title": "Intern", "resume": "SWE", "ats": "ashby", "url": "https://jobs.ashbyhq.com/x/1"}
    for _ in range(2):
        problems.save({**row, "id": row["id"] + "x" * _}, "dry_run", "unfinished", HOSTILE, None, doing="Filling: Email",
                      trail=["Page 1: 2 question(s)"], page={"fields": [{"question": HOSTILE, "kind": "text", "required": True, "filled": False, "choices": 0}]},
                      error=RuntimeError("boom"))
    text = go(page, "problems", "Seen 2 times")
    assert HOSTILE in text and "Not finished" in text and "Filling: Email" in text
    page.locator("#menu a", has_text="Problems").locator(".badge", has_text="2").wait_for()
    first = page.locator("main section").first
    first.get_by_text("Details").click()
    first.get_by_label("Steps").wait_for()
    first.get_by_role("button", name="Copy report").click()
    first.locator(".note", has_text="Report").wait_for()
    assert "RuntimeError: boom" in first.inner_text() and page.locator("main img").count() == 0 and page.title() != "run"


def test_the_classifier_test_page_marks_an_answer(page):
    from jobagent import classifier_log
    row = {"id": "greenhouse:77", "company": "Log Co", "title": "Intern", "locations": "[]"}
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    classifier_log.record([{"label": HOSTILE, "kind": "radio", "options": ["Blue", "Red"]}, {"label": "Favourite bird?", "kind": "text"}], row)
    ident = classifier_log.entries()["questions"][-1]["id"]
    approvals._write(classifier_log.ANSWERS, [{"id": ident, "value": "Blue", "sure": 0.92}])
    text = go(page, "classifier", "Blue")
    assert "92% sure" in text and "Log Co" in text and page.title() != "run"
    page.get_by_label("If it's wrong, the right answer (optional)").first.fill("Red")
    page.get_by_role("button", name="Wrong", exact=True).click()
    page.locator("main", has_text="0.0% right").wait_for(timeout=5000)
    assert classifier_log.entries()["questions"][-1]["mark"] == {"right": False, "answer": "Red"}
