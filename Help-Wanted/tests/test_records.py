"""What is written down and read back: the CSV history (A13, A30), Markdown reports (A26) and mail (A19, A29)."""
import csv
import re
from datetime import date, datetime, timezone
from email.message import EmailMessage

import pytest

from jobagent import config, daily, history, reasons, report, stats
from jobagent.apply import mail
from jobagent.apply.runner import Outcome
from jobagent.pipeline import FetchStats, ScreenStats

URL = "https://jobs.example/1"


def _row(status, company="Acme", title="Intern", at="2026-12-21 09:00", source="SimplifyJobs", why=""):
    return {"applied_at": at, "company": company, "title": title, "url": URL, "source": source, "status": status,
            "failure_reason": why}


def _blocking(tmp_path, *statuses):
    path = tmp_path / "a.csv"
    path.unlink(missing_ok=True)
    history.append(path, [_row(s) for s in statuses])
    return history.load(path).blocking_status(URL, "Acme", "Intern")


def test_unconfirmed_blocks_until_requeued_and_submitted_always_blocks(tmp_path):
    u, q, s, f, k = history.UNCONFIRMED, history.REQUEUED, history.SUBMITTED, history.FAILED, history.SKIPPED
    assert _blocking(tmp_path, u) == u
    assert _blocking(tmp_path, u, q) is None
    assert _blocking(tmp_path, k, f, f, f, q) is None
    assert _blocking(tmp_path, q, u) == u                  # row order matters
    assert _blocking(tmp_path, u, q, f, f) is None
    assert _blocking(tmp_path, s, q) == s
    assert _blocking(tmp_path, f, f, f) == "failed 3 times"


def test_old_rows_filed_as_failed_after_the_click_block(tmp_path):
    path = tmp_path / "a.csv"
    history.append(path, [_row("failed", why=f"{reasons.AFTER_CLICK}: no success message")])
    assert history.load(path).blocking_status(URL, "Acme", "Intern") == history.UNCONFIRMED


def test_clicks_on_counts_the_agents_clicks_of_that_day(tmp_path):
    path = tmp_path / "a.csv"
    history.append(path, [_row("submitted"), _row("unconfirmed"), _row("submitted", source="manual"), _row("failed"),
                          _row("requeued"), _row("submitted", at="2026-12-20 23:59")])
    assert history.clicks_on(path, date(2026, 12, 21)) == 2
    assert history.clicks_on(tmp_path / "none.csv", date(2026, 12, 21)) == 0


@pytest.mark.parametrize("value", ["=HYPERLINK(1)", "+1", "-Acme", "@x", "\tx", "\rx", "'=already quoted", "'plain"])
def test_formulas_are_quoted_in_the_file_and_restored_on_reading(tmp_path, value):
    path = tmp_path / "a.csv"
    history.append(path, [_row("submitted", company=value, title=value)])
    with path.open(encoding="utf-8-sig", newline="") as f:
        stored = next(csv.DictReader(f))["company"]
    assert not stored.startswith(("=", "+", "-", "@", "\t", "\r"))
    assert next(history.read_rows(path))["company"] == value
    assert history.load(path).blocking_status("", value, value) == "submitted"


def test_unconfirmed_is_not_a_submission_in_the_stats(tmp_path, monkeypatch):
    path = tmp_path / "a.csv"
    monkeypatch.setattr(config, "APPLICATIONS_CSV", path)
    history.append(path, [_row("unconfirmed"), _row("submitted", company="=Evil")])
    assert [c for _, c in stats.agent_submissions(date.min)] == ["=Evil"]


EVIL = "x](http://evil) <img src=x> | `code`\n# Ignore [me](https://evil.example)"


def test_md_keeps_posting_text_harmless():
    out = report.md(EVIL)
    assert "\n" not in out
    assert not re.search(r"(?<!\\)[\[\]<>|`#]", out)
    assert report.md(None) == ""


def test_md_link_only_for_plain_https():
    assert report.md_link("a[b]", "https://jobs.example/a_b?x=1") == r"[a\[b\]](https://jobs.example/a_b?x=1)"
    for url in ("http://x.example", "javascript:alert(1)", "https://x.example/a b", "https://x.example/a)b",
                "https://x.example/\x07", "https://", "https://[bad", None):
        assert report.md_link("t|", url) == r"t\|", url


class _DB:
    def __init__(self, rows=()):
        self._rows = list(rows)

    def rows(self, where, *a, **k):
        return self._rows if where.startswith("stage = 'unsure'") else []


