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
_NEG = re.compile(r"\b(not|no|never|without|unless|except|nor|neither|outside|n t|cannot|unable|unwilling|refus(?:e|es|ed|ing)|lack(?:s|ing)?|declin(?:e|es|ed|ing))\b")
_OPEN = re.compile(r"(?:please )?(?:(?:in|for|from|to|at|by|on) )?(?:what|which|where|when|who|whom|whose|why|how|list|describe|explain|provide|specify|state|share)\b")
_TELLS = re.compile(r"\b(?:answer|select|choose|check|mark|respond) (?:yes|no)\b")   # "answer No if you do" could mean anything
_ADDS = re.compile(r"\b(?:but|however|except|although|only|looking|prefer\w*|unless|if|because|since|and)\b")
_CLAIMS = set("citizen resident permanent green card visa holder student opt cpt ead tn remote local subsidiary affiliate contractor intern".split())
_DENIES = {"not", "never", "don", "t", "none", "no", "nor"}
# a note that repeats what sponsorship is or who needs it: "Select yes if you will need us to sponsor a visa. Otherwise select no."
_VISA_NOTE = re.compile(r"""(?ix)(?<=[?.*])\s*(?:please\s+)?(?:select|answer|choose|check)\s+["“']?yes["”']?\s+if\s+you\s+(?:will\s+|would\s+)?(?:need|require)\b[^.?]*\bsponsor[^?]*?(?:\.|$)
    |(?<=[?.*])\s*if\s+you\s+are\s+(?:currently\s+)?(?:on|in|under)\s+(?:an?\s+)?(?:(?:h-?1b|f-?1|j-?1|l-?1|tn|e-?3|o-?1|opt|cpt|ead|stem|visa|or|and|similar|status|other|any)[\s,/]*)+(?:please\s+)?(?:you\s+should\s+)?(?:select|answer|choose|check)\s+["“']?yes["”']?\.?
    |(?<=[?.*])\s*(?:note:?\s+)?(?:candidates|applicants|students|individuals|those|anyone)\s+(?:who\s+are\s+)?(?:currently\s+)?(?:on|in|under|with|holding)\s+(?:an?\s+)?(?:h-?1b|f-?1|j-?1|l-?1|opt|cpt|student)\b[^.?]*?\bshould\s+(?:please\s+)?(?:respond|select|answer|choose|check)\s+["“']?yes["”']?\.?["”']?
    |(?<=[?.*])\s*candidates\s+(?:on|in)\s+f-?1\s+opt/cpt\s+status\s+should\s+answer\s+["“']?yes["”']?\s+to\s+question\s+\d+\s+when\s+they\b[^.?]*\.
    |(?<=[?.*])\s*candidates\s+eligible\s+to\s+renew\s+(?:employment|work)\s+authorization\s+without\b[^.?]*\bshould\s+answer\s+["“']?no["”']?(?:\s+to\s+question\s+\d+)?\.?
    |(?<=[?.*])\s*otherwise,?\s+(?:please\s+)?(?:select|answer|choose|check)\s+["“']?no["”']?\.?""")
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


def _month_said(said: str) -> str:
    """"2027-05" the way people write it: "May 2027"."""
    m = re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", said.strip())
    return f"{list(_MONTHS)[int(m[2]) - 1].title()} {m[1]}" if m else said


def _dated(said: str, q) -> str | None:
    """A saved date the way the box wants it: "05/17/2027" where it says MM/DD/YYYY. None when it wants a form the saved one can't take."""
    form = re.search(r"(?i)\b(mm|dd|yyyy)([/.-])(mm|dd)\2(dd|yyyy|yy)\b", q.raw)
    if not form and q.kind != "date":
        short = re.search(r"(?i)\bmm ?([/.-]) ?(yyyy|yy)\b", q.raw)
        if short and (re.search(r"(?i)\bdd\b", q.raw) or len(re.findall(r"(?i)\bmm\b", q.raw)) > 1 or q.has("degree|school|semester|previous|last|employer|job")):
            return None
        for style in ("%B %d, %Y", "%B %Y", "%Y-%m-%d", "%Y-%m") if short else ():
            try:
                return datetime.strptime(said.strip(), style).strftime(f"%m{short[1]}{'%Y' if len(short[2]) == 4 else '%y'}")   # "(MM/YYYY)"
            except ValueError:
                continue
        return None if short else _month_said(said)
    for style in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            day = datetime.strptime(said.strip(), style)
        except ValueError:
            continue
        if q.kind == "date":
            return day.date().isoformat()
        return day.strftime(form[2].join({"mm": "%m", "dd": "%d", "yyyy": "%Y", "yy": "%y"}[form[i].lower()] for i in (1, 3, 4)))
    return None


_HOURLY, _ASIAN = "What hourly pay do you expect", "Which group fits you"


_EARLIEST = "What is the earliest day you could start, when a form has a text box for it"


def _exact_dates(q) -> tuple[datetime, datetime] | None:
    """The first and last day of the internship, when setup gives days and not only months. Where the answer is typed in a text box,
    setup may allow an earlier first day."""
    typed = q.kind in _TEXT and not q.options and q.get(_EARLIEST)
    try:
        start, end = (datetime.strptime(d.strip(), "%B %d, %Y") for d in (typed or q.get("When can you start the internship"), q.get("What is the latest date you could work until")))
    except ValueError:
        return None
    return start, end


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
        if not isinstance(want, bool):
            return None
        if _TELLS.search(self.text) and not (read and want and re.search(r"\bif you (?:already |currently )*(?:live|reside|are (?:located|based))\b[^?]{0,60}\byes\b", self.text)):
            return None   # "if you live there already, choose yes" agrees with a yes; others could mean anything
        if not read and ((not neg_ok and _NEG.search(self.asked)) or self.text.startswith("if ") or reading.asks(self.raw) > 1):
            return None
        if self.kind == "checkbox_single":
            return True if want else None
        if sum(norm(o).startswith("other ") for o in self.options) > 1:
            return None   # "Yes", "No", "Other - Research", "Other - Job": which of them fits is more than a yes or no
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
        if rules._NON_US.search(self.core) or rules._NON_US_CITY.search(self.core):   # not the examples in brackets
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
    if not q.us_job() or _unknown_place(q):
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
        if need is False and q.resident() is True and _TELLS.search(q.text) and (plain := _VISA_NOTE.sub(" ", q.raw)) != q.raw:
            return _right_to_work(intent, _Q({**q.field, "label": plain}, q.p, q.row, q.said))   # the note only says who needs one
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
        if _BY_MARRIAGE.search(q.text) and q.resident() is True and need is False and not q.has("not|never|without|citizen\\w*|resident|green card"):
            return q.yn(False, read=True) if re.match(r"(?:is|are|do|does) (?:your|you)\b", q.text) else None   # a citizen or permanent resident works in their own right
        return _status(q)
    if intent == "sponsor_details":   # "which kind of sponsorship would you need?"
        if need is False and not q.options and q.kind in _TEXT and re.match(r"(?:do|will|would) you (?:\w+ ){0,6}(?:need|require)\b", q.asked) and not q.has("without|not|authori[sz]\\w*"):
            return "No"   # "Do you need sponsorship? If yes, which type?"
        return q.one(lambda n: bool(re.match(r"(?:none|not applicable|n a)\b", n))) if need is False and q.options else None
    return None


_WORK_IN = re.compile(r"\b(?i:work|works|working|employed|employment|job) (?:[a-z]+ )?(?i:in|within) (?i:the )?((?:[A-Z][\w.'-]*)(?: [A-Z][\w.'-]*)*)")
_ANY_PLACE = re.compile(r"(?i)(?:this|that|your|our|which|any|a|an|its|country|countries|location|state|city|job|role|position|region|area|office|place)\b")


def _unknown_place(q: _Q) -> bool:
    """"Right to work in Wales": a named place that isn't known to be in the U.S., in a question that doesn't name the U.S."""
    return not _US_NAMED.search(q.raw) and any(rules.us_sign(p) is not True and not _ANY_PLACE.match(p) and norm(p) != norm(q.company) for p in _WORK_IN.findall(q.raw))


def _abroad(q: _Q, kind: str):
    """The right to work outside the U.S.: citizenship there, or what setup says about other countries. Never assumed."""
    ours = [norm(c) for c in meaning._citizen_of(q.p) if legal._is_us_name(c) is False]
    said = q.mine("auth_elsewhere")
    others = [c for c in (norm(x) for x in re.split(r",|;| and ", said)) if c and c not in ("none", "no", "n a")]
    denied = [m[1] for c in others if (m := re.fullmatch(r"not in (?:the )?(.+)", c))]   # "Not in Canada": that country only
    others = [c for c in others if not c.startswith("not in ")]
    may = [*ours, *others]
    rest = q.raw
    for c in may:
        rest = re.sub(rf"(?i)\b{re.escape(c)}\b", " ", rest)
    named = [c for c in dict.fromkeys(may) if q.has(re.escape(c))]
    if named and not reading.foreign(rest):
        can = True
    elif not named and denied:
        left = q.raw
        for c in denied:
            left = re.sub(rf"(?i)\b{re.escape(c)}\b" + (r"|\bU\.?K\b\.?|\b(?:Great )?Britain\b" if c == "united kingdom" else ""), " ", left)
        if left == q.raw or reading.foreign(left) or rules._NON_US.search(left):
            return None
        can = False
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
    return words if q.kind in _TEXT and (q.has("status|citizenship") or re.fullmatch(r"what is your (?:current )?(?:u s )?work authori[sz]ation", q.text)) else None


_BESIDES = r"outside|other than|another|besides|additional|dual|second|any other|in addition"


_PAST = "ever|previous\\w*|former\\w*|formerly|past|used to|prior|last \\w+ years?|has been|have been|have worked|has worked|or have"


def _no_other_citizenship(q: _Q):
    """For someone who is only a U.S. citizen: dual citizenship or another nationality."""
    if not q.only_us() or q.has(_PAST) or q.has("parents?|spouse|family|born|birth|apply\\w*|applied|eligible|entitled|list|listed|following|not|resident of (?:the )?(?:us|u s|united states)"):
        return None
    if q.has("dual|(?:other|another|second|additional) (?:\\w+ ){0,2}(?:citizenships?|nationalit\\w+|countr\\w+)"):
        if q.text.startswith("if you are") and q.has("dual"):
            return "N/A" if q.kind in _TEXT and not q.options else None
        none = [o for o in q.options if re.fullmatch(r"(?:no )?(?:i )?(?:do not|don t) (?:currently )?(?:hold|have) (?:any |an )?(?:other|another|dual|second) (?:\w+ ){0,3}", norm(o) + " ")]
        if len(none) == 1:
            return none if q.kind == "checkbox" else none[0]
        return q.yn(False) if q.has("are you|do you") else None
    return None


def _citizenship(intent: str, q: _Q):
    if intent == "citizenship_country" and (said := _no_other_citizenship(q)) is not None:
        return said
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
        if _not_on_the_list(q, ours):
            return q.yn(False, read=True)
        lives_here = legal._is_us_name(q.address.get("country")) is True
        if "crimea" in " ".join(seen):
            rest = rest.replace(" ukraine ", " ")   # "Crimea (region of Ukraine)"
        said = {norm(c) for c in re.split(r"[,;]| and ", q.get(meaning._LIST_ASK.rstrip("?"))) if norm(c)}
        if seen and ours and said == ours and not ours & seen and lives_here and q.resident() is True and set(rest.split()) <= meaning._COUNTRY_WORDS | {"or", "of", "crimea", "region"}:
            return q.yn(False, read=True)   # each country is named, and setup names every citizenship; the residence is in the U.S.
        if not seen or not ours or ours & seen or not set(rest.split()) <= meaning._COUNTRY_WORDS | {"or", "of", "crimea", "region"}:
            return None
        return q.yn(False) if (q.only_us() and lives_here) or q.flag(meaning._LIST_ASK) is False else None
    if intent == "citizenship_country":
        return _country_of_citizenship(q)
    return None


