"""Approved answers: reused only for the very same question, never invented, never lost (fictional applicant)."""
import json
import stat
import threading

import pytest

from jobagent import approvals, config

Q = "Are you willing to work weekends?"


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    return tmp_path


def field(label=Q, kind="radio", options=("Yes", "No")):
    return {"id": "q", "kind": kind, "label": label, "options": list(options), "value": ""}


def ask(f=None, company="Acme", job="1", value="Yes", source="model"):
    return approvals.propose(f or field(), company, "Intern", job, value, source)


def test_propose_approves_nothing_and_is_recorded_once(_data):
    first = ask()
    assert ask(job="2", value="No", source="setup answers") == first
    [p] = approvals.pending()
    assert (p["value"], p["source"], [j["job_id"] for j in p["jobs"]]) == ("No", "setup answers", ["1", "2"])
    assert approvals.find(field(), "Acme", "1") is None
    assert ask(company="Globex") != first
    assert stat.S_IMODE((_data / "pending.json").stat().st_mode) == 0o600


def test_approve_is_private_and_leaves_the_list(_data):
    approvals.approve(ask(), "No", "company")
    assert approvals.pending() == []
    assert approvals.find(field(), "A.C.M.E", "9") == "No"
    assert approvals.find(field(), "Globex", "1") is None
    assert stat.S_IMODE((_data / "approved.json").stat().st_mode) == 0o600


def test_narrower_scope_wins():
    approvals.approve(ask(), "Yes", "general")
    approvals.approve(ask(), "No", "company")
    assert approvals.find(field(), "Acme", "1") == "No"
    assert approvals.find(field(), "Globex", "1") == "Yes"
    approvals.approve(ask(job="7"), "Yes", "job")
    assert approvals.find(field(), "Acme", "7") == "Yes"
    assert approvals.find(field(), "Acme", "8") == "No"


@pytest.mark.parametrize("changed", [
    field("Are you willing to work weekdays?"), field(Q + " (unpaid)"), field(kind="select"),
    field(options=("No", "Yes")), field(options=("Yes", "No", "Maybe")), field(options=())])
def test_a_changed_question_is_not_reused(changed):
    approvals.approve(ask(), "Yes", "general")
    assert approvals.find(changed, "Acme", "1") is None


def test_marks_spacing_and_case_do_not_change_the_question():
    approvals.approve(ask(), "Yes", "general")
    assert approvals.find(field("  are you willing to  work weekends? *", options=("YES", "no")), "x") == "YES"


@pytest.mark.parametrize("f, value", [
    (field(), "Maybe"), (field(), ""), (field(), "yes"), (field(), ["Yes"]),
    (field(kind="checkbox"), "Yes"), (field(kind="checkbox"), []), (field(kind="checkbox"), ["Yes", "Other"]),
    (field(kind="text", options=()), "  "), (field(kind="checkbox_single", options=()), "sure"),
    (field(kind="file", options=()), "x.pdf")])
def test_invalid_answers_are_refused(f, value):
    ident = ask(f)
    with pytest.raises(ValueError):
        approvals.approve(ident, value, "general")
    assert approvals.find(f, "Acme", "1") is None
    assert len(approvals.pending()) == 1


def test_valid_lists_and_boxes():
    f = field(kind="checkbox")
    approvals.approve(ask(f), ["Yes", "No"], "general")
    assert approvals.find(f, "Acme") == ["Yes", "No"]
    box = field("Join our list", "checkbox_single", ())
    approvals.approve(ask(box), "no", "general")
    assert approvals.find(box, "Acme") is False


@pytest.mark.parametrize("f, refused", [
    (field("Why us?", "textarea", ()), ["general", "company", "all"]),
    (field("I agree to arbitration"), ["general", "company"]),
    (field("I agree", "checkbox", ["I accept the arbitration agreement"]), ["general", "company"]),
    (field("I certify that my answers are true"), ["general", "company"]),
    (field("Please select one", options=["I consent", "I do not consent"]), ["general", "company"]),
    (field("I certify that I am not bound by a non-compete"), ["general", "company"]),
    (field("I agree to the privacy policy and to receive text messages"), ["general", "company"]),
    (field("I acknowledge the Privacy Notice", options=["I agree, and subscribe me to news"]), ["general", "company"]),
    (field("I acknowledge the Privacy Notice"), ["general"]),
    (field("Have you previously worked here?"), ["general"]),
    (field("Are you bound by a non-compete?"), ["general"])])
def test_scopes_that_are_not_allowed(f, refused):
    for scope in refused:
        with pytest.raises(ValueError):
            approvals.approve(ask(f), "Yes", scope)


@pytest.mark.parametrize("label", ["I acknowledge the Privacy Notice", "Have you previously worked here?",
                                   "Are you bound by a non-compete?"])
def test_company_wide_answers_that_are_allowed(label):
    approvals.approve(ask(field(label)), "Yes", "company")
    assert approvals.find(field(label), "Acme", "5") == "Yes"
    assert approvals.find(field(label), "Globex", "5") is None


def test_find_never_widens_a_stored_scope(_data):
    """A record written under older, looser rules is not used."""
    f = field("Why us?", "textarea", ())
    approvals.approve(ask(f, value="Because"), "Because", "job")
    path = _data / "approved.json"
    stored = json.loads(path.read_text())
    stored["items"][0].update(scope="general", company="", job_id="")
    path.write_text(json.dumps(stored))
    assert approvals.find(f, "Acme", "1") is None


