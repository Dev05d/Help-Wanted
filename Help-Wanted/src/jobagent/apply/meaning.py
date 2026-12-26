"""What a question asks, whatever its wording: a script, no model.

A label is read in steps. Phrases that mean the same become one token ("authorized to work", "right to work" -> AUTH).
Then every word left over has to be harmless filler ("are", "you", "the", "position") or the company's name. One word
that nothing explains ("not", "without", "family", "Canada", "after graduation") means the question may ask something
else, and the answer is None: the job waits for the applicant. So the script never has to know every trap in advance.

Two switches in settings.yaml, both off in the example:
- `applying.simple_answers`: everyday facts from setup (degree, graduation, enrollment, availability, relocation, on-site
  or hybrid work, how the job was found), and answers approved before when two questions come down to the same tokens
- `applying.match_meaning`: work authorization, sponsorship, 18 or older, and the home location
Essays, consents, preferences, export control and other legal questions are never answered here."""
from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache

import yaml

from .. import approvals, config, rules
from . import legal
from .legal import norm

_WORK = r"(?:work|be employed|employment)"
_LAW = r"(?:legally |lawfully |currently )*"
_THIS = r"(?:this|the|your|our|that)"
_ROLE = r"(?:position|role|job|internship|opportunity|opening)"
_US = r"(?:the )?(?:united states of america|united states|u s a|u s|usa)"

# in order: longer phrases first. Each is a whole-word match in norm(label).
_PHRASES = [(token, re.compile(rf"\b(?:{pattern})\b")) for token, pattern in (
    # when
    ("FUTURE", r"(?:either )?(?:now|currently|today|at this time|at present) (?:or|and or|and) (?:will you )?(?:at any time )?"
               r"in the (?:near )?future|(?:at any time )?in the (?:near )?future|at any (?:time|point)"),
    ("NOW", r"as of today s date|as of today|at this time|at present|currently|presently|now"),
    # sponsorship. "assistance to obtain work authorization" is sponsorship by another name
    ("SPONSOR", r"(?:employer |company )?sponsorship or other employer assistance to obtain extend or maintain "
                r"authori[sz]ation to work"),
    ("SPONSOR", r"(?:to )?commence (?:an immigration case sponsor|sponsor an immigration case|an immigration case)"
                r"(?: in order)? to employ you"),
    ("SPONSOR", r"(?:(?:u s|us|employment|work|employer|company|immigration|h ?1 ?b) )*(?:visa )?sponsorship"
                r"(?: (?:for|to (?:obtain|maintain|get|extend)) (?:an? |your )?(?:(?:employment|work|immigration) )?"
                r"(?:based )?(?:visa status|visa|status|(?:work |employment )?authori[sz]ation(?: to work)?))?"),
    ("SPONSORED", r"(?:(?:us|the company|an employer) )?to sponsor (?:you|your (?:employment |work )?visa)(?: for (?:an? )?"
                  r"(?:employment |work )?visa)?"),
    ("WILLING", r"(?:willing|able) to (?:work|come|commute)(?= (?:\w+ ){0,3}?(?:on ?site|on site|in person|office))"),
    # authorization
    ("AUTH", rf"{_LAW}(?:authori[sz]ed|eligible|permitted|allowed|entitled|able) to {_LAW}{_WORK}(?: (?:legally|lawfully))?"),
    ("AUTH", rf"(?:the )?(?:legal )?(?:right|authori[sz]ation|permission|eligibility) to {_LAW}{_WORK}(?: (?:legally|lawfully))?"),
    ("AUTH", r"(?:valid )?(?:legal )?(?:work|employment) (?:authori[sz]ation|eligibility)"),
    ("AUTH", rf"{_LAW}work (?:legally|lawfully)|(?:legally|lawfully) work"),
    # age
    ("AGE18", r"(?:at least|over(?: the age of)?|above(?: the age of)?|older than) (?:the age of )?18(?: years?)?"
              r"(?: (?:of age|old))?(?: or (?:older|over|above))?|"
              r"18(?: years?)?(?: (?:of age|old))?(?: (?:or|and) (?:older|over|above))"),
    # how they heard
    ("HEARD", r"how (?:did|have) you (?:first |initially |originally )?(?:hear|heard|learn|learned|find out|found out|find|"
              r"become aware|discover)(?: (?:about|of))?|where did you (?:first )?(?:hear|learn)(?: (?:about|of))?"),
    # where
    ("ONSITE", rf"(?:on ?site|on site|in person|in office|in {_THIS} (?:local )?office|from {_THIS} (?:local )?office|"
               rf"at {_THIS} (?:local )?office|in an office|in the office)"
               r"(?:(?: and| or)? (?:on ?site|in person|in office|in the office))*"),
    ("RELOCATE", rf"relocat(?:e|ing|ion)|move to the (?:job|work|office) location"),
    ("WILLING", r"(?:willing|able|open|comfortable|prepared|happy|ready)(?: (?:and|or) (?:willing|able|open))?(?: to| with)?"),
    # study
    ("ENROLLED", r"(?:enrolled|a (?:current )?student|a full time student|attending|studying)(?: full time)?"),
    ("SCHOOL", r"(?:(?:an? |the )?(?:accredited )?(?:four year |4 year )?(?:school|college|university|institution|"
               r"education program|degree program|degree seeking program|academic program))"
               r"(?:(?: or| and)? (?:an? )?(?:school|college|university|institution|education program|degree program|program))*"),
    # the job's own country, city or office
    ("HERE", rf"(?:in|for|within) (?:the )?(?:country|location) (?:(?:where|in which|for|of|that) )?(?:{_THIS} )?{_ROLE}"
             rf"(?: (?:is|you are applying(?: for| to)?|in which you are applying|for which you are applying))?"
             rf"(?: (?:located|based|for))?"),
    ("HERE", rf"in (?:the )?country (?:in which|where) you are applying(?: (?:for|to) (?:an? |{_THIS} )?{_ROLE})?"),
    ("HERE", rf"(?:to )?{_THIS} (?:job|work|office) location|to the area"),
    ("US", rf"(?:in|within|for) (?:{_US}|the us|us)(?= |$)(?<!for us)|{_US}|the us"),
)]
# words that change nothing about any of the questions below
_FILLER = set("""a an and any are as at be can could do does employer employed employment for from have in indicate is
job kind of on opportunity our please position role select that the there this to type us we will with within work working
would you your company internship need needed require required requires requiring necessary if""".split())
_IF_NEEDED = re.compile(r"\bif (?:(?:it is |it s )?(?:required|needed|necessary)|selected|hired|offered (?:the|this) (?:job|role|position))\b")
_IF = re.compile(r"\bif\b")
_DAYS = re.compile(r"\b(?:monday (?:to |through |thru )?friday|(?:up to )?(?:[1-5]|one|two|three|four|five) days (?:a|per|each) week|"
                   r"full time)\b")