def _not_on_the_list(q: _Q, ours: set[str]) -> bool:
    """A question that names its countries one by one, none of them the applicant's: setup names every citizenship, and the home is
    in the U.S. A region, a group or a list elsewhere can't be checked."""
    said = {norm(c) for c in re.split(r"[,;]| and ", q.get(meaning._LIST_ASK.rstrip("?"))) if norm(c)}
    m = re.search(r"(?i)\b(?:following countries|listed (?:below|here)|these countries|countries (?:listed )?below)\s*[:?]\s*([^?]+)", q.raw)
    if not m or not ours or said != ours or q.resident() is not True or legal._is_us_name(q.address.get("country")) is not True:
        return False
    if not re.search(r"(?i)\b(?:citizen\w*|national\w*|home country|permanent residen\w*)\b", q.raw[:m.start(1)]) or re.search(r"(?i)\b(?:birth|born|not|other than|except|visit\w*|travel\w*|family|parents?)\b", q.raw[:m.start(1)]):
        return False
    names = [norm(re.sub(r"(?i)^\s*(?:or|and)\s+", "", x)) for x in re.split(r"[;,]|\bor\b", m[1]) if norm(x)]
    return len(names) >= 3 and all(1 <= len(n.split()) <= 5 and not re.search(r"\d|\b(?:any|other|all|countr\w+|group|region|asia|africa|europe|east|list)\b", n) and legal._is_us_name(n) is False for n in names) \
        and not ours & set(names) and not any(c in norm(q.raw) for c in ours)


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
                never = q.flag("Have you ever applied for a U.S. security clearance") is False   # never asked for one, so never held one
                def says_no(n: str) -> bool:
                    if n in ("n a", "not applicable"):
                        return True
                    if re.fullmatch(r"(?:i have )?never (?:held|had)(?: an?| any)?(?: security)?(?: clearance)?", n):
                        return never
                    plain = (r"no|none|no i do not|(?:no )?(?:i (?:do not|don t) (?:currently )?(?:have|hold) )?(?:an? |any |no )?(?:active |current )?"
                             r"(?:security )?clearance")
                    return bool(re.fullmatch(plain, n) and re.search(r"\bno|\bdon t", n))
                return q.one(says_no)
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
        if q.has("public(?:ly)? (?:funded|owned|institutions?|universit\\w+)|state (?:owned|universit\\w+)|universit\\w+|government owned"):
            return None   # a public university may count as one
        if q.has("family|relatives?") and q.has("you or|or an? (?:close |immediate )?(?:family|relative)") and q.flag("Does a close family member") is False and not q.has("friends?|associates?"):
            pass   # both are answered in setup
        elif q.has("family|relatives?|spouse|partner|household|political\\w*|public office"):
            return None
        facts = [q.flag("Have you ever worked for a government contractor")] if q.has("contractors?|contracts?") else []
        if not facts or q.has("contractors? or|or (?:an? |any )?(?:\\w+ )?contractors?"):   # "for the government or a government contractor"
            facts.append(q.flag("Do you work for a government, or have you served"))
        return q.yn(False) if set(facts) == {False} else None
    if intent == "knows_employee":
        if q.has("refer\\w*|government|competitors?|vendors?|clients?|customers?|or (?:is |are |has |have )?(?:also )?appl(?:y|ying|ied)"):
            return None   # also "works or is applying to work here": setup doesn't say who applies
        if q.has(_PAST):   # who worked there before: only from the two setup questions that say so
            others = q.has("household|partner|affiliat\\w*|associated|business|interviewed|applied")
            kin = q.has("relatives?|relations?|related|family|spouse|parents?|guardian|siblings?")
            pals = q.has("friends?|know|knows|acquaint\\w*|significant others?")
            last_year = q.has("(?:in|within) the (?:last|past) (?:year|12 months|twelve months)")
            facts = [q.flag("Do you have relatives working at the company"), q.flag("Has a relative ever worked at a company you apply to")] if kin else []
            if pals:
                facts += [q.fact("knows_employee"), q.flag("Did a friend or relative work at a company you apply to in the last year") if last_year else None]
            return q.yn(False) if facts and set(facts) == {False} and not others and not q.has("you or|yourself|have you (?:ever )?worked") else None
        family, friends = q.has("relatives?|relations?|family|related|spouse|household|partner|parents?|guardian|siblings?|child|children"), q.has("friends?|know|knows|acquaint\\w*|personal relationships?")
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
        if did is False and q.flag("Do you have felony charges pending") is False and q.has("felony (?:charges?|indictments?)") and q.has("pending") \
                and not q.has("arrest\\w*|pled|plea|contest|deferred|misdemeanou?r (?:charges?|pending)|indict\\w*|accused|investigat\\w*|probation|parole"):
            return q.yn(False)
        if q.has("pending|charged?|charges|arrest\\w*|pled|plea|contest|deferred") or (did and q.has("felony|misdemeanor|years")) or (q.has("indict\\w*|accused|investigat\\w*")):
            return None
        return q.yn(did)
    if intent == "fired":
        if q.has("laid off|layoffs?|downsiz\\w*"):
            facts = [q.flag("Have you ever been laid off")] + [q.flag("Have you ever been fired")] * q.has("fired|terminat\\w*|dismiss\\w*|resign\\w*|discharged?")
            return q.yn(False) if set(facts) == {False} else None
        did = q.flag("Have you ever been fired")
        out = r"(?:involuntarily )?(?:fired|terminated|dismissed|discharged|let go|asked to resign)"
        if did is False and not re.fullmatch(rf"have you (?:ever )?been {out}(?: (?:or|and|and or) (?:been )?{out}| {out})*(?: (?:from|by) (?:\w+ ){{0,3}}(?:jobs?|positions?|employment|employers?|work))?(?: (?:for|due to|because of)\b(?!.*\b(?:or|and) (?:\w+ed|quit|left)\b).*)?", q.text):
            return None
        if did is False and not q.has("relatives?|family|company|contracts?|license\\w*|programs?|school|suspend\\w*|disciplin\\w*|investigat\\w*") and re.match(r"have you (?:ever )?been\b", q.asked):
            return q.yn(False, read=reading.asks(q.raw) == 1)   # "... for performance or attendance", "...? If yes, please explain": never is never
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
    if intent == "worked_here" and len(q.options) > 2:   # "in which capacity?": the one choice that says never
        ours = "|".join(re.escape(n) for n in {norm(q.company), norm(q.company).split(" ")[0]} if n)
        never = [o for o in q.options if re.fullmatch(rf"(?:no )?i (?:have (?:never|not)|haven t|never) (?:previously |ever )?(?:worked|been employed) (?:(?:for|at|by|with) (?:{ours}|this company|the company|us)|here)"
                                                      rf"(?: (?:in the past|before|previously))?", norm(o))]
        if len(never) == 1:
            return never if q.kind == "checkbox" else never[0]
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
        credit = {"yes": True, "no": False, "only if required": bool(q.field.get("required"))}.get(norm(q.get("Do you agree to a credit check"))) if q.has("credit") else True
        if credit is None or not credit and q.has("background|criminal|drug|reference\\w*"):
            return None   # not said, or a yes to one part and a no to the other
        if not q.has("agree|consent|authori[sz]e|willing|submit|undergo|complete|comply|can meet|able to meet") \
                or q.has("pass|fail\\w*|ever|medical|arbitrat\\w+|waive\\w*|certify") \
                or q.has("reference\\w*") and (config.settings().get("applying") or {}).get("accept_policies") is not True:
            return None
        return q.yn(credit if q.has("credit") and not q.has("background|criminal|drug|reference\\w*") else q.flag("Do you agree to a background check or drug test"))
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
    if intent != "pronouns" and _SOMEONE_ELSE.search(q.text):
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
        return q.mine(intent) or last or None if box else None   # the legal one, unless setup says otherwise
    if intent == "other_names":
        said = q.mine(intent)
        if norm(said) in ("none", "no", "n a"):
            return q.yn(False) if q.options or q.kind == "checkbox_single" else said if box else None
        return said or None if box and not q.options else None
    if intent == "pronounce_name":
        return q.mine(intent) or None if box else None
    if intent == "pronouns":
        said = q.get("What are your pronouns")
        pick = q.put(said)
        if pick is None and said and q.options:   # "he, him, his" for "He/Him"
            hits = [o for o in q.options if norm(o).startswith(norm(said) + " ") and not re.search(r"\b(?:or|they|she)\b", norm(o))]
            pick = None if len(hits) != 1 else hits if q.kind == "checkbox" else hits[0]
        return pick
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
    elif intent == "orientation" and not q.has("sexual orientation|lgb\\w*|lesbian|gay|bisexual|queer"):
        return None
    if intent == "gender" and q.has("transgender|orientation|pronouns?"):
        return None
    if key in ("gender_identity", "transgender", "sexual_orientation") and q.options:   # setup declines these: only ever the choice that declines
        declines = [o for o in q.options if legal._DECLINE.fullmatch(norm(o))]
        said = str(eeo.get("sexual_orientation" if key == "sexual_orientation" else "other_voluntary") or eeo.get("other_voluntary") or "")
        if len(declines) == 1 and legal._DECLINE.fullmatch(norm(said)) and (key != "gender_identity" or any(re.search(r"\btrans\w*", norm(o)) for o in q.options)):
            return declines if q.kind == "checkbox" else declines[0]
    if key == "veteran" and q.options and not q.has("spouse|family|dependents?|child\\w*|partner|widow\\w*|support\\w*|relative") \
            and re.fullmatch(r"(?:no )?(?:i am )?not a (?:protected )?veteran", norm(str(eeo.get("veteran") or ""))) and q.flag("Do you work for a government, or have you served") is False:
        if q.has("service ?members?|transitioning|military|served|armed forces") and any(norm(o) == "no" for o in q.options) and any(norm(o) == "yes" for o in q.options):
            return q.yn(False)   # not a veteran, and setup says never served
        never = [o for o in q.options if re.fullmatch(r"(?:no )?(?:i )?(?:have )?never served(?: in the (?:u s |us |united states )?(?:military|armed forces))?", norm(o))]
        if len(never) == 1:
            return never if q.kind == "checkbox" else never[0]
        plain = {o: norm(legal.plain_choice(o)) for o in q.options}
        none = [o for o, n in plain.items() if legal._VETERAN["not_veteran"].fullmatch(n)]
        if len(none) == 1 and not any(legal._VETERAN["not_protected"].fullmatch(n) for n in plain.values()):
            return none if q.kind == "checkbox" else none[0]   # no protected veteran and never served: no veteran at all
    value = str(eeo.get({"gender_identity": "gender", "transgender": "other_voluntary"}.get(key, key)) or "").strip()
    if not value or (key == "transgender" and not legal._DECLINE.fullmatch(norm(value))):
        return None
    if q.options:
        pick = legal._identity(key, value, eeo, q.options)
        if pick is None and key == "gender_identity" and not any(re.search(r"\b(?:cis\w*|trans\w*|two spirit)\b", norm(o)) for o in q.options):
            pick = legal._identity("gender", value, eeo, q.options)
        if pick is None and key == "race" and norm(value) == "asian" and norm(eeo.get("hispanic_or_latino")) == "no":
            split = [o for o in q.options if re.search(r"\basian\b", norm(o.split("(")[0]))]
            told = [o for o in q.options if re.match(r"\s*asian\s*[(:\u2013-]", o.lower())]
            if len(told) == 1 and len(split) == 1 and not re.search(r"(?i)\b(?:not|except|excl\w*|without|other than|non|only|mixed)\b", told[0]) and (
                    re.search(r"\b(?:another|any|other)\b", norm(told[0])) or any(norm(x).removesuffix("n") in norm(told[0]) for x in re.split(r",| or ", q.get(_ASIAN)) if norm(x))):
                return [told[0]] if q.kind == "checkbox" else told[0]   # the choice itself, with what it covers behind it
            kinds = [norm(x) for x in re.split(r",| or ", q.get(_ASIAN)) if norm(x)]
            hits = [o for o in split if norm(o.split("(")[0]) in kinds or norm(o.split("(")[0]).removeprefix("asian ") in kinds]
            pick = hits[0] if len(split) > 1 and len(hits) == 1 else None   # "East Asian", "South Asian (for example, ...)"
        return [pick] if pick and q.kind == "checkbox" else pick
    return value if q.kind in _TEXT and key not in ("race", "gender_identity", "transgender") else None


