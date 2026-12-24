"""A question's meaning (intents.py) turned into the applicant's answer, from setup alone. No model, no guess: whenever
setup doesn't settle the answer for exactly this field, the result is None and the applicant is asked.
The label only narrows: it picks between facts setup holds, or stops the answer. It never supplies one."""
from __future__ import annotations

import json
import re
from datetime import date, datetime

from .. import config, rules
from . import legal, meaning, reading
from .intents import INTENTS
from .legal import norm

SETUP_QUESTIONS: dict[str, str] = {
    "sponsor_now": "Do you need visa sponsorship to start working now?",
    "sponsor_future": "Will you need visa sponsorship in the future?",
    "export_license": "Would you need a U.S. export license to use controlled technology? (skip if unsure)",
    "referrer_name": "Who referred you to the companies you apply to? (N/A if nobody)",
    "minor_permit": "If you are under 18, can you provide a work permit? (N/A if 18 or older)",
    "essential_functions": "Can you perform the essential functions of a job, with or without accommodation?",
    "accommodation": "Do you need an accommodation for applications or interviews?",
    "tobacco_vaccine": "Do you use tobacco or nicotine products?",
    "preferred_last_name": "What last name do you go by?",
    "other_names": "Which former or other names have you used? (None if none)",
    "pronounce_name": "How do you pronounce your name?",
    "other_email": "What second email address should forms get?",
    "school_country": "In which country is your school?",
    "minor": "What is your minor? (None if none)",
    "gpa_scale": "What is the scale of your GPA? (for example 4.0)",
    "test_score": "What is your SAT score? (N/A if none)",
    "study_year": "What year of study are you in? (for example Junior, or First-year Master's)",
    "school_credit": "Do you need the internship for school credit?",
    "fulltime_ok": "Can you work full time (40 hours a week) during an internship?",
    "hours": "How many hours a week can you work?",
    "living_during": "Where will you live during an internship?",
    "title_now": "What is your current or most recent job title?",
    "contact_employer": "May companies contact your current employer?",
    "internships_count": "How many internships have you had?",
    "languages": "Which languages do you speak fluently?",
    "heard_details": "If a job source asks for more detail, what should it say?",
    "recording": "May interviews be recorded or transcribed?",
    "auth_elsewhere": "In which other countries may you work without sponsorship? (None if only in the U.S.)",
    "knows_employee": "Do you have friends or know anyone at the companies you apply to?",
    "remote_ok": "Can you work remotely?",
}

UNANSWERABLE: frozenset[str] = frozenset((
    "essay unknown interest_choice follow_up experience_years experience_has experience_which meets_requirements conflict "
    "anything_else applied_here event_attended signature email phone other_name_part honors employer_before").split())

_CHOICE = {"select", "radio", "buttons", "combobox", "checkbox"}
_TEXT = {"text", "textarea"}
_NEG = re.compile(r"\b(not|no|never|without|unless|except|nor|neither|outside|n t|cannot|unable)\b")
_OPEN = re.compile(r"(?:please )?(?:(?:in|for|from|to|at|by|on) )?(?:what|which|where|when|who|whom|whose|why|how|list|describe|explain|provide|specify|state|share)\b")
_TELLS = re.compile(r"\b(?:answer|select|choose|check|mark|respond) (?:yes|no)\b")   # "answer No if you do" could mean anything
_ADDS = re.compile(r"\b(?:but|however|except|although|only|looking|prefer\w*|unless|if|because|since|and)\b")
_CLAIMS = set("citizen resident permanent green card visa holder student opt cpt ead tn remote local subsidiary affiliate contractor intern".split())
_DENIES = {"not", "never", "don", "t", "none", "no", "nor"}
_PLAIN_WORDS = "i am do will would have has been a an the to of in for at any one this that is my currently listed above below".split()
_NOW = re.compile(r"\b(now|current|currently|today|at this time|to start)\b")
_US_NAMED = re.compile(r"\bU\.\s?S\.(?:\s?A\.)?|\bUSA?\b|(?i:\bunited states\b)")
_MONTHS = {m: i for i, m in enumerate("january february march april may june july august september october november december".split(), 1)}
_TERMS = {"spring": (1, 6), "summer": (6, 8), "fall": (9, 12), "autumn": (9, 12), "winter": (12, 14)}
_M = "|".join([*_MONTHS, *_TERMS, *(m[:3] for m in _MONTHS if m != "may"), "sept"])
_ATOM = rf"(?:(?:{_M})\b\.?,? *(?:of )?|\d{{1,2}} ?/ ?)?20\d\d"
_LEVEL_WORDS = "bachelor bachelors master masters undergraduate graduate phd ph d doctorate s degree"


def _span(text: str) -> tuple[float, float] | None:
    """The months (year * 12 + month) a date, term or range covers: "May 2028", "Spring 2028", "2027 or earlier"."""
    t = re.sub(r"[–—]", "-", str(text).lower())
    t = " ".join(re.sub(r"\b(graduating|graduation|expected|class of|graduates?)\b|[():]", " ", t).split())

    def atom(a: str) -> tuple[int, int] | None:
        year = int(a[-4:]) * 12
        head = re.sub(r"\bof\b|[.,/ ]", "", a[:-4])
        if not head:
            return year + 1, year + 12
        if head.isdigit():
            return (year + int(head), year + int(head)) if 1 <= int(head) <= 12 else None
        if head in _TERMS:
            return year + _TERMS[head][0], year + _TERMS[head][1]
        month = next((i for m, i in _MONTHS.items() if m.startswith(head[:3])), None)
        return (year + month, year + month) if month else None

    inf = float("inf")
    if m := re.fullmatch(rf"({_ATOM}) *(?:-|to|through) *({_ATOM})", t):
        a, b = atom(m[1]), atom(m[2])
        return (a[0], b[1]) if a and b and a[0] <= b[1] else None
    if m := re.fullmatch(rf"({_M}) *(?:-|to|through) *((?:{_M}) *20\d\d)", t):
        a, b = atom(f"{m[1]} {m[2][-4:]}"), atom(m[2])
        return (a[0], b[1]) if a and b and a[0] <= b[1] else None
    if not (m := re.fullmatch(rf"(before|prior to|after|by)? *({_ATOM}) *(or earlier|and earlier|or before|or later|and later|or after|onwards|\+)?", t)):
        return None
    if not (a := atom(m[2])) or (m[1] and m[3]):
        return None
    if m[1] in ("before", "prior to"):
        return -inf, a[0] - 1
    if m[1] == "after":
        return a[1] + 1, inf
    if m[1] == "by" or m[3] in ("or earlier", "and earlier", "or before"):
        return -inf, a[1]
    return (a[0], inf) if m[3] else a


def _dated(said: str, q) -> str | None:
    """A saved date the way the box wants it: "05/17/2027" where it says MM/DD/YYYY. None when it wants a form the saved one can't take."""
    form = re.search(r"(?i)\b(mm|dd|yyyy)([/.-])(mm|dd)\2(dd|yyyy|yy)\b", q.raw)
    if not form:
        return said if q.kind != "date" or re.fullmatch(r"20\d\d-\d\d-\d\d", said) else None
    for style in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            day = datetime.strptime(said.strip(), style)
        except ValueError:
            continue
        return day.strftime(form[2].join({"mm": "%m", "dd": "%d", "yyyy": "%Y", "yy": "%y"}[form[i].lower()] for i in (1, 3, 4)))
    return None