def test_a_held_question_is_approved_one_job_at_a_time():
    f = field("I agree to arbitration")
    ask(f, job="1")
    ident = ask(f, job="2")
    approvals.approve(ident, "Yes", "job")
    assert approvals.find(f, "Acme", "1") == "Yes"
    assert approvals.find(f, "Acme", "2") is None
    assert [j["job_id"] for j in approvals.pending()[0]["jobs"]] == ["2"]


def test_skip_and_forget():
    approvals.skip(ask())
    assert approvals.pending() == []
    approvals.approve(ask(), "Yes", "general")
    approvals.approve(ask(), "No", "company")
    assert approvals.forget(field(), scope="company") == 1
    assert approvals.find(field(), "Acme") == "Yes"
    assert approvals.forget(field()) == 1
    assert approvals.find(field(), "Acme") is None


@pytest.mark.parametrize("name", ["approved.json", "pending.json"])
@pytest.mark.parametrize("content", ["", "{", "[]", '{"items": 3}', '{"items": [{}]}', "\udcff"])
def test_a_damaged_file_stops_and_is_left_alone(_data, name, content):
    ident = ask()
    path = _data / name
    path.write_bytes(content.encode("utf-8", "surrogateescape"))
    before = path.read_bytes()
    with pytest.raises(SystemExit):
        approvals.approve(ident, "Yes", "general")
    assert path.read_bytes() == before


def test_threads_lose_nothing(_data):
    errors = []

    def work(i):
        try:
            f = field(f"Question {i}?")
            approvals.approve(ask(f), "Yes", "general")
            ask(field("Shared?"), job=str(i))
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(25)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(json.loads((_data / "approved.json").read_text())["items"]) == 25
    assert len(approvals.pending()[0]["jobs"]) == 25
    assert not list(_data.glob("*.tmp"))


def run_review(monkeypatch, *typed):
    lines, prompts = iter(typed), []

    def fake(prompt=""):
        prompts.append(prompt)
        line = next(lines, EOFError)
        if isinstance(line, type):
            raise line
        return line

    monkeypatch.setattr("builtins.input", fake)
    return approvals.review(), prompts


def test_review_enter_takes_an_ordinary_suggestion(monkeypatch, capsys):
    ask()
    done, _ = run_review(monkeypatch, "", "1")
    assert done == 1 and approvals.find(field(), "Globex") == "Yes"
    assert "Suggested by the model: check it" in capsys.readouterr().out


def test_review_legal_needs_a_typed_answer_and_scope(monkeypatch, capsys):
    f = field("Do you hold a security clearance?")
    ask(f, source="setup answers", value="No")
    done, _ = run_review(monkeypatch, "", "2", "", "1")
    assert done == 1 and approvals.find(f, "Globex") == "No"
    out = capsys.readouterr().out
    assert "Legal question: answer only what you know to be true" in out and "From your setup answers" in out
    assert "type the answer" in out


def test_review_offers_only_allowed_scopes(monkeypatch):
    ask(field("I agree to arbitration"))
    done, prompts = run_review(monkeypatch, "1", "1", "3")
    assert done == 1 and prompts[1] == "Use it for: 3 this job: "


def test_review_strips_escape_codes(monkeypatch, capsys):
    f = field("Why \x1b[2Jus?\u202e", "textarea", ())
    ask(f, value="Line one\x1b]0;x\x07\nLine two\x9b31m")
    run_review(monkeypatch, "", "3")
    out = capsys.readouterr().out
    assert not {"\x1b", "\x07", "\x9b", "\u202e"} & set(out)
    assert approvals.find(f, "Acme", "1") == "Line one]0;x\nLine two31m"


@pytest.mark.parametrize("typed", [("quit",), (EOFError,), (KeyboardInterrupt,), ("1", "quit"), ("skip",)])
def test_review_stopping_keeps_what_was_done(monkeypatch, typed):
    ask(field("First?"))
    ask(field("Second?"))
    done, _ = run_review(monkeypatch, "1", "1", *typed)
    assert done == 1 and [p["label"] for p in approvals.pending()] == ["Second?"]


def test_review_numbers_and_words(monkeypatch):
    f = field("Teams?", "checkbox", ("2", "1", "3"))
    ask(f, value="", source="none")
    done, _ = run_review(monkeypatch, "1", "#1, 3", "1")
    assert done == 1 and approvals.find(f, "x") == ["2", "3"]


def test_an_answer_saved_with_select_one_in_the_list_still_counts():
    f = field("Which year are you in?", "combobox", ("Select One", "First", "Second"))
    ident = approvals.propose({**f, "options": ["First", "Second"]}, "Acme", "Intern", "1", "", "none")
    approvals.approve(ident, "Second", "company")
    items = approvals._read("approved.json")
    items[0]["key"][2].insert(0, "select one")   # as it was saved until 2026-12-25
    approvals._write("approved.json", items)
    assert approvals.find({**f, "options": ["First", "Second"]}, "Acme", "1") == "Second" == approvals.find(f, "Acme", "1")
    assert approvals.find({**f, "options": ["First", "Second", "Third"]}, "Acme", "1") is None
