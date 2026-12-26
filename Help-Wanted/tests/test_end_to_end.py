"""Whole runs of run_apply against the fake Greenhouse and Ashby (tests/fake_site.py), with a stub model.

The waits for slow real sites are shortened (the fake pages answer at once); nothing else is replaced."""
import json
import re
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import fake_site
import pytest
import yaml
from playwright.sync_api import Page

from jobagent import approvals, config, resume
from jobagent.apply import adapters, answers, forms, runner
from jobagent.db import DB

EXPECTED = yaml.safe_load((Path(__file__).parent / "fake_forms/expected.yaml").read_text(encoding="utf-8"))
ESSAY = "I want to work on backend services and learn how a team ships them."
# facts of the fictional applicant that no prompt may hold
PRIVATE = [r"123 Main", r"48104", r"010[\s.-]?0199", r"alex\.rivera@", r"arivera@", r"\bChina\b", r"\bF-?1\b",
           r"\bMale\b", r"Decline to answer", r"not a (protected )?veteran"]


def _expected(name):
    return [e for e in EXPECTED if e["page"] == name]


class StubModel:
    """Suggests nothing (every answer comes from code or an approval) and passes the final check."""

    def __init__(self):
        self.prompts, self.usage = [], Counter()

    def json_chat(self, system, user, max_tokens=0):
        self.prompts.append(system + "\n" + user)
        return {"answers": {}} if "Form fields:" in user else {"ok": True, "problems": []}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Its own data folder and applications.csv, and every browser the runner starts sees only the fake sites."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "APPLICATIONS_CSV", tmp_path / "applications.csv")
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    (tmp_path / "data").mkdir()
    site = fake_site.Site()
    w = SimpleNamespace(site=site, llm=StubModel(), db=DB(tmp_path / "data/jobs.db"), opened=0, cookies=[], shown={})

    class FakeBrowser(runner.BrowserSession):
        def __enter__(self):
            super().__enter__()
            w.sends = self.sends
            self.context.route("**/*", site._handle)
            self.context.expose_binding("cookieChoice", lambda source, choice: w.cookies.append(choice))
            self.context.add_init_script("""document.addEventListener('click', (e) => {
                const b = e.target.closest('[data-cookies]'); if (b) window.cookieChoice(b.dataset.cookies); }, true)""")
            return self

        def new_page(self):
            w.opened += 1
            page = super().new_page()
            close = page.close

            def read_then_close():
                w.shown = {f["label"]: f["value"] for f in forms.snapshot(page, None).fields}
                close()
            page.close = read_then_close
            return page

    monkeypatch.setattr(runner, "BrowserSession", FakeBrowser)
    wait, start = Page.wait_for_timeout, time.time()
    monkeypatch.setattr(Page, "wait_for_timeout", lambda page, ms: wait(page, ms * 0.15))
    # the 30 s wait for a confirmation passes in 3
    monkeypatch.setattr(runner, "time", SimpleNamespace(time=lambda: start + (time.time() - start) * 10,
                                                        monotonic=time.monotonic, sleep=time.sleep))
    yield w
    w.db.close()


