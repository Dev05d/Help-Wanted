"""A meaning turned into the fictional applicant's answer, and the traps where only they may answer."""
import copy
from datetime import date

import pytest

from jobagent import config
from jobagent.apply import meaning, resolve
from jobagent.apply.intents import INTENTS

YN = ["Yes", "No"]
ROW = {"id": "j1", "company": "Example Robotics", "title": "Intern", "resume": "SWE", "locations": '["San Francisco, CA"]'}
ABROAD = {**ROW, "locations": '["Toronto, Canada"]'}
Q = resolve.SETUP_QUESTIONS

SAID = {
    "Are you at least 18?": "Yes",
    "Do you have relatives working at the company? (used for every company)": "No",
    "Have you worked for this company before?": "No",
    "Have you ever been employed by this company?": "No",
    "Are you bound by a non-compete or similar agreement?": "No",
    "Are you currently enrolled as a student?": "Yes",
    "What is the highest degree you have COMPLETED? (High school if you have no college degree yet)": "Bachelor's degree",
    'What should "highest education" say when the form doesn\'t mention completed or in progress?': "Master's degree",
    "What is your major?": "Computer Science",
    "When can you start the internship?": "May 2027",
    "When could you start full-time work after graduating?": "June 2028",
    "How many weeks or months are you available for an internship?": "12 weeks",
    "What are your pronouns? (skip to leave the question for later)": "He/him",
    "Do you agree to a background check or drug test?": "Yes",
    "Have you ever been convicted of a crime?": "No",
    "Which languages do you speak, and how well?": "English, fluent",
    "Are you willing to travel for work?": "Yes",
    "How much travel would you accept? (for example 25%)": "25%",
    "Which locations are you open to?": "Anywhere in the U.S.",
    "Do you have a valid driver's license?": "Yes",
    "Do you have reliable transportation to work?": "Yes",
    "Do you have other offers or deadlines?": "No",
    "Who is your current employer? (N/A if none; include a campus job)": "N/A",
    "Who is your most recent employer?": "Acme Cloud",
    "What pay do you expect?": "Negotiable",
    "Does the pay range in the posting work for you?": "Yes",
    "Can you work on site or in the office?": "Yes",
    "What is the latest date you could work until?": "August 2027",
    "Do you work for a government, or have you served in the military?": "No",
    "Have you been barred from U.S. health care or government contract programs?": "No",
    "Do you hold a U.S. security clearance? (say which, or No)": "No",
    "Have you ever applied for a U.S. security clearance before?": "No",
    "Could you obtain a U.S. security clearance? (skip if you aren't sure)": "No",
    "Have you ever been fired from a job?": "No",
    "Are you vaccinated against COVID-19? (skip to be asked each time)": "Yes",
    "Are you authorized to work under OPT, or using it now?": "No",
    "In which country are you a permanent resident?": "China",
    **{Q[k]: v for k, v in {
        "sponsor_now": "No", "sponsor_future": "Yes", "export_license": "Yes", "referrer_name": "N/A", "minor_permit": "N/A",
        "essential_functions": "Yes", "accommodation": "No", "tobacco_vaccine": "No", "preferred_last_name": "Rivera",
        "other_names": "None", "pronounce_name": "AL-ex", "other_email": "al.second@example.com", "school_country": "United States",
        "minor": "None", "gpa_scale": "4.0", "test_score": "N/A", "study_year": "First-year Master's", "school_credit": "No",
        "fulltime_ok": "Yes", "hours": "40", "living_during": "Near the office", "title_now": "AI Engineer Intern",
        "contact_employer": "No", "internships_count": "3", "languages": "English, Mandarin", "heard_details": "GitHub list",
        "recording": "Yes"}.items()},
}


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    monkeypatch.setattr(meaning, "_setup", lambda: tuple(SAID.items()))
    loaded = config.settings()
    monkeypatch.setattr(config, "settings", lambda: {**loaded, "applying": {"accept_policies": True}})


def person(kind="visa", **work):
    p = copy.deepcopy(config.profile())
    w = p["work_authorization"]
    if kind == "citizen":
        w.update(us_citizen_or_permanent_resident=True, permanent_or_indefinite=True, citizenship="United States", visa_status="none")
    elif kind == "green":
        w.update(us_citizen_or_permanent_resident=True, permanent_or_indefinite=True, citizenship="Brazil", visa_status="none", green_card="yes")
    elif kind == "sponsored":
        w.update(requires_sponsorship_now_or_future=True)
    w.update(work)
    return p


