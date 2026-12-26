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
    ("auth_us", "Are you authorized to work in the US permanently?", {}),
    ("auth_us", US, {"kind": "checkbox_single", "options": [], "profile": person(authorized_to_work_in_us=False)}),
    ("auth_without_sponsor", "Are you currently able to work without sponsorship?", {"who": "sponsored"}),
    ("us_citizen", "Are you not a U.S. citizen?", {"who": "citizen"}),
    # abroad
    ("auth_us", "Are you authorized to work in the country of this job?", {"row": ABROAD}),
    ("auth_us", "Are you authorized to work in Canada?", {}),
    ("sponsor_ever", "Will you require sponsorship?", {"row": ABROAD}),
    ("auth_elsewhere", "Are you authorized to work in Canada?", {}),
    ("auth_us_any_employer", "Can you work for any employer in the US?", {}),
    ("us_citizen", "Are you a citizen of Canada?", {"who": "citizen"}),
    ("us_citizen", "Are you a citizen?", {"who": "citizen", "row": ABROAD}),
    ("relocate_ok", "Are you willing to relocate?", {"row": ABROAD}),
    ("onsite_ok", "Can you work on site in London?", {}),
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


# ---- the words decide which place or right-to-work question it is (reading.py), whatever close meaning the model named
HOME = {"city": "Ann Arbor", "county": "Washtenaw", "state": "Michigan", "zip": "48104", "country": "United States"}
MOVE = ["I already live near the office", "I am willing to relocate before I start", "I am not willing to relocate"]


@pytest.mark.parametrize("label, want", [
    ("Are you located in Denver or Phoenix?", "No"),
    ("Are you currently based in the San Francisco Bay Area?", "No"),
    ("Do you live in the United States or Canada?", "Yes"),
    ("Do you live in one of these states? OH, NY, MI", "Yes"),
    ("Do you live in one of these states? CA, OR, WA", "No"),
    ("Are you based in Portugal?", "No"),
    ("This job is in Reno. Are you currently living in the Reno area?", "No"),
    ("Do you live near our Denver office and will you come in three days a week?", "No"),
    ("Do you live near our Denver office or would you relocate?", "Yes"),
    ("If you are not based in Seattle, are you willing to relocate?", "Yes"),
    ("If you are based outside Seattle, are you willing to relocate to Seattle?", "Yes"),
    ("Can you work from our Boston office 3 days a week?", "Yes"),
    ("This role is in our Boston office three days a week. Does this schedule work for you?", "Yes"),
    ("Will you require relocation to work in our Boston office?", "Yes"),
    ("Are you located in Ann Arbor?", "Yes"),
    # can't be told, or two things at once
    ("Are you located in Detroit?", None), ("Are you within 50 miles of Toledo, OH?", None), ("Are you based on the East Coast?", "No"), ("Are you based in the Midwest?", "Yes"), ("Do you live in the Tri-State area?", None),
    ("Do you live in Northern Michigan?", None), ("Can you work from our London office 3 days a week?", None),
    ("Do you have any plans to relocate?", None), ("Are you open to relocating at your own expense?", None),
    ("Please confirm you understand that if you are not located in Reno, you will not be considered.", None),
    ("Are you local to Reno? Are you able to travel weekly?", None), ("Do you live near one of our stores?", None),
])
def test_places_named_in_a_question(label, want):
    for meant in ("commute", "city_state", "onsite_ok", "local_or_relocate"):
        assert ask(meant, label) == want, meant


def test_described_choices_about_moving():
    here, there = {**ROW, "locations": '["Ann Arbor, MI"]'}, {**ROW, "locations": '["Reno, NV"]'}
    for label in ("Which statement fits you best? This role is on site.", "Do you live near the office for this role, or would you relocate?"):
        assert ask("local_or_relocate", label, options=MOVE, row=there) == MOVE[1]
        assert ask("local_or_relocate", label, options=MOVE, row=here) == MOVE[0]


@pytest.mark.parametrize("label, want", [
    ("What city do you live in?", "Ann Arbor"), ("Where are you based? (city, state, country)", "Ann Arbor, Michigan, United States"), ("Location", "Ann Arbor, Michigan"),
    ("What state do you live in?", "Michigan"), ("What state will you be working in?", None), ("Which city do you plan to live in this summer?", None), ("Work location", None),
])
def test_open_place_questions(label, want):
    for meant in ("city", "state", "city_state", "location_choice"):
        assert ask(meant, label, options=[], kind="text") == want


def test_every_listed_place_only_when_setup_says_anywhere():
    towns = ["Reno, NV", "Boston, MA"]
    assert ask("location_choice", "Which offices are you open to working from?", options=towns, kind="checkbox") == towns
    assert ask("location_choice", "Which offices are you open to working from?", options=[*towns, "London"], kind="checkbox") == towns
    assert ask("location_choice", "Which office do you prefer?", options=towns) is None


@pytest.mark.parametrize("label, want", [
    ("Will you now or in the future need sponsorship (e.g. H-1B)?", "No"), ("We can't sponsor visas for this role. Are you authorized to work in the U.S.?", "Yes"),
    ("Are you authorized to work in the US without sponsorship?", "Yes"), ("Are you authorized to work in the United States or Canada?", "Yes"),
    ("Are you authorized to work in the U.S., and will you need sponsorship later?", None), ("Do you need sponsorship to work in the U.S. or Canada?", None),
])
def test_the_words_say_which_right_to_work_question_it_is(label, want):
    for meant in ("auth_us", "sponsor_ever", "auth_elsewhere"):
        assert ask(meant, label) == want


def test_other_countries_only_from_setup():
    q = "Are you legally authorized to work in Germany?"
    assert ask("auth_elsewhere", q) is None   # setup says nothing about it: never assumed
    none = {**SAID, Q["auth_elsewhere"]: "None"}
    assert ask("auth_elsewhere", q, said=none) == "No"
    assert ask("auth_elsewhere", "Will you need visa sponsorship to work in Germany?", said=none) == "Yes"
    assert ask("auth_elsewhere", q, said={**SAID, Q["auth_elsewhere"]: "Germany"}) == "Yes"
    assert ask("auth_elsewhere", "Will you need a visa to work in China?") == "No"   # a citizen of China


def test_friends_and_relatives_are_two_facts():
    friends = {**SAID, Q["knows_employee"]: "No"}
    assert ask("knows_employee", "Do you have any friends who work here?") is None
    assert ask("knows_employee", "Do you have any friends or relatives who work here?", said=friends) == "No"
    assert ask("knows_employee", "Do you have any friends or relatives who work here?", said={**friends, Q["knows_employee"]: "Yes"}) is None


@pytest.mark.parametrize("intent, label, kw, want", [
    ("languages", "Are you fluent in Dutch?", {}, "No"), ("languages", "Are you fluent in English and Dutch?", {}, "No"), ("languages", "Do you speak Cantonese?", {}, None),
    ("languages", "Which of these do you speak?", {"options": ["English", "Dutch", "None"], "kind": "checkbox"}, ["English"]),
    ("degree_has", "Do you have a bachelor's degree?", {}, "Yes"), ("degree_has", "Do you have a law degree (JD)?", {}, "No"),
    ("degree_has", "Do you have a bachelor's degree in nursing?", {}, None), ("degree_has", "Do you have a bachelor's degree or equivalent experience?", {}, None),
    ("time_zone", "What time zone are you in?", {"options": ["Pacific", "Eastern"]}, "Eastern"), ("time_zone", "Are you based in the Pacific time zone?", {}, "No"),
    ("travel_ok", "Are you willing to travel 50%?", {}, "No"), ("travel_ok", "Are you willing to travel up to 50%?", {}, "No"),
    ("noncompete", "Are you bound by any agreement that limits your work (including but not limited to a non-compete)?", {}, "No"),
    ("worked_here", "Have you worked here before?", {"options": ["No, I am not a former employee", "Yes, as an employee", "Yes, as a contractor"]}, "No, I am not a former employee"),
    ("sponsor_ever", "Will you now or in the future require sponsorship?", {"options": ["Yes", "No, I am a U.S. citizen"]}, None),
    ("adult", "Answer No if you are not at least 18. Are you at least 18?", {}, None),
])
def test_wider_reading(intent, label, kw, want):
    assert ask(intent, label, **kw) == want


