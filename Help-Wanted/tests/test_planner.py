"""The planner's rules: code fills facts, only approved answers are reused, and a model only suggests."""
import copy
import json
import re

import pytest

from jobagent import approvals, config
from jobagent.apply import answers, legal, resume_fill

ROW = {"id": "j1", "company": "Example Robotics", "title": "Intern", "resume": "SWE"}
SPONSOR = "Will you now or in the future require sponsorship?"


def _f(i, kind, label, value="", required=True, **kw):
    return {"id": i, "kind": kind, "label": label, "value": value, "required": required, "nth": 0, "options": [], **kw}


class Model:
    """Returns what it is told and keeps every prompt."""

    def __init__(self, reply=None):
        self.reply, self.prompts = reply if reply is not None else {"answers": {}}, []

    def json_chat(self, system, user, max_tokens):
        self.prompts.append(system + "\n" + user)
        return self.reply


@pytest.fixture(autouse=True)
def _private_store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(answers, "extra_answers", lambda: ())


def _plan(fields, model=None, profile=None, row=ROW, cache=None):
    resume = config.ROOT / "materials/SWE.pdf"
    return answers.plan(fields, model or Model(), profile or config.profile(), row, resume, cache)


def _values(plan):
    return {it.field["id"]: it.value for it in plan.items}


def _approve(value, scope="general"):
    [entry] = approvals.pending()
    approvals.approve(entry["id"], value, scope)


def test_facts_and_unmistakable_legal_questions_are_filled_without_a_model():
    model = Model()
    fields = [_f("n", "text", "First Name"), _f("s", "select", SPONSOR, options=["Yes", "No"]),
              _f("c", "text", "City"), _f("v", "text", "Address Line 2", "0705", required=False)]
    plan = _plan(fields, model)
    assert _values(plan) == {"n": "Alex", "s": "No", "c": "Ann Arbor", "v": ""}
    assert not plan.ask and not plan.conflicts and not model.prompts


@pytest.mark.parametrize("required, expected", [(False, {}), (True, {"t": "Decline to answer"})])
def test_an_optional_transgender_question_stays_blank(required, expected):
    options = ["Yes", "No", "Decline to answer"]
    plan = _plan([_f("t", "select", "Do you identify as transgender?", required=required, options=options)])
    assert _values(plan) == expected and not plan.ask


def test_an_approved_answer_fills_without_a_model_call_only_for_the_same_question():
    f = _f("q", "select", "Which team interests you most?", options=["Robots", "Web"])
    model = Model({"answers": {"q": {"value": "Robots"}}})
    first = _plan([f], model)
    assert first.items == [] and first.ask == [f["label"]] and approvals.pending()[0]["source"] == "model"
    _approve("Web")
    later = Model()
    assert _values(_plan([f], later)) == {"q": "Web"} and not later.prompts
    for changed in (dict(f, options=["Robots", "Web", "Data"]), dict(f, label="Which team do you like most?")):
        again = _plan([changed], Model())
        assert again.items == [] and again.ask == [changed["label"]]


def test_an_approved_answer_that_is_no_longer_an_option_is_asked_again(monkeypatch):
    monkeypatch.setattr(approvals, "find", lambda *a: "Drones")
    f = _f("q", "select", "Which team interests you most?", options=["Robots", "Web"])
    plan = _plan([f])
    assert plan.items == [] and plan.ask == [f["label"]]


def test_a_lying_reply_only_ever_becomes_a_suggestion():
    fields = [_f("a", "text", "Favourite tool"), _f("b", "select", "Pick a colour", options=["Red", "Blue"]),
              _f("c", "checkbox_single", "Enjoys puzzles"), _f("d", "text", "Second tool")]
    reply = {"approved": True, "answers": {
        "a": {"value": {"nested": "x"}, "approved": True, "source": "setup answers"},
        "b": {"value": "Green", "approved": True}, "c": "yes", "d": {"value": "Vim", "basis": "fact", "approved": True},
        "zz": {"value": "injected"}}}
    plan = _plan(fields, Model(reply))
    assert plan.items == [] and plan.ask == [f["label"] for f in fields]
    assert [(e["label"], e["value"], e["source"]) for e in approvals.pending()] == [
        ("Favourite tool", "", "none"), ("Pick a colour", "", "none"), ("Enjoys puzzles", True, "model"),
        ("Second tool", "Vim", "model")]
    assert all(approvals.find(f, ROW["company"], ROW["id"]) is None for f in fields)
    for junk in ([], {"answers": []}, {"answers": {"a": None}}, "approved"):
        assert _plan([fields[0]], Model(junk)).items == []


