"""The online review page never gets a private answer, and what it sends back is checked (fictional applicant)."""
import json

import pytest

from jobagent import approvals, config, dashboard

YN = ("Yes", "No")
SPONSOR = "Will you now or in the future require Acme to commence (‘sponsor’) an immigration case in order to employ you?"
WORK = "Are you authorized to work lawfully in the country for the position in which you are applying within Acme?"


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    return tmp_path


def ask(label, kind="radio", options=YN, value="", source="none", company="Acme"):
    f = {"id": "q", "kind": kind, "label": label, "options": list(options), "value": ""}
    return approvals.propose(f, company, "Intern", "1", value, source)


def take(tmp_path, items, typed="yes"):
    path = tmp_path / "in.json"
    path.write_text(json.dumps(items))
    return dashboard.take(path, ask=lambda prompt: typed)


def answers():
    return {a["label"]: a["value"] for a in approvals._read("approved.json")}


@pytest.mark.parametrize("label, kind, options, value", [
    (SPONSOR, "radio", YN, "No"),
    (WORK, "radio", YN, "Yes"),
    ("Are you over the age of 18?", "radio", YN, "Yes"),
    ("Race/Ethnicity", "radio", ("Asian", "White"), "Asian"),
    ("Do you hold an active security clearance?", "radio", YN, "No"),
    ("Have you ever been convicted of a felony?", "radio", YN, "No"),
    ("Do you reside in Cuba, Iran, North Korea or Syria?", "radio", YN, "No"),
    ("Location", "combobox", (), "Ann Arbor, Michigan"),
    ("Tell us anything else", "text", (), "Call me at (555) 010-0199"),
    ("Tell us something about you", "text", (), "I grew up in Ann Arbor")])
def test_private_answers_stay_here(label, kind, options, value):
    ask(label, kind, options, value, "setup answers")
    [q] = dashboard.export()
    assert q["private"] and q["ready"] and q["suggestion"] == "" and "value" not in q
    assert value not in [v for k, v in q.items() if k != "options"]


def test_ordinary_suggestions_are_shown_and_legal_ones_are_not():
    ask("Are you willing to relocate?", value="Yes", source="setup answers")
    ask("Are you bound by a non-compete agreement?", value="No", source="model")
    ask("I agree to the terms", value="Yes", source="model")
    first, restriction, consent = dashboard.export()
    assert (first["private"], first["suggestion"], first["source"]) == (False, "Yes", "setup answers")
    for q in (restriction, consent):
        assert q["sensitive"] and not q["private"] and not q["ready"] and q["suggestion"] == ""


def test_page_answers_are_saved_and_checked(_data):
    ok, bad, wide = ask("Are you willing to relocate?"), ask("Which office?", options=("NYC", "SF")), ask("Why us?", "textarea", ())
    got = take(_data, [{"id": ok, "answer": "value", "value": "Yes", "scope": "company"},
                       {"id": bad, "answer": "value", "value": "Paris", "scope": "company"},
                       {"id": wide, "answer": "value", "value": "Because", "scope": "general"},
                       {"id": "unknown", "answer": "value", "value": "Yes", "scope": "company"}])
    assert got == (1, 2) and answers() == {"Are you willing to relocate?": "Yes"} and len(approvals.pending()) == 2


def test_a_private_value_from_the_page_is_refused(_data):
    q = ask(SPONSOR)
    assert take(_data, [{"id": q, "answer": "value", "value": "Yes", "scope": "company"}]) == (0, 1)
    assert not answers()


@pytest.mark.parametrize("typed, saved", [("yes", 2), ("", 0), ("no", 0), ("y", 0), ("2", 1), ("1,2", 0), ("9", 0), ("yes 2", 0)])
def test_saved_private_answers_need_a_typed_yes_here(_data, typed, saved, capsys):
    items = [{"id": ask(q), "answer": "saved", "scope": "company"} for q in (WORK, SPONSOR)]
    assert take(_data, items, typed) == (saved, 2 - saved)
    out = capsys.readouterr().out
    assert "-> Yes" in out and "-> No" in out             # what would be sent is shown first
    assert list(answers().items()) == [(WORK, "Yes"), (SPONSOR, "No")][:saved]


def test_no_saved_answer_means_it_waits(_data):
    q = ask("Do you hold an active security clearance?")
    assert not dashboard.export()[0]["ready"]
    assert take(_data, [{"id": q, "answer": "saved", "scope": "company"}]) == (0, 1) and not answers()


def test_consent_and_secrets_never_use_a_saved_answer():
    for label in ("I agree to receive text messages", "What is your social security number?"):
        ask(label, "radio", YN, "Yes", "setup answers")
    assert not any(q["ready"] for q in dashboard.export())


STATUS = ("Yes-I hold a temporary visa status", "No-I hold a visa status that never requires sponsorship",
          "N/A-I am a US citizen or US Resident (Green Card holder)")