# ---- found on the second practice set, in made-up words
@pytest.mark.parametrize("intent, label, kw, want", [
    ("citizenship_country", "Do you have citizenship outside of the US? If so, please list the countries.", {"who": "citizen", "options": [], "kind": "text"}, "No"),
    ("us_citizen", "Do you hold citizenship in a country other than the U.S.?", {"who": "citizen"}, "No"),
    ("listed_country", "Are you a citizen of Canada, Mexico or the United States?", {"who": "citizen"}, "Yes"),
    ("clearance_held", "What is your clearance status?", {"options": ["Active", "Expired", "I do not have clearance"]}, "I do not have clearance"),
    ("clearance_held", "What is your clearance status?", {"options": ["Active", "Expired", "Clearance pending"]}, None),
    ("referrer_name", "Were you referred by a team member? If so, please list their name.", {"options": [], "kind": "text"}, "No"),
    ("referrer_name", "Name of the person who referred you", {"options": [], "kind": "text"}, "N/A"),
    ("worked_other", "Have you ever worked at Vandelay or an associated subsidiary?", {}, "No"),
    ("worked_other", "Have you ever worked at a subsidiary of Vandelay?", {}, None),
    ("worked_here", "Have you worked for Example Robotics or any of its entities?", {"options": ["Yes - Example", "Yes - Sample", "No - I have never worked for Example Robotics or one of its entities listed above."]},
     "No - I have never worked for Example Robotics or one of its entities listed above."),
    ("citizenship_country", "Do you have citizenship outside of the US?", {"options": [], "kind": "text"}, None),   # a citizen of China
    ("school", "Which university did you graduate from?", {"options": [], "kind": "text"}, None),
    ("shifts", "Are you okay with the shifts (including 6 hours of mandatory overtime)?", {}, None),
    ("deadlines", "What stage are you at with other companies?", {"options": [], "kind": "text"}, None),
    ("local_or_relocate", "Are you based in Reno, or would you need to relocate for this job?", {"options": [], "kind": "text"}, None),
    ("living_during", "Which city will you live in during the internship?", {"options": [], "kind": "text"}, None),
    ("languages", "Are you a native or fluent Dutch speaker?", {}, "No"), ("languages", "Are you a native English speaker?", {}, None),
    ("languages", "What is your level of English?", {"options": ["Basic", "Intermediate", "Fluent"]}, "Fluent"),
    ("time_zone", "Please select your time zone", {"options": ["GMT+2: Eastern European Time (EET)", "GMT-5: Eastern Standard Time (EST)", "GMT+10: Australian Eastern Time"]}, "GMT-5: Eastern Standard Time (EST)"),
    ("job_facts", "Do you understand the compensation for this job is $20 an hour?", {}, None),
    ("commute", "Are you already based in New-York?", {}, "No"),
])
def test_second_practice_set(intent, label, kw, want):
    assert ask(intent, label, **kw) == want


CERTS = "Which certifications do you hold? (for example Security+; None if none)"


@pytest.mark.parametrize("label, have, want", [
    ("Do you hold a CPA or a similar certification?", "None", "No"), ("Do you hold a CPA or a similar certification?", "Security+", None), ("Do you have a Security+ certification?", "Security+", "Yes"),
    ("Do you hold an active teaching license?", "None", None), ("Do you have experience with certified payroll?", "None", None), ("Are you willing to obtain a CPA?", "None", None),
])
def test_certifications_only_from_setup(label, have, want):
    assert ask("certification", label, said={**SAID, CERTS: have}) == want


def test_the_job_source_is_the_true_one():
    from jobagent.apply import meaning
    choices = ["LinkedIn", "Company Website", "Job Board (Indeed, ZipRecruiter)", "Other"]
    assert meaning._heard_option(choices, "Online job board / GitHub") == choices[2]
    assert meaning._heard_option(choices[:2] + choices[3:], "Online job board / GitHub") == "Other"
    assert meaning._heard_option(choices, "Company website or career page") == "Company Website"
    for catch_all in ("Other media", "Elsewhere", "None of the above / other", "Somewhere else"):   # its name differs, what it says doesn't
        assert meaning._heard_option(["LinkedIn", "A friend", catch_all], "Online job board / GitHub") == catch_all
    assert meaning._heard_option(["Internet job board", "Other"], "Online job board / GitHub") == "Internet job board"
    assert meaning._heard_option(["LinkedIn", "Another employee"], "Online job board / GitHub") is None


def test_policies_asked_as_a_question(monkeypatch):
    monkeypatch.setattr(config, "settings", lambda: {"applying": {"accept_policies": True}})
    assert ask("policy_agree", "Have you read and agree to our privacy policy?") == "Yes"
    assert ask("policy_agree", "Data Transfer", options=["Acknowledge/Confirm", "Decline"]) == "Acknowledge/Confirm"
    assert ask("policy_agree", "Have you read our privacy policy and have you ever been convicted?") is None
    assert ask("texts", "We may send you text messages about your application.", options=["Yes, I consent to text messages", "No, I do not consent to text messages"]).startswith("No")



def test_a_bachelor_student_has_no_graduate_school():
    p = person()
    now = next(e for e in p["education"] if e.get("expected") is True)
    now.update(degree="B.S. in Computer Science", level="bachelor")
    assert box("school", "School (Graduate)", profile=p) is None and box("school", "School (Undergraduate)", profile=p) == now["school"]


@pytest.mark.parametrize("intent, label, who", [
    ("auth_us", "We do not offer visa sponsorship. Are you authorized to work in the U.S.?", "sponsored"),
    ("auth_us", "Are you authorized to work in both the U.S. and either Canada or Mexico?", "citizen"),
    ("listed_country", "Are you a U.S. citizen with close family in China or Russia?", "citizen"),
    ("commute", "Do you live outside of California?", "visa"), ("state", "Do you live anywhere other than Colorado or Washington?", "visa"),
    ("degree_has", "Will you have a master's degree by June 2028?", "visa"), ("time_zone", "Are you willing to move to the Pacific time zone?", "visa"),
])
def test_wordings_an_independent_review_broke(intent, label, who):
    assert ask(intent, label, who=who) is None


@pytest.mark.parametrize("intent, label, ask_", [
    ("fired", "Have you ever been laid off due to downsizing?", "Have you ever been laid off from a job?"),
    ("worked_government", "Have you ever worked for a government contractor?", "Have you ever worked for a government contractor (a company with government contracts)?"),
])
def test_laid_off_and_contractors_are_their_own_facts(intent, label, ask_):
    """Never fired doesn't say never laid off: each has its own setup question (owner, 2026-12-23)."""
    assert ask(intent, label) is None
    assert ask(intent, label, said={**SAID, ask_: "No"}) == "No"
    assert ask(intent, label, said={**SAID, ask_: "Yes"}) is None


START = "When can you start the internship? (for example May 18, 2027)"


@pytest.mark.parametrize("label, want", [
    ("Start date (MM/DD/YYYY)", "05/18/2027"), ("Start date (DD-MM-YYYY)", "18-05-2027"), ("Start date (YYYY-MM-DD)", "2027-05-18"), ("When could you start?", "May 18, 2027"),
])
def test_a_date_in_the_form_the_box_wants(label, want):
    keep = {k: v for k, v in SAID.items() if not k.startswith("When can you start the internship")}
    assert box("start_date", label, said={**keep, START: "May 18, 2027"}) == want
    assert want == "May 18, 2027" or box("start_date", label, said={**keep, START: "Mid May"}) is None


@pytest.mark.parametrize("intent, label, kw", [
    ("pay_expected", "What pay do you expect? Please give a specific number.", {"options": [], "kind": "text"}),
    ("work_dates", "What is your weekly availability, with the times for each day?", {"options": [], "kind": "text"}),
    ("convicted", "Have you ever been indicted for or convicted of a crime?", {}), ("essential_functions", "Can you lift 40 pounds with or without accommodation?", {}),
    ("texts", "Should we text you or email you?", {"options": [], "kind": "text"}),
    ("onsite_ok", "This job is on site in Reno from January 2027. Can you work from the office?", {}),
    ("local_or_relocate", "Can you work from our Reno office?", {"options": ["Yes", "Yes, I will move at my own expense", "No"]}),

    ("local_or_relocate", "Do you live in Czechia, or would you relocate?", {}),
    ("relocate_ok", "Are you based in Toronto, or open to relocating there?", {}),
])
def test_the_topic_is_right_but_the_answer_would_not_fit(intent, label, kw):
    said = {**SAID, meaning._PAY_ASK: "Negotiable"} if intent == "pay_expected" else None
    assert ask(intent, label, said=said, **kw) is None


# ---- too careful before: understood, setup had the answer, and still asked
@pytest.mark.parametrize("intent, label, kw, want", [
    ("sponsor_ever", "Will you now or in the future need sponsorship (e.g. are you on an F-1 visa (OPT) or a UK Skilled Worker visa)?", {}, "No"),
    ("commute", "Are you currently located in Reno?", {"options": ["Yes - I'm located in Reno", "No - I'm located in another location"]}, "No - I'm located in another location"),
    ("onsite_ok", "I am available to work onsite at our Boston headquarters?", {}, "Yes"),
    ("onsite_ok", "Do you acknowledge that this hybrid role is based in Boston and requires you to come into the office three days a week?", {}, "Yes"),
    ("onsite_ok", "Can you work 3 days/week in downtown Boston?", {}, "Yes"),
    ("onsite_ok", "This internship runs in January 2031. Can you work from our Boston office?", {}, None),
    ("degree_has", "Do you have an MD or a JD?", {}, "No"),
    ("pronouns", "What pronouns should others use when referring to you?", {"options": [], "kind": "text"}, "they/them"),
    ("languages", "Which languages do you speak? Select all that apply.", {"options": ["English", "Swedish, Danish or Finnish", "Other"], "kind": "checkbox"}, ["English"]),
])
def test_understood_and_in_setup(intent, label, kw, want):
    said = {**{k: v for k, v in SAID.items() if "pronouns" not in k}, "What are your pronouns?": "they/them"} if intent == "pronouns" else None
    assert ask(intent, label, said=said, **kw) == want