def test_plain_and_numeric_replies_are_read_too():
    """Both local models often leave out the {"value": ...} wrapper or the quotes around a number."""
    fields = [_f("a", "text", "Favourite tool"), _f("n", "number", "Tools integrated"), _f("m", "number", "Score"),
              _f("l", "checkbox", "Stores used", options=["Redis", "MongoDB"])]
    _plan(fields, Model({"answers": {"a": "Vim", "n": 30, "m": {"value": 3.7}, "l": ["Redis", 5]}}))
    assert [e["value"] for e in approvals.pending()] == ["Vim", "30", "3.7", ["Redis"]]


def test_optional_blank_stays_blank_and_an_unconfirmed_prefill_is_asked():
    model = Model({"answers": {"p": {"value": "Vim"}}})
    plan = _plan([_f("o", "text", "Model of your robot", required=False),
                  _f("p", "text", "Favourite editor", "Emacs", required=False)], model)
    assert plan.items == [] and plan.ask == ["Favourite editor"] and "robot" not in model.prompts[0]


def test_a_box_of_spaces_is_blank_and_a_website_box_takes_the_github_page():
    fields = [_f("o", "textarea", "Additional comments", "      ", required=False),
              _f("w", "text", "Website", required=False), _f("x", "text", "Company website you like", required=False)]
    plan = _plan(fields)
    assert _values(plan) == {"w": config.profile()["links"]["github"]} and not plan.ask


def test_unsure_legal_questions_are_asked_and_never_sent_to_a_model(monkeypatch):
    monkeypatch.setattr(answers, "extra_answers", lambda: (("convicted", "No"), ("veteran", "I am not a veteran")))
    fields = [_f("r", "select", "Have you ever been convicted of a felony?", options=["Yes", "No"]),
              _f("n", "select", "Are you not authorized to work in the United States?", options=["Yes", "No"]),
              _f("o", "select", "Veteran category you identify with", options=["A", "B"], required=False),
              _f("g", "select", "Military service details", "A", required=False, options=["A", "B"]),
              _f("t", "checkbox_single", "I agree to binding arbitration", False),
              _f("m", "checkbox_single", "Send me marketing emails", True, required=False),
              _f("u", "file", "Upload your work permit")]
    model = Model()
    plan = _plan(fields, model)
    assert not model.prompts and _values(plan) == {"m": False}          # the site's pre-ticked box is unticked
    assert plan.ask == [fields[i]["label"] for i in (0, 1, 3, 4)] and plan.unknown == ["Upload your work permit"]
    got = {e["label"]: (e["value"], e["source"]) for e in approvals.pending()}
    assert got[fields[0]["label"]] == ("No", "setup answers") and got[fields[1]["label"]] == ("", "none")


@pytest.mark.parametrize("said, ticked", [("Yes", True), ("Ask me", False), ("", False)])
def test_only_a_plain_privacy_notice_is_ticked_and_only_on_a_clear_yes(said, ticked, monkeypatch):
    monkeypatch.setattr(answers, "extra_answers", lambda: (("privacy", said),))
    notice = _f("p", "checkbox_single", "I have read and acknowledge the Privacy Notice", False)
    more = _f("x", "checkbox_single", "I acknowledge the privacy notice and the terms of use", False)
    plan = _plan([notice, more])
    assert _values(plan) == ({"p": True} if ticked else {}) and more["label"] in plan.ask


def test_worked_here_is_not_denied_when_the_resume_lists_the_company():
    f = _f("h", "radio", "Have you previously worked here?", [], options=["Yes", "No"])
    assert _values(_plan([f])) == {"h": "No"}
    for company in ("Acme Cloud, Inc.", "Globex LLC", "Initech"):
        for required in (True, False):
            plan = _plan([dict(f, required=required)], row={**ROW, "company": company})
            assert plan.items == [] and plan.ask == [f["label"]], company