def ask(intent, label, options=YN, kind="radio", who="visa", row=ROW, said=None, profile=None, required=True):
    field = {"label": label, "kind": kind, "options": list(options), "required": required}
    return resolve.answer(intent, field, profile or person(who), row, SAID if said is None else said)


def box(intent, label, **kw):
    return ask(intent, label, (), "text", **kw)


US = "Are you legally authorized to work in the United States?"


@pytest.mark.parametrize("intent, label, kw, want", [
    ("auth_us", US, {}, "Yes"),
    ("auth_us", US, {"kind": "combobox", "options": []}, "Yes"),
    ("auth_us", US, {"kind": "checkbox"}, ["Yes"]),
    ("auth_us", US, {"who": "citizen", "options": ["Yes, I am a U.S. citizen or permanent resident", "No"]},
     "Yes, I am a U.S. citizen or permanent resident"),
    ("auth_us_any_employer", "Are you authorized to work for any employer in the US?", {"who": "citizen"}, "Yes"),
    ("auth_without_sponsor", "Can you work in the US without sponsorship?", {}, "Yes"),
    ("auth_without_sponsor", "Can you work in the US without sponsorship?", {"who": "sponsored"}, "No"),
    ("auth_elsewhere", "Are you authorized to work in China?", {}, "Yes"),
    ("auth_proof", "Can you provide proof of work authorization in the US?", {}, "Yes"),
    ("sponsor_ever", "Will you now or in the future require sponsorship?", {}, "No"),
    ("sponsor_ever", "Will you now or in the future require sponsorship?", {"who": "sponsored"}, "Yes"),
    ("sponsor_now", "Do you currently require sponsorship?", {}, "No"),
    ("sponsor_now", "Do you currently require sponsorship?", {"who": "sponsored"}, "No"),
    ("sponsor_future", "Will you require sponsorship in the future?", {"who": "sponsored"}, "Yes"),
    ("sponsor_plain", "Do you require sponsorship?", {}, "No"),
    ("opt_cpt", "Will you need CPT or OPT?", {"who": "citizen"}, "No"),
    ("opt_cpt", "Are you currently using OPT?", {}, "No"),
    ("work_status", "Which describes your status?", {"who": "citizen", "options": ["U.S. Citizen", "Permanent Resident", "Other"]}, "U.S. Citizen"),
    ("work_status", "Which describes your status?", {"who": "green", "options": ["U.S. Citizen", "Green card holder", "Other"]}, "Green card holder"),
    ("work_status", "Which describes your status?", {"options": ["U.S. Citizen", "F-1 Student", "F-1 CPT"]}, "F-1 Student"),
    ("us_citizen", "Are you a U.S. citizen?", {"who": "citizen"}, "Yes"),
    ("us_citizen", "Are you a U.S. citizen?", {}, "No"),
    ("citizen_or_resident", "Are you a U.S. citizen or permanent resident?", {"who": "green"}, "Yes"),
    ("us_person", "Are you a U.S. person under ITAR?", {"who": "green"}, "Yes"),
    ("export_license", "Would you need an export license?", {"who": "citizen"}, "No"),
    ("export_license", "Would you need an export license?", {}, "Yes"),
    ("listed_country", "Are you a citizen of Cuba, Iran, North Korea or Syria?", {"who": "citizen"}, "No"),
    ("citizenship_country", "Country of citizenship", {"options": ["China", "United States"], "kind": "select"}, "China"),
    ("clearance_held", "Do you hold a security clearance?", {}, "No"),
    ("clearance_obtain", "Are you able to obtain a clearance?", {}, "No"),
    ("clearance_applied", "Have you ever applied for or been denied a clearance?", {}, "No"),
    ("worked_here", "Have you ever worked for Example Robotics?", {}, "No"),
    ("works_here_now", "Do you currently work for Example Robotics?", {}, "No"),
    ("worked_other", "Have you worked for Vandelay or Hooli?", {}, "No"),
    ("worked_government", "Have you worked for a government agency?", {}, "No"),
    ("knows_employee", "Do you have relatives working here?", {}, "No"),
    ("referred", "Were you referred by an employee?", {}, "No"),
    ("noncompete", "Are you bound by a non-compete?", {}, "No"),
    ("convicted", "Have you been convicted of a felony?", {}, "No"),
    ("fired", "Have you ever been fired or asked to resign?", {}, "No"),
    ("debarred", "Are you debarred or excluded from federal health care programs?", {}, "No"),
    ("adult", "Are you at least 18 years old?", {}, "Yes"),
    ("essential_functions", "Can you perform the essential functions with or without accommodation?", {}, "Yes"),
    ("accommodation", "Do you need an accommodation for the interview?", {}, "No"),
    ("screening_agree", "Do you agree to a background check?", {}, "Yes"),
    ("tobacco_vaccine", "Do you use tobacco?", {}, "No"),
    ("tobacco_vaccine", "Are you fully vaccinated against COVID-19?", {}, "Yes"),
    ("pronouns", "Pronouns", {"options": ["He/Him", "She/Her"]}, "He/Him"),
    ("city", "City", {"options": ["Ann Arbor", "Austin"], "kind": "select"}, "Ann Arbor"),
    ("state", "State", {"options": ["MI", "OH"], "kind": "select"}, "MI"),
    ("country", "Country", {"options": ["United States +1", "China +86"], "kind": "select"}, "United States +1"),
    ("in_us", "Do you currently live in the United States?", {}, "Yes"),
    ("gender", "Gender", {"options": ["Male", "Female", "Decline to answer"]}, "Male"),
    ("race", "Race", {"options": ["Asian", "White", "Decline to answer"]}, "Decline to answer"),
    ("hispanic", "Are you Hispanic or Latino?", {"options": ["Yes", "No", "Decline to answer"]}, "Decline to answer"),
    ("veteran", "Veteran status", {"options": ["I am not a veteran", "I am a veteran"]}, "I am not a veteran"),
    ("disability", "Disability status", {"options": ["Yes", "No", "I do not want to answer"]}, "I do not want to answer"),
    ("orientation", "Sexual orientation", {"options": ["Heterosexual", "Prefer not to say"]}, "Prefer not to say"),
    ("school", "School", {"options": ["University of Michigan", "University of Michigan - Flint"]}, "University of Michigan"),
    ("school_country", "Do you attend a school in the United States?", {}, "Yes"),
    ("major", "Major", {"options": ["Computer Science", "Mathematics"]}, "Computer Science"),
    ("degree_now", "Degree you are pursuing", {"options": ["Bachelor's degree", "Master's degree", "PhD"]}, "Master's degree"),
    ("degree_done", "Highest degree completed", {"options": ["High School", "Bachelor's", "Master's"]}, "Bachelor's"),
    ("degree_highest", "Highest level of education", {"options": ["Bachelor's", "Master's"]}, "Master's"),
    ("graduation", "Expected graduation", {"options": ["Fall 2027", "Spring 2028", "Fall 2028"]}, "Spring 2028"),
    ("graduation", "Expected graduation", {"options": ["December 2027 - June 2028", "July 2028 or later"]}, "December 2027 - June 2028"),
    ("graduation", "Expected graduation", {"options": ["2027 or earlier", "2028", "2029+"]}, "2028"),
    ("graduation", "Graduation year", {"options": ["2027", "2028"]}, "2028"),
    ("graduation", "Graduation month", {"options": ["Apr", "May", "Jun"]}, "May"),
    ("graduation_range", "Will you graduate between December 2027 and June 2028?", {}, "Yes"),
    ("graduation_range", "Are you graduating in 2027?", {}, "No"),
    ("graduation_range", "Will you graduate in 2028 or later?", {}, "Yes"),
    ("enrolled", "Are you currently enrolled?", {}, "Yes"),
    ("enrolled_later", "Will you return to school after the internship?", {}, "Yes"),
    ("enrolled_bachelor", "Are you pursuing a bachelor's degree?", {}, "No"),
    ("enrolled_graduate", "Are you in a master's or PhD program?", {}, "Yes"),
    ("studies_field", "Are you pursuing a degree in Computer Science or a related field?", {}, "Yes"),
    ("school_credit", "Do you need this internship for school credit?", {}, "No"),
    ("gpa_other_degree", "Undergraduate GPA", {"options": ["3.0 - 3.49", "3.5 - 4.0"]}, "3.5 - 4.0"),
    ("gpa_minimum", "Is your undergraduate GPA 3.0 or higher?", {}, "Yes"),
    ("fulltime_ok", "Can you work full time, 40 hours per week?", {}, "Yes"),
    ("season", "Which season are you applying for?", {"options": ["Summer 2027", "Fall 2027"]}, "Summer 2027"),
    ("deadlines", "Do you have other offers?", {}, "No"),
    ("onsite_ok", "Can you work on site?", {}, "Yes"),
    ("relocate_ok", "Are you willing to relocate?", {}, "Yes"),
    ("local_or_relocate", "Do you live nearby or are you willing to relocate?", {}, "Yes"),
    ("travel_ok", "Are you willing to travel up to 20%?", {}, "Yes"),
    ("transport", "Do you have reliable transportation?", {}, "Yes"),
    ("drivers_license", "Do you have a driver's license?", {}, "Yes"),
    ("pay_ok", "Does this pay work for you?", {}, "Yes"),
    ("contact_employer", "May we contact your current employer?", {}, "No"),
    ("internships_count", "Have you had an internship before?", {}, "Yes"),
    ("internships_count", "How many internships?", {"options": ["0", "1-2", "3+"]}, "3+"),
    ("languages", "Do you speak Mandarin?", {}, "Yes"),
    ("heard", "How did you hear about us?", {"options": ["Job Board", "Friend"]}, "Job Board"),
    ("recording", "May we record the interview?", {}, "Yes"),
    ("other_names", "Have you used another name?", {}, "No"),
])
def test_choices(intent, label, kw, want):
    assert ask(intent, label, **kw) == want


