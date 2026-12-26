"""Rules for wordings that came back to the applicant although setup covers them, and wordings that must stop."""
from datetime import date

import pytest

from jobagent import rules
from jobagent.apply import answers, decide, resolve
from test_resolve import ROW, YN, _exact, ask, box, person

LEVELS = ["High School or Equivalent", "Associates", "Bachelors", "Some College"]


@pytest.mark.parametrize("label", ["What is the highest level of schooling you have finished?", "Highest education level"])
def test_some_college_for_someone_who_is_enrolled(label):
    said = {**{k: v for k, v in _said().items() if not k.startswith("What is the highest degree")}, "What is the highest degree you have COMPLETED?": "High school", "Are you currently enrolled in a degree program?": "Yes"}
    p = person()
    p["education"] = [{**p["education"][0], "level": "bachelor", "degree": "Bachelor of Science"}]
    assert ask("degree_done", label, LEVELS, "combobox", profile=p, said=said) == "Some College"
    assert ask("degree_done", label, LEVELS[:3], "combobox", profile=p, said=said) == "High School or Equivalent"


def _said():
    from test_resolve import SAID
    return dict(SAID)


@pytest.mark.parametrize("today, want", [(date(2026, 12, 1), 1), (date(2027, 9, 1), 2), (date(2025, 1, 1), 0)])
def test_a_graduation_counted_in_years_from_now(monkeypatch, today, want):
    class Day(date):
        @classmethod
        def today(cls):
            return today
    monkeypatch.setattr(resolve, "date", Day)
    options = ["I will finish more than 2 years from now", "I will finish between 1-2 years from now", "I will finish less than 1 year from now", "I finished less than 1 year ago"]
    assert ask("graduation", "When do you finish college?", options, "combobox") == options[want]   # May 2028


@pytest.mark.parametrize("label", ["What did the main household earner do for a living when you were 14?", "Did you get free school meals?"])
def test_questions_about_the_childhood_home_are_declined(label):
    f = {"id": "1", "label": label, "kind": "combobox", "options": ["Yes", "No", "Prefer not to say"], "required": True, "nth": 0, "value": ""}
    assert answers._settled(f, person(), ROW) == "Prefer not to say"
    assert answers._settled({**f, "options": ["Yes", "No"]}, person(), ROW) is None


def test_offices_to_tick():
    p = person()
    p["defaults"] = {**p["defaults"], "willing_to_relocate": "yes"}
    said = {**_said(), "Which locations are you open to?": "Anywhere in the U.S."}
    tick = lambda label: ask("location_choice", label, ["Boston", "San Francisco"], "checkbox", profile=p, said=said)  # noqa: E731
    assert tick("Please check all that apply:") == ["Boston", "San Francisco"]
    assert tick("Which offices have you applied to?") is None


@pytest.mark.parametrize("label, want", [
    ("Do you have the right to work in Wales?", None), ("Are you authorized to work in Bermuda?", None), ("Are you authorized to work in Freedonia?", None),
    ("Are you authorized to work in the United States?", "Yes"), ("Are you authorized to work in San Francisco?", "Yes"), ("Are you authorized to work in the country of this job?", "Yes")])
def test_a_right_to_work_somewhere_unknown_is_asked(label, want):
    assert ask("auth_us", label) == want


@pytest.mark.parametrize("intent, label", [
    ("screening_agree", "Are you unwilling to undergo a background check?"), ("screening_agree", "Would you refuse to submit to a drug test?"),
    ("auth_us", "Do you lack authorization to work in the United States?")])
def test_a_hidden_no_turns_no_answer_round(intent, label):
    assert ask(intent, label) is None


def test_start_windows_and_days_that_dont_work():
    assert _exact("dates_ok", "Can you start any time between May 17 and June 14, 2027?") == "Yes"    # free from June 3
    assert _exact("dates_ok", "Can you start any time between May 3 and May 17, 2027?") == "No"
    assert _exact("start_date", "Which of these days can you NOT start on?", ["June 7, 2027 - August 6, 2027", "May 3, 2027 - July 2, 2027"], "combobox") is None


@pytest.mark.parametrize("place, us", [("LA", True), ("DC", True), ("LAX, Mexico", False), ("Delhi", None)])
def test_short_names_of_us_cities(place, us):
    assert rules.us_sign(place) is us


def test_two_likely_meanings_with_one_answer_leave_nothing_unclear():
    q = decide._Question({"label": "Location", "kind": "text", "options": []}, ROW, [])
    q.votes, q.says = {"city_state": .45, "location_choice": .35, "unknown": .2}, {"city_state": "Ann Arbor, Michigan", "location_choice": "Ann Arbor, Michigan"}
    assert q.share("Ann Arbor, Michigan") == pytest.approx(.8) and decide._needed(q, "Ann Arbor, Michigan") == 0
    q.says["location_choice"] = "Anywhere"
    assert q.share("Ann Arbor, Michigan") == pytest.approx(.45) and decide._needed(q, "Ann Arbor, Michigan") == decide.JUDGED