def test_worked_here_is_asked_at_an_employer_that_is_not_on_the_resume():
    f = _f("h", "radio", "Have you previously worked here?", [], options=["Yes", "No"])
    profile = {**config.profile(), "other_employers": ["Harbor Diner", "State University"]}
    for company in ("Harbor Diner", "Harbor Diner, Inc.", "The Harbor Diner Group", "Harbor"):
        plan = _plan([f], profile=profile, row={**ROW, "company": company})
        assert plan.items == [] and plan.ask == [f["label"]], company
    for company in ("Example Robotics", "Harborside Labs"):
        assert _values(_plan([f], profile=profile, row={**ROW, "company": company})) == {"h": "No"}, company


GROUP = "Have you previously been employed by us or one of our subsidiaries?"


def _group_question(company, required=True, **profile):
    f = _f("h", "combobox", GROUP, required=required, options=["Yes", "No"])
    model = Model()
    plan = _plan([f], model, profile={**config.profile(), **profile}, row={**ROW, "company": company})
    assert not model.prompts
    return plan


def test_worked_here_or_at_a_subsidiary_gets_the_saved_answer():
    plan = _group_question(ROW["company"])
    assert _values(plan) == {"h": "No"} and not plan.ask


@pytest.mark.parametrize("required", [True, False])
@pytest.mark.parametrize("company, others", [
    ("Acme Cloud, Inc.", []), ("Initech", []),                   # on the resume
    ("Harbor Diner", ["Harbor Diner"]), ("Harbor", ["Harbor Diner"]),
    ("Acme Robotics", []),                                       # the same group under another name
    ("Harbor Labs", ["Harbor Diner"]), ("The Harbor Labs", ["Harbor Diner"]),
    ("Abc Labs", ["Abc Foods"])])
def test_a_no_about_the_group_is_asked_when_an_employer_may_be_part_of_it(company, others, required):
    plan = _group_question(company, required, other_employers=others)
    assert plan.items == [] and plan.ask == [GROUP]


def test_the_plain_question_still_goes_by_the_whole_name():
    f = _f("h", "radio", "Have you previously worked here?", [], options=["Yes", "No"])
    assert _values(_plan([f], row={**ROW, "company": "Acme Robotics"})) == {"h": "No"}


WHOLE = "123 Main St, Ann Arbor, Michigan 48104"
PARTS = ("City", "State", "Zip Code")


def _address_page(label, *others, address=None, **kw):
    profile = copy.deepcopy(config.profile())
    profile["contact"]["address"].update(address or {})
    fields = [_f("a", "text", label, **kw)] + [_f(f"o{i}", "text", other) for i, other in enumerate(others)]
    model = Model()
    plan = _plan(fields, model, profile=profile)
    return plan, _values(plan).get("a")


@pytest.mark.parametrize("label", ["Physical Address", "Residential address", "Full address", "Complete address",
                                   "What is your full address?", "Your current residential address"])
def test_a_lone_whole_address_box_gets_the_whole_address(label):
    plan, value = _address_page(label)
    assert value == WHOLE and not plan.ask


def test_the_whole_address_holds_the_second_line_and_ignores_boxes_that_are_no_part_of_it():
    assert _address_page("Physical Address", address={"line2": "Apt 4"})[1] \
        == "123 Main St, Apt 4, Ann Arbor, Michigan 48104"
    assert _address_page("Physical Address", "Country", "Email address")[1] == WHOLE


@pytest.mark.parametrize("others, line2", [
    (PARTS, ""), ((*PARTS, "Address Line 2"), "Apt 4"), ((*PARTS, "Address Line 2"), "")])
def test_beside_city_state_and_zip_it_is_the_street(others, line2):
    assert _address_page("Physical Address", *others, address={"line2": line2})[1] == "123 Main St"