_EXAMPLES = re.compile(r"(?i)\(\s*(?:i\.?\s*e\.?|e\.?\s*g\.?|for example|such as|including)[,:]?\s*[^()]{0,120}\)")
_EXAMPLE_WORDS = set("""e g i for example such as including etc or and the a an visa visas status student transfer transferring to
from h1b h 1b 1 b h1 b1 tn e3 o1 l1 sponsorship employment work based""".split())


def _plain_examples(raw: str) -> str:
    """Drop "(i.e. H1B, TN, etc.)": a bracket that only names work visas. Any other bracket stays and must be explained."""
    def one(m: re.Match) -> str:
        return " " if set(norm(m.group(0)).split()) <= _EXAMPLE_WORDS else m.group(0)
    return _EXAMPLES.sub(one, raw)


def _company_words(company: str) -> list[str]:
    """The full name first, then its first word. Never a word this script reads, so no company can hide one."""
    name = norm(company)
    first = name.split(" ")[0] if name else ""
    known = _FILLER | {"not", "no", "never", "non", "without", "now", "future", "sponsor", "visa", "citizen", "canada"}
    return [w for w in (name, first if len(first) > 3 else "") if w and w not in known and not any(p.fullmatch(w) for _, p in _PHRASES)]


def read(label, company: str = "") -> tuple[set[str], set[str]] | None:
    """(tokens, words nothing explains) of one question; None for what isn't one plain question."""
    raw = str(label or "")
    if raw.count("?") > 1 or len(raw) > 320 or any(c.isalpha() and not c.isascii() for c in raw):
        return None
    text = f" {norm(_plain_examples(raw))} "
    for word in _company_words(company):
        text = text.replace(f" {word} ", " COMPANY ")
    text = _IF_NEEDED.sub(" ", text)
    if _IF.search(text):
        return None   # "If you answered yes, ...": about something else on the form
    tokens = set()
    for token, pattern in _PHRASES:
        text, hits = pattern.subn(f" {token} ", text)
        tokens |= {token} if hits else set()
    if "ONSITE" in tokens:
        text = _DAYS.sub(" ", text)
    left = {w for w in text.split() if w not in _FILLER and w not in tokens and w != "COMPANY"}
    return tokens, left


_ANYWHERE = re.compile(r"|remote|hybrid|on ?site|flexible|various|multiple(?: locations)?|\d+ (?:more )?locations?")


def _in_us(row) -> bool:
    """At least one place says it is in the U.S., and no other one could be anywhere else. A bare "Toronto", or a name nobody
    here knows, is not the U.S. (owner, 2026-12-23: U.S. jobs only)."""
    try:
        places = json.loads(row["locations"] or "[]")
    except (KeyError, IndexError, TypeError, ValueError):
        return False
    if not isinstance(places, list) or not all(isinstance(p, str) for p in places):
        return False
    signs = [rules.us_sign(p) for p in places if not _ANYWHERE.fullmatch(norm(p))]
    return bool(signs) and all(s is True for s in signs)


def _places(row) -> set[str]:
    """The words of the job's own locations, so "relocate to San Francisco" can be explained by them."""
    try:
        text = norm(" ".join(json.loads(row["locations"] or "[]")))
    except (KeyError, IndexError, TypeError, ValueError):
        return set()
    known = {"sf": "san francisco bay area ca california", "nyc": "new york city ny", "la": "los angeles ca california"}
    words = set(text.split())
    for short, full in known.items():
        if short in words or full.split()[0] in words and full.split()[1] in words:
            words |= {short} | set(full.split())
    return words - {"remote", "hybrid", "not", "no"}


def _without_extras(label: str, company: str) -> str:
    """The label without "select all that apply" and a legal suffix right after the company's own name. Harmless for
    "how did you hear" only: `fact` reads no other question this way."""
    text = re.sub(r" (?:select|check) all that apply(?= )", "", f" {norm(label)} ")
    for word in _company_words(company):
        text = re.sub(rf"(?<= {re.escape(word)}) (?:inc|llc|ltd|corp|co)(?= )", "", text)
    return text.strip()


def fact(field: dict, row, company: str = "") -> str | None:
    """The one setup fact this question asks for, or None. Says nothing about the answer."""
    label = field.get("label") or ""
    if norm(label) == "location" and field.get("kind") == "combobox" and not field.get("options"):
        return "home"
    if (got := read(label, company)) is None:
        return None
    if "HEARD" in got[0] and (got := read(_without_extras(label, company), company)) is None:
        return None
    tokens, left = got
    here = tokens & {"US", "HERE"}
    core = tokens - {"US", "HERE"}
    words = norm(label)
    legal_ok = not left and ("US" in tokens or _in_us(row))
    if core in ({"SPONSOR"}, {"SPONSOR", "NOW"}, {"SPONSORED"}, {"SPONSORED", "NOW"}) and legal_ok:
        # "do you require", not "do we offer"
        return "sponsor_now" if re.search(r"\b(require|need)\b", words) else None
    if core in ({"SPONSOR", "FUTURE"}, {"SPONSORED", "FUTURE"}) and legal_ok:
        return "sponsor" if re.search(r"\b(require|need)\b", words) else None
    if core in ({"AUTH"}, {"AUTH", "NOW"}) and legal_ok and not re.search(r"\b(require|need|any employer)\b", words):
        # "are you able to work for us?" is about time, not about the law
        return "authorized" if here or re.search(r"\b(legal|lawful|authori[sz]|eligib|right|permitted)", words) else None
    if core in ({"AGE18"}, {"AGE18", "NOW"}) and not left and not here:
        return "adult"
    if core == {"HEARD"} and not left - {"before", "applying", "opening", "posting"} and not here and not re.search(r"\bwork(ing)?\b", words):
        return "heard"
    if core in ({"RELOCATE", "WILLING"}, {"RELOCATE", "WILLING", "ONSITE"}) and left <= _places(row) | {"summer", "area", "office"} and _in_us(row):
        return "relocate"
    if core == {"ONSITE", "WILLING"} and left <= _places(row) | {"office"} and _in_us(row):
        return "onsite"
    if (core in ({"ENROLLED", "SCHOOL"}, {"ENROLLED", "SCHOOL", "NOW"}, {"ENROLLED", "NOW"}) or core == {"ENROLLED"} and "student" in words) \
            and not left and not here:
        return "enrolled"
    return None