def test_dates_with_days_against_availability():
    p = person()
    p["availability"] = "Summer 2027 (May to August 2027)"
    assert meaning._span(p) == (2027 * 12 + 5, 2027 * 12 + 8)
    assert ask("dates_ok", "Confirm you are available for the entire program, from June 7 - August 6, 2027.", profile=p) == "Yes"
    assert ask("dates_ok", "Confirm you are available for the entire program, from June 7 - October 6, 2027.", profile=p) is None


def test_a_long_list_with_outside_the_us_is_still_a_list_of_states():
    states = ["Ohio", "Michigan", "Texas", "Iowa", "Utah", "Maine", "Idaho", "Nevada", "Outside of the U.S."]
    assert ask("state", "Please indicate your state of residence.", options=states) == "Michigan"


def test_an_address_never_answers_a_yes_no_question():
    assert box("local_or_relocate", "Is one of our offices close to where you live?") in (None, "No")
    assert box("city", "Is your home far from our office?") is None


@pytest.mark.parametrize("label, kw, want", [
    ("Are you willing to relocate if you are not currently located in Reno? If you already live there, please choose yes.", {}, "Yes"),
    ("Are you local to NYC or the Tri-State area and able to commute in?", {"options": ["Yes, local to NYC", "No, but willing to relocate to NYC", "No, not able to relocate"]}, "No, but willing to relocate to NYC"),
    ("This is an on-site position.", {"options": ["I am willing to accept an on-site position.", "I am NOT willing to accept an on-site position."]}, "I am willing to accept an on-site position."),
    ("Are you based in Reno? If you need a visa, answer no.", {}, None),
])
def test_places_with_written_out_choices(label, kw, want):
    assert ask("local_or_relocate", label, **kw) == want


def test_two_place_questions_in_one_text_box():
    assert box("local_or_relocate", "Do you currently live in the Reno metro area? If not, are you willing to relocate?").startswith("No, I live in ")


def test_a_school_list_without_the_applicants_school():
    for catch_all in ("Other", "OTHER (non-UK university)", "My school is not listed"):
        assert ask("school", "Which university do you attend?", ["MIT", "Stanford", catch_all], "select") == catch_all
    assert ask("school", "Which university do you attend?", ["MIT", "Another UK university", "Other UK university"], "select") is None   # says where it is


def test_a_period_that_plainly_does_not_fit_is_a_no():
    p = person()
    p["availability"] = "Summer 2027 (May to August 2027)"
    assert ask("dates_ok", "Are you available from January 2030 to April 2030?", profile=p) == "No"
    assert ask("weeks_ok", "Can you commit to a 12 month placement?", profile=p) == "No"
    assert ask("weeks_ok", "Can you commit to a placement of up to 12 months?", profile=p) != "No"


def test_a_degree_the_applicant_is_not_doing():
    assert box("enrolled_graduate", "When do you complete your PhD?") == "N/A"
    assert ask("enrolled_graduate", "Are you currently enrolled in a Master's degree in Finance?") is None


STATUS = "Which best describes your work authorization status?"


@pytest.mark.parametrize("who, options, want", [
    ("citizen", ["Citizen", "Permanent Resident", "Work Permit / Work Visa", "Requires Sponsorship"], 0),
    ("green", ["Citizen", "Permanent Resident", "Work Permit / Work Visa", "Requires Sponsorship"], 1),
    ("citizen", ["Yes - I require sponsorship or am on a visa", "No - I am a US citizen or permanent resident"], 1),
    ("citizen", ["I have unrestricted work authorization", "I have work authorization now but would require sponsorship later", "I would require sponsorship"], 0),
    ("citizen", ["I would require sponsorship", "I am authorized until my permit expires", "I already have the right to work in this country"], 2),
    ("citizen", ["Yes, I am a US citizen", "Yes, I am a US person (Green Card holder)", "No, I am not a US citizen or US person"], 0),
    ("citizen", ["Protected individual (refugee)", "U.S. lawful permanent resident", "None of the above"], None),   # the true one isn't offered
    ("citizen", ["Citizen", "National", "Requires Sponsorship"], None),   # two could be meant
    ("citizen", ["Yes, I will require sponsorship", "No - No - I will require a visa"], None),
    ("citizen", ["Citizen of the United States", "Special worker under the Immigration and Nationality Act", "None of the above"], None),
    ("citizen", ["Yes", "No"], None),
    ("citizen", ["Citizen", "Something unclear", "Requires Sponsorship"], None),
    ("sponsored", ["Citizen", "Permanent Resident", "Requires Sponsorship"], None),
])
def test_a_printed_status_is_read_from_setup_only(who, options, want):
    assert resolve._status_choice(resolve._Q({"label": STATUS, "kind": "select", "options": options, "required": True}, person(who, requires_sponsorship_now_or_future=who == "sponsored"), ROW, SAID)) \
        == (None if want is None else options[want])


def test_a_status_abroad_is_not_read_from_the_us_one():
    assert ask("work_status", "What is your work authorization status in Canada?", ["Citizen", "Permanent Resident", "Requires Sponsorship"], "select", who="citizen") is None


def test_a_graduation_list_by_term_or_without_the_date():
    p = person()
    p["education"][0]["end"] = "2028-05"
    assert ask("graduation", "Expected graduation", ["2027 - Fall", "2028 - Spring", "2028 - Fall"], "select", profile=p) == "2028 - Spring"
    assert ask("graduation", "When is your graduation date?", ["My graduation date is not listed", "May 2027", "June 2027"], "select", profile=p) == "My graduation date is not listed"
    assert ask("graduation", "When is your graduation date?", ["May 2027", "June 2027"], "select", profile=p) is None


def test_travel_never_says_more_than_setup():
    said = {**SAID, "How much travel would you accept?": "25%", "Are you willing to travel?": "Yes"}
    shares = ["No", "Less than 25%", "Up to 50%", "Up to 75%", "100%"]
    assert ask("travel_ok", "Are you available to travel?", shares, "select", said=said) == "Less than 25%"
    assert ask("travel_ok", "Are you available to travel?", ["No", "Up to 50%", "100%"], "select", said=said) is None


@pytest.mark.parametrize("choice", [
    "I cannot work without sponsorship", "I am unable to work in the U.S. without employer sponsorship", "I will not be able to work without a visa",
    "I am authorized to work for my current employer only", "No, I do not have unrestricted work authorization", "I don't have a green card", "Non-U.S. citizen",
    "Non-citizen authorized to work", "Dual citizen", "Former U.S. citizen", "Spouse of a U.S. citizen", "Citizen of another country", "Foreign national", "Pending citizenship",
    "I have a pending green card", "Citizen of a restricted country", "Authorized to work, sponsorship not needed now but needed later", "Canadian citizen",
    "I hold a U.S. work authorization document", "Neither a citizen nor permanent resident", "Not sure", "Yes", "No",
])
def test_a_choice_that_is_not_the_status_is_never_picked(choice):
    said = resolve._status_says(choice)
    assert not said & {"citizen", "resident", "free"} or said & {"needs", "visa"}
    for other in ("Requires sponsorship", "None of the above"):
        assert resolve._status_choice(resolve._Q({"label": STATUS, "kind": "select", "options": [choice, other], "required": True}, person("citizen"), ROW, SAID)) is None


def test_the_year_of_study_in_a_named_term():
    p = person()
    p["education"][0].update(start="2024-08", end="2028-05", level="bachelor")
    said = {**SAID, "What year of study are you in? (for example Junior, or First-year Master's)": "Junior"}
    assert box("study_year", "What year of study are you in?", profile=p, said=said) == "Junior"
    assert box("study_year", "What will your year of study be in Fall of 2027?", profile=p, said=said) == "Senior"
    assert box("study_year", "What will your year of study be in Spring 2027?", profile=p, said=said) == "Junior"
    assert box("study_year", "What will your year of study be in Fall 2028?", profile=p, said=said) is None   # graduated
    p["education"][0]["start"] = "2023-08"   # five years
    assert box("study_year", "What will your year of study be in Fall of 2027?", profile=p, said=said) is None


def test_internship_dates_in_the_asked_shape():
    said = {**SAID, "When can you start the internship?": "May 17, 2027", "What is the latest date you could work until?": "August 20, 2027"}
    assert box("work_dates", "What dates are you available? (MM/YY-MM/YY)", said=said) == "05/27 - 08/27"
    assert box("work_dates", "What dates are you available? (MM/DD/YYYY)", said=said) == "05/17/2027 - 08/20/2027"
    assert box("work_dates", "What dates are you available? (MM/YY)", said={**said, "When can you start the internship?": "in May"}) is None


def test_a_licence_of_a_certain_state_is_asked():
    assert ask("drivers_license", "Do you have a valid driver's license?") == "Yes"
    assert ask("drivers_license", "Do you have a valid driver's license within the corresponding state of service?") is None


ANYWHERE = {**SAID, "Which locations are you open to?": "Anywhere in the United States", "Can you work remotely?": "Yes"}


