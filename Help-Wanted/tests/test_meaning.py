"""Questions matched by what they ask: many wordings of one fact, and traps that must be left to the applicant."""
import copy
import json
from pathlib import Path

import pytest
import yaml

from jobagent import approvals, config
from jobagent.apply import answers, meaning
from jobagent.apply.legal import norm

YN = ["Yes", "No"]
ROW = {"id": "j1", "company": "Example Robotics", "title": "Intern", "resume": "SWE", "locations": '["San Francisco, CA"]'}
SETUP = (("How many weeks or months are you available for an internship?", "12 weeks"), ("Are you at least 18?", "Yes"), ("Can you work on site or in the office?", "Yes"),
         ("Are you currently enrolled as a student?", "Yes"))


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(meaning, "_setup", lambda: SETUP)
    monkeypatch.setattr(meaning, "_on", lambda name: True)


def f(label, kind="radio", options=YN, **kw):
    return {"id": "q", "kind": kind, "label": label, "options": list(options), "value": "", "required": True, "nth": 0, **kw}


def fact(label, row=ROW, **kw):
    return meaning.fact(f(label, **kw), row, row["company"])


@pytest.mark.parametrize("what, labels", [
    ("authorized", ["Are you authorized to work lawfully in the United States for Example Robotics?",
                    "Are you legally authorized to work in the country in which you are applying for a position?",
                    "As of today’s date, are you legally authorized to work in the country in which the position is located?",
                    "Do you have the legal right to work in the US?", "Are you eligible to work in the U.S.?",
                    "Do you have valid work authorization in the United States?", "Can you legally work in the USA?",
                    "Are you currently authorized to work in the United States?"]),
    ("sponsor", ["Will you now or in the future require visa sponsorship for employment at Example Robotics?",
                 "Will you now or in the future require Example Robotics to commence (‘sponsor’) an immigration case in order to employ you?",
                 "Do you require any type of visa sponsorship for employment in the future (i.e. student visa transfer to H1B, etc)?",
                 "Will you now or in the future require employer sponsorship or other employer assistance to obtain, extend, or "
                 "maintain authorization to work in the country in which you are applying for a position?",
                 "Do you now, or will you in the future, need sponsorship?",
                 "Will you now, or in the future, require employer immigration sponsorship (e.g., H-1B)?"]),
    ("sponsor_now", ["Do you currently require any type of visa sponsorship for employment?", "Do you require US visa sponsorship?"]),
    ("adult", ["Are you over the age of 18?", "Are you at least 18 years of age?", "Are you 18 years or older?"]),
    ("heard", ["How did you hear about this job?", "How did you first hear about us?", "How did you find this position?",
               "Where did you hear about Example Robotics?",
               "How did you learn about Example Robotics Inc.? Select all that apply.",
               "How did you hear about us? (Check all that apply)", "How did you hear about Example Robotics, LLC?"]),
    ("relocate", ["Are you willing to relocate for this position if required?", "Are you willing to relocate if needed?",
                  "Are you able to relocate to San Francisco/Bay Area for the summer?"]),
    ("onsite", ["Are you willing to work from our local office Monday-Friday?", "Are you able to work on-site 5 days a week?",
                "Are you comfortable working in person in our San Francisco office?"]),
    ("enrolled", ["Are you currently enrolled in a college or university?", "Are you a current student?"])])
def test_many_wordings_of_one_fact(what, labels):
    assert [(q, fact(q)) for q in labels] == [(q, what) for q in labels]


TRAPS = """Are you authorized to work in the United States without visa sponsorship?
Are you authorized to work in the US without restriction?
Are you not authorized to work in the United States?
Are you unable to legally work in the United States?
Are you authorized to work in Canada?
Are you authorized to work in the United States and Canada?
Are you authorized to work in the country of your residence?
Are you authorized to work in the United States for any employer?
Are you authorized to work in the United States on a permanent basis?
Is your work authorization in the United States temporary?
Does your work authorization in the United States expire?
Will you lose your work authorization in the US in the next year?
Are you authorized to work in the US under OPT or CPT?
Do you need authorization to work in the United States?
Is your spouse authorized to work in the United States?
Are you a citizen or otherwise authorized to work in the US?
Were you ever denied work authorization in the US?
Are you able to work for us?
Did you require sponsorship in the past?
Do you not require visa sponsorship?
Will you never require sponsorship?
Do you require sponsorship for a family member?
Will you require sponsorship from another employer?
Can you work without requiring sponsorship now or in the future?
Do you confirm that you do not need sponsorship?
Do you understand that we do not offer visa sponsorship?
Is it true that you require no sponsorship?
Will you require sponsorship after graduation?
Have you been sponsored for a visa before?
Do you require conference sponsorship?
If you are not a citizen, will you require sponsorship?
Will you require sponsorship? Are you authorized to work in the US?
Are you authorized to work in the United States? Are you?
If you work for us, will you require sponsorship?
Are you under 18?
Are you under the age of 18?
Are you at least 21 years of age?
Are you at least 16 years old?
Are you at least 18 or do you have a parent's consent?
Is any member of your household at least 18?
How did you hear about our culture?
How did you hear about this job? Name the employee.
How did you find working with us?
If a referral, how did you hear about this job?
Are you willing to relocate at your own expense?
Are you willing to relocate without assistance?
Are you unwilling to relocate?
Are you willing to relocate to Tokyo?
Do you need help to relocate?
Are you willing to work onsite and on weekends?
Are you willing to work in our Berlin office?
Are you unable to work in person?
Are you willing to work onsite 7 days a week?
Are you currently enrolled in a high school?
Are you currently enrolled in a graduate program?
Are you no longer enrolled in a university?
Will you be enrolled in a university after the internship?
Do you hold a security clearance?
Are you a U.S. person?
I agree to be legally authorized to work
Are you authorized to work in the United States? Select all that apply.
Do you require visa sponsorship? Check all that apply.
Do you require visa sponsorship from Example Robotics Inc.?
Are you authorized to work in the United States for Example Robotics Inc.?""".splitlines()