@lru_cache
def _setup() -> tuple[tuple[str, str], ...]:
    """(question in plain words, answer) from answers.yaml, without those that say they differ from job to job."""
    path = config.CONFIG_DIR / "answers.yaml"
    entries = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else []
    return tuple((str(e["ask"]), str(e["answer"])) for e in entries or [] if isinstance(e, dict) and e.get("ask")
                 and str(e.get("answer") or "").strip() and "FILL_IN" not in str(e["answer"])
                 and not re.search(r"(?i)differs per job|if a form", str(e["ask"])))


# ---- setup answers used as they are (owner, 2026-12-23: "it has a saved answer so just use this") -------------------------
@lru_cache
def _saved() -> tuple[tuple[str, str, str], ...]:
    """(pattern, question in plain words, answer) from answers.yaml, without those that differ from job to job."""
    path = config.CONFIG_DIR / "answers.yaml"
    entries = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else []
    known = dict(_setup())
    return tuple((str(e["match"]), str(e["ask"]), str(e["answer"])) for e in entries or [] if isinstance(e, dict) and e.get("match")
                 and str(e.get("ask") or "") in known)


_TURNS = re.compile(r"\b(not|no|never|none|without|unless|except|other than|outside|unable|cannot|can t|don t|isn t|aren t|haven t|neither|nor|if|"
                    r"explain|describe|which|what|who|why|how)\b")
_ASKS = re.compile(r"^(?:please (?:confirm|indicate|answer) )?(?:are|do|does|did|have|has|is|were|was|can|will|would) (?:you|your|any)\b")
_SANCTIONED = {"cuba", "iran", "north korea", "syria", "crimea", "crimea region of ukraine", "donetsk", "luhansk", "russia", "belarus", "sudan"}
_LIST_ASK = "Are you a citizen of any country on a list the form shows?"
_PAST_ASKS = ("Have you worked for this company before?", "Have you ever been employed by this company?")
_COUNTRY_WORDS = set("""is your most recent country of 1 citizenship or 2 permanent residency residence resident citizen citizens national one any
the following these listed countries are you currently a an and in region""".split())
_PAST_WORDS = set("""have you ever previously formerly been worked work working employed employee intern interned consultant for at by with this company our
us here or and in any capacity including as a an the contractor contract contingent worker temporary former current currently are before past one of
other its subsidiaries subsidiary affiliates affiliate group partner""".split())
_DENIES = {"i", "am", "do", "have", "never", "not", "a", "an", "at", "for", "by", "or", "the", "been", "worked", "employed", "don", "t"}
# capitalized, but no company's name
_NOT_NAMES = {"I", "Yes", "No", "US", "USA", "U.S", "United", "States", "Government", "Federal", "State", "Military", "Army", "Navy"}


def _stem(word: str) -> str:
    return re.sub(r"(?<=[a-z]{3})s$", "", word)


def _entry_words(pattern: str, ask: str) -> set[str]:
    plain = re.sub(r"\\\\?[a-z]", " ", pattern.lower())
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", f"{plain} {norm(ask)}")}


def names_in(label: str) -> list[str]:
    """Runs of capitalized words after the first word: the companies a question about past work names."""
    first = re.match(r"\W*\w+", label or "")
    rest = label[first.end():] if first else ""
    runs = re.findall(r"\b[A-Z][\w&.]*(?: [A-Z][\w&.]*)*", rest)
    return [r for r in runs if not set(r.split()) & _NOT_NAMES]


def _deny(options: list[str], text: str) -> str | None:
    """The one "No", when all it adds is the question said again."""
    hits = [o for o in options if norm(o).split(" ")[:1] == ["no"]]
    if len(hits) != 1:
        return None
    tail = set(norm(hits[0]).split(" ")[1:])
    said = set(text.split()) | _DENIES | {new for old, new in (("currently", "current"), ("contract", "contractor")) if old in text.split()}
    return hits[0] if tail <= said and (not tail or tail & {"not", "never", "don"}) else None


# after "have you worked here?": where people who work there now should apply. It asks nothing and changes no answer.
_INSIDERS = re.compile(r"(?i)\?\s*\(?(?:note: ?)?(?:current employees|if you are (?:a )?current(?:ly)? (?:an )?employee[sd]?(?: here)?)\s*[:,-]?\s*"
                       r"(?:please |should |must )*(?:apply|log ?in|sign in)\b(?:(?!\b(?:yes|no|answer|select)\b)[^.?!])*[.)]*$")