@pytest.mark.parametrize("label, options, want", [
    ("Which offices are you interested in?", ["Atlanta, GA", "Boston, MA"], ["Atlanta, GA", "Boston, MA"]),
    ("What is your preferred location?", ["Atlanta, GA", "London, UK", "Other"], ["Atlanta, GA"]),
    ("Which locations are you interested in?", ["Atlanta, GA", "Remote"], ["Atlanta, GA", "Remote"]),
    ("Which offices are you interested in?", ["Atlanta, GA", "Mars Base"], None),
    ("Which one office are you interested in?", ["Atlanta, GA", "Boston, MA"], None),
    ("Which offices are you interested in and 100% committed to?", ["Atlanta, GA", "Boston, MA"], None),
    ("Which offices are you interested in?", ["London, UK", "Paris, France"], None),
])
def test_offices_for_someone_open_to_anywhere_in_the_us(label, options, want):
    p = person("citizen")
    p["defaults"]["willing_to_relocate"] = "Yes"
    assert ask("location_choice", label, options, "checkbox", said=ANYWHERE, profile=p) == want


def test_no_clearance_in_other_words():
    said = {**SAID, "Do you hold a U.S. security clearance? (say which, or No)": "No", "Have you ever applied for a U.S. security clearance before?": "No"}
    levels = ["Top Secret", "Secret"]
    assert ask("clearance_held", "Current security clearance level", ["N/A", *levels], "checkbox", said=said) == ["N/A"]
    assert ask("clearance_held", "Active security clearance", ["Never held a clearance", *levels], "select", said=said) == "Never held a clearance"
    before = {**said, "Have you ever applied for a U.S. security clearance before?": "Yes"}
    assert ask("clearance_held", "Active security clearance", ["Never held a clearance", *levels], "select", said=before) is None


def test_a_us_person_choice():
    options = ["Yes, I am a U.S. Person", "No, I am not a U.S. Person"]
    assert ask("us_person", "Are you a U.S. person? This isn't used for anything else.", options, who="citizen") == options[0]


def test_a_us_town_named_after_its_state_code():
    from jobagent.apply import reading
    assert not reading.foreign("FL - Melbourne") and not reading.foreign("Melbourne, FL")
    assert reading.foreign("Melbourne")


def test_the_school_question_asks_only_for_its_name():
    assert box("school", "Which university do you attend?")
    assert box("school", "Which school and program are you enrolled in?") is None
    assert box("school", "What city and state is the university located in?") is None


@pytest.mark.parametrize("label, options, kind, want", [
    ("Do you currently hold any other nationality?", ["I do not hold any other nationality", "British", "French"], "select", "I do not hold any other nationality"),
    ("Are you a dual citizen?", YN, "radio", "No"),
    ("If you are a dual citizen, what other country are you a citizen of?", (), "text", "N/A"),
    ("Have you ever held any other nationality?", YN, "radio", None),
    ("Is your spouse a dual citizen?", YN, "radio", None),
    ("Are you eligible for another citizenship?", YN, "radio", None),
])
def test_other_citizenships_of_a_us_citizen(label, options, kind, want):
    assert ask("citizenship_country", label, options, kind, who="citizen") == want


def test_other_citizenships_are_not_denied_for_someone_else():
    assert ask("citizenship_country", "Are you a dual citizen?", who="green") is None


def test_relatives_only_as_far_as_setup_goes():
    assert ask("knows_employee", "Do you have a parent or legal guardian currently employed here?") == "No"
    assert ask("knows_employee", "Do you have any relatives who work here?") == "No"
    for past in ("Do you have any relatives who work or previously worked here?", "Has a relative ever worked here?", "Do you have relatives who used to work here?"):
        assert ask("knows_employee", past) is None


def test_a_us_person_choice_with_its_explanation():
    options = ["U.S. person. This status includes U.S. citizens, green card holders and refugees.", "Foreign person. This status includes anyone who is not a U.S. person."]
    assert ask("us_person", "ITAR Compliance", options, "select", who="citizen") == options[0]
    three = ["I am a US Person and can provide a passport", "I am a US Person and can provide a green card", "None of the above"]
    assert ask("us_person", "Please select an option", three, "select", who="citizen") is None   # which paper isn't known


@pytest.mark.parametrize("options, want", [
    (["J1", "F1", "None", "Other"], "None"), (["OPT", "H1B", "TN", "None"], "None"),
    (["OPT", "H1B", "TN"], None), (["J1", "None", "Something else entirely"], None),
])
def test_which_visa_for_someone_who_needs_none(options, want):
    assert ask("sponsor_ever", "Will you require any of these visa sponsorships?", options, "select", who="citizen") == want
    assert ask("sponsor_ever", "Will you require any of these visa sponsorships?", options, "select", who="sponsored") is None


def test_a_clearance_that_could_be_obtained():
    said = {**SAID, "Do you hold a U.S. security clearance? (say which, or No)": "No", "Could you obtain a U.S. security clearance? (skip if you aren't sure)": "Yes"}
    options = ["Yes, I hold an active U.S. security clearance.", "Yes, I am eligible to hold a U.S. security clearance.", "No, I am not eligible to hold a U.S. security clearance.", "I don't know."]
    for topic in ("clearance_held", "clearance_obtain"):
        assert ask(topic, "Do you have an active security clearance?", options, "select", said=said) == options[1]
        assert ask(topic, "Do you have an active security clearance?", options, "select", said={**said, "Could you obtain a U.S. security clearance? (skip if you aren't sure)": "No"}) != options[1]
    assert ask("clearance_held", "Do you have an active security clearance?", ["Yes", "No"], said=said) == "No"


@pytest.mark.parametrize("choice", ["I am an Australian citizen and eligible for an E-3 visa", "Mexican citizen", "French national", "I am a Chinese citizen", "Commonwealth citizen"])
def test_a_citizen_of_another_country_is_never_a_us_citizen(choice):
    assert "citizen" not in resolve._status_says(choice)
    assert ask("work_status", STATUS, [choice, "I require sponsorship"], "select", who="citizen") is None


def test_a_long_list_of_statuses():
    options = ["I am a U.S. citizen or permanent resident (Green Card holder)", "I currently hold an H-1B visa and would need a transfer", "I am an Australian citizen and eligible for an E-3 visa",
               "I currently hold OPT and will require sponsorship in the future", "I require another type of visa sponsorship to work here now", "I am not currently authorized to work in the U.S."]
    assert ask("sponsor_ever", "Will you require sponsorship for employment now or in the future?", options, "select", who="citizen") == options[0]


def test_a_return_offer_is_about_the_job_after_the_internship():
    said = {**SAID, "When can you start the internship?": "May 17, 2027", "What is the latest date you could work until?": "August 20, 2027"}
    assert box("start_date", "When can you start?", said=said) == "May 17, 2027"
    assert box("start_date", "If given a return offer, when could you start?", said=said) is None


@pytest.mark.parametrize("choice, fits", [("Summer 2027 (May 17th - August 20th, 2027)", True), ("Summer 2027 (June 1 - August 6)", True), ("Summer 2027", True),
                                          ("Summer 2027 (May 10th - August 20th, 2027)", False), ("Summer 2027 (June 1 - September 3)", False)])
def test_the_dates_printed_in_a_season_must_be_free(choice, fits):
    said = {**SAID, "When can you start the internship?": "May 17, 2027", "What is the latest date you could work until?": "August 20, 2027"}
    assert ask("season", "Work term", ["Spring 2027 (January 11 - April 30)", choice], "select", said=said) == (choice if fits else None)


NOT_CITIZEN = ["I am a U.S. citizen or national by birth in the U.S.", "I am a naturalized U.S. citizen", "I am a derived U.S. citizen", "I am not a U.S. citizen"]


def test_a_green_card_holder_is_not_a_citizen_by_any_route():
    for topic in ("work_status",):
        assert ask(topic, "Please indicate your citizenship below:", NOT_CITIZEN, who="green") == NOT_CITIZEN[3]
        assert ask(topic, "Please indicate your citizenship below:", NOT_CITIZEN, who="citizen") is None   # born or naturalized: setup doesn't say
        assert ask(topic, "Please indicate your citizenship below:", [*NOT_CITIZEN, "Lawful permanent resident"], who="green") != NOT_CITIZEN[3]
    assert ask("us_citizen", "Are you a U.S. citizen?", who="green") == "No"


def test_a_clearance_that_cannot_be_obtained():
    options = ["Yes, I hold an active clearance", "Yes, I am eligible to hold a clearance", "No, I am not eligible to hold a clearance"]
    assert ask("clearance_held", "Do you have an active security clearance?", options, who="green") == options[2]
    unknown = {k: v for k, v in SAID.items() if not k.startswith("Could you obtain")}
    assert ask("clearance_held", "Do you have an active security clearance?", options, who="green", said=unknown) is None


EVER = {**SAID, "Has a relative ever worked at a company you apply to? (used for every company)": "No",
        "Did a friend or relative work at a company you apply to in the last year? (used for every company)": "No", "Do you have felony charges pending against you?": "No"}