@pytest.mark.parametrize("label", TRAPS)
def test_a_trap_is_left_to_the_applicant(label):
    assert meaning.answer(f(label), config.profile(), ROW) is None


@pytest.mark.parametrize("label", [
    "How did you hear about Globex Inc.?", "How did you hear about our culture? Select all that apply.",
    "How did you hear about this job? Select all that apply and name the employee.",
    "How did you hear about Example Robotics Inc. competitors?"])
def test_the_harmless_extras_hide_nothing_else(label):
    assert fact(label) is None


def test_three_setup_questions_are_filled_in_one_plan():
    options = ["LinkedIn", "Friend", "Company Website", "Career fair", "Other"]
    fields = [f("Physical Address", "text", [], id="a"),
              f("Have you ever been employed by Vega Instruments or any of its subsidiaries?",
                "combobox", id="w"),
              f("How did you hear about Vega Instruments Inc.? Select all that apply.", "checkbox", options,
                id="h")]
    prompts = []

    class Model:
        def json_chat(self, system, user, max_tokens):
            prompts.append(user)
            return {"answers": {}}

    plan = answers.plan(fields, Model(), config.profile(), {**ROW, "company": "Vega Instruments"},
                        config.ROOT / "materials/SWE.pdf")
    assert {i.field["id"]: i.value for i in plan.items} == {
        "a": "123 Main St, Ann Arbor, Michigan 48104", "w": "No", "h": ["Other"]}
    assert not (plan.ask or plan.unknown or plan.essays or plan.conflicts or prompts)


@pytest.mark.parametrize("places", ['["Toronto, Canada"]', '["San Francisco, CA", "London, UK"]', "[]", "", "broken"])
def test_the_jobs_country_must_be_the_us(places):
    row = {**ROW, "locations": places}
    assert fact("Are you legally eligible to work in the country where this role is located?", row) is None
    assert fact("Do you require visa sponsorship?", row) is None
    assert fact("Are you willing to relocate?", row) is None
    assert fact("Are you authorized to work in the United States?", row) == "authorized"   # names the country itself


def test_no_company_name_can_hide_a_word():
    for name in ("Not", "Without Inc", "Sponsorship", "Canada", "Future"):
        for label in ("Are you not authorized to work in the United States?", "Do you require sponsorship without delay?",
                      "Are you authorized to work in Canada?"):
            assert meaning.answer(f(label), config.profile(), {**ROW, "company": name}) is None


def _profile(**work):
    p = copy.deepcopy(config.profile())
    p["work_authorization"].update(work)
    return p


def value(label, profile, **kw):
    hit = meaning.from_facts(f(label, **kw), profile, ROW, "Example Robotics")
    return hit and hit[1]


SPONSOR, NOW = "Will you now or in the future need sponsorship?", "Do you currently need sponsorship?"
STATUS = ["Yes-I hold a temporary visa status", "No-I hold a visa status that never needs sponsorship",
          "N/A-I am a US citizen or US Resident (Green Card holder)"]


def test_the_answer_is_the_applicants_own():
    needs, free = _profile(requires_sponsorship_now_or_future=True), _profile()
    assert (value(SPONSOR, needs), value(SPONSOR, free)) == ("Yes", "No")
    assert (value(NOW, needs), value(NOW, free)) == (None, "No")          # "yes, now or later" isn't "yes, today"
    assert value(SPONSOR, _profile(requires_sponsorship_now_or_future=None)) is None
    assert value(SPONSOR, free, options=["No", "Yes", "I'm already on an H1B"], kind="checkbox") == ["No"]
    assert value(SPONSOR, free, options=["No, I am a citizen", "Yes"]) is None   # says more than the question
    assert value("Are you authorized to work in the US?", _profile(authorized_to_work_in_us=False)) == "No"
    label = "If you are a foreign national, will you require sponsorship?"
    assert value(label, free, options=STATUS) is None                     # on a visa: none of these is certain
    assert value(label, _profile(us_citizen_or_permanent_resident=True), options=STATUS) == STATUS[2]


def _approve(label, val, kind="text", options=(), scope="general", company="Acme"):
    approvals.approve(approvals.propose(f(label, kind, options), company, "Intern", "9", val, "model"), val, scope)


def again(label, kind="text", options=(), company="Example Robotics"):
    hit = meaning.from_approved(f(label, kind, options), company, "j1")
    return hit and hit[1]


