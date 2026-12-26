"""Legal, identity and address questions: the program may only answer what is unmistakable (fictional applicants)."""
import copy

import pytest
import yaml

from conftest import PROFILE
from jobagent.apply import forms, legal

BASE = yaml.safe_load(PROFILE)
YN = ["Yes", "No"]


def person(sponsor=False, authorized=True, pr=False, citizenship="China", **eeo):
    p = copy.deepcopy(BASE)
    p["work_authorization"].update(requires_sponsorship_now_or_future=sponsor, authorized_to_work_in_us=authorized,
                                   us_citizen_or_permanent_resident=pr, citizenship=citizenship)
    p["eeo"].update(eeo)
    return p


NEEDS = person(sponsor=True)                                  # needs a visa, authorized now
CITIZEN = person(pr=True, citizenship=["United States"])      # needs nothing
OPEN = person(gender="Female", race="Asian", hispanic_or_latino="No", disability="No",
              veteran="I am not a protected veteran", sexual_orientation="Heterosexual")


def ask(label, profile=BASE, options=YN, kind="radio", company=""):
    return legal.answer({"id": "q", "kind": kind, "label": label, "options": options, "value": ""}, profile, company)


@pytest.mark.parametrize("label, expected", [
    ("Are you legally authorized to work in the United States?", "authorization"),
    ("Will you now or in the future require sponsorship?", "authorization"),
    ("What is your current visa status?", "authorization"),
    ("Country of citizenship", "authorization"),
    ("Are you a green card holder?", "authorization"),
    ("Are you on STEM OPT?", "authorization"),
    ("Do you hold an EAD?", "authorization"),
    ("Are you eligible to work in Canada?", "authorization"),
    ("Do you have the right to work?", "authorization"),
    ("Do you hold an active security clearance?", "clearance"),
    ("Are you subject to ITAR restrictions?", "export"),
    ("Are you a U.S. person?", "export"),
    ("Are you a citizen of Cuba, Iran, North Korea or Syria?", "export"),
    ("Are you restricted under EAR?", "export"),
    ("Have you ever been convicted of a felony?", "record"),
    ("Are you willing to undergo a background check?", "record"),
    ("Will you take a drug test?", "record"),
    ("Have you been debarred or excluded from federal programs?", "record"),
    ("Are you bound by a non-compete agreement?", "restriction"),
    ("Do you have any conflict of interest?", "restriction"),
    ("Do you have any contractual restrictions on your employment?", "restriction"),
    ("Have you previously worked here?", "history"),
    ("Have you ever been employed by Acme?", "history"),
    ("Are you related to a current employee?", "history"),
    ("Are you a government official?", "history"),
    ("Have you served in the military?", "history"),
    ("Gender", "identity"),
    ("What sex were you assigned at birth?", "identity"),
    ("Preferred pronouns", "identity"),
    ("Race/Ethnicity", "identity"),
    ("Veteran Status", "identity"),
    ("Do you have a disability?", "identity"),
    ("Are you at least 18 years of age?", "identity"),
    ("Date of birth", "identity"),
    ("I certify that the information is accurate", "consent"),
    ("I agree to the Privacy Policy", "consent"),
    ("Electronic signature", "consent"),
    ("May we send you text messages?", "consent"),
    ("Social Security Number", "secret"),
    ("Passport number", "secret"),
    ("Driver's license number", "secret"),
    ("Street address", "address"),
    ("City", "address"),
    ("State", "address"),
    ("Zip/Postal Code", "address"),
    ("Location (City)", "address"),
    ("Where do you currently live?", "address"),
    ("Which programming language do you like best?", None),
    ("Describe a race condition you have fixed", None),
    ("How do you engender trust in a team?", None),
    ("State your interest in this role", None),
    ("Describe a state-of-the-art model you used", None),
    ("Location you prefer to work", None),
    ("Are you willing to relocate to New York City?", None),
    ("Are you a current student?", None),
    ("Email address", None),
    ("Do you have a valid driver's license?", None),
    ("How would you address a production outage?", None),
    ("Have you worked with Kubernetes?", None),
    ("Tell us about your experience with React", None),
    ("GPA", None),
    ("First name", None),
    ("Did you opt in to the beta?", None),
])
def test_category(label, expected):
    assert legal.category(label) == expected


