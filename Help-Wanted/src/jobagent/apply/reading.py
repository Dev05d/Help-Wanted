"""Reading a question's own words, once the model has said what kind it is (understand.py): what is left without examples and
"please explain", which right-to-work question it is, and whether the places it names are where the applicant lives.
Nothing here is a guess: a place or wording it doesn't know gives None, and the applicant is asked."""
from __future__ import annotations

import re

from .. import rules
from .legal import _is_us_name, _state_names, norm

# ---- the core of a question --------------------------------------------------------------------------------------------
_ASIDE = re.compile(r"(?i)[(\[]\s*(?:or,? if\b|i\.?\s*e|e\.?\s*g|for example|such as|including|if\b|note|this\b|ex\b|examples?|please|select|check|optional|proof)")   # how a bracket that only explains begins
_EXPLAIN = re.compile(r"(?i)[,;.?]?\s*\bif (?:yes|no|not|so|applicable)\b[\s,:-]*(?:please\s+)?(?:explain|describe|specify|list|provide|indicate|state|share|elaborate|tell|give|"
                      r"when|where|which|who|what|let us know)\b[^?]*\??\s*\)?\s*$")
_LIMITED = re.compile(r"(?i)\b(?:(?:this )?includ(?:es|ing)|such as),? but (?:is |are )?not limited to\b")


def _without_asides(text: str) -> str:
    """The text without its explaining brackets, also when they hold brackets of their own: "(e.g. an F-1 visa (OPT))"."""
    while m := _ASIDE.search(text):
        depth = 0
        for end in range(m.start(), len(text)):
            depth += (text[end] in "([") - (text[end] in ")]")
            if not depth:
                break
        text = f"{text[:m.start()]} {text[end + 1:]}"
    return text


def core(label) -> str:
    """The question without examples in brackets, "if yes, please explain" and "including but not limited to"."""
    text = re.sub(r"(?i)\bnew-york\b", "New York", " ".join(str(label or "").split()))
    text = _LIMITED.sub("including", _without_asides(text))
    text = re.sub(r"(?i)^if (?:you are |you're )?(?:offered|hired|selected|successful)\b[^,?]{0,60},\s*", "", text)
    return " ".join(_EXPLAIN.sub("?", text).split())


def question(label) -> str:
    """The sentences that ask: those with a question mark, or the whole core when there is none."""
    parts = _sentences(label)
    return " ".join(p for p in parts if "?" in p) or " ".join(parts)


def _sentences(label) -> list[str]:
    return re.split(r"(?<=\?)\s+|(?<=[\w)][\w)][\w)][.!])\s+(?=[A-Z\"“(])", core(label))   # not after "St." or "U.S."


def asks(label) -> int:
    """How many questions it really asks: "Do you live in one of these areas? Denver, Boston?" is one."""
    return sum("?" in s and bool(re.search(r"(?i)\b(?:you|your|are|is|do|does|did|will|would|can|could|have|has|if|what|which|when|where|who|why|how)\b", s)) for s in _sentences(label))


# ---- the right to work -------------------------------------------------------------------------------------------------
RIGHT_TO_WORK = frozenset("auth_us auth_us_any_employer auth_without_sponsor auth_elsewhere sponsor_now sponsor_ever sponsor_future sponsor_plain".split())
_SPONSOR = r"(?:sponsor\w*|visas?|immigration|h ?1 ?b|work permit|(?:work )?authori[sz]ation (?:support|assistance|sponsorship)|(?:company|employer) (?:assistance|support))"
_NEED = re.compile(rf"\b(?:requir\w+|need\w*|request\w*|seek\w*)\b.{{0,90}}\b{_SPONSOR}\b|\b(?:sponsor\w*)\b.{{0,40}}\b(?:required|needed)\b|\b(?:would|will|do|must) (?:we|the company|thiscompany|us)\b.{{0,40}}\bsponsor\b")
_WITHOUT = re.compile(rf"\b(?:without|not (?:need\w*|requir\w*)|no need)\b.{{0,90}}\b{_SPONSOR}\b")
_MAY_WORK = re.compile(r"\b(?:authori[sz]\w*|eligib\w*|(?:legal )?right to (?:live and )?work|legally|lawful(?:ly)?|entitled|permitted|able|allowed|can you) (?:\w+ ){0,6}?(?:work\w*|employ\w*|begin|start)\b"
                       r"|\b(?:right|authori[sz]\w*|permission|permit) to (?:live and )?work\b|\bwork authori[sz]ation\b|\bauthori[sz]ed\b")
