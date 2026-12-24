"""The local page's server: every security rule, the account settings and the background runs. Only this computer is used."""
import http.client
import json
import shutil
import stat
import sys
import threading
import time
import types

import pytest

import jobagent.ui
from jobagent import config, control, pipeline
from jobagent.ui import accounts, runs, server
from tests.conftest import REPO

APP_PASSWORD = "abcd efgh ijkl mnop"  # made up
WORKDAY_PASSWORD = "Made-up-Passw0rd!"  # made up


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    (tmp_path / "static").mkdir()
    for name in ("index.html", "style.css", "app.js"):
        (tmp_path / "static" / name).write_text(f"the {name}")
    (tmp_path / "secret.txt").write_text("not for the page")
    monkeypatch.setattr(server, "STATIC", tmp_path / "static")
    shutil.copyfile(REPO / "credentials.example.txt", tmp_path / "credentials.txt")
    shutil.copyfile(REPO / ".env.example", tmp_path / ".env")
    yield tmp_path
    runs.stop()


@pytest.fixture
def data(monkeypatch, home):
    fake = types.ModuleType("jobagent.ui.data")
    fake.calls = []
    for name in ("overview", "jobs", "job", "held", "submissions", "questions", "tests", "resumes", "progress",
                 "answer_question", "mark", "last_run", "problems", "problem"):
        setattr(fake, name, lambda *a, _name=name: fake.calls.append((_name, *a)) or {"from": _name})
    fake.job = lambda jid: fake.calls.append(("job", jid)) or {"from": "job", "job": {
        "id": jid, "company": "Acme", "title": "Intern", "system": "workday" if jid == "wd" else "ashby"}}
    (home / "resume.pdf").write_bytes(b"%PDF-fake")
    (home / "shot.png").write_bytes(b"PNG")
    fake.resume_file = lambda key: home / ("resume.pdf" if key == "SWE" else "secret.txt")
    fake.screenshot_file = lambda attempt, n: home / "shot.png"
    monkeypatch.setitem(sys.modules, "jobagent.ui.data", fake)
    monkeypatch.setattr(jobagent.ui, "data", fake, raising=False)
    return fake


