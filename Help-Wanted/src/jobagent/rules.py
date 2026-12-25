"""Deterministic rules: URL identity, ATS detection, hard filters, resume choice."""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from . import config, reasons, sites
from .models import Posting

AI_CATEGORIES = {"AI/ML/Data", "Data Science, AI & Machine Learning"}

# ---------------------------------------------------------------- URL identity

_TRACKING = re.compile(r"^(utm_\w+|ref|gh_src)$", re.I)


def normalize_url(url: str) -> str:
    p = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not _TRACKING.match(k)]
    path = re.sub(r"/(apply|application)/?$", "", p.path).rstrip("/")
    return urlunsplit((p.scheme.lower() or "https", p.netloc.lower(), path, urlencode(query), ""))


def canonical_key(url: str) -> str:
    """Stable identity for a posting, so the same job from two lists collapses to one row."""
    u = normalize_url(url)
    p = urlsplit(u)
    qs = dict(parse_qsl(p.query))
    if sites.system_of(u) == "greenhouse" or "gh_jid" in qs:
        m = re.search(r"/jobs/(\d+)", p.path)
        jid = qs.get("gh_jid") or qs.get("token") or (m.group(1) if m else None)
        if jid:
            return f"greenhouse:{jid}"
    if sites.system_of(u) == "workday":
        path = re.sub(r"^/[a-z]{2}-[A-Z]{2}(?=/)", "", p.path)
        return f"workday:{p.netloc}{path}".lower()
    if p.netloc in ("jobs.lever.co", "jobs.ashbyhq.com"):
        return f"{p.netloc}{p.path}".lower()
    return u


def job_id(url: str) -> str:
    return hashlib.sha1(canonical_key(url).encode()).hexdigest()[:12]


def company_title_key(company: str, title: str) -> str:
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()  # noqa: E731
    return f"{norm(company)}|{norm(title)}"


# ---------------------------------------------------------------- ATS detection

# Systems the agent never fills in; the name only decides the wording on the manual list.
_ATS = [
    ("lever", r"jobs\.lever\.co"),
    ("smartrecruiters", r"smartrecruiters\.com"),
    ("successfactors", r"successfactors|[?&]ats=successfactors|jobs\.sap\.com"),
    ("oracle", r"\.oraclecloud\.com/hcmUI"),
    ("icims", r"\.icims\.com"),
    ("tiktok", r"lifeattiktok\.com|jobs\.bytedance\.com"),
    ("amazon", r"amazon\.jobs"),
    ("google", r"google\.com/about/careers"),
]


def detect_ats(url: str) -> str:
    """Which system a posting is on. The three the agent fills in are recognised by hostname, never by text elsewhere in
    the URL (finding A1). A company page with ?gh_jid= counts as Greenhouse: its form is opened on Greenhouse itself."""
    if (system := sites.system_of(url)):
        return system
    if re.search(r"[?&]gh_jid=\d+", url):
        return "greenhouse"
    for name, pattern in _ATS:
        if re.search(pattern, url, re.I):
            return name
    return "other"


# ---------------------------------------------------------------- location

US_STATES = set(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM "
    "NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC PR".split()
)
_US = re.compile(r"\b(USA|U\.S\.A?\.?|United States|US)\b")
_NON_US = re.compile(
    r"\b(Canada|UK|United Kingdom|England|Scotland|London|Ireland|Dublin|India|Bangalore|Bengaluru|"
    r"Hyderabad|China|Beijing|Shanghai|Shenzhen|Singapore|Germany|Berlin|Munich|France|Paris|"
    r"Netherlands|Amsterdam|Poland|Israel|Tel Aviv|Japan|Tokyo|Korea|Seoul|Taiwan|Taipei|Hong Kong|"
    r"Australia|Sydney|Melbourne|Mexico|Brazil|Spain|Switzerland|Zurich|Sweden|Denmark|Italy|"
    r"Romania|Czech|Hungary|Portugal|Philippines|Vietnam|Malaysia|Indonesia|UAE|Dubai)\b",
    re.I,
)
_US_STATE_NAMES = re.compile(
    r"\b(Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|"
    r"Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|"
    r"Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|"
    r"New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|"
    r"Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|"
    r"West Virginia|Wisconsin|Wyoming)\b",
    re.I,
)