_FUTURE = re.compile(r"\b(?:future|later|at any (?:time|point)|ever|eventually|continu\w+|extend|extension|renew\w*|maintain|retain)\b")
_NOW = re.compile(r"\b(?:now|current(?:ly)?|present(?:ly)?|today|immediate(?:ly)?|at this time)\b")
_ANY = re.compile(r"\b(?:any|all) (?:u s a? ?|us |american )?(?:employers?|company|companies)\b|\b(?:restrict\w*|limitations?|unrestricted|permanent\w*|indefinite\w*)\b")


def right_to_work(label) -> str | None:
    """Which of RIGHT_TO_WORK a question about it is, by its words alone, wherever it is; "" when they don't say, None when it
    asks two things."""
    whole, asked = norm(core(label)), norm(question(label))
    without, may = _WITHOUT.search(asked), _MAY_WORK.search(asked)
    need = None if without else _NEED.search(asked)
    if need and re.search(r"\bare you (?:\w+ ){0,3}(?:authori[sz]ed|eligible|entitled|permitted|able)\b", asked):
        return None   # "Are you authorized to work here, and will you need a visa?"
    if need:
        later, now = _FUTURE.search(asked), _NOW.search(asked)
        return "sponsor_ever" if later and (now or not re.search(r"\bin the future\b", asked)) else "sponsor_future" if later else "sponsor_now" if now else "sponsor_plain"
    if not may:
        return ""
    if without or re.search(rf"\b{_SPONSOR}\b", whole):
        return "auth_without_sponsor"
    return "auth_us_any_employer" if _ANY.search(asked) else "auth_us"


# ---- places ------------------------------------------------------------------------------------------------------------
_US = re.compile(r"\bU\.\s?S\.(?:\s?A\.?)?|\bUSA?\b|(?i:\bunited states\b)")
_MORE_ABROAD = re.compile(r"(?i)\b(europe(?:an union)?|EU|EMEA|APAC|schengen(?: area| zone)?|(?:great )?britain|wales|scotland|northern ireland|bermuda|(?<!new )jersey, channel islands|guernsey|gibraltar|cayman islands|LATAM|latin america|asia|africa|russia|iran|new zealand|luxembourg|iceland|croatia|slovenia|slovakia|cyprus|malta|"
                          r"morocco|tunisia|ghana|ethiopia|uganda|nepal|puerto rico|ecuador|uruguay|paraguay|bolivia|venezuela|panama|guatemala|honduras|el salvador|nicaragua|jamaica|"
                          r"dominican republic|jordan, |lebanon|kuwait|bahrain|oman|kazakhstan|uzbekistan|armenia|azerbaijan|macau|czechia|czech|cambodia|myanmar|mongolia|nova scotia|manitoba|saskatchewan)\b")
_VAGUE = re.compile(r"(?i)\b(gulf coast|northwest\w*|"
                    r"the (?:south|north|east|west)\b|contiguous|continental|regions?|territor\w+|listed (?:above|below)|time ?zones?)\b")