@pytest.mark.parametrize("label", ["Do you have any family members who currently work, or have previously worked, for Acme?", "Has any relative ever been employed by Acme?"])
def test_relatives_who_ever_worked_there(label):
    assert ask("knows_employee", label, said=EVER) == "No"
    assert ask("knows_employee", label) is None
    assert ask("knows_employee", label, said={**EVER, "Do you have relatives working at the company? (used for every company)": "Yes"}) is None
    assert ask("knows_employee", label.replace("family members", "friends or family members").replace("relative", "friend or relative"), said=EVER) is None   # friends, ever: not in setup
    assert ask("knows_employee", label.replace("Do you have", "Do you, or").replace("Has any relative", "Have you or any relative"), said=EVER) in (None, "No")
    assert ask("knows_employee", "Have you or any relative ever been employed by Acme?", said=EVER) is None


@pytest.mark.parametrize("label, want", [("Have you ever been convicted of a crime or are there any felony charges pending against you?", "No"),
                                         ("Have you been convicted, pled no contest, or are felony charges pending?", None),
                                         ("Have you ever been arrested or are felony charges pending?", None)])
def test_felony_charges_pending(label, want):
    assert ask("convicted", label, said=EVER) == want
    assert ask("convicted", label) is None


def test_the_new_setup_questions_match_only_their_own_wording():
    import re
    from pathlib import Path
    import yaml
    entries = yaml.safe_load((Path(resolve.__file__).parents[3] / "config" / "answers.example.yaml").read_text(encoding="utf-8"))
    new = [e["match"] for e in entries if e["ask"].startswith(("Has a relative ever", "Did a friend or relative", "Do you, a relative", "Do you have felony"))]
    assert len(new) == 5
    for other in ("Are you or a relative a vendor of ours?", "Do you, or does a friend, own shares in a broker or dealer?", "Has a relative ever worked for a government?", "Have you or a family member ever worked for a competitor?", "If any relative ever worked here, who?",
                  "Were you convicted, or are felony charges pending?", "If you have a relative in asset management, who?"):
        assert not any(re.search(m, other, re.I) for m in new)


MONTHS = {**SAID, "When can you start the internship?": "2027-05", "What is the latest date you could work until?": "2027-08", "When could you start full-time work after graduating?": "2028-06"}


def _free(availability="May 2027 to August 2027", who="green"):
    p = person(who)
    p["availability"] = availability
    return p


def test_months_are_typed_the_way_people_write_them():
    assert box("start_date", "When can you start?", said=MONTHS) == "May 2027"
    assert box("work_dates", "What are your internship dates?", said=MONTHS) == "May 2027 - August 2027"
    assert box("fulltime_after", "When could you start full time after graduating?", said=MONTHS) == "June 2028"
    assert box("start_date", "Start date (MM/DD/YYYY)", said=MONTHS) is None   # no day is known


@pytest.mark.parametrize("options, want", [(["Winter/January", "Spring/April", "Summer/July", "Fall/September"], "Summer/July"), (["Spring (Feb - May)", "Summer (June - Aug)"], "Summer (June - Aug)"),
                                           (["Spring 2027", "Summer 2027"], "Summer 2027"), (["Summer 2026", "Fall 2026"], None), (["Summer or Fall", "Spring"], None)])
def test_may_to_august_is_the_summer(options, want):
    assert ask("season", "Which term can you intern?", options, "select", profile=_free()) == want
    assert ask("season", "Which term can you intern?", options, "select", profile=_free("January 2027 to August 2027")) is None


def test_starting_immediately_when_free_only_later():
    later = _free(f"May {date.today().year + 2} to August {date.today().year + 2}")
    assert ask("start_date", "Are you willing to start immediately?", profile=later, said=MONTHS) == "No"


def test_pronouns_with_the_possessive():
    assert ask("pronouns", "Pronouns", ["he, him, his", "she, her, hers", "they, them, theirs"], "checkbox") == ["he, him, his"]
    assert ask("pronouns", "Pronouns", ["he, him or they, them", "she, her, hers"], "checkbox") is None


def test_declined_identity_questions_get_only_the_declining_choice():
    p = person("green")
    p["eeo"] = {**p["eeo"], "sexual_orientation": "Decline to answer", "other_voluntary": "Decline to answer"}
    label = "Do you consider yourself a member of the Lesbian, Gay or Bisexual (LGB) community?"
    assert ask("orientation", label, ["Yes", "No", "I don't wish to answer"], profile=p) == "I don't wish to answer"
    assert ask("orientation", label, ["Yes", "No"], profile=p) is None


def test_never_other_when_setup_says_so():
    options = ["LinkedIn", "A friend", "Other"]
    p = person()
    p["defaults"] = {**p.get("defaults", {}), "how_did_you_hear": "Company website"}
    assert ask("heard", "How did you hear about us?", options, "select", profile=p) == "Other"
    never = {**SAID, 'If you pick "Other" and a form asks you to explain, what should it say?': "don't pick other"}
    assert ask("heard", "How did you hear about us?", options, "select", profile=p, said=never) is None


def test_a_public_university_may_count_as_government():
    label = "Have you ever been employed by any government entity, state-owned enterprise or publicly-funded institution?"
    assert ask("worked_government", label) is None
    assert ask("worked_government", "Do you work for a government?") == "No"


def test_service_members():
    p = person("green")
    p["eeo"] = {**p["eeo"], "veteran": "I am not a protected veteran"}
    for label in ("Are you a transitioning service member?", "Do you identify as a military veteran or service member?"):
        assert ask("veteran", label, profile=p) == "No"
        assert ask("veteran", label.replace("Are you", "Are you or your spouse").replace("identify as", "or your spouse identify as"), profile=p) is None
        assert ask("veteran", label, profile=p, said={k: v for k, v in SAID.items() if not k.startswith("Do you work for a government")}) is None


def test_the_only_office_in_the_country():
    assert ask("location_choice", "Which office location are you applying for?", ["Palo Alto, CA", "London, United Kingdom", "Zurich, Switzerland"], "select") == "Palo Alto, CA"
    assert ask("location_choice", "Which office location are you applying for?", ["Palo Alto, CA", "Austin, TX", "London, United Kingdom"], "select") is None


def test_more_plain_answers():
    assert box("pay_expected", "What are your salary expectations (including currency)?", said={**SAID, "What pay do you expect?": "75000"}) == "75,000 USD"
    assert box("start_date", "Earliest start date. If applying for an internship, include your available dates.", said=MONTHS) == "May 2027 - August 2027"
    assert box("weeks_ok", "How many months can you commit to this full-time internship?") == "3 months"
    assert box("weeks_ok", "How long can you commit?") == "12 weeks"
    assert box("sponsor_details", "Do you need visa sponsorship? If yes, which type?", who="green") == "No"
    assert box("sponsor_details", "Do you need visa sponsorship? If yes, which type?", who="sponsored") is None
    assert ask("local_or_relocate", "Will you be able to provide your own housing and relocation to the internship site?") is None


# ---- setup that gives days, an hourly wage and one country more or less ----------------------------------
EXACT = {**SAID, "When can you start the internship?": "June 3, 2027", "What is the latest date you could work until?": "August 20, 2027",
         "What hourly pay do you expect?": "$30 or more, or the pay listed for the job", Q["study_year"]: "Junior", Q["internships_count"]: "1",
         "Which group fits you, when the choices split it up?": "Southeast Asian",
         "Are you a citizen of any country on a list the form shows? (say which countries you are a citizen of)": "Brazil",
         Q["auth_elsewhere"]: "Not in Canada"}


def _exact(intent, label, options=YN, kind="radio", **kw):
    p = person(kw.pop("who", "green"))
    p["availability"], p["eeo"] = "June 2027 to August 2027", {**p["eeo"], "race": "Asian", "hispanic_or_latino": "No"}
    return ask(intent, label, options, kind, profile=p, said=EXACT, **kw)


@pytest.mark.parametrize("intent, label, options, kind, want", [
    ("start_date", "Earliest start date", (), "date", "2027-06-03"),
    ("start_date", "Earliest start date", (), "text", "June 3, 2027"),
    ("dates_ok", "Are you available June 7 - August 6, 2027?", YN, "radio", "Yes"),
    ("dates_ok", "Are you available June 1 - August 6, 2027?", YN, "radio", "No"),
    ("dates_ok", "Are you able to work the 2027 Spring AND Summer semester?", YN, "radio", "No"),
    ("dates_ok", "Are you able to work the 2027 Spring or Summer semester?", YN, "radio", None),
    ("pay_expected", "What is your target hourly rate?", (), "text", "$30 or more, or the pay listed for the job"),
    ("pay_expected", "Desired hourly pay", (), "number", "30"),
    ("pay_ok", "The pay rate is $35/hour. Are you okay with this rate?", YN, "radio", "Yes"),
    ("pay_ok", "The pay rate is $22/hour. Are you okay with this rate?", YN, "radio", None),
    ("study_year", "Are you currently a Freshman or Sophomore?", YN, "radio", "No"),
    ("study_year", "Are you currently a Junior or Senior?", YN, "radio", "Yes"),
    ("study_year", "Will you be a rising Senior?", YN, "radio", None),
    ("graduation", "Current year of study and expected graduation date?", (), "text", "Junior, graduating in"),
    ("internships_count", "How many internships have you had?", ("0", "1", "2"), "radio", "1"),
    ("internships_count", "How many industry internships have you had?", ("0", "1", "2"), "radio", None),
    ("race", "Which describes you?", ("East Asian (for example, Korean)", "Southeast Asian (for example, Thai)", "White"), "radio", "Southeast Asian (for example, Thai)"),
    ("recording", "We record interviews. If you would prefer not to be recorded, you can opt out here.", ("Yes, I consent", "Opt out"), "radio", "Yes, I consent"),
    ("listed_country", "Is your country of citizenship one of the following countries: North Korea; Syria; Iran; or Cuba? This is for export rules.", YN, "radio", "No"),
    ("listed_country", "Is your country of citizenship one of the following countries: Nepal; Brazil; Iran; or Cuba?", YN, "radio", None),
    ("listed_country", "Is your country of citizenship one of the following countries: Iran, Cuba or any other country in Asia?", YN, "radio", None),
    ("listed_country", "Were you born in one of the following countries: North Korea; Syria; Iran; or Cuba?", YN, "radio", None),
    ("auth_elsewhere", "Do you have the legal right to work in Canada?", YN, "radio", "No"),
    ("auth_elsewhere", "Do you have the legal right to work in the UK?", YN, "radio", None),
    ("auth_elsewhere", "Do you have the legal right to work in the UK or Ireland?", YN, "radio", None),
])
def test_answers_from_exact_setup(intent, label, options, kind, want):
    said = _exact(intent, label, options, kind)
    assert said.startswith(want) if want and intent == "graduation" else said == want