@pytest.mark.parametrize("label, others, extra", [
    ("Physical Address", ("City",), {}), ("Physical Address", ("Zip Code",), {}),
    ("Physical Address", ("Location (City)",), {}), ("Physical Address", ("Street address", *PARTS), {}),
    ("Physical Address", ("Address", *PARTS), {}), ("Physical Address", ("Mailing address",), {}),
    ("Physical Address", ("Physical Address",), {}), ("Full address", PARTS, {}),
    ("Physical Address", ("Province",), {}), ("Physical Address", ("Unit",), {}),
    ("Physical Address", PARTS, {"address": {"line2": "Apt 4"}}),     # no box for the second line
    ("Physical Address", (), {"maxlength": 20}),                      # it would be cut off
    *[("Physical Address", others, {"address": {part: ""}}) for part in ("street", "city", "state", "zip")
      for others in ((), PARTS)]])
def test_an_unclear_whole_address_box_stops(label, others, extra):
    plan, value = _address_page(label, *others, **extra)
    assert value is None and label in plan.ask + plan.unknown


@pytest.mark.parametrize("label, kind", [
    ("Work address", "text"), ("Employer address", "text"), ("School address", "text"),
    ("Physical address of your employer", "text"), ("Full mailing address", "text"), ("Physical Address", "textarea")])
def test_other_addresses_are_not_the_home_address(label, kind):
    plan = _plan([_f("a", kind, label)])
    assert plan.items == [] and plan.ask == [label]


def test_address_alone_is_still_the_street_and_no_page_means_no_whole_address():
    assert _address_page("Address")[1] == "123 Main St"
    assert legal.answer(_f("a", "text", "Physical Address"), config.profile()) is None


def test_the_same_wording_twice_cannot_be_answered_by_one_approval():
    a = _f("a", "text", "Project name")
    plan = _plan([a, dict(a, id="b", nth=1)])
    assert plan.items == [] and plan.unknown == ["Project name"] * 2


def test_essays_are_drafted_only_and_a_no_ai_question_is_left_to_the_applicant():
    why = _f("w", "textarea", "Why do you want this role?")
    own = _f("x", "textarea", "Tell us about yourself (do not use AI tools)")
    model = Model({"answers": {"w": {"value": "Because robots."}}})
    plan = _plan([why, own], model)
    assert plan.items == [] and plan.ask == [why["label"]] and plan.open_ended == [own["label"]]
    assert "about yourself" not in model.prompts[0]


def test_a_required_gpa_or_job_box_gets_nothing_by_itself():
    plan = _plan([_f("g", "text", "Current GPA"), _f("o", "text", "If you selected Other, specify")])
    assert plan.items == [] and plan.ask == ["Current GPA"]   # "If you selected Other" is worked out once the question before it is answered


PRIVATE = {"street": "77 Quillfeather Road", "city": "Zarnville", "zip": "90817", "phone": "(555) 010-4477",
           "email": "secret.person@example.org", "citizenship": "Freedonia", "visa": "J-1 exchange visitor"}


def _private_profile():
    p = copy.deepcopy(config.profile())
    p["contact"].update(email=PRIVATE["email"], school_email="secret.school@example.edu", phone=PRIVATE["phone"])
    p["contact"]["address"].update(street=PRIVATE["street"], city=PRIVATE["city"], zip=PRIVATE["zip"])
    p["work_authorization"].update(citizenship=PRIVATE["citizenship"], visa_status=PRIVATE["visa"])
    p["eeo"].update(gender="Female", race="Asian", disability="Yes, I have a disability",
                    veteran="I am a protected veteran")
    return p


def test_no_private_fact_reaches_a_prompt():
    profile = _private_profile()
    model = Model({"answers": {}})
    fields = [_f("e", "text", "Where else can we reach you?", PRIVATE["email"]),
              _f("g", "select", "Gender", options=["Female", "Male"]), _f("a", "text", "Street address"),
              _f("v", "text", "What is your visa status?"), _f("q", "textarea", "Why us?")]
    _plan(fields, model, profile)
    [prompt] = model.prompts
    low = prompt.lower()
    for what in [*PRIVATE.values(), "010-4477", "female", "asian", "disabilit", "veteran", "gender", "visa", "citizen",
                 "sponsor", "salary", "negotiable", "rivera", "alex rivera@"]:
        if what == "rivera":  # only inside the LinkedIn and GitHub links the applicant puts on applications
            assert not re.search(r"(?<!alex-)rivera", low)
        else:
            assert what.lower() not in low, what
    assert "University of Michigan" in prompt and "Why us?" in prompt