def test_an_approved_answer_serves_the_same_question_in_other_words():
    _approve("What is your desired salary?", "Negotiable")
    _approve("Which team do you prefer?", "Web", "select", ["Web", "Data"])
    assert again("Please tell us your salary expectations") == "Negotiable"
    assert again("What is your preferred team?", "select", ["Data", "Web"]) == "Web"
    for other in ("What is your current salary?", "What is your minimum desired salary?", "Is your desired salary flexible?"):
        assert again(other) is None
    assert again("Which team do you prefer?", "select", ["Web", "Data", "Robots"]) is None      # other choices
    assert again("Which team do you not prefer?", "select", ["Web", "Data"]) is None
    assert again("Please tell us your salary expectations", "textarea") is None


def test_scope_disagreement_and_legal_answers_are_respected():
    _approve("What is your desired salary?", "50", scope="company")
    assert again("Please tell us your salary expectations") is None
    assert again("Please tell us your salary expectations", company="Acme") == "50"
    _approve("What is your desired salary?", "50")
    _approve("What pay do you expect?", "60")
    assert again("Please tell us your salary expectations") is None                              # two answers
    _approve("Do you hold an active security clearance?", "No", "radio", YN)
    assert again("Please indicate: do you hold an active security clearance?", "radio", YN) is None


def test_the_form_filler_uses_it_only_when_turned_on(monkeypatch):
    fields = [f("Do you have the legal right to work in the US?"), f("Are you willing to relocate if needed?", id="r")]

    class Model:
        def json_chat(self, system, user, max_tokens):
            return {"answers": {}}

    def plan():
        return answers.plan([dict(x) for x in fields], Model(), config.profile(), ROW, config.ROOT / "materials/SWE.pdf")
    on = plan()
    assert [(i.field["id"], i.value, i.basis) for i in on.items] == [("q", "Yes", "meaning"), ("r", "Yes", "meaning")] and not on.ask
    monkeypatch.setattr(meaning, "_on", lambda name: name == "simple_answers")
    some = plan()                                                       # everyday facts only: the legal one waits
    assert [i.field["id"] for i in some.items] == ["r"] and len(some.ask) == 1
    monkeypatch.setattr(meaning, "_on", lambda name: False)
    off = plan()
    assert not off.items and len(off.ask) == 2


def test_an_optional_question_that_setup_answers_is_filled_too():
    class Model:
        def json_chat(self, *a, **kw):
            raise AssertionError("an optional question must not reach the model")
    degree = f("What degree are you currently pursuing?", options=["Associate's Degree", "Bachelor's Degree", "Master's Degree", "Other"], required=False)
    fields = [degree, f("What is your favorite color?", "text", [], required=False, id="c"),
              f("Are you authorized to work in the country of your residence?", required=False, id="l")]
    plan = answers.plan(fields, Model(), {**copy.deepcopy(config.profile()), **STUDENT}, ROW, config.ROOT / "materials/SWE.pdf")
    assert [(i.field["id"], i.value) for i in plan.items] == [("q", "Bachelor's Degree")] and not plan.ask


def test_it_is_off_unless_the_setting_says_true(monkeypatch):
    monkeypatch.undo()
    for name in ("simple_answers", "match_meaning"):
        assert meaning._on(name) is False                                # the example settings
    for said, on in ((None, False), ("yes", False), (1, False), (False, False), (True, True)):
        monkeypatch.setattr(config, "settings", lambda said=said: {"applying": {"match_meaning": said}})
        assert meaning.enabled() is on


STUDENT = {"education": [{"school": "University of Michigan", "degree": "B.S. in Computer Science", "level": "bachelor", "start": "2024-09",
                          "end": "2028-05", "expected": True}], "availability": "May 2027 to August 2027"}
LEVELS = ["Bachelor's", "Master's"]
STARTS = "This internship starts in May or June 2027. Are you available for the full 12 week length of the role?"
HYBRID = ("This internship may be remote or hybrid depending on location. Hybrid roles may require some in-office attendance. "
          "Would you be able to meet this requirement?")
BY = "By June 2028, will you complete a Bachelor’s degree in Computer Science or a related field at a four year institution?"
REFERRED = ('If "Employee Referral" was selected for "How did you hear about this position?", please enter the name of the '
            'employee who referred you. If not, please enter "N/A".')


def daily(label, **kw):
    hit = meaning.answer(f(label, **kw), {**copy.deepcopy(config.profile()), **STUDENT}, ROW)
    return hit and hit[1]


@pytest.mark.parametrize("label, kw, want", [
    (STARTS, {}, "Yes"), (HYBRID, {}, "Yes"), (BY, {}, "Yes"), (BY.replace("June 2028", "May 2028"), {}, "Yes"),
    (BY.replace("June 2028", "December 2027"), {}, "No"), ("Are you currently pursuing a Bachelor's or Master's degree?", {"options": LEVELS}, LEVELS[0]),
    ("Are you currently pursuing a Bachelor's degree?", {}, "Yes"), ("Are you currently pursuing a Master's degree?", {}, "No"),
    ("This role is only for enrolled students. Are you currently enrolled in a school?", {}, "Yes"),
    ("Please provide your date of availability.", {"kind": "text", "options": []}, "May 2027 to August 2027"),
    (REFERRED, {"kind": "text", "options": []}, "N/A"),
    ("How did you first hear about us before applying for this position?", {"options": ["LinkedIn", "Other - Job Site", "Other - Event"]}, "Other - Job Site"),
    ("How did you hear about this job?", {"options": ["LinkedIn", "Careers Page", "Other"]}, "Other"),   # found on a job list, so not on their page
    ("How did you hear about this job?", {"options": ["LinkedIn", "Indeed"]}, None),
    ("What school are you currently attending?", {"kind": "text", "options": []}, STUDENT["education"][0]["school"]),
    ("Which university do you currently attend?", {"kind": "text", "options": []}, STUDENT["education"][0]["school"])])