@pytest.mark.parametrize("votes, want", [({"auth_us": .4, "sponsor_plain": .15}, "Yes"), ({"auth_us": .4, "onsite_ok": .3}, None)])
def test_only_legal_topics_with_the_same_answer_add_up_for_a_legal_one(votes, want):
    q = decide._Question({"label": "x", "kind": "radio", "options": YN}, ROW, [])
    q.votes, q.says = votes, dict.fromkeys(votes, "Yes")
    assert decide._confirms(q) == want


@pytest.mark.parametrize("label", ["Are you unwilling to relocate for this job?", "Are you not willing to relocate?", "Would you be unable to work on site?"])
def test_a_question_whether_someone_wont_move_is_asked(label):
    p = person()
    p["defaults"] = {**p["defaults"], "willing_to_relocate": "yes"}
    assert ask("relocate_ok", label, profile=p) is None and ask("onsite_ok", label, profile=p) is None
    assert ask("relocate_ok", "Are you willing to relocate?", profile=p) == "Yes"


@pytest.mark.parametrize("label, theirs", [
    ("Did you use A.I. to complete this application?", True), ("Did a machine fill out this form?", True), ("Is this application filled in by a person or by software?", True),
    ("Did you use a large language model to write your answers?", True), ("Are you an AI?", True),
    ("Are you applying for the software engineering internship?", False), ("Which software do you use to write code?", False), ("Which program did you apply to at your school?", False)])
def test_who_filled_in_the_form_is_the_applicants_to_say(label, theirs):
    assert bool(decide.WHO_FILLS.search(label)) is theirs


@pytest.mark.parametrize("label", ["Are you vaccinated?", "Do you use tobacco?", "Were you referred by an employee?", "Have you been barred from federal programs?",
                                   "Can you perform the essential duties of this job?", "Will you be 18 by June?"])
def test_the_reader_stays_away_from_more_legal_matters(label):
    assert decide._about_law(label)


def test_other_than_is_no_other_choice():
    q = decide._Question({"label": "If other than U.S. citizen, please state your status", "kind": "text", "options": []}, ROW, [("Are you a U.S. citizen?", "No")])
    assert decide._follows_a_no(q) is None


def test_an_essay_never_reaches_the_models(monkeypatch):
    monkeypatch.setattr(decide, "decide", lambda *a: pytest.fail("a model was asked for an essay"))
    f = {"id": "1", "label": "Why do you want to work on robots?", "kind": "textarea", "options": [], "required": True, "nth": 0, "value": ""}
    assert answers._decided(f, person(), ROW, None, {"page": [f]}) is None


def test_a_broken_classifier_file_turns_it_off(tmp_path, monkeypatch):
    from jobagent import config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    (tmp_path / "classifier").mkdir()
    (tmp_path / "classifier" / "own.json").write_text("[]")
    (tmp_path / "classifier" / "own.f32").write_bytes(b"")
    assert decide.topics() is None


def test_an_embedding_of_another_size_means_the_questions_are_asked(monkeypatch):
    class Own:
        embedder = "tiny"

        def likely(self, text, vector):
            raise ValueError("the embedding has another size than the classifier was trained with")
    monkeypatch.setattr(decide, "topics", lambda: Own())
    llm = type("L", (), {"embed": lambda self, model, texts: [[0.0]] * len(texts)})()
    f = {"id": "1", "label": "Location", "kind": "text", "options": [], "required": True, "nth": 0, "value": ""}
    assert decide.decide([(f, ROW, [])], person(), llm) == [(None, "not ready")]


def test_some_college_needs_no_judge_when_only_that_can_be_meant():
    q = decide._Question({"label": "Highest education?", "kind": "combobox", "options": LEVELS}, ROW, [])
    q.votes, q.says = {"degree_done": .6, "degree_highest": .35}, {"degree_done": "Some College", "degree_highest": "Some College"}
    assert decide._needed(q, "Some College") == 0
    q.says["degree_highest"] = "Bachelors"
    assert decide._needed(q, "Some College") == decide.JUDGED


@pytest.mark.parametrize("why, label, basis, stops", [
    ("setup: relocate_ok", "Would you move?", "setup", False), ("read from the saved facts", "Would you move?", "read", False),
    ("read from the saved facts", "Do you hold a security clearance?", "read", True), ("follows a no", "Would you move?", "setup", False), ("nothing to add or choose", "Would you move?", "setup", False)])
def test_where_an_answer_came_from_is_kept(monkeypatch, why, label, basis, stops):
    """A model's reading never stands for a legal question, even if every earlier step let it through."""
    from jobagent import config
    real = config.settings()
    monkeypatch.setattr(config, "settings", lambda: {**real, "applying": {**real["applying"], "classifier": True}})
    monkeypatch.setattr(decide, "ready", lambda llm: True)
    monkeypatch.setattr(decide, "decide", lambda asked, *a: [("Yes", why)] * len(asked))
    f = {"id": "1", "label": label, "kind": "radio", "options": YN, "required": True, "nth": 0, "value": ""}
    monkeypatch.setattr(answers, "legal_answer", lambda *a, **k: None)
    monkeypatch.setattr(answers.meaning, "answer", lambda *a, **k: None)
    out = answers.plan([f], None, person(), ROW, config.ROOT / "materials/SWE.pdf")
    assert [i.basis for i in out.items] == [basis] and bool(out.conflicts) is stops


