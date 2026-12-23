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
    page.evaluate("(h) => { location.hash = h }", f"#/{view}")
    page.locator("main", has_text=text).wait_for(timeout=5000)
    return page.locator("main").inner_text()


def test_every_section_opens_and_hostile_text_stays_text(page, site):
    page.locator("main", has_text="Ready to apply").wait_for()
    assert "key=" not in page.url
    for view, text in (("jobs", "5 jobs"), ("held", "Check your inbox"), ("submitted", "Sent automatically (1)"), ("questions", "Why us?"),
                       ("tests", "Essay Co"), ("resumes", "materials/SWE.pdf"), ("progress", "1 of 2 done"), ("settings", "Workday"),
                       ("overview", "Latest activity")):
        assert "Something went wrong" not in go(page, view, text)
    assert HOSTILE in go(page, "jobs?group=ready", "2 jobs")
    assert HOSTILE in go(page, f"job/{site.jobs['Sent Co']}", "your setup")
    assert page.locator("main img").count() == 1 and page.locator("main img").evaluate("(i) => i.decode().then(() => i.naturalWidth)") == 1
    assert "run" != page.title()


def test_a_question_is_answered_on_the_page(page, site):
    label = "Which office do you prefer?"
    approvals.propose({"label": label, "kind": "radio", "options": ["Austin", "Boston"]}, "Ready Co", "Intern", site.jobs["Ready Co"], "", "none")
    go(page, "questions", label)
    save = page.get_by_role("button", name="Save answer")
    page.get_by_label("Boston").check()
    assert save.is_disabled()   # how widely it may be used isn't chosen yet
    page.get_by_label("This company").check()
    save.click()
    page.get_by_text("Done. No questions are waiting.").wait_for()
    assert approvals.pending() == []
    assert [(a["value"], a["scope"]) for a in json.loads((config.DATA_DIR / "approved.json").read_text())["items"]] == [("Boston", "company")]


def test_the_workday_password_is_saved_and_never_shown(page, site):
    go(page, "settings", "No password is saved yet")
    form = page.locator("section", has=page.get_by_role("heading", name="Workday"))
    form.get_by_label("Email").fill("alex@example.com")
    form.get_by_label("New password", exact=True).fill(PASSWORD)
    form.get_by_label("New password again").fill(PASSWORD)
    form.get_by_role("button", name="Save Workday settings").click()
    form.get_by_text("Workday settings saved.").wait_for()
    assert accounts._workday() == ("alex@example.com", PASSWORD) and accounts.read()["workday"]["create_accounts"] is False
    assert "A password is saved" in form.inner_text()
    assert page.evaluate("[...document.querySelectorAll('input')].every((i) => i.type !== 'password' || i.value === '')")
    page.reload()
    page.locator("main", has_text="A password is saved").wait_for()
    assert PASSWORD not in page.content() and PASSWORD not in page.evaluate("fetch('/api/settings').then((r) => r.text())")


def test_a_job_that_may_be_sent_already_is_not_queued_with_one_click(page, site):
    go(page, f"job/{site.jobs['Inbox Co']}", "Put back in the queue")
    page.get_by_role("button", name="Put back in the queue").click()
    page.get_by_text("may already have been sent").wait_for()
    db = DB(config.DB_PATH)
    assert db.get(site.jobs["Inbox Co"])["stage"] == "manual"
    page.get_by_role("button", name="Yes, it was not sent").click()
    page.locator("main .note", has_text="Put back in the queue").wait_for()
    assert db.get(site.jobs["Inbox Co"])["stage"] == "eligible"
    db.close()


def test_nothing_on_a_job_page_submits(page, site, monkeypatch):
    started = []
    monkeypatch.setattr(runs, "start_dry_run", lambda *a: started.append(a))
    go(page, f"job/{site.jobs['Ready Co']}", "What you can do")
    names = page.locator("main button").all_inner_texts()
    assert names == ["Dry run", "Put back in the queue", "Make it next in line", "Skip for good", "I applied by hand"]
    page.get_by_role("button", name="Dry run").click()
    page.get_by_text("Dry run started").wait_for()
    assert started == [(site.jobs["Ready Co"], False, "Ready Co: Ready Co intern")]