def test_everyday_facts(label, kw, want):
    assert daily(label, **kw) == want


def test_the_major_can_come_from_setup(monkeypatch):
    monkeypatch.setitem(STUDENT["education"][0], "degree", "Bachelor of Science")
    assert daily(BY) is None
    monkeypatch.setattr(meaning, "_setup", lambda: (*SETUP, ("What is your major?", "Computer Science")))
    assert daily(BY) == "Yes"


@pytest.mark.parametrize("label, kw", [
    (STARTS.replace("12", "16"), {}), ("The internship starts in May 2027. Are you available for the full 13 weeks?", {}), (STARTS.replace("May or June", "March or April"), {}), (STARTS.replace("May or June", "July or August"), {}),
    (STARTS.replace("available", "not available"), {}), (STARTS.replace("role?", "role in Berlin?"), {}),
    (STARTS.replace("role?", "role at 60 hours per week?"), {}), (HYBRID.replace("this requirement", "this requirement without exceptions"), {}),
    (HYBRID.replace("in-office attendance", "in-office attendance on weekends"), {}), (HYBRID, {"options": ["Yes, every day", "No"]}),
    (BY.replace("Computer Science", "Nursing"), {}), (BY.replace("Bachelor", "Master"), {}), (BY.replace("will you", "will you or your spouse"), {}),
    (BY.replace("institution", "institution with a 3.9 GPA"), {}), ("Are you currently pursuing a Bachelor's degree in Nursing?", {}),
    ("Are you currently pursuing a second Bachelor's degree?", {}), ("Are you currently pursuing a degree?", {"options": ["Bachelor's (final year)", "Master's"]}),
    ("This role is only for graduates. Are you currently enrolled in a graduate program?", {}),
    ("Please provide your date of availability for an interview.", {"kind": "text", "options": []}),
    ("Please provide the name of the employee who referred you", {"kind": "text", "options": []}), (REFERRED, {"kind": "textarea", "options": []}),
    ("What school are you currently attending?", {"options": ["Example University", "Other"]}),
    ("What school did you last attend?", {"kind": "text", "options": []}), ("What high school are you currently attending?", {"kind": "text", "options": []}),
    ("What school are you attending after graduation?", {"kind": "text", "options": []}),
    ("What type of engineering are you primarily interested in?", {"options": ["Backend", "Security"]}),
    ("What is your preferred office location?", {"options": ["Seattle", "Remote"]})])
def test_everyday_traps(label, kw):
    assert daily(label, **kw) is None


ANY_EMPLOYER = "Are you currently authorized to work for any employer in the United States?"
STATUSES = ["Yes - I have US work authorization as a Citizen or US Permanent Resident / Green Card Holder",
            "Yes - I have US work authorization via a non-immigrant visa (e.g. F-1, H-1B)", "No - I am not currently authorized to work in the US"]
CITIZEN = {"us_citizen_or_permanent_resident": True, "requires_sponsorship_now_or_future": False, "authorized_to_work_in_us": True}


def test_work_authorization_with_the_status_in_the_choice():
    assert value(ANY_EMPLOYER, _profile(**CITIZEN), options=STATUSES) == STATUSES[0]


@pytest.mark.parametrize("label, options, work", [
    (ANY_EMPLOYER, STATUSES, {"us_citizen_or_permanent_resident": False}),
    (ANY_EMPLOYER, STATUSES, {"requires_sponsorship_now_or_future": True}),
    (ANY_EMPLOYER, STATUSES, {"authorized_to_work_in_us": False}),
    (ANY_EMPLOYER, STATUSES, {"us_citizen_or_permanent_resident": None}),
    (ANY_EMPLOYER, [o.replace("a Citizen", "a Canadian citizen") for o in STATUSES], {}),
    (ANY_EMPLOYER, ["No - only as a Citizen or US Permanent Resident", *STATUSES[1:]], {}),
    (ANY_EMPLOYER, [STATUSES[0], STATUSES[0] + " (renewed)", STATUSES[2]], {}),
    (ANY_EMPLOYER.replace("currently", "not currently"), STATUSES, {}),
    (ANY_EMPLOYER.replace("the United States", "Canada"), STATUSES, {}),
    (ANY_EMPLOYER.replace("for any employer", "without restriction for any employer"), STATUSES, {})])
def test_a_status_that_may_not_be_true_is_left_to_the_applicant(label, options, work):
    assert value(label, _profile(**{**CITIZEN, **work}), options=options) is None


def _waits(tmp_path, *questions):
    from jobagent.db import DB
    from jobagent.models import Posting
    from jobagent.rules import job_id
    db, url = DB(tmp_path / "jobs.db"), "https://jobs.ashbyhq.com/x/1"
    db.upsert(Posting(source="Simplify", company="Example Robotics", title="Intern", url=url, locations=["Austin, TX"], category="Software",
                      date_posted=1, active=True, sponsorship="", degrees=[], terms=[]))
    for q in questions:
        approvals.propose(q, "Example Robotics", "Intern", job_id(url), "", "none")
    return db