@pytest.mark.parametrize("intent, label, want", [
    ("full_name", "Full legal name", "Alex Rivera"),
    ("preferred_name", "Preferred first name", "Al"),
    ("preferred_last_name", "Preferred last name", "Rivera"),
    ("other_names", "Former names", "None"),
    ("pronounce_name", "How do you pronounce your name?", "AL-ex"),
    ("other_email", "School email", "arivera@umich.example.edu"),
    ("other_email", "Secondary email", "al.second@example.com"),
    ("address", "Street address", "123 Main St"),
    ("address", "Full address", "123 Main St, Ann Arbor, Michigan 48104"),
    ("city_state", "Current location", "Ann Arbor, Michigan"),
    ("zip", "Zip code", "48104"),
    ("linkedin", "LinkedIn", "https://www.linkedin.com/in/alex-rivera-example"),
    ("github", "GitHub URL", "https://github.com/alex-rivera-example"),
    ("website", "Portfolio", "https://github.com/alex-rivera-example"),
    ("referrer_name", "Who referred you?", "N/A"),
    ("minor_permit", "If under 18, can you provide a work permit?", "N/A"),
    ("degree_and_major", "Degree and field", "M.S. in Computer Science"),
    ("graduation", "Graduation date (MM/YYYY)", "05/2028"),
    ("graduation", "Graduation term", "Spring 2028"),
    ("graduation", "Graduation date", "May 2028"),
    ("minor", "Minor", "None"),
    ("gpa_scale", "GPA scale", "4.0"),
    ("test_score", "SAT score", "N/A"),
    ("study_year", "Year of study", "First-year Master's"),
    ("start_date", "Earliest start date", "May 2027"),
    ("end_date", "Latest end date", "August 2027"),
    ("work_dates", "Availability", "Summer 2027 (May/June 2027)"),
    ("hours", "Hours per week", "40"),
    ("fulltime_after", "When can you start full time?", "June 2028"),
    ("location_choice", "Preferred location", "Anywhere in the U.S."),
    ("living_during", "Where will you live?", "Near the office"),
    ("pay_expected", "Expected pay", "Negotiable"),
    ("employer_now", "Current employer", "N/A"),
    ("employer_now", "Current or most recent employer", "Acme Cloud"),
    ("title_now", "Job title", "AI Engineer Intern"),
    ("languages", "What languages do you speak?", "English, Mandarin"),
    ("heard", "How did you hear about us?", "Online job board / GitHub"),
    ("heard_details", "Please give details", "GitHub list"),
])
def test_text_boxes(intent, label, want):
    assert box(intent, label) == want


