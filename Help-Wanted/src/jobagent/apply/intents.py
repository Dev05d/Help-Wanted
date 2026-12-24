"""Everything a form can ask, as a fixed list of meanings. The model (understand.py) may only choose from this list; what is
answered comes from setup. `legal`: a wrong answer would be a false statement to an employer, so more checks have to agree."""
from __future__ import annotations

from typing import NamedTuple


class Intent(NamedTuple):
    id: str
    asks: str
    legal: bool = False


_ROWS = """
# right to work
!auth_us | is legally authorized / eligible to work in the U.S. or in the job's country (nothing about sponsorship)
!auth_us_any_employer | is authorized to work for ANY employer in the U.S., or without restrictions
!auth_without_sponsor | can work in the U.S. WITHOUT needing sponsorship (yes = needs none)
!auth_elsewhere | right to work, or need for sponsorship, in a named country that is NOT the U.S.
!auth_proof | can show proof of identity, citizenship or work authorization if hired
!sponsor_now | needs visa sponsorship NOW / currently / to start (not about the future)
!sponsor_ever | needs visa sponsorship now OR in the future
!sponsor_future | needs visa sponsorship IN THE FUTURE only (the present is asked separately)
!sponsor_plain | needs visa sponsorship or work authorization, with no word about when
!sponsor_details | which visa, which kind of sponsorship, or details of it
!opt_cpt | needs or uses OPT, CPT or STEM OPT student work permission
!work_status | what the citizenship / immigration / work status or visa type IS
!us_citizen | is a U.S. citizen
!citizen_or_resident | is a U.S. citizen or permanent resident (green card)
!us_person | is a "U.S. person", or citizen / resident / refugee / asylee, under export control rules (ITAR, EAR)
!export_license | would need an export license, because of the countries of citizenship or residency
!citizenship_country | names the country or countries of citizenship or permanent residency
!listed_country | is a citizen or resident of one of the listed / embargoed countries
# security clearance
!clearance_held | holds a security clearance, or which level
!clearance_obtain | is eligible for / able to get a security clearance
!clearance_applied | has applied for or been denied a U.S. security clearance before
# history with this company and others
!worked_here | has EVER worked for this company or its affiliates (past or present, any capacity)
!works_here_now | works for this company NOW
!worked_other | works or worked for ANOTHER company named in the question, or a kind of company (parent, client, competitor, auditor)
!worked_government | works or worked for a government, military, public body or government contractor, or holds a public office
!applied_here | has applied to or interviewed with this company before
!knows_employee | has relatives, friends or a household member at this company, or knows someone who works there
!referred | was referred by an employee: yes or no
!referrer_name | the NAME of the person who referred, or of the related employee
!noncompete | is bound by a non-compete, non-solicitation, confidentiality or other agreement that limits the work
!conflict | has another conflict of interest: outside business, ownership, board seat
!convicted | has criminal convictions or pending charges
!fired | was ever fired, laid off or asked to resign
!debarred | is debarred, excluded, sanctioned or disciplined by an authority, or holds / held a licence such as FINRA
# body, age, tests
!adult | is at least 18 (or another minimum age)
!minor_permit | if under 18, can provide a work permit
!essential_functions | can perform the essential functions of the job, with or without accommodation
!accommodation | needs an accommodation or adjustment for the application or interview
!screening_agree | agrees to a background check, drug test, credit check or reference check
!tobacco_vaccine | tobacco use, vaccination or other health rules
# who
full_name | full legal name
preferred_name | preferred first name or nickname
preferred_last_name | preferred last name
other_names | former names, maiden name or other names used
pronounce_name | how to pronounce the name
pronouns | pronouns
other_email | a second or school email address
address | full address: street, or street with city, state and zip
city | the city of residence only
city_state | city and state (and maybe country) of residence, or "current location"
state | state, province or region of residence
zip | zip or postal code of residence
country | country of residence, or where the application is made from
in_us | lives in the U.S. now, or will be in the U.S. during the job (not how many years)
linkedin | LinkedIn address
github | GitHub address
website | personal website, portfolio or other link
!gender | gender or sex
!race | race or ethnicity
!hispanic | is Hispanic or Latino
!veteran | veteran or military status
!disability | disability status
!orientation | sexual orientation, transgender status or other self-identification
# study
school | the school, college or university attended
school_country | studies in a named country or region
major | major, field of study or discipline
minor | minor or second field
degree_now | the degree or level being pursued now
degree_and_major | degree together with field of study
degree_done | highest level of education COMPLETED
degree_highest | highest level completed or in progress
graduation | WHEN the applicant graduates: date, month, year or term
graduation_range | graduates within a period the form names: yes or no
gpa | GPA
gpa_other_degree | GPA for a degree other than the current one (master's, doctorate)
gpa_scale | the scale of the GPA
gpa_minimum | has at least a named GPA: yes or no
test_score | SAT, ACT or another test score
study_year | year of study or class standing now (freshman, sophomore, junior, senior)
enrolled | is enrolled as a student now: yes or no
enrolled_later | stays enrolled as a student DURING the internship, or returns to school after it
enrolled_bachelor | is an undergraduate / pursues a bachelor's degree: yes or no
enrolled_graduate | is in a master's or PhD program: yes or no, or when the PhD ends
degree_has | has a FINISHED degree or diploma of a named level (bachelor's, law, PhD), maybe in a named field: yes or no
studies_field | is pursuing or has a degree in a named field: yes or no
school_credit | needs the internship for academic credit or a degree requirement
# time
start_date | when the applicant can START, one date
end_date | when the internship has to end
work_dates | start AND end dates, or availability in own words
dates_ok | can work the dates the form names
weeks_ok | can work a named number of weeks, or the full program
fulltime_ok | can work full time or a named number of hours a week
hours | how many hours a week
notice_period | notice period at the current job
season | which term the application is for: summer, fall, spring
fulltime_after | when available for a full-time job after graduation
deadlines | has other offers, interviews or deadlines
# place
onsite_ok | is willing or able to work on site, hybrid or in the named office, or lives near it AND will come in
remote_ok | is able or willing to work remotely, from home
time_zone | which time zone the applicant is in, or can work the hours of one
relocate_ok | is willing to relocate (no word about living nearby)
commute | lives in or near a named city or area, or within commuting distance, NOW: yes or no (no word about moving)
local_or_relocate | EITHER lives nearby already OR would relocate ("if you are not local, will you relocate?")
location_choice | which office or location is preferred
living_during | where the applicant will live during the internship
travel_ok | is willing to travel
transport | has reliable transportation
drivers_license | has or can get a driver's license
# pay and work
pay_expected | expected or desired pay
pay_ok | accepts the pay the form names
employer_now | current or most recent employer
title_now | current or most recent job title
contact_employer | may the current employer or references be contacted
experience_years | how many years of experience, or how much, with something named
certification | holds a professional certification, licence or credential (CPA, nursing licence, PMP), or which ones: not experience
experience_has | has experience with something named (also AI tools), or a skill or course: yes or no
experience_which | which tools, languages, areas or courses, from a list
meets_requirements | has the education or experience the posting asks for
internships_count | how many internships so far, or whether there was at least one
languages | human languages spoken, or whether one of them is spoken
# source
heard | how the applicant heard about the job or company
heard_details | more about the source: which site, event or name
event_attended | attended a named event or career fair
# boxes to agree to
policy_agree | agrees to, or has read, a privacy, data, arbitration, confidentiality or similar policy or notice
truthful | the answers are true and complete
other_jobs | wants to be considered for other or future jobs
marketing | wants marketing, newsletters or event invitations
texts | agrees to text messages
calls | agrees to automated calls
recording | agrees to interviews being recorded or transcribed
ai_rules | agrees not to use AI in interviews or on THIS application, or says whether AI was used on it (not experience with AI)
electronic_records | agrees to get documents electronically and signs for it
job_facts | understands a plain fact about the job or the process: place, hours, pay, deadline, E-Verify
signature | signs by typing the name
today | today's date
# the rest
interest_choice | which team, product, field or kind of work interests the applicant most
follow_up | details asked only IF an earlier question was answered a certain way ("if yes, explain", "if other, specify")
anything_else | room for anything to add
essay | asks for own words: why, describe, tell us, an example, an opinion
email | email address
phone | phone number
other_name_part | first, middle or last name alone
honors | scholarships, awards, publications, memberships, leadership roles
employer_before | the employer before the current one, or references
shifts | can work the named shifts, schedule, weekends, holidays or overtime, or under physical conditions
unknown | none of these, two different questions at once, or not clear
"""


def _parse() -> dict[str, Intent]:
    out = {}
    for line in _ROWS.strip().splitlines():
        if line.startswith("#"):
            continue
        name, asks = (part.strip() for part in line.split("|", 1))
        out[name.lstrip("!")] = Intent(name.lstrip("!"), asks, name.startswith("!"))
    return out


INTENTS = _parse()