def saved(field: dict, profile: dict, company: str = ""):
    """(the setup question, its answer) when the form asks just that: every word has to come from the setup question, its
    pattern, plain filler or the company's name. One word more and the applicant is asked."""
    label, options, kind = str(field.get("label") or "").strip(), list(field.get("options") or []), field.get("kind")
    label = _INSIDERS.sub("?", label)
    text = norm(label)
    if kind not in ("radio", "buttons", "select", "combobox") or not options or label.count("?") != 1 or not label.strip().endswith("?") \
            or len(label) > 320 or _TURNS.search(text) or not _ASKS.match(text) or legal.HOLD(label, options) \
            or legal.categories(label, options) & {"consent", "secret", "identity", "address"} or any(c.isalpha() and not c.isascii() for c in label):
        return None
    plain = f" {text} "
    for word in _company_words(company):
        plain = plain.replace(f" {word} ", " ")
    found = {ask: norm(a) for _, ask, a in _saved()}
    # a list of countries: only sanctioned ones, and never one the applicant has named as their own
    ours = {norm(c) for c in _citizen_of(profile)}
    if (said := next((a for ask, a in found.items() if ask.startswith(_LIST_ASK)), "")) == "no" and re.search(r"\b(countries|country)\b", text):
        rest, seen = plain, set()
        for name in sorted(_SANCTIONED, key=len, reverse=True):
            if f" {name} " in rest:
                rest, seen = rest.replace(f" {name} ", "  "), seen | {name}
        if seen and ours and not ours & seen and set(rest.split()) <= _COUNTRY_WORDS and (pick := _deny(options, text)):
            return _LIST_ASK, pick
        return None
    # "No" to having worked at this company, for every company; answers.py checks the names against the resumes
    if all(found.get(ask) == "no" for ask in _PAST_ASKS) and re.search(r"\b(worked|employed|employee|contractor|contingent worker)\b", text) \
            and re.match(r"(?:have you (?:ever |previously |been )|are you (?:currently |a former |a current ))", text):
        names = {w for run in names_in(label) for w in norm(run).split()}
        if set(plain.split()) <= _PAST_WORDS | names and (company and plain != f" {text} " or names or re.search(r"\b(us|here|this company|our)\b", text)) \
                and (pick := _deny(options, text)):
            return _PAST_ASKS[1], pick
        return None
    hits = [(ask, norm(a)) for pattern, ask, a in _saved() if re.search(pattern, label, re.IGNORECASE)]
    if not hits or len({a for _, a in hits}) != 1 or hits[0][1] not in ("yes", "no"):
        return None
    words = {_stem(w) for w in plain.split() if w not in _FILLER | {"you", "your", "any", "ever", "been", "has"}}
    for pattern, ask, _ in _saved():
        if (ask, hits[0][1]) not in hits or not words <= _entry_words(pattern, ask):
            continue
        if hits[0][1] == "yes" and " or " in ask:
            return None   # yes to one of two things doesn't say which
        if (value := legal._boolean(hits[0][1] == "yes", field, text)) is not None:
            return ask, value
    return None


_PHONE_ASK = "What type of phone number is yours?"
_PHONE_TYPE = re.compile(r"phone (?:number |device )?type|type of phone(?: number| device)?")


def _phone_type(field: dict) -> str | None:
    """The saved phone type for a box labelled just that. A list that wasn't read yet is checked when it is opened:
    the value has to be one of its options, or the job stops."""
    from .forms import best_option
    label, options = norm(field.get("label") or ""), [o for o in field.get("options") or [] if o]
    said = {a.strip() for _, ask, a in _saved() if ask.startswith(_PHONE_ASK)}
    if not _PHONE_TYPE.fullmatch(label) or len(said) != 1 or not re.fullmatch(r"\w+(?: \w+)?", value := said.pop()):
        return None
    if options:
        return best_option(value, options)
    return value if field.get("kind") in ("combobox", "text") else None


_PAY_ASK = "What pay do you expect?"
_PAY = r"(?:salary|pay(?: rate)?|compensation|wages?|(?:hourly|annual|yearly) (?:salary|pay|rate|wage|compensation))"
_PAY_LABEL = re.compile(rf"(?:(?:what (?:is|are)|please (?:tell us|provide|enter|state|share|list|indicate)) )?(?:your )?(?:(?:desired|expected) {_PAY}"
                        rf"(?: expectations?)?|{_PAY} expectations?)(?: for this (?:role|position|job|internship))?|what (?:salary|pay|compensation) do you expect")


def _pay(field: dict) -> str | None:
    """The saved pay expectation, word for word, for a box that asks just that. A bare number that is plainly by the hour
    doesn't answer a question about a year, nor the other way round."""
    label = norm(field.get("label") or "")
    said = {str(a).strip() for _, ask, a in _saved() if ask.startswith(_PAY_ASK)}
    if field.get("kind") not in ("text", "textarea", "number") or not _PAY_LABEL.fullmatch(label) or len(said) != 1 or len(value := said.pop()) > 60:
        return None
    if (number := re.fullmatch(r"\$?([\d,]+)(?:\.\d+)?", value)):
        amount = int(number.group(1).replace(",", "") or 0)
        if re.search(r"\b(annual|yearly)\b", label) and amount < 1000 or "hourly" in label and amount >= 1000:
            return None
    elif field.get("kind") == "number":
        return None
    return value


def _citizen_of(profile: dict) -> list[str]:
    listed = (profile.get("work_authorization") or {}).get("citizenship") or []
    return [x for c in ([listed] if isinstance(listed, str) else listed) for x in str(c).split(",") if norm(x)]


def _setup_yes_no(profile: dict, key: str) -> bool | None:
    """A yes/no the applicant gave in setup; None when it isn't a plain yes or no."""
    if key == "relocate":
        said = str((profile.get("defaults") or {}).get("willing_to_relocate") or "")
    else:
        ask = {"adult": "Are you at least 18?", "onsite": "Can you work on site or in the office?",
               "enrolled": "Are you currently enrolled as a student?"}[key]
        said = next((a for q, a in _setup() if q == ask), "")
    return {"yes": True, "no": False}.get(norm(said))


def _status_option(options, work: dict) -> str | None:
    """One option that covers both U.S. citizens and permanent residents, when the profile says one of them is true."""
    named = [o for o in options if re.search(r"\b(u s|us) citizen\b", norm(o)) and re.search(r"\bresident\b|\bgreen card\b", norm(o))
             and not re.search(r"\b(not|neither|nor)\b", norm(o))]
    true = work.get("us_citizen_or_permanent_resident") is True and work.get("requires_sponsorship_now_or_future") is False
    return named[0] if true and len(named) == 1 else None