@pytest.mark.parametrize("intent, label, kw", [
    # options that say more than setup does, or two that fit
    ("auth_us", US, {"options": ["No, but I will in the future", "Yes - I hold a green card"]}),
    ("auth_us", US, {"options": ["Yes, with sponsorship", "Yes, without sponsorship", "No"]}),
    ("work_status", "Status", {"who": "citizen", "options": ["U.S. Citizen", "U.S. Citizen or Permanent Resident"]}),
    ("work_status", "Status", {"who": "sponsored", "options": ["F-1 OPT", "F-1 CPT", "H-1B"]}),
    ("sponsor_ever", "Will you require sponsorship?", {"who": "sponsored", "options": ["Yes, H-1B", "No"]}),
    # setup says "now or later", not which
    ("sponsor_now", "Do you need sponsorship now?", {"who": "sponsored", "said": {}}),
    ("sponsor_future", "Sponsorship in the future?", {"who": "sponsored", "said": {}}),
    ("sponsor_plain", "Do you require sponsorship?", {"who": "sponsored"}),
    # a label that turns the question round
    ("sponsor_ever", "Please confirm you will not require sponsorship", {}),
    ("auth_us", "Are you authorized to work in the US without sponsorship?", {}),
    ("auth_us", "Are you authorized to work in the US permanently?", {}),
    ("auth_us", US, {"kind": "checkbox_single", "options": [], "profile": person(authorized_to_work_in_us=False)}),
    ("auth_without_sponsor", "Are you currently able to work without sponsorship?", {"who": "sponsored"}),
    ("us_citizen", "Are you not a U.S. citizen?", {"who": "citizen"}),
    # abroad
    ("auth_us", "Are you authorized to work in the country of this job?", {"row": ABROAD}),
    ("auth_us", "Are you authorized to work in Canada?", {}),
    ("sponsor_ever", "Will you require sponsorship?", {"row": ABROAD}),
    ("auth_elsewhere", "Are you authorized to work in Canada?", {}),
    ("auth_elsewhere", "Will you need a visa to work in China?", {}),
    ("auth_us_any_employer", "Can you work for any employer in the US?", {}),
    ("us_citizen", "Are you a citizen of Canada?", {"who": "citizen"}),
    ("us_citizen", "Are you a citizen?", {"who": "citizen", "row": ABROAD}),
    ("relocate_ok", "Are you willing to relocate?", {"row": ABROAD}),
    ("onsite_ok", "Can you work on site in London?", {}),
    ("commute", "Do you live within commuting distance of Boston?", {}),
    # nothing in setup for a non-citizen
    ("us_person", "Are you a U.S. person?", {}),
    ("export_license", "Would you need an export license?", {"said": {}}),
    ("listed_country", "Are you a citizen of Cuba, Iran or China?", {"who": "citizen"}),
    ("listed_country", "Are you a citizen of one of the listed countries?", {"who": "citizen"}),
    ("citizenship_country", "Country of citizenship or permanent residency", {"who": "green", "options": ["Brazil", "United States"]}),
    ("clearance_obtain", "Can you obtain a clearance?", {"said": {}}),
    ("clearance_held", "Do you hold a clearance?", {"said": {}}),
    # past employers, people, records
    ("worked_here", "Have you ever worked for Acme Cloud?", {"row": {**ROW, "company": "Acme Cloud"}}),
    ("worked_here", "Have you ever worked here?", {"said": {}}),
    ("worked_other", "Have you worked for Initech?", {}),
    ("worked_other", "Have you worked for one of our competitors?", {}),
    ("worked_other", "Have you worked for a Big Four firm such as Deloitte?", {}),
    ("applied_here", "Have you applied here before?", {}),
    ("knows_employee", "Do you know anyone who works here?", {}),
    ("convicted", "Do you have pending charges?", {}),
    ("noncompete", "Are you bound by any agreement?", {"said": {"Are you bound by a non-compete or similar agreement?": "Yes"}}),
    ("debarred", "Have you held a FINRA license?", {}),
    ("adult", "Are you at least 21?", {}),
    ("screening_agree", "Do you agree to a credit check?", {}),
    ("screening_agree", "Can you pass a drug test?", {}),
    ("tobacco_vaccine", "Are you willing to get vaccinated against COVID?", {}),
    # dates and numbers it can't work out
    ("graduation", "Expected graduation", {"options": ["Spring 2028", "May 2028"]}),
    ("graduation", "Expected graduation", {"options": ["Before the 2028 season", "Later"]}),
    ("graduation_range", "Will you graduate before May 2028?", {}),
    ("graduation_range", "Will you graduate between 2027 and 2028 with a thesis?", {}),
    ("dates_ok", "Can you work from June to August 2027?", {}),
    ("weeks_ok", "Can you commit to 16 weeks?", {}),
    ("fulltime_ok", "Can you work 50 hours a week?", {}),
    ("fulltime_ok", "Can you work full time during the school year?", {}),
    ("gpa", "Current GPA", {"kind": "text", "options": []}),
    ("gpa_minimum", "Is your GPA 3.0 or higher?", {}),
    ("travel_ok", "Are you willing to travel 50%?", {}),
    ("studies_field", "Are you pursuing a degree in Electrical Engineering?", {}),
    ("race", "Race", {"options": ["Asian", "White"]}),
    # answered elsewhere or only by the applicant
    ("essay", "Why us?", {"kind": "textarea", "options": []}),
    ("follow_up", "If yes, explain", {"kind": "text", "options": []}),
    ("signature", "Signature", {"kind": "text", "options": []}),
    ("pronouns", "Pronouns", {"options": ["They/Them"]}),
])
def test_left_to_the_applicant(intent, label, kw):
    assert ask(intent, label, **kw) is None


