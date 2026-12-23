"""A fake Greenhouse and a fake Ashby, served inside Playwright by request interception. Nothing leaves the machine:
every request of the browser context is answered from tests/fake_forms or aborted. The companies are made up.

    site = fake_site.install(context)        # a Playwright browser context, e.g. BrowserSession.context
    site.after_submit = "confirm"            # what a submit leads to, see AFTER_SUBMIT
    row = site.row("greenhouse_simple")      # a job row for runner.apply_job
    ... site.submissions, site.codes, site.blocked

What each field should end up holding is in fake_forms/expected.yaml.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

FORMS = Path(__file__).with_name("fake_forms")
AFTER_SUBMIT = ("confirm", "nothing", "error", "captcha", "redirect_off_site", "code")
OFF_SITE = "https://careers.examplecorp.example/landing"
# on the page BEFORE submission, and worded like a confirmation; Site.interest_text = False leaves it out
INTEREST = "<p>Thank you for your interest in Example Corp. Please complete the form below.</p>"

# page: (system, board, job id, company, title)
JOBS = {
    "greenhouse_simple": ("greenhouse", "examplecorp", "1001", "Example Corp", "Software Engineer Intern"),
    "ashby_simple": ("ashby", "examplecorp", "3001", "Example Corp", "Backend Engineer Intern"),
    "greenhouse_traps": ("greenhouse", "fakelabs", "2001", "Fake Labs", "Platform Engineer Intern"),
}
_HOSTS = {"job-boards.greenhouse.io": "greenhouse", "jobs.ashbyhq.com": "ashby"}


class Site:
    def __init__(self) -> None:
        self.after_submit = "confirm"
        self.interest_text = True
        self.submissions: list[dict] = []  # {"page", "url", "fields": {id: value}, "files": {id: file name}}
        self.codes: list[str] = []         # emailed codes typed in after_submit = "code"
        self.blocked: list[str] = []       # every URL that was aborted
        self.off_site: list[str] = []      # visits to OFF_SITE (answered, so the browser really ends up elsewhere)

    def url(self, name: str) -> str:
        system, board, job, _, _ = JOBS[name]
        if system == "greenhouse":
            return f"https://job-boards.greenhouse.io/{board}/jobs/{job}"
        return f"https://jobs.ashbyhq.com/{board}/{job}"

    def row(self, name: str) -> dict:
        """A job row with every column of db.SCHEMA."""
        from jobagent import config
        system, board, job, company, title = JOBS[name]
        now = datetime.now(timezone.utc).isoformat()
        return {"id": f"fake-{board}-{job}", "source": "fake", "company": company, "title": title,
                "url": self.url(name), "ats": system, "category": "SWE", "locations": "[]", "date_posted": 0,
                "active": 1, "sponsorship": None, "degrees": "[]", "terms": "[]", "first_seen": now, "last_seen": now,
                "stage": "eligible", "reason": None, "resume": next(iter(config.resume_types())), "screen_attempts": 0,
                "screen_json": None, "screened_at": None, "fit": None}

    def _page_for(self, url: str) -> str | None:
        parts = urlsplit(url)
        system = _HOSTS.get(parts.hostname or "")
        if parts.scheme != "https" or system is None:
            return None
        path, query = parts.path.strip("/").split("/"), dict(parse_qsl(parts.query))
        for name, (ats, board, job, _, _) in JOBS.items():
            if ats != system:
                continue
            if system == "greenhouse" and (path == ["embed", "job_app"] and query == {"for": board, "token": job}
                                           or path == [board, "jobs", job]):
                return name
            if system == "ashby" and path in ([board, job], [board, job, "application"]):
                return name
        return None

    def _html(self, name: str) -> str:
        html = (FORMS / f"{name}.html").read_text(encoding="utf-8")
        html = html.replace("<!--COMMON-->", (FORMS / "common.html").read_text(encoding="utf-8"))
        return html.replace("<!--INTEREST-->", INTEREST if self.interest_text else "")

    def _handle(self, route) -> None:
        request = route.request
        url = request.url
        parts = urlsplit(url)
        if url == OFF_SITE:
            self.off_site.append(url)
            route.fulfill(status=200, content_type="text/html",
                          body="<h1>Our careers site</h1><label>Email <input type=email></label>")
        elif parts.scheme == "https" and parts.hostname in _HOSTS and parts.path == "/_submit" \
                and request.method == "POST":
            self._submit(route)
        elif request.method == "GET" and (name := self._page_for(url)):
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=self._html(name))
        else:
            self.blocked.append(url)
            route.abort()

    def _submit(self, route) -> None:
        if self.after_submit not in AFTER_SUBMIT:
            raise ValueError(f"after_submit must be one of {AFTER_SUBMIT}, not {self.after_submit!r}")
        data = json.loads(route.request.post_data or "{}")
        action = self.after_submit
        if "code" in data:
            self.codes.append(data["code"])
            action = "confirm"
        else:
            url = route.request.frame.url
            self.submissions.append({"page": self._page_for(url), "url": url, "fields": data["fields"],
                                     "files": data["files"]})
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"action": action, "off_site": OFF_SITE}))


def install(context) -> Site:
    """Route every request of this browser context to the fake sites."""
    site = Site()
    context.route("**/*", site._handle)
    context.route_web_socket("**/*", lambda ws: ws.close())
    return site