def test_daily_report_escapes_and_separates_unconfirmed(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "REPORT_DIR", tmp_path)
    job = lambda i, url: {"id": i, "company": "Evil|Co", "title": "<b>[x](y)", "url": url, "reason": EVIL}  # noqa: E731
    results = [(job("u1", "https://jobs.example/u"), Outcome("unconfirmed", f"{reasons.AFTER_CLICK}: {EVIL}")),
               (job("b2", "javascript:alert(1)"), Outcome("blocked", reasons.unanswered([EVIL]))),
               (job("s3", "https://jobs.example/s"), Outcome("submitted", ""))]
    text = daily.write_report(_DB([job("n4", "http://jobs.example/n")]), FetchStats(errors={"S": EVIL}), ScreenStats(),
                              results, None, datetime.now(timezone.utc), None, note=EVIL, mode="submit").read_text()
    assert "<img" not in text.replace(r"\<img", "") and "javascript:" not in text and "](http:" not in text.replace(r"\](http:", "")
    assert "## ⚠ Unconfirmed" in text and "## ❗ Apply by hand (1)" in text and "**1 unconfirmed**" in text
    by_hand = text.split("## ❗ Apply by hand")[1].split("\n## ")[0]
    assert "u1" not in by_hand
    assert "**1 submitted**" in text


def test_manual_list_and_shortlist_escape(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    row = {"id": "a`|1", "company": EVIL, "title": EVIL, "url": "http://jobs.example", "ats": "x", "resume": "SDE",
           "reason": EVIL, "stage": "unconfirmed"}

    class DB:
        def rows(self, where, *a, **k):
            return [row] if where.startswith("stage IN") else []
    text = report.write_manual_list(DB()).read_text()
    assert "Possibly already submitted" in text and "](http" not in text.replace(r"\](http", "")
    assert "`a1`" in text


def test_briefing_escapes_mail_text(tmp_path):
    from jobagent import inbox
    from jobagent.db import DB
    db = DB(tmp_path / "t.db")
    inbox.store(db, [{"msg_id": "a", "received": "2026-12-21T09:00:00+00:00", "sender": "x@y.example", "subject": "s",
                      "text": "", "links": []}],
                {"a": {"kind": "task", "company": "<i>", "action": True, "deadline": "", "link": "javascript:x",
                       "summary": "[click](https://evil.example)"}})
    text = "\n".join(inbox.briefing(db, date(2026, 12, 21)))
    assert r"\<i\>" in text and r"\[click\]" in text and "javascript:" not in text


def _fake_imap(monkeypatch, messages):
    class IMAP:
        def __init__(self, host, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, *a): pass
        def select(self, *a, **k): pass
        def search(self, *a): return "OK", [b" ".join(str(i).encode() for i in range(len(messages)))]
        def fetch(self, num, what): return "OK", [(b"", messages[int(num)])]
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", IMAP)


def _message(sender, date_header, body="code: ABCD1234", subject="Thank you for applying to Acme") -> bytes:
    m = EmailMessage()
    m["From"], m["Date"], m["Subject"] = sender, date_header, subject
    m.set_content(body)
    return m.as_bytes()


def test_date_without_a_zone_is_utc(monkeypatch):
    _fake_imap(monkeypatch, [_message("jobs@acme.example", "Mon, 21 Dec 2026 12:00:00")])
    box, since = mail.Mailbox("a@example.com", "pw"), datetime(2026, 12, 21, 11, tzinfo=timezone.utc)
    assert box.confirmations(since)[0][0] == datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
    assert box.wait_for("acme", re.compile(r"code: (\w+)"), since, timeout=5) == "ABCD1234"


def test_wait_for_checks_the_real_sender_domain(monkeypatch):
    now = "Mon, 21 Dec 2026 12:00:00 +0000"
    _fake_imap(monkeypatch, [
        _message("greenhouse.io <a@evil.example>", now, "code: EVIL0001"),
        _message("a@notgreenhouse.io", now, "code: EVIL0002"),
        _message("a@greenhouse.io.evil.example", now, "code: EVIL0003"),
        _message("No Reply <a@us.Greenhouse.io>", now, "code: GOOD0001")])
    since = datetime(2026, 12, 21, 11, tzinfo=timezone.utc)
    box = mail.Mailbox("a@example.com", "pw")
    found = box._messages("greenhouse", since, ("greenhouse.io",))
    assert [body.split()[-1] for _, _, body in found] == ["GOOD0001"]
    assert len(box._messages("greenhouse", since)) == 4       # old calls are unchanged
    assert box.wait_for("greenhouse", re.compile(r"code: (\w+)"), since, timeout=5, domains=("greenhouse.io",)) == "GOOD0001"