def test_a_waiting_question_that_can_be_answered_by_now_leaves_the_list(tmp_path):
    heard = f("How did you learn about Example Robotics Inc.? Select all that apply.", kind="checkbox", options=["LinkedIn", "Company Website", "Other"])
    office, person = f("Which team do you prefer?", options=["A", "B"]), f("Are you a U.S. person?")
    db = _waits(tmp_path, heard, office, person)
    assert answers.drop_answered(db) == 1
    assert {p["label"] for p in approvals.pending()} == {office["label"], person["label"]}
    assert approvals._read("approved.json") == []   # taken off the list, nothing approved: the form decides again
    assert answers.drop_answered(db) == 0


def test_a_question_for_an_unknown_job_keeps_waiting(tmp_path):
    db = _waits(tmp_path)
    approvals.propose(f("How did you hear about us?", kind="text", options=[]), "Gone Co", "Intern", "nojob", "", "none")
    assert answers.drop_answered(db) == 0 and len(approvals.pending()) == 1


# ---- saved setup answers, used as they are (owner, 2026-12-23) ----
COUNTRIES = ("Is your most recent country of (1) citizenship or (2) permanent residency one of the following countries: "
             "North Korea; Syria; Iran; or Cuba?")
EVER = ("Have you ever worked for RV Tech and/or Example, in any capacity, including as a contractor/contingent worker, or as an RV Tech "
        "VW Group Partner?")
EVER_CHOICES = ["Yes - I am a previous intern", "Yes - I am a previous full-time employee", "No - I have never worked at RV Tech, Example, or as a VW Group Partner"]
CONTRACT = "Are you currently working as a contract or contingent worker at RV Tech?"
CONTRACT_CHOICES = ["Yes - I am a current contractor or contingent worker", "No - I am not a current contractor or contingent worker"]
LIST_ASK = "Are you a citizen of any country on a list the form shows? (say which countries you are a citizen of)"
CRIME, NON_COMPETE = "Have you ever been convicted of a crime?", "Are you bound by a non-compete or similar agreement?"
HERE, EMPLOYED = "Have you worked for this company before?", "Have you ever been employed by this company?"


@pytest.fixture
def said(monkeypatch):
    """Saved setup answers: {question in plain words: answer}, with the shipped patterns."""
    entries = yaml.safe_load((Path(__file__).parents[1] / "config/answers.example.yaml").read_text(encoding="utf-8"))
    patterns = {e["ask"]: e["match"] for e in entries}

    def use(**extra):
        saved = {LIST_ASK: "No", CRIME: "No", NON_COMPETE: "No", HERE: "No", EMPLOYED: "No", "Do you have a valid driver's license?": "Yes",
                 "Do you have relatives working at the company? (used for every company)": "No", **extra}
        rows = tuple((patterns[q], q, a) for q, a in saved.items() if a is not None)
        monkeypatch.setattr(meaning, "_saved", lambda: rows)
        monkeypatch.setattr(answers, "extra_answers", lambda: tuple((m, a) for m, _, a in rows))
    use()
    return use


def filled(label, options=YN, kind="radio", company="Example Robotics"):
    class Model:
        def json_chat(self, system, user, max_tokens):
            return {"answers": {}}
    row = {**ROW, "company": company}
    plan = answers.plan([f(label, kind, options)], Model(), config.profile(), row, config.ROOT / "materials/SWE.pdf")
    return plan.items[0].value if plan.items and not plan.ask else None


@pytest.mark.parametrize("label, options, want", [
    (COUNTRIES, YN, "No"), (EVER, EVER_CHOICES, EVER_CHOICES[2]), (CONTRACT, CONTRACT_CHOICES, CONTRACT_CHOICES[1]),
    ("Have you ever worked for Example Robotics?", YN, "No"), ("Have you previously been employed at Example Robotics or one of our other subsidiaries?", YN, "No"),
    ("Have you ever been convicted of a crime?", YN, "No"), ("Are you bound by a non-compete agreement?", YN, "No"),
    ("Do you have a valid driver's license?", YN, "Yes"), ("Do you have any relatives working at Example Robotics?", YN, "No")])
def test_a_saved_answer_is_used_without_asking(said, label, options, want):
    assert filled(label, options) == want


@pytest.mark.parametrize("label, options", [
    (COUNTRIES.replace("Cuba?", "China?"), YN),                       # the made-up applicant's own country
    (COUNTRIES.replace("Cuba?", "Ruritania?"), YN), (COUNTRIES.replace("one of", "not one of"), YN),
    ("Which of the following countries are you a citizen of?", ["Iran", "Cuba", "None"]),
    ("Have you ever been convicted of a crime or had a driving violation?", YN), ("Have you never been convicted of a crime?", YN),
    ("Have you ever been convicted of a crime? Please explain.", YN), ("Has a family member ever been convicted of a crime?", YN),
    ("Are you free of any non-compete agreement?", YN), ("Are you bound by a non-compete or a non-solicitation agreement?", YN),
    ("Are you willing to sign a non-compete agreement?", YN), ("I am bound by a non-compete agreement", YN),
    ("Have you ever worked for a competitor of Example Robotics?", YN), ("Have you ever worked for a government?", YN),
    ("Have you ever worked for Example Robotics or applied before?", YN), ("If you have ever worked for us, did you leave in good standing?", YN),
    ("Have you ever worked for Acme Cloud?", YN), (EVER.replace("RV Tech and/or Example", "Acme Cloud"), EVER_CHOICES),   # an employer on the resume
    (EVER, [*EVER_CHOICES[:2], "No - and I have no family there"]), (EVER, [*EVER_CHOICES, "No"]), (EVER, EVER_CHOICES[:2]),
    (CONTRACT.replace("RV Tech", "your current job"), CONTRACT_CHOICES),
    ("Do you have a valid driver's license and your own car?", YN), ("Are you a U.S. person?", YN)])
