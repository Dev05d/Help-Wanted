"""The local page's web server: security and routing. It listens on this computer only and knows no SQL.

The rules are in docs/superpowers/specs/2026-12-23-front-end-design.md, under Security."""
from __future__ import annotations

import errno
import hmac
import json
import logging
import secrets
import signal
import socket
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from .. import classifier_log, config, pipeline
from . import accounts, runs

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
# request path → (file in STATIC, content type): a request path is never turned into a file name
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/index.html": ("index.html", "text/html; charset=utf-8"),
         "/style.css": ("style.css", "text/css; charset=utf-8"),
         **{f"/{name}.js": (f"{name}.js", "text/javascript; charset=utf-8") for name in (
             "app", "core", "home", "run", "needs", "essays", "classifier", "jobs", "job", "sent", "resumes", "tests", "problems", "progress", "settings")}}
MAX_BODY = 64 * 1024
HEADERS = {
    "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"}


def _data():
    from . import data
    return data


def _number(text: str) -> int:
    if not (text.isascii() and text.isdigit() and len(text) <= 9):
        raise ValueError("A number was expected.")
    return int(text)


def _text(body: dict, name: str) -> str:
    if not isinstance(value := body.get(name), str):
        raise ValueError(f"`{name}` is missing.")
    return value


def _flag(body: dict, name: str) -> bool:
    if not isinstance(value := body.get(name), bool):
        raise ValueError(f"`{name}` must be true or false.")
    return value


def _question(body: dict) -> dict:
    _data().answer_question(_text(body, "id"), _text(body, "action"), body.get("value"), body.get("scope"))
    return {"ok": True}


def _mark(body: dict) -> dict:
    _data().mark(_text(body, "id"), _text(body, "decision"))
    return {"ok": True}


def _classifier_mark(body: dict) -> dict:
    classifier_log.mark(_text(body, "id"), body.get("value"), _flag(body, "right"), _text(body, "answer"))
    return {"ok": True}


def _workday(body: dict) -> dict:
    accounts.save_workday(_text(body, "email"), body.get("password"), _flag(body, "create_accounts"))
    return accounts.read()


def _gmail(body: dict) -> dict:
    accounts.save_gmail(_text(body, "address"), body.get("password"))
    return accounts.read()


def _dry_run(body: dict) -> dict:
    job = _data().job(_text(body, "id"))["job"]
    if job["system"] not in ("greenhouse", "ashby"):
        raise ValueError("Dry runs work for Greenhouse and Ashby jobs only.")
    runs.start_dry_run(job["id"], _flag(body, "show"), f"{job['company']}: {job['title']}")
    return {"ok": True}


def _code_tests(body: dict) -> dict:
    runs.start_code_tests()
    return {"ok": True}


def _start_run(body: dict) -> dict:
    mode, confirm = _text(body, "mode"), _flag(body, "confirm")
    if mode not in ("practice", "real"):
        raise ValueError("The run must be practice or real.")
    show, resume, real = _flag(body, "show"), _flag(body, "resume"), mode == "real"
    if real and not confirm:
        raise ValueError("A real run sends applications, so it must be confirmed.")
    if pipeline.apply_running():
        raise runs.Busy("A run is already going. Wait for it to finish.")
    if resume:
        last = _data().last_run()
        if last["state"] not in ("stopped", "crashed", "interrupted") or last["mode"] != ("submit" if real else "dry_run"):
            raise ValueError("There is no unfinished run of this kind to continue.")
    runs.start_run(real, show, resume, body.get("most"))
    return {"ok": True}


def _stop_run(body: dict) -> dict:
    runs.force_stop() if _flag(body, "force") else runs.ask_stop()
    return {"ok": True}


def _file(path: Path, suffix: str, kind: str) -> tuple[bytes, str]:
    if path.suffix.lower() != suffix or not path.is_file():
        raise LookupError("That file isn't there.")
    return path.read_bytes(), kind