_CITIES = {
    "AL": "birmingham|huntsville|montgomery|mobile", "AK": "anchorage", "AZ": "phoenix|scottsdale|tempe|tucson|chandler|mesa", "AR": "little rock|bentonville|fayetteville",
    "CA": "san francisco|sf|bay area|silicon valley|san jose|palo alto|mountain view|menlo park|sunnyvale|santa clara|cupertino|redwood city|san mateo|foster city|south san francisco|"
          "oakland|berkeley|fremont|pleasanton|burlingame|emeryville|san carlos|san bruno|los angeles|santa monica|culver city|el segundo|hawthorne|long beach|pasadena|burbank|glendale|"
          "venice beach|torrance|san diego|carlsbad|la jolla|irvine|orange county|costa mesa|newport beach|anaheim|sacramento|santa barbara|goleta|socal|norcal|east bay|south bay",
    "CO": "denver|boulder|colorado springs|fort collins|broomfield|louisville, co|golden, co", "CT": "hartford|stamford|new haven|greenwich", "DE": "wilmington|newark, de",
    "DC": "washington,? d\\.?c\\.?|d\\.c\\.|dc|dmv", "FL": "miami|orlando|tampa|jacksonville|fort lauderdale|west palm beach|boca raton|st\\. petersburg|cape canaveral|melbourne, fl",
    "GA": "atlanta|savannah|alpharetta|winder", "HI": "honolulu", "ID": "boise", "IL": "chicago|evanston|naperville|schaumburg|champaign", "IN": "indianapolis|bloomington, in|west lafayette",
    "IA": "des moines|cedar rapids", "KS": "wichita|overland park", "KY": "louisville|lexington", "LA": "new orleans|baton rouge", "MD": "baltimore|bethesda|annapolis|rockville|columbia, md",
    "MA": "boston|cambridge|somerville|waltham|burlington, ma|lexington, ma|worcester|framingham", "MI": "detroit|ann arbor|grand rapids|lansing|dearborn|troy, mi",
    "MN": "minneapolis|st\\. paul|saint paul|twin cities|rochester, mn", "MO": "st\\. louis|saint louis|kansas city|springfield, mo", "NE": "omaha|lincoln, ne", "NV": "las vegas|reno|henderson",
    "NH": "manchester, nh|nashua", "NJ": "newark|jersey city|hoboken|princeton", "NM": "albuquerque|santa fe|los alamos", "NY": "nyc|new york city|manhattan|brooklyn|queens|long island|buffalo|"
          "rochester|albany|syracuse|ithaca|white plains", "NC": "raleigh|durham|charlotte|research triangle|chapel hill|greensboro|winston[- ]salem|cary", "OH": "columbus|cleveland|cincinnati|dayton|akron",
    "OK": "oklahoma city|tulsa", "OR": "portland|hillsboro|beaverton|eugene", "PA": "philadelphia|philly|pittsburgh|harrisburg|conshohocken", "RI": "providence", "SC": "charleston|greenville",
    "TN": "nashville|memphis|knoxville|chattanooga", "TX": "austin|dallas|houston|san antonio|fort worth|dfw|plano|irving|frisco|round rock|el paso|starbase|mcgregor", "UT": "salt lake city|provo|lehi|draper, ut",
    "VT": "burlington, vt", "VA": "arlington|reston|mclean|tysons|richmond|alexandria|herndon|virginia beach|norfolk|chantilly|charlottesville", "WA": "seattle|bellevue|redmond|kirkland|tacoma|spokane|everett",
    "WI": "milwaukee|madison",
}
_SHORT = {"CA": "SF|LA|SoCal", "NY": "NYC|NY", "DC": "DC"}   # only in capitals
_CITY = {code: re.compile(rf"(?i)\b(?:{names})(?!\w)") for code, names in _CITIES.items()}
_CAPS = re.compile(r"\b(NY|NJ|CA|TX|MA|WA|IL|DC|CO|GA|FL|AZ|NC|VA|NV|UT|MN|MD|LA|SF|NYC)\b")
_CODE = re.compile(r",\s*(A[KLRZ]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY])\b")
_NEXT_TO = {k: set(v.split()) for k, v in {
    "CT": "NY MA RI", "DC": "MD VA", "DE": "PA NJ MD", "IL": "IN WI IA MO KY", "IN": "IL MI OH KY", "KS": "MO NE OK CO", "KY": "OH IN IL TN WV VA MO", "MA": "NH RI CT VT NY", "MD": "DC VA PA DE WV",
    "ME": "NH", "MI": "OH IN WI", "MN": "WI IA ND SD", "MO": "IL KS IA AR KY TN NE OK", "NC": "SC VA TN GA", "NH": "MA VT ME", "NJ": "NY PA DE", "NY": "NJ CT PA VT MA", "OH": "MI IN KY WV PA",
    "OR": "WA CA ID NV", "PA": "NJ NY DE MD OH WV", "RI": "MA CT", "SC": "NC GA", "TN": "KY VA NC GA AL MS AR MO", "VA": "DC MD NC WV TN KY", "WA": "OR ID", "WI": "IL MN MI IA", "WV": "OH PA MD VA KY",
    "GA": "AL FL SC NC TN", "AL": "GA FL MS TN", "FL": "GA AL", "NV": "CA AZ UT OR ID", "AZ": "NM CA NV UT", "CA": "NV AZ OR", "UT": "ID WY CO AZ NV NM", "NE": "IA KS SD CO WY MO", "IA": "IL NE MN WI MO SD",
    "TX": "OK LA AR NM", "OK": "TX KS AR MO NM CO", "LA": "TX AR MS", "AR": "MO TN MS LA TX OK", "MS": "AL TN LA AR", "NM": "TX AZ CO OK UT", "CO": "WY NE KS NM UT OK", "ID": "WA OR NV UT WY MT",
}.items()}
_METRO = {"san francisco": "sf|bay area|sf bay area|san francisco bay area", "new york": "nyc|new york city|new york", "new york city": "nyc|new york", "los angeles": "la|greater los angeles", "washington": "dc|dmv"}
# regions: the states that are in it by any reading, and those where people disagree
_REGIONS = [(re.compile(rf"(?i)\b(?:{words})\b"), set(sure.split()), set(maybe.split())) for words, sure, maybe in (
    ("east(?:ern)? coast", "ME NH MA RI CT NY NJ DE MD DC VA NC SC GA FL", "PA VT WV"), ("west(?:ern)? coast", "CA OR WA", ""),
    ("mid[- ]?west(?:ern)?", "IL IN MI OH WI IA KS MN MO NE ND SD", "KY PA"), ("new england", "ME NH VT MA RI CT", ""),
    ("tri[- ]?state", "NY NJ CT", "PA DE IN OH KY IL WI IA MO WV MD"), ("pacific north ?west", "WA OR", "ID"), ("north ?east(?:ern)?", "ME NH VT MA RI CT NY NJ PA", "DE MD DC"),
    ("mid[- ]atlantic", "NY NJ PA DE MD DC VA", "WV NC"), ("south ?east(?:ern)?", "FL GA SC NC AL TN MS", "VA KY AR LA WV"), ("south ?west(?:ern)?", "AZ NM", "TX OK NV UT CA CO"))]