def test_a_question_that_asks_more_than_was_saved_still_stops(said, label, options):
    assert filled(label, options) is None


@pytest.mark.parametrize("label, want", [
    ("Have you been previously employed with us?", "No"), ("Have you been employed by us before?", "No"),
    ("Have you been formerly employed by Example Robotics?", "No"), ("Have you been employed by a competitor?", None),
    ("Have you been previously employed with us or a government?", None), ("Have you been previously employed with Acme Cloud?", None),
    ("Have you been previously interviewed with us?", None), ("Have you not been previously employed with us?", None)])
def test_workdays_wording_of_past_work(said, label, want):
    assert filled(label) == want


CLEARED = "Have you ever applied for a U.S. security clearance before?"


def _applied_here(monkeypatch, tmp_path):
    """The applicant has applied to this company before, which used to answer any question about applying with Yes."""
    from jobagent import history
    monkeypatch.setattr(config, "APPLICATIONS_CSV", tmp_path / "applications.csv")
    history.append(config.APPLICATIONS_CSV, [{"applied_at": history.now_str(), "company": "Example Robotics", "title": "A", "status": "submitted"}])


@pytest.mark.parametrize("label", ["Have you applied for a security clearance before?", "Have you ever applied for a security clearance?",
                                   "Have you previously applied for a U.S. security clearance?"])
def test_a_past_clearance_application_gets_the_saved_answer(said, label, tmp_path, monkeypatch):
    _applied_here(monkeypatch, tmp_path)
    said(**{CLEARED: "No"})
    assert filled(label) == "No"
    said(**{CLEARED: "Yes, in 2020"})
    assert filled(label) is None                                      # more than yes or no: the applicant is asked


@pytest.mark.parametrize("label", ["Will you apply for a security clearance prior to your start date?", "Will you apply for a visa before your start date?",
                                   "Did you apply for OPT before graduating?", "Were you ever denied after you applied for a security clearance before?"])
def test_applying_for_something_else_is_not_applying_here(said, label, tmp_path, monkeypatch):
    _applied_here(monkeypatch, tmp_path)
    said(**{CLEARED: "No"})
    assert filled(label) is None
    assert filled("Have you applied to Example Robotics before?") == "Yes"


@pytest.mark.parametrize("label", [
    "First name of the employee who referred you", "Last name of your relative who works here", "Last name of your reference",
    "First name of emergency contact", "Preferred name of your most recent supervisor", "Family name of parent or guardian",
    "Link to your supervisor's LinkedIn", "GitHub username of your referrer", "University email of your referrer"])
def test_a_box_about_another_person_stays_blank(label):
    """the owner, 2026-12-23: leave a relative's or referrer's name blank. These boxes got the applicant's own name."""
    class Model:
        def json_chat(self, system, user, max_tokens):
            return {"answers": {}}
    for required in (False, True):
        plan = answers.plan([f(label, "text", [], required=required)], Model(), config.profile(), ROW, config.ROOT / "materials/SWE.pdf")
        assert (plan.items, plan.ask) == ([], [label] if required else [])   # a required box can't stay blank: ask


@pytest.mark.parametrize("label", ["First Name", "Legal first name", "First name (as on your ID)", "Last name", "Family name", "Surname", "Preferred name",
                                   "Your email", "School email", "LinkedIn profile", "GitHub URL"])
def test_the_applicants_own_boxes_are_still_filled(label):
    assert answers._deterministic(f(label, "text", []), config.profile(), ROW).value


PHONE = "What type of phone number is yours? (for example Mobile)"


@pytest.mark.parametrize("label, saved_as, options, want", [
    ("Phone Device Type", "Mobile", [], "Mobile"),                      # Workday reads its list only when it is opened
    ("Phone Type", "Mobile", ["Home", "Mobile"], "Mobile"), ("Type of phone number", "Mobile", ["Landline", "Mobile"], "Mobile"),
    ("Phone Device Type", "Mobile", ["Home", "Work"], None), ("Phone Device Type", None, [], None),
    ("Phone Device Type", "Say mobile unless it is a landline", [], None), ("Emergency contact phone type", "Mobile", [], None),
    ("What type of phone do you prefer to develop for?", "Mobile", [], None)])
def test_the_saved_phone_type_is_used(said, label, saved_as, options, want):
    said(**{PHONE: saved_as})
    assert filled(label, options, "combobox") == want


def test_a_saved_yes_to_past_work_or_none_at_all_still_asks(said):
    said(**{HERE: "Yes", EMPLOYED: "Yes"})
    assert filled(EVER, EVER_CHOICES) is None and filled(CONTRACT, CONTRACT_CHOICES) is None
    said(**{HERE: None, EMPLOYED: None, CRIME: None, LIST_ASK: "Canada"})
    assert filled(EVER, EVER_CHOICES) is None and filled(CRIME) is None and filled(COUNTRIES) is None