def test_commute_only_to_the_home_city():
    assert ask("commute", "Do you live within commuting distance of Ann Arbor, MI?") == "Yes"
    assert ask("commute", "Do you live near Ann Arbor, OH?") is None


def test_dates_inside_availability():
    p = person()
    p["availability"] = "May 2027 to August 2027"
    assert ask("dates_ok", "Can you work from June to August 2027?", profile=p) == "Yes"
    assert ask("dates_ok", "Can you work from June to September 2027?", profile=p) is None
    assert ask("weeks_ok", "Are you available for the full 10 weeks?", profile=p) == "Yes"


def test_today():
    assert ask("today", "Today's date", (), "date") == date.today().isoformat()
    assert box("today", "Date (MM/DD/YYYY)") == date.today().strftime("%m/%d/%Y")
    assert box("today", "Date") is None


def test_consents():
    truthful = "I certify that the information provided is true and accurate"
    assert ask("truthful", truthful, (), "checkbox_single") is True
    assert ask("job_facts", "I understand this role is based in Austin", (), "checkbox_single") is True
    assert ask("ai_rules", "I agree not to use AI in interviews", ["I agree", "I do not agree"]) == "I agree"
    assert ask("ai_rules", "Did you use AI on this application?") is None
    assert ask("job_facts", "I understand and confirm that I am a U.S. citizen", (), "checkbox_single") is None
    assert ask("job_facts", "I acknowledge I will repay training costs", (), "checkbox_single") is None
    assert ask("other_jobs", "I consent to be considered for other job opportunities") == "Yes"
    assert ask("policy_agree", "I acknowledge the privacy policy", (), "checkbox_single") is True
    assert ask("texts", "May we send you SMS text messages?") == "No"
    assert ask("marketing", "Send me marketing", (), "checkbox_single", required=False) is None
    assert ask("calls", "Do you consent to automated calls?", required=False) is None
    notice = "Electronic records disclosure: I consent to receiving documents electronically. Sign with your full name."
    assert box("electronic_records", notice) == "Alex Rivera"


