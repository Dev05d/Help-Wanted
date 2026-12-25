"""One password for every Workday site: typed hidden in setup, and used to create accounts only where that was allowed."""
import getpass
import stat
import warnings
from types import SimpleNamespace

import pytest

from jobagent import config, interview
from jobagent.apply import adapters, runner

PASSWORD = "Quiet-Harbor-42x"   # made up for these tests
SITE = "https://acme.wd5.myworkdayjobs.com/apply"
# a stand-in for Workday's sign-in: accounts live in the page, and every password that is sent is counted
PAGE = """<body><h1 id="msg"></h1><div id="in">
  <input data-automation-id="email" id="e1"><input type="password" data-automation-id="password" id="p1">
  <button data-automation-id="signInSubmitButton" onclick="signIn()">Sign In</button>
  <button data-automation-id="createAccountLink" onclick="show('up')">Create Account</button></div>
 <div id="up" style="display:none">
  <input data-automation-id="email" id="e2"><input type="password" data-automation-id="password" id="p2">
  <input type="password" data-automation-id="verifyPassword" id="v2">
  <input type="checkbox" data-automation-id="createAccountCheckbox" id="terms"><input type="checkbox" id="news">
  <button data-automation-id="createAccountSubmitButton" onclick="create()">Create Account</button>
  <button data-automation-id="signInLink" onclick="show('in')">Sign In</button></div>
 <script>
  const how = "HOW"; window.sent = {signin: 0, create: 0, made: null, news: false};
  const at = (i) => document.getElementById(i), msg = (t) => { at('msg').textContent = t; };
  function show(which) { for (const d of ['in', 'up']) at(d).style.display = d === which ? '' : 'none'; }
  function signedIn() { show('none'); msg('My Information'); }
  function signIn() { sent.signin++;
    if (sent.made && sent.made[1] === at('p1').value && how !== 'signin-broken') signedIn(); else msg('Wrong email or password'); }
  function create() { sent.create++;
    if (at('p2').value !== at('v2').value || !at('terms').checked) return msg('Check the form');
    if (how === 'exists') return msg('An account with this email already exists');
    if (how === 'rules') return msg('Password must have 20 characters');
    sent.made = [at('e2').value, at('p2').value]; sent.news = at('news').checked;
    if (how === 'straight-in') signedIn(); else { msg(how === 'verify' ? 'Verify your email' : ''); show('in'); } }
 </script></body>"""


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser, monkeypatch):
    monkeypatch.setattr(adapters, "settle", lambda page, ms=0: None)
    p = browser.new_page()
    yield p
    p.close()


def sign_in(page, how, url=SITE, passes=6, **kw):
    """Runs the sign-in step as the runner does, page after page; returns what the fake site saw."""
    page.route("**/*", lambda route: route.fulfill(body=PAGE.replace("HOW", how), content_type="text/html"))
    page.goto(url)
    ctx = SimpleNamespace(**{**dict(mode="submit", accounts_in_dry_run=False, credentials=("alex@example.com", PASSWORD), mailbox=None,
                                    workday_auth_attempts=0, workday_signin_tried=False, workday_account_created=False,
                                    create_accounts=True), **kw})
    error = None
    try:
        for _ in range(passes):
            if not adapters.ADAPTERS["workday"].handle_auth(page, None, ctx):
                break
    except adapters.Blocked as e:
        error = str(e)
    return SimpleNamespace(error=error, inside=page.inner_text("#msg") == "My Information", **page.evaluate("window.sent"))


@pytest.mark.parametrize("how", ["ordinary", "straight-in"])
def test_an_account_is_created_and_then_used(page, how):
    got = sign_in(page, how)
    assert got.inside and got.error is None and got.create == 1 and got.made == ["alex@example.com", PASSWORD]
    assert got.news is False   # only the account's own terms are accepted


def test_the_activation_email_is_used(page, monkeypatch):
    asked = []
    monkeypatch.setattr(adapters.ADAPTERS["workday"], "_verify_via_email", lambda page, ctx: asked.append(1))
    got = sign_in(page, "verify")
    assert got.inside and got.create == 1 and asked