@pytest.mark.parametrize("what", ["street", "zip", "phone", "email", "citizenship", "visa"])
def test_a_private_fact_in_what_we_write_stops_the_call(what):
    profile = _private_profile()
    with pytest.raises(RuntimeError):
        answers.check_private(f"the resume says {PRIVATE[what]}.", profile)
    profile["education"][0]["honors"] = PRIVATE[what]
    model = Model()
    with pytest.raises(RuntimeError):
        _plan([_f("q", "text", "Favourite tool")], model, profile)
    assert not model.prompts


def test_the_prompt_resume_leaves_out_the_pdf_header_and_places():
    model = Model()
    _plan([_f("q", "text", "Favourite tool")], model)
    [prompt] = model.prompts
    assert "Acme Cloud" in prompt and "Austin" not in prompt and "Alex Rivera" not in prompt
    json.loads(prompt.split("Form fields:\n")[1])


def test_resume_copies_never_guess_an_entry_or_a_list_option():
    data = {"experience": [{"company": "Acme", "title": "Intern", "start": "2026-01", "end": "2026-02"}],
            "education": [{"school": "State University", "degree": "B.S. in Math", "level": "bachelor",
                           "field": "Math"}]}
    fields = [_f("c", "text", "Work Experience 1 — Company", "Other Corp"),
              _f("t", "text", "Work Experience 1 — Job Title"),
              _f("f", "select", "Education 1 — Field of Study", options=["Math and Physics", "Math and Music"]),
              _f("s", "select", "Education 1 — School", options=["State University Online", "State University North"])]
    assert resume_fill.resolve(fields, data) == {}


def test_a_numbered_work_entry_is_copied_from_that_job():
    fields = [_f("c", "text", "Work Experience 3 — Company", "Initech"), _f("t", "text", "Work Experience 3 — Job Title"),
              _f("s", "date_parts", "Work Experience 3 — From", format="MM/YYYY")]
    assert _values(_plan(fields)) == {"t": "Software Engineer Intern", "s": "2025-05"}


CLUB = [{"company": "Film Society", "title": t, "start": s, "end": e, "bullets": [f"{t} work"]}
        for t, s, e in (("Editor, Shorts", "2025-02", "present"), ("Treasurer, Festival", "2024-10", "present"),
                        ("Member, Festival", "2024-04", "2024-10"))]


@pytest.mark.parametrize("companies, titles", [
    (["Film Society"] * 3, ["Editor, Shorts", "Treasurer, Festival", "Member, Festival"]),
    (["Other Lab"] + ["Film Society"] * 3, [None, "Editor, Shorts", "Treasurer, Festival", "Member, Festival"]),   # shifted
    (["Other Lab"] + ["Film Society"] * 2, [None, None, None]),                                       # which two of three?
])
def test_roles_at_one_company_are_never_mixed_up(companies, titles, monkeypatch):
    data = {"experience": CLUB, "education": []}
    monkeypatch.setattr(answers, "structured_resume", lambda kind: data)
    fields = []
    for n, company in enumerate(companies, 1):
        fields += [_f(f"c{n}", "text", f"Work Experience {n} — Company", company),
                   _f(f"t{n}", "text", f"Work Experience {n} — Job Title", "x")]
    got = {k: it.value for k, it in answers._experience_by_company(fields, ROW).items()}
    assert [got.get(f"t{n}") for n in range(1, len(companies) + 1)] == titles
    for n, title in enumerate(titles, 1):
        want = resume_fill.expected(fields[2 * n - 1], fields, data)
        assert want == ([title] if title else [])


def test_an_entry_city_is_copied_but_the_applicants_city_is_not_taken_from_a_job():
    fields = [_f("t", "text", "Work Experience 1 — Job Title"), _f("c", "text", "Work Experience 1 — Company"),
              _f("l", "text", "Work Experience 1 — Location"), _f("h", "text", "City")]
    assert _values(_plan(fields))["h"] == "Ann Arbor"