OFFICES = ["Dayton, OH", "New York, NY", "Stamford, CT"]


@pytest.mark.parametrize("label, kind, want", [
    ("We are an office-first team and our interns work in the office all week. Please read the posting before applying to see where the job is.", "checkbox", OFFICES),
    ("Which offices are you interested in?", "checkbox", OFFICES), ("Which location(s) are you applying for?", "checkbox", OFFICES),
    ("Pick one office", "checkbox", None), ("What is your first choice of office?", "checkbox", None), ("Which offices have you visited?", "checkbox", None), ("Which offices would you NOT work at?", "checkbox", None),
    ("Which office is closest to you?", "checkbox", None), ("Which location are you applying for?", "radio", None)])
def test_every_office_is_ticked_where_several_can_be(label, kind, want):
    p = person()
    p["defaults"] = {**p["defaults"], "willing_to_relocate": "yes"}
    said = {**_said(), "Which locations are you open to?": "Anywhere in the U.S.", "Can you work on site or in the office?": "Yes"}
    for intent in ("location_choice", "onsite_ok"):
        assert ask(intent, label, OFFICES, kind, profile=p, said=said) == want
    assert ask("location_choice", "Which offices suit you?", [*OFFICES, "London, UK"], "checkbox", profile=p, said=said) == OFFICES   # none abroad


@pytest.mark.parametrize("options, value, stands", [
    (OFFICES, ["New York, NY"], False), (["Yes", "No"], ["Yes"], True), (["None of these", "Chess", "Go"], ["None of these"], True), (["Python", "Java", "Go"], ["Python"], False)])
def test_a_reading_of_one_box_isnt_enough_where_several_can_be_true(options, value, stands):
    q = decide._Question({"label": "Which of these?", "kind": "checkbox", "options": options}, ROW, [])
    assert decide._stands(q, value) is stands


@pytest.mark.parametrize("label, kind, required, held", [
    ("Why would you like to join us?", "textarea", False, True), ("What excites you about robots?", "text", False, True), ("Tell us about a project you enjoyed", "textarea", False, True),
    ("Why would you like to join us?", "textarea", True, True),
    ("Additional information: a cover letter or anything else you want to add", "textarea", False, False), ("Cover letter", "textarea", False, False),
    ("Share a link to your portfolio", "text", False, False), ("Name pronunciation", "text", False, False), ("If you were referred, tell us by whom", "text", False, False)])
def test_a_form_with_an_optional_essay_waits_for_the_applicant_too(monkeypatch, label, kind, required, held):
    from jobagent import config
    real = config.settings()
    monkeypatch.setattr(config, "settings", lambda: {**real, "applying": {**real["applying"], "essays": "by_hand"}})
    f = {"id": "1", "label": label, "kind": kind, "options": [], "required": required, "nth": 0, "value": ""}
    assert answers.is_essay(f) is held
    if held:
        out = answers.plan([f], None, person(), ROW, config.ROOT / "materials/SWE.pdf")
        assert out.essays == [label] and not out.items


@pytest.mark.parametrize("said, required, label, want", [
    ("Only if required", True, "Do you consent to a credit check?", "Yes"), ("Only if required", False, "Do you consent to a credit check?", "No"),
    ("Only if required", True, "Are you willing to undergo a background and credit check?", "Yes"), ("Only if required", False, "Are you willing to undergo a background and credit check?", None),
    ("No", True, "Do you consent to a credit check?", "No"), ("", True, "Do you consent to a credit check?", None), ("", True, "Do you consent to a background check?", "Yes")])
def test_a_credit_check_only_as_setup_says(said, required, label, want):
    answers_ = {**_said(), "Do you agree to a background check or drug test?": "Yes", "Do you agree to a credit check? (Yes, No, or Only if required)": said}
    assert ask("screening_agree", label, said=answers_, required=required) == want


@pytest.mark.parametrize("label, options, want", [
    ("What is your first location preference?", ["Dayton, OH", "Seattle, WA", "Boston, MA"], "Seattle, WA"), ("Which office do you prefer?", ["Austin, TX", "Dayton, OH"], None),
    ("Which office is closest to you?", ["Dayton, OH", "Seattle, WA"], None), ("Which office do you prefer?", ["Seattle, WA", "Moon Base"], None),
    ("Which office do you prefer?", ["London, UK", "Dayton, OH", "Boston, MA"], "Boston, MA")])
def test_one_office_only_is_one_on_a_preferred_coast(label, options, want):
    p = person()
    p["defaults"] = {**p["defaults"], "willing_to_relocate": "yes"}
    said = {**_said(), "Which locations are you open to?": "Anywhere", "Which places do you prefer when only one can be picked?": "West Coast, then East Coast"}
    assert ask("location_choice", label, options, "combobox", profile=p, said=said) == want
    del said["Which places do you prefer when only one can be picked?"]
    assert ask("location_choice", label, options, "combobox", profile=p, said=said) is None