# Foreign cities the lists name without a country. Checked after the state, so "Vancouver, WA" stays.
_NON_US_CITY = re.compile(
    r"\b(Toronto|Montr[eé]al|Vancouver|Ottawa|Calgary|Edmonton|Winnipeg|Mississauga|Markham|Kitchener|Burnaby|Qu[eé]bec|Ontario|"
    r"British Columbia|Alberta|Manchester, UK|Edinburgh|Glasgow|Belfast|Cork|Galway|Gurgaon|Gurugram|Noida|New Delhi|Mumbai|Pune|Chennai|Kolkata|"
    r"Guangzhou|Hangzhou|Osaka|Kyoto|Busan|Hsinchu|Bangkok|Thailand|Jakarta|Manila|Kuala Lumpur|Hanoi|Ho Chi Minh|Brisbane|Perth|"
    r"Auckland|New Zealand|Hamburg|Frankfurt|Stuttgart|Cologne|Lyon|Toulouse|Madrid|Barcelona|Lisbon|Porto|Milan|Rome|Geneva|Lausanne|"
    r"Vienna|Austria|Brussels|Belgium|Rotterdam|Eindhoven|Copenhagen|Stockholm|Gothenburg|Oslo|Norway|Helsinki|Finland|Tallinn|Estonia|"
    r"Riga|Latvia|Vilnius|Lithuania|Warsaw|Krak[oó]w|Wroc[lł]aw|Gda[nń]sk|Prague|Budapest|Bucharest|Cluj|Sofia|Bulgaria|Belgrade|Serbia|Zagreb|"
    r"Athens, Greece|Greece|Istanbul|Turkey|Kyiv|Ukraine|Herzliya|Haifa|Jerusalem|Cairo|Egypt|Nairobi|Kenya|Lagos|Nigeria|Cape Town|"
    r"Johannesburg|South Africa|Riyadh|Saudi Arabia|Doha|Qatar|Abu Dhabi|Pakistan|Karachi|Lahore|Bangladesh|Dhaka|Sri Lanka|Colombo|"
    r"Mexico City|Guadalajara|Monterrey|S[aã]o Paulo|Rio de Janeiro|Buenos Aires|Argentina|Santiago|Chile|Bogot[aá]|Colombia|Lima, Peru|Peru|Costa Rica)\b",
    re.I)
# U.S. cities the lists name without a state
_US_CITY = re.compile(
    r"\b(NYC|SF|Bay Area|Silicon Valley|Manhattan|Brooklyn|San Francisco|San Jose|Palo Alto|Mountain View|Menlo Park|Sunnyvale|Santa Clara|Cupertino|"
    r"Redwood City|San Mateo|Oakland|Los Angeles|Santa Monica|San Diego|Irvine|Seattle|Bellevue|Redmond|Austin|Dallas|Houston|San Antonio|"
    r"Chicago|Boston|Philadelphia|Pittsburgh|Atlanta|Miami|Orlando|Tampa|Denver|Boulder|Phoenix|Salt Lake City|Las Vegas|Detroit|Ann Arbor|"
    r"Minneapolis|Milwaukee|St\.? Louis|Kansas City|Nashville|Charlotte|Raleigh|Durham, NC|Baltimore|Washington,? D\.?C\.?|Arlington|Reston|McLean)\b", re.I)

_US_SHORT = {"LA", "L.A.", "DC", "D.C.", "Philly", "Vegas"}   # only as the whole place


def us_sign(loc: str) -> bool | None:
    """True: the place says it is in the U.S. False: it is known to be elsewhere. None: it doesn't say."""
    s = loc.strip()
    if s in _US_SHORT:
        return True
    if _US.search(s):
        return True
    if _NON_US.search(s):
        return False
    if m := re.search(r",\s*([A-Z]{2})\b", s):
        return m.group(1) in US_STATES
    if _US_STATE_NAMES.search(s):
        return True
    if _NON_US_CITY.search(s):
        return False
    return True if _US_CITY.search(s) else None


def is_us_location(loc: str) -> bool:
    """True for U.S. (or ambiguous) locations; the LLM double-checks ambiguous ones against the JD. "Remote", "Hybrid",
    "3 locations" and unknown places are kept: both lists are U.S.-focused."""
    return us_sign(loc) is not False