class _Q:
    """One question with the setup it may be answered from."""

    def __init__(self, field: dict, profile: dict, row, said: dict):
        self.field, self.p, self.row, self.said = field, profile or {}, row, said or {}
        self.raw = str(field.get("label") or "")
        self.address = ((profile or {}).get("contact") or {}).get("address") or {}
        if legal._is_us_name(self.address.get("country")) is True:   # "If you live in the U.S., ..." is about this applicant
            self.raw = re.sub(r"(?i)^if you (?:currently )?(?:reside|live|are (?:based|located))(?: \([^)]*\))? in (?:the )?(?:United States|U\.?S\.?A?\.?),\s*", "", self.raw)
        self.core = reading.core(self.raw)   # without examples and "if yes, please explain"
        self.asked = norm(reading.question(self.raw))
        self.text = norm(meaning._IF_NEEDED.sub(" ", norm(self.core)))
        self.kind = field.get("kind")
        self.options = [o for o in field.get("options") or [] if isinstance(o, str) and o]
        try:
            self.company = str(row["company"] or "")
        except (KeyError, IndexError, TypeError):
            self.company = ""
        self.work = self.p.get("work_authorization") or {}
        now = [e for e in self.p.get("education") or [] if e.get("expected") is True]
        self.school = now[0] if len(now) == 1 else {}
        self.level = config.degree_level(self.school) if self.school else ""

    def has(self, pattern: str) -> bool:
        return bool(re.search(rf"\b(?:{pattern})\b", self.text))

    def get(self, start: str) -> str:
        """The saved answer to the setup question that starts so; "" when missing or two disagree."""
        found = {str(a).strip() for q, a in self.said.items() if norm(q).startswith(norm(start)) and str(a or "").strip()}
        value = found.pop() if len(found) == 1 else ""
        return "" if "FILL_IN" in value else value

    def mine(self, intent: str) -> str:
        return self.get(SETUP_QUESTIONS[intent].split(" (")[0])

    def flag(self, start: str) -> bool | None:
        return {"yes": True, "no": False}.get(norm(self.get(start)))

    def fact(self, intent: str) -> bool | None:
        return {"yes": True, "no": False}.get(norm(self.mine(intent)))

    def yn(self, want, neg_ok: bool = False, read: bool = False):
        """Yes or no in the field's own terms. A negation in the question could turn the answer round, so it stops, and so do two
        questions at once; `read`: reading.py has already told what they ask."""
        if not isinstance(want, bool) or _TELLS.search(self.text):
            return None
        if not read and ((not neg_ok and _NEG.search(self.asked)) or self.text.startswith("if ") or reading.asks(self.raw) > 1):
            return None
        if self.kind == "checkbox_single":
            return True if want else None
        if not self.options and _OPEN.match(self.text):
            return None   # "In what countries may you work?" isn't answered by "Yes"
        if self.kind in _TEXT or (self.kind == "combobox" and not self.options):
            return "Yes" if want else "No"
        if self.kind not in _CHOICE:
            return None
        pick = legal._yes_no(want, self.options, self.text) or (None if want else meaning._deny(self.options, self.text)) or self._said_again(want)
        return [pick] if pick and self.kind == "checkbox" else pick

    def _said_again(self, want: bool):
        """The one "Yes, ..." or "No, ..." that only says the question again in other words ("No, I will not require sponsorship")."""
        hits = [o for o in self.options if norm(o).split(" ")[:1] == ["yes" if want else "no"]]
        if len(hits) != 1:
            return None
        tail, said = norm(hits[0]).split(" ")[1:], {w[:5] for w in self.text.split()} | {w[:5] for w in _PLAIN_WORDS}
        if _ADDS.search(" ".join(tail)) or [w for w in tail if w in _CLAIMS and w[:5] not in said]:
            return None
        new = [w for w in tail if w[:5] not in said and w not in _DENIES]
        return hits[0] if not new or (not want and set(tail) & _DENIES and len(new) <= 2) else None

    def put(self, value: str):
        """A saved value: the one option that is it, or the words themselves in a box."""
        from .forms import best_option
        value = str(value or "").strip()
        if not value:
            return None
        if self.options:
            pick = best_option(value, self.options, fuzzy=False)
            return [pick] if pick and self.kind == "checkbox" else pick
        if self.kind == "number":
            return value if re.fullmatch(r"\d+(\.\d+)?", value) else None
        return value if self.kind in _TEXT or self.kind == "combobox" else None

    def one(self, test):
        hits = [o for o in self.options if test(norm(o))]
        if len(hits) != 1:
            return None
        return hits if self.kind == "checkbox" else hits[0]

    # ---- right to work
    def us_job(self) -> bool:
        """About the U.S.: the label or the job says so, and the label names no other place."""
        if rules._NON_US.search(self.raw) or rules._NON_US_CITY.search(self.raw):
            return False
        return bool(_US_NAMED.search(self.raw)) or meaning._in_us(self.row)

    def citizen(self) -> bool | None:
        return legal._us_citizen(self.work)

    def resident(self) -> bool | None:
        """Citizen or permanent resident."""
        said = self.work.get("us_citizen_or_permanent_resident")
        if self.citizen() is True:
            return True
        return said if isinstance(said, bool) else None

    def only_us(self) -> bool:
        listed = meaning._citizen_of(self.p)
        return self.citizen() is True and all(legal._is_us_name(c) is True for c in listed)


# ---- one function per group of meanings ---------------------------------------------------------------------------------
def _right_to_work(intent: str, q: _Q):
    need = q.work.get("requires_sponsorship_now_or_future")
    auth = q.work.get("authorized_to_work_in_us")
    if intent in reading.RIGHT_TO_WORK:   # the model says it is about the right to work; the words say which question it is
        kind = reading.right_to_work(q.raw)
        if kind is None:
            return None
        abroad, us = reading.foreign(q.core), bool(_US_NAMED.search(q.core))
        if abroad and us:
            return q.yn(auth) if kind == "auth_us" and auth is True and q.has("or") and not q.has("and|both") and meaning._in_us(q.row) else None   # "in the U.S. or Canada"
        if abroad:
            return _abroad(q, kind)
        if kind == "auth_without_sponsor" and need is not False and not re.search(rf"\b{reading._SPONSOR}\b", q.asked):
            return None   # "We don't sponsor visas. Are you authorized to work here?"
        intent = kind or (intent if intent != "auth_elsewhere" else "")
    if intent == "auth_elsewhere":
        ours = [norm(c) for c in meaning._citizen_of(q.p) if legal._is_us_name(c) is False]
        named = [c for c in ours if q.has(re.escape(c))]
        rest = q.raw
        for c in named:
            rest = re.sub(rf"(?i)\b{re.escape(c)}\b", " ", rest)
        if len(named) != 1 or q.has("sponsor\\w*|visas?|or") or not q.has("authori[sz]\\w*|eligible|right|permitted") \
                or rules._NON_US.search(rest) or rules._NON_US_CITY.search(rest):
            return None
        return q.yn(True)
    if not q.us_job():
        return None
    if intent == "auth_us":
        if q.has("sponsor\\w*|any employer|any company|permanent\\w*|indefinite\\w*|unrestricted|restrictions?|citizen\\w*"):
            return None
        if q.options and auth is True and need is False and not _NEG.search(q.text):
            field = {**q.field, "options": q.options}
            pick = meaning._status_option(q.options, q.work) or meaning._authorized_status(field, q.options, q.work, q.company)
            if pick:
                return [pick] if q.kind == "checkbox" else pick
        return q.yn(auth)
    if intent == "auth_us_any_employer":
        lasting = q.work.get("permanent_or_indefinite") is True or q.resident() is True
        want = False if auth is False else True if auth is True and lasting and need is False else None
        return q.yn(want, neg_ok=bool(re.search(r"\bwithout (?:any )?restrictions?\b", q.asked)) and len(_NEG.findall(q.asked)) == 1)
    if intent == "auth_without_sponsor":
        if not isinstance(auth, bool) or not isinstance(need, bool) or len(_NEG.findall(q.asked)) > 1 or (need and _NOW.search(q.text)
                                                                                                      and not q.has("future")):
            return None
        return q.yn(auth and not need, neg_ok=True)
    if intent == "auth_proof":
        if auth is not True or (q.has("citizen\\w*") and not q.has("authori[sz]\\w*|eligib\\w*") and q.citizen() is not True):
            return None
        return q.yn(True)
    if intent == "sponsor_ever":
        return q.yn(need)
    if intent in ("sponsor_now", "sponsor_future", "sponsor_plain"):
        if need is False:
            return q.yn(False)
        if need is not True:
            return None
        if intent == "sponsor_plain":
            return q.yn(True) if q.fact("sponsor_now") is True else None
        return q.yn(q.fact(intent))
    if intent == "opt_cpt":
        if q.resident() is True:
            return q.yn(False)
        if not q.has("opt") or q.has("cpt|stem|future|will|need|require") or not q.has("currently|authori[sz]ed|using|are you on"):
            return None
        return q.yn(q.flag("Are you authorized to work under OPT"))
    if intent == "work_status":
        return _status(q)
    if intent == "sponsor_details":   # "which kind of sponsorship would you need?"
        return q.one(lambda n: bool(re.match(r"(?:none|not applicable|n a)\b", n))) if need is False and q.options else None
    return None


def _abroad(q: _Q, kind: str):
    """The right to work outside the U.S.: citizenship there, or what setup says about other countries. Never assumed."""
    ours = [norm(c) for c in meaning._citizen_of(q.p) if legal._is_us_name(c) is False]
    said = q.mine("auth_elsewhere")
    others = [c for c in (norm(x) for x in re.split(r",|;| and ", said)) if c and c not in ("none", "no", "n a")]
    may = [*ours, *others]
    rest = q.raw
    for c in may:
        rest = re.sub(rf"(?i)\b{re.escape(c)}\b", " ", rest)
    named = [c for c in dict.fromkeys(may) if q.has(re.escape(c))]
    if named and not reading.foreign(rest):
        can = True
    elif not named and said and not others:
        can = False   # setup: nowhere else
    else:
        return None
    if not kind or q.has("citizen\\w*"):
        return None
    return q.yn(not can if kind.startswith("sponsor") else can, neg_ok=kind == "auth_without_sponsor")


def _status(q: _Q):
    citizen, resident = q.citizen(), q.resident()
    visa = norm(q.work.get("visa_status"))
    if q.has("not|never|without"):
        return None
    if citizen is True:
        mine, words = r"(?:i am )?(?:an? )?(?:u s|us|united states) citizen(?: or national)?", "U.S. citizen"
    elif citizen is False and resident is True:
        mine = r"(?:i am )?(?:an? )?(?:(?:u s|us) )?(?:lawful )?permanent resident(?: green card(?: holder)?)?|green card(?: holder)?"
        words = "U.S. permanent resident"
    elif resident is False and re.search(r"\bf ?1\b", visa):
        mine, words = r"f ?1(?: student)?(?: visa)?(?: holder)?", str(q.work.get("visa_status"))
    else:
        return None
    if q.options:
        both = meaning._status_option(q.options, q.work)
        hits = [o for o in q.options if re.fullmatch(mine, norm(o)) or o == both]
        if len(hits) != 1:
            return None
        return hits if q.kind == "checkbox" else hits[0]
    return words if q.kind in _TEXT and q.has("status|citizenship") else None


_BESIDES = r"outside|other than|another|besides|additional|dual|second|any other|in addition"