MONTHS = ["None", "Less than 3 months", "3-5 months", "6-9 months", "10+ months"]


@pytest.mark.parametrize("said, label, options, want", [
    ("30", "How much software engineering experience do you have outside of your courses?", MONTHS, "10+ months"), ("4", "How much software engineering experience do you have outside of your courses?", MONTHS, "3-5 months"),
    ("2", "Software development experience, not including coursework", MONTHS, "Less than 3 months"), ("30", "Software development experience, not including coursework", ["0-1 years", "2-3 years", "4+ years"], "2-3 years"),
    ("30", "How much professional software experience do you have outside of coursework?", MONTHS, None), ("30", "How much software engineering experience do you have?", MONTHS, None),
    ("30", "How much software engineering experience do you have outside of your courses?", ["A little", "A lot"], None), ("", "How much software engineering experience do you have outside of your courses?", MONTHS, None)])
def test_months_of_software_work_outside_class(said, label, options, want):
    assert ask("experience_years", label, options, "combobox", said={**_said(), "How many months of software work have you done outside of classes?": said}) == want


def test_military_status_for_someone_who_never_served(monkeypatch):
    options = ["I am on active duty", "I have never served in the military", "I identify as a protected veteran", "I don't wish to answer"]
    f = {"id": "1", "label": "What is your military status?", "kind": "combobox", "options": options, "required": True, "nth": 0, "value": ""}
    p = person()
    p["eeo"] = {**p["eeo"], "veteran": "I am not a veteran"}
    monkeypatch.setattr(answers.resolve.meaning, "_setup", lambda: (("Do you work for a government, or have you served in the military?", "No"),))
    assert answers.legal_answer(f, p, ROW) == options[1]
    monkeypatch.setattr(answers.resolve.meaning, "_setup", lambda: ())
    assert answers.legal_answer(f, p, ROW) is None


FOLLOW = 'If you answered, "yes" to the previous question, please add some context below.'


@pytest.mark.parametrize("label, before, want", [
    (FOLLOW, "N/A - I am a U.S. citizen or resident", "N/A"), (FOLLOW, "No", "N/A"), (FOLLOW, "Yes", None), (FOLLOW, None, None),
    ("Please add details for each option you selected above", "['Our website - no details needed']", "N/A"),
    ("Please add details for each option you selected above", "['Career fair - specify the school']", None),
    ("Please add details for each option you selected above", "['Our website - no details needed', 'Career fair - specify the school']", None)])
def test_a_follow_up_goes_by_the_answer_before_it(label, before, want):
    assert decide.follows(label)
    q = decide._Question({"label": label, "kind": "textarea", "options": []}, ROW, [("Do you hold a temporary status?", before)])
    assert decide._follows_a_no(q) == want


@pytest.mark.parametrize("first_known", [True, False])
def test_a_follow_up_is_never_queued_without_the_question_before_it(monkeypatch, first_known):
    asked = []
    monkeypatch.setattr(answers.approvals, "propose", lambda f, *a: asked.append(f["label"]))
    monkeypatch.setattr(answers.approvals, "find", lambda f, *a: "Blue" if first_known and f["label"].startswith("Which colour") else None)
    llm = type("L", (), {"json_chat": lambda self, *a, **k: {"answers": {}}})()
    from jobagent import config
    fields = [{"id": str(i), "label": label, "kind": "text", "options": [], "required": True, "nth": 0, "value": ""} for i, label in enumerate(("Which colour is your badge?", FOLLOW))]
    out = answers.plan(fields, llm, person(), ROW, config.ROOT / "materials/SWE.pdf")
    assert asked == ([FOLLOW] if first_known else ["Which colour is your badge?"]) and out.ask == asked   # the form still waits


@pytest.mark.parametrize("label, options, want", [
    ("Which college did you attend?", ["State College (OH)", "University of Michigan (MI)", "University of Michigan--Flint (MI)", "Other"], "University of Michigan (MI)"),
    ("Which college did you attend?", ["State College (OH)", "Other"], "Other"), ("Which college have you graduated from?", ["University of Michigan (MI)", "Other"], None)])
def test_the_school_is_found_with_its_state_in_brackets(label, options, want):
    p = person()
    p["education"] = [{**p["education"][0], "school": "University of Michigan", "aliases": []}]
    assert ask("school", label, options, "combobox", profile=p) == want
    p["education"] *= 2
    assert ask("school", "Which college did you attend?", options, "combobox", profile=p) is None   # which one isn't clear


SIGN = "By typing my name below, I confirm that the facts set forth in this application are true and complete to the best of my knowledge. I understand that if I am employed, false statements may result in my dismissal."
CHECK = " I authorize Example Robotics to verify all information I have provided and to contact any provided references."