def test_consents_need_the_switch(monkeypatch):
    loaded = config.settings()
    monkeypatch.setattr(config, "settings", lambda: {**loaded, "applying": {}})
    assert ask("policy_agree", "I acknowledge the privacy policy", (), "checkbox_single") is None
    assert ask("truthful", "I certify my answers are true", (), "checkbox_single") is None


def test_every_meaning_has_an_answer_or_a_stated_none():
    covered = set(resolve._HANDLERS) | resolve.UNANSWERABLE
    assert set(INTENTS) == covered and not set(resolve._HANDLERS) & resolve.UNANSWERABLE
    assert set(resolve.SETUP_QUESTIONS) <= set(INTENTS)


KINDS = ("text", "textarea", "radio", "buttons", "select", "combobox", "checkbox", "checkbox_single", "date", "number", "file", "odd", None)


@pytest.mark.parametrize("intent", sorted(INTENTS))
def test_never_raises_and_choices_are_options(intent):
    for label in ("", US, "I agree. Are you 18? 2028", "GPA at least 3.0"):
        for kind in KINDS:
            for options in ((), ("Yes", "No"), ("Other",)):
                for profile, row, said in ((person(), ROW, SAID), ({}, None, {}), (person("citizen"), ABROAD, None)):
                    got = resolve.answer(intent, {"label": label, "kind": kind, "options": list(options)}, profile, row, said)
                    if isinstance(got, list):
                        assert kind == "checkbox" and set(got) <= set(options)
                    elif isinstance(got, str) and options:
                        assert got in options