def _citizenship(intent: str, q: _Q):
    if q.has(_BESIDES):   # "Do you hold citizenship outside the U.S.?"
        plain = q.has("citizen\\w*|nationality") and _US_NAMED.search(q.core) and not _OPEN.match(q.asked) and not reading.foreign(q.core)
        return q.yn(False, read=True) if plain and q.only_us() and q.has("outside|other than|besides|in addition") and len(_NEG.findall(q.asked)) <= 1 else None
    if intent != "export_license" and q.citizen() is True and _US_NAMED.search(q.core) and reading.foreign(q.core) and q.has("citizen\\w*") and q.has("or") and not q.has("and|with|family"):
        return q.yn(True) if not _OPEN.match(q.asked) else None   # "a citizen of Canada, Mexico or the United States"
    if intent in ("us_citizen", "citizen_or_resident"):
        if not q.us_job():
            return None
        if intent == "us_citizen":
            return None if q.has("resident|green card|national|person") else q.yn(q.citizen())
        return None if q.has("refugee|asylee|person") else q.yn(q.resident())
    if intent == "us_person":
        if q.resident() is True:
            return q.yn(True)
        return q.yn(q.flag('Are you a "U.S. person"'))
    if intent == "export_license":
        return q.yn(False) if q.only_us() else q.yn(q.fact("export_license"))
    if intent == "listed_country":
        rest, seen = f" {norm(q.raw)} ", set()
        for name in sorted(meaning._SANCTIONED, key=len, reverse=True):
            if f" {name} " in rest:
                rest, seen = rest.replace(f" {name} ", "  "), seen | {name}
        ours = {norm(c) for c in meaning._citizen_of(q.p)}
        lives_here = legal._is_us_name(q.address.get("country")) is True
        if not seen or not ours or ours & seen or not set(rest.split()) <= meaning._COUNTRY_WORDS | {"or", "of", "crimea", "region"}:
            return None
        return q.yn(False) if (q.only_us() and lives_here) or q.flag(meaning._LIST_ASK) is False else None
    if intent == "citizenship_country":
        return _country_of_citizenship(q)
    return None


def _country_of_citizenship(q: _Q):
    listed = [c.strip() for c in meaning._citizen_of(q.p)]
    citizen, resident = q.has("citizen\\w*|nationality|nationalities"), q.has("residen\\w*")
    if resident and q.citizen() is not True:
        if citizen or q.resident() is True:
            return None
        listed = [c for c in [q.get("In which country are you a permanent resident")] if c]
    if not listed:
        return None
    if not q.options:
        return ", ".join(listed) if q.kind in _TEXT or (q.kind == "combobox" and len(listed) == 1) else None
    picks = []
    for c in listed:
        us = legal._is_us_name(c) is True
        hits = [o for o in q.options if norm(o) == norm(c) or (us and legal._is_us_name(o) is True)]
        if len(hits) != 1:
            return None
        picks.append(hits[0])
    if q.kind == "checkbox":
        return picks
    return picks[0] if len(picks) == 1 else None


def _history(intent: str, q: _Q):
    if intent == "clearance_held":
        held = norm(q.get("Do you hold a U.S. security clearance"))
        if held in ("no", "none") and not _NEG.search(q.text):
            if q.options:
                pick = q.one(lambda n: bool(re.fullmatch(r"no|none|no i do not|(?:no )?(?:i (?:do not|don t) (?:currently )?(?:have|hold) )?(?:an? |any |no )?(?:active |current )?(?:security )?clearance", n)
                                             and re.search(r"\bno|\bdon t", n)))
                return pick
            return q.yn(False) if q.kind != "text" or q.has("do you|are you") else "None"
        return None if held in ("", "yes") else q.put(q.get("Do you hold a U.S. security clearance"))
    if intent == "clearance_obtain":
        return q.yn(q.flag("Could you obtain a U.S. security clearance"))
    if intent == "clearance_applied":
        did = q.flag("Have you ever applied for a U.S. security clearance")
        return q.yn(did) if did is False or not q.has("denied|revoked|suspended") else None
    if intent in ("worked_here", "works_here_now", "worked_other"):
        return _never_worked(intent, q)
    if intent == "worked_government":
        if q.has("family|relatives?") and q.has("you or") and q.flag("Does a close family member") is False and not q.has("friends?|associates?"):
            pass   # both are answered in setup
        elif q.has("family|relatives?|spouse|partner|household|political\\w*|public office"):
            return None
        facts = [q.flag("Have you ever worked for a government contractor")] if q.has("contractors?|contracts?") else []
        if not facts or q.has("contractors? or|or (?:an? |any )?(?:\\w+ )?contractors?"):   # "for the government or a government contractor"
            facts.append(q.flag("Do you work for a government, or have you served"))
        return q.yn(False) if set(facts) == {False} else None
    if intent == "knows_employee":
        if q.has("refer\\w*|government|competitors?|vendors?|clients?|customers?"):
            return None
        family, friends = q.has("relatives?|relations?|family|related|spouse|household|partner"), q.has("friends?|know|knows|acquaint\\w*|personal relationships?")
        facts = [q.flag("Do you have relatives working at the company")] * family + [q.fact("knows_employee")] * friends
        if not facts or None in facts or (len(facts) == 2 and facts[0] != facts[1]) or (True in facts and q.has("household|partner|spouse")):
            return None
        return q.yn(facts[0])
    nobody = norm(q.mine("referrer_name")) in ("n a", "na", "none", "nobody", "no one")
    if intent == "referred":
        return q.yn(False) if nobody else None
    if intent == "referrer_name":
        if nobody and re.match(r"(?:were|are|have|did) you\b", q.asked):
            return q.yn(False)
        return "N/A" if nobody and q.kind in _TEXT else None
    if intent == "noncompete":
        bound = q.flag("Are you bound by a non-compete")
        return q.yn(bound) if bound is False or q.has("non ?compete|non ?competition") else None
    if intent == "convicted":
        did = q.flag("Have you ever been convicted")
        if q.has("pending|charged?|charges|arrest\\w*|pled|plea|contest|deferred") or (did and q.has("felony|misdemeanor|years")) or (q.has("indict\\w*|accused|investigat\\w*")):
            return None
        return q.yn(did)
    if intent == "fired":
        if q.has("laid off|layoffs?|downsiz\\w*"):
            facts = [q.flag("Have you ever been laid off")] + [q.flag("Have you ever been fired")] * q.has("fired|terminat\\w*|dismiss\\w*|resign\\w*|discharged?")
            return q.yn(False) if set(facts) == {False} else None
        did = q.flag("Have you ever been fired")
        return None if did and q.has("resign|asked|cause|years") else q.yn(did)
    if intent == "debarred":
        if not q.has("debarred|excluded|health ?care|medicare|medicaid|procurement|government contract\\w*") \
                or q.has("finra|sec|licen[sc]\\w+|disciplin\\w+|sanction\\w*"):
            return None
        did = q.flag("Have you been barred from U.S. health care")
        return q.yn(False) if did is False else None
    return None


def _never_worked(intent: str, q: _Q):
    """Only ever "No": setup says never, and neither the resumes nor other_employers name anyone the question does."""
    from .answers import _names_an_employer
    if not q.company or any(q.flag(ask) is not False for ask in meaning._PAST_ASKS):
        return None
    if intent == "worked_other":
        others = [n for n in meaning.names_in(q.raw) if norm(n) not in norm(q.company)]
        text = re.sub(r"\b(?:or|and) (?:(?:at|for|by|with) )?(?:an?|any|one)(?: of)?(?: its| their)?(?: \w+)? (?:subsidiar\w+|affiliates?)\b", " ", q.asked)
        if not others or re.search(r"\b(?:subsidiar\w+|affiliates?)\b", text) or q.has("competitors?|clients?|customers?|vendors?|suppliers?|auditors?|audit|government|agency|firms?|big (?:four|4)|"
                               "fortune|faang|owned|portfolio|parent|that|which"):
            return None
    elif q.has("competitors?|clients?|government|family|relatives?"):
        return None
    if _names_an_employer(q.field, (meaning._PAST_ASKS[1],), q.p, q.row):
        return None
    return q.yn(False)


def _body(intent: str, q: _Q):
    if intent == "adult":
        is_adult = q.flag("Are you at least 18")
        ages = [int(n) for n in re.findall(r"\d+", q.text)]
        if is_adult is None or any(n > 18 for n in ages) or (not is_adult and ages != [18]) or q.has("under|younger"):
            return None
        return q.yn(is_adult)
    if intent == "minor_permit":
        said = norm(q.mine("minor_permit"))
        if said in ("n a", "na"):
            return q.one(lambda n: n in ("n a", "not applicable")) if q.options else "N/A" if q.kind in _TEXT else None
        return q.yn({"yes": True, "no": False}.get(said))
    if intent == "essential_functions":
        return None if q.has("lift\\w*|carry|pounds|lbs|kg|stand|climb\\w*") or q.has("without (?:a |any )?(?:reasonable )?accommodations?") and not q.has("with or without") \
            else q.yn(q.fact(intent), neg_ok=q.has("with or without") and len(_NEG.findall(q.text)) == 1)
    if intent == "accommodation":
        return q.yn(q.fact(intent))
    if intent == "screening_agree":
        if not q.has("agree|consent|authori[sz]e|willing|submit|undergo|complete|comply") \
                or q.has("pass|fail\\w*|ever|credit|reference\\w*|medical|arbitrat\\w+|waive\\w*|certify"):
            return None
        return q.yn(q.flag("Do you agree to a background check or drug test"))
    if intent == "tobacco_vaccine":
        tobacco, vaccine = q.has("tobacco|nicotine|smok\\w+"), q.has("vaccin\\w+")
        if tobacco and not vaccine and q.has("do you use|are you a|have you used"):
            return q.yn(q.fact(intent))
        if vaccine and not tobacco and q.has("covid\\w*") and q.has("(?:are you|have you been) (?:fully )?vaccinated"):
            return q.yn(q.flag("Are you vaccinated against COVID"))
    return None