def _authorized_status(field: dict, options, work: dict, company: str) -> str | None:
    """"Are you authorized to work for any employer in the U.S.?" with the status in the choices: the one "Yes" that
    covers a citizen and a permanent resident alike, when setup says one of them is true and no sponsor is needed."""
    got = read(field.get("label"), company)
    if got is None or got[1] or got[0] not in ({"AUTH", "US"}, {"AUTH", "NOW", "US"}):
        return None
    if re.search(r"\b(require|need)\b", norm(field.get("label"))):
        return None
    named = [o for o in options if re.match(r"yes\b", norm(o)) and re.search(
        r"\b(?:as an?|i am an?) (?:(?:u s|us) )?citizen or (?:an? )?(?:u s|us) (?:lawful )?permanent resident\b", norm(o))
             and not re.search(r"\b(not|neither|nor)\b", norm(o))]
    true = work.get("us_citizen_or_permanent_resident") is True and work.get("requires_sponsorship_now_or_future") is False \
        and work.get("authorized_to_work_in_us") is True
    return named[0] if true and len(named) == 1 else None


def from_facts(field: dict, profile: dict, row, company: str = ""):
    """(fact, answer) for a question that asks for one setup fact in any wording, else None."""
    options, kind = list(field.get("options") or []), field.get("kind")
    work = profile.get("work_authorization") or {}
    if options and legal.category(field.get("label")) == "authorization" and "SPONSOR" in (_loose(field.get("label"), company)) \
            and (pick := _status_option(options, work)) and _in_us(row):
        return "status", [pick] if kind == "checkbox" else pick
    if options and (pick := _authorized_status(field, options, work, company)):
        return "status", [pick] if kind == "checkbox" else pick
    if (what := fact(field, row, company)) is None:
        return None
    if what == "home":
        value = legal.answer({**field, "label": "Current location"}, profile)
        return (what, value) if value else None
    if what == "heard":
        said = str((profile.get("defaults") or {}).get("how_did_you_hear") or "").strip()
        if not said:
            return None
        if options:
            pick = heard_pick(options, said, company)
            return (what, [pick] if kind == "checkbox" else pick) if pick else None
        return (what, said) if kind in ("text", "textarea") else None
    if what in ("sponsor", "sponsor_now"):
        want = work.get("requires_sponsorship_now_or_future")
        if want is True and what == "sponsor_now":
            return None   # "yes, now or later" doesn't say whether it is needed today
    elif what == "authorized":
        want = work.get("authorized_to_work_in_us")
    else:
        want = _setup_yes_no(profile, what)
    if not isinstance(want, bool):
        return None
    value = legal._boolean(want, field, norm(field.get("label")))
    if value is None:
        return None
    return what, [value] if kind == "checkbox" and isinstance(value, str) else value


def _loose(label, company: str) -> set[str]:
    """The tokens in a label, leftovers allowed: only for a choice whose options state the whole fact themselves."""
    text = f" {norm(_plain_examples(str(label or '')))} "
    return {token for token, pattern in _PHRASES if pattern.search(text)}


# ---- answers approved before ------------------------------------------------------------------------------------------
_SAME = [(re.compile(rf"\b(?:{pattern})\b"), word) for pattern, word in (
    (r"what s", "what is"), (r"favou?rite|preferred|most (?:interested|excited)|primarily interested|most interest(?:s|ed)|prefer", "PREFER"),
    (r"start(?:ing)? date|date of availability|available (?:start|to start)(?: date)?|when (?:can|could|are) you (?:able to |available to )?"
     r"(?:start|begin)|earliest (?:start|available) date", "START"),
    (r"salary|compensation|pay(?:rate| rate)?|wages?", "PAY"), (r"expect(?:ed|ations?)?|desired|requirements?", "EXPECT"),
    (r"programming languages?|coding languages?", "PROGLANG"), (r"graduat(?:e|ion|ing)(?: date)?", "GRADUATE"),
    (r"offices?|locations?|sites?", "PLACE"), (r"teams?|groups?", "TEAM"), (r"engineering|engineer|software engineering", "ENGINEERING"),
    (r"interns?|internships?", "INTERN"))]
_PLAIN = _FILLER - {"can", "could", "will", "would", "did", "have", "need", "require", "from", "if", "with", "within"} | \
    {"what", "which", "i", "me", "my", "it", "s", "tell", "let", "know", "about", "were", "was", "these", "those", "following"}


def concepts(label, company: str = "") -> frozenset[str] | None:
    """What a question comes down to: its meaning words, whatever their order. None when it is too long to trust."""
    raw = str(label or "")
    text = f" {norm(raw)} "
    if raw.count("?") > 1 or len(raw) > 160 or _IF.search(text) or any(c.isalpha() and not c.isascii() for c in raw):
        return None
    for word in _company_words(company):
        text = text.replace(f" {word} ", " ")
    # "this job" is only the job applied for; "current employer", "current position" and "job type" are different questions
    text = re.sub(rf" (?:this|the|our|that) (?:open )?{_ROLE}(?= )", " ", text)
    text = re.sub(r"\b(?:position|role|job)\b", "JOB", text)
    for pattern, word in _SAME:
        text = pattern.sub(f" {word} ", text)
    # "can you" and "do you", "will you" and "did you" ask different things: the first of them stays
    lead = re.search(r"\b(how many|how much|how long|how|when|where|who|why|can|could|will|would|did|have|are|do|is)\b", text)
    words = {re.sub(r"(?<=[a-z]{3})s$", "", w) if w.islower() else w for w in text.split() if w not in _PLAIN - {"employer", "kind", "type"}}
    return frozenset(words | {f"<{lead.group(1)}>"} if lead and lead.group(1) not in ("are", "do", "is") else words) if words else None


def _fits(field: dict, value, old_options) -> bool:
    """The saved value can be given here as it is: the same choices, or plain text for a plain text box."""
    options = field.get("options") or []
    if options or old_options:
        return sorted(map(norm, options)) == sorted(map(norm, old_options))
    return field.get("kind") in ("text", "number", "date") and isinstance(value, str) and len(value) <= 120


def from_approved(field: dict, company: str, job_id: str):
    """(the earlier question, its answer) for one the applicant already answered in other words, else None."""
    label, options = field.get("label") or "", field.get("options") or []
    if field.get("kind") in ("textarea", "file", "checkbox_single") or legal.categories(label, options) or legal.HOLD(label, options):
        return None
    if (mine := concepts(label, company)) is None:
        return None
    found = []
    for a in approvals.usable(company, job_id):
        if legal.categories(a["label"], a["key"][2]) or a["key"][1] != field.get("kind") or concepts(a["label"], a["company"] or company) != mine:
            continue
        if _fits(field, a["value"], a["key"][2]):
            here = {norm(o): o for o in options}
            value = a["value"]
            if options:
                value = [here[norm(v)] for v in value] if isinstance(value, list) else here[norm(value)]
            found.append((a["label"], value))
    values = {json.dumps(v) for _, v in found}
    return found[0] if len(values) == 1 else None   # two earlier answers that disagree: ask