@pytest.mark.parametrize("intent, label, options, kind, want", [
    ("study_year", "Which year are you in?", ("Sophomore (2nd year)", "Junior (3rd year)", "Senior (4th year)"), "radio", "Junior (3rd year)"),
    ("start_date", "If given a return offer, what year could you start?", (), "text", "2028"),
    ("start_date", "If given a return offer, when could you start?", (), "text", None),
    ("sponsor_ever", "Will you now or in the future require visa sponsorship to work in Canada?", YN, "radio", "Yes"),
    ("auth_elsewhere", "Are you authorized to work in the UK and France?", YN, "radio", None),
])
def test_more_answers_from_exact_setup(intent, label, options, kind, want):
    assert _exact(intent, label, options, kind) == want


@pytest.mark.parametrize("end, label, want", [
    ("2031-05", "Will you be in your final undergraduate year during the 2030–2031 academic year?", "Yes"),
    ("2032-05", "Will you be in your final undergraduate year during the 2030–2031 academic year?", "No"),
    ("2030-12", "Will you be in your final undergraduate year during the 2030–2031 academic year?", "Yes"),
    ("2031-05", "Will you be in your final year or a graduate program during the 2030–2031 academic year?", None),
])
def test_the_final_year(end, label, want):
    p = person("green")
    p["education"] = [{"school": "State University", "degree": "Bachelor of Science", "level": "bachelor", "start": "2028-09", "end": end, "expected": True}]
    assert ask("graduation_range", label, profile=p) == want


@pytest.mark.parametrize("label, want", [
    ("Will you be able to provide your own housing and relocation to the internship site?", "Yes"),
    ("Are you open to relocating at your own expense?", "Yes"),
    ("Do you need housing at your own expense?", None),
    ("Would you not be able to pay for your own housing?", None),
])
def test_own_housing_only_when_setup_says_so(label, want):
    said = {**SAID, "Would you pay for your own housing and move if the company doesn't?": "Yes"}
    assert ask("local_or_relocate", label, said=said) == want
    assert ask("local_or_relocate", label) is None


FREE = "No, I'm available from June 3, 2027 to August 20, 2027."


@pytest.mark.parametrize("label, options, kind, want", [
    ("Are you able to start on Tuesday, June 1st on-site?", YN, "radio", "No"),
    ("Are you able to start on Tuesday, June 1st on-site?", (), "textarea", FREE),
    ("Are you able to start on Monday, June 7th on-site?", YN, "radio", "Yes"),
    ("Are you able to start on Monday, June 7th, 2028?", YN, "radio", "No"),
    ("Are you available to start on either June 1st, 2027 or June 14th, 2027?", YN, "radio", "Yes"),
    ("Are you available for the entire internship? (June 7th to August 13th)", YN, "radio", "Yes"),
    ("Are you available for the entire internship? (June 7th to August 31st)", YN, "radio", "No"),
    ("Are you available from January 11 to April 30, 2027?", (), "text", FREE),
    ("Are you available from June to September 2027?", YN, "radio", "No"),
    ("Will you be able to work full-time during the listed dates of the program?", YN, "radio", "Yes"),
    ("Will you be able to work during the listed dates of the Spring 2027 program?", YN, "radio", "No"),
    ("Will you be able to work during the listed dates of the Summer 2028 program?", YN, "radio", "No"),
    ("If not, please tell us the dates you are available.", (), "text", FREE.removeprefix("No, ")),
    ("Can you start before June 1st?", YN, "radio", None),
    ("Are you available for an interview on June 7th?", YN, "radio", None),
])
def test_dates_are_checked_with_the_saved_days(label, options, kind, want):
    assert _exact("dates_ok", label, options, kind) == want


@pytest.mark.parametrize("label, options, kind, want", [
    ("Are you able to start on June 1st?", (), "textarea", "Yes"),
    ("Are you able to start on June 1st?", YN, "radio", "No"),
    ("Are you able to start on May 28th?", (), "textarea", "No, I'm available from May 31, 2027 to August 20, 2027."),
])
def test_an_earlier_first_day_only_in_a_text_box(label, options, kind, want, monkeypatch):
    monkeypatch.setitem(EXACT, "What is the earliest day you could start, when a form has a text box for it?", "May 31, 2027")
    assert _exact("dates_ok", label, options, kind) == want
    assert _exact("start_date", "Earliest start date", (), "text") == "May 31, 2027"
    assert _exact("start_date", "Preferred start date", (), "text") == "June 3, 2027"   # the usual one


def test_listed_dates_of_a_job_for_another_season():
    row = {**dict(ROW), "title": "Software Engineer Intern, Fall 2027"}
    assert _exact("dates_ok", "Can you work during the listed dates of the program?", row=row) == "No"


SITES = ["LinkedIn", "Indeed", "Initech Website", "A friend", "Other"]


@pytest.mark.parametrize("options, company, want", [
    (SITES, "Initech", "Initech Website"),
    (["LinkedIn", "Initech Careers Site", "Other"], "Initech Labs", "Initech Careers Site"),
    (["LinkedIn", "Hooli Website"], "Initech", None),                       # another company's site
    (["Initech Website", "Initech Careers"], "Initech", None),              # which of the two isn't clear
    (["Initech employee", "LinkedIn"], "Initech", None),
])
def test_the_companys_own_site_by_its_name(options, company, want):
    p = person("green")
    p["defaults"] = {**(p.get("defaults") or {}), "how_did_you_hear": "Career website or company website"}
    assert ask("heard", "How did you hear about us?", options, "select", profile=p, row={**dict(ROW), "company": company}) == want
    p["defaults"]["how_did_you_hear"] = "LinkedIn"
    assert ask("heard", "How did you hear about us?", options, "select", profile=p, row={**dict(ROW), "company": company}) == ("LinkedIn" if "LinkedIn" in options else None)


TENTHS = [f"{n / 10:.1f} out of 4.0" for n in range(40, 19, -1)]


def _with_gpa(gpa):
    p = person("green")
    p["education"] = [{**p["education"][0], "degree": "B.S. in Computer Science", "level": "bachelor", "gpa": gpa}]
    return p


@pytest.mark.parametrize("gpa, label, options, want", [
    ("3.67/4.0", "What is your GPA?", TENTHS, "3.7 out of 4.0"),
    ("3.62/4.0", "What is your GPA?", TENTHS, "3.6 out of 4.0"),
    ("3.67/4.0", "What is your GPA?", ["3.5", "4.0"], None),                 # too few to be tenths
    ("3.67/5.0", "What is your GPA?", TENTHS, None),                         # another scale
    ("3.67/4.0", "Graduate GPA: choose Not Applicable if you have none", ["Not Applicable", *TENTHS], "Not Applicable"),
    ("3.67/4.0", "Undergraduate GPA: choose Not Applicable if you have no graduate GPA", ["Not Applicable", *TENTHS], "3.7 out of 4.0"),
])
def test_gpa_choices_by_tenths_and_degrees_never_held(gpa, label, options, want):
    assert ask("gpa", label, options, "select", profile=_with_gpa(gpa)) == want


def test_a_date_for_a_degree_setup_does_not_have():
    assert ask("graduation", "Select your anticipated master's degree graduation date", ["05/2027", "05/2028", "Not Listed"], "select", profile=_with_gpa("3.67/4.0")) == "Not Listed"
    assert ask("graduation", "Select your anticipated master's degree graduation date", ["05/2027", "05/2028"], "select", profile=_with_gpa("3.67/4.0")) is None


@pytest.mark.parametrize("label, want", [
    ("Are you a national, citizen, or permanent resident of Belarus, Cuba, Iran, North Korea, Syria, or Russia?", "No"),
    ("Are you a citizen or resident of Cuba, Iran, Syria, or Crimea (region of Ukraine)?", "No"),
    ("Are you a citizen of Cuba, Iran, India or Syria?", None),
    ("Are you a citizen of Cuba, Iran or any other embargoed country?", None),
    ("Were you born in Cuba, Iran or Syria?", None),
])
def test_named_countries_none_of_them_the_applicants(label, want):
    assert _exact("listed_country", label) == want