# (method, path) → handler. A GET handler gets the query (first value of each name), a POST handler the JSON body.
API = {
    ("GET", "/api/overview"): lambda q: _data().overview(),
    ("GET", "/api/jobs"): lambda q: _data().jobs(q.get("group", ""), q.get("system", ""), q.get("q", ""),
                                                  _number(q.get("page", "1")), q.get("sort", "newest")),
    ("GET", "/api/job"): lambda q: _data().job(q.get("id", "")),
    ("GET", "/api/held"): lambda q: _data().held(),
    ("GET", "/api/submissions"): lambda q: _data().submissions(),
    ("GET", "/api/questions"): lambda q: _data().questions(),
    ("GET", "/api/classifier"): lambda q: classifier_log.entries(),
    ("GET", "/api/tests"): lambda q: _data().tests(),
    ("GET", "/api/resumes"): lambda q: _data().resumes(),
    ("GET", "/api/progress"): lambda q: _data().progress(),
    ("GET", "/api/settings"): lambda q: accounts.read(),
    ("GET", "/api/run"): lambda q: {**runs.status(), "last": _data().last_run()},
    ("GET", "/api/problems"): lambda q: _data().problems(),
    ("GET", "/api/problem"): lambda q: _data().problem(q.get("id", "")),
    ("POST", "/api/run/start"): _start_run,
    ("POST", "/api/run/stop"): _stop_run,
    ("POST", "/api/question"): _question,
    ("POST", "/api/mark"): _mark,
    ("POST", "/api/classifier/mark"): _classifier_mark,
    ("POST", "/api/settings/workday"): _workday,
    ("POST", "/api/settings/gmail"): _gmail,
    ("POST", "/api/settings/gmail/test"): lambda body: accounts.test_gmail(),
    ("POST", "/api/dry-run"): _dry_run,
    ("POST", "/api/code-tests"): _code_tests,
}
DOWNLOADS = {
    ("GET", "/files/resume"): lambda q: _file(_data().resume_file(q.get("key", "")), ".pdf", "application/pdf"),
    ("GET", "/files/screenshot"): lambda q: _file(
        _data().screenshot_file(_number(q.get("attempt", "")), _number(q.get("n", ""))), ".png", "image/png"),
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "help-wanted"
    sys_version = ""
    timeout = 30  # seconds of silence before a connection is dropped

    def log_message(self, format, *args):
        pass  # the address holds the key once, and nobody needs a line per request

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def send_error(self, code, message=None, explain=None):
        """The library's own refusals (unknown method, bad request line) get the same headers and shape."""
        self.close_connection = True
        self._error(404 if code in (404, 405, 501) else 400, "That request isn't supported.")

    def _send(self, status: int, body: bytes, kind: str, extra: dict | None = None):
        self.send_response(status)
        for name, value in {**HEADERS, "Content-Type": kind, "Content-Length": str(len(body)), **(extra or {})}.items():
            self.send_header(name, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, value):
        self._send(status, json.dumps(value).encode(), "application/json; charset=utf-8")

    def _error(self, status: int, sentence: str):
        self._json(status, {"error": sentence})

    def _refuse(self, status: int, sentence: str):
        """An error before the body was read: the connection closes, so the rest is never taken for a new request."""
        self.close_connection = True
        self._error(status, sentence)
        if self.command == "POST":
            self._drain()

    def _drain(self):
        """Closing with unread input can lose the answer on the way, so take in what was sent (to a limit)."""
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(1)
            for _ in range(64):
                if not self.rfile.read1(65536):
                    break
        except OSError:
            pass

    def _has_cookie(self) -> bool:
        name = f"help_wanted_{self.server.server_port}"
        for part in (self.headers.get("Cookie") or "").split(";"):
            key, _, value = part.strip().partition("=")
            if key == name and hmac.compare_digest(value.encode(), self.server.key.encode()):
                return True
        return False

    def _handle(self, method: str):
        here = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get_all("Host") != [here]:
            return self._refuse(403, "Open the page at the address the program printed.")
        path, _, query = self.path.partition("?")
        query = {k: v[0] for k, v in parse_qs(query).items()}
        if method == "GET":
            if self.headers.get("Content-Length", "0") != "0" or "Transfer-Encoding" in self.headers:
                self.close_connection = True
            if path == "/" and "key" in query:
                if not hmac.compare_digest(query["key"].encode(), self.server.key.encode()):
                    return self._refuse(403, "That key is old. Use the address the program printed.")
                cookie = f"help_wanted_{self.server.server_port}={self.server.key}; Path=/; HttpOnly; SameSite=Strict"
                return self._send(302, b"", "text/plain", {"Location": "/", "Set-Cookie": cookie})
        if not self._has_cookie():
            return self._refuse(403, "Open the page at the address the program printed.")
        route = (method, path)
        if route not in API and route not in DOWNLOADS and not (method == "GET" and path in FILES):
            return self._refuse(404, "There is no such page.")
        argument = query
        if method == "POST":
            if self.headers.get_all("Origin") != [f"http://{here}"] or self.headers.get("X-Help-Wanted") != "1":
                return self._refuse(403, "The request didn't come from this page.")
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._refuse(400, "Send JSON.")
            lengths = self.headers.get_all("Content-Length") or []
            if len(lengths) != 1 or not (lengths[0].isascii() and lengths[0].isdigit()) or "Transfer-Encoding" in self.headers:
                return self._refuse(400, "The request has no clear length.")
            if int(lengths[0]) > MAX_BODY:
                return self._refuse(400, "The request is too big.")
            try:
                argument = json.loads(self.rfile.read(int(lengths[0])).decode("utf-8"))
            except (ValueError, RecursionError):
                argument = None
            if not isinstance(argument, dict):
                return self._refuse(400, "Send a JSON object.")
        if path in FILES:
            return self._static(*FILES[path])
        self._call(route, argument)

    def _static(self, name: str, kind: str):
        try:
            body = (STATIC / name).read_bytes()
        except OSError:
            return self._error(404, "There is no such page.")
        self._send(200, body, kind)

    def _call(self, route: tuple[str, str], argument: dict):
        config.settings.cache_clear()  # so that edited files show up
        config.profile.cache_clear()
        try:
            if route in DOWNLOADS:
                body, kind = DOWNLOADS[route](argument)
                status, extra = 200, {"Content-Disposition": "inline"}
            else:
                body, kind = json.dumps(API[route](argument)).encode(), "application/json; charset=utf-8"
                status, extra = 200, None
        except runs.Busy as e:
            return self._error(409, str(e))
        except SystemExit as e:  # the config functions stop the command line this way
            return self._error(409, str(e))
        except LookupError as e:
            if type(e) is LookupError:
                return self._error(404, str(e) or "Not found.")
            log.exception("%s %s failed", *route)  # a KeyError may be a bug
            return self._error(404, "Not found.")
        except UnicodeError:
            log.error("%s %s: text that can't be read", *route)
            return self._error(400, "Some text couldn't be read.")
        except ValueError as e:
            return self._error(400, str(e) or "That input isn't valid.")
        except Exception:
            log.exception("%s %s failed", *route)
            return self._error(500, "Something went wrong. The details are in the terminal.")
        self._send(status, body, kind, extra)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        """A browser that closes a tab mid-answer is no fault; anything else is printed as usual."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)

    def server_close(self):
        runs.stop()
        super().server_close()


def make(port: int = 8765) -> Server:
    """A server ready to run, with a new key. Port 0 picks a free one."""
    server = Server(("127.0.0.1", port), Handler)
    server.key = secrets.token_urlsafe(32)
    server.url = f"http://127.0.0.1:{server.server_port}/?key={server.key}"
    return server


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def serve(port: int = 8765, open_browser: bool = True) -> None:
    try:
        server = make(port)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        raise SystemExit(f"Port {port} is already in use. Is the page already running? Close it, or pick another port.") from None
    if threading.current_thread() is threading.main_thread():  # a closed terminal must stop the runs too
        signal.signal(signal.SIGTERM, _interrupt)
        signal.signal(signal.SIGHUP, _interrupt)
    _data().drop_answered()   # asked before the program knew the wording
    print(f"Help Wanted is at {server.url}\nPress Ctrl+C to stop.", flush=True)
    try:
        if open_browser:
            webbrowser.open(server.url)
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