@pytest.mark.parametrize("options, expected", [
    (["US Citizen", "Green Card holder", "Other"], "authorization"),
    (["I will need a visa", "I will not"], "authorization"),
    (["White", "Asian", "Two or more"], "identity"),
    (["I am not a protected veteran", "Decline"], "identity"),
    (["Male", "Female"], "identity"),
    (["I consent", "I do not consent"], "consent"),
    (["Active", "None", "Top Secret"], "clearance"),
    (["Python", "Java"], None),
])
def test_category_from_options(options, expected):
    assert legal.category("Please select one", options) == expected


@pytest.mark.parametrize("label", [
    "I agree to arbitration", "Class action waiver", "Mutual Non-Disclosure Agreement", "Confidentiality Agreement",
    "Terms of Employment", "I authorize Acme to conduct a background check", "Consent to credit check",
    "Signature", "Type your full name as your e-signature"])
def test_hold(label):
    assert legal.HOLD(label)


@pytest.mark.parametrize("label", ["Are you authorized to work in the US?", "Gender", "City",
                                   "I agree to the privacy notice", "Have you ever had a background in design?"])
def test_not_held(label):
    assert not legal.HOLD(label)


@pytest.mark.parametrize("label", [
    "Will you now or in the future require sponsorship?",
    "Will you now or in the future require sponsorship for employment visa status (e.g., H-1B visa status)?",
    "Do you now, or will you in the future, require visa sponsorship to work in the United States?",
    "Do you now or in the future require sponsorship for employment?",
    'Will you now or in the future require "sponsorship for an immigration-related employment benefit?"',
    "Do you now or in the future require sponsorship for an immigration related benefit?",
    "Will you require sponsorship?*",
    "Will you require visa sponsorship now or in the future? (required)",
])
def test_sponsorship(label):
    assert ask(label, NEEDS) == "Yes"
    assert ask(label, CITIZEN) == "No"
    assert ask(label, NEEDS, ["No", "Yes"]) == "Yes"
    assert ask(label, CITIZEN, ["No", "Yes"]) == "No"


@pytest.mark.parametrize("label", ["Do you require sponsorship?", "Do you currently require visa sponsorship?",
                                   "Will you now require sponsorship?"])
def test_needing_it_later_does_not_say_it_is_needed_today(label):
    assert ask(label, NEEDS) is None
    assert ask(label, CITIZEN) == "No"


@pytest.mark.parametrize("label", [
    "Are you authorized to work in the US?",
    "Are you legally authorized to work in the United States?",
    "Are you currently legally authorized to work lawfully in the U.S.?",
    "Are you legally eligible to work in the United States (U.S.)?",
    "Are you authorized to work in the USA for this position?",
])
def test_authorized(label):
    assert ask(label, NEEDS) == "Yes"
    assert ask(label, person(authorized=False)) == "No"


@pytest.mark.parametrize("label", [
    "Are you authorized to work in the US without sponsorship?",
    "Are you authorized to work in the US and will you require sponsorship?",
    "Do you NOT require sponsorship?",
    "Have you ever received an immigration-related employment benefit?",
    "Will you now or in the future require sponsorship for an immigration-related employment benefit for a family member?",
    "Are you not authorized to work in the US?",
    "Are you authorized to work in Canada?",
    "Are you authorized to work in the country where this job is located?",
    "Are you authorized to work in the US? Will you need sponsorship?",
    "Will you require sponsorship to work in the U.S. after your OPT ends?",
    "Will you require sponsorship (e.g., OPT extension)?",
    "Are you authorized to work in the US on a permanent basis?",
    "Are you authorized to work indefinitely in the US?",
    "Are you authorized to work in the US, or are you on a visa?",
    "Are you authorized to work in any country other than the US?",
    "Are you authorized to work in the US unless sponsored?",
    "Have you ever required sponsorship?",
    "Can your employer sponsor you?",
    "Are you authorized to work in the US? Ünless sponsored",
    "Are you a U.S. citizen, permanent resident, asylee or refugee?",
    "Are you a U.S. person?",
    "Do you hold a security clearance?",
    "Have you been convicted of a crime?",
    "Are you bound by a non-compete?",
    "I certify that I am authorized to work in the US",
])
def test_unclear_wording_is_never_answered(label):
    for p in (NEEDS, CITIZEN):
        assert ask(label, p) is None