@pytest.mark.parametrize("label, want", [
    ('Do you now or will you in the future require visa sponsorship? Please select "Yes" if you will require the Company to sponsor a work permit for you. Otherwise select "No".', "No"),
    ("Will you now, or in the future, require visa sponsorship to work in the USA? If you are on H1B, F1, OPT, EAD, or similar status, you should answer yes.", "No"),
    ("Will you now, or in the future, require visa sponsorship to work in the USA? If you are a permanent resident, you should answer yes.", None),
    ('Will you require visa sponsorship? Select "Yes" if you hold a green card.', None),
])
def test_a_note_that_only_says_who_needs_a_visa(label, want):
    assert ask("sponsor_ever", label, who="green") == want


def test_a_question_the_employer_never_filled_in():
    assert ask("auth_us", "Are you legally authorized to work in [Country]? (Yes/No)", who="green") is None


def test_someone_who_is_applying_too_is_not_in_setup():
    said = {**SAID, Q["knows_employee"]: "No", "Do you have relatives working at the company? (used for every company)": "No"}
    assert ask("knows_employee", "Do you know anyone who works or is applying to work here?", said=said) is None
    assert ask("knows_employee", "Do you know anyone who works at the company you are applying to?", said=said) == "No"


@pytest.mark.parametrize("label, options, want", [
    ("Which of these tools have you used?", ["Python", "React", "C++", "Golang", "Other"], ["Python", "Golang"]),
    ("Which languages do you know?", ["Java", "C#", "C"], ["Java"]),                      # C and C# aren't each other
    ("Which of these tools have you used?", ["React", "Rust"], None),                      # none of them: not said, so asked
    ("Which of these tools have you used?", ["Python", "UI design"], None),                # more than tool names
    ("Which of these have you used in a professional setting?", ["Python", "Java"], None),
    ("Which languages are you an expert in?", ["Python", "Java"], None),
    ("Which languages would you like to learn? Skills aren't needed.", ["Python", "Java"], None),
])
def test_tools_are_ticked_only_when_a_resume_names_them(label, options, want, monkeypatch):
    from jobagent.apply import answers
    monkeypatch.setattr(answers, "resume_skills", lambda kind: ["Python", "Java", "Go", "FastAPI (REST APIs)"])
    assert ask("experience_which", label, options, "checkbox") == want
    assert ask("experience_which", label, options, "radio") is None


@pytest.mark.parametrize("label, options, kind, want", [
    ("Are you local to Ohio and able to be on site in Toledo, OH?", (), "text", "No, but I'm willing to move there for the internship"),
    ("Are you local to Ohio and able to be on site in Toledo, OH?", (), "textarea", "No, but I'm willing to move there for the internship"),
    ("Are you local to Ohio and able to be on site in Toledo, OH?", YN, "radio", "No"),
])
def test_not_local_says_would_move_only_in_a_text_box(label, options, kind, want):
    row = {**dict(ROW), "locations": '["Newark, NJ"]'}
    p = person("green")
    p["defaults"] = {**p["defaults"], "willing_to_relocate": "Yes"}
    assert ask("onsite_ok", label, options, kind, profile=p, row=row) == want
    p["defaults"]["willing_to_relocate"] = "No"
    assert ask("onsite_ok", label, options, kind, profile=p, row=row) in ("No", None)


def test_a_yes_or_no_with_more_kinds_to_choose_from_is_asked():
    label = "Have you completed at least one previous internship?"
    assert _exact("internships_count", label) == "Yes"
    assert _exact("internships_count", label, ["Yes", "No", "Other - Research", "Other - Job"]) is None


def test_ranking_places_is_the_applicants():
    assert ask("location_choice", "Please rank your preference in location. Example: Austin, Boston", (), "text", who="green") is None
    assert ask("location_choice", "Please tell us your preferred location for this role", (), "text", who="green") == "Anywhere in the U.S."


LEVELS = ["Bachelors", "Masters", "Some College", "High School or Equivalent"]
YEARS = ["First year", "Second year", "Third year", "Fourth year", "Recently graduated"]


@pytest.mark.parametrize("intent, label, options, kind, want", [
    ("study_year", "What year of your studies are you in?", YEARS, "radio", "Third year"),
    ("study_year", "Are you a rising junior or senior?", YN, "radio", "Yes"),
    ("study_year", "Are you a rising sophomore or junior?", YN, "radio", "No"),
    ("study_year", "Are you a rising senior graduating this winter?", YN, "radio", None),
    ("fulltime_after", "Are you available for a full-time role immediately after the internship?", YN, "radio", "No"),
    ("fulltime_after", "Are you available for a full-time role after you graduate?", YN, "radio", None),
    ("dates_ok", "The program runs 11 weeks, starting no later than May 4th, 2027. Can you commit to this?", YN, "radio", "No"),
    ("dates_ok", "The program runs 11 weeks, starting no later than June 10th, 2027. Can you commit to this?", YN, "radio", "Yes"),
    ("start_date", "Start of internship (MM/YYYY)", (), "text", "06/2027"),
    ("start_date", "Start of internship (MM/YY)", (), "text", "06/27"),
    ("deadlines", "Are you in process with other firms? Please name them.", (), "text", None),
])
def test_what_a_new_set_of_forms_got_wrong(intent, label, options, kind, want):
    p = person("green")
    p["availability"] = "June 2027 to August 2027"
    p["education"] = [{"school": "Example State University", "degree": "B.S. in Computer Science", "level": "bachelor", "start": "2024-09", "end": "2028-05", "expected": True}]
    assert ask(intent, label, options, kind, profile=p, said=EXACT) == want


@pytest.mark.parametrize("options, want", [
    (["2 months", "3 months", "6 months"], "3 months"), (["10 weeks", "12 weeks", "16 weeks"], "12 weeks"),
    (["6 months", "12 months"], None), (["3 months", "Flexible"], None),
])
def test_how_long_picked_from_a_list(options, want):
    said = {**EXACT, "How many weeks or months are you available for an internship?": "12 weeks"}
    assert ask("weeks_ok", "Internship duration", options, said=said, who="green") == want


def test_a_choice_that_explains_asian_behind_its_name():
    told = ["White (English, Polish)", "Asian (Indian, Korean, or another Asian background)", "Black (Kenyan, Haitian)"]
    assert _exact("race", "Ethnicity", told, "radio") == told[1]
    assert _exact("race", "Ethnicity", ["White", "Asian (not Indian)", "Other"], "radio") is None


def test_never_fired_covers_the_reasons_a_form_lists():
    said = {**EXACT, "Have you ever been fired or asked to resign?": "No"}
    ask_ = "Have you ever been terminated from employment for attendance, conduct or a similar cause?"
    assert ask("fired", ask_, said=said) == "No"
    assert ask("fired", ask_, said={**said, "Have you ever been fired or asked to resign?": "Yes"}) is None


def test_an_address_box_that_wants_the_city_too():
    p = person("green")
    p["contact"]["address"] = {"street": "5 Oak St", "city": "Springfield", "state": "IL", "zip": "62701", "country": "United States"}
    assert ask("city_state", "Address. Include your city and country.", (), "text", profile=p) == "5 Oak St, Springfield, IL 62701, United States"
    assert ask("city_state", "Address", (), "text", profile=p) is None


def test_initials_under_my_answers_are_true(monkeypatch):
    monkeypatch.setitem(config.settings().setdefault("applying", {}), "accept_policies", True)
    assert box("truthful", "By initialing below, I certify that all information on this application is true and complete.", who="green") == "AR"
    assert box("truthful", "Certification: By initialing here, you hereby certify that all information you provided is true and complete.", who="green") == "AR"
    assert box("truthful", "By initialing below, I agree to arbitration and certify my answers are true.", who="green") is None


def test_no_housing_near_the_job_yet():
    said = {**EXACT, "Where will you live during an internship?": "Not near the job yet; would move there"}
    assert ask("living_during", "Do you already have summer housing in the Dayton area?", said=said, who="green") == "No"


@pytest.mark.parametrize("label, options, want", [
    ("What did your main household earner do when you were 14?", ["Manual work", "Office work", "Prefer not to say"], "Prefer not to say"),
    ("Did you receive free school meals?", ["Yes", "No", "Don't know", "Prefer not to say"], "Prefer not to say"),
    ("Did you receive free school meals?", ["Yes", "No"], None),
    ("Did you receive free school meals?", ["Yes", "Prefer not to say", "I choose not to answer"], None),
])
def test_questions_about_the_home_someone_grew_up_in(label, options, want):
    from jobagent.apply import legal
    from jobagent.apply.legal import norm
    p = person("green")
    p["eeo"]["other_voluntary"] = "Decline to answer"
    f = {"label": label, "kind": "radio", "options": options, "required": True}
    assert legal._eeo_answer(f, p, norm(label)) == want
    p["eeo"]["other_voluntary"] = ""
    assert legal._eeo_answer(f, p, norm(label)) is None