def _study(intent: str, q: _Q):
    school = q.school
    asked = meaning._levels_in(q.text)
    if q.has("high school|previous|second|other degree") and intent not in ("degree_done", "degree_highest", "gpa_other_degree"):
        return None
    if intent == "graduation" and asked and (none := _no_such_degree(q, asked)):
        return none
    if intent in ("school", "major", "degree_now", "degree_and_major", "graduation") \
            and (not school or (asked and q.level not in asked)):
        return None
    degree, major = str(school.get("degree") or ""), q.get("What is your major")
    if intent == "school":
        if (q.level == "bachelor" and re.search(r"(?<!under )\bgraduate\b(?! from)|\bpost ?grad\w*", q.text)) or q.has("graduated|completed|high school") \
                or q.has("did you") and (len(q.p.get("education") or []) != 1 or not re.search(r"\bdid you (?:attend|go to|study at)\b", q.text)):
            return None   # another degree's school; with one school in setup, "did you attend" can only mean that one
        if q.has("cit(?:y|ies)|state|located|location|address|zip") or re.search(r"\b(?:and|or|&) (?:(?:your|the|what|which) )*(?:program\w*|major|degree|course|field|year)\b", q.text):
            return None   # where it is, or more than its name
        names = [str(n) for n in (school.get("school"), *(school.get("aliases") or [])) if n]
        if not names:
            return None
        if not q.options:
            return q.put(names[0])
        bare = lambda text: norm(re.sub(r"\s*\((?:[A-Z]{2}|USA?)\)\s*$", "", str(text)))  # noqa: E731   "State University--Springfield (IL)"
        plain = [o for o in q.options if bare(o) in {bare(n) for n in names}]
        picks = {plain[0]} if len(plain) == 1 else {p if isinstance(p, str) else p[0] for n in names if (p := q.put(n))}
        pick = picks.pop() if len(picks) == 1 else None
        if not picks and not pick:   # not on the list: the one choice that says so
            pick = q.one(lambda n: bool(re.fullmatch(r"others?(?: (?:school|university|college|institution|(?:non|not) .*|please specify))*|(?:my )?(?:school|university|college) (?:is )?not listed|not listed|none of the above", n)))
            pick = pick[0] if isinstance(pick, list) and pick else pick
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
            if some := q.options and _some_college(q):
                return some
            return q.one(lambda n: bool(re.fullmatch(r"(?:ged (?:or )?)?high ?school(?: diploma| degree| graduate)?(?: (?:or )?(?:equivalent|equivalency|ged))*", n))) if q.options else q.put(said)
        levels = meaning._levels_in(norm(said))
        return _degree(q, levels.pop(), said) if len(levels) == 1 else None
    if intent == "degree_highest":
        said = q.get('What should "highest education" say')
        levels = meaning._levels_in(norm(said))
        pick = _degree(q, levels.pop(), said) if len(levels) == 1 else None
        if pick is None and q.flag("Are you currently enrolled") is True and q.level == "bachelor" and norm(q.get("What is the highest degree you have COMPLETED")).startswith("high school") and not q.has("next|pursuing|will|degree|diploma|parents?|mother|father|spouse|guardians?|minimum|role") \
                and not any(re.search(r"\b(?:pursuing|current\w*|student|undergraduate)\b", norm(o)) for o in q.options):
            pick = q.one(lambda n: bool(re.fullmatch(r"some college(?: no degree| credit no degree| in progress)?", n)))
        return pick
    if intent == "graduation":
        return _graduation(q)
    if intent == "study_year":
        return _year_of_study(q)
    if intent == "enrolled":
        return None if asked and q.level not in asked else q.yn(q.flag("Are you currently enrolled"))
    if intent in ("enrolled_bachelor", "enrolled_graduate"):
        if not school or q.level not in meaning._LEVELS or q.flag("Are you currently enrolled") is not True:
            return None
        group = {"bachelor"} if intent == "enrolled_bachelor" else {"master", "phd"}
        if intent == "enrolled_graduate" and _OPEN.match(q.asked):
            return "N/A" if q.level not in (asked or group) and q.kind in _TEXT and not q.options and q.has("graduat\\w+|complet\\w+|finish\\w*|end|defen[sd]\\w*") else None
        if (field := re.search(r"\b(?:degree|bachelor(?: s)?|master(?: s)?|program|ph ?d|majoring) (?:degree |program )?in (?!the |a |an |your |progress)\w+", q.text)) and norm(major) not in q.text[field.start():]:
            return None   # "a degree in Finance or Engineering": whether the applicant's counts isn't said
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
    if len(asked) > 1 and said and not asked & levels and not asked & {"high school"} and (said.startswith("high school") or levels) and not q.has("years?|yrs?"):
        return q.yn(False)   # "a master's or a PhD": neither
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


def _final_year(q: _Q):
    """"Will you be in your final year during the 2030-2031 academic year?": the school year that ends with the expected graduation."""
    m, end = re.search(r"\b(20\d\d) ?[-–/] ?(20\d\d|\d\d)\b", q.raw), re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", str(q.school.get("end") or ""))
    if not m or not end or not q.has("final|last|senior") or not q.has("(?:academic|school) year") or q.has("semester|or|graduate|master s?|not") or (q.has("undergraduate") and q.level != "bachelor"):
        return None
    ends = int(end[1]) + (int(end[2]) >= 8)   # the calendar year that school year ends in
    return q.yn(ends == int(m[1]) + 1) if int(m[2]) % 100 == (int(m[1]) + 1) % 100 else None


def _some_college(q: _Q):
    """Enrolled, nothing completed after high school: "Some college", where the list offers it."""
    if q.flag("Are you currently enrolled") is not True or q.level != "bachelor":
        return None
    return q.one(lambda n: bool(re.fullmatch(r"some college(?: no degree| credit no degree| in progress)?", n)))


def _years_away(option: str) -> tuple[float, float] | None:
    """"between 1-2 years from now", as months from today."""
    n = norm(option)
    if not (m := re.search(r"\b(more than|over|less than|under|within|between)? ?(\d)(?: (?:to |and )?(\d))? years? (?:from now|away)\b", n)):
        return None
    low, high = int(m[2]) * 12, int(m[3] or m[2]) * 12
    return (low, 999) if m[1] in ("more than", "over") else (0, low) if m[1] in ("less than", "under", "within") else (low, high) if m[3] else None