@pytest.mark.parametrize("options, needs, free", [
    (["Yes, I am authorized", "Yes, with sponsorship", "No"], None, "No"),
    (["Yes - I will require sponsorship", "No - I will not require sponsorship"],
     "Yes - I will require sponsorship", "No - I will not require sponsorship"),
    (["Yes", "No, but I will later"], "Yes", None),
    (["Yes, now", "No"], None, "No"),
    (["Yes, but only on a student visa", "No"], None, "No"),
    (["I require it", "I do not"], None, None),
    ([], None, None),
])
def test_sponsorship_options(options, needs, free):
    label = "Will you now or in the future require sponsorship?"
    assert ask(label, NEEDS, options) == needs
    assert ask(label, CITIZEN, options) == free


def test_extra_conditions_on_an_authorized_option():
    label = "Are you authorized to work in the US?"
    assert ask(label, NEEDS, ["Yes, I am authorized", "Yes, with sponsorship", "No"]) is None
    assert ask(label, CITIZEN, ["Yes - I am a U.S. citizen", "No"]) is None
    assert ask(label, CITIZEN, ["Yes, I am authorized", "No, I am not authorized"]) == "Yes, I am authorized"


@pytest.mark.parametrize("label", ["Are you a U.S. citizen or permanent resident?",
                                   "Are you a U.S. citizen or permanent resident / green card holder?",
                                   "Are you a US citizen or Green Card holder?"])
def test_citizen_or_resident(label):
    assert ask(label, CITIZEN) == "Yes"
    assert ask(label, NEEDS) == "No"
    assert ask(label, CITIZEN, ["Yes - I am a U.S. citizen", "No"]) is None


def test_citizen():
    label = "Are you a U.S. citizen?"
    assert ask(label, CITIZEN) == "Yes"
    assert ask(label, CITIZEN, ["Yes, I am a U.S. citizen", "No"]) == "Yes, I am a U.S. citizen"
    assert ask(label, NEEDS) == "No"
    assert ask(label, person(pr=True, citizenship="India")) == "No"
    assert ask(label, person(pr=True, citizenship="India, United States")) == "Yes"
    for unreadable in (person(pr=False, citizenship="United States"), person(citizenship=""),
                       person(citizenship="India and United States")):
        assert ask(label, unreadable) is None


@pytest.mark.parametrize("who", ["any employer", "any company"])
def test_a_visa_holder_is_not_authorized_for_any_employer(who):
    label = f"Are you authorized to work in the U.S. for {who}?"
    assert ask(label, NEEDS) is None
    assert ask(label, CITIZEN) == "Yes"
    assert ask(label.upper(), NEEDS) is None


def test_checkbox_group_answers_are_lists():
    assert ask("Are you authorized to work in the US?", kind="checkbox") == ["Yes"]
    assert ask("Race", OPEN, ["White", "Asian"], "checkbox") == ["Asian"]
    assert ask("Are you authorized to work in the US?", options=[], kind="checkbox") is None


def test_hold_reads_the_options():
    assert legal.HOLD("I agree", ["I accept the Mutual Arbitration Agreement"])
    assert not legal.HOLD("I agree", ["Yes", "No"])


def test_kinds():
    label = "Are you authorized to work in the US?"
    assert ask(label, options=[], kind="text") == "Yes"
    assert ask(label, options=[], kind="checkbox_single") is True
    assert ask(label, options=[], kind="combobox") is None
    assert ask(label, options=[], kind="file") is None