def test_saved_legal_answers_follow_the_switch(said, monkeypatch):
    monkeypatch.setattr(meaning, "_on", lambda name: name == "simple_answers")
    assert filled(COUNTRIES) is None and filled(EVER, EVER_CHOICES) is None


def test_a_corporate_website_is_the_company_website():
    top = ["AI Search", "Campus", "Corporate Website", "Job Board", "Networking", "Recruiting Event", "Social Media"]
    assert meaning._heard_option(top, "Career website or company website") == "Corporate Website"


@pytest.mark.parametrize("label, shows, kept", [
    ("State", "Michigan", True), ("State", "Ohio", False), ("How Did You Hear About Us?", "Corporate Website", True),
    ("How Did You Hear About Us?", "Campus", False), ("Have you ever been employed by Example Robotics?", "No", True),
    ("Have you ever been employed by Example Robotics?", "Yes", False)])
def test_a_draft_that_already_shows_the_answer_is_kept(said, label, shows, kept):
    """A second Workday run: the draft was filled, its lists weren't opened, and the applicant was asked again."""
    class Model:
        def json_chat(self, *a, **kw):
            return {"answers": {}}
    profile = copy.deepcopy(config.profile())
    profile["defaults"]["how_did_you_hear"] = "Career website or company website"
    plan = answers.plan([f(label, "combobox", [], value=shows)], Model(), profile, ROW, config.ROOT / "materials/SWE.pdf")
    assert not plan.items and bool(plan.ask) != kept     # kept: nothing to refill, nothing to ask


@pytest.mark.parametrize("label, saved_as, kind, want", [
    ("What is your desired salary?", "31", "textarea", "31"), ("Salary expectations", "31", "text", "31"), ("Desired Compensation", "$31/hour", "text", "$31/hour"),
    ("What are your salary expectations for this role?", "31", "number", "31"), ("Expected hourly rate", "31", "text", "31"),
    ("Expected annual salary", "31", "text", None), ("Expected hourly rate", "65000", "text", None), ("Desired salary", "Open to discuss", "number", None),
    ("What is your current salary?", "31", "text", None), ("What is your minimum desired salary?", "31", "text", None),
    ("What is your desired salary and why?", "31", "textarea", None), ("What is your desired salary?", None, "textarea", None)])
def test_the_saved_pay_expectation_is_used(said, label, saved_as, kind, want):
    said(**{"What pay do you expect?": saved_as})
    assert filled(label, [], kind) == want


def test_a_draft_that_shows_an_approved_answer_is_not_asked_about_again():
    label, choices = "How many years of experience do you have?", ["Select One", "Less than 1 Year", "2-4 Years", "5+ Years"]
    _approve(label, "2-4 Years", "combobox", choices)

    def find(shows, **kw):
        return approvals.find(f(label, "combobox", [], value=shows, **kw), "Acme", "1")
    assert find("2-4 Years") == "2-4 Years"
    assert find("5+ Years") is None and find("") is None                                  # shows something else, or nothing
    assert approvals.find(f("Years of experience", "combobox", [], value="2-4 Years"), "Acme", "1") is None
    assert approvals.find(f(label, "combobox", ["2-4 Years", "9 Years"], value="2-4 Years"), "Acme", "1") is None   # the list changed
    _approve(label, "5+ Years", "combobox", choices, scope="company")
    assert approvals.find(f(label, "combobox", [], value="2-4 Years"), "Acme", "1") is None      # the narrower answer wins


NOTE = "Have you previously been employed by Example Robotics? "


@pytest.mark.parametrize("label, want", [
    (NOTE + "CURRENT EMPLOYEES: Please apply via your internal Workday account instead.", "No"),
    (NOTE + "If you are a current employee, please apply through the internal career site.", "No"),
    (NOTE + "(Current employees, please log in to Workday to apply)", "No"),
    (NOTE + "If you are a former contractor, answer Yes.", None), (NOTE + "Current employees: please answer Yes.", None),
    (NOTE + "Please apply for a badge.", None), (NOTE + "Current employees: please apply internally. Contractors count as employees.", None),
    ("Have you previously been employed by Acme Cloud? Current employees: please apply internally.", None)])
def test_a_note_for_current_employees_does_not_change_the_question(said, label, want):
    assert filled(label) == want


BOXES = ["Yes, I have a disability, or have had one in the past", "No, I do not have a disability and have not had one in the past", "I do not want to answer"]


def _government_form(disability="No", boxes=BOXES, label="Please check one of the boxes below:", language="English"):
    class Model:
        def json_chat(self, *a, **kw):
            return {"answers": {}}
    profile = copy.deepcopy(config.profile())
    profile["eeo"]["disability"] = disability
    fields = [f("Language", "combobox", [], value=language, id="l"), f("Date", "date_parts", [], id="d", format="MM/DD/YYYY"),
              f(label, "checkbox", boxes, id="b")]
    plan = answers.plan(fields, Model(), profile, ROW, config.ROOT / "materials/SWE.pdf")
    return {i.field["id"]: i.value for i in plan.items}, plan.ask


@pytest.mark.parametrize("disability, box", [("No", BOXES[1]), ("Yes", BOXES[0]), ("I do not want to answer", BOXES[2])])
def test_the_government_disability_form_is_filled_from_setup(disability, box):
    today = __import__("datetime").date.today().isoformat()
    assert _government_form(disability) == ({"b": [box], "d": today}, [])                       # the language shown is left alone
    assert _government_form(disability, language="")[0] == {"b": [box], "d": today, "l": "English"}