def _who(intent: str, q: _Q):
    name, contact, links = q.p.get("name") or {}, q.p.get("contact") or {}, q.p.get("links") or {}
    first, last = str(name.get("first") or "").strip(), str(name.get("last") or "").strip()
    from .answers import _NOT_A_LINK, _SOMEONE_ELSE
    if _SOMEONE_ELSE.search(q.text):
        return None
    box = q.kind in _TEXT
    if intent == "full_name":
        middle = str(name.get("middle") or "").strip()
        if middle and q.has("legal|government|passport|identification|exactly|id"):
            return f"{first} {middle} {last}" if box and first and last and not q.has("former|maiden|other|no middle") else None
        return f"{first} {last}" if box and first and last and not q.has("middle|former|maiden|other") else None
    if intent == "preferred_name":
        short = str(name.get("preferred") or first)
        if box and short and last and q.has("first and last|full"):
            return f"{short} {q.mine('preferred_last_name') or last}"
        return short or None if box and not q.has("last|full") else None
    if intent == "preferred_last_name":
        return q.mine(intent) or None if box else None
    if intent == "other_names":
        said = q.mine(intent)
        if norm(said) in ("none", "no", "n a"):
            return q.yn(False) if q.options or q.kind == "checkbox_single" else said if box else None
        return said or None if box and not q.options else None
    if intent == "pronounce_name":
        return q.mine(intent) or None if box else None
    if intent == "pronouns":
        return q.put(q.get("What are your pronouns"))
    if intent == "other_email":
        main, school = str(contact.get("email") or ""), str(contact.get("school_email") or "")
        if q.has("school|university|college|student|edu|academic"):
            value = school
        elif q.has("personal"):
            value = "" if main.endswith(".edu") else main
        else:
            value = q.mine(intent) or (school if school != main else "")
        return value or None if q.kind in (*_TEXT, "email") else None
    if intent in ("linkedin", "github", "website"):
        if q.kind not in (*_TEXT, "url") or _NOT_A_LINK.search(q.text):
            return None
        value = links.get(intent)
        if intent == "website" and not value and not q.has("other|additional"):
            value = links.get("github")
        if q.has("user ?name|handle|user id") and not q.has("url|link"):
            own = re.fullmatch(r"(?:https?://)?(?:www\.)?github\.com/([\w-]+)/?", str(links.get("github") or ""))
            return own[1] if own and intent == "github" and not q.has("linked ?in") else None
        return str(value or "") or None
    return None


def _home(intent: str, q: _Q):
    if q.has("job|office|work|employer|company|prefer\\w*|birth|school|university|permanent|mailing|emergency|previous|citizen\\w*|origin") \
            and intent != "in_us":
        return None
    a = q.address
    field = {**q.field, "options": q.options}
    if intent in ("city", "state", "zip", "city_state"):
        return legal._address(field, q.p, {"city": "city", "state": "state", "zip": "zip code", "city_state": "current location"}[intent])
    country = str(a.get("country") or "").strip()
    if intent == "country":
        if not country:
            return None
        if not q.options:
            return country if q.kind in _TEXT or q.kind == "combobox" else None
        us = legal._is_us_name(country) is True
        return q.one(lambda n: n == norm(country) or (us and legal._is_us_name(re.sub(r"\s*\+?\s*1$", "", n)) is True))
    if intent == "in_us":
        lives = legal._is_us_name(country) if country else None
        if not _US_NAMED.search(q.raw) or rules._NON_US.search(q.raw) or lives is None or (lives is False and q.has("will|during")):
            return None
        return q.yn(lives)
    if q.options or q.kind not in _TEXT:
        return None
    get = lambda k: str(a.get(k) or "").strip()  # noqa: E731
    if q.has("line 2|apartment|apt|suite|unit") and not q.has("full|complete|city"):
        return get("line2") or None
    if not q.has("full|complete|city|state|zip"):
        return get("street") or None
    if not all(get(k) for k in ("street", "city", "state", "zip")):
        return None
    street = " ".join(x for x in (get("street"), get("line2")) if x)
    return f"{street}, {get('city')}, {get('state')} {get('zip')}"


def _eeo(intent: str, q: _Q):
    eeo = q.p.get("eeo") or {}
    key = {"hispanic": "hispanic_or_latino", "orientation": "sexual_orientation"}.get(intent, intent)
    if intent == "gender" and q.has("identity|identify"):
        key = "gender_identity"
    if intent == "orientation" and q.has("transgender"):
        key = "transgender"
    elif intent == "orientation" and not q.has("sexual orientation"):
        return None
    if intent == "gender" and q.has("transgender|orientation|pronouns?"):
        return None
    value = str(eeo.get({"gender_identity": "gender", "transgender": "other_voluntary"}.get(key, key)) or "").strip()
    if not value or (key == "transgender" and not legal._DECLINE.fullmatch(norm(value))):
        return None
    if q.options:
        pick = legal._identity(key, value, eeo, q.options)
        if pick is None and key == "gender_identity" and not any(re.search(r"\b(?:cis\w*|trans\w*|two spirit)\b", norm(o)) for o in q.options):
            pick = legal._identity("gender", value, eeo, q.options)
        return [pick] if pick and q.kind == "checkbox" else pick
    return value if q.kind in _TEXT and key not in ("race", "gender_identity", "transgender") else None


def _study(intent: str, q: _Q):
    school = q.school
    asked = meaning._levels_in(q.text)
    if q.has("high school|previous|second|other degree") and intent not in ("degree_done", "degree_highest", "gpa_other_degree"):
        return None
    if intent in ("school", "major", "degree_now", "degree_and_major", "graduation") \
            and (not school or (asked and q.level not in asked)):
        return None
    degree, major = str(school.get("degree") or ""), q.get("What is your major")
    if intent == "school":
        if (q.level == "bachelor" and re.search(r"(?<!under )\bgraduate\b(?! from)|\bpost ?grad\w*", q.text)) or q.has("did you|graduated|completed|high school"):
            return None   # another degree's school
        names = [str(n) for n in (school.get("school"), *(school.get("aliases") or [])) if n]
        if not names:
            return None
        if not q.options:
            return q.put(names[0])
        picks = {p if isinstance(p, str) else p[0] for n in names if (p := q.put(n))}
        pick = picks.pop() if len(picks) == 1 else None
        return [pick] if pick and q.kind == "checkbox" else pick
    if intent == "school_country":
        country = q.mine(intent)
        if not country:
            return None
        us = legal._is_us_name(country) is True
        if _US_NAMED.search(q.raw) and not rules._NON_US.search(q.raw) and not q.has("or"):
            return q.yn(us)
        if q.options:
            return q.one(lambda n: n == norm(country) or (us and legal._is_us_name(n) is True))
        return q.put(country) if q.has("(?:which|what) country") else None
    if intent == "major":
        return None if q.has("minor") else q.put(major)
    if intent == "minor":
        return q.put(q.mine(intent))
    if intent == "degree_and_major":
        return q.put(degree) if major and norm(major) in norm(degree) else None
    if intent == "degree_now":
        return _degree(q, q.level, degree)
    if intent == "degree_done":
        said = q.get("What is the highest degree you have COMPLETED")
        if norm(said).startswith("high school"):
            return q.one(lambda n: bool(re.fullmatch(r"high school(?: diploma)?(?: (?:or )?(?:equivalent|ged))*", n))) if q.options else q.put(said)
        levels = meaning._levels_in(norm(said))
        return _degree(q, levels.pop(), said) if len(levels) == 1 else None
    if intent == "degree_highest":
        said = q.get('What should "highest education" say')
        levels = meaning._levels_in(norm(said))
        return _degree(q, levels.pop(), said) if len(levels) == 1 else None
    if intent == "graduation":
        return _graduation(q)
    if intent == "study_year":
        return q.put(q.mine(intent))
    if intent == "enrolled":
        return None if asked and q.level not in asked else q.yn(q.flag("Are you currently enrolled"))
    if intent in ("enrolled_bachelor", "enrolled_graduate"):
        if not school or q.level not in meaning._LEVELS or q.flag("Are you currently enrolled") is not True:
            return None
        group = {"bachelor"} if intent == "enrolled_bachelor" else {"master", "phd"}
        return q.yn(q.level in (asked or group))
    if intent == "studies_field":
        studies = norm(f"{degree} {major}")
        named = [s for s in ("computer science", "computer engineering", "software engineering", "cybersecurity", "data science",
                             "electrical engineering", "mathematics", "information technology") if q.has(s)]
        if not school or (asked and q.level not in asked) or not any(s in studies for s in named) or q.has("and|both|minor|completed"):
            return None
        return q.yn(True)
    if intent == "enrolled_later":
        return _enrolled_later(q)
    if intent == "degree_has":
        return _has_degree(q)
    if intent == "school_credit":
        return None if q.has("understand|acknowledge|aware") else q.yn(q.fact(intent))
    return None