_NEAR = re.compile(r"(?i)\b(area|near|nearby|commut\w*|miles?|mi|radius|metro\w*|greater|vicinity|local|proximity|surrounding|within|hubs?|markets?)\b")


def foreign(text: str) -> bool:
    """Names a place outside the U.S. ("Melbourne, FL" isn't one)."""
    text = re.sub(r"(?i)\bnew mexico\b|\b(?:melbourne|vienna|dublin|rome|paris|athens|london|berlin|manchester|cambridge|geneva|milan|lima|burlington),?\s*"
                  r"(?:FL|VA|OH|GA|TX|KY|NH|NY|CT|PA|MA|IL|MI)\b", " ", text)
    text = re.sub(r"\b(?:FL|VA|OH|GA|TX|KY|NH|NY|CT|PA|MA|IL|MI) ?[-–:] ?(?i:melbourne|vienna|dublin|rome|paris|athens|london|berlin|manchester|cambridge|geneva|milan|lima|burlington)\b", " ", text)   # "FL - Melbourne"
    return bool(rules._NON_US.search(text) or rules._NON_US_CITY.search(text) or _MORE_ABROAD.search(text))


def abroad(text: str) -> list[str]:
    """The places outside the U.S. a text names, as it writes them."""
    if not foreign(text):
        return []
    return list(dict.fromkeys(m.group(0) for p in (rules._NON_US, rules._NON_US_CITY, _MORE_ABROAD) for m in p.finditer(text)))