# ---- everyday facts that take a little arithmetic -----------------------------------------------------------------------
_MONTHS = {m: i for i, m in enumerate("january february march april may june july august september october november "
                                      "december".split(), 1)}
_WHEN = re.compile(rf"\b({'|'.join(_MONTHS)}) (20\d\d)\b")
_NUMBERS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                       "fifteen sixteen".split())}


def _only(text: str, allowed: str) -> bool:
    """Every word is filler or one of `allowed`."""
    return set(text.split()) <= _FILLER | set(allowed.split())


def _span(profile: dict) -> tuple[int, int] | None:
    """The applicant's availability as months counted from year 0: "March 2030 to May 2030"."""
    said = re.sub(rf"\b({'|'.join(_MONTHS)}) (to|through|until) ((?:{'|'.join(_MONTHS)}) (20\d\d))\b", r"\1 \4 \2 \3", norm(profile.get("availability")))   # "May to August 2027"
    found = _WHEN.findall(said)
    ends = [int(y) * 12 + _MONTHS[m] for m, y in found]
    return (ends[0], ends[1]) if len(ends) == 2 and ends[0] <= ends[1] else None


def _weeks_ok(label: str, profile: dict) -> bool | None:
    """"It starts in March or April 2030. Are you available for the full 10 weeks?" """
    text = norm(label)
    m = re.search(r"\b(\d{1,2}|" + "|".join(_NUMBERS) + r") weeks?\b", text)
    said = next((a for q, a in _setup() if q.startswith("How many weeks or months are you available")), "")
    mine, span = re.fullmatch(r"(\d{1,2}) weeks?", norm(said)), _span(profile)
    rest = _WHEN.sub(" ", re.sub(rf"\b({'|'.join(_MONTHS)}) or (?=(?:{'|'.join(_MONTHS)}) 20\d\d)", " ", text))
    if not (m and mine and span) or len(re.findall(r"\bweeks?\b", text)) != 1 or not _only(
            rest.replace(m.group(0), " "), "start starts starting date falls begin begins beginning available duration full entire "
            "summer program length or be commit"):
        return None
    weeks = int(m.group(1)) if m.group(1).isdigit() else _NUMBERS[m.group(1)]
    years = {int(y) for _, y in _WHEN.findall(text)}
    if len(years) > 1:
        return None
    months = [years and max(years) * 12 + _MONTHS[w] for w in text.split() if w in _MONTHS] if years else []
    if weeks > int(mine.group(1)) or any(not span[0] <= n for n in months):
        return None   # longer or earlier than the applicant said: theirs to decide
    last = max(months, default=span[0])
    return True if (span[1] - last + 1) * 30 >= weeks * 7 else None


def _current(profile: dict) -> dict:
    return next((e for e in profile.get("education") or [] if e.get("expected")), {})


_LEVELS = {"bachelor": r"bachelor(?: ?s)?|undergraduate|ba|bs", "master": r"master(?: ?s)?|ms", "phd": r"ph ?d|doctorate|doctoral"}


def _levels_in(text: str) -> set[str]:
    return {k for k, p in _LEVELS.items() if re.search(rf"\b(?:{p})\b", text)}


_LINK_WORDS = {"linkedin", "linked", "in", "github", "git", "hub", "website", "personal", "portfolio", "site", "url", "urls", "link", "links", "your", "and", "or", "optional", "profile", "profiles", "if",
               "applicable", "please", "share", "provide", "include", "any", "a", "the", "to", "other"}