@pytest.mark.parametrize("label, options, open_answer, declined", [
    ("Gender", ["Male", "Female", "Decline To Self Identify"], "Female", "Male"),
    ("Gender", ["Female", "Male"], "Female", "Male"),
    ("Gender", ["Man", "Woman", "Non-binary", "Prefer not to say"], "Woman", "Man"),
    ("Gender identity", ["Man", "Woman", "Non-binary", "I don't wish to answer"], "Woman", "Man"),
    ("Gender identity", ["Cisgender man", "Woman", "Man"], None, None),
    ("Race", ["White", "Asian", "Decline To Self Identify"], "Asian", "Decline To Self Identify"),
    ("Race/Ethnicity", ["Hispanic or Latino", "White (Not Hispanic or Latino)", "Asian (Not Hispanic or Latino)"],
     "Asian (Not Hispanic or Latino)", None),
    ("Hispanic or Latino", ["Yes", "No", "Decline to answer"], "No", "Decline to answer"),
    ("Are you Hispanic/Latino?", ["Yes", "No"], "No", None),
    ("Veteran Status", ["I am not a protected veteran", "I am a protected veteran", "I don't wish to answer"],
     "I am not a protected veteran", "I am not a protected veteran"),
    ("Disability Status", ["Yes, I have a disability, or have had one in the past",
                           "No, I do not have a disability and have not had one in the past",
                           "I do not want to answer"],
     "No, I do not have a disability and have not had one in the past", "I do not want to answer"),
    ("Do you have a disability?", ["Yes", "No"], "No", None),
    ("Sexual orientation", ["Heterosexual", "Gay", "Prefer not to say"], "Heterosexual", "Prefer not to say"),
    ("Are you transgender?", ["Yes", "No", "Prefer not to say"], "Prefer not to say", "Prefer not to say"),
    ("Age", ["18-24", "Prefer not to say"], None, None),
    ("What are your pronouns?", ["he/him", "she/her", "Prefer not to say"], None, None),
])
def test_self_identification(label, options, open_answer, declined):
    # BASE: male, a non-veteran, and declines the rest
    assert ask(label, OPEN, options, "select") == open_answer
    assert ask(label, BASE, options, "select") == declined


def test_please_identify_your_race():
    """Greenhouse shows this one only after "Are you Hispanic/Latino?" is answered."""
    options = ["American Indian or Alaskan Native", "Asian", "White", "Two or More Races", "Decline To Self Identify"]
    assert ask("Please identify your race", OPEN, options, "combobox") == "Asian"
    assert ask("Please identify your race", BASE, options, "combobox") == "Decline To Self Identify"
    for other in ("Please identify your spouse's race", "Please identify your race and explain", "Do not identify your race"):
        assert ask(other, OPEN, options, "combobox") is None


def test_hispanic_applicant_and_race_lists():
    p = person(race="White", hispanic_or_latino="Yes")
    marked = ["Hispanic or Latino", "White (Not Hispanic or Latino)", "Asian (Not Hispanic or Latino)"]
    assert ask("Race/Ethnicity", p, marked) == "Hispanic or Latino"
    assert ask("Race", p, ["Hispanic or Latino", "White", "Asian"]) is None
    declines = person(race="Decline to answer", hispanic_or_latino="Yes")
    assert ask("Race", declines, marked + ["Decline to answer"]) is None


def test_veteran_protected_is_never_crossed():
    opts = ["I identify as one or more of the classifications of a protected veteran", "I am not a protected veteran"]
    assert ask("Veteran Status", person(veteran="I am a protected veteran"), opts) == opts[0]
    assert ask("Veteran Status", BASE, opts) == opts[1]
    assert ask("Veteran Status", OPEN, ["I am not a veteran", "I am a veteran"]) is None