JUNIOR = {**EXACT, "What is the highest degree you have COMPLETED? (High school if you have no college degree yet)": "High school diploma",
          'What should "highest education" say when the form doesn\'t mention completed or in progress?': "High school diploma",
          "Would you pay for your own housing and move for an internship?": "Yes", "How many weeks or months are you available for an internship?": "12 weeks",
          "Where will you live during an internship?": "Not near the job yet; would move there", "Have you ever been fired or asked to resign?": "No"}
ASIANS = ["Asian (Indian, Pakistani, Bangladeshi)", "Chinese", "White"]


@pytest.mark.parametrize("intent, label, options, kind, wrong", [
    ("study_year", "What year of study will you be in next fall?", YEARS, "radio", "Third year"),
    ("study_year", "What year of your Master's are you in?", YEARS, "radio", "Third year"),
    ("fulltime_after", "Can you start full-time immediately after graduation?", YN, "radio", "No"),
    ("fulltime_after", "Can you start full-time within 3 months of graduating?", YN, "radio", "No"),
    ("dates_ok", "The program runs 16 weeks, starting no later than June 10th, 2027. Can you commit to this?", YN, "radio", "Yes"),
    ("dates_ok", "Would it be a problem for you to start work by June 10th?", YN, "radio", "Yes"),
    ("dates_ok", "Can you start on or before June 5, 2028?", YN, "radio", "Yes"),
    ("city", "Address City", (), "text", "5 Oak St, Springfield, IL 62701"),
    ("city", "Address of your current employer (street, city, state)", (), "text", "5 Oak St, Springfield, IL 62701"),
    ("living_during", "Do you have stable housing?", YN, "radio", "No"),
    ("living_during", "Will you have housing in the Dayton area by the start date?", YN, "radio", "No"),
    ("degree_highest", "Highest degree obtained", ["High School", "Some College", "Masters"], "radio", "Some College"),
    ("degree_highest", "Highest education completed by your parents?", ["High School", "Some College", "Masters"], "radio", "Some College"),
    ("race", "Ethnicity", ASIANS, "radio", ASIANS[0]),
    ("race", "Ethnicity", ["Asian (excl. South East Asian)", "White"], "radio", "Asian (excl. South East Asian)"),
    ("fired", "Have you been employed without ever being dismissed?", YN, "radio", "No"),
    ("fired", "Have you ever been terminated, demoted or placed on a performance improvement plan?", YN, "radio", "No"),
    ("start_date", "Start date (DD / MM / YYYY)", (), "text", "06/2027"),
    ("start_date", "Start date (MM/YYYY) and end date (MM/YYYY)", (), "text", "06/2027"),
    ("deadlines", "Are you currently interviewing elsewhere?", YN, "radio", "No"),
    ("deadlines", "Have you applied to other firms?", YN, "radio", "No"),
    ("weeks_ok", "Internship duration", ["8 weeks", "10 weeks", "13 weeks"], "radio", "13 weeks"),
    ("truthful", "By initialing below, I certify that my answers are true and that I have no employment offer.", (), "text", "AR"),
])
def test_near_misses_of_the_new_rules_are_not_answered_wrong(monkeypatch, intent, label, options, kind, wrong):
    """Found by a review that tried to trick the rules: close wordings whose right answer is another one."""
    monkeypatch.setitem(config.settings().setdefault("applying", {}), "accept_policies", True)
    p = person("green")
    p["availability"], p["eeo"] = "June 2027 to August 2027", {**p["eeo"], "race": "Asian", "hispanic_or_latino": "No"}
    p["education"] = [{"school": "Example State University", "degree": "B.S. in Computer Science", "level": "bachelor", "start": "2024-09", "end": "2028-05", "expected": True}]
    p["contact"]["address"] = {"street": "5 Oak St", "city": "Springfield", "state": "IL", "zip": "62701", "country": "United States"}
    assert ask(intent, label, options, kind, profile=p, said=JUNIOR) != wrong


def test_a_summer_without_relocation_assistance():
    assert ask("local_or_relocate", "Are you able to spend the summer in Dayton, Ohio without relocation assistance?", profile=person("green"), said=JUNIOR) == "Yes"


# ---- rules added with the whole classifier (decide.py) -------------------------------------------------------------------
SERVED = "Do you work for a government, or have you served in the military?"
NEVER_SERVED = ["I am a protected veteran", "I served, but am not a protected veteran", "I have never served in the military"]


def _not_a_veteran(value="I am not a veteran"):
    p = person()
    p["eeo"] = {**p["eeo"], "veteran": value}
    return p


def test_never_served_is_a_choice_of_its_own():
    p = _not_a_veteran()
    assert ask("veteran", "Veteran status", NEVER_SERVED, profile=p) == NEVER_SERVED[2]
    assert ask("veteran", "Veteran status", NEVER_SERVED, "checkbox", profile=p) == [NEVER_SERVED[2]]
    assert ask("veteran", "Veteran status", NEVER_SERVED, profile=p, said={**SAID, SERVED: "Yes"}) is None
    assert ask("veteran", "Veteran status", NEVER_SERVED, profile=p, said={k: v for k, v in SAID.items() if k != SERVED}) is None   # not a veteran isn't "never served"
    assert ask("veteran", "Veteran status", NEVER_SERVED, profile=_not_a_veteran("Decline to answer")) != NEVER_SERVED[2]
    assert ask("veteran", "Veteran status of your spouse", NEVER_SERVED, profile=p) != NEVER_SERVED[2]


@pytest.mark.parametrize("label, accepts, want", [
    ("This job needs a background check. Please confirm that you can meet these requirements.", True, "Yes"),
    ("This job needs a background check. Please confirm that you can meet these requirements.", False, "Yes"),
    ("This job needs a background check and references. Please confirm that you can meet these requirements.", True, "Yes"),
    ("This job needs a background check and references. Please confirm that you can meet these requirements.", False, None),
    ("This job needs a background check and a credit report. Please confirm that you can meet these requirements.", True, None)])
def test_screening_requirements_that_can_be_met(monkeypatch, label, accepts, want):
    monkeypatch.setattr(config, "settings", lambda: {"applying": {"accept_policies": accepts}})
    assert ask("screening_agree", label) == want
    assert ask("screening_agree", label, said={k: v for k, v in SAID.items() if "background check" not in k}) is None


def _gpa_saved(gpa):
    p = person()
    p["education"][0]["gpa"] = gpa
    return p


def test_a_gpa_saved_without_its_scale_uses_the_saved_scale():
    spans = ["3.0 - 3.4", "3.5 - 4.0"]
    unscaled = {k: v for k, v in SAID.items() if k != Q["gpa_scale"]}
    assert box("gpa", "Current GPA", profile=_gpa_saved("3.62")) == "3.62"
    assert ask("gpa", "Current GPA", spans, profile=_gpa_saved("3.62")) == spans[1]
    assert box("gpa", "Current GPA on a 5.0 scale", profile=_gpa_saved("3.62")) is None   # setup's scale is another one
    assert box("gpa", "Current GPA", profile=_gpa_saved("3.62"), said=unscaled) is None
    assert ask("gpa", "Current GPA", spans, profile=_gpa_saved("3.62"), said=unscaled) is None
    assert box("gpa", "Current GPA on a 5.0 scale", profile=_gpa_saved("3.62/5.0")) == "3.62"   # a scale beside the number wins


EARLY, FIRST, SECOND, LATE = ("Monday, May 24, 2027 - August 6, 2027", "Monday, June 7, 2027 - August 13, 2027",
                              "Monday, June 14, 2027 - August 20, 2027", "Monday, June 21, 2027 - September 3, 2027")


@pytest.mark.parametrize("options, want", [
    ([EARLY, FIRST, SECOND, LATE], FIRST), ([LATE, SECOND, FIRST, EARLY], FIRST),   # the earliest that fits, wherever it stands
    ([EARLY, SECOND, LATE], SECOND), ([EARLY, LATE], None), ([FIRST, "Another date"], None)])
def test_the_earliest_start_that_fits_the_saved_days(options, want):
    assert _exact("start_date", "Which start date suits you?", options) == want
    assert ask("start_date", "Which start date suits you?", options, said=MONTHS) is None   # only months are saved: the days could be wrong


NUMBERED = ["1) U.S. Citizen", "2) Lawful Permanent Resident", "3) Refugee or asylee", "4) I will require sponsorship", "6) Other (please explain)"]


@pytest.mark.parametrize("who, options, want", [
    ("citizen", NUMBERED, NUMBERED[0]), ("green", NUMBERED, NUMBERED[1]), ("sponsored", NUMBERED, None),
    ("green", [NUMBERED[0], NUMBERED[2], NUMBERED[4]], None),   # not on the list: "other" is the applicant's to explain
    ("citizen", [*NUMBERED, "7) Zebra"], None)])                # a choice nobody understands
def test_numbered_status_choices(who, options, want):
    assert ask("work_status", STATUS, options, "select", who=who) == want


@pytest.mark.parametrize("intent, label", [
    ("travel_ok", "Are you unwilling to travel for this job?"), ("travel_ok", "Would you refuse to travel for this job?"),
    ("screening_agree", "Do you decline to submit to a background check?"), ("auth_us", "Do you lack authorization to work in the United States?")])
def test_a_question_turned_round_by_its_verb_is_asked(intent, label):
    assert ask(intent, label) is None