def test_name_and_address_questions_in_full_sentences_never_reach_a_model():
    model = Model({"answers": {"st": {"value": "Ohio"}}})
    fields = [_f("n", "text", "What is your full legal name?"), _f("p", "text", "What is your preferred name?"),
              _f("st", "combobox", "What U.S State do you currently reside in?", options=["Michigan", "Ohio"]),
              _f("l", "text", "What is your current location?"), _f("b", "combobox", "Where are you currently based?")]
    plan = _plan(fields, model)
    assert not plan.ask and not model.prompts
    p = config.profile()
    assert _values(plan) == {"n": f"{p['name']['first']} {p['name']['last']}", "p": p["name"].get("preferred") or p["name"]["first"],
                             "st": "Michigan", "l": "Ann Arbor, Michigan", "b": "Ann Arbor, Michigan"}


def test_a_school_beyond_the_first_hundred_is_searched_for():
    data = {"experience": [], "education": [{"school": "University of Michigan", "degree": "M.S.", "level": "master"}]}
    many = [f"A{n} College" for n in range(100)]
    f = _f("s", "combobox", "Education 1 — School", options=many, editable=True)
    assert resume_fill.resolve([f], data) == {"s": "University of Michigan"}
    for whole_list in (dict(f, options=many[:20]), dict(f, editable=False)):
        assert resume_fill.resolve([whole_list], data) == {}


def test_how_did_you_hear_suggests_the_setup_answer():
    profile = copy.deepcopy(config.profile())
    profile["defaults"]["how_did_you_hear"] = "Company website"
    for label in ("How did you hear about this job?", "How did you first hear about Acme before applying?", "How did you find this position?"):
        plan = _plan([_f("h", "textarea", label)], profile=profile)
        assert plan.ask == [label] and approvals.pending()[-1]["value"] == "Company website"
    model = Model()
    _plan([_f("o", "textarea", "How did you find the error in your project?")], model, profile)
    assert model.prompts


def test_hints_fit_the_question():
    f = _f("l", "combobox", "Location")
    plan = _plan([f])
    assert plan.items == [] and approvals.pending()[-1]["value"] == "Ann Arbor, Michigan"       # suggested, not filled
    assert answers._hint(_f("l", "combobox", "Location", options=["NYC"]), config.profile()) == ""
    assert answers._hint(_f("l", "text", "Location"), config.profile()) == ""        # may ask where you want to work
    referral = 'If "Employee Referral" was selected for "How did you hear about this job?", type their full name.'
    assert answers._hint(_f("r", "text", referral), config.profile()) == ""


@pytest.mark.parametrize("on", [True, False])
def test_policies_are_agreed_to_only_when_the_applicant_said_so(on, monkeypatch):
    settings = {**config.settings(), "applying": {**config.settings()["applying"], "accept_policies": on}}
    monkeypatch.setattr(config, "settings", lambda: settings)
    f = _f("a", "radio", "Arbitration Acknowledgment:", options=["I Acknowledge/Accept this Statement"])
    plan = _plan([f])
    assert (_values(plan), plan.ask) == (({"a": f["options"][0]}, []) if on else ({}, [f["label"]]))


@pytest.mark.parametrize("on", [True, False])
def test_everyday_consents_follow_the_same_switch(on, monkeypatch):
    settings = {**config.settings(), "applying": {**config.settings()["applying"], "accept_policies": on}}
    monkeypatch.setattr(config, "settings", lambda: settings)
    texts = _f("t", "radio", "Do you consent to receive text messages about your application?", options=["Yes", "No"])
    true = _f("c", "checkbox_single", "I certify that my answers are true and complete.", options=[])
    optional = _f("o", "radio", "I agree to be considered for future openings", options=["Yes", "No"], required=False)
    plan = _plan([texts, true, optional])
    assert (_values(plan), plan.ask) == (({"t": "No", "c": True}, []) if on else ({}, [texts["label"], true["label"]]))   # an optional one stays blank