@pytest.mark.parametrize("label, kind, expected", [
    ("Street address", "text", "123 Main St"),
    ("Address Line 1*", "text", "123 Main St"),
    ("Address", "text", "123 Main St"),
    ("Address", "textarea", None),
    ("Address Line 2", "text", ""),
    ("Apartment or suite", "text", ""),
    ("City", "text", "Ann Arbor"),
    ("State", "text", "Michigan"),
    ("Zip Code", "text", "48104"),
    ("Postal Code", "text", "48104"),
    ("County", "text", "Washtenaw"),
    ("Current location", "text", "Ann Arbor, Michigan"),
    ("Location (City)", "combobox", "Ann Arbor, Michigan"),
    ("Country", "text", None),
    ("Work location", "text", None),
    ("Email address", "text", None),
    ("City of your university", "text", None),
])
def test_address_text(label, kind, expected):
    assert ask(label, options=[], kind=kind) == expected


def test_address_choices():
    assert ask("State", options=["MA", "MI", "MN"], kind="select") == "MI"
    assert ask("State", options=["Michigan", "Ohio"], kind="select") == "Michigan"
    assert ask("State", options=["Michigan", "MI"], kind="select") is None
    assert ask("State", options=[], kind="select") is None
    assert ask("State", person() | {"contact": {"address": {"state": "MI"}}}, [], "text") == "Michigan"
    assert ask("Location (City)", options=["Ann Arbor, MI, United States", "Ann, MI"], kind="combobox") \
        == "Ann Arbor, MI, United States"


@pytest.mark.parametrize("label", ["Have you previously worked here?", "Have you ever worked for Acme Cloud?",
                                   "Have you ever been employed by this company?", "Have you worked for us before?"])
def test_worked_here(label):
    assert ask(label, company="Acme Cloud") == "No"


@pytest.mark.parametrize("label", ["Have you ever worked for Globex?",
                                   "Have you applied here before?", "Are you related to someone who works here?"])
def test_other_history_is_not_answered(label):
    assert ask(label, company="Acme Cloud") is None


# the saved answer also holds for the company's subsidiaries and affiliates
@pytest.mark.parametrize("label", [
    "Have you been employed at Acme Cloud or any of our other subsidiaries?",
    "Have you worked here or at a subsidiary?",
    "Have you ever worked for us or any of our affiliates?",
    "Have you ever been employed by Acme Cloud or any of its subsidiaries or affiliates?",
    "Were you previously employed by us and/or our subsidiaries?",
    "Have you worked here or at a subsidiary in the past?"])
def test_worked_here_or_at_a_subsidiary(label):
    assert ask(label, company="Acme Cloud") == "No"


@pytest.mark.parametrize("label", [
    "Have you worked for Globex or one of its subsidiaries?",
    "Have you worked here or at a subsidiary of Globex?",
    "Have you worked here or at Globex?",
    "Have you worked for us or one of our subsidiaries as a contractor?",
    "Have you worked for us, our subsidiaries or our vendors?",
    "Have you worked for us or any of our customers?",
    "Have you worked for us or one of our competitors?",
    "Has a relative worked for us or one of our subsidiaries?",
    "Have you applied to us or one of our subsidiaries?",
    "Have you interviewed with us or one of our affiliates?",
    "Have you not worked for us or one of our subsidiaries?"])
def test_more_than_the_company_and_its_group_is_not_answered(label):
    assert ask(label, company="Acme Cloud") is None


@pytest.mark.parametrize("label, option", [
    ("Have you worked here or at a subsidiary?", "Yes, at a subsidiary"),
    ("Have you worked for us and our subsidiaries?", "Yes, at a subsidiary"),
    ("Have you worked here or at a subsidiary?", "Yes, here"),
    ("Have you worked here or at a subsidiary or affiliate?", "Yes, at a subsidiary or affiliate")])
def test_an_option_that_picks_one_part_of_the_group_is_not_chosen(label, option):
    worked = person()
    worked["defaults"] = {"previously_worked_here": "Yes"}
    assert ask(label, worked, options=[option, "No"]) is None
    assert ask(label, worked) == "Yes"