_LEVEL_ASKED = {"high school": r"high school|ged|secondary school", "associate": r"associate s?(?: degree)?", "bachelor": r"bachelor\w*|undergraduate degree|b ?s|b ?a|4 year degree|four year degree",
                "master": r"master s?|masters|mba|m ?s", "phd": r"ph ?d|doctora\w*|doctor\w*", "jd": r"j ?d|juris\w*|law degree", "md": r"m ?d|medical degree"}


def _has_degree(q: _Q):
    """"Do you have a bachelor's degree (in ...)?": yes only for a finished one in a named field, no when none of that level is finished."""
    if q.has("or (?:equivalent|relevant|related|comparable) (?:\\w+ ){0,2}experience|in progress|pursuing|working towards?|enrolled|expected|will|by|and|minor|high(?:er|est)|years?"):
        return None
    asked = {k for k, words in _LEVEL_ASKED.items() if q.has(words)}
    asked -= {"phd"} if asked & {"jd", "md"} else set()   # "Juris Doctor", "Doctor of Medicine"
    done = [e for e in q.p.get("education") or [] if e.get("expected") is False]
    levels = {config.degree_level(e) for e in done}
    said = norm(q.get("What is the highest degree you have COMPLETED"))
    if len(asked) != 1 or not said or not all(e.get("expected") in (True, False) for e in q.p.get("education") or []):
        return None
    level = asked.pop()
    if level == "high school":
        return q.yn(True) if said.startswith("high school") or levels else None
    if level not in levels:
        return q.yn(False) if said.startswith("high school") or levels else None
    fields = re.search(r"\b(?:in|of) (?!the\b)(.+)", q.asked)
    if not fields:
        return q.yn(True)
    mine = [norm(re.split(r"\b(?:in|of)\b", str(e.get("degree") or ""), maxsplit=1)[-1]) for e in done if config.degree_level(e) == level]
    return q.yn(True) if any(m and m in fields[1] for m in mine) else None


def _degree(q: _Q, level: str, name: str):
    """The plain option of that level, or the one that is the degree by name."""
    if level not in meaning._LEVELS or not name:
        return None
    if not q.options:
        return q.put(name)
    plain = q.one(lambda n: bool(re.fullmatch(rf"(?:{meaning._LEVELS[level]})(?: degree)?", n)))
    if plain:
        return plain
    from .forms import best_option
    pick = best_option(name, q.options)
    if not pick or meaning._levels_in(norm(pick)) - {level}:
        return None
    return [pick] if q.kind == "checkbox" else pick


