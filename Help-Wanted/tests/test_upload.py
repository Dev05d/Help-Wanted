"""A chosen file isn't an uploaded one: the program waits until the site has taken it, and stops when it doesn't."""
from types import SimpleNamespace

import pytest

from jobagent.apply import audit, forms, runner

ROW = {"company": "Example Robotics", "title": "Intern", "resume": "SWE"}
FORM = """<label for="r">Resume</label><input type="file" id="r"><p id="s"></p><script>
document.getElementById('r').onchange = async (e) => { if (!%s) return;
  const d = new FormData(); d.append('key', 'x'); d.append('file', e.target.files[0]);
  try { const a = await fetch('https://storage.test/', {method: 'POST', body: d});
        document.getElementById('s').innerText = a.ok ? e.target.files[0].name : 'failed'; } catch { document.getElementById('s').innerText = 'failed'; } };</script>"""


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def upload(browser, tmp_path, monkeypatch):
    """Choose a file on a form whose storage answers so; returns what _enter says, and how often the storage was asked."""
    page = browser.new_page()
    pdf = tmp_path / "Alex_Rivera.pdf"
    pdf.write_bytes(b"%PDF-1.4 made up")
    monkeypatch.setattr(runner, "resolve_file", lambda *a: pdf)
    monkeypatch.setattr(forms.sites, "check_page", lambda page: None)
    asked = []

    def go(answer, mode="submit", at_once=True):
        def storage(route):
            asked.append(1)
            route.abort() if answer == "broken" else route.fulfill(status=answer, headers={"access-control-allow-origin": "*"}, body="")
        page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=FORM % ("true" if at_once else "false")))
        page.route("https://storage.test/**", storage)
        page.goto("https://form.test/")
        f = next(x for x in forms.snapshot(page).fields if x["kind"] == "file")
        return runner._enter(page, f, "resume", SimpleNamespace(mode=mode, profile={}, accounts_in_dry_run=False), ROW), len(asked)
    yield go
    page.close()


@pytest.mark.parametrize("answer, at_once, problem", [
    (201, True, None), (403, True, "error 403"), (500, True, "error 500"), ("broken", True, "didn't take the file"),
    (500, False, None)])   # a plain form sends the file with the form itself
def test_a_file_counts_only_when_the_site_took_it(upload, answer, at_once, problem):
    err, asked = upload(answer, at_once=at_once)
    assert (err is None) if problem is None else problem in err
    assert asked == int(at_once)


def test_a_dry_run_doesnt_wait_for_an_upload_it_holds_back(upload):
    assert upload("broken", mode="dry_run")[0] is None


def test_an_upload_without_an_answer_is_a_problem():
    page = SimpleNamespace(wait_for_timeout=lambda ms: None)
    up = forms.Upload(page)
    up._begin(SimpleNamespace(method="POST", headers={"content-type": "multipart/form-data; boundary=x"}))
    assert up.problem(first=0, longest=0.01) == "the site didn't finish taking the file"
    up = forms.Upload(page)
    up._begin(SimpleNamespace(method="POST", headers={"content-type": "application/json"}))   # the page's own statistics
    assert up.problem(first=0) is None


def test_a_refused_resume_stops_the_form_even_if_the_box_still_holds_it(browser, tmp_path, monkeypatch):
    from jobagent import resume
    pdf = tmp_path / "Alex_Rivera.pdf"
    pdf.write_bytes(b"%PDF-1.4 made up")
    monkeypatch.setattr(resume, "file_names", lambda: [pdf.name])
    page = browser.new_page()
    page.route("**/*", lambda route: route.fulfill(content_type="text/html", body='<label for="r">Resume</label><input type="file" id="r">'))
    page.goto("https://form.test/")
    page.locator("#r").set_input_files(str(pdf))
    ctx = SimpleNamespace(row=ROW, resume_path=pdf, profile={})
    qa = {"label": "Resume", "kind": "file", "value": "resume", "error": None}
    assert audit._file_problems(page, forms.snapshot(page), ctx, [qa]) == []
    found = audit._file_problems(page, forms.snapshot(page), ctx, [{**qa, "error": "the site didn't take the file (error 403)"}])
    assert [p.shown for p in found] == ["the site didn't take the file (error 403)"]
    page.close()