def test_suggestion():
    answers = [("sponsor", "Yes"), ("future", "Yes"), ("clearance", "No")]
    assert legal.suggestion({"label": "Future SPONSORSHIP?"}, answers) == "Yes"
    assert legal.suggestion("clearance for sponsors", answers) == ""
    assert legal.suggestion("Convictions?", answers) == ""
    assert legal.suggestion("clearance", [("clearance", "FILL_IN")]) == ""


@pytest.mark.parametrize("text", ["U.S. Citizen?", "  H-1B (e.g.)  *", "Zoë + C++", ""])
def test_norm_matches_the_form_filler(text):
    assert legal.norm(text) == forms.norm(text)


@pytest.mark.parametrize("label", [
    "Are you authorized to work in the US without sponsorship?", "Are you not authorized to work in the US?",
    "Are you authorized to work in any country outside the US?", "Are you authorized to work in the US on OPT?"])
def test_unclear_words_stop_even_a_loose_pattern(monkeypatch, label):
    """The anchored patterns exclude these today; this keeps the second check if one is ever widened."""
    monkeypatch.setattr(legal, "_AUTHORIZED", legal.re.compile(r"are you .*authorized .*"))
    assert ask("Are you authorized to work in the moon?") == "Yes"   # the pattern really is loose now
    assert ask(label) is None


def test_setup_patterns_do_not_match_inside_other_words():
    """"year" ends in "ear" and "military" holds "itar": both got the export-control answer as a suggestion."""
    import yaml
    from pathlib import Path
    entries = yaml.safe_load((Path(__file__).parents[1] / "config/answers.example.yaml").read_text(encoding="utf-8"))
    export = next(e["match"] for e in entries if "export control" in e["match"])
    major = next(e["match"] for e in entries if "field of study|" in e["match"])
    said = [(export, "export"), (major, "major")]
    for label in ("In which month and year do you finish?", "Do you have military experience?", "Tell us personally why",
                  "What did the majority of your work involve?"):
        assert legal.suggestion(label, said) == "", label
    for label in ("Are you a U.S. person?", "Are you a US person under ITAR?", "EAR eligibility"):
        assert legal.suggestion(label, said) == "export", label
    assert legal.suggestion("What is your major?", said) == "major"


I_DO = ["I agree", "No, I do not agree"]


@pytest.mark.parametrize("label, kind, options, want", [
    ("Data Consent", "radio", I_DO, "I agree"), ("GDPR Acknowledgement", "radio", ["I Acknowledge/Accept this Statement"], 0),
    ("Arbitration Acknowledgment:", "radio", ["I Acknowledge/Accept this Statement"], 0),
    ("By checking this box, I consent to Acme collecting, storing, and processing my responses to the demographic data "
     "surveys above.", "checkbox_single", [], True),
    ("I have read the Privacy Policy", "checkbox", ["I have read and accept the privacy policy"], [0]),
    ("I agree to the confidentiality agreement (NDA)", "checkbox_single", [], True),
    ("Your personal data will be processed under the GDPR. You may request that processing be restricted.", "combobox",
     ["Acknowledge"], 0), ("Do you agree to our terms of use?", "radio", ["Yes", "No"], "Yes")])
def test_policies_are_agreed_to(label, kind, options, want):
    want = options[0] if want == 0 and want is not False else [options[0]] if want == [0] else want
    assert legal.policy_agreement({"label": label, "kind": kind, "options": options}) == want


@pytest.mark.parametrize("label, kind, options", [
    ("I certify that my answers are accurate and I accept the privacy policy", "checkbox_single", []),
    ("I agree to receive text messages. View our privacy policy", "radio", I_DO),
    ("I consent to my data being used for marketing", "checkbox_single", []),
    ("I consent to keeping my personal data for future opportunities", "checkbox_single", []),
    ("I consent to a background check and the use of my personal data", "checkbox_single", []),
    ("I agree to the arbitration agreement and a non-compete", "checkbox_single", []),
    ("I do not consent to the privacy policy", "checkbox_single", []), ("I want to opt out of data processing consent", "checkbox_single", []),
    ("Are you bound by a non-disclosure agreement?", "radio", ["Yes", "No"]),
    ("Do you have experience with GDPR?", "radio", ["Yes", "No"]), ("Is GDPR part of your studies?", "radio", ["Yes", "No"]), ("Do you agree to work weekends?", "radio", ["Yes", "No"]),
    ("I agree I am authorized to work and accept the privacy notice", "checkbox_single", []),
    ("Data Consent", "radio", ["I agree", "I agree and want job offers"]), ("Data Consent", "text", []),
    ("Data Consent", "radio", ["I do not agree"]), ("Signature: I accept the arbitration agreement", "text", [])])