def _named(text: str) -> tuple[set[str], set[str]]:
    """The states a text is about: (by a city or region in them, by their own name)."""
    towns = {code for code, p in _CITY.items() if p.search(text)}
    towns |= {next((k for k, v in _SHORT.items() if m in v.split("|")), m) for m in _CAPS.findall(text) if m in ("SF", "NYC") or (m == "LA" and not re.search(r",\s*LA\b", text))}
    whole = set()
    rest = re.sub(r"(?i)\bwashington,? d\.?\s?c\b\.?|\bnew york city\b", " ", text)
    for m in rules._US_STATE_NAMES.finditer(rest):
        code = _state_names(m.group(1))[1]
        before = rest[max(0, m.start() - 2):m.start()]
        (towns if "," in before else whole).add(code)   # "Austin, Texas" is about the town
    if re.search(r"(?i)\b(?:states|provinces)\b", text):   # "one of these states: OH, NY, MI"
        whole |= {m for m in re.findall(r"\b[A-Z]{2}\b", text) if _state_names(m)[1] and not re.search(rf"(?i:\b[a-z]{{3,}}),\s*{m}\b", text)}
    towns |= set(_CODE.findall(text)) - whole
    whole |= {m for m in _CAPS.findall(text) if m not in ("SF", "NYC", "LA") and m not in towns}
    if "NY" in whole and re.search(r"(?i)\bnew york\b", rest):
        whole.discard("NY")
        towns.add("NY")   # the state or the city: only someone outside the state knows it's "no"
    for words, sure, maybe in _REGIONS:
        if words.search(text):
            whole |= sure | (set() if towns & sure else maybe)   # "NYC or the Tri-State area": the one around New York
    return towns, whole


def lives(text: str, address: dict) -> bool | None:
    """Does the applicant live in (or near, when it says so) one of the places this names? None when that can't be told."""
    text = re.sub(r"(?i)\bnew-york\b", "New York", text)
    city, country = str(address.get("city") or "").strip(), address.get("country")
    code = _state_names(str(address.get("state") or ""))[1]
    here = _is_us_name(country) if country else None
    if here is not True or not city or not code:
        return None
    mine = "|".join([re.escape(city), *([_METRO[city.lower()]] if city.lower() in _METRO else [])])
    if m := re.search(rf"(?i)\b(?:{mine})\b(?:,?\s*([A-Z]{{2}})\b)?", text):
        if not m.group(1) or m.group(1) == code or not re.fullmatch(_CODE.pattern[4:], m.group(1)):
            return True if not (city.lower() == "new york" and code != "NY") else None
    towns, whole = _named(text)
    regions = [(w, sure, set() if towns & sure else maybe) for w, sure, maybe in _REGIONS if w.search(text)]
    if any(code in maybe for _, _, maybe in regions):
        return None
    for words, _, _ in regions:
        text = words.sub(" ", text)   # known, so no longer vague
    if code in whole:
        return None if re.search(rf"(?i)\b(?:(?:north|south|east|west)(?:ern)?|central|upstate|downstate)\s+(?:{re.escape(_state_names(code)[0])}|{code})\b", text) else True
    abroad, us = foreign(text), bool(_US.search(text))
    if not towns and not whole:
        return None if _VAGUE.search(text) else True if us else False if abroad else None
    if code in towns or _VAGUE.search(text):
        return None   # another town in the same state could still be close enough
    if _NEAR.search(text) and (towns | whole) & _NEXT_TO.get(code, set()):
        return None
    return False


