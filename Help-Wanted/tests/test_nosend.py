"""A dry run lets a page load and look things up, but nothing typed or uploaded leaves the computer."""
import pytest

from jobagent import config
from jobagent.apply import browser, nosend

WORDS = ["alex@example.com", "5550100199", "123 main st"]
ASHBY = "https://jobs.ashbyhq.com/api/non-user-graphql?op=x"
QUERY = b'{"query": "query ApiJobPosting($id: ID!) { jobPosting { id } }"}'


@pytest.mark.parametrize("method, url, body", [
    ("GET", "https://job-boards.greenhouse.io/acme/jobs/1", None), ("GET", "https://fonts.example/x.woff", None),
    ("GET", "data:text/plain,x", None), ("POST", ASHBY, QUERY)])
def test_loading_a_page_is_allowed(method, url, body):
    assert nosend.refusal(method, url, body, WORDS) == ""


@pytest.mark.parametrize("method, url, body", [
    ("POST", ASHBY, b'{"query": "mutation ApiSetFormValue { x }"}'), ("POST", ASHBY, b'{"query": "query A{a} mutation B{b}"}'),
    ("POST", ASHBY, b'[{"query": "query A{a}"}]'), ("POST", ASHBY, b"\x8b\x00"), ("POST", ASHBY, None),
    ("POST", ASHBY, b'{"query": "query A{a}", "variables": {"q": "Alex@Example.com"}}'),
    ("POST", ASHBY.replace("ashbyhq.com", "ashbyhq.com.evil.example"), QUERY),
    ("POST", "https://job-boards.greenhouse.io/acme/jobs/1", b"a=1"), ("PUT", "https://files.example/up", b"x"),
    ("GET", "https://check.example/?email=alex%40example.com", None), ("GET", "https://x.example/?p=5550100199", None),
    ("GET", "https://x.example/?a=123+Main+St", None), ("GET", "http://job-boards.greenhouse.io/", None),
    ("POST", "https://acme.wd1.myworkdayjobs.com/save", b"a=1"), ("DELETE", "https://job-boards.greenhouse.io/x", None)])
def test_form_data_is_held_back(method, url, body):
    assert nosend.refusal(method, url, body, WORDS)


def test_workday_only_when_dry_runs_may_sign_in():
    step = ("POST", "https://acme.wd1.myworkdayjobs.com/save", b"a=1", WORDS)
    assert nosend.refusal(*step) and not nosend.refusal(*step, workday=True)
    assert nosend.refusal("POST", "https://elsewhere.example/save", b"a=1", WORDS, workday=True)


PAGE = """<form method=post action=/submit><input id=n><input type=file id=f></form><script>
n.oninput = () => { fetch('/api/non-user-graphql?op=ApiSetFormValue', {method: 'POST', body: JSON.stringify({query: 'mutation S{s}', v: n.value})});
  navigator.sendBeacon('/beacon', n.value); fetch('/lookup?q=' + encodeURIComponent(n.value)); };
f.onchange = () => fetch('/upload', {method: 'PUT', body: f.files[0]});
try { new WebSocket('wss://jobs.ashbyhq.com/live').onopen = (e) => e.target.send('x'); } catch (e) {}
</script>"""


@pytest.mark.parametrize("sends", [False, True])
def test_a_page_that_saves_while_you_type(tmp_path, monkeypatch, sends):
    out, install = [], nosend.install

    def network(route):   # stands in for the internet
        r = route.request
        out.append((r.method, r.url.split("ashbyhq.com")[1][:7]))
        route.fulfill(content_type="text/html", body=PAGE if r.url.endswith("/job") else "{}")

    def under(context, *a):
        context.route("**/*", network)
        return install(context, *a)
    monkeypatch.setattr(nosend, "install", under)
    with browser.BrowserSession(tmp_path / "p", sends=sends) as session:
        if sends:
            session.context.route("**/*", network)
        page = session.new_page()
        page.goto("https://jobs.ashbyhq.com/job")
        page.fill("#n", config.profile()["contact"]["email"])
        page.set_input_files("#f", {"name": "r.pdf", "mimeType": "application/pdf", "buffer": b"resume"})
        page.wait_for_timeout(300)
        page.evaluate("document.forms[0].submit()")
        page.wait_for_timeout(300)
    left = [x for x in out if x != ("GET", "/job") and x != ("GET", "/favico")]
    if sends:
        assert {m for m, _ in left} == {"POST", "PUT", "GET"}      # a real submission works as before
    else:
        assert left == [] and len(session.stopped) >= 5