# ---------------------------------------------------------------- hard filters

_INTERN = re.compile(r"(?i)intern|co-?op|apprentice")
_FULLTIME = re.compile(r"(?i)\bnew\s*grad|\bfull[\s-]?time\b|\bentry[\s-]level\b")
_UNDERGRAD = re.compile(r"(?i)\bundergrad")
_PHD = re.compile(r"(?i)\bph\.?\s?d\b")
_MASTERS = re.compile(r"(?i)master|\bm\.?s\.?\b|\bgraduate[\s-]+(student|intern|level|research|technical)")
_GRAD_TOO = re.compile(r"(?i)\b(?<!under)(?<!under-)(?<!under )grad(uate)?s?\b(?!\s*(?:year|date|class))")
_BACHELOR = re.compile(r"(?i)\bundergrad|\bbachelor|\bb\.?s\.?\b")
_SEASON = r"(?:fall|autumn|winter|spring|summer)"
# "Fall 2027", and both terms of "Summer/Fall 2027" or "Spring or Summer 2027"
_OTHER_TERM = re.compile(rf"(?i)\b({_SEASON}(?:\s*(?:/|&|-|,|\bor\b|\band\b)\s*{_SEASON})*)\s*'?(20)?(2[5-9])\b")
_GRAD_CONTEXT = re.compile(r"(?i)grad|class of")


# Roles reserved for one school's students, or for attendees of a diversity conference / program
# ("University Internship" and "University Recruiting" name no school)
_ONE_SCHOOL = re.compile(r"\b(?:University of [A-Z][\w&.-]*(?: [A-Z][\w&.-]*)?|[A-Z][\w&.-]* (?:State )?University)\b"
                         r"(?!\s+(?i:interns?|internships?|graduates?|grads?|students?|programs?|hires?|hiring|recruit\w*|talent|relations|co-?ops?)\b)")
_EVENT_ONLY = re.compile(r"(?i)society of women engineers|\bswe conference|grace hopper|\bghc\b|\bnsbe\b|\bshpe\b|"
                         r"\bsase\b(?=.*\b(?:conference|convention|career fair|expo|members?)\b)|"   # else a security product area
                         r"\bostem\b|afrotech|women in (?:stem|tech|engineering)|hbcu|\bveterans? program")


def blocked_company(company: str, entries: list | None, today: date | None = None) -> str | None:
    """Skip reason when the company is on the blocklist (settings.yaml `blocked_companies`), else None.
    An entry is a company name, or {name, until, reason}; after `until` the entry no longer applies.
    Names match whole words from the start of the company name: "Wing" matches "Wing LLC", not "Wingstop"."""
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()  # noqa: E731
    name, today = norm(company), today or date.today()
    for e in entries or []:
        e = e if isinstance(e, dict) else {"name": e}
        block, until = norm(e.get("name") or ""), e.get("until")
        until = date.fromisoformat(str(until)) if until else None
        if not block or (until and today > until) or not (name == block or name.startswith(block + " ")):
            continue
        return "blocklist: " + ", ".join(x for x in (e["name"], e.get("reason"), until and f"allowed again after {until}") if x)
    return None


def applicant_schools(profile: dict) -> tuple[str, ...]:
    """The applicant's schools and their other names (profile.yaml education[].school / aliases)."""
    return tuple(str(n) for e in profile.get("education") or [] for n in [e.get("school"), *(e.get("aliases") or [])] if n)


def _is_applicant_school(name: str, schools: tuple[str, ...]) -> bool:
    squash = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()  # noqa: E731
    n = squash(name)
    return any(s and (s in n or n in s) for s in map(squash, schools))


_COOP = re.compile(r"(?i)\bco[-\u2010\u2011\u2013 ]?ops?\b")  # Co-op, Coop, Co op, Co-ops; not "Cooperative"


def coop_title(title: str) -> str | None:
    """The user (2026-11-03): a job whose title says it is a co-op is not applied to."""
    return "the title says it is a co-op (you asked not to apply to co-ops)" if _COOP.search(title or "") else None