# ---- what a question about a place wants -------------------------------------------------------------------------------
_LIVE = re.compile(r"\b(?:you|i|you re|i m)(?: (?:are|am|currently|presently|already|now|permanently|do|to|be|day|a|physically))* (?:located|based|live|living|reside|residing|local|within|commut\w+)\b"
                   r"|\b(?:currently|presently|already) (?:located|based|live|living|reside|residing|local|within|in the)\b|\bcommut(?:able|ing) (?:distance|proximity)\b"
                   r"|\b(?:must|required to|seeking candidates who are) (?:currently )?(?:reside|live|be (?:located|based|local))\b|\byour current (?:\w+ ){0,3}location\b")
_MOVE = re.compile(r"\b(?:willing|open|able|prepared|plan(?:ning)?|happy|hoping|ready|consider\w*|agree\w*|would you)\b(?: \w+){0,6}? (?:relocat\w*|move|moving|be based|live|reside)\b|\brelocat(?:e|ing) (?:to|for|before)\b|\bwilling(?:ness)? to relocate\b")
_MUST_MOVE = re.compile(r"\b(?:need|require|requiring|needing) (?:\w+ )?(?:relocation|relocating|to relocate|to move)\b(?! (?:assistance|support|package|help|benefits|costs?))")
_OFFICE = re.compile(r"\b(?:on ?site|in ?(?:the )?office|in ?person|hybrid|(?:days?|times|x|\d+x) (?:a|per|each|weekly)(?: week)?|days? week|days in|hq|headquarters|come in(?:to)?|(?:work|working) (?:from|out of|in|at) (?:our|the|a|one)|offices?)\b")
_ABLE = re.compile(r"\b(?:can you|committing|are you (?:\w+ )?(?:able|willing|comfortable|open|ok|okay|available)|willing|able|available|acknowledge|comfortable|open to|commit|agree|confirm|will you|do you (?:agree|understand)|something you can|meet th\w+|"
                   r"accept|understand|ability|suits? you|works? for you)\b")
_OR = re.compile(r"\b(?:or|if (?:you are |you re )?(?:currently )?not|otherwise|and or)\b")
_LATER = re.compile(r"\b(?:will you (?:\w+ )?(?:live|be (?:living|located|based|residing|working))|you will (?:be(?! (?:required|expected|asked|needed))|live|work)|(?:intend|plan|planning|anticipate|expect|expecting) (?:to|on) (?:live|living|resid\w+|work\w*|be)|during the (?:internship|program))\b")
_THIS = re.compile(r"\b(?:this|that|these|those|schedule|policy|requirements?|expectations?|set ?up|it)\b")
_IF_ELSEWHERE = re.compile(r"\bif you (?:are |re )?(?:currently )?(?:not|based outside|outside|located elsewhere|live elsewhere|elsewhere)\b|\bif you are currently located elsewhere\b")
_PLANS = re.compile(r"\b(?:any|have) plans? to (?:relocate|move)\b")


_WORK_THERE = re.compile(r"\b(?:comfortable|willing|able|open|happy|ok|okay) (?:to |with )?work(?:ing)? (?:from|in|out of|at)\b")


