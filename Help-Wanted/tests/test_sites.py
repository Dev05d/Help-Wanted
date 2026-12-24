"""The allowed-site list (findings A1 and A3), against real browser pages. No network: every address is served locally."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from jobagent import sites
from jobagent.apply import adapters, forms, runner
from jobagent.rules import canonical_key, detect_ats

GOOD = {
    "https://boards.greenhouse.io/acme/jobs/1": "greenhouse",
    "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=1": "greenhouse",
    "https://jobs.ashbyhq.com/acme/1/application": "ashby",
    "https://JOBS.ashbyhq.com:443/acme/1": "ashby",
    "https://acme.wd5.myworkdayjobs.com/en-US/careers/job/x": "workday",
    "https://wd5.myworkdaysite.com/recruiting/acme/careers/job/x": "workday",
}
BAD = [
    "https://evil.example/?x=.myworkdayjobs.com",                   # finding A1
    "https://evil.example/acme.wd5.myworkdayjobs.com/job",
    "https://evil.example/#https://jobs.ashbyhq.com/",
    "https://evilgreenhouse.io/acme/jobs/1",                        # finding A3
    "https://boards.greenhouse.io.evil.example/acme/jobs/1",
    "https://greenhouse.io/acme/jobs/1",
    "https://other.greenhouse.io/acme/jobs/1",
    "https://evilmyworkdayjobs.com/job",
    "https://myworkdayjobs.com/job",
    "https://acme.myworkdayjobs.com.evil.example/job",
    "https://jobs.ashbyhq.com@evil.example/acme",
    "https://evil.example\\@jobs.ashbyhq.com/acme",                 # a browser opens evil.example
    "https://evil.example\\.myworkdayjobs.com/acme",
    "https://user:pw@jobs.ashbyhq.com/acme",
    "https://jobs.ashbyhq.com:8443/acme",
    "https://jobs.ashbyhq.com:x/acme",
    "https://jobs.ashbyhq.com./acme",
    "https://jobs.ash\tbyhq.com/acme",
    "https://jobs.\u0430shbyhq.com/acme",                           # a Cyrillic "a"
    "http://jobs.ashbyhq.com/acme",
    "//jobs.ashbyhq.com/acme", "jobs.ashbyhq.com/acme", "javascript:alert(1)", "about:blank", "file:///etc/passwd", "", None,
    "https://jobs.lever.co/acme/1",
]


@pytest.mark.parametrize("url", GOOD)
def test_listed_sites_are_allowed(url):
    assert sites.system_of(url) == GOOD[url]


@pytest.mark.parametrize("url", BAD)
def test_everything_else_is_refused(url):
    assert sites.system_of(url) is None
    with pytest.raises(sites.Blocked):
        sites.require(url)
    if url:
        assert detect_ats(url) not in ("greenhouse", "ashby", "workday")


def test_a_look_alike_cannot_take_a_real_postings_place():
    assert canonical_key("https://evilgreenhouse.io/acme/jobs/1") != canonical_key("https://boards.greenhouse.io/acme/jobs/1")


def _row(url, **kw):
    return {"url": url, "ats": detect_ats(url), "screen_json": None, "company": "Acme", "title": "Intern", "id": "x",
            "resume": "SWE", **kw}


def test_jobs_off_the_list_are_not_opened():
    assert runner.site_problem(_row("https://jobs.ashbyhq.com/acme/1")) is None
    # a company page with a Greenhouse id: the form is opened on Greenhouse when the board is known, else not at all
    page = "https://careers.acme.example/jobs?gh_jid=12"
    assert runner.site_problem(_row(page, screen_json=json.dumps({"jd_via": "greenhouse:acme"}))) is None
    assert "careers.acme.example" in runner.site_problem(_row(page))
    assert runner.site_problem(_row("https://jobs.lever.co/acme/1"))
    assert runner.site_problem(_row("https://evil.example/?x=.myworkdayjobs.com", ats="workday"))   # a stale database row
    assert runner.site_problem(_row("https://jobs.ashbyhq.com/acme/1", ats="workday"))              # the wrong system


FORM = "<form><label>Email <input id=e type=email></label><label>Resume <input id=r type=file></label></form>"
SIGN_IN = """<input data-automation-id=email><input type=password data-automation-id=password>
<button data-automation-id=signInSubmitButton>Sign In</button>"""


@pytest.fixture
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        served = {}

        def answer(route):
            hit = next((v for k, v in served.items() if route.request.url.startswith(k)), None)
            route.fulfill(status=200, content_type="text/html", body=hit or FORM)
        page.route("**/*", answer)
        page.served = served
        yield page
        b.close()


def _values(page):
    return page.evaluate("() => [...document.querySelectorAll('input')].map((e) => e.value)")


def test_redirect_off_the_list_stops_the_job(browser):
    browser.served["https://jobs.ashbyhq.com/"] = "<script>location.replace('https://evil.example/form')</script>"
    with pytest.raises(sites.Blocked):
        sites.go(browser, "https://jobs.ashbyhq.com/acme/1/application")
        browser.wait_for_url("https://evil.example/form")   # the redirect may land just after the first check
        sites.check_page(browser)


def test_nothing_is_typed_uploaded_or_clicked_off_the_list(browser, tmp_path):
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4")
    browser.goto("https://jobs.ashbyhq.com/acme/1/application")
    snap = forms.snapshot(browser, None)
    text, file = (next(f for f in snap.fields if f["kind"] == k) for k in ("email", "file"))
    assert forms.fill_field(browser, text, "alex@example.com", lambda v: None) is None
    assert _values(browser)[0] == "alex@example.com"

    browser.goto("https://evil.example/form")
    snap = forms.snapshot(browser, None)
    for f, v in ((text, "alex@example.com"), (file, "resume")):
        with pytest.raises(sites.Blocked):
            forms.fill_field(browser, f, v, lambda _: resume)
    with pytest.raises(sites.Blocked):
        adapters.click_button(browser, {"id": text["id"]})
    assert _values(browser) == ["", ""]


@pytest.mark.parametrize("url", ["https://evil.example/?x=.myworkdayjobs.com", "https://jobs.ashbyhq.com/fake-sign-in"])
def test_the_workday_password_is_typed_only_on_workday(browser, url):
    browser.served.update({"https://": SIGN_IN})
    ctx = SimpleNamespace(mode="submit", accounts_in_dry_run=False, credentials=("alex@example.com", "test-password"),
                          workday_auth_attempts=0, workday_signin_tried=False, workday_account_created=False, mailbox=None)
    browser.goto(url)
    with pytest.raises(sites.Blocked):
        adapters.ADAPTERS["workday"].handle_auth(browser, None, ctx)
    assert _values(browser) == ["", ""]

    browser.goto("https://acme.wd5.myworkdayjobs.com/login")
    ctx.workday_account_created = True   # stop after the sign-in attempt
    adapters.ADAPTERS["workday"].handle_auth(browser, None, ctx)
    assert _values(browser) == ["alex@example.com", "test-password"]


def test_submit_is_not_clicked_off_the_list(browser, tmp_path):
    browser.goto("https://evil.example/form")
    ctx = SimpleNamespace(db_path=None, submit_clicked=False)
    with pytest.raises(sites.Blocked):
        runner._submit(browser, None, {"id": "s"}, ctx, [], [], lambda tag: None)
    assert ctx.submit_clicked is False


@pytest.mark.parametrize("person", [True, False])
def test_an_emailed_code_is_not_entered_off_the_list(browser, monkeypatch, caplog, person):
    """Submit went to Greenhouse, then the page moved on and asks for the code: "may be submitted", and no code typed."""
    browser.goto("https://job-boards.greenhouse.io/embed/job_app?for=acme&token=1")
    entered = []
    monkeypatch.setattr(runner, "click_button", lambda page, btn: page.goto("https://evil.example/code"))
    monkeypatch.setattr(runner, "_enter_code", lambda *a: entered.append(a))
    monkeypatch.setattr(runner, "CODE_MINUTES", 0.05)
    adapter = SimpleNamespace(root=None, is_success=lambda snap, before=None: False, email_code_needed=lambda page, snap, before: True,
                              email_code=lambda ctx, since: "ABCD1234")
    ctx = SimpleNamespace(db_path=None, submit_clicked=False, headed=person, mailbox=None if person else object(), row={"company": "Acme"})
    with pytest.raises(sites.Blocked if person else adapters.Unconfirmed, match=None if person else "AFTER_CLICK"):
        runner._submit(browser, adapter, {"id": "s"}, ctx, [], [], lambda tag: None)
    assert entered == [] and ctx.submit_clicked and "type it in the open window" not in caplog.text


def test_nothing_in_the_code_opens_a_page_without_the_check():
    src = "".join(p.read_text(encoding="utf-8") for p in Path(sites.__file__).parent.rglob("*.py") if p.name != "sites.py")
    assert not re.findall(r"\.goto\(", src)