@pytest.mark.parametrize("label, contact, want", [
    (SIGN, "Yes", "Alex Rivera"), (SIGN + CHECK, "Yes", "Alex Rivera"), (SIGN + CHECK, "No", None),
    (SIGN + " I agree to binding arbitration.", "Yes", None), (SIGN + " I am a U.S. citizen.", "Yes", None), (SIGN + " I authorize Example Robotics to share my data with others.", "Yes", None),
    ("By typing my name below, I waive my right to a jury trial.", "Yes", None), ("Type your name", "Yes", None)])
def test_a_name_under_my_answers_are_true_and_nothing_else(monkeypatch, label, contact, want):
    from jobagent import config
    real = config.settings()
    monkeypatch.setattr(config, "settings", lambda: {**real, "applying": {**real["applying"], "accept_policies": True}})
    said = {**_said(), "Do you agree to a background check or drug test?": "Yes", "May companies contact your current employer?": contact}
    assert box("truthful", label, said=said) == want
    assert box("truthful", label, said=said, required=False) is None


@pytest.mark.parametrize("options, want", [
    (["Online - Example Robotics website or careers page – No details needed", "Online - LinkedIn – Specify the post", "Other"], 0), (["Example Robotics Careers Page", "Indeed", "Other"], 0),
    (["Online - Example Robotics publication – Provide its title", "Online - LinkedIn"], None)])
def test_the_companys_own_site_in_a_wordy_list(options, want):
    p = person()
    p["defaults"] = {**p["defaults"], "how_did_you_hear": "Career website or company website"}
    assert ask("heard", "How did you hear about us?", options, "checkbox", profile=p) == (None if want is None else [options[want]])


@pytest.mark.parametrize("label, weeks, want", [
    ("Can you work in person for 11 weeks of our program?", "13 weeks", "Yes"), ("Can you work in person for 11 weeks of our program?", "10 weeks", None),
    ("Can you work in person for 11 weeks of our program?", "", None), ("Can you work in person for 11 weeks without pay?", "13 weeks", None)])
def test_in_person_for_some_weeks_needs_the_weeks_to_fit(label, weeks, want):
    said = {**_said(), "How many weeks or months are you available for an internship?": weeks}
    assert ask("onsite_ok", label, said=said) == want


ONSITE = "Are you able to work onsite at the location listed"
NO_MONEY = " Note that housing assistance is not provided."


@pytest.mark.parametrize("label, pays, want", [
    (f"{ONSITE}?", "", "Yes"), (f"{ONSITE} during the internship?", "", "Yes"), (f"{ONSITE} during the role's duration?", "", "Yes"), (f"{ONSITE} for the entire duration of the program?", "", "Yes"),
    (f"{ONSITE} during the role's duration?{NO_MONEY}", "Yes", "Yes"), (f"{ONSITE}?{NO_MONEY}", "No", None), (f"{ONSITE}?{NO_MONEY}", "", None),
    (f"{ONSITE}? Please note that you must be a U.S. citizen.", "Yes", None), (f"{ONSITE} during the school year?", "Yes", None), (f"{ONSITE} without pay?", "Yes", None), (f"{ONSITE}? This role is unpaid.", "Yes", None)])
def test_onsite_all_along_and_without_moving_money(label, pays, want):
    p = person()
    p["defaults"] = {**p["defaults"], "willing_to_relocate": "yes"}
    said = {**_said(), "Would you pay for your own housing and move if the company doesn't?": pays}
    assert ask("onsite_ok", label, profile=p, said=said) == want


VERIFY = "I authorize Example Robotics to verify all information I have provided and to contact my references."


@pytest.mark.parametrize("label, options, required, want", [
    (VERIFY, [], True, True), (VERIFY, [], False, None), ("May we contact your references?", ["Yes", "No"], True, "Yes"), ("May we contact your references?", ["Yes", "No"], False, None),
    ("I certify that my answers are true and authorize the company to verify them.", [], True, True), ("I certify that my answers are true and authorize the company to verify them.", [], False, None),
    ("I authorize Example Robotics to verify my information and run a background check.", [], True, None), ("I authorize you to contact my references and release them from liability.", [], True, None),
    ("I authorize Example Robotics to verify my employment and contact my references.", [], True, None), ("I authorize you to contact my references and any company at which I was employed.", [], True, None),
    ("I authorize you to verify my information and agree that employment can be terminated at any time at will by the company.", [], True, None),
    ("I certify I was employed by Example Robotics and authorize you to verify the information.", [], True, None), ("I authorize Example Robotics and its agents to check any information about me.", [], True, None),
    ("I do not authorize you to contact my references.", [], True, None), ("Please list your references", [], True, None), ("May we contact your current employer?", ["Yes", "No"], True, None)])
def test_checking_answers_and_references_only_where_required(label, options, required, want):
    f = {"id": "1", "label": label, "kind": "combobox" if options else "checkbox_single", "options": options, "required": required, "nth": 0, "value": ""}
    assert answers.legal.check_consent(f, "Example Robotics") == want