def _graduation(q: _Q):
    if not (m := re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", str(q.school.get("end") or ""))):
        return None
    year, month = int(m[1]), int(m[2])
    name = list(_MONTHS)[month - 1].title()
    if not q.options and re.search(r"\b(?:year of study|class standing|year in school|school year) and (?:your )?(?:expected |anticipated )?graduation\b", q.text):
        return f"{standing}, graduating in {name} {year}" if (standing := q.mine("study_year")) and q.kind in _TEXT else None   # both facts asked for
    term = {4: "Spring", 5: "Spring", 7: "Summer", 8: "Summer", 11: "Fall", 12: "Fall"}.get(month)
    if q.has("month") and not q.has("year|date|when|term|semester|quarter"):
        if q.options:
            return q.one(lambda n: n in (norm(name), norm(name[:3]), str(month), f"{month:02d}"))
        return f"{month:02d}" if q.kind == "number" else q.put(name)
    if q.options:
        if str(year) in q.options:
            return q.put(str(year))
        if any(_years_away(o) for o in q.options):   # "expected in 1-2 years from now"
            left = year * 12 + month - date.today().year * 12 - date.today().month
            hits = [o for o in q.options if (s := _years_away(o)) and s[0] < left < s[1]]
            return q.one(lambda n: n == norm(hits[0])) if len(hits) == 1 else None
        spans = {o: _span(o) or _span(re.sub(r"(?i)^(20\d\d)\W+(\w+)$", r"\2 \1", o.strip())) for o in q.options}   # "2028 - Spring"
        if any(s is None and re.search(r"\d", o) for o, s in spans.items()):
            return None
        due = year * 12 + month
        hits = [o for o, s in spans.items() if s and s[0] <= due <= s[1]]
        if not hits and any(spans.values()):   # a list of dates without the applicant's: the one choice that says so
            return q.one(lambda n: bool(re.fullmatch(r"other(?: please specify)?|none of (?:the above|these)|(?:my )?(?:graduation )?(?:date )?(?:is )?not listed(?: here)?", n)))
        return q.one(lambda n: any(norm(o) == n for o in hits))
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


_NOT_MINE = re.compile(r"(?:not applicable|n a|na|not listed|none)(?: .*)?")


def _no_such_degree(q: _Q, asked):
    """The "Not applicable" choice, for a question about a degree setup doesn't list at all."""
    held = {config.degree_level(e) for e in q.p.get("education") or []}
    if not asked or not held or "other" in held or held & set(asked) or not q.options:
        return None
    return q.one(lambda n: bool(_NOT_MINE.fullmatch(n)))


def _gpa(intent: str, q: _Q):
    entry = q.school
    asked = meaning._levels_in(q.text)
    about = norm(q.raw.split(":")[0])   # "Graduate GPA: ..."
    if none := _no_such_degree(q, meaning._levels_in(about) or ({"master", "phd"} if re.match(r"(?:your )?(?:post ?)?graduate\b", about) else set())):
        return none
    if intent == "gpa_other_degree" or (asked and q.level not in asked):
        hits = [e for e in q.p.get("education") or [] if config.degree_level(e) in asked]
        entry = hits[0] if len(asked) == 1 and len(hits) == 1 else {}
    elif q.has("high school|major"):
        return None
    held = str(entry.get("gpa") or "").strip()
    if entry is q.school and re.fullmatch(r"\d(?:\.\d+)?", held) and re.fullmatch(r"\d(?:\.\d+)?", q.mine("gpa_scale")):
        held = f"{held}/{q.mine('gpa_scale')}"   # setup says the scale by itself
    m = re.fullmatch(r"(\d(?:\.\d+)?) ?/ ?(\d(?:\.\d+)?)", held)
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
        single = {o: float(x[1]) for o in q.options if (x := re.fullmatch(r"\s*(\d\.\d)(?: ?(?:/|out of) ?(\d(?:\.\d+)?))?\s*", o)) and (not x[2] or float(x[2]) == float(scale))}
        if len(single) >= 5 and (near := [o for o, x in single.items() if x == float(f"{float(m[1]) + 1e-9:.1f}")]):
            return q.one(lambda n: n == norm(near[0])) if len(near) == 1 else None   # one choice for each tenth: the nearest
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


def _dates_free(text: str, year: str, q: _Q) -> bool:
    """Whether the days printed in a choice, if any, lie within the days setup gives for the internship."""
    days = re.findall(rf"\b({'|'.join(_MONTHS)})\b (\d{{1,2}})(?:st|nd|rd|th)?\b", norm(text))
    if len(days) < 2:
        return True
    try:
        start, end = (datetime.strptime(d.strip(), "%B %d, %Y") for d in (q.get("When can you start the internship"), q.get("What is the latest date you could work until")))
        first, last = (datetime(int(year), _MONTHS[m], int(d)) for m, d in (days[0], days[-1]))
    except (ValueError, TypeError):
        return False
    return start <= first and last <= end


def _days_outside(text: str, year: int, q: _Q) -> bool:
    """Whether printed days fall outside the exact days setup gives. Only months in setup: the months decide."""
    days = re.findall(rf"\b({'|'.join(_MONTHS)})\b (\d{{1,2}})(?:st|nd|rd|th)?\b", norm(text))
    return bool(_exact_dates(q)) and len(days) >= 2 and not _dates_free(text, str(year), q)


_PROGRAM_DATES = re.compile(r"\b(?:listed|posted|stated|specified|program(?: s)?|internship(?: s)?) dates\b|\bdates (?:listed|posted|stated|specified|above|of the (?:program|internship))\b")


def _not_free(q: _Q):
    """No, and in a text box also why."""
    said = q.yn(False)
    free = _exact_dates(q)
    if said == "No" and q.kind in _TEXT and not q.options and free:
        return "No, I'm available from " + " to ".join(f"{d:%B} {d.day}, {d.year}" for d in free) + "."
    return said


def _span_said(text: str):
    """The first and last day a choice prints, or None."""
    days = re.findall(rf"\b({'|'.join(_MONTHS)}) (\d{{1,2}})(?:st|nd|rd|th)?(?: (20\d\d))?\b", norm(text))
    year = next((y for _, _, y in days if y), "")
    if len(days) != 2 or not year:
        return None
    try:
        a, b = (datetime(int(y or year), _MONTHS[m], int(d)) for m, d, y in days)
    except ValueError:
        return None
    return (a, b) if a < b else None


def _printed_dates(q: _Q):
    """The days a yes/no question prints, checked with the days setup gives: every day of a range must be free, one of several start
    days is enough. "The listed dates" that aren't shown are those of the job, which is for the summer setup is about. None: not
    that kind of question."""
    free = _exact_dates(q)
    if not free or not q.has("able|available|availability|can|commit|start|work") or q.has("graduat\\w+|interview\\w*|full time (?:job|role|position)|return offer|if"):
        return None
    try:
        title = str(q.row["title"] or "")
    except (KeyError, IndexError, TypeError):
        title = ""
    days = re.findall(rf"\b({'|'.join(_MONTHS)})\b (\d{{1,2}})(?:st|nd|rd|th)?\b(?: (20\d\d)\b)?", norm(q.raw))
    if not days:
        if not _PROGRAM_DATES.search(q.text) or re.search(r"\d", re.sub(r"\b20\d\d\b", "", q.text)):
            return None
        terms = set(re.findall(r"\b(summer|fall|autumn|spring|winter)\b", norm(f"{title} {q.raw}")))
        years = set(re.findall(r"\b20\d\d\b", f"{title} {q.raw}"))
        return q.yn(True) if terms <= {"summer"} and years <= {str(free[0].year)} else _not_free(q)
    years = [y for _, _, y in days if y]
    try:
        dates = [datetime(int(y or (years[-1] if years else free[0].year)), _MONTHS[m], int(d)) for m, d, y in days]
    except ValueError:
        return None
    if len(dates) == 2 and q.has("start\\w*|begin\\w*|join") and q.has("any ?time|sometime|some time") and q.has("between|from|and|to"):   # a window to start in
        return q.yn(True) if dates[0] <= free[1] and free[0] <= dates[1] else _not_free(q)
    if len(dates) > 1 and not q.has("or"):
        return q.yn(True) if len(dates) == 2 and free[0] <= dates[0] <= dates[1] <= free[1] else _not_free(q) if len(dates) == 2 else None
    if len(dates) == 1 and re.search(r"\b(?:start\w*|begin\w*|join\w*)\b(?: \w+){0,4} (?:no later than|on or before|by)\b", q.text) and not q.has("after|until|end|earlier"):
        long = re.search(r"\b(\d{1,2}) weeks?\b", q.text)
        if dates[0] > free[1] or q.has("months?|years?|through|lasts?|and|or|did|need|problem|conflict|issue|reason|return\\w*") or long and (free[1] - free[0]).days < int(long[1]) * 7:
            return None
        return q.yn(True) if free[0] <= dates[0] else _not_free(q)   # the last day to start
    if not q.has("start\\w*|begin\\w*|join") or q.has("before|after|by|until|end|earlier|later"):
        return None
    return q.yn(True) if any(free[0] <= d <= free[1] for d in dates) else _not_free(q)


def _would_move_there(intent: str, q: _Q) -> bool:
    """"Are you local to this city?" in a text box: the no gets the other half. With choices it stays a plain no."""
    return intent in ("onsite_ok", "commute", "local_or_relocate", "city_state", "near_job") and q.kind in _TEXT and not q.options \
        and re.match(r"(?:are|do) you\b", q.asked) is not None and q.has("local|live|living|located|based|reside|residing|commut\\w+") and not q.has("outside|not|remote\\w*|own expense") \
        and norm((q.p.get("defaults") or {}).get("willing_to_relocate")) == "yes" and _somewhere(q) is False and not reading.foreign(q.raw) and meaning._in_us(q.row)


def _both_terms(q: _Q) -> bool:
    """"Are you available for Spring AND Summer 2027?", when one of the terms is outside the applicant's months."""
    m, years, span = re.search(r"\b(spring|summer|fall|winter)(?: (?:semester|term|20\d\d))* and (spring|summer|fall|winter)\b", q.text), set(re.findall(r"20\d\d", q.text)), meaning._span(q.p)
    if not m or len(years) != 1 or not span or q.has("or|either|not") or not q.has("able|available"):
        return False
    core, year = {"spring": (2, 4), "summer": (6, 7), "fall": (9, 11), "winter": (1, 2)}, int(years.pop()) * 12
    return any(year + core[t][1] < span[0] or year + core[t][0] > span[1] for t in m.groups())


def _time(intent: str, q: _Q):
    if intent == "graduation_range":
        said = _final_year(q)
        return said if said is not None else _graduation_range(q)
    if intent == "dates_ok":
        span = meaning._span(q.p)
        if q.options and span:   # "I am available May 17 to August 6", one choice per period
            whole = {}
            for o in q.options:
                ends = re.findall(rf"\b({'|'.join(_MONTHS)})\b(?: \d{{1,2}})?(?: (20\d\d))?", norm(o))
                year = next((int(y) for _, y in ends if y), None) or next((int(y) for y in re.findall(r"20\d\d", q.raw)), None)
                if len(ends) == 2 and year:
                    whole[o] = not _days_outside(norm(o), year, q) and span[0] <= year * 12 + _MONTHS[ends[0][0]] and year * 12 + _MONTHS[ends[1][0]] <= span[1]
            if whole and not any(norm(o).split(" ")[0] == "yes" for o in q.options):
                hits = [o for o, fits in whole.items() if fits]
                return (hits if q.kind == "checkbox" else hits[0]) if len(hits) == 1 else None
        if re.match(r"if (?:no|not)\b", norm(q.raw)) and q.kind in _TEXT and not q.options and (free := _exact_dates(q)) and re.search(r"\b(?:dates?|available|availability)\b", norm(q.raw)):
            return "I'm available from " + " to ".join(f"{d:%B} {d.day}, {d.year}" for d in free) + "."
        if _both_terms(q):
            return _not_free(q)
        if (said := _printed_dates(q)) is not None:
            return said
        low = re.sub(r"[–—]", "-", q.raw.lower())
        low = re.sub(rf"\b({_M})\b\.? (?:\d{{1,2}})(?:st|nd|rd|th)?\b(?!\d)", r"\1", low).replace(",", "")   # "June 7 - August 6, 2027"
        phrase = rf"(?:{_M})\b(?:,? 20\d\d)? *(?:-|to|through|until) *(?:{_M})\b,? *20\d\d"
        found = re.findall(phrase, low)
        rest = set(norm(re.sub(phrase, " ", low)).split())
        if not span or len(found) != 1 or not rest <= set(("are you can will be able available to work from the during this internship full dates "
                                                           "of between and for our program in summer fall spring winter commit confirm please entirety entire whole duration is runs").split()):
            return None
        want = _span(found[0])
        if want and span[0] <= want[0] and want[1] <= span[1]:
            return q.yn(True)
        if want and (_exact_dates(q) or want[0] > span[1] or want[1] < span[0] or want[1] - want[0] >= span[1] - span[0] + 3):
            return _not_free(q)   # another season, far longer, or months setup's own days rule out
        return None
    if intent == "weeks_ok" and q.kind in _TEXT and not q.options and re.match(r"how (?:many (?:weeks|months)|long)\b", q.asked):
        weeks = re.fullmatch(r"(\d{1,2}) weeks?", norm(q.get("How many weeks or months are you available")))
        if not weeks:
            return None
        return weeks[0] if not re.match(r"how many months", q.asked) else f"{int(weeks[1]) // 4} months" if int(weeks[1]) % 4 == 0 else None
    if intent == "weeks_ok" and len(q.options) > 1 and re.fullmatch(r"(?:preferred |desired )?(?:internship |program )?(?:duration|length)(?: of (?:the |your )?internship)?", q.text):
        mine, spans = re.fullmatch(r"(\d{1,2}) weeks?", norm(q.get("How many weeks or months are you available"))), {}
        for o in q.options:
            if not (m := re.fullmatch(r"(\d{1,2}) (weeks?|months?)", norm(o))):
                return None
            spans[o] = int(m[1]) * (1 if m[2].startswith("week") else 52 / 12)
        near = [o for o, w in spans.items() if mine and abs(w - int(mine[1])) <= 1.5 and ("month" in o.lower() or w <= int(mine[1]))]
        return q.one(lambda n: n == norm(near[0])) if len(near) == 1 else None
    if intent == "weeks_ok":
        ask = "How many weeks or months are you available"
        saved = next((a for k, a in meaning._setup() if k.startswith(ask)), "")
        if not saved or q.get(ask) != saved:
            return None
        span, months = meaning._span(q.p), [int(n) for n in re.findall(r"\b(\d{1,2}) months?\b", norm(q.raw))]
        if span and months and min(months) >= span[1] - span[0] + 3 and q.has("commit|able|available|can you|complete") and not q.has("maximum|up to|or less|experience|notice"):
            return q.yn(False)   # "a 12 month placement" for a summer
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
        if q.has("graduat\\w+|full time (?:job|role|position)|return offer|(?:given|extended|receive) an? (?:\\w+ )?offer"):
            if re.search(r"\b(?:what|which) year\b", q.asked) and q.has("return offer|full time (?:job|role|position)") and not q.options and q.kind in _TEXT and (m := re.search(r"\b20\d\d\b", q.get("When could you start full-time work after graduating"))):
                return m[0]
            return None   # the job after the internship
        if re.search(r"(?i)\b(?:available|start and end|start & end) dates\b", q.raw) and q.kind in _TEXT and not q.options:
            return _time("work_dates", _Q({**q.field, "label": "Internship dates"}, q.p, q.row, q.said))
        if _NEG.search(q.asked):
            return None   # "Which dates can you NOT start?"
        said = q.get("When can you start the internship")
        if q.kind in _TEXT and not q.options and q.has("earliest|soonest") and q.get(_EARLIEST):
            said = q.get(_EARLIEST)
        if q.kind in ("radio", "select", "combobox", "buttons") and len(q.options) > 1 and (free := _exact_dates(q)):   # "Monday, May 31, 2027 - August 20, 2027"
            spans = {o: _span_said(o) for o in q.options}
            if all(spans.values()) and (fit := [o for o, (a, b) in spans.items() if free[0] <= a <= b <= free[1]]):
                return min(fit, key=lambda o: spans[o][0])
        if q.has("immediately|right away|now") and q.options:
            begin = meaning._span(q.p)
            return q.yn(False) if begin and begin[0] > date.today().year * 12 + date.today().month + 1 else None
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
        start, end = q.get("When can you start the internship"), q.get("What is the latest date you could work until")
        if start and end and q.has("dates?|start\\w*|begin\\w*"):
            said = f"{_month_said(start)} - {_month_said(end)}"
        if shape := re.search(r"(?i)\bmm ?/ ?(dd ?/ ?)?(yyyy|yy)\b", q.raw):   # "(MM/YY-MM/YY)"
            try:
                days = [datetime.strptime(d.strip(), "%B %d, %Y") for d in (start, end)]
            except ValueError:
                return None
            said = " - ".join(d.strftime("%m/" + ("%d/" if shape[1] else "") + ("%Y" if len(shape[2]) == 4 else "%y")) for d in days)
        return said or None if q.kind in _TEXT and not q.options else None
    if intent == "season":
        mine = norm(q.p.get("availability"))
        season = [s for s in ("summer", "fall", "spring", "winter") if re.search(rf"\b{s}\b", mine)]
        years = set(re.findall(r"20\d\d", mine))
        span = meaning._span(q.p)
        if not season and span and len(years) == 1:
            first, last = ((x - 1) % 12 + 1 for x in span)
            season = ["summer"] if first in (5, 6) and last in (8, 9) and span[1] - span[0] < 5 else []
        if len(season) != 1 or len(years) != 1:
            return None
        year = years.pop()
        if q.options:
            for o in q.options:   # "Summer 2027 (May 10th - August 20th)": its printed dates must be free too
                if (norm(o) == season[0] or norm(o).startswith(f"{season[0]} {year}")) and not _dates_free(o, year, q):
                    return None
            pick = q.one(lambda n: n == season[0] or n.startswith(f"{season[0]} {year}"))
            if pick is None:   # "Summer (June - Aug)", "Summer/July": a season with its months and no other year
                hits = [o for o in q.options if norm(o).startswith(season[0]) and not re.search(r"\b(?:20\d\d|fall|autumn|winter|spring|or|and|full ?time)\b", norm(o))]
                pick = None if len(hits) != 1 else hits if q.kind == "checkbox" else hits[0]
            return pick
        return q.put(f"{season[0].title()} {year}")
    if intent == "fulltime_after":
        if q.has("interested|interest|open to|consider\\w*") and not _OPEN.match(q.asked) and not q.has("immediately|before|leave|defer|time off"):
            return q.yn(q.flag("Are you interested in full-time work after the internship"))
        free, last = q.get("When could you start full-time work after graduating"), _exact_dates(q)
        when = re.fullmatch(r"(20\d\d)-(\d\d)", free) or re.fullmatch(rf"(?P<m>{'|'.join(_MONTHS)}) (?P<y>20\d\d)", norm(free))
        if when and last and re.search(r"\b(?:after|following|of|completi\w+ of) (?:the |your |this |our )?(?:summer )?(?:internship|program|co ?op)\b", q.text) and not q.has("graduat\\w+|degree|school|stud\\w+|part time|or|and|keep|prevent\\w*") and re.search(r"\b(?:available|able|join|start|begin)\b.*\bfull time\b|\bfull time\b.*\b(?:available|join|start|begin)\b", q.text):
            soon = re.search(r"\bwithin (\d{1,2}|three|six|two|one) months?\b", q.text)
            months = {"one": 1, "two": 2, "three": 3, "six": 6}.get(soon[1]) or int(soon[1]) if soon else 0 if q.has("immediately|right after|directly after|upon completi\\w+") else None
            year, month = (int(when["y"]), _MONTHS[when["m"]]) if "m" in when.groupdict() else (int(when[1]), int(when[2]))
            if months is not None and year * 12 + month > last[1].year * 12 + last[1].month + months:
                return q.yn(False)   # graduation comes later
        return q.put(_month_said(free))
    if intent == "deadlines":
        if q.has("process\\w*|interview\\w*|appl(?:y|ied|ying|ications?)|stages?|talks|considering|declined|free of"):
            return None   # other applications: setup only knows about offers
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
    if not move and re.match(r"no\b", n) and re.search(r"\b(?:another|other|different|elsewhere)\b", n):
        return "away"   # "No, I'm in another location"
    if re.search(r"\b(?:not|unable|cannot|can t|never|don t want)\b(?: \w+){0,4} (?:willing|open|able|relocat\w*|move|moving|be on ?site|work)\b|\bremote\b", n):
        return "no"
    if move:
        return "will"
    if re.search(r"\b(?:not|don t|outside)\b(?: \w+){0,3} (?:local|live|located|based|reside|in|of)\b", n):
        return "away"
    return "local" if re.search(r"\b(?:i|already|currently|am)\b(?: \w+){0,3} (?:live|local|located|based|reside|in the|within)\b|\bwithin commut\w+|^yes (?:local|located|based|living)\b", n) else ""


def _in_my_dates(q: _Q) -> bool:
    """No month or term in the question, or only ones the applicant is available in."""
    named, mine = re.findall(rf"(?i)\b(?:{_M})\b\.?,? *(?:of )?20\d\d", q.raw), meaning._span(q.p)
    spans = [_span(n) for n in named]
    return not named or bool(mine and all(s and mine[0] <= s[1] and s[0] <= mine[1] for s in spans))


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
            or any(re.search(r"\bown expense\b", norm(o)) for o in q.options) or not _in_my_dates(q) \
            or (not q.options and reading.asks(q.raw) > 1 and reading.place_ask(q.raw) != "live_or_move"):
        return None   # also "from January 2027, on site": the dates would go unread
    here = _somewhere(q)
    if reading.asks(q.raw) > 1 and q.kind in _TEXT and here is False and isinstance(move, bool) and reading.place_ask(q.raw) == "live_or_move" and q.address.get("city") and not reading.foreign(q.raw):
        return f"No, I live in {q.address['city']}, {q.address.get('state') or ''}".rstrip(", ") + (", but I am willing to relocate." if move else ", and I am not willing to relocate.")
    stance = {o: _stance(o) for o in q.options} if len(q.options) <= 8 else {}   # a long list is places, not sentences
    if set(stance.values()) & {"will", "away"}:   # "I live there", "I would move", "neither"
        order = ["local"] if here is True else ["will", *(["away"] if "will" not in stance.values() else [])] if here is False and move is True else ["no"] if here is False and move is False else []
        for want in order:
            hits = [o for o, s in stance.items() if s == want]
            if len(hits) == 1:
                return hits if q.kind == "checkbox" else hits[0]
        if here is None or not {"yes", "no"} <= {norm(o) for o in q.options}:
            return None
    ask = reading.place_ask(q.raw)
    if not ask and not reading.asks(q.raw) and reading._OFFICE.search(q.text) and len(q.options) == 2 and set(stance.values()) == {"", "no"} and (office or here is not None):   # "This is an on-site position." I am / I am not willing
        will = next(o for o, s in stance.items() if not s)
        return will if re.search(r"\b(?:willing|able|agree|accept|comfortable|yes)\b", norm(will)) and office and move and meaning._in_us(q.row) else None
    if not ask and not q.options and re.match(r"(?:if|are|do|does|can|will|would|have|is)\b", q.asked):
        return None   # a yes/no question in a box that wasn't understood: an address is no answer to it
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


_COASTS = {"east coast": "ME NH MA RI CT NY NJ PA DE MD DC VA NC SC GA FL".split(), "west coast": "CA OR WA".split()}


def _coast(q: _Q, places: list[str]) -> str | None:
    """Only one place can be picked: the first on a coast the applicant prefers."""
    if _NEG.search(q.asked) or q.has("closest|nearest|near|current\\w*|applied|interviewed|visited|worked|last|second|third"):
        return None
    said = norm(q.get("Which places do you prefer when only one can be picked"))
    wanted = {code for name, codes in _COASTS.items() if name in said for code in codes}
    return next((o for o in places if (states := set().union(*reading._named(o))) and states <= wanted), None)


_SPAN_OF_TIME = re.compile(r"(?:(less than|under|more than|over|at least) )?(\d{1,2})\+?(?: (?:to )?(\d{1,2}))? (month|year)s?(?: (or more))?(?: of experience)?")


# what a question about conflicts may list, and the setup question whose "No" covers it
_CONFLICT_PARTS = (
    (r"(?:outside|other|secondary|additional) (?:employment|jobs?|work|business(?:es)?|business (?:interests?|activit\w+)|interests?|activit\w+)|consulting (?:engagements?|work|activit\w+)|board (?:positions?|seats?|memberships?)|"
     r"(?:ownership|financial) interests?", "Do you have an outside business"),
    (r"(?:contractual|post employment) (?:restrictions?|obligations?)|non ?compet\w*(?: agreements?)?|non ?solicit\w*(?: agreements?)?|restrictive covenants?", "Are you bound by a non-compete"),
    (r"(?:other |personal |business |outside )*relationships?|business ties|(?:actual |potential |perceived |possible )*conflicts? of interests?", "Do you have a conflict of interest"),
)
_CONFLICT_REST = set("""do does you have are is there any an a or and other of to in on with that which may might could would can will create creates cause pose present give rise be being become considered constitute perceived as seen potential actual possible
your my the this our employment job role position work working at for company us organization currently current now known e g such like including aware between if hired join joining""".split())


def _no_conflict(q: _Q):
    """"Any outside employment, board positions, a non-compete or anything else that could be a conflict of interest?": No, when setup
    says No to each part it names and nothing else is asked."""
    text = f" {q.text} "
    if not re.search(r"\bconflicts? of interests?\b", text) or not re.match(r"\s*(?:do you|are you|is there|are there)\b", text) or reading.asks(q.raw) > 1:
        return None
    for pattern, ask in _CONFLICT_PARTS:
        if (plain := re.sub(rf"\b(?:{pattern})\b", " ", text)) != text and q.flag(ask) is not False:
            return None
        text = plain
    # "outside" is part of "outside employment"; any other negation is left over and stops it
    return q.yn(False, neg_ok=True) if q.flag("Do you have a conflict of interest") is False and not _NEG.search(text) and set(text.split()) - set(norm(q.company).split()) <= _CONFLICT_REST else None


def _no_professional_years(q: _Q):
    """"How many years of relevant professional experience do you have?" when setup says none. Only for a none: any other
    number would have to be compared with what this job calls relevant."""
    if q.get("How many years of professional experience do you have") not in ("0", "none", "None") or not re.search(r"\byears?\b", q.text) or not q.has("experience") \
            or not q.has("professional\\w*|industry|post ?(?:grad\\w*|college)") and not (q.has("relevant|related|relatable|applicable") and q.has("work|job|employment")) \
            or q.has("class\\w*|course\\w*|academic\\w*|school|internships?|personal|volunteer\\w*|including|require[sd]?|minimum|at least|more than") or _NEG.search(q.asked):
        return None
    if not q.options:
        return "0" if q.kind in _TEXT else None
    names = {o: norm(o) for o in q.options}
    none = [o for o, n in names.items() if re.fullmatch(r"(?:none|0|zero|no)(?: (?:prior|previous|professional|relevant|work|years?))*(?: of)?(?: experience)?(?: yet)?", n)]
    least = [o for o, n in names.items() if re.match(r"(?:0 (?:to )?\d{1,2}|0 year to \d{1,2}|(?:less|fewer) than (?:1|a|one)|under (?:1|one)) (?:years?|yrs?)\b", n)]
    pick = none or least
    if len(pick) != 1:
        return None
    return pick if q.kind == "checkbox" else pick[0]


def _software_months(q: _Q):
    """"How much software experience do you have outside of coursework?", from the months setup gives for exactly that."""
    said = q.get("How many months of software work have you done outside of classes")
    if not re.fullmatch(r"\d{1,3}", said) or not q.has("software (?:engineering|development|work)|programming|coding") or not q.has("outside(?: of)?|excluding|not including|other than|beyond") \
            or not q.has("class\\w*|course\\w*|school|academic\\w*") or q.has("professional\\w*|paid|industry|full time|internships?|with"):
        return None
    if not q.options:
        return f"{said} months" if q.kind in _TEXT and not q.has("years?") else None
    fits = []
    for o in q.options:
        more = bool(re.search(r"\d\s*\+", o))
        m = _SPAN_OF_TIME.fullmatch(norm(o))
        if not m:
            if norm(o) in ("none", "no experience", "n a", "0 months"):
                continue
            return None
        scale = 12 if m[4] == "year" else 1
        low, high = int(m[2]) * scale, int(m[3] or m[2]) * scale
        low, high = (0, low - 1) if m[1] in ("less than", "under") else (low + (m[1] in ("more than", "over")), 9999) if more or m[1] or m[5] else (low, high)
        fits += [o] * (low <= int(said) <= high)
    return fits[0] if len(fits) == 1 else None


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
            if q.kind == "checkbox" and not q.has("one|single|commit\\w*|guarantee\\w*|permanent|legal\\w*|right|current\\w*|applied|interviewed|worked|visited|not|except|closest|nearest|(?:first|top) (?:choice|preference|pick)") \
                    and not _NEG.search(q.asked):   # several can be ticked: every U.S. office
                remote = [o for o in q.options if re.search(r"\bremote(?:ly)?\b", norm(o)) and not reading.foreign(o)]
                if len(set(usable) | set(remote)) + len(none) + sum(map(reading.foreign, q.options)) != len(q.options):
                    return None   # a place it doesn't know
                away = q.flag(SETUP_QUESTIONS["remote_ok"]) is True
                return [o for o in q.options if o in usable and o not in remote or o in remote and away] if usable else None
            inside = [o for o in usable if not reading.foreign(o)]
            if q.kind != "checkbox" and len(inside) == 1 and len(q.options) > 1 and all(reading.foreign(o) for o in q.options if o not in inside) and q.has("appl\\w*|location|office"):
                return inside[0]   # the only office in the country
            if q.kind != "checkbox" and len(usable) > 1 and len(usable) + len(none) + sum(map(reading.foreign, q.options)) == len(q.options) and (coast := _coast(q, usable)):
                return coast
            return q.one(lambda n: bool(re.fullmatch(r"(?:i have )?no preference|any(?: location| office| of (?:the above|these))?|open to (?:any|all)(?: locations?| offices?)?|either(?: works| is fine| one)?(?: for me)?|flexible", n)))
    elif intent == "location_choice" and not lives and (reading._LATER.search(q.asked) or len(q.text.split()) > 3 or q.has("prefer\\w*")):
        said = q.get("Which locations are you open to")
        return said or None if q.kind in _TEXT and not reading._LATER.search(q.asked) and q.has("which|prefer\\w*|open to|willing|interested|choice|consider") and not q.has("current\\w*|rank\\w*") else None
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
                return q.yn(False)   # "up to 50%" may mean all of it
            shares = {o: [int(n) for n in re.findall(r"(\d+) ?(?:%|percent)", o.lower())] for o in q.options}
            if any(shares.values()):   # "Up to 50%", "100%": the largest share the applicant accepts, never more
                fit = {max(n): o for o, n in shares.items() if n and most and max(n) <= int(most[0])}
                return q.one(lambda n: n == norm(fit[max(fit)])) if fit and not any(re.search(r"(?i)more|over|above|\+", o) for o in fit.values()) else None
            return q.yn(q.flag("Are you willing to travel"))
        if intent == "transport":
            return q.yn(q.flag("Do you have reliable transportation"))
        return None if q.has("commercial|cdl|clean|record|vehicle|car|insurance|insured|own|states?(?: of)?") and not q.has("united states") else q.yn(q.flag("Do you have a valid driver"))
    if intent == "remote_ok":
        return None if q.has("from (?:outside|abroad)|countr\\w+|only") else q.yn(q.fact(intent))
    if intent == "living_during":
        said = q.mine(intent)
        if q.options and re.search(r"\bdo you (?:already |currently )?have (?:\w+ )?(?:housing|accommodation|a place to (?:live|stay))(?: (?:arranged|secured|lined up))? (?:in|near) (?:the )?(?:\w+ ){0,3}(?:area|office|job|site)$", q.text) and norm(said).startswith("not near the job"):
            return q.yn(False)   # nothing arranged there yet
        if q.has("city|state|town|province|country") and not any(reading._named(said)):
            return None   # "near the job" names no city
        return said or None if q.kind in _TEXT and not q.options else None
    if intent == "pay_expected":
        by_hour = q.get(_HOURLY) if q.has("hourly|hour") and not q.has("annual|yearly|year") else ""
        said = by_hour or q.get(meaning._PAY_ASK)
        if by_hour and (q.kind == "number" or re.search(r"(?i)\b(?:numeric\w*|numbers? only|digits?)\b", q.raw)) and not q.has("current|previous|last|minimum"):
            least = re.match(r"\$?(\d+)\b", said)
            return least[1] if least and not q.options else None
        if not re.search(r"\d", said) and re.search(r"(?i)\b(?:numeric\w*|numbers?|figures?|exact|specific|digits?|not (?:say|write|enter|put|use|accept\w*))\b", q.raw):
            return None   # "please enter a number"
        if not said or len(said) > 60 or q.options or q.has("current(?! (?:salary |pay |compensation )?expect\\w*)|previous|last") or (q.has("minimum") and re.search(r"\d", said)) or q.kind not in (*_TEXT, "number"):
            return None
        if number := re.fullmatch(r"\$?([\d,]+)(?:\.\d+)?", said):
            amount = int(number[1].replace(",", "") or 0)
            if (q.has("annual|yearly") and amount < 1000) or (q.has("hourly|hour") and amount >= 1000):
                return None
            return number[1].replace(",", "") if q.kind == "number" else f"{amount:,} USD" if re.search(r"(?i)\bcurrency\b", q.raw) else said
        return said if q.kind in _TEXT else None
    if intent == "pay_ok":
        least, named = re.match(r"\$?(\d+)\b", q.get(_HOURLY)), [float(x) for x in re.findall(r"\$ ?(\d+(?:\.\d+)?)", q.raw)]
        if least and named and q.has("hour|hourly|hr") and min(named) < float(least[1]):
            return None   # less than the applicant asks for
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
        if not re.fullmatch(r"\d{1,2}", said) or q.has("industry|industrial|corporate|paid|compan\\w+|tech|software|engineering"):
            return None   # setup counts every internship, whatever its kind
        if q.has("have you (?:ever )?(?:had|completed|done|held)|do you have (?:any )?(?:prior|previous|past)") and not q.has("how many|number") and not re.search(r"\d", q.text):
            return q.yn(int(said) > 0)
        return q.put(said)
    if intent == "languages":
        return _languages(q)
    if intent == "heard":
        said = str((q.p.get("defaults") or {}).get("how_did_you_hear") or "").strip()
        if not said or not q.options:
            return q.put(said)
        pick = meaning.heard_pick(q.options, said, q.company)
        if pick and norm(pick).startswith("other") and re.search(r"\b(?:don t|dont|never|not)\b.*\bother\b", norm(q.get("If you pick \"Other\""))):
            return None   # setup says never to pick it
        return [pick] if pick and q.kind == "checkbox" else pick
    if intent == "heard_details":
        return q.put(q.mine(intent))
    return None


# names of tools a list may offer: a list with anything else in it ("UI", "hand tools") is the applicant's to judge
_TOOLS = frozenset("""python java javascript typescript c c++ c# go golang rust ruby php swift kotlin scala r matlab perl haskell lua julia dart sql nosql html css html/css bash shell powershell assembly verilog vhdl
react angular vue vue.js next.js node node.js express django flask fastapi spring rails .net laravel jquery svelte graphql
pytorch tensorflow keras jax scikit-learn sklearn pandas numpy opencv langchain spark hadoop kafka airflow dbt snowflake databricks tableau excel
postgresql postgres mysql sqlite mongodb redis oracle dynamodb cassandra elasticsearch firebase
aws azure gcp docker kubernetes terraform ansible jenkins git github gitlab linux unix ros ros2 cuda unity unreal figma jira""".split())
_SAME_TOOL = {"golang": "go", "postgres": "postgresql", "sklearn": "scikit-learn", "node": "node.js", "vue": "vue.js"}
_NO_TOOL = re.compile(r"(?i)\s*(?:other|none(?: of (?:the above|these))?|n/?a|not applicable)\b.{0,30}")


def _tool(name: str) -> str:
    name = " ".join(str(name).lower().split())
    return _SAME_TOOL.get(name, name)


def _held_tools() -> set[str]:
    """Every tool the skills section of one of the applicant's own resumes names, letter for letter."""
    from .answers import resume_skills   # answers.py imports this module
    return {_tool(part) for kind in config.resume_types() for skill in resume_skills(kind) for part in (skill, *re.split(r"\s*[(),;]\s*", skill))}


def _tools_used(q: _Q):
    """"Which of these have you used?": ticks what a resume names. Only a list made of tool names; nothing about level, years or jobs."""
    if q.kind != "checkbox" or len(q.options) < 2 or q.has("expert\\w*|advanced|professional\\w*|industry|production|years?|certif\\w+|interest\\w*|prefer\\w*|like|want|learn|not|never|jobs?|employ\\w*|internships?") \
            or not q.has("experience|experienced|know|knowledge|familiar|proficien\\w*|used|use|worked|skills?|coded|languages?"):
        return None
    listed = [o for o in q.options if not _NO_TOOL.fullmatch(o)]
    if not listed or any(_tool(o) not in _TOOLS for o in listed):
        return None
    held = _held_tools()
    return [o for o in listed if _tool(o) in held] or None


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
            if any(t & also or (t & set(fluent) and t - set(fluent)) for t in listed.values()):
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
    if intent == "recording" and (_MORE_THAN_RECORDING.search(q.text) or legal.categories(q.raw, q.options) - {"consent"}):
        return None
    if intent == "recording":
        want, first = q.fact(intent), {o: norm(o).split(" ")[0] for o in q.options}
        if norm(q.mine(intent)) == "only if required" or want:   # "only consent to recording if its required"
            want = bool(field.get("required"))
        yes = [o for o, w in first.items() if (w == "yes" or re.fullmatch(r"i (?:agree|consent|accept)", norm(o))) and not _NEG.search(norm(o))]
        no = [o for o, w in first.items() if w == "no" or re.match(r"opt out|i (?:do not|don t) (?:consent|agree)|decline", norm(o))]
        if len(yes) == len(no) == 1 and len(q.options) == 2 and re.search(r"\b(?:record\w*|transcri\w*|not(?:e|es) ?tak\w*)\b", q.text) and isinstance(want, bool):
            return [(yes if want else no)[0]] if q.kind == "checkbox" else (yes if want else no)[0]   # the choices say themselves which is which
        return q.yn(want)
    if not accept:
        return None
    if intent == "policy_agree":
        plain = re.sub(r"(?i)^have you read and (?:do you )?(?=(?:agree|accept|understand|acknowledge)\b)", "I have read and ", q.raw)
        return legal.policy_agreement({**field, "label": re.sub(r"(?i)\bdata transfer\b", "personal data transfer", plain)}, q.p, q.said)
    if intent == "electronic_records":
        return legal.electronic_records(field, q.p)
    if intent == "calls":
        return legal.consent_answer(field, q.company) if legal._CALLS.search(q.text) else None
    if intent == "truthful" and q.kind in _TEXT and not q.options and q.has("initials?|initialing|initialling") and not (_NEG.search(q.text) or re.search(r"\band (?:that )?(?:i|agree)\b", q.text)):
        name = (q.p.get("name") or {})
        plain = re.sub(r"(?i)^\s*certification\s*:\s*|\bby (?:adding |typing |entering |providing )?(?:my |your )?initial\w*(?: below| here)?,? ?", "", q.raw)
        plain = re.sub(r"(?i)\binformation you (?=(?:have )?provided)", "information I ", re.sub(r"(?i)^you (?:hereby )?(?:agree|certify|confirm) that\b", "I certify that", plain))
        box = {**field, "kind": "checkbox_single", "label": plain}
        agreed = legal.consent_answer(box, q.company) is True and legal._TRUE.search(q.text)
        return "".join(str(name[k])[0].upper() for k in ("first", "last")) if agreed and name.get("first") and name.get("last") else None
    if intent == "truthful" and q.kind in _TEXT and not q.options and field.get("required") and _BY_NAME.search(q.raw):
        return _signed(q, field)
    if intent in ("truthful", "other_jobs") and (pick := legal.consent_answer(field, q.company)) is not None:
        wanted = legal._TRUE if intent == "truthful" else legal._OTHER_JOBS
        return pick if wanted.search(q.text) else None
    return None if intent == "other_jobs" else _acknowledge(q, field)


_MORE_THAN_RECORDING = re.compile(r"\b(?:shar(?:e|ed|ing)|sell|sold|third part(?:y|ies)|background|credit|drug|criminal|marketing|advertis\w*|promot\w*|publish\w*|publicity|likeness|image|voice|biometric\w*|facial|releas\w*|liab\w*|waive\w*|"
                                  r"indemnif\w*|arbitrat\w*|non ?compete|medical|references?|employers?|train(?:ing)? (?:ai|models?|algorithms?))\b")
_BY_NAME = re.compile(r"(?i)^\s*(?:certification\s*:\s*)?by (?:typing|entering|writing|signing|providing) (?:my|your) (?:full |legal |first and last )*name(?: (?:below|here|in this box))?,?\s+")
_MAY_CHECK = re.compile(r"(?i)\bI (?:hereby )?authori[sz]e [\w&.' -]{1,60}? to (?:verify|check|confirm) (?:all |any |the )*information (?:that )?(?:I have |I )?(?:provided|given|submitted)(?: (?:here|above|in this application))?"
                        r"(,? and (?:to )?contact (?:any |all |the |my )*(?:provided |listed )?references(?: (?:I have )?(?:provided|listed))?)?\.")


def _signed(q: _Q, field: dict):
    """"By typing my name below, I confirm that my answers are true": the applicant's name, when that is all it says. Leave to check what was
    said counts as given when setup agrees to policies, background checks and a call to the employer."""
    plain = _BY_NAME.sub("", q.raw)
    if _MAY_CHECK.search(plain):
        if (config.settings().get("applying") or {}).get("accept_policies") is not True or q.flag("Do you agree to a background check or drug test") is not True or q.fact("contact_employer") is not True:
            return None
        plain = _MAY_CHECK.sub(" ", plain)
    plain = re.sub(r"(?i)\bif I am (?:employed|hired)\b,?|\bincluding (?=any (?:additional )?information provided in my (?:resume|application)\b)", " ", plain)   # these words only here: "I am a citizen" must stop it
    plain = re.sub(r"(?i)\bset forth\b", "made", re.sub(r"(?i)\b(?:or )?other supplementary\b|\badditional (?=information provided)", " ", plain))
    first, last = (str((q.p.get("name") or {}).get(k) or "").strip() for k in ("first", "last"))
    fine = legal._TRUE.search(norm(plain)) and legal.consent_answer({**field, "kind": "checkbox_single", "label": plain}, q.company) is True
    return f"{first} {last}" if fine and first and last else None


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
    hits = [o for o in q.options if re.fullmatch(r"(?:yes )?i (?:agree|acknowledge|understand|accept)|yes", norm(o))]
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


def _year_of_study(q: _Q):
    """The year of study setup states; for a term the question names ("in Fall 2027") the one that follows from the graduation date."""
    mine, years = norm(q.mine("study_year")), "freshman|sophomore|junior|senior"
    asked = {m.removesuffix("s") for m in re.findall(rf"\b(?:{years})s?\b", q.text)}
    rising = re.fullmatch(rf"(?:are you|will you be) (?:currently )?an? rising ((?:{years})(?: (?:or|and|or a) (?:{years}))*)(?: (?:in|this|for) (?:the )?summer(?: (?:of )?20\\d\\d)?)?", q.text)
    if rising and mine in years.split("|")[:3] and q.level == "bachelor":   # next summer this year's junior is a rising senior
        return q.yn(years.split("|")[years.split("|").index(mine) + 1] in rising[1].split())
    if asked and mine in years.split("|") and {norm(o) for o in q.options} == {"yes", "no"}:   # "Are you a freshman or sophomore?"
        return None if q.has("will|rising|becoming|above|higher|least|below|after|before|next|and|20\\d\\d|summer|fall|spring") else q.yn(mine in asked)
    named = {(m[1], int(m[2])) for m in re.finditer(r"\b(spring|summer|fall|autumn|winter) (?:of |term |semester )*(20\d\d)\b", q.text)}
    if not named:
        if re.search(r"\bwill (?:you |i )?be\b.*\b20\d\d\b|\brising\b", q.text):
            return None
        if q.has("will|would|next|upcoming|entering|by|complet\\w*|last|were|was|did|partner|high school|20\\d\\d") or meaning._levels_in(q.text) - {q.level}:
            return None
        nth = dict(zip(years.split("|"), ("first|1st|freshman", "second|2nd|sophomore", "third|3rd|junior", "fourth|4th|senior"))).get(mine) if q.level == "bachelor" else None
        if nth and len(q.options) >= 4 and (pick := q.one(lambda n: bool(re.fullmatch(rf"(?:{nth}) year(?: undergraduate| student| \\w+)?", n)))):
            return pick   # "Third year"
        return q.put(q.mine("study_year")) or (q.one(lambda n: bool(re.match(rf"{mine}\b(?: \d(?:st|nd|rd|th) year| year)?$", n))) if mine in years.split("|") and q.options else None)   # "Junior (3rd year)"
    start, end = (re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", str(q.school.get(k) or "")) for k in ("start", "end"))
    if len(named) != 1 or q.level != "bachelor" or not start or not end:
        return None
    term, year = named.pop()
    if term in ("summer", "winter"):
        return None   # between two years
    first, last = (int(m[1]) + (int(m[2]) >= 8) for m in (start, end))   # the calendar year a school year ends in
    if last - first != 3:
        return None   # not a four-year plan: the names of the years don't follow
    left = last - (year + (term != "spring"))
    return q.put(("Senior", "Junior", "Sophomore", "Freshman")[left]) if 0 <= left <= 3 else None


_STATUS_ASKS = (reading.RIGHT_TO_WORK - {"auth_elsewhere"}) | {"work_status", "us_person", "us_citizen", "citizen_or_resident"}
_OURS = r"(?:u s |us |usa |united states |american )?"


_WHO_ELSE = re.compile(r"\b(?:former(?:ly)?|ex|spouse|child|parent|family|relative|dual|pending|appl(?:y|ied|ying|icant|ication)|expired|revoked|renounced|if|unless|except|countries|another|restricted|listed)\b")


def _status_says(choice: str) -> set[str]:
    """Which statuses a printed choice states: citizen, resident, protected, visa, needs (sponsorship), free (none needed), foreign (not a
    citizen, no more said), none. Empty: unclear, and then nothing is picked from the list."""
    n, said = re.sub(r"^\d{1,2} (?=other\b|[a-z])", "", norm(choice)) if re.match(r"\s*\d{1,2}[).]", choice) else norm(choice), set()
    n = re.sub(r"^(?:(?:yes|no) )+(?=\w+ \w+)|\bimmigration and nationality act\b", " ", n).strip()   # "No - I will require sponsorship"
    neg = r"\b(?:not|no|never|don t|doesn t|won t|isn t|neither|without)\b"
    cannot = re.search(r"\b(?:cannot|can not|can t|unable|not (?:be )?(?:able|allowed|permitted|eligible))\b", n)
    if re.search(r"\b(?:british|irish|eu|european|canadian|settled status|leave to remain)\b", n):
        return {"none"}   # another country's status
    if re.search(rf"\bnot (?:currently )?(?:a |an )?{_OURS}(?:citizen|national|person)|\bneither\b|\bnone of\b|\bnot (?:currently )?(?:have |legally )?authori[sz]\w+|\bno right to work\b", n) \
            or re.fullmatch(r"other(?: please (?:specify|explain|describe))?|n a|not applicable|(?:i )?(?:decline|prefer not|choose not|do not wish|don t wish)\b.*", n):
        return {"none"}
    if re.search(rf"\bnon {_OURS}(?:citizens?|nationals?|residents?|persons?)\b|\bnoncitizens?\b|\bforeign (?:nationals?|citizens?|persons?)\b", n) and not re.match(r"u ?s person\b", n):
        return {"foreign"}
    if reading.foreign(choice):
        return {"none"}
    if re.match(r"(?:i am an? )?u ?s person\b", n):   # what a U.S. person is may follow: "This includes citizens and refugees"
        return {"person"}
    for word in re.findall(r"\b(\w+) (?:citizens?|nationals?|citizenship)\b", n):   # "an Australian citizen"
        if word not in ("a", "an", "the", "am", "us", "s", "usa", "states", "american", "of", "or", "and", "by", "naturalized", "derived", "only", "yes", "current", "my", "current", "full"):
            return {"none"} if re.search(r"(?:an|ish|ese|ian|ch|ew|ss|i)$", word) else set()
    if re.search(r"\b(?:need|require)\w*\b.{0,40}\b(?:sponsor\w*|visas?)\b", n) and not re.search(neg, n):
        return {"needs"}
    if _WHO_ELSE.search(n) or re.search(r"\b(?:citizens?|nationals?) of (?!(?:the )?(?:u s|us|usa|united states)\b)", n) \
            or re.search(rf"{neg}(?: \w+){{0,5}} (?:citizens?|citizenship|permanent residen\w+|green ?card)\b", n):
        return set()   # someone else's status, a former or coming one, or one that is denied
    if re.search(r"\bcitizens?\b|\bnationals?\b|\bcitizenship\b|\bnationality\b", n):
        said.add("citizen")
    if re.search(r"\bpermanent residen\w+|\bgreen ?card\b|\blpr\b", n):
        said.add("resident")
    if not said and re.search(r"\b(?:u s|us|united states) person\b", n):
        said.add("person")   # what the export rules call a citizen, permanent resident or protected person
    if re.search(r"\brefugees?\b|\basyl\w+|\bprotected individual\b", n):
        said.add("protected")
    need = re.search(r"\b(?:sponsor\w*|visas?)\b", n)
    free = re.search(rf"{neg}.{{0,50}}\bsponsor\w*|(?<!have )\bunrestricted\b|\bhave unrestricted\b|\bany employer\b", n)
    later = re.search(r"\bbut\b.{0,60}\b(?:would|will|may|might|needed)\b|\bneeded later\b|\b(?:until|expir\w+|limited|temporary|temporarily)\b", n)
    if cannot or re.search(rf"{neg}(?: \w+){{0,3}} unrestricted\b", n):
        said.add("needs")   # "I cannot work without sponsorship"
    elif later or (need and not free):
        said.add("needs" if need else "visa")
    elif free:
        said.add("free")
    elif re.search(r"\b(?:opt|cpt|h ?1 ?b?|ead|tn|f ?1|j ?1|l ?2|o ?1|permit|authori[sz]ation (?:document|card)|alien|based on|only)\b", n):
        said.add("visa")
    elif re.search(r"\bauthori[sz]ed to work\b|\bright to work\b|\bwork authori[sz]ation\b", n):
        if re.search(neg, n):
            return set()
        said.add("free")
    return said


_VISA_KIND = r"(?:f|j|h|l|o|tn|e|m|b)? ?\d? ?[ab]?\d?(?: visa)?|tn|opt|cpt|stem opt|ead|h ?1 ?b ?1?|e ?3"


def _clearance_choice(q: _Q):
    """"I hold one", "I could get one", "I can't": the one that says what setup says, when every choice says one of these."""
    held, able = norm(q.get("Do you hold a U.S. security clearance")), q.flag("Could you obtain a U.S. security clearance")
    if held not in ("no", "none") or able is None or not q.has("clearance\\w*") or len(q.options) < 3:
        return None
    says = {}
    for o in q.options:
        n = norm(o)
        no = re.search(r"\b(?:no|not|don t|cannot|can t|unable|never)\b", n)
        could = re.search(r"\b(?:eligible|eligble|able|willing|obtain|get)\b", n)
        has = re.search(r"\b(?:hold|have|possess|active|current\w*)\b", n)
        says[o] = "can't" if re.search(r"\b(?:unable|not (?:\w+ )?(?:eligible|able|willing)|cannot|can t)\b", n) or n == "no" else "unsure" if re.search(r"\bdon t know\b|\bunsure\b|\bnot sure\b", n) \
            else "could" if could and (not no or re.search(r"\bbut\b", n)) else "has" if has and not no else "unclear"
    hits = [o for o, v in says.items() if v == ("could" if able else "can't")]
    if len(hits) != 1 or "unclear" in says.values():
        return None
    return hits if q.kind == "checkbox" else hits[0]


def _status_choice(q: _Q):
    """The one printed choice that states the status setup states, when every choice says what it stands for. Never for bare yes and no."""
    if len(q.options) < 2 or not q.us_job() or reading.foreign(q.core) or q.work.get("requires_sponsorship_now_or_future") is not False:
        return None
    mine = "citizen" if q.only_us() else "resident" if q.citizen() is False and q.resident() is True else ""
    says = {o: _status_says(o) for o in q.options}
    kinds = [o for o in q.options if re.fullmatch(_VISA_KIND, norm(o))]
    if kinds and q.has("sponsor\\w*|visas?"):   # "J-1, F-1, None, Other": which visa or sponsorship; someone who needs none picks None
        none = [o for o in q.options if re.fullmatch(r"none(?: of (?:the above|these))?|not applicable|n a|no(?:ne)? (?:visa|sponsorship)(?: (?:needed|required))?", norm(o))]
        rest = [o for o in q.options if o not in kinds and o not in none and not re.fullmatch(r"other(?: visa)?(?: please specify)?", norm(o))]
        return None if len(none) != 1 or rest or not mine else none if q.kind == "checkbox" else none[0]
    if mine == "resident" and not q.has("either|or a? ?permanent"):   # born, naturalized, derived, "not a U.S. citizen": the only true one, when none names a green card
        nots = [o for o in q.options if re.fullmatch(r"(?:no )?(?:i am |i m )?not an? (?:u s|us|united states|american) citizen", norm(o))]
        rest = [o for o in q.options if o not in nots]
        if len(nots) == 1 and rest and all(re.search(r"\b(?:u s|us|united states|american) (?:citizen|national)\b", norm(o)) and not re.search(r"\b(?:not|non|resident|green|visa|other)\b", norm(o)) for o in rest):
            return nots if q.kind == "checkbox" else nots[0]
    if not mine or not all(says.values()) or (mine == "resident" and any("foreign" in said for said in says.values())):
        return None   # a permanent resident is a "non-citizen" too
    hits = [o for o, said in says.items() if mine in said and not said & {"needs", "visa"}] or [o for o, said in says.items() if said == {"free"}] \
        or [o for o, said in says.items() if said == {"person"}]
    return None if len(hits) != 1 else hits if q.kind == "checkbox" else hits[0]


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


def _own_cost(q: _Q):
    """"Can you provide your own housing and transportation?": from the setup question about paying for it, never assumed."""
    willing = q.flag("Would you pay for your own housing and move") is True and norm((q.p.get("defaults") or {}).get("willing_to_relocate")) == "yes"
    if not willing or not meaning._in_us(q.row) or reading.foreign(q.raw) or any(len(norm(o).split()) > 1 for o in q.options) or not _in_my_dates(q) or q.has("current\\w*|need|require|want|prefer|visa"):
        return None
    if not re.search(r"\b(?:able|willing|can you|will you|would you|open|comfortable)\b", q.asked) or not re.search(r"\byour own (?:housing|relocation|expense|cost|transportation|accommodation)\b|\bwithout (?:any )?(?:relocation |housing )?(?:assistance|support)\b", q.asked):
        return None
    if not _NEG.search(re.sub(r"\bwithout (?:any )?(?:relocation |housing )?(?:assistance|support)\b", " ", q.text)):
        return q.yn(True, neg_ok=True)   # that "without" is the question itself
    return q.yn(True)


_FOR_WEEKS = re.compile(r"(?i),? for (?:all |the (?:full |entire )?)?(\d{1,2})[ -]weeks?(?: (?:during|of|in|over) (?:the|this|our) (?:summer |entire |full )?(?:internship|program|summer|co-op)(?: program)?)?(?=\s*[?.]?\s*$)")


_NO_MOVING_MONEY = re.compile(r"(?i)(?<=[?.])\s*(?:please )?note(?: that)?,?(?: while this (?:role|position|internship) is paid,)? (?:a |any )?(?:separate )?(?:relocation|housing)(?: or (?:relocation|housing))? (?:stipend|assistance|support|allowance)s? "
                              r"(?:will not be|is not|are not|isn['\u2019]t|won['\u2019]t be) (?:provided|offered|available|included)\.?\s*$")
_ALL_ALONG = re.compile(r"(?i),? (?:during|throughout|for) (?:the|this|our|your) (?:(?:entire |full |whole )?(?:duration|length) of (?:the|this|our|your) )?(?:summer )?(?:internship|role|program|position)(?:['\u2019]s (?:entire |full )?duration)?(?=\s*\??\s*$)")


# "Other than for reasons of religion or disability, can you be on site four days a week?": those reasons are left out of what is asked
_ELSE_MOVE = re.compile(r"(?i)^\s*are you able to work\b[^?]*\blocation\b[^?]*\?\s*if not,\s*(?=are you willing to relocate\b[^?]*\?\s*$)")   # yes to the second is yes to both
_BY_MARRIAGE = re.compile(r"\bbased on (?:your |a )?(?:status as (?:a |the )?|being (?:a |the )?)?(?:dependent )?spouse of (?:an? )?(?:h ?1b|l ?1|e ?[123]|visa)\b|\bbased on (?:your )?(?:h ?4|l ?2) (?:spous\w+ |dependent )?(?:status|visa)\b")
_CARVED_OUT = re.compile(r"(?i)\bother than for reasons related to your religion, (?:a )?disability,? or (?:a )?medical condition,\s*|\s+and the company provides reasonable accommodations?\b[^.?]*(?=\.)")


def answer(intent: str, field: dict, profile: dict, row, said: dict[str, str] | None = None) -> object | None:
    """The applicant's answer to a question of this meaning, in the field's own terms; None means ask."""
    if intent in ("city", "city_state") and field.get("kind") in _TEXT and not field.get("options") and re.match(r"(?:(?:home|current|mailing|full) )?address\b", norm(field.get("label"))):
        a, asks = (profile.get("contact") or {}).get("address") or {}, norm(field.get("label"))
        if not re.search(r"\binclud\w+ (?:your |the )?city\b|\bstreet\b.*\bcity\b", asks) or re.search(r"\b(?:address (?:of|where)|no|not|only|line|2|during|employer|school)\b", asks) or not all(a.get(k) for k in ("street", "city", "state", "zip")):
            return None
        line = f"{', '.join(str(a[k]) for k in ('street', 'line2', 'city') if a.get(k))}, {a['state']} {a['zip']}"
        return f"{line}, {a['country']}" if a.get("country") and re.search(r"\bcountry\b", asks) else line   # "Address. Include your city and country"
    if intent == "experience_which" and len(field.get("options") or []) > 1:
        return _tools_used(_Q(field, profile, row, dict(meaning._setup()) if said is None else said))
    if intent == "experience_years":
        asked = _Q(field, profile, row, dict(meaning._setup()) if said is None else said)
        return value if (value := _software_months(asked)) is not None else _no_professional_years(asked)
    if intent == "conflict":
        return _no_conflict(_Q(field, profile, row, dict(meaning._setup()) if said is None else said))
    if intent in UNANSWERABLE or intent not in _HANDLERS or intent not in INTENTS:
        return None
    if re.search(r"(?i)\[(?:insert )?(?:the )?(?:country|company|state|city|location|name|date|role|position|job)(?: name| title)?\]", str(field.get("label") or "")):
        return None   # "authorized to work in [Country]?": the employer never filled it in
    if intent in ("onsite_ok", "relocate_ok", "local_or_relocate", "hours", "fulltime_ok", "weeks_ok", "dates_ok") and re.search(r"(?i)\b(?:unpaid|without (?:any )?(?:pay|compensation|salary)|for free|volunteer\w*)\b", str(field.get("label") or "")):
        return None   # setup never agreed to work for nothing
    if intent == "onsite_ok" and (re.search(r"(?i)\b(?:school|academic) year\b|\bsemesters?\b|\bwhile (?:in school|taking classes|classes are)\b", str(field.get("label") or ""))
                                  or re.search(r"(?i)\b(?:citizen\w*|visas?|sponsor\w*|(?:legally|work) authori[sz]\w*|authori[sz]ed to work|clearances?|export|itar|green card|permanent resident|non-?compete|convict\w*)\b", str(field.get("label") or ""))):
        return None   # setup's yes is about the summer; and a legal condition in the same question isn't answered by it
    if intent == "onsite_ok" and (long := _FOR_WEEKS.search(str(field.get("label") or ""))):   # "in person for 12 weeks": the weeks have to fit, then where the work is
        mine = re.fullmatch(r"(\d{1,2}) weeks?", norm((dict(meaning._setup()) if said is None else said).get("How many weeks or months are you available for an internship?")))
        if not mine or int(long[1]) > int(mine[1]):
            return None
        return answer(intent, {**field, "label": _FOR_WEEKS.sub("", field["label"], count=1)}, profile, row, said)
    if intent == "onsite_ok" and (plain := _NO_MOVING_MONEY.sub("", str(field.get("label") or ""), count=1)) != field.get("label"):   # paying for the move has its own answer in setup
        pays = _Q(field, profile, row, dict(meaning._setup()) if said is None else said).flag("Would you pay for your own housing and move") is True
        return answer(intent, {**field, "label": plain}, profile, row, said) if pays else None
    if intent in ("local_or_relocate", "relocate_ok", "onsite_ok") and (plain := _ELSE_MOVE.sub("", str(field.get("label") or ""), count=1)) != field.get("label"):
        return answer("relocate_ok", {**field, "label": plain[:1].upper() + plain[1:]}, profile, row, said)
    if intent == "onsite_ok" and (plain := _CARVED_OUT.sub("", str(field.get("label") or ""), count=1)) != field.get("label"):
        return answer(intent, {**field, "label": plain}, profile, row, said)
    if intent == "onsite_ok" and (plain := _ALL_ALONG.sub("", str(field.get("label") or ""), count=1)) != field.get("label"):
        return answer(intent, {**field, "label": plain}, profile, row, said)
    q = _Q(field, profile, row, dict(meaning._setup()) if said is None else said)
    if intent in ("local_or_relocate", "relocate_ok", "onsite_ok", "transport") and q.has("housing|own expense|your own cost|not (?:be )?(?:provided|reimbursed|covered)|without (?:relocation )?assistance"):
        return _own_cost(q)
    value = _HANDLERS[intent](intent, q)
    if intent in ("clearance_held", "clearance_obtain") and (said_so := _clearance_choice(q)) is not None:
        value = said_so
    if not _fits(q, value) and intent in _STATUS_ASKS:
        value = _status_choice(q)
    if value == "No" and _would_move_there(intent, q):
        return "No, but I'm willing to move there for the internship"
    return value if _fits(q, value) else None