def place_ask(label) -> str:
    """"live", "live_and_office", "live_or_move", "move", "must_move", "office" or "" for a yes/no question about places."""
    text = norm(core(label))
    asked = norm(question(label))
    if re.search(r"\b(?:outside|other than|anywhere but|except|not in)\b", asked) and not _IF_ELSEWHERE.search(asked) or _PLANS.search(text) or re.search(r"\bunderstand that if\b", text) or re.search(r"\bown expense|without (?:any )?relocation|self fund\w*|how (?:long|far|many)\b", text):
        return ""
    if re.search(r"\b(?:unwilling|unable|refus(?:e|es|ing)|not (?:be )?(?:willing|able|open|prepared)|(?:decline|object) to)\b", asked):
        return ""   # a yes would say the opposite
    if re.search(r"\bdo you meet th|\bplease (?:confirm|acknowledge)\b", text):
        asked = text   # what has to be met is said before the question
    if _LATER.search(asked) and not _MOVE.search(asked) and not re.search(r"\b(?:do|are) you (?:currently )?(?:live|reside|based|located)\b", asked):
        return ""
    live, move = _LIVE.search(asked), _MOVE.search(asked)
    if not live and not move and _WORK_THERE.search(asked) and any(_named(question(label))) and not re.search(r"\b(?:legal\w*|authori[sz]\w*|eligib\w*|permit\w*|remote\w*|licen[sc]\w*|visas?|sponsor\w*|home|time zone|hours)\b", asked):
        return "office"   # "comfortable working from Springfield, IL?"
    if _MUST_MOVE.search(asked):
        return "" if live else "must_move"
    if move and (_IF_ELSEWHERE.search(asked) or live):
        return "live_or_move" if _IF_ELSEWHERE.search(asked) or _OR.search(asked) else ""
    if move:
        return "live_or_move" if _OR.search(text) and _LIVE.search(text) else "move"
    if live and _OFFICE.search(asked) and re.search(r"\band\b", asked) and _ABLE.search(asked):
        return "" if re.search(r"\bor (?:are|can|will|be) \b", asked) else "live_and_office"
    if live:
        return "" if re.search(r"\b(?:you|are|i m|am) (?:currently )?not\b", asked) else "live"
    if _OFFICE.search(asked):
        return "office" if _ABLE.search(asked) or _ABLE.search(text) else ""
    return "office" if _OFFICE.search(text) and _THIS.search(asked) and re.search(r"\b(?:work for you|do (?:that|this|so)|commit\w*|meet|comply|able to|align|okay|ok|comfortable|suit)\b", asked) else ""


def place_text(label) -> str:
    """Where to look for the places: in the question itself, else in everything that is said."""
    asked = question(label)
    towns, whole = _named(asked)
    return asked if towns or whole or foreign(asked) or _US.search(asked) else core(label)


# ---- time zones --------------------------------------------------------------------------------------------------------
_ZONES = {"eastern": "eastern|e[sd]?t", "central": "central|c[sd]?t", "mountain": "mountain|m[sd]?t", "pacific": "pacific|p[sd]?t"}
_ZONE_OF = {**dict.fromkeys("CT DE DC GA ME MD MA NH NJ NY NC OH PA RI SC VT VA WV".split(), "eastern"),
            **dict.fromkeys("AL AR IL IA LA MN MS MO OK WI".split(), "central"), **dict.fromkeys("CO MT NM UT WY".split(), "mountain"), **dict.fromkeys("CA WA".split(), "pacific")}
_MOSTLY = {"MI": ("eastern", "gogebic|iron|dickinson|menominee"), "TX": ("central", "el paso|hudspeth")}   # the counties that differ; elsewhere it's asked


def time_zone(address: dict) -> str:
    code = _state_names(str(address.get("state") or ""))[1]
    if code in _MOSTLY and (county := norm(address.get("county"))):
        zone, others = _MOSTLY[code]
        return "" if re.search(rf"\b(?:{others})\b", county) else zone
    return _ZONE_OF.get(code, "")


def zones_in(text: str) -> set[str]:
    text = re.sub(r"\b(?:(?:eastern|central) (?:europe\w*|africa\w*|indonesia\w*|australia\w*)|australia\w* (?:eastern|central)|(?:asia|south) pacific|central (?:asia\w*|america\w*))\b", " ", norm(text))
    return {z for z, words in _ZONES.items() if re.search(rf"\b(?:{words})\b", text)}