def _spelled_out(field: dict, profile: dict, row):
    """A box or list that names a plain fact setup or the resume states outright. Only the whole label, never a part of it."""
    options, kind = [o for o in field.get("options") or [] if o], field.get("kind")
    text, box = norm(str(field.get("label") or "")), kind in ("text", "textarea") and not field.get("options")
    name, links = profile.get("name") or {}, profile.get("links") or {}
    if box and re.fullmatch(r"(?:your )?education(?:al)?(?: history| background)?", text):
        said = []
        for e in profile.get("education") or []:
            ends = [re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", str(e.get(k) or "")) for k in ("start", "end")]
            if not e.get("degree") or not e.get("school") or not all(ends):
                return None
            start, end = (f"{date(2000, int(x[2]), 1):%B} {x[1]}" for x in ends)
            major = next((a for q, a in _setup() if q == "What is your major?"), "") if e.get("expected") else ""
            said.append(f"{e['degree']}{f' in {major}' if major and norm(major) not in norm(e['degree']) else ''}, {e['school']}, {start} to {end}{' (expected)' if e.get('expected') else ''}")
        return ("education", "; ".join(said)) if said else None
    if box and re.fullmatch(r"preferred first(?: name)? (?:and )?last name|preferred (?:full )?name first (?:and )?last", text) and name.get("last"):
        return "preferred name", f"{name.get('preferred') or name.get('first')} {name['last']}"
    if box and set(text.split()) <= _LINK_WORDS:
        want = [k for k, pattern in (("linkedin", r"linked ?in"), ("github", r"git ?hub"), ("website", r"website|portfolio|personal site")) if re.search(rf"\b(?:{pattern})\b", text)]
        have = [(k, links.get(k)) for k in want]
        if len(want) > 1 and all(v for _, v in have):
            return "links", ", ".join(f"{ {'linkedin': 'LinkedIn', 'github': 'GitHub', 'website': 'Website'}[k]}: {v}" for k, v in have)
    if box and re.match(r"(?:please )?(?:share|provide|include|add)? ?(?:your|any) (?:urls?|links?|git ?hub|linked ?in|(?:personal )?website|portfolio)\b", text) and len(text.split()) <= 45 \
            and not re.search(r"\b(?:why|describe|explain|proud\w*|favou?rite|best|project|what|how)\b|#1", str(field.get("label")).lower()):   # "Your URLs: GitHub, LinkedIn, website, whatever": the ones setup has
        want = [k for k, pattern in (("linkedin", r"linked ?in"), ("github", r"git ?hub"), ("website", r"website|portfolio|personal site")) if re.search(rf"\b(?:{pattern})\b", text)]
        if len(want) > 1 and all(links.get(k) for k in want):
            return "links", ", ".join(f"{ {'linkedin': 'LinkedIn', 'github': 'GitHub', 'website': 'Website'}[k]}: {links[k]}" for k in want)
    if kind in ("text", "email") and not options and re.match(r"e ?mail (?:address )?(?:we will (?:contact|email|reach|use)|if you are an? (?:current )?\w+ employee)", text) and "?" not in str(field.get("label")):
        return "email", (profile.get("contact") or {}).get("email")
    home = (profile.get("contact") or {}).get("address") or {}
    from .forms import _US_STATES
    if options and kind != "checkbox" and re.fullmatch(r"(?:your )?(?:current )?(?:location|state)(?: of residence)?", text) and len(options) >= 40 and home.get("state") in options \
            and sum(norm(o) in {norm(v) for v in _US_STATES.values()} for o in options) >= 40:
        return "state", home["state"]
    if m := re.fullmatch(r"do you have (?:any )?(?:prior |previous |hands on |some )*experience (?:with|in|using|programming in|coding in)(?: programming in)? (\w+(?: \w+)?)", text):
        from .answers import resume_key, resume_skills
        if m[1] in {norm(x) for x in resume_skills(resume_key(row))}:   # the resume lists it by this name
            return "on the resume", _boolean_yes(field, text)
    return None


def _boolean_yes(field: dict, text: str):
    return legal._boolean(True, field, text) if field.get("options") else "Yes"


def everyday(field: dict, profile: dict, row, company: str = ""):
    """(what it asks, answer) for a simple question that setup answers with a little arithmetic, else None."""
    label, options, kind = str(field.get("label") or ""), list(field.get("options") or []), field.get("kind")
    text = norm(label)
    if (plain := _spelled_out(field, profile, row)) and plain[1]:
        return plain
    if re.fullmatch(r"if employee referral was selected for how did you hear about this (?:job|position|role) please (?:type|enter|write) "
                    r"the (?:full )?name of the (?:referring )?employee(?: who referred you)? if not please (?:type|enter|write)(?: in)? n a", text):
        return ("no referral", "N/A") if kind == "text" else None
    if label.count("?") > 1 or len(label) > 420 or re.search(
            r"\b(not|no longer|without|unless|except|never|outside|why|describe|explain|prefer\w*|interested)\b", text):
        return None
    for word in _company_words(company):
        text = f" {text} ".replace(f" {word} ", " ").strip()
    school = _current(profile)
    level = config.degree_level(school) if school else ""

    def yes_no(want: bool | None):
        return None if want is None else legal._boolean(want, field, text)

    if re.fullmatch(r"(?:please )?(?:provide|enter|share|tell us|what is|indicate) your (?:date of availability|availability|"
                    r"available dates|dates of availability)(?: for this (?:internship|position|role))?", text):
        said = str(profile.get("availability") or "").strip()
        return ("availability", said) if kind in ("text", "textarea") and said and not options else None
    if re.fullmatch(r"(?:what|which) (?:school|college|university|college or university|school or university) "
                    r"(?:are you (?:currently )?(?:attending|enrolled (?:in|at))|do you (?:currently )?attend)", text):
        now = [e for e in profile.get("education") or [] if e.get("expected")]
        said = str(now[0].get("school") or "").strip() if len(now) == 1 else ""
        return ("school", said) if kind == "text" and said and not options else None
    if "week" in text and "available" in text and (value := yes_no(_weeks_ok(label, profile))):
        return "availability", value
    if level in _LEVELS and re.search(r"\bpursuing\b|\bworking (on|towards?)\b", text) and "degree" in text:
        if not _only(text, "currently pursuing on toward towards degree or bachelor bachelors master masters s ph d phd "
                           "doctorate undergraduate what level type which"):
            return None
        fits = [o for o in options if _levels_in(norm(o)) == {level}
                and re.fullmatch(rf"(?:{_LEVELS[level]})(?: degree)?", norm(o))]
        if len(fits) == 1:
            return "degree", [fits[0]] if kind == "checkbox" else fits[0]
        asked = _levels_in(text)
        return ("degree", v) if asked and (v := yes_no(level in asked)) is not None else None
    if (m := re.match(r"(?:by|before) (\w+) (20\d\d) will you (?:have )?(?:obtain(?:ed)?|complete[d]?|earn(?:ed)?|receive[d]?) ", text)) \
            and m.group(1) in _MONTHS:
        end = re.fullmatch(r"(20\d\d)-(\d\d)", str(school.get("end") or ""))
        rest = text[m.end():]
        subject = next((s for s in ("computer science", "cybersecurity", "computer engineering", "mathematics") if s in rest), "")
        studies = norm(f"{school.get('degree')} {next((a for q, a in _setup() if q == 'What is your major?'), '')}")
        if not end or not subject or subject not in studies or _levels_in(rest) != {level} or not _only(
                rest.replace(subject, " "), "bachelor bachelors master masters s degree or related field accredited four year 4 "
                                            "institution university college"):
            return None
        due, mine = int(m.group(2)) * 12 + _MONTHS[m.group(1)], int(end.group(1)) * 12 + int(end.group(2))
        if due == mine and text.startswith("before"):
            return None
        return ("graduation", v) if (v := yes_no(mine <= due)) is not None else None
    if re.search(r"\bcurrently enrolled\b", text) and "?" in label:
        # "This role is only for enrolled students. Are you currently enrolled in ...?": the question stands on its own
        question = re.split(r"(?<=[.!])\s+", label.strip())[-1]
        if question != label and fact({**field, "label": question}, row, company) == "enrolled":
            return ("enrolled", v) if (v := yes_no(_setup_yes_no(profile, "enrolled"))) is not None else None
        return None
    if re.search(r"\bhybrid\b", text) and re.search(r"\bin office\b|\bonsite\b|\bon site\b|\bin person\b", text) and _in_us(row) and _only(
            text, "hybrid remote roles internship may be depending team location or some office attendance during matched re meet "
                  "requirement able willing onsite on site person per days week weekly model schedule work working comfortable"):
        return ("hybrid", v) if (v := yes_no(_setup_yes_no(profile, "onsite"))) is not None else None
    return None


_SITE_WORDS = set("the our a s company corporate official career careers job jobs web website websites site page com www via on through".split())


def _own_site(options: list[str], said: str, company: str) -> str | None:
    """"Initech Website", "Initech Careers Site": the company's own site, called by its name, when setup says the job was found there."""
    if not re.search(r"\b(?:company|careers?|employer)\b.*\b(?:site|website|page)\b", norm(said)):
        return None
    ours = {w for w in norm(company).split() if len(w) > 2}
    said_by = lambda o: norm(re.sub(r"(?i)^\s*(?:online|website|web|internet)\s*[-–—:]\s*|\s*[-–—(]\s*no (?:further |additional )?details? (?:needed|required)\)?\s*$", "", o)).replace(" or ", " ")  # noqa: E731
    hits = [o for o in options if (w := set(said_by(o).split())) & ours and w & {"website", "site", "page", "careers", "com"} and w <= ours | _SITE_WORDS]
    return hits[0] if len(hits) == 1 else None


def heard_pick(options: list[str], said: str, company: str = "") -> str | None:
    """The company's own site by its name, else the applicant's answer in the list's words."""
    return _own_site(options, said, company) or _heard_option(options, said, company)


def _heard_option(options: list[str], said: str, company: str = "") -> str | None:
    """The applicant's own answer, or the plainest true one: these jobs are found on public job lists."""
    site = r"(?:\w+ )?(?:career|careers|company|corporate) (?:web ?)?(?:site|page|website)(?: website)?|(?:our|agency|firm|employer|organi[sz]ation)(?: s)? (?:web ?)?(?:site|website)"
    if (name := norm(company)):   # a menu whose groups are "Initech Source", "Job Board", "Social Media"
        site += rf"|(?:{re.escape(name)}|{re.escape(name.split(' ')[0])}) sources?"
    board = r"(?:other )?(?:online |internet |external |public )?job (?:site|board|list)s?(?: other)?"
    other = r"other(?: media| sources?| (?:web ?)?sites?| please specify| not listed)?|(?:some)?(?:where|thing) else|elsewhere|none of the above(?: other)?"
    own = (board, other, site) if re.search(r"\bjob (?:board|site|list)", norm(said)) else (site, board, other)
    for pattern in (re.escape(norm(said)) if said else r"(?!)", *own):
        hits = [o for o in options if re.fullmatch(pattern, norm(o)) or re.fullmatch(pattern, norm(re.sub(r"\([^)]*\)", " ", o)))]   # "Job Board (Indeed, ...)"
        if hits:
            if pattern == other and re.search(r"\b(?:don t|dont|never|not)\b.*\bother\b", norm(next((a for q, a in _setup() if q.startswith('If you pick "Other"')), ""))):
                return None   # setup says never to pick it
            return hits[0] if len(hits) == 1 else None
    return None


_LEGAL_FACTS = {"authorized", "sponsor", "sponsor_now", "status", "adult", "home"}


def _on(name: str) -> bool:
    return (config.settings().get("applying") or {}).get(name) is True


def _is_past(ask: str) -> bool:
    return ask in _PAST_ASKS


def enabled() -> bool:
    return _on("match_meaning")


def answer(field: dict, profile: dict, row):
    """(why, value) for this question by its meaning, else None. Always None until the applicant turns this on."""
    if (hit := _answer(field, profile, row)) is None and (shown := legal.as_shown(field)) is not None:
        hit = _answer(shown, profile, row)
    return hit


_DEFENSE = re.compile(r"\b(?:comfortable|willing|ok|okay|open|happy)\b.{0,40}\b(?:defen[cs]e|military|dod)\b")
_NOT_ONLY_DEFENSE = re.compile(r"\b(?:not|uncomfortable|unwilling|objection\w*|clearances?|citizen\w*|serv(?:e|ed|ing)|join\w*|enlist\w*|deploy\w*|abroad|overseas|travel|relocat\w*|experience|ever)\b")


def _defense(field: dict):
    """"Are you comfortable working on defense contracts?", whatever is said before it: from the setup question about that."""
    from . import reading
    asked = norm(reading.question(field.get("label") or ""))
    said = norm(next((a for q, a in _setup() if q.startswith("Are you comfortable working on defense")), ""))
    if said not in ("yes", "no") or not _DEFENSE.search(asked) or _NOT_ONLY_DEFENSE.search(asked) or reading.asks(field.get("label") or "") > 1:
        return None
    return legal._yes_no(said == "yes", field.get("options") or [], asked)


def _answer(field: dict, profile: dict, row):
    simple = _on("simple_answers")
    if row is None or not (simple or enabled()):
        return None
    get = lambda k: str(row[k] or "") if k in row.keys() else ""  # noqa: E731
    if (hit := from_facts(field, profile, row, get("company"))) is not None:
        return (f"setup answer: {hit[0]}", hit[1]) if (enabled() if hit[0] in _LEGAL_FACTS else simple) else None
    label, options = field.get("label") or "", field.get("options") or []
    if (hit := saved(field, profile, get("company"))) is not None and (enabled() if legal.categories(label, options) or _is_past(hit[0]) else simple):
        return f"setup answer: {hit[0]}", hit[1]
    if simple and options and (hit := _spelled_out(field, profile, row)) and hit[0] == "state":
        return "setup answer: state", hit[1]   # a list of states with "Not a current U.S. resident" on top is about the address
    if not simple or legal.categories(label, options) or legal.HOLD(label, options):
        return None
    if (value := _phone_type(field)) is not None:
        return "setup answer: phone type", value
    if (value := _pay(field)) is not None:
        return "setup answer: pay", value
    if (value := _defense(field)) is not None:
        return "setup answer: defense work", value
    if (hit := everyday(field, profile, row, get("company"))) is not None:
        return f"setup answer: {hit[0]}", hit[1]
    if (hit := from_approved(field, get("company"), get("id"))) is not None:
        return f"same as: {hit[0]}", hit[1]
    return None