def test_a_refused_first_sign_in_waits_for_the_activation_email(page, monkeypatch):
    seen = []

    def verify(page, ctx):
        seen.append(page.evaluate("window.sent.signin"))
        ctx.workday_verified = True
    monkeypatch.setattr(adapters.ADAPTERS["workday"], "_verify_via_email", verify)
    got = sign_in(page, "signin-broken", mailbox=object())
    assert seen == [2] and got.create == 1 and got.signin == 3   # once before the account, once after, once after the email
    assert not got.inside and "signing in to it failed" in got.error


@pytest.mark.parametrize("how, says", [("exists", "already has an account"), ("rules", "didn't accept the new account"),
                                       ("signin-broken", "signing in to it failed")])
def test_a_refusal_stops_the_job_and_no_password_is_tried_again(page, how, says, monkeypatch):
    monkeypatch.setattr(page, "wait_for_timeout", lambda ms: None)
    got = sign_in(page, how)
    assert not got.inside and says in got.error and got.create == 1 and got.signin <= 2
    assert PASSWORD not in got.error


def test_nothing_is_created_without_permission_or_in_an_ordinary_dry_run(page):
    got = sign_in(page, "ordinary", create_accounts=False)
    assert got.create == 0 and "needs an account" in got.error
    got = sign_in(page, "ordinary", mode="dry_run")
    assert (got.create, got.signin) == (0, 0) and "don't sign in" in got.error


def test_the_password_goes_to_workday_only(page):
    got = sign_in(page, "ordinary", url="https://jobs.ashbyhq.com/acme/1/application")
    assert (got.create, got.signin) == (0, 0) and got.error
    assert page.evaluate("[p1.value, p2.value, v2.value]") == ["", "", ""]


@pytest.fixture
def setup(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "profile", lambda: {"contact": {"email": "alex@example.net"}})
    path = tmp_path / "credentials.txt"

    def run(typed, hidden):
        typed, hidden = iter(typed), iter(hidden)
        monkeypatch.setattr("builtins.input", lambda prompt: next(typed))
        monkeypatch.setattr(getpass, "getpass", lambda prompt: next(hidden))
        interview.run(only_workday=True)
        return capsys.readouterr().out
    return path, run


def test_setup_saves_the_password_privately_and_never_shows_it(setup):
    path, run = setup
    path.write_text("my own note\nemail: old@example.com\npassword: old-one\n")
    out = run(["", "maybe", "yes"], [PASSWORD, PASSWORD])
    assert runner.read_credentials(path) == ("alex@example.net", PASSWORD) and runner.may_create_accounts(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and PASSWORD not in out
    assert "my own note" in path.read_text() and "old" not in path.read_text()


def test_setup_asks_again_until_the_password_is_good_and_typed_twice(setup):
    path, run = setup
    run(["alex@example.net", "no"], ["short1A!", "no-capital-or-digit", "Has a space 12!", "xx-Alex-1234567", PASSWORD, "other", PASSWORD, PASSWORD])
    assert runner.read_credentials(path)[1] == PASSWORD and not runner.may_create_accounts(path)


def test_stopping_changes_nothing(setup):
    path, run = setup
    path.write_text("email: old@example.com\npassword: old-one\n")
    assert "Nothing was changed" in run(["quit"], [])
    assert path.read_text() == "email: old@example.com\npassword: old-one\n"


def test_a_window_that_would_show_the_password_is_refused(setup, monkeypatch):
    path, _ = setup

    def shown(prompt):
        warnings.warn("echo", getpass.GetPassWarning)
        return PASSWORD
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    monkeypatch.setattr(getpass, "getpass", shown)
    with pytest.raises(SystemExit, match="can't hide"):
        interview.run(only_workday=True)
    assert not path.exists()


@pytest.mark.parametrize("line, allowed", [("create accounts: yes", True), ("Create accounts : YES", True), ("create accounts: no", False),
                                           ("create accounts: yes if asked", False), ("# create accounts: yes", False), ("", False)])
def test_only_a_plain_yes_allows_new_accounts(tmp_path, line, allowed):
    path = tmp_path / "credentials.txt"
    assert not runner.may_create_accounts(path)
    path.write_text(f"email: a@example.com\npassword: x\n{line}\n")
    assert runner.may_create_accounts(path) is allowed


def test_the_password_is_not_in_the_contexts_printout():
    ctx = runner.ApplyContext(llm=None, profile={}, mode="submit", mailbox=None, credentials=("a@example.com", PASSWORD), shots_dir=None)
    assert PASSWORD not in repr(ctx)