def _graduation(q: _Q):
    if not (m := re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", str(q.school.get("end") or ""))):
        return None
    year, month = int(m[1]), int(m[2])
    name = list(_MONTHS)[month - 1].title()
    term = {4: "Spring", 5: "Spring", 7: "Summer", 8: "Summer", 11: "Fall", 12: "Fall"}.get(month)
    if q.has("month") and not q.has("year|date|when|term|semester|quarter"):
        if q.options:
            return q.one(lambda n: n in (norm(name), norm(name[:3]), str(month), f"{month:02d}"))
        return f"{month:02d}" if q.kind == "number" else q.put(name)
    if q.options:
        if str(year) in q.options:
            return q.put(str(year))
        spans = {o: _span(o) for o in q.options}
        if any(s is None and re.search(r"\d", o) for o, s in spans.items()):
            return None
        due = year * 12 + month
        return q.one(lambda n: any(norm(o) == n and s and s[0] <= due <= s[1] for o, s in spans.items()))
    if q.has("year") and not q.has("month|date|term|semester|quarter") or re.search(r"(?i)\(\s*yyyy\s*\)", q.raw):
        return q.put(str(year))
    if q.kind == "month":
        return f"{year}-{month:02d}"
    if q.kind not in _TEXT and q.kind != "combobox":
        return None
    if re.search(r"(?i)\bdd\b", q.raw):
        return None
    if re.search(r"(?i)\bmm ?/ ?yyyy\b", q.raw):
        return f"{month:02d}/{year}"
    if q.has("term|semester|quarter"):
        return f"{term} {year}" if term else None
    return f"{name} {year}"


def _graduation_range(q: _Q):
    if not (m := re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", str(q.school.get("end") or ""))) or _NEG.search(q.text) or q.raw.count("?") > 1:
        return None
    due = int(m[1]) * 12 + int(m[2])
    low = re.sub(r"[–—]", "-", q.raw.lower())
    phrase = (rf"(?:between |before |by |after |prior to )?{_ATOM}(?: *(?:-|to|and|through|or) *{_ATOM})*"
              r"(?: or (?:later|earlier|before|after))?")
    found = re.findall(phrase, low)
    if len(found) != 1:
        return None
    rest = set(norm(re.sub(phrase, " ", low)).split())
    if not rest <= set(("are you do will expect expected expecting to graduate graduating graduation date your is in a an the anticipated of from "
                        "with scheduled planning on have " + _LEVEL_WORDS).split()):
        return None
    if (asked := meaning._levels_in(q.text)) and q.level not in asked:
        return None
    part = found[0]
    joined = re.fullmatch(rf"between ({_ATOM}) *(?:-|to|and) *({_ATOM})", part) or re.fullmatch(rf"({_ATOM}) *(?:-|to|through) *({_ATOM})", part)
    if joined:
        spans = [_span(f"{joined[1]} to {joined[2]}")]
    elif " or " in part and not re.search(r"or (later|earlier|before|after)$", part):
        spans = [_span(a) for a in part.split(" or ")]
    else:
        if re.match(r"(before|after|prior to) ", part) and (edge := _span(part.split(" ", 2)[-1] if part.startswith("prior") else
                                                                             part.split(" ", 1)[1])) and edge[0] <= due <= edge[1]:
            return None   # "before May 2028" for an applicant who fits it
        spans = [_span(part)]
    if not all(spans):
        return None
    return q.yn(any(a <= due <= b for a, b in spans))


def _enrolled_later(q: _Q):
    end = re.fullmatch(r"(20\d\d)-(\d\d)", str(q.school.get("end") or ""))
    years = [int(y) for y in re.findall(r"20\d\d", str(q.p.get("availability") or ""))]
    if not end or not years or not q.has("return\\w*|after|during|remaining|continu\\w+|enrolled"):
        return None
    span = meaning._span(q.p)
    over = span[1] if span else max(years) * 12 + 12
    due = int(end[1]) * 12 + int(end[2])
    return q.yn(True) if due > over else None


def _gpa(intent: str, q: _Q):
    entry = q.school
    asked = meaning._levels_in(q.text)
    if intent == "gpa_other_degree" or (asked and q.level not in asked):
        hits = [e for e in q.p.get("education") or [] if config.degree_level(e) in asked]
        entry = hits[0] if len(asked) == 1 and len(hits) == 1 else {}
    elif q.has("high school|major"):
        return None
    m = re.fullmatch(r"(\d(?:\.\d+)?) ?/ ?(\d(?:\.\d+)?)", str(entry.get("gpa") or "").strip())
    scale = m[2] if m else q.mine("gpa_scale") if intent == "gpa_scale" else ""
    named = re.findall(r"(\d+(?:\.\d+)?) (?:point )?scale|out of (\d+(?:\.\d+)?)|scale of (\d+(?:\.\d+)?)", q.raw.lower())
    if intent == "gpa_scale":
        if not scale or not re.fullmatch(r"\d+(\.\d+)?", scale):
            return None
        if q.options:
            return q.one(lambda n: bool(re.fullmatch(rf"{int(float(scale))}(?: 0+)?(?: (?:point )?scale)?", n)))
        return f"{float(scale):.1f}"
    if not m or any(float(next(x for x in n if x)) != float(scale) for n in named):
        return None
    if intent in ("gpa", "gpa_other_degree"):
        spans = {o: [float(x) for x in re.findall(r"\d\.\d+|\b\d\b", o)] for o in q.options}
        if q.options and (hits := [o for o, s in spans.items() if len(s) == 2 and s[0] <= float(m[1]) <= s[1]]):
            return q.one(lambda n: n == norm(hits[0])) if len(hits) == 1 else None
        return q.put(m[1])
    need = re.findall(r"(?<![\d.])([0-4]\.\d+)(?![\d.])(?!\s*(?:point )?scale)", re.sub(r"(out of|scale of) [\d.]+", " ", q.raw.lower()))
    words = set(re.sub(r"\d+", " ", q.text).split())
    if len(need) != 1 or not words <= set(("do you have is your a an the of at least or higher above greater better minimum min gpa grade point average "
                                           "cumulative overall current on out scale currently " + _LEVEL_WORDS).split()) \
            or not q.has("at least|or higher|or above|or greater|or better|minimum|min"):
        return None
    return q.yn(float(m[1]) >= float(need[0]))


def _time(intent: str, q: _Q):
    if intent == "graduation_range":
        return _graduation_range(q)
    if intent == "dates_ok":
        span = meaning._span(q.p)
        if q.options and span:   # "I am available May 17 to August 6", one choice per period
            whole = {}
            for o in q.options:
                ends = re.findall(rf"\b({'|'.join(_MONTHS)})\b(?: \d{{1,2}})?(?: (20\d\d))?", norm(o))
                year = next((int(y) for _, y in ends if y), None) or next((int(y) for y in re.findall(r"20\d\d", q.raw)), None)
                if len(ends) == 2 and year:
                    whole[o] = span[0] <= year * 12 + _MONTHS[ends[0][0]] and year * 12 + _MONTHS[ends[1][0]] <= span[1]
            if whole and not any(norm(o).split(" ")[0] == "yes" for o in q.options):
                hits = [o for o, fits in whole.items() if fits]
                return (hits if q.kind == "checkbox" else hits[0]) if len(hits) == 1 else None
        low = re.sub(r"[–—]", "-", q.raw.lower())
        phrase = rf"(?:{_M})\b(?: 20\d\d)? *(?:-|to|through|until) *(?:{_M})\b,? *20\d\d"
        found = re.findall(phrase, low)
        rest = set(norm(re.sub(phrase, " ", low)).split())
        if not span or len(found) != 1 or not rest <= set(("are you can will be able available to work from the during this internship full dates "
                                                           "of between and for our program in summer fall spring winter commit").split()):
            return None
        want = _span(found[0])
        return q.yn(True) if want and span[0] <= want[0] and want[1] <= span[1] else None
    if intent == "weeks_ok":
        ask = "How many weeks or months are you available"
        saved = next((a for k, a in meaning._setup() if k.startswith(ask)), "")
        if not saved or q.get(ask) != saved:
            return None
        return q.yn(True) if meaning._weeks_ok(q.raw, q.p) else None
    if intent == "fulltime_ok":
        numbers = [int(n) for n in re.findall(r"\d+", q.text)]
        words = set(re.sub(r"\d+", " ", q.text).split())
        if any(n > 40 for n in numbers) or not words <= set(
                ("are you can will be able available to work full time fulltime hours per a week weekly for the this during internship "
                 "duration of at least commit summer program or your do").split()):
            return None
        can = q.fact(intent)
        return q.yn(True) if can else None
    if intent == "shifts":
        if re.search(r"(?i)\bmandatory\b|\b\d+ hours\b", q.raw) or q.has("lift\\w*|pounds|lbs|stand\\w*|physical\\w*|outdoors?|heights?|climb\\w*|noise|weather|on ?call|mandatory|\\d+ hours"):
            return None
        return q.yn(q.flag("Can you work flexible hours or shifts")) if q.has("shifts?|weekends?|evenings?|nights?|overtime|holidays?|hours|schedule|time ?zones?|monday") else None
    if intent == "notice_period":
        said = q.get("What is your notice period")
        if norm(said) in ("none", "no", "0", "n a", "immediate", "immediately") and q.options:
            return q.one(lambda n: bool(re.fullmatch(r"(?:available )?immediate(?:ly)?(?: joiner| start)?|none|no notice(?: period)?|0(?: days| weeks)?|not applicable|n a", n)))
        return q.put(said)
    if intent == "time_zone":
        return _time_zone(q)
    if intent == "hours":
        return q.put(q.mine(intent) or ("40" if q.fact("fulltime_ok") else ""))
    if intent == "start_date":
        if q.has("graduat\\w+|full time (?:job|role|position)"):
            return None
        said = q.get("When can you start the internship")
        said = _dated(said, q)
        return said if q.kind == "date" else q.put(said)
    if intent == "end_date":
        said = q.get("What is the latest date you could work until")
        said = _dated(said, q)
        return said if q.kind == "date" else q.put(said)
    if intent == "work_dates":
        if q.has("weekly|each day|every day|per day|days of the week|times?|hours"):
            return None   # the days and hours of a week, not the months
        said = str(q.p.get("availability") or "").strip()
        return said or None if q.kind in _TEXT and not q.options else None
    if intent == "season":
        mine = norm(q.p.get("availability"))
        season = [s for s in ("summer", "fall", "spring", "winter") if re.search(rf"\b{s}\b", mine)]
        years = set(re.findall(r"20\d\d", mine))
        if len(season) != 1 or len(years) != 1:
            return None
        year = years.pop()
        if q.options:
            return q.one(lambda n: n == season[0] or n.startswith(f"{season[0]} {year}"))
        return q.put(f"{season[0].title()} {year}")
    if intent == "fulltime_after":
        return q.put(q.get("When could you start full-time work after graduating"))
    if intent == "deadlines":
        said = q.get("Do you have other offers or deadlines")
        if _OPEN.match(q.asked):
            return None   # "What stage are you at with other companies?"
        if norm(said) in ("no", "none"):
            return q.yn(False) if q.options or q.kind == "checkbox_single" else said if q.kind in _TEXT else None
        return None
    if intent == "today":
        if q.has("birth|start|end|graduat\\w+|available"):
            return None
        if q.kind == "date":
            return date.today().isoformat()
        if q.kind == "text" and re.search(r"(?i)\bmm ?/ ?dd ?/ ?yyyy\b", q.raw):
            return date.today().strftime("%m/%d/%Y")
    return None


def _time_zone(q: _Q):
    mine, named = reading.time_zone(q.address), reading.zones_in(q.asked)
    if q.has("hours|overlap|shifts?|align|support|work in|working in"):
        return q.yn(q.flag("Can you work flexible hours or shifts"))
    if not mine or q.has("will|during|office|company|willing|move|moving|relocat\\w*|open to|outside|other than"):
        return None
    if named and not _OPEN.match(q.asked):
        return q.yn(mine in named)
    if q.options:
        return q.one(lambda n: reading.zones_in(n) == {mine})
    return f"{mine.title()} Time ({mine[0].upper()}T)" if q.kind in _TEXT or q.kind == "combobox" else None


# ---- places: the model says it is about a place, reading.py says what exactly ---------------------------------------------
def _stance(option: str) -> str:
    """What a described choice says: "local", "will" (move), "away", "no", or "" for a plain yes, no or a place."""
    n = norm(option)
    move = re.search(r"\b(?:relocat\w*|move|moving)\b", n)
    if re.search(r"\b(?:not|unable|cannot|can t|never|don t want)\b(?: \w+){0,4} (?:willing|open|able|relocat\w*|move|moving|be on ?site|work)\b|\bremote\b", n):
        return "no"
    if move:
        return "will"
    if re.search(r"\b(?:not|don t|outside)\b(?: \w+){0,3} (?:local|live|located|based|reside|in|of)\b", n):
        return "away"
    return "local" if re.search(r"\b(?:i|already|currently|am)\b(?: \w+){0,3} (?:live|local|located|based|reside|in the|within)\b|\bwithin commut\w+", n) else ""


def _somewhere(q: _Q) -> bool | None:
    """Does the applicant live where the question means: at the places it names, else where the job is."""
    text = reading.place_text(q.raw)
    if not any(reading._named(text)) and not reading.foreign(text) and not _US_NAMED.search(text):
        if not q.has("job|role|position|locations?|offices?|hubs?|here|local|on ?site"):
            return None
        try:
            text = "; ".join(json.loads(q.row["locations"] or "[]")) + " area"
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    return reading.lives(text, q.address)


def _place(intent: str, q: _Q):
    move = {"yes": True, "no": False}.get(norm((q.p.get("defaults") or {}).get("willing_to_relocate")))
    office = q.flag("Can you work on site or in the office")
    if q.kind == "checkbox_single" or reading.asks(q.raw) > 1 and not re.search(r"\?\s*(?:if not|or)\b", q.core.lower()) or q.has("own expense|at your|without (?:any )?relocation") \
            or any(re.search(r"\bown expense\b", norm(o)) for o in q.options) or re.search(rf"(?i)\b(?:{_M})\b\.?,? *(?:of )?20\d\d", q.raw) \
            or (not q.options and reading.asks(q.raw) > 1):
        return None   # also "from January 2027, on site": the dates would go unread
    here = _somewhere(q)
    stance = {o: _stance(o) for o in q.options}
    if set(stance.values()) & {"will", "away"}:   # "I live there", "I would move", "neither"
        order = ["local"] if here is True else ["will", *(["away"] if "will" not in stance.values() else [])] if here is False and move is True else ["no"] if here is False and move is False else []
        for want in order:
            hits = [o for o, s in stance.items() if s == want]
            if len(hits) == 1:
                return hits if q.kind == "checkbox" else hits[0]
        if here is None or not {"yes", "no"} <= {norm(o) for o in q.options}:
            return None
    ask = reading.place_ask(q.raw)
    if not ask and not q.options and not _OPEN.match(q.asked) and reading._MUST_MOVE.search(q.asked):
        return None   # "Are you based there, or would you need to relocate?", in a box
    if _OPEN.match(q.asked) or not ask:
        return _which_place(intent, q, move)
    if q.options and not any(norm(o).split(" ")[0] in ("yes", "no") for o in q.options):
        return _which_place(intent, q, move)
    if ask in ("live", "live_or_move") and q.options and (mine := legal._address({**q.field, "options": q.options}, q.p, "state")):
        return [mine] if q.kind == "checkbox" else mine   # "one of these states?", with the states as choices
    if ask == "live":
        return q.yn(here if here is not True or not re.search(r"\band (?!or\b)(?:\w+ )?(?:available|willing|able|can|will|understand)", q.asked) else None, read=True)
    if ask == "live_and_office":
        return q.yn(False if here is False else True if here and office else None, read=True)
    if ask == "live_or_move" and here is not True and reading.foreign(where := reading.place_text(q.raw)) and not any(reading._named(where)):
        return None   # moving abroad isn't what setup's "yes" is about
    if ask == "live_or_move":
        return q.yn(True if here or move else False if here is False and move is False else None, read=True)
    text = reading.place_text(q.raw)
    towns = any(reading._named(text))
    if reading.foreign(text) and not towns and not _US_NAMED.search(text) and ask == "office":
        return q.yn(False if norm(q.mine("auth_elsewhere")) in ("none", "no") and q.only_us() else None, read=True)   # may not work there
    if (reading.foreign(text) and not (towns and q.has("or"))) or not (towns or meaning._in_us(q.row)):
        return None   # outside the U.S.
    if ask == "must_move":
        return q.yn(True if here is False and move else False if here else None, read=True)
    if ask == "move":
        return q.yn(move, read=True) if move is not None else None
    return q.yn(office if office is False or here or move else None, read=True)


_ANYWHERE = re.compile(r"\b(?:any ?where|any(?: location| office)?|all(?: locations)?|everywhere)\b")


def _which_place(intent: str, q: _Q, move: bool | None):
    """An open question: where the applicant lives, in the parts it asks for, or which of the listed places suit."""
    a = q.address
    get = lambda k: str(a.get(k) or "").strip()  # noqa: E731
    lives = reading._LIVE.search(q.asked) and not reading._LATER.search(q.asked)
    if q.options:
        usable = [o for o in q.options if any(reading._named(o)) and not reading.foreign(o)]
        none = [o for o in q.options if re.fullmatch(r"none(?: of (?:the above|these|them))?|other|not applicable|n a", norm(o))]
        if usable and q.has("which|select|following") and lives and len(usable) + len(none) + sum(map(reading.foreign, q.options)) == len(q.options) \
                and not all(legal._state_names(o)[1] for o in usable):
            near = {o: reading.lives(f"{o} area" if q.has("miles?|near|commut\\w*|area") else o, a) for o in usable}
            hits = [o for o, v in near.items() if v] or (none if all(v is False for v in near.values()) else [])
            return (hits if q.kind == "checkbox" else hits[0]) if len(hits) == 1 else None
        open_to = _ANYWHERE.search(norm(q.get("Which locations are you open to")))
        if not lives and open_to and move and intent in ("location_choice", "onsite_ok", "local_or_relocate", "relocate_ok"):
            if q.kind == "checkbox" and q.has("open to|willing|would you|able to"):
                return usable if usable and len(usable) + len(none) + sum(map(reading.foreign, q.options)) == len(q.options) else None
            return q.one(lambda n: bool(re.fullmatch(r"(?:i have )?no preference|any(?: location| office| of (?:the above|these))?|open to (?:any|all)(?: locations?| offices?)?|either|flexible", n)))
    elif intent == "location_choice" and not lives and (reading._LATER.search(q.asked) or len(q.text.split()) > 3 or q.has("prefer\\w*")):
        said = q.get("Which locations are you open to")
        return said or None if q.kind in _TEXT and not reading._LATER.search(q.asked) and q.has("which|prefer\\w*|open to|willing|interested|choice|consider") and not q.has("current\\w*") else None
    if intent == "in_us" and _US_NAMED.search(q.core) and not reading.foreign(q.core) and not _OPEN.match(q.asked):
        us = legal._is_us_name(get("country")) if get("country") else None
        return q.yn(us) if us is True or (us is False and not q.has("will|during")) else None
    if intent == "location_choice" and q.options and not lives or reading._LATER.search(q.asked) or q.has("will|intend|plan\\w*|anticipat\\w*|prefer\\w*|birth|school|university|emergency|previous|"
            "citizen\\w*|origin|e ?mail|ip|open to|apply\\w*|employer|company|how long") or (q.has("work\\w*|job|office|role|position") and not lives and not q.has("current work\\w* location")):
        return None
    if (reading._US.search(q.core) and q.has("outside")) or q.has("time ?zones?"):
        return None
    city, state, country, code = q.has("city|cities|town|municipality"), q.has("states?|provinces?"), q.has("countr\\w+"), q.has("zip(?: ?code)?|postal|postcode")
    if not (city or state or country or code):
        if not (lives or q.has("location|where|based|located")):
            return None
        names = [norm(o) for o in q.options]
        country = any(legal._is_us_name(n) is True for n in names)
        state = not country and sum(bool(legal._state_names(n)[1]) for n in names) >= 5
        if not (country or state):
            city = state = True
    if q.options:
        if country and not (city or state or code):
            us = legal._is_us_name(get("country")) is True
            return q.one(lambda n: n == norm(get("country")) or (us and legal._is_us_name(re.sub(r"\s*\+?\s*1$", "", n)) is True))
        key = "zip code" if code and not (city or state) else "current location" if city and state else "city" if city else "state" if state and not country and not code else ""
        pick = legal._address({**q.field, "options": q.options}, q.p, key) if key else None
        return [pick] if pick and q.kind == "checkbox" else pick
    if q.kind not in _TEXT and not (q.kind == "combobox" or (q.kind == "number" and code and not city)):
        return None
    parts = [get(k) for k, wanted in (("city", city), ("state", state), ("country", country)) if wanted]
    if not all(parts) or (code and not get("zip")):
        return None
    return " ".join(x for x in (", ".join(parts), get("zip") if code else "") if x) or None


def _place_and_job(intent: str, q: _Q):
    if intent in ("travel_ok", "transport", "drivers_license"):
        if not meaning._in_us(q.row) or rules._NON_US.search(q.raw) or rules._NON_US_CITY.search(q.raw):
            return None
        if intent == "travel_ok":
            most = re.search(r"\d+", q.get("How much travel would you accept"))
            asked = [int(n) for n in re.findall(r"(\d+) ?(?:%|percent)", q.raw.lower())]
            if q.has("international\\w*|abroad|overseas|passport|own (?:car|vehicle)|weeks?|nights?") or (asked and not most):
                return None
            if asked and max(asked) > int(most[0]):
                return q.yn(False) if min(asked) > int(most[0]) and not q.has("up to") else None
            return q.yn(q.flag("Are you willing to travel"))
        if intent == "transport":
            return q.yn(q.flag("Do you have reliable transportation"))
        return None if q.has("commercial|cdl|clean|record|vehicle|car|insurance|insured|own") else q.yn(q.flag("Do you have a valid driver"))
    if intent == "remote_ok":
        return None if q.has("from (?:outside|abroad)|countr\\w+|only") else q.yn(q.fact(intent))
    if intent == "living_during":
        said = q.mine(intent)
        if q.has("city|state|town|province|country") and not any(reading._named(said)):
            return None   # "near the job" names no city
        return said or None if q.kind in _TEXT and not q.options else None
    if intent == "pay_expected":
        said = q.get(meaning._PAY_ASK)
        if not re.search(r"\d", said) and re.search(r"(?i)\b(?:numeric\w*|numbers?|figures?|exact|specific|digits?|not (?:say|write|enter|put|use|accept\w*))\b", q.raw):
            return None   # "please enter a number"
        if not said or len(said) > 60 or q.options or q.has("current(?! (?:salary |pay |compensation )?expect\\w*)|previous|last|minimum") or q.kind not in (*_TEXT, "number"):
            return None
        if number := re.fullmatch(r"\$?([\d,]+)(?:\.\d+)?", said):
            amount = int(number[1].replace(",", "") or 0)
            if (q.has("annual|yearly") and amount < 1000) or (q.has("hourly|hour") and amount >= 1000):
                return None
            return number[1].replace(",", "") if q.kind == "number" else said
        return said if q.kind in _TEXT else None
    if intent == "pay_ok":
        return q.yn(q.flag("Does the pay range in the posting work for you"))
    if intent == "employer_now":
        now, last = q.get("Who is your current employer"), q.get("Who is your most recent employer")
        if q.has("most recent|last|previous"):
            none_now = norm(now) in ("", "n a", "na", "none")
            return q.put(last) if not q.has("current") or none_now or norm(now) == norm(last) else None
        return q.put(now)
    if intent == "title_now":
        if q.has("current|present") and not q.has("recent|last|latest|previous") and norm(q.get("Who is your current employer")) in ("n a", "na", "none"):
            return "N/A" if q.kind in _TEXT else None
        return q.put(q.mine(intent))
    if intent == "contact_employer":
        return None if q.has("references?") else q.yn(q.fact(intent))
    if intent == "internships_count":
        said = q.mine(intent)
        if not re.fullmatch(r"\d{1,2}", said):
            return None
        if q.has("have you (?:ever )?(?:had|completed|done|held)|do you have (?:any )?(?:prior|previous|past)") and not q.has("how many|number") and not re.search(r"\d", q.text):
            return q.yn(int(said) > 0)
        return q.put(said)
    if intent == "languages":
        return _languages(q)
    if intent == "heard":
        said = str((q.p.get("defaults") or {}).get("how_did_you_hear") or "").strip()
        if not said or not q.options:
            return q.put(said)
        pick = meaning._heard_option(q.options, said)
        return [pick] if pick and q.kind == "checkbox" else pick
    if intent == "heard_details":
        return q.put(q.mine(intent))
    return None


def _certified(intent: str, q: _Q):
    """"Do you hold a CPA?": from the setup question about certifications. Never about experience, and no "no" once setup lists some."""
    said = q.get("Which certifications")
    if not said or q.has("licen[sc]\\w*|experience|years?|willing|obtain|clearance|driving|degree|skills?|training|able to|eligible|study\\w*|pursuing"):
        return None
    if norm(said) in ("none", "no", "n a"):
        if not q.options or any(norm(o).split(" ")[0] in ("yes", "no") for o in q.options):
            return "None" if not q.options and _OPEN.match(q.asked) else q.yn(False)
        return q.one(lambda n: bool(re.fullmatch(r"none(?: of (?:the above|these|them))?|n a|not applicable", n)))
    mine = [norm(x) for x in re.split(r"[,;]", said) if norm(x)]
    return q.yn(True) if any(re.search(rf"(?<!\w){re.escape(m)}(?!\w)", q.text) for m in mine) and not q.has("and") else None


_TONGUES = ("english spanish french german portuguese italian dutch russian ukrainian polish arabic hebrew hindi urdu bengali punjabi tamil telugu mandarin cantonese chinese japanese korean "
            "vietnamese thai tagalog indonesian malay turkish persian farsi greek swedish norwegian danish finnish czech hungarian romanian swahili").split()


def _languages(q: _Q):
    said = q.mine("languages")
    fluent = [norm(x) for x in re.split(r"[,;]| and ", said) if norm(x)]
    also = {t for t in _TONGUES if re.search(rf"\b{t}\b", norm(q.get("Which languages do you speak, and how well")))} - set(fluent)
    if fluent and {"mandarin", "cantonese", "chinese"} & (set(fluent) | also):
        also |= {"mandarin", "cantonese", "chinese"} - set(fluent)
    if fluent and not q.has("programming|coding|sign"):
        named = [t for t in _TONGUES if t in q.asked.split()]
        if named and not _OPEN.match(q.asked) and not set(named) & (also | set(fluent)):
            return q.yn(False)   # not one setup lists at all, however well it is asked for
        if q.has("native|mother tongue|write|written"):
            return None
        if len(named) == 1 and named[0] in fluent and q.options and _OPEN.match(q.asked):
            return q.one(lambda n: bool(re.fullmatch(r"(?:fully )?fluent(?: or native)?|(?:native or )?fluent", n)))
        if q.kind == "checkbox" and q.options:
            listed = {o: {t for t in _TONGUES if re.search(rf"\b{t}\b", norm(o))} for o in q.options}
            listed = {o: t - {"chinese"} if len(t) > 1 else t for o, t in listed.items()}   # "Mandarin Chinese"
            if any(len(t) > 1 or t & also for t in listed.values()):
                return None
            picks = [o for o, t in listed.items() if t & set(fluent)]
            none = [o for o, t in listed.items() if not t and re.match(r"(?:none|not applicable|n a)\b", norm(o))]
            return picks or (none if len(none) == 1 else None)
        if named and not _OPEN.match(q.asked) and not set(named) & also:
            have = [t in fluent for t in named]
            if all(have) or not any(have):
                return q.yn(have[0])
            return q.yn(q.has("or")) if q.has("or") != q.has("and") else None
    if not fluent:
        return q.put(q.get("Which languages do you speak, and how well")) if not q.options else None
    if q.options:
        if q.kind == "checkbox":
            picks = [o for o in q.options if norm(o) in fluent]
            return picks if len(picks) == len(fluent) else None
        if any(norm(o).startswith(("yes", "no")) for o in q.options):
            return _speaks(q, fluent)
        return q.put(said) if len(fluent) == 1 else None
    return _speaks(q, fluent) if q.has("do you|are you|can you") and not q.has("what|which") else q.put(said)


def _speaks(q: _Q, fluent: list[str]):
    """Only ever "Yes", for one language setup calls fluent."""
    named = [x for x in fluent if q.has(re.escape(x))]
    if len(named) != 1 or q.has("and|or|native|mother tongue|write|written"):
        return None
    return q.yn(True)


def _boxes(intent: str, q: _Q):
    field = {**q.field, "options": q.options, "label": q.raw}
    accept = (config.settings().get("applying") or {}).get("accept_policies") is True
    if intent in ("texts", "marketing"):
        if q.kind in ("checkbox", "checkbox_single") and not field.get("required"):
            return None
        if q.kind in _TEXT:
            return "No" if field.get("required") and not q.has("or|prefer\\w*") else None   # "text or email?"
        return legal._pick(field, False) or (q._said_again(False) if q.kind in _CHOICE - {"checkbox"} and not _TELLS.search(q.text) else None)
    if intent == "recording":
        return q.yn(q.fact(intent))
    if not accept:
        return None
    if intent == "policy_agree":
        plain = re.sub(r"(?i)^have you read and (?:do you )?(?=(?:agree|accept|understand|acknowledge)\b)", "I have read and ", q.raw)
        return legal.policy_agreement({**field, "label": re.sub(r"(?i)\bdata transfer\b", "personal data transfer", plain)}, q.p, q.said)
    if intent == "electronic_records":
        return legal.electronic_records(field, q.p)
    if intent == "calls":
        return legal.consent_answer(field, q.company) if legal._CALLS.search(q.text) else None
    if intent in ("truthful", "other_jobs") and (pick := legal.consent_answer(field, q.company)) is not None:
        wanted = legal._TRUE if intent == "truthful" else legal._OTHER_JOBS
        return pick if wanted.search(q.text) else None
    return None if intent == "other_jobs" else _acknowledge(q, field)


def _acknowledge(q: _Q, field: dict):
    """A plain "I understand" about the job or the process: nothing in it about the applicant, nothing promised."""
    rest, facts = legal.riders(q.raw, q.p, q.said)
    every = [rest, *(o for o in map(norm, q.options) if not re.search(r"\b(not|no|decline|disagree)\b", o))]
    if facts or legal.HOLD(q.raw, q.options) or legal.categories(q.raw, q.options) - {"consent"} \
            or any(p.search(t) for t in every for p in (legal._ABOUT_ME, legal._ABOUT_MINE, legal._PLEDGE)) \
            or not q.has("agree|acknowledge|understand|confirm|certify|attest|accept|aware") \
            or q.has("background|credit|drug|compete|arbitrat\\w+|salary|compensation|pay|deduct\\w*|fees?|sponsor\\w*|visas?|waive\\w*|did you|have you|do you (?:use|have)"):
        return None
    if q.kind == "checkbox_single":
        return True
    if q.kind not in _CHOICE:
        return None
    hits = [o for o in q.options if re.fullmatch(r"(?:yes )?i (?:agree|acknowledge|understand)|yes", norm(o))]
    if len(hits) != 1:
        return None
    return hits if q.kind == "checkbox" else hits[0]


_GROUPS = (
    (_right_to_work, "auth_us auth_us_any_employer auth_without_sponsor auth_elsewhere auth_proof sponsor_now sponsor_ever sponsor_future "
                     "sponsor_plain opt_cpt work_status sponsor_details"),
    (_citizenship, "us_citizen citizen_or_resident us_person export_license citizenship_country listed_country"),
    (_history, "clearance_held clearance_obtain clearance_applied worked_here works_here_now worked_other worked_government knows_employee "
               "referred referrer_name noncompete convicted fired debarred"),
    (_body, "adult minor_permit essential_functions accommodation screening_agree tobacco_vaccine"),
    (_who, "full_name preferred_name preferred_last_name other_names pronounce_name pronouns other_email linkedin github website"),
    (_home, "address zip"),
    (_place, "city city_state state country in_us commute local_or_relocate relocate_ok onsite_ok location_choice"),
    (_eeo, "gender race hispanic veteran disability orientation"),
    (_study, "school school_country major minor degree_now degree_and_major degree_done degree_highest graduation "
             "study_year enrolled enrolled_later enrolled_bachelor enrolled_graduate studies_field degree_has school_credit"),
    (_gpa, "gpa gpa_other_degree gpa_scale gpa_minimum"),
    (_time, "graduation_range start_date end_date work_dates dates_ok weeks_ok fulltime_ok hours season fulltime_after deadlines today shifts notice_period time_zone"),
    (_place_and_job, "living_during travel_ok transport drivers_license remote_ok "
                     "pay_expected pay_ok employer_now title_now contact_employer internships_count languages heard heard_details"),
    (_certified, "certification"),
    (_boxes, "policy_agree truthful other_jobs marketing texts calls recording ai_rules electronic_records job_facts"),
)
_HANDLERS = {name: handler for handler, names in _GROUPS for name in names.split()}


def _score(intent: str, q: _Q):
    said = q.mine("test_score")
    if not said or q.has("act|gre|gmat|lsat|toefl") or not q.has("sat"):
        return None
    return q.put(said)


_HANDLERS["test_score"] = _score


def _fits(q: _Q, value) -> bool:
    """The last check: whatever a rule said, only a value this field can take."""
    if q.kind == "checkbox_single":
        return value is True
    if isinstance(value, list):
        return q.kind == "checkbox" and bool(value) and all(v in q.options for v in value)
    if not isinstance(value, str) or not value or q.kind == "file":
        return False
    if q.options:
        return q.kind != "checkbox" and value in q.options
    if q.kind == "date":
        return bool(re.fullmatch(r"20\d\d-\d\d-\d\d", value))
    if q.kind == "number":
        return bool(re.fullmatch(r"\d+(\.\d+)?", value))
    return q.kind in (*_TEXT, "combobox", "email", "url", "month")


def answer(intent: str, field: dict, profile: dict, row, said: dict[str, str] | None = None) -> object | None:
    """The applicant's answer to a question of this meaning, in the field's own terms; None means ask."""
    if intent in UNANSWERABLE or intent not in _HANDLERS or intent not in INTENTS:
        return None
    q = _Q(field, profile, row, dict(meaning._setup()) if said is None else said)
    value = _HANDLERS[intent](intent, q)
    return value if _fits(q, value) else None