def test_what_is_more_than_a_policy_is_not(label, kind, options):
    assert legal.policy_agreement({"label": label, "kind": kind, "options": options}) is None


TEXTS = ("Check Yes or No to indicate your agreement to receive text message updates from Acme regarding your job application. Message and data "
         "rates may apply. Reply STOP to opt out of future messaging. View our privacy policy here: Privacy Policy and our terms and conditions here:")
TEXT_CHOICE = ["Yes - I consent to receiving text messages", "No - I do not consent to receiving text messages"]
TRUE = ("I certify the information provided in this application is true and correct to the best of my knowledge. I understand any false statements "
        "or omissions may result in disqualification from employment consideration or, if employed, termination. — Yes")
OTHER_JOBS = "I authorize the Acme Talent Acquisition team to consider me for other job opportunities within Acme in addition to the specific job I am applying for."


@pytest.mark.parametrize("label, kind, options, want", [
    (TEXTS, "radio", TEXT_CHOICE, TEXT_CHOICE[1]), ("Do you consent to receive SMS updates?", "buttons", ["Yes", "No"], "No"),
    (TRUE, "checkbox_single", [], True), (TRUE, "radio", ["Yes", "No"], "Yes"),
    ("I certify that the information I have provided to Acme on this application is correct to the best of my knowledge and I understand that any "
     "falsifications, misrepresentations, and/or omissions may result in my disqualification", "checkbox", ["Yes"], ["Yes"]),
    ("Do you certify that your answers are accurate and complete?", "radio", ["I certify", "I do not certify"], "I certify"),
    (OTHER_JOBS, "radio", ["Yes", "No"], "Yes"), ("I agree to be considered for future openings", "checkbox_single", [], True)])
def test_everyday_consents_are_answered(label, kind, options, want):
    assert legal.consent_answer({"label": label, "kind": kind, "options": options}, "Acme") == want


@pytest.mark.parametrize("label, kind, options", [
    # another statement or promise rides along
    (TRUE + " I have never been convicted of a felony.", "checkbox_single", []), (TRUE + " I am a U.S. citizen.", "checkbox_single", []),
    (TRUE + " I am authorized to work in the US.", "checkbox_single", []), (TRUE + " I am not bound by a non-compete.", "checkbox_single", []),
    (TRUE + " I authorize a background check.", "checkbox_single", []), (TRUE + " I agree to a drug test.", "checkbox_single", []),
    (TRUE + " Employment is at will.", "checkbox_single", []), (TRUE + " I am willing to relocate.", "checkbox_single", []),
    (TRUE + " I have not worked for Acme before.", "checkbox_single", []), (TRUE + " I have a security clearance.", "checkbox_single", []),
    (TRUE + " I agree to receive text messages.", "checkbox_single", []), (TRUE + " I wrote my answers without AI.", "checkbox_single", []),
    (TRUE + " I meet the minimum GPA.", "checkbox_single", []), (TRUE + " I will work weekends.", "checkbox_single", []),
    (TRUE + " I have a PhD.", "checkbox_single", []), (TRUE.replace("application is", "application, and that I have a PhD, is"), "checkbox_single", []),
    (TRUE.replace("application is", "application to Contoso is"), "checkbox_single", []),
    (TRUE, "text", []), ("Signature: I certify that the above is true and correct", "text", []),
    ("I certify the information is not true and correct", "checkbox_single", []), ("I certify that I have a valid driver license", "checkbox_single", []),
    (TRUE, "radio", ["Yes, and I consent to a credit check", "No"]), (TRUE, "radio", ["No"]),
    (TEXTS, "checkbox_single", []), (TEXTS, "radio", ["Yes"]), (TEXTS, "radio", ["No, but email me", "No, thanks"]),
    (OTHER_JOBS + " This includes jobs that need a clearance.", "radio", ["Yes", "No"]), (OTHER_JOBS + " My salary is negotiable.", "radio", ["Yes", "No"]),
    ("I authorize Acme to contact my current employer", "radio", ["Yes", "No"]), ("I consent to a background check", "radio", ["Yes", "No"]),
    ("I agree to receive marketing about other job opportunities", "checkbox_single", [])])