@pytest.mark.parametrize("said, required, want", [("Yes", True, 0), ("Yes", False, 1), ("Only if required", True, 0), ("Only if required", False, 1), ("No", True, 1), ("", True, None)])
@pytest.mark.parametrize("label, options", [("May we record the interview?", ["Yes", "No"]), ("Recording consent", ["I Agree", "I Do Not Agree"])])
def test_recording_only_where_required(label, options, said, required, want):
    setup = {**_said(), "May interviews be recorded or transcribed?": said}
    assert ask("recording", label, options, "radio", said=setup, required=required) == (None if want is None else options[want])
    if required and options[0] == "Yes":
        assert ask("recording", label, (), "checkbox_single", said=setup, required=False) is None   # an optional box stays empty


@pytest.mark.parametrize("more", ["and share the recording with third parties", "and to a background check", "and the use of your voice and image for marketing", "and release Example Robotics from all liability"])
def test_recording_with_anything_more_is_asked(more):
    assert ask("recording", f"Do you agree to interviews being recorded {more}?", ["Yes", "No"], "radio", said={**_said(), "May interviews be recorded or transcribed?": "Yes"}) is None


@pytest.mark.parametrize("required, want", [(True, True), (False, None)])
def test_a_policy_that_also_lets_them_check_needs_to_be_required(required, want):
    f = {"id": "1", "label": "I agree to the privacy policy and the processing of my personal data to verify my information", "kind": "checkbox_single", "options": [], "required": required}
    assert answers.legal.policy_agreement(f, person(), {}) in ((want, None) if required else (None,))


@pytest.mark.parametrize("label, want", [
    ("Are you comfortable working from Dayton, OH?", "Yes"), ("Location: we like to see each other often; are you willing to work in Dayton, OH? (Or another office on the posting.)", "Yes"),
    ("Are you legally able to work in Ohio?", None), ("Are you comfortable working in Toronto, Canada?", None), ("Are you able to work from home in Ohio?", None)])
def test_working_from_a_named_town(label, want):
    p = person()
    p["defaults"] = {**p["defaults"], "willing_to_relocate": "yes"}
    assert ask("onsite_ok", label, profile=p) == want


@pytest.mark.parametrize("label, said, want", [
    ("Defense: some customers are government agencies; are you comfortable working on defense contracts?", "Yes", "Yes"), ("Are you comfortable working on military projects?", "No", "No"),
    ("Are you comfortable working on defense contracts?", "", None), ("Are you willing to get a clearance for defense work?", "Yes", None), ("Are you uncomfortable working on defense projects?", "Yes", None),
    ("Are you willing to join the military?", "Yes", None), ("Do you have experience with defense contracts?", "Yes", None)])
def test_defense_work_as_setup_says(monkeypatch, label, said, want):
    from jobagent.apply import meaning
    monkeypatch.setattr(meaning, "_setup", lambda: (("Are you comfortable working on defense or military projects?", said),))
    assert meaning._defense({"label": label, "kind": "radio", "options": ["Yes", "No"]}) == want


def test_a_question_code_read_whole_needs_no_judge(monkeypatch):
    p = person()
    q = decide._Question({"label": "Can you start in 2027, are you available for the Spring and Summer semester?", "kind": "radio", "options": ["Yes", "No"]}, ROW, [])
    q.votes = {"dates_ok": .53}
    monkeypatch.setattr(decide.resolve.meaning, "_span", lambda profile: (2027 * 12 + 5, 2027 * 12 + 8))
    assert decide._read_by_code(q, "No", p)
    q.label = q.f["label"] = "Can you start in summer 2027, are you available?"
    assert not decide._read_by_code(q, "No", p)
    q.votes = {"opt_cpt": .9}
    monkeypatch.setattr(decide.resolve._Q, "resident", lambda self: True)
    assert decide._read_by_code(q, "No", p) and not decide._read_by_code(q, "Yes", p)
    monkeypatch.setattr(decide.resolve._Q, "resident", lambda self: False)
    assert not decide._read_by_code(q, "No", p)


@pytest.mark.parametrize("schools, want", [(1, "B.S."), (2, None)])
def test_the_only_school_on_the_resume_needs_no_name_on_the_page(monkeypatch, schools, want):
    monkeypatch.setattr(answers, "structured_resume", lambda kind: {"education": [{"school": f"Quill {i}", "degree": "B.S. in Computer Science", "level": "bachelor", "end": "2099-05"} for i in range(schools)]})
    f = {"id": "d", "label": "Education 1 — Degree", "kind": "combobox", "options": ["HS", "B.A.", "B.S.", "M.S."], "value": "", "required": True}
    got = answers._education_by_school([f], ROW).get("d")
    assert (got.value if got else None) == want


PRO = "How many years of relevant professional experience do you have for this role?"


@pytest.mark.parametrize("label, options, want", [
    (PRO, ["No prior experience", "0-2 years of experience", "3-6 years of experience"], "No prior experience"), ("How many years of relevant work experience do you have?", ["0-1 year", "2-3 years", "4+ years"], "0-1 year"),
    (PRO, ["Less than 1 year", "1-2 years"], "Less than 1 year"), (PRO, ["1-2 years", "3+ years"], None), (PRO, ["None", "0 years", "1+ years"], None),
    ("How many years of Python experience do you have?", ["0-1 year", "2-3 years"], None), ("How many years of professional experience, including internships, do you have?", ["0", "1", "2+"], None),
    ("Do you have at least 2 years of professional experience?", ["Yes", "No"], None), ("How many years of work experience do you have?", ["0-1 year", "2-3 years"], None)])