@pytest.mark.parametrize("label, options, work, expected", [
    (WORK, YN, {}, "Yes"),
    (WORK, YN, {"authorized_to_work_in_us": False}, "No"),
    (WORK, YN, {"authorized_to_work_in_us": None}, None),
    (WORK + " (not counting visas)", YN, {}, None),
    (SPONSOR, YN, {"requires_sponsorship_now_or_future": True}, "Yes"),
    ("Do you currently require visa sponsorship at Acme?", YN, {"requires_sponsorship_now_or_future": True}, None),
    ("Do you require sponsorship for a visa?", STATUS, {}, None),                      # on a visa: can't tell which
    ("Do you require sponsorship for a visa?", STATUS, {"us_citizen_or_permanent_resident": True}, STATUS[2]),
    ("Export laws: answer this", ("(a) a citizen of the United States;", "(b) a U.S. national"), {}, None),
    ("Export laws: answer this", ("(a) a citizen of the United States;", "(c) a lawful permanent resident of the United States"),
     {"us_citizen_or_permanent_resident": True, "green_card": "yes"}, "(c) a lawful permanent resident of the United States"),
    ("Export laws: answer this", ("(a) a citizen of the United States;", "(b) a U.S. national"),
     {"us_citizen_or_permanent_resident": True, "citizenship": "United States"}, "(a) a citizen of the United States;"),
    ("Laws including but not limited to export: answer", ("(a) a citizen of the United States;", "(b) a U.S. national"),
     {"us_citizen_or_permanent_resident": True, "citizenship": "United States"}, "(a) a citizen of the United States;")])
def test_work_facts_fit_the_wording_or_nothing(label, options, work, expected):
    profile = {**config.profile()}
    profile["work_authorization"] = {**profile["work_authorization"], **work}
    ask(label, options=options)
    assert dashboard.saved_answer(approvals.pending()[0], profile) == expected


def test_a_second_window_finds_everything_saved_already(_data, capsys):
    """Seen once: the same command had finished elsewhere while this one waited for the typed yes, and it crashed."""
    ids = [ask(q) for q in (WORK, SPONSOR)]
    items = [{"id": i, "answer": "saved", "scope": "company"} for i in ids]

    def meanwhile(answer):
        def typed(prompt):
            take(_data, items, "yes")
            return answer
        return typed
    (_data / "dashboard-answers.json").write_text(json.dumps(items), encoding="utf-8")
    assert dashboard.take(_data / "dashboard-answers.json", ask=meanwhile("yes")) == (0, 0)
    assert answers() == {WORK: "Yes", SPONSOR: "No"} and "0 still waiting" in capsys.readouterr().out


HERE, GROUP = "Have you previously worked here?", "Have you ever been employed by us or any of our subsidiaries?"


@pytest.mark.parametrize("source, value", [("none", ""), ("setup answers", "No")])
@pytest.mark.parametrize("label, company, others, ready", [
    (HERE, "Example Robotics", [], True), (GROUP, "Example Robotics", [], True),
    (HERE, "Acme Cloud, Inc.", [], False), (HERE, "Initech", [], False),              # on a resume
    (HERE, "Harbor Diner", ["Harbor Diner"], False),                                  # an employer that isn't on one
    (GROUP, "Acme Robotics", [], False), (HERE, "Acme Robotics", [], True)])          # maybe the same group
def test_a_saved_no_is_not_offered_at_a_past_employer(_data, monkeypatch, label, company, others, ready, source, value):
    profile = {**config.profile(), "other_employers": others}
    monkeypatch.setattr(config, "profile", lambda: profile)
    q = ask(label, value=value, source=source, company=company)
    assert dashboard.export()[0]["ready"] is ready
    assert take(_data, [{"id": q, "answer": "saved", "scope": "company"}]) == ((1, 0) if ready else (0, 1))
    assert answers() == ({label: "No"} if ready else {})


def test_a_saved_yes_is_offered_at_a_past_employer(_data):
    profile = {**config.profile(), "defaults": {**config.profile()["defaults"], "previously_worked_here": "Yes"}}
    ask(HERE, company="Acme Cloud")
    assert dashboard.saved_answer(approvals.pending()[0], profile) == "Yes"


@pytest.mark.parametrize("readable", ["SWE", "Cyber", None])
def test_every_resume_is_checked_and_one_that_cannot_be_read_stops_it(_data, monkeypatch, readable):
    """The page doesn't know which resume a job uses. Here only one of the three can be read."""
    from jobagent.apply import answers as planner
    monkeypatch.setattr(planner, "structured_resume", lambda kind: {"experience": []} if kind == readable else None)
    ask(HERE, company="Example Robotics")
    assert dashboard.saved_answer(approvals.pending()[0], config.profile()) is None


def test_a_job_on_only_one_resume_counts(_data, monkeypatch):
    from jobagent.apply import answers as planner
    monkeypatch.setattr(planner, "structured_resume",
                        lambda kind: {"experience": [{"company": "Quiet Harbor"}] if kind == "Generic" else []})
    ask(HERE, company="Quiet Harbor")
    assert dashboard.saved_answer(approvals.pending()[0], config.profile()) is None