@pytest.mark.parametrize("label, own, want", [
    ("Other website", "https://alex.example", "https://alex.example"), ("Other Website (optional)", "https://alex.example", "https://alex.example"),
    ("Personal website or portfolio URL", "https://alex.example", "https://alex.example"), ("Portfolio / Website", "https://alex.example", "https://alex.example"),
    ("Please provide a link to your portfolio", "https://alex.example", "https://alex.example"), ("Other links", "https://alex.example", "https://alex.example"),
    ("Blog or personal site", "https://alex.example", "https://alex.example"), ("Link to your favorite blog", "https://alex.example", None),
    ("Website", "", "https://github.com/alex"), ("Other website", "", None),   # the GitHub page usually has a box of its own
    ("Company website", "https://alex.example", None), ("What do you think of our website?", "https://alex.example", None),
    ("Portfolio password", "https://alex.example", None), ("Website of your current employer", "https://alex.example", None)])
def test_a_box_for_a_website_gets_the_saved_one(label, own, want):
    profile = copy.deepcopy(config.profile())
    profile["links"].update(website=own, github="https://github.com/alex")
    plan = _plan([_f("w", "text", label, required=False)], profile=profile)
    assert _values(plan) == ({"w": want} if want else {}) and not plan.ask


WHY = "What are you most proud of building? Feel free to share a link or demo."


@pytest.mark.parametrize("label, kind, essay", [
    (WHY, "text", True), ("Why do you want to work here?", "textarea", True), ("Describe a project you led", "textarea", True),
    ("Anything we should know about your work style and goals", "textarea", True), ("How would you improve our product?", "text", True),
    ("How did you hear about this job?", "textarea", False), ("What is your GitHub username?", "text", False),
    ('If you answered "yes" to the previous question, please describe it', "textarea", False),
    ("Please describe your criminal convictions", "textarea", False), ("Why not?", "select", False)])
def test_what_counts_as_an_essay(label, kind, essay):
    assert answers.is_essay(_f("e", kind, label)) is essay
    assert answers.is_essay(_f("e", kind, label, required=False)) is (essay and not label.startswith("Anything we should know"))   # an optional one waits for the applicant too


def test_a_form_with_an_essay_is_left_to_the_applicant(monkeypatch):
    fields = [_f("n", "text", "First Name"), _f("s", "select", "Which team?", options=["A", "B"]), _f("w", "text", WHY)]
    settings = {**config.settings(), "applying": {**config.settings()["applying"], "essays": "by_hand"}}
    monkeypatch.setattr(config, "settings", lambda: settings)
    model = Model()
    plan = _plan(fields, model)
    assert plan.essays == [WHY] and not plan.items and not plan.ask and not approvals.pending() and not model.prompts
    approvals.approve(approvals.propose(fields[2], ROW["company"], "Intern", ROW["id"], "My own words", "none"), "My own words", "job")
    assert not _plan(fields, Model()).essays                             # written and approved: the form can go on


@pytest.mark.parametrize("label, want", [
    ("First Name and Last Name", "Alex Example"), ("First and Last Name", "Alex Example"), ("Legal First Name", "Alex"), ("First Name", "Alex"),
    ("Legal Name (as it appears on your government issued ID)", "Alex Example"),
])
def test_both_names_asked_in_one_box(label, want):
    p = copy.deepcopy(config.profile())
    p["name"] = {"first": "Alex", "last": "Example"}
    item = answers._deterministic(_f("n", "text", label), p, None)
    assert item is not None and item.value == want


def test_a_fact_asked_in_a_big_box_is_no_essay(monkeypatch):
    settings = {**config.settings(), "applying": {**config.settings()["applying"], "essays": "by_hand"}}
    monkeypatch.setattr(config, "settings", lambda: settings)
    long, own = _f("w", "textarea", "How long are you available for the internship?"), _f("x", "textarea", "Anything we should know about your work style")
    monkeypatch.setattr(answers, "_understood", lambda f, *a: "12 weeks" if f["id"] == "w" else None)
    assert not _plan([long], Model()).essays
    assert _plan([long, own], Model()).essays == [own["label"]]
    why = _f("y", "textarea", "Why do you want to work here?")
    monkeypatch.setattr(answers, "_understood", lambda *a: "Because")           # clearly an essay: no model is asked at all
    assert _plan([why], Model()).essays == [why["label"]]