def test_no_professional_experience(label, options, want):
    said = {**_said(), "How many years of professional experience do you have? (0 if none)": "0"}
    assert ask("experience_years", label, options, "combobox", said=said) == want
    assert ask("experience_years", label, options, "combobox", said={**said, "How many years of professional experience do you have? (0 if none)": "2"}) is None


CONFLICT = "Do you have any outside employment, consulting engagements, a non-compete, or other relationships that could create a conflict of interest with Example Robotics?"


@pytest.mark.parametrize("label, changed, want", [
    (CONFLICT, {}, "No"), (CONFLICT, {"Are you bound by a non-compete or similar agreement?": "Yes"}, None), (CONFLICT, {"Do you have an outside business, patents, or more than 5% of a public company?": ""}, None),
    ("Do you have a conflict of interest?", {}, "No"), ("Do you have a conflict of interest?", {"Do you have a conflict of interest or business ties with the company?": "Yes"}, None),
    ("Do you have any relatives here or other conflicts of interest?", {}, None), ("Do you agree to avoid any conflict of interest?", {}, None), ("Do you have any gifts from vendors to report, or a conflict of interest?", {}, None),
    ("Do you not have a conflict of interest?", {}, None), ("Please describe any conflict of interest", {}, None)])
def test_no_conflict_when_setup_says_no_to_every_part(label, changed, want):
    said = {**_said(), "Do you have a conflict of interest or business ties with the company?": "No", "Are you bound by a non-compete or similar agreement?": "No",
            "Do you have an outside business, patents, or more than 5% of a public company?": "No", **changed}
    assert ask("conflict", label, ["Yes", "No"], "combobox", said=said) == want


@pytest.mark.parametrize("options, company, want", [
    (["Initech Source", "Job Board", "Social Media"], "Initech", "Initech Source"), (["LinkedIn", "Agency website", "Other"], "Initech", "Agency website"),
    (["Globex Source", "Job Board"], "Initech", "Job Board"), (["Recruiting Source", "Social Media"], "Initech", None)])
def test_the_companys_own_source_group(options, company, want):
    from jobagent.apply import meaning
    assert meaning._heard_option(options, "Career website or company website", company) == want


@pytest.mark.parametrize("texts, want", [(["Initech.com", "Initech Academy", "Initech Summit"], "Initech.com"), (["Initech Careers Site", "Initech Summit"], "Initech Careers Site"),
                                         (["Initech.com", "Initech Careers Site"], "Initech Careers Site"), (["Initech Academy", "Initech Summit"], None)])
def test_the_companys_site_under_its_own_heading(texts, want):
    from jobagent.apply import forms
    assert forms._under_heading("How did you hear about us?", "Initech Source", texts) == want


@pytest.mark.parametrize("label, value, got, want", [
    ("What base salary or hourly rate do you expect?", "$31 or more, or the posted pay", "31", True), ("What salary do you expect?", "$31 or more", "31", False),
    ("What hourly rate do you expect?", "$31 to $35", "31", False), ("What hourly rate do you expect?", "$31 or more", "3", False), ("What hourly rate do you expect?", "$31 or more", "", False)])
def test_a_pay_box_that_keeps_only_the_number(label, value, got, want):
    from jobagent.apply import forms
    assert forms._kept_the_number(label, value, got) is want


ASKED_BACK = 'Did you answer "No" to Question 1 (you are not legally authorized to work in the United States) or "Yes" to Question 2 (you will need Initech to sponsor you for a visa)?'


@pytest.mark.parametrize("label, authorized, sponsor, want", [
    (ASKED_BACK, True, False, "No"), (ASKED_BACK, True, True, None), (ASKED_BACK, False, False, None), (ASKED_BACK, None, False, None),
    ('Did you answer "No" to Question 1 or "Yes" to Question 2?', True, False, None)])
def test_a_question_that_asks_back_two_legal_answers(label, authorized, sponsor, want):
    from jobagent.apply import legal
    work = {"authorized_to_work_in_us": authorized, "requires_sponsorship_now_or_future": sponsor}
    assert legal.answer({"label": label, "kind": "combobox", "options": ["Yes", "No"], "required": True}, {"work_authorization": work}, "Initech") == want


def test_working_on_site_apart_from_health_or_religion():
    label = ("This job requires employees to work onsite at the office at least three days per week and the company provides reasonable accommodations to help with this. "
             "Other than for reasons related to your religion, a disability, or a medical condition, are you able to meet this requirement?")
    plain = "This job requires employees to work onsite at the office at least three days per week. Are you able to meet this requirement?"
    assert ask("onsite_ok", label, ["Yes", "No"], "combobox") == ask("onsite_ok", plain, ["Yes", "No"], "combobox") == "Yes"