def hard_filter(p: Posting, term: str = "Summer 2027", level: str = "master", citizen: bool = False,
                schools: tuple[str, ...] = ()) -> str | None:
    """Return a skip reason (for the logs), or None if the posting passes.
    level: the degree the applicant is studying for (master | bachelor | phd); citizen: U.S. citizen or permanent
    resident; schools: the applicant's schools, so a role for one school's students is kept when it is theirs."""
    if not p.active:
        return "the job is closed"
    if p.sponsorship == "U.S. Citizenship is Required" and not citizen:
        return "U.S. citizenship required (Simplify label)"
    if p.locations and not any(is_us_location(loc) for loc in p.locations):
        return f"not in the U.S.: {'; '.join(p.locations)}"
    t = p.title
    if _FULLTIME.search(t) and not _INTERN.search(t):
        return "not an internship (job title)"
    if level != "bachelor" and _UNDERGRAD.search(t) and not _GRAD_TOO.search(t):
        return "undergraduates only (job title)"
    if level == "bachelor" and (_PHD.search(t) or _MASTERS.search(t)) and not _BACHELOR.search(t):
        return "graduate students only (job title)"
    if level != "phd" and _PHD.search(t) and not _MASTERS.search(t):
        return "PhD only (job title)"
    if level != "phd" and p.degrees and set(p.degrees) <= {"PhD"}:
        return "PhD only (Simplify label)"
    if (m := _ONE_SCHOOL.search(t)) and not _is_applicant_school(m.group(0), schools):
        return f"one school's students only (title contains {m.group(0)})"
    if (m := _EVENT_ONLY.search(t)):
        return f"for a specific group or event (title contains {m.group(0)})"
    want_season, want_year = term.lower().split()[0], term[-2:]
    terms_in_title = [
        (season, m.group(3))
        for m in _OTHER_TERM.finditer(t) for season in re.findall(_SEASON, m.group(1).lower())
        if not _GRAD_CONTEXT.search(t[max(0, m.start() - 20): m.start()])  # "Grad Year: Spring 2028" is not a term
    ]
    if terms_in_title and (want_season, want_year) not in terms_in_title:
        season, year = terms_in_title[0]
        return f"not {term} (title contains {season.title()} 20{year})"
    if reason := coop_title(t):  # last, so a more specific reason (another term, one school) is the one shown
        return reason
    return None


# ---------------------------------------------------------------- resume choice

def pick_resume(title: str, category: str = "") -> str:
    """The first resume type in settings.yaml whose `titles` match the job title, else the type without `titles`."""
    types = config.resume_types()
    for name, t in types.items():
        if "titles" in t and re.search(t["titles"], title or "", re.I):
            return name
    return next(name for name, t in types.items() if "titles" not in t)


def csv_category(category: str) -> str:
    return "DS/AI" if category in AI_CATEGORIES else "SWE"


# ---------------------------------------------------------------- apply order

# Systems where unattended submission has never worked go to the back: generic career sites (no adapter submits them)
# and Lever.
_UNATTENDED_TIER = {"greenhouse": 0, "ashby": 0, "workday": 0, "lever": 2}
DAY = 86400


def too_old(date_posted: int, max_age_days: int | None, now: float) -> str | None:
    """Skip reason for a posting older than `max_age_days` (user, 2026-11-01: don't apply to postings over 30 days old), or None.
    A posting with no date is kept."""
    if max_age_days and date_posted and now - date_posted > max_age_days * DAY:
        return f"{reasons.TOO_OLD}: posted more than {max_age_days} days ago ({datetime.fromtimestamp(date_posted):%Y-%m-%d})"
    return None


def posted_today(date_posted: int, now: float) -> bool:
    """"Posted today": posted in the last 24 hours, i.e. since the previous daily run. The lists date some postings only by
    day (midnight UTC), so a calendar-day test would depend on the time zone."""
    return bool(date_posted) and now - date_posted < DAY


def apply_order(rows: list, now: float, pinned: list[str] = ()) -> list:
    """Order the apply queue (user, 2026-11-01): jobs the user pinned for the next run, then jobs posted in the last
    24 hours, then the best resume match, then the newest posting."""
    def key(r):
        if r["id"] in pinned:
            return (0, pinned.index(r["id"]))
        fit = r["fit"] if r["fit"] is not None else -1  # not rated yet: after every rated job
        return 1, _UNATTENDED_TIER.get(r["ats"], 1), not posted_today(r["date_posted"], now), -fit, -r["date_posted"]
    return sorted(rows, key=key)