@pytest.fixture
def web(data):
    s = server.make(0)
    threading.Thread(target=s.serve_forever, args=(0.05,), daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def send(web, method, path, body=None, headers=None, drop=()):
    """One request as the page would send it; `headers` changes some and `drop` leaves some out."""
    here = f"127.0.0.1:{web.server_port}"
    h = {"Host": here, "Cookie": f"help_wanted_{web.server_port}={web.key}"}
    if method == "POST":
        h |= {"Origin": f"http://{here}", "Content-Type": "application/json", "X-Help-Wanted": "1"}
        body = json.dumps({} if body is None else body) if not isinstance(body, str) else body
        h["Content-Length"] = str(len(body.encode()))
    h = {k: v for k, v in {**h, **(headers or {})}.items() if k not in drop}
    c = http.client.HTTPConnection("127.0.0.1", web.server_port, timeout=10)
    c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    for k, v in h.items():
        c.putheader(k, v)
    c.endheaders(body.encode() if body else None)
    r = c.getresponse()
    out = types.SimpleNamespace(status=r.status, headers=r.headers, body=r.read())
    c.close()
    return out


def error(response) -> str:
    return json.loads(response.body)["error"]


def secured(response):
    for name, value in server.HEADERS.items():
        assert response.headers[name] == value
    assert int(response.headers["Content-Length"]) == len(response.body)


def test_the_key_sets_a_cookie_and_redirects(web):
    r = send(web, "GET", f"/?key={web.key}", drop=("Cookie",))
    assert (r.status, r.headers["Location"]) == (302, "/")
    assert "HttpOnly" in r.headers["Set-Cookie"] and "SameSite=Strict" in r.headers["Set-Cookie"]
    assert web.url == f"http://127.0.0.1:{web.server_port}/?key={web.key}"
    assert web.server_address[0] == "127.0.0.1"
    secured(r)
    wrong = send(web, "GET", "/?key=wrong", drop=("Cookie",))
    assert wrong.status == 403 and "Set-Cookie" not in wrong.headers


@pytest.mark.parametrize("path", ["/", "/app.js", "/style.css", "/api/overview", "/files/resume?key=SWE"])
def test_everything_needs_the_cookie(web, data, path):
    for r in (send(web, "GET", path, drop=("Cookie",)),
              send(web, "GET", path, headers={"Cookie": f"help_wanted_{web.server_port}=wrong"})):
        assert r.status == 403
        secured(r)
    assert not data.calls
    r = send(web, "GET", path)
    assert r.status == 200
    secured(r)


@pytest.mark.parametrize("host", ["localhost:{port}", "evil.example", "127.0.0.1", "127.0.0.1:{port}.evil.example"])
def test_wrong_host(web, data, host):
    host = host.format(port=web.server_port)
    assert send(web, "GET", "/api/overview", headers={"Host": host}).status == 403
    assert send(web, "GET", f"/?key={web.key}", headers={"Host": host}).status == 403
    assert not data.calls


@pytest.mark.parametrize("headers, drop, status", [
    ({}, ("Cookie",), 403), ({"Origin": "http://evil.example"}, (), 403), ({}, ("Origin",), 403),
    ({}, ("X-Help-Wanted",), 403), ({"Content-Type": "text/plain"}, (), 400), ({}, ("Content-Type",), 400),
    ({"Host": "evil.example"}, (), 403)])
def test_a_post_that_is_refused_does_nothing_and_closes(web, data, headers, drop, status):
    r = send(web, "POST", "/api/mark", {"id": "j1", "decision": "skip"}, headers, drop)
    assert r.status == status and r.headers["Connection"] == "close" and not data.calls
    secured(r)


def test_body_too_big_or_not_an_object(web, data):
    for body in ({"id": "x" * server.MAX_BODY}, "[1]", "not json", "[" * 60000):
        r = send(web, "POST", "/api/mark", body)
        assert r.status == 400 and r.headers["Connection"] == "close"
    assert not data.calls


@pytest.mark.parametrize("path", ["/nothing", "/api", "/secret.txt", "/../secret.txt", "/%2e%2e/secret.txt",
                                  "/static/../../secret.txt", "//etc/passwd", "/files/../secret.txt"])
def test_unknown_paths_and_traversal(web, path):
    r = send(web, "GET", path)
    assert r.status == 404 and b"not for the page" not in r.body
    secured(r)


def test_method_and_path_come_from_the_table(web, data):
    for method, path in (("POST", "/api/overview"), ("GET", "/api/mark"), ("POST", "/"), ("PUT", "/api/mark")):
        r = send(web, method, path)
        assert r.status == 404
        secured(r)
    assert not data.calls


def test_pages_call_the_data_functions(web, data):
    for path in ("overview", "held", "submissions", "questions", "tests", "resumes", "progress"):
        assert json.loads(send(web, "GET", f"/api/{path}").body) == {"from": path}
    send(web, "GET", "/api/jobs?group=held&system=ashby&q=a%20b&page=2")
    send(web, "GET", "/api/job?id=j1")
    assert send(web, "POST", "/api/question", {"id": "q", "action": "approve", "value": ["a"], "scope": "job"}).status == 200
    assert send(web, "POST", "/api/mark", {"id": "j1", "decision": "next"}).status == 200
    assert data.calls[-4:] == [("jobs", "held", "ashby", "a b", 2, "newest"), ("job", "j1"),
                               ("answer_question", "q", "approve", ["a"], "job"), ("mark", "j1", "next")]
    assert send(web, "GET", "/api/jobs?page=x").status == 400


def test_files(web, home):
    r = send(web, "GET", "/files/resume?key=SWE")
    assert (r.status, r.headers["Content-Type"], r.body) == (200, "application/pdf", b"%PDF-fake")
    assert send(web, "GET", "/files/resume?key=other").status == 404  # not a PDF, whatever the lookup said
    assert send(web, "GET", "/files/screenshot?attempt=1&n=0").headers["Content-Type"] == "image/png"
    assert send(web, "GET", "/files/screenshot?attempt=../1&n=0").status == 400


@pytest.mark.parametrize("raised, status, said", [
    (ValueError("Pick one."), 400, "Pick one."), (LookupError("No such job."), 404, "No such job."),
    (KeyError("internal"), 404, "Not found."), (SystemExit("Missing settings.yaml"), 409, "Missing settings.yaml"),
    (runs.Busy("Busy now."), 409, "Busy now."), (RuntimeError("private detail"), 500, "Something went wrong")])
def test_exceptions_become_json_errors(web, data, raised, status, said):
    def fail(*a):
        raise raised
    data.overview = fail
    r = send(web, "GET", "/api/overview")
    assert r.status == status and said in error(r) and b"private detail" not in r.body
    assert send(web, "GET", "/api/held").status == 200  # the server is still up


def test_config_caches_are_cleared_for_each_request(web, monkeypatch):
    cleared = []
    for name in ("settings", "profile"):
        fake = lambda: {}
        fake.cache_clear = lambda name=name: cleared.append(name)
        monkeypatch.setattr(config, name, fake)
    send(web, "GET", "/api/overview")
    assert cleared == ["settings", "profile"]


def mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_template_counts_as_not_set(home):
    assert accounts.read() == {"workday": {"email": "", "password_set": False, "create_accounts": False},
                               "gmail": {"address": "", "password_set": False}}


def test_workday_is_saved_and_the_password_never_returned(web, home):
    path = home / "credentials.txt"
    path.write_text("# my note\nemail: you@example.com\npassword: choose-a-strong-password\ncreate accounts: no\n")
    path.chmod(0o644)
    body = {"email": "alex@example.com", "create_accounts": True}
    assert send(web, "POST", "/api/settings/workday", body).status == 400  # nothing saved to keep
    r = send(web, "POST", "/api/settings/workday", body | {"password": WORKDAY_PASSWORD})
    assert r.status == 200 and json.loads(r.body)["workday"] == {
        "email": "alex@example.com", "password_set": True, "create_accounts": True}
    assert WORKDAY_PASSWORD.encode() not in r.body + send(web, "GET", "/api/settings").body
    assert mode(path) == 0o600 and path.read_text().startswith("# my note\n")
    kept = send(web, "POST", "/api/settings/workday", {"email": "new@example.com", "create_accounts": False})
    assert kept.status == 200
    assert path.read_text() == f"# my note\nemail: new@example.com\npassword: {WORKDAY_PASSWORD}\ncreate accounts: no\n"
    weak = send(web, "POST", "/api/settings/workday", body | {"password": "tooweak-secret"})
    assert weak.status == 400 and b"tooweak-secret" not in weak.body


def test_gmail_is_saved_and_other_lines_stay(web, home, monkeypatch):
    path = home / ".env"
    path.write_text("# top\nOTHER=1\nGMAIL_ADDRESS=\nGMAIL_APP_PASSWORD=\n# end\n")
    path.chmod(0o644)
    assert send(web, "POST", "/api/settings/gmail", {"address": "alex@example.com"}).status == 400
    r = send(web, "POST", "/api/settings/gmail", {"address": "alex@example.com", "password": APP_PASSWORD})
    assert json.loads(r.body)["gmail"] == {"address": "alex@example.com", "password_set": True}
    assert b"abcd" not in r.body + send(web, "GET", "/api/settings").body
    assert mode(path) == 0o600
    assert send(web, "POST", "/api/settings/gmail", {"address": "new@example.com"}).status == 200
    assert path.read_text() == ("# top\nOTHER=1\nGMAIL_ADDRESS=new@example.com\n"
                                "GMAIL_APP_PASSWORD=abcdefghijklmnop\n# end\n")
    bad = send(web, "POST", "/api/settings/gmail", {"address": "new@example.com", "password": "not-an-app-password"})
    assert bad.status == 400 and b"not-an-app" not in bad.body


@pytest.mark.parametrize("address", ["a@example.com\nOTHER=2", "a@example.com\r", "a=b@example.com", 'a"@example.com',
                                     "a'@example.com", "a\x00@example.com", "a@example.com\u2028x", "${X}@example.com"])
def test_nothing_can_add_a_line(web, home, address):
    before = (home / ".env").read_text(), (home / "credentials.txt").read_text()
    for path, body in (("gmail", {"address": address, "password": APP_PASSWORD}),
                       ("workday", {"email": address, "password": WORKDAY_PASSWORD, "create_accounts": True})):
        assert send(web, "POST", f"/api/settings/{path}", body).status == 400
    for bad in (WORKDAY_PASSWORD + "\ncreate accounts: yes", WORKDAY_PASSWORD + "\x00"):
        body = {"email": "a@example.com", "password": bad, "create_accounts": False}
        assert send(web, "POST", "/api/settings/workday", body).status == 400
    assert ((home / ".env").read_text(), (home / "credentials.txt").read_text()) == before


@pytest.mark.parametrize("fails", [False, True])
def test_gmail_login_test(web, home, monkeypatch, fails):
    from jobagent.apply import mail
    seen = []

    class Box:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            seen.append("logout")

        def login(self, address, password):
            seen.append(password)
            if fails:
                raise mail.imaplib.IMAP4.error(f"bad password {password}")

    monkeypatch.setattr(mail, "open_gmail", Box)
    accounts.save_gmail("alex@example.com", APP_PASSWORD)
    r = send(web, "POST", "/api/settings/gmail/test")
    assert json.loads(r.body)["ok"] is not fails and b"abcd" not in r.body
    assert seen == ["abcdefghijklmnop", "logout"]


class FakePopen:
    """Writes what pytest would, and ends with the code given for its test file."""
    commands, codes, output, gate = [], {}, {}, None

    def __init__(self, command, stdout=None, start_new_session=False, **kwargs):
        assert isinstance(command, list) and start_new_session and not kwargs.get("shell")
        FakePopen.commands.append(command)
        self.pid, self.key = 2**30, command[-1]
        stdout.write(FakePopen.output.get(self.key, "10 passed, 1 skipped in 2.50s\n").encode())

    def wait(self, timeout=None):
        assert FakePopen.gate.wait(10)
        return FakePopen.codes.get(self.key, 0)


@pytest.fixture
def popen(monkeypatch, home):
    FakePopen.commands, FakePopen.codes, FakePopen.output, FakePopen.gate = [], {}, {}, threading.Event()
    monkeypatch.setattr(runs.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(runs.os, "killpg", lambda pid, sig: FakePopen.gate.set())
    yield FakePopen
    FakePopen.gate.set()
    finished()


def finished() -> dict:
    for _ in range(500):
        if not runs.status()["running"]:
            return runs.status()
        time.sleep(0.01)
    raise AssertionError("still running")


def test_dry_run_command_busy_and_log(web, popen, home):
    assert send(web, "POST", "/api/dry-run", {"id": "abc_1-2", "show": True}).status == 200
    command = popen.commands[0]
    assert command == [sys.executable, "-m", "jobagent.cli", "apply", "--dry-run", "--workers", "1", "--id", "abc_1-2", "--headed"]
    for path, body in (("/api/dry-run", {"id": "other", "show": False}), ("/api/code-tests", {})):
        assert send(web, "POST", path, body).status == 409
    assert json.loads(send(web, "GET", "/api/run").body)["running"]
    assert mode(home / "data/ui") == 0o700 and mode(home / "data/ui/run.log") == 0o600
    popen.gate.set()
    done = finished()
    assert (done["kind"], done["exit"], done["log"]) == ("dry_run", 0, ["10 passed, 1 skipped in 2.50s"])


@pytest.mark.parametrize("bad", ["--submit", "-x", "a b", "a;rm", "x" * 65, "", "a\n", 7])
def test_no_command_ever_submits(web, popen, bad):
    assert send(web, "POST", "/api/dry-run", {"id": bad, "show": False}).status == 400
    assert not popen.commands
    send(web, "POST", "/api/dry-run", {"id": "j1", "show": False, "submit": True, "mode": "submit"})
    assert "--submit" not in popen.commands[0] and "--dry-run" in popen.commands[0]


@pytest.mark.parametrize("broken", [False, True])
def test_code_tests_totals(web, popen, home, broken):
    if broken:
        popen.output["tests/test_handover.py"] = "F.\n2 failed, 3 passed, 1 error in 61.00s (0:01:01)\n"
        popen.output["tests/test_end_to_end.py"] = "Segmentation fault\n"
        popen.codes = {"tests/test_handover.py": 1, "tests/test_end_to_end.py": -11}
    assert send(web, "POST", "/api/code-tests").status == 200
    assert len(popen.commands) == 4 and all("--submit" not in c and c[:4] == [sys.executable, "-m", "pytest", "-q"]
                                            for c in popen.commands)
    for name in runs._ALONE:
        assert sum(f"tests/{name}" in c for c in popen.commands) == 1
    every = [a for c in popen.commands for a in c if a.startswith("tests/")]
    assert sorted(every) == sorted(f"tests/{p.name}" for p in (REPO / "tests").glob("test_*.py"))
    popen.gate.set()
    assert finished()["exit"] == (1 if broken else 0)
    saved = json.loads((home / "data/ui/code-tests.json").read_text())
    saved.pop("at")
    assert saved.pop("summary")
    assert saved == ({"passed": 23, "failed": 3, "seconds": 66.0, "state": "failed"} if broken else
                     {"passed": 40, "failed": 0, "seconds": 10.0, "state": "passed"})
    assert mode(home / "data/ui/run.log") == 0o600 and not list((home / "data/ui").glob("run-*.log"))


def test_stopping_the_server_ends_the_run(home):
    runs._start("dry_run", "sleep", [("run.log", [sys.executable, "-c", "import time; time.sleep(60)"])], home, {})
    proc = runs._procs[0]
    server.make(0).server_close()
    assert proc.poll() is not None and not runs.status()["running"]


def test_port_taken(web):
    with pytest.raises(SystemExit, match="already in use"):
        server.serve(web.server_port, open_browser=False)


def test_a_dry_run_is_only_for_a_known_job_on_a_system_it_can_fill(web, data, popen):
    assert send(web, "POST", "/api/dry-run", {"id": "wd", "show": False}).status == 400

    def unknown(jid):
        raise LookupError("no such job")
    data.job = unknown
    assert send(web, "POST", "/api/dry-run", {"id": "gone", "show": False}).status == 404
    assert popen.commands == []


@pytest.mark.parametrize("fault, printed", [(BrokenPipeError(), False), (ConnectionResetError(), False), (RuntimeError("real"), True)])
def test_a_closed_tab_prints_nothing(web, capsys, fault, printed):
    try:
        raise fault
    except Exception:
        web.handle_error(None, ("127.0.0.1", 1))
    assert bool(capsys.readouterr().err) is printed


def start(web, mode="practice", **more):
    body = {"mode": mode, "show": False, "resume": False, "most": None, "confirm": False, **more}
    return send(web, "POST", "/api/run/start", body)


def test_a_run_is_started_with_what_was_chosen(web, data, popen):
    base = [sys.executable, "-m", "jobagent.cli", "daily"]
    popen.gate.set()
    assert start(web).status == 200
    finished()
    assert start(web, show=True, most=5).status == 200
    finished()
    assert start(web, "real", confirm=True, most=500).status == 200
    finished()
    assert popen.commands == [base + ["--dry-run", "--hidden"], base + ["--dry-run", "--headed", "--max", "5", "--workers", "1"],
                              base + ["--submit", "--hidden", "--max", "500"]]
    got = json.loads(send(web, "GET", "/api/run").body)
    assert (got["kind"], got["title"], got["last"], got["stopping"]) == ("run", "Real run", {"from": "last_run"}, False)


@pytest.mark.parametrize("change", [{"mode": "submit"}, {"mode": None}, {"show": "yes"}, {"resume": 1}, {"confirm": "true"}, {"most": 0},
                                    {"most": 501}, {"most": True}, {"most": "5"}, {"most": 1.5}, {"mode": "real"}])
def test_a_bad_or_unconfirmed_run_starts_nothing(web, data, popen, change):
    r = start(web, **change)
    assert r.status == 400 and not popen.commands
    if change == {"mode": "real"}:
        assert "confirmed" in error(r)


def test_only_one_run_also_counting_the_terminal(web, data, popen, monkeypatch):
    monkeypatch.setattr(pipeline, "apply_running", lambda: True)
    assert start(web).status == 409 and not popen.commands
    monkeypatch.setattr(pipeline, "apply_running", lambda: False)
    assert start(web).status == 200
    assert start(web).status == 409 and len(popen.commands) == 1


def test_a_run_is_continued_only_in_its_own_mode(web, data, popen):
    data.last_run = lambda: {"state": "finished", "mode": "dry_run"}
    assert start(web, resume=True).status == 400
    data.last_run = lambda: {"state": "interrupted", "mode": "dry_run"}
    assert start(web, "real", resume=True, confirm=True).status == 400 and not popen.commands
    assert start(web, resume=True).status == 200
    assert popen.commands[0][-3:] == ["--dry-run", "--hidden", "--resume"]


def test_stop_asks_the_run_and_stop_at_once_ends_it(web, data, popen, home):
    assert send(web, "POST", "/api/run/stop", {"force": False}).status == 400
    start(web)
    assert send(web, "POST", "/api/run/stop", {"force": "no"}).status == 400 and not (home / "data/stop-run").exists()
    assert send(web, "POST", "/api/run/stop", {"force": False}).status == 200
    assert (home / "data/stop-run").read_text() == str(2**30)  # the process ID of the run
    got = json.loads(send(web, "GET", "/api/run").body)
    assert got["running"] and got["stopping"]
    assert send(web, "POST", "/api/run/stop", {"force": True}).status == 200  # the fake group ends when signalled
    assert not finished()["running"] and not (home / "data/stop-run").exists()


def test_code_tests_cannot_be_stopped_this_way_and_a_run_shows_a_long_log(web, data, popen, home):
    send(web, "POST", "/api/code-tests")
    assert send(web, "POST", "/api/run/stop", {"force": False}).status == 400
    popen.gate.set()
    finished()
    popen.output["--hidden"] = "".join(f"line {i}\n" for i in range(300))
    start(web)
    assert finished()["log"] == [f"line {i}" for i in range(100, 300)]
    control.clear()


def test_problem_routes(web, data):
    assert json.loads(send(web, "GET", "/api/problems").body) == {"from": "problems"}
    assert json.loads(send(web, "GET", "/api/problem?id=abc").body) == {"from": "problem"}
    assert data.calls[-1] == ("problem", "abc")
    for name in ("run.js", "problems.js"):
        assert name in {file for file, _ in server.FILES.values()}