DECOR = ["1. Woman", "2. Man", "3. Non-Binary", "4. Do Not Wish to Disclose (Candidate ONLY)"]
RACES = ["Asian (Not Hispanic or Latino) (United States of America)", "White (Not Hispanic or Latino) (United States of America)", "Hispanic or Latino (United States of America)", "I do not wish to self-identify (United States of America)"]


@pytest.mark.parametrize("key, value, latin, options, want", [
    ("gender", "Male", "No", DECOR, "2. Man"), ("gender", "Female", "No", DECOR, "1. Woman"), ("gender", "Decline to self-identify", "No", DECOR, DECOR[3]), ("gender", "", "No", DECOR, None),
    ("gender", "Male", "No", ["1. Man", "2. Man", "3. Woman"], None),
    ("race", "White", "No", RACES, RACES[1]), ("race", "White", "Yes", RACES, RACES[2]), ("race", "White", "", RACES, None), ("race", "Asian", "No", ["Asian: Korean (United States of America)", "Asian (United States of America)"], "Asian (United States of America)"),
    ("race", "Asian", "No", ["Asian: Korean (United States of America)", "White (United States of America)"], None),
    ("race", "White", "No", ["White (Canada)", "Asian (Canada)"], None)])
def test_identity_choices_with_numbers_and_notes(key, value, latin, options, want):
    from jobagent.apply import legal
    assert legal._identity(key, value, {"hispanic_or_latino": latin}, options) == want


KINDS = ["Employee", "Intern", "Agency worker", "I have not worked for Hooli in the past."]


@pytest.mark.parametrize("options, said, want", [
    (KINDS, "No", [KINDS[3]]), (KINDS, "Yes", None), (KINDS, "", None), (KINDS[:3], "No", None), ([*KINDS[:3], "I have not worked for Globex in the past."], "No", None)])
def test_in_which_capacity_someone_worked_there(options, said, want):
    from jobagent.apply import meaning
    answers_ = {**_said(), **{ask_: said for ask_ in meaning._PAST_ASKS}}
    row = {"id": "1", "title": "Intern", "company": "Hooli", "locations": '["Austin, TX"]', "description": "", "resume": "SWE"}
    f = {"id": "1", "label": "Have you ever worked at Hooli in the following capacity:", "kind": "checkbox", "options": options, "required": True, "nth": 0, "value": ""}
    assert resolve.answer("worked_here", f, person(), row, answers_) == want
    # the made-up applicant's resume lists Initech: "never" would be untrue there
    theirs = {**f, "label": f["label"].replace("Hooli", "Initech"), "options": [o.replace("Hooli", "Initech") for o in options]}
    assert resolve.answer("worked_here", theirs, person(), {**row, "company": "Initech"}, answers_) is None


SPOUSE = "Is your current U.S. work authorization based on your status as a spouse of an H-1B or L-1 visa holder?"


@pytest.mark.parametrize("label, resident, need, want", [(SPOUSE, True, False, "No"), (SPOUSE, False, False, None), (SPOUSE, True, True, None), (SPOUSE, None, False, None),
                                                         ("Do you know the spouse of an H-1B visa holder?", True, False, None)])
def test_work_authorization_through_a_spouse(label, resident, need, want):
    p = person()
    p["work_authorization"].update(us_citizen_or_permanent_resident=resident, requires_sponsorship_now_or_future=need, citizenship="")
    row = {"id": "1", "title": "Intern", "company": "Initech", "locations": '["Austin, TX"]', "description": "", "resume": "SWE"}
    f = {"id": "1", "label": label, "kind": "combobox", "options": ["Yes", "No"], "required": True, "nth": 0, "value": ""}
    assert resolve.answer("work_status", f, p, row, _said()) == want


def test_able_to_work_there_or_willing_to_move_at_own_cost():
    label = "Are you able to work every day in the location listed for this job? If not, are you willing to relocate at your own expense to take a job with Initech?"
    paid = {**_said(), "Would you pay for your own housing and move if the company doesn't?": "Yes"}
    assert ask("local_or_relocate", label, ["Yes", "No"], "combobox", said=paid) == "Yes"
    assert ask("local_or_relocate", label, ["Yes", "No"], "combobox", said={**paid, "Would you pay for your own housing and move if the company doesn't?": "No"}) is None


@pytest.mark.parametrize("options, latin, want", [
    (["Asian (United States of America)", "White (United States of America)", "Hispanic or Latino: Cuban (United States of America)", "Hispanic or Latino (United States of America)"], "No", "White (United States of America)"),
    (["Asian (United States of America)", "White (United States of America)", "Hispanic or Latino (United States of America)"], "Yes", None),
    (["Hispanic or Latino", "Not Hispanic or Latino"], "No", None), (["Yes", "No"], "No", None), (["Welsh", "English", "Irish"], "No", None)])
def test_ethnicity_over_a_list_of_races(options, latin, want):
    from jobagent.apply import legal
    f = {"label": "Please select your ethnicity.", "kind": "combobox", "options": options, "required": True}
    assert legal.answer(f, {"eeo": {"race": "White", "hispanic_or_latino": latin}}, "Hooli") == want