def test_other_boxes_dates_and_languages_are_still_asked():
    for changed in ({"disability": ""}, {"boxes": BOXES[:2]}, {"boxes": [*BOXES[:2], "Other"]}, {"label": "Please check one of the boxes below if you need help:"}):
        got, ask = _government_form(**changed)
        assert "b" not in got and "d" not in got and ask, changed


def _plain(label, options=(), kind="text", profile=None):
    return meaning._spelled_out({"label": label, "kind": kind, "options": list(options)}, profile or config.profile(), {"resume": "SWE", "title": "Intern", "company": "Acme"})


def test_plain_facts_are_written_out(monkeypatch):
    from jobagent.apply import answers
    from jobagent.apply.forms import _US_STATES
    p = {**config.profile(), "name": {"first": "Alex", "last": "Rivera", "preferred": "Lex"},
         "links": {"linkedin": "https://linkedin.com/in/x", "github": "https://github.com/x", "website": "https://x.example"},
         "education": [{"degree": "Bachelor of Science", "school": "State University", "start": "2025-09", "end": "2028-05", "expected": True}]}
    p["contact"] = {**p["contact"], "email": "x@example.com", "address": {**p["contact"]["address"], "state": "Ohio"}}
    assert _plain("Education History", profile=p)[1].endswith("State University, September 2025 to May 2028 (expected)")
    assert _plain("Preferred First & Last Name", profile=p)[1] == "Lex Rivera"
    assert _plain("Website LinkedIn, Github, Portfolio", profile=p)[1] == "LinkedIn: https://linkedin.com/in/x, GitHub: https://github.com/x, Website: https://x.example"
    assert _plain("LinkedIn and portfolio", profile={**p, "links": {"linkedin": "https://linkedin.com/in/x"}}) is None   # one is missing
    assert _plain("Email If you are a Acme employee, please enter your Acme email", profile=p)[1] == "x@example.com"
    states = [v.title() for v in _US_STATES.values()]
    assert _plain("Current Location", ["Not in the U.S.", *states], "select", p) == ("state", "Ohio")
    assert _plain("Current Location", ["Ohio", "Texas"], "select", p) is None
    assert _plain("Education requirements", profile=p) is None and _plain("Your manager's education", profile=p) is None
    monkeypatch.setattr(answers, "resume_skills", lambda kind: ["Python", "SQL"])
    assert _plain("Do you have experience with Python?")[1] == "Yes" and _plain("Do you have experience with SQL?", ["Yes", "No"], "radio")[1] == "Yes"
    for other in ("Do you have experience with Rust?", "Do you have experience with Python and Rust?", "Do you have 3 years of experience with Python?", "Do you have professional experience with Python?"):
        assert _plain(other, ["Yes", "No"], "radio") is None


def test_never_other_in_the_heard_list(monkeypatch):
    assert meaning._heard_option(["LinkedIn", "Other"], "Company website") == "Other"
    monkeypatch.setattr(meaning, "_setup", lambda: (('If you pick "Other" and a form asks you to explain, what should it say?', "just don't pick other"),))
    assert meaning._heard_option(["LinkedIn", "Other"], "Company website") is None


def test_a_box_for_several_links_gets_them_all_and_a_state_list_the_home_state(monkeypatch):
    from jobagent.apply import answers
    from jobagent.apply.forms import _US_STATES
    links = {"linkedin": "https://linkedin.com/in/x", "github": "https://github.com/x"}
    assert answers._own_link(norm("LinkedIn, Github, Portfolio"), links) is None
    assert answers._own_link(norm("LinkedIn"), links) == links["linkedin"]
    p = {**config.profile()}
    p["contact"] = {**p["contact"], "address": {**p["contact"]["address"], "state": "Ohio"}}
    monkeypatch.setattr(meaning, "_on", lambda name: True)
    row = {"company": "Acme", "id": "1", "title": "Intern", "resume": "SWE"}
    states = ["Not a current US resident", *(v.title() for v in _US_STATES.values())]
    assert meaning._answer({"label": "Current Location", "kind": "select", "options": states}, p, row)[1] == "Ohio"


@pytest.mark.parametrize("label, want", [
    ("Are you comfortable coming into the office three days a week?", False),
    ("Are you comfortable with ambiguity? Tell us about a time.", True),
    ("Do you have a side project you would like to share?", True),
    ("Why are you applying?", True),
])
def test_a_plain_yes_or_no_in_a_big_box_is_no_essay(label, want):
    assert answers.is_essay({"label": label, "kind": "textarea", "options": [], "required": True}) is want


def test_a_box_for_your_urls_gets_the_saved_links():
    p = {**config.profile(), "links": {"linkedin": "https://linkedin.com/in/x", "github": "https://github.com/x", "website": "https://x.example"}}
    said = lambda label: meaning._spelled_out({"label": label, "kind": "textarea", "options": []}, p, {"resume": "SWE"})  # noqa: E731
    assert said("Your URLs: GitHub, LinkedIn, personal website, whatever.")[1] == "LinkedIn: https://linkedin.com/in/x, GitHub: https://github.com/x, Website: https://x.example"
    assert said("Share your GitHub and website, and describe your best project") is None