def _add_job(w, name):
    row = {**w.site.row(name), "resume": "SWE"}
    w.db.conn.execute(f"INSERT INTO jobs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    w.db.conn.commit()
    return row


def _run(w, row, mode="submit"):
    """One run_apply of this job; its outcome, or None when the job was refused without being tried."""
    results = runner.run_apply(w.db, mode, ids=[row["id"]], llm=w.llm)
    for prompt in w.llm.prompts:
        for private in PRIVATE:
            assert not re.search(private, prompt, re.I), f"a prompt holds {private}"
    assert "accept" not in w.cookies, "the cookie banner was accepted"
    return results[0][1] if results else None


def _approve(name):
    """Approve what expected.yaml says, as the applicant would; questions to `ask` about stay waiting."""
    values = {e["label"]: ESSAY if e["value"] == "*" else e["value"] for e in _expected(name) if "value" in e}
    for q in approvals.pending():
        if q["label"] in values:
            approvals.approve(q["id"], values[q["label"]], approvals._scopes(q)[-1])


def _fill_until_answered(w, name, mode="submit"):
    """First run: stops with questions waiting. Then approve them and run again."""
    row = _add_job(w, name)
    first = _run(w, row, mode)
    assert first.status == "blocked" and approvals.pending(), first.reason
    assert w.site.submissions == []
    _approve(name)
    return row, _run(w, row, mode)


def _ids(w, name):
    """label -> the key the fake page posts that field under."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.route("**/*", fake_site.Site()._handle)
        page.goto(adapters.adapter_for(w.site.row(name)["ats"]).start_url(w.site.row(name)))
        if any("after" in e for e in _expected(name)):
            page.evaluate(adapters._GH_BLOCKS_JS, "edu")
        out = {f["label"]: page.locator(f'[data-ja-id="{f["id"]}"]').evaluate(
            "e => e.dataset.group || e.name || e.id || (e.querySelector('input') || {}).name")
            for f in forms.snapshot(page, None).fields}
        browser.close()
    return out


@pytest.mark.parametrize("name", ["greenhouse_simple", "ashby_simple"])
def test_submitted_with_exactly_the_expected_values(world, name):
    ids = _ids(world, name)
    row, out = _fill_until_answered(world, name)
    assert out.status == "submitted", f"{out.reason}; waiting: {[q['label'] for q in approvals.pending()]}"
    [sent] = world.site.submissions
    got = {**sent["fields"], **sent["files"]}
    cv = resume.source("SWE").name
    wrong = {}
    for e in _expected(name):
        value = got.get(ids[e["label"]], "")
        want = "" if e.get("blank") else {"<resume>": cv, "*": ESSAY}.get(str(e["value"]), e["value"])
        ok = all(a in value for a in e["accept"]) if e.get("match") == "contains" else \
            str(value) in [str(x) for x in (want, *e.get("accept", []))]
        if not ok:
            wrong[e["label"]] = f"sent {value!r}, expected {want!r}"
    assert not wrong, json.dumps(wrong, indent=1)
    assert world.site.blocked == []


def test_the_traps_page_waits_for_exactly_the_questions_to_ask(world):
    _, out = _fill_until_answered(world, "greenhouse_traps")
    assert out.status == "blocked", out.reason
    for q in approvals.pending():
        print("WAITING", q["label"], q["kind"], repr(q["value"]), q["source"], q["note"])
    print("REASON", out.reason)
    assert sorted(q["label"] for q in approvals.pending()) == \
        sorted(e["label"] for e in _expected("greenhouse_traps") if e.get("ask"))
    assert world.site.submissions == [] and world.site.blocked == []


@pytest.mark.parametrize("mode", [m for m in fake_site.AFTER_SUBMIT if m != "confirm"])
def test_an_unclear_submit_is_unconfirmed_and_never_repeated(world, mode):
    world.site.after_submit = mode
    row, out = _fill_until_answered(world, "ashby_simple")
    assert out.status == "unconfirmed", f"{out.status}: {out.reason}"
    assert len(world.site.submissions) == 1
    world.site.after_submit = "confirm"
    opened = world.opened
    assert _run(world, row) is None                       # even when the job is named
    assert runner.candidates(world.db, None) == []
    assert world.opened == opened and len(world.site.submissions) == 1


@pytest.mark.parametrize("name", ["greenhouse_simple", "ashby_simple"])
def test_a_dry_run_fills_the_form_and_sends_nothing(world, name):
    _, out = _fill_until_answered(world, name, "dry_run")
    assert out.status == "dry_run", out.reason
    assert world.site.submissions == [] and world.sends is False
    missing = [e["label"] for e in _expected(name) if e["required"] and world.shown.get(e["label"]) in (None, "", [], False)]
    assert not missing


@pytest.mark.parametrize("kept, status", [("1-2 years", "submitted"), ("5+ years", "submitted")])
def test_a_draft_left_by_an_earlier_run_is_checked_and_sent(world, monkeypatch, kept, status):
    """Workday keeps what an earlier run typed. The answer the program works out counts, whether it is there already or has to be put right."""
    years, real = "How many years of Python experience do you have?", answers._understood
    monkeypatch.setattr(answers, "_understood", lambda f, *a: "1-2 years" if f["label"] == years else real(f, *a))
    name = "greenhouse_simple"
    row = _add_job(world, name)
    assert _run(world, row, "dry_run").status == "blocked"
    assert years not in [q["label"] for q in approvals.pending()]
    _approve(name)

    class WithDraft(runner.BrowserSession):
        def __enter__(self):
            super().__enter__()
            self.context.add_init_script("document.addEventListener('DOMContentLoaded', () => { const e = document.getElementById('question_110'); if (e) e.value = '%s'; })" % kept)
            return self
    monkeypatch.setattr(runner, "BrowserSession", WithDraft)
    out = _run(world, row)
    assert out.status == status, out.reason
    [sent] = world.site.submissions
    assert sent["fields"]["question_110"] == "1-2 years"
