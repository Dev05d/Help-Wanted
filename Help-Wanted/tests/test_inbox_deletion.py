"""Saved inbox-scan data is deleted once an application is confirmed as submitted."""
import pytest
from test_end_to_end import world  # noqa: F401  (a fixture)
from test_handover import _close, _ready, _run, _submit, applicant  # noqa: F401  (applicant is a fixture)
from test_modes import calls  # noqa: F401  (a fixture)

from jobagent import cli, config, daily, inbox
from jobagent.apply import runner
from jobagent.db import DB

SECRET = "Quokka interview with Alex"


def _save_mail(db):
    mail = {"msg_id": "m1", "received": "2026-12-21T10:00:00+00:00", "sender": "hr@acme.example", "subject": SECRET}
    inbox.store(db, [mail], {"m1": {"kind": "interview", "company": "Acme", "action": True, "deadline": "",
                                    "link": "https://acme.example/quokka", "summary": SECRET}})


def _saved(db):
    return db.conn.execute("select count(*) from inbox_items").fetchone()[0]


def _job(db):
    db.conn.execute("insert into jobs(id, source, company, title, url, ats, first_seen, last_seen) "
                    "values('1', 's', 'Acme', 'Intern', 'https://jobs.example/1', 'greenhouse', '', '')")
    return db.get("1")


@pytest.mark.parametrize("mode", ["submit", runner.HAND_OVER])
def test_a_submission_deletes_it_even_from_the_file(tmp_path, monkeypatch, mode, caplog):
    monkeypatch.setattr(config, "APPLICATIONS_CSV", tmp_path / "a.csv")
    db = DB(tmp_path / "j.db")
    _save_mail(db)
    assert b"Quokka" in db.path.read_bytes()
    runner._record(db, _job(db), runner.Outcome("submitted", "ok", [], [], ""), mode)
    with caplog.at_level("INFO"):
        assert inbox.forget_after_submit(db) == 1
    assert _saved(db) == 0 and b"uokka" not in db.path.read_bytes()
    assert "1 still open" in caplog.text and "Quokka" not in caplog.text
    _save_mail(db)                                       # a later scan is kept until the next submission
    assert inbox.forget_after_submit(db) == 0 and _saved(db) == 1


@pytest.mark.parametrize("status", ["unconfirmed", "failed", "blocked", "skip", "retry", "dry_run"])
def test_nothing_is_deleted_without_a_confirmed_submission(tmp_path, monkeypatch, status):
    monkeypatch.setattr(config, "APPLICATIONS_CSV", tmp_path / "a.csv")
    db = DB(tmp_path / "j.db")
    _save_mail(db)
    runner._record(db, _job(db), runner.Outcome(status, "why", [], [], ""), "dry_run" if status == "dry_run" else "submit")
    assert inbox.forget_after_submit(db) == 0 and _saved(db) == 1


@pytest.mark.parametrize("sent", [True, False])
def test_a_form_sent_by_the_applicant_deletes_it(world, applicant, sent):  # noqa: F811
    row = _ready(world, "greenhouse_simple")
    _save_mail(world.db)
    applicant.steps, applicant.said = [_submit if sent else _close], "no"
    out = _run(world, row, runner.HAND_OVER)
    assert (out.status == "submitted") is sent
    inbox.forget_after_submit(world.db)
    assert _saved(world.db) == (0 if sent else 1)


def _submitting(monkeypatch, tmp_path, then=lambda: None):
    monkeypatch.setattr(config, "APPLICATIONS_CSV", tmp_path / "a.csv")

    def run_apply(db, *a, **k):
        runner._record(db, db.get("1") or _job(db), runner.Outcome("submitted", "ok", [], [], ""), "submit")
        then()
        return []
    monkeypatch.setattr(runner, "run_apply", run_apply)


@pytest.mark.parametrize("stopped", [False, True])
def test_every_command_cleans_up_when_it_ends(calls, monkeypatch, tmp_path, stopped):  # noqa: F811
    def then():
        if stopped:
            raise KeyboardInterrupt
    _submitting(monkeypatch, tmp_path, then)
    db = DB(config.DB_PATH)
    _save_mail(db)
    try:
        cli.main(["apply"])
    except KeyboardInterrupt:
        assert stopped
    assert _saved(db) == 0


def test_a_killed_run_is_cleaned_up_by_the_next_command(calls, monkeypatch, tmp_path, capsys):  # noqa: F811
    monkeypatch.setattr(config, "APPLICATIONS_CSV", tmp_path / "a.csv")
    db = DB(config.DB_PATH)
    _save_mail(db)
    runner._record(db, _job(db), runner.Outcome("submitted", "ok", [], [], ""), "submit")   # and then the power goes out
    cli.main(["inbox", "list"])
    assert _saved(db) == 0 and "Quokka" not in capsys.readouterr().out


def test_the_daily_report_still_lists_the_interview(calls, monkeypatch, tmp_path):  # noqa: F811
    """Deleting before the report is written would lose the interview: the next scan starts after that email."""
    _submitting(monkeypatch, tmp_path)
    calls["daily"] = {"scan_inbox": True, "max_submissions": 1}
    monkeypatch.setattr(inbox, "scan", lambda *a, **k: None)
    from jobagent import llm
    monkeypatch.setattr(llm, "LLM", lambda private=True: None)
    monkeypatch.setattr(daily, "_confirmations", lambda since: [])
    seen = []

    def write_report(db, *a, **k):
        seen.append((_saved(db), a[7]))
        path = tmp_path / "d.md"
        path.write_text("report")
        return path
    monkeypatch.setattr(daily, "write_report", write_report)
    db = DB(config.DB_PATH)
    _save_mail(db)
    cli.main(["daily"])
    assert seen[0][0] == 1 and SECRET in "\n".join(seen[0][1])
    assert _saved(db) == 0