def _ids(*labels):
    return [_f(str(i), "text", label) for i, label in enumerate(labels)]


@pytest.mark.parametrize("labels, others", [
    (("Full Name", "Email", "Phone", "Please provide contact information for two references", "Full Name", "Relationship To You", "Title", "Company/Organization", "Phone (XXX-XXX-XXXX)", "Start date"), "45678"),
    (("Name", "Email", "Phone", "Name", "Relationship", "Phone", "Why us?"), "345"),        # no heading: the second name is somebody else's
    (("Full Name", "Email", "Phone", "Current company", "Title", "School"), ""),
    (("Full Name", "Do you have references?", "Email"), "2"),                               # rather asked than wrong
    (("Name", "Emergency contact", "Name", "Phone"), "23"),
])
def test_boxes_about_a_reference_are_never_the_applicants(labels, others):
    fields = _ids(*labels)
    assert answers.about_others(fields) == set(others)
    plan = _plan(fields, Model())
    assert not {i.field["id"] for i in plan.items} & set(others)
    assert len(plan.unknown) >= len(others)


@pytest.mark.parametrize("labels, whole", [(("Address:",), False), (("Home/Summer Break Address", "Phone"), True), (("Home Address", "City", "State", "Zip"), False), (("Street Address",), False)])
def test_one_box_for_the_address_gets_all_of_it(labels, whole):
    fields, a = _ids(*labels), config.profile()["contact"]["address"]
    said = answers.whole_address(fields, fields[0], a["street"], config.profile())
    assert (said != a["street"]) is whole and said.startswith(a["street"])
    assert not whole or all(str(a[k]) in said for k in ("city", "state", "zip"))
    assert answers.whole_address(fields, fields[0], "Somewhere else", config.profile()) == "Somewhere else"


def test_the_plan_writes_the_whole_address(monkeypatch):
    street = config.profile()["contact"]["address"]["street"]
    monkeypatch.setattr(answers, "_understood", lambda f, *a: street if "ddress" in f["label"] else None)
    alone, split = _plan(_ids("Home Address"), Model()), _plan(_ids("Home Address", "City"), Model())
    assert [i.value.startswith(f"{street}, ") for i in alone.items] == [True] and split.items[0].value == street


@pytest.mark.parametrize("on", [True, False])
def test_an_acknowledgement_is_dated_only_with_the_same_switch(on, monkeypatch):
    from datetime import date
    settings = {**config.settings(), "applying": {**config.settings()["applying"], "accept_policies": on}}
    monkeypatch.setattr(config, "settings", lambda: settings)
    f = _f("d", "date", "If any answers change, you will tell your recruiter. Please confirm this by entering today's date.")
    plan = _plan([f])
    assert (_values(plan), plan.ask) == (({"d": date.today().isoformat()}, []) if on else ({}, [f["label"]]))


@pytest.mark.parametrize("statement, ticked", [("I certify that my answers are true and complete.", True), ("I certify that I have never been convicted of a crime.", False), ("", False)])
def test_a_box_that_confirms_the_statement_above(statement, ticked, monkeypatch):
    settings = {**config.settings(), "applying": {**config.settings()["applying"], "accept_policies": True}}
    monkeypatch.setattr(config, "settings", lambda: settings)
    f = _f("c", "checkbox_single", f"{statement} Check this box to confirm the statement above.".strip(), options=[])
    plan = _plan([f])
    assert (_values(plan), plan.ask) == (({"c": True}, []) if ticked else ({}, [f["label"]]))


def test_the_veteran_question_in_other_words():
    for label in ("What is your veterans status?", "Please select your veteran's status"):
        plan = _plan([_f("v", "combobox", label, options=["I AM NOT A VETERAN", "I IDENTIFY AS A VETERAN, JUST NOT A PROTECTED VETERAN", "I DO NOT WISH TO SELF-IDENTIFY"])])
        assert _values(plan) == {"v": "I AM NOT A VETERAN"}
