"""The whole front end in a real browser: server, data and pages together, with a made-up applicant and jobs."""
import json
import shutil
import threading
import time

import pytest

from jobagent import approvals, config, reasons, resume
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
    for view, text in (("jobs", "5 jobs"), ("needs?tab=check_inbox", "Inbox Co"), ("needs?tab=essay", "Why us?"), ("sent", "Sent by the program"),
                       ("tests", "Essay Co"), ("resumes", "SWE.pdf"), ("progress", "1 of 2 requirements done"), ("settings", "Workday"),
                       ("home", "Where your jobs stand")):
        assert "Try again" not in go(page, view, text)
    assert HOSTILE in go(page, "jobs?group=ready", "2 jobs")
    assert HOSTILE in go(page, f"job/{site.jobs['Sent Co']}", "Your setup")
    page.locator("main img").scroll_into_view_if_needed()
    assert page.locator("main img").count() == 1 and page.locator("main img").evaluate("(i) => i.decode().then(() => i.naturalWidth)") == 1
    assert "run" != page.title()


def test_old_addresses_lead_to_the_new_pages(page):
    for old, heading in (("overview", "Home"), ("submitted", "Sent"), ("held?kind=essay", "Essays"), ("questions", "Questions"), ("nonsense", "Home")):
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