def test_a_consent_that_says_more_still_stops(label, kind, options):
    assert legal.consent_answer({"label": label, "kind": kind, "options": options}, "Acme") is None


VIA = [("Are you now, or in the last 6 months have you been, employed by Initech through a staffing agency?", "No"), ("Have you worked at Initech within the last 12 months?", "No"),
       ("Have you ever worked for Initech as a contractor or temp?", "No"), ("Are you currently or have you ever worked at Initech through a third-party company?", "No"),
       ("Have you ever worked for a competitor of Initech?", None), ("Have you worked with Initech products?", None), ("Have you worked at Initech or one of its clients?", None),
       ("Have you never worked at Initech?", None), ("Have you worked for a company that worked for Initech?", None), ("Has a relative worked at Initech through an agency?", None), ("Have you worked at Globex through an agency?", None)]


@pytest.mark.parametrize("label, want", VIA)
@pytest.mark.parametrize("said", ["no", "yes", ""])
def test_never_worked_there_covers_every_way_of_working_there(label, want, said):
    profile = {"defaults": {"previously_worked_here": said}}
    f = {"label": label, "kind": "combobox", "options": ["Yes", "No"], "required": True}
    assert legal.answer(f, profile, "Initech") == (want if said == "no" else None)


@pytest.mark.parametrize("label, sensitive", [("How many years of experience related to this position do you have?", False), ("Do you have a degree related to the field?", False),
                                              ("Are you related to anyone who works here?", True), ("Are you related to the hiring manager for this position?", True)])
def test_experience_related_to_a_job_is_no_family_question(label, sensitive):
    assert ("history" in legal.categories(label)) is sensitive


KEEP_POSTED = "Acknowledgement: If any answers change, you will tell your recruiter. Please confirm this by entering today's date."


@pytest.mark.parametrize("label, kind, filled", [
    (KEEP_POSTED, "date_parts", True), (KEEP_POSTED, "date", True), (KEEP_POSTED, "text", True), (KEEP_POSTED, "combobox", False),
    ("Statement: If there are changes to the information given in this form, I will promptly share these updates with my recruiter. Enter today's date to acknowledge this.", "date", True),
    ("I certify that my answers are true and complete. Please sign by entering today's date.", "date", True),
    ("If any answers change, you will tell your recruiter and repay the hiring bonus. Please confirm this by entering today's date.", "date", False),
    ("If any answers change, you will tell your recruiter. You are a U.S. citizen. Please confirm this by entering today's date.", "date", False),
    ("You have never been convicted of a crime. Please acknowledge this by entering today's date.", "date", False),
    ("You agree to a background check. Please acknowledge this by entering today's date.", "date", False),
    ("Please acknowledge this by entering today's date.", "date", False), ("When did you graduate?", "date", False),
    ("If any answers change, you will tell your recruiter. When can you start?", "date", False),
    ("If any answers change, you will tell your recruiter. Please confirm this by entering today's date (DD/MM/YYYY).", "text", False)])
def test_an_acknowledgement_signed_with_todays_date(label, kind, filled):
    from datetime import date
    today = f"{date.today():%m/%d/%Y}" if kind == "text" else date.today().isoformat()
    field = {"label": label, "kind": kind, "options": [], "required": True}
    assert legal.dated_acknowledgement(field, "Initech") == (today if filled else None)
    assert legal.dated_acknowledgement({**field, "required": False}, "Initech") is None
