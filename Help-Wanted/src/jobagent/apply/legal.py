"""Legal, identity and address questions: decided here from profile.yaml, never by a model.

`category` casts a wide net: what it names is kept away from every model. `answer` is the opposite: it speaks only when
the whole label is a wording listed here and exactly one option says what the profile says. A wrong "I know this one"
reaches an employer in the applicant's name; a needless "ask the person" costs one question.
No browser and no config import: the caller passes the profile."""
from __future__ import annotations

import re
from datetime import date

_CHOICE = {"select", "radio", "buttons", "combobox", "checkbox"}
_TEXT = {"text", "textarea"}


def norm(s) -> str:
    """The same as forms.norm, repeated so that nothing here needs the browser library."""
    return re.sub(r"[^a-z0-9+]+", " ", str(s).lower()).strip()


# ---- detection (over-inclusive on purpose) ---------------------------------------------------------------------------
# Matched against norm(label), in this order: the first hit names the category.
_DETECT = [(name, re.compile(pattern)) for name, pattern in (
    ("secret", r"\bssn\b|\bsocial (security|insurance)\b|\bpassport\b|\bdriver ?s? licen[sc]e (number|no|num|id)\b|"
               r"\b(number|no) (of|on) your driver ?s? licen[sc]e\b|\bbank(ing)? (account|details|information)\b|"
               r"\brouting number\b|\baccount number\b|\biban\b|\bpassword\b|\btax(payer)? id|\bnational id"),
    ("export", r"\bitar\b|\bexport(s|ed|ing)? (\w+ ){0,2}(control\w*|law\w*|regulation\w*|compliance|licen\w+|ear)\b|"
               r"\bear (\w+ ){0,2}(export\w*|itar|regulation\w*)\b|\bu ?s persons?\b|\bunited states persons?\b|"
               r"\bsanction(s|ed)?\b|\bembargo\w*|\brestricted (countr|part)\w*|"
               r"\b(cuba|iran|north korea|syria|crimea)\b|\bdeemed export"),
    ("clearance", r"\bclearances?\b|\btop secret\b|\bts sci\b|\bpolygraph\b|\bpublic trust\b"),
    ("record", r"\bconvict\w*|\bfelon\w*|\bmisdemeanou?r|\bcriminal\w*|\bcrimes?\b|\barrest\w*|\bple[ad]d?\b|"
               r"\bpled\b|\bno contest\b|\boffen[cs]es?\b|\b(background|credit) (check|screen|investigation|report|"
               r"verification|history|inquiry)\w*|\bdrug (test|screen)\w*|\bdebar\w*|\bexcluded\b|\bsex offender\b|"
               r"\b(suspended|ineligible) (from|to)\b"),
    ("restriction", r"\bcontractual (restrict|obligation|limit|commitment)\w*|\bnon ?compet\w*|\bnon ?solicit\w*|\bnon ?disclosure\b|\bnda\b|\brestrictive covenant|"
                    r"\bconfidentiality\b|\bconflicts? of interest\b|\boutside (business|employment|activit\w+)\b|"
                    r"\b(business|financial) interests?\b|\bmoonlight\w*|\bbound by\b|"
                    r"\bagreements?\b.*\b(restrict|prevent|limit|prohibit)\w*|"
                    r"\b(restrict|prevent|limit|prohibit)\w* (you|your ability) (from )?"),
    ("authorization", r"\bauthori[sz](ed|ation) (to (legally |lawfully )?(work|be employed)|for employment)\b|"
                      r"\b(work|employment) (authori[sz]\w+|eligibility|permit)\b|\bsponsor\w*|\bvisas?\b|\bimmigra\w*|"
                      r"\b(eligible|permitted|right|able|allowed|entitled) (to )?(legally |lawfully )?(be )?"
                      r"(work|employed)\b(?= (\w+ )*?(in|for any)\b)|\b(legally|lawfully) (\w+ )?(work|employed)\b|"
                      r"\bright to work\b|\bcitizen\w*|\bpermanent residen\w*|\bgreen card\b|"
                      r"\bopt\b(?! (in|out|into)\b)|"
                      r"\bcpt\b|\bead\b|\bh ?1 ?b\b|\bf ?1\b|\bnationality\b|\brefugee\b|\basyl\w*"),
    ("history", r"\b(previously|formerly|ever|before) (been )?(work|employ|intern|contract|consult)\w*|"
                r"\b(worked|employed|interned|contracted|consulted) (\w+ )?(here|for us|at us|by us|with us)\b|"
                r"\bhave you (\w+ )?(worked|interned|consulted|contracted) (at|for)\b|"
                r"\b(been|are you) (\w+ )?employed (at|by|with|here)\b|\b(worked|employed|work) (\w+ ){0,6}before$|"
                r"\bformer (\w+ )?(employee|intern|contractor|worker)\b|\bre ?hire\w*|"
                r"\bprevious(ly)? (employment|employee)\b|\brelative\w*|\bfamily member\w*|\brelated to\b(?! (?:this|the|your|our|that) (?:\w+ )?(?:position|role|job|field|work|opening|major|degree|posting|internship)\b)|\bspouse\b|"
                r"\bhousehold member|\bgovernment (employee|official|entity|agency|position|service)\b|"
                r"\b(employed|worked) (by|for) (\w+ ){0,4}government\b|\bpublic official\b|\bcivil service\b|"
                r"\bpolitically exposed\b|\bmilitary\b|\barmed forces\b|\bserved in\b"),
    ("identity", r"\bgender\w*|\bsex\b|\bsexual\w*|\bpronouns?\b|\brace\b(?! conditions?\b)|\bracial\b|\bethnic\w*|"
                 r"\bhispanic\b|\blatin[aox]\b|\bveterans?\b|\bdisab\w+|\btransgender\b|\blgbt\w*|\bage\b|"
                 r"\bhow old\b|\byears old\b|\b18 (years|or older|\+)|\bdate of birth\b|\bbirth ?(date|day)\b|\bdob\b|"
                 r"\breligio\w+|\bmarital\b|\bmarried\b|\bnational origin\b|\bindigenous\b|\baboriginal\b|"
                 r"\bself identif\w+"),
    ("consent", r"\bi (hereby )?(certify|agree|consent|acknowledge|attest|understand|confirm|authori[sz]e|have read|"
                r"accept|declare)\b|\bdo you (agree|consent|acknowledge|certify|accept|authori[sz]e)\b|"
                r"\bby (checking|clicking|submitting|signing|selecting|applying)\b|\bconsent\w*|\backnowledg\w+|"
                r"\battest\w*|\bcertify\b|\bcertification statement\b|\bterms (of|and|conditions)\b|"
                r"\b(accept|agree)\w* (to )?(the |our )?terms\b|\bprivacy\b|\barbitrat\w+|\bclass (or collective )?"
                r"action\b|\bsignature\b|\be ?sign\w*|\belectronic(ally)? sign\w*|\bsign here\b|\btext messag\w+|"
                r"\bsms\b|\bmarketing\b|\btalent (community|network|pool)\b|\bnewsletter\b|\bat will\b"),
)]
# "city", "state" and "location" are ordinary words, so the address test has its own exclusions
_ADDRESS = re.compile(
    r"\b(?<!e mail )(?<!email )(?<!ip )(?<!web )(?<!url )(?<!mac )address(es)?\b(?! (a|an|the|this|that|these|how)\b)|"
    r"\bstreet\b|\bapartment\b|\bapt\b|\bsuite number\b|\bzip\b|\bpostal\b|\bpost ?code\b|"
    r"\bcounty\b|\bcurrent (\w+ )?location\b|\blocation city\b|"
    r"\bcity\b|\bstate (of residence|province|territory)\b|\b(your|which|what|home|current|in) state\b(?! of)|"
    r"^state$|\bstate (do|are) you\b|\bresidence\b|\bwhere (do you|are you) (currently )?(live|living|located|reside|residing|based)\b|"
    r"\byour (current )?location\b")
_PREFERENCE = re.compile(r"\bprefer\w*|\brelocat\w*|\bwilling\b|\b(work|job|office) location")
_OWN_ADDRESS = re.compile(r"\b(home|current|mailing|residential) |\bwhere (do|are) you\b")
_SIGNS = ("visa", "sponsor", "citizen", "permanent resident", "green card")
_RACES = ("white", "black or african", "asian", "hispanic", "american indian", "native hawaiian")


def _from_options(options) -> str | None:
    """A vague label ("Please select one") still gives itself away by what it offers."""
    opts = [norm(o) for o in options or []]
    text = " | ".join(opts)
    if any(s in text for s in _SIGNS):
        return "authorization"
    if re.search(r"\bclearance\b|\btop secret\b", text):
        return "clearance"
    if re.search(r"\bu ?s person\b|\bitar\b|\bexport control", text):
        return "export"
    if re.search(r"\bconvict\w*|\bfelony\b", text):
        return "record"
    if sum(any(o.startswith(r) for o in opts) for r in _RACES) >= 2 \
            or re.search(r"\bveteran\b|\bdisabilit\w+|\bself identify\b|\bnon binary\b|\btransgender\b", text) \
            or {"male", "female"} <= set(opts) or {"man", "woman"} <= set(opts) or {"he him", "she her"} <= set(opts):
        return "identity"
    if any(re.match(r"(yes )?i (\w+ )?(consent|agree|acknowledge|certify|understand|accept|attest)\b|"
                    r"i do not (consent|agree)\b", o) for o in opts):
        return "consent"
    return None


def category(label, options=()) -> str | None:
    """Which kind of sensitive question this is, or None. When in doubt it names one."""
    raw, text = str(label or ""), norm(label or "")
    if re.search(r"\bEAR\b", raw) and not raw.isupper():
        return "export"
    if re.search(r"(?i)licen[sc]e\s*#", raw):
        return "secret"
    if (hit := next((name for name, pat in _DETECT if pat.search(text)), None)):
        return hit
    if _UPBRINGING.search(text):
        return "identity"
    if _ADDRESS.search(text) and not (_PREFERENCE.search(text) and not _OWN_ADDRESS.search(text)):
        return "address"
    return _from_options(options)


_HOLD = re.compile(
    r"\barbitrat\w+|\bclass (\w+ ){0,3}action\b|\b(class|collective) (\w+ )?waiver\b|\bjury (trial )?waiver\b|"
    r"\bwaive\w*\b.*\b(jury|class|collective)\b|\bnon ?disclosure\b|\bnda\b|\bconfidentiality\b|"
    r"\b(terms|conditions) (and conditions )?of (\w+ )?employment\b|\bemployment (terms|agreement|contract)\b|"
    r"\bat will\b|\bsignature\b|\be ?sign\w*|\belectronic(ally)? sign\w*|\bsign (here|below)\b|\bsigned\b|"
    r"\b(authori[sz]\w+|consent\w*|agree\w*|permission|permit|willing|release)\b.*\b(background|credit) "
    r"(check|investigation|report|screen\w*|verification|inquiry)|"
    r"\b(background|credit) (check|investigation|report|screen\w*|verification|inquiry)\w*\b.*"
    r"\b(authori[sz]\w+|consent\w*|release)\b")


def HOLD(label, options=()) -> bool:
    """True for what the applicant reads every single time: nothing approved once covers the next one. The options
    count too: "I agree" is often the label and the arbitration clause the box's own text."""
    return any(_HOLD.search(norm(text or "")) for text in (label, *(options or ())))


def categories(label, options=()) -> set[str]:
    """Every sensitive kind the label or an option touches, not only the first: a certification about a non-compete is
    a consent too, and the narrowest rule for reusing an approval has to win."""
    texts = [norm(t or "") for t in (label, *(options or ()))]
    found = {name for name, pattern in _DETECT if any(pattern.search(t) for t in texts)}
    return found | ({category(label, options)} - {None})


_PRIVACY = re.compile(r"\bprivacy (notice|policy|statement)\b")
_PRIVACY_WORDS = set((
    "i have read reviewed and acknowledge acknowledged acknowledgement agree agreed accept understand confirm "
    "consent to the our that of receipt job applicant applicants candidate candidates recruitment recruiting data for "
    "privacy notice policy statement please required by checking this box do you").split())


def privacy_notice(label, options=()) -> bool:
    """A plain acknowledgement of a privacy notice and nothing else: any further word could be a further promise."""
    text = norm(label or "")
    return bool(_PRIVACY.search(text)) and set(text.split()) <= _PRIVACY_WORDS \
        and all(set(norm(o).split()) <= _PRIVACY_WORDS | {"yes", "no", "not"} for o in options or ())


# ---- policies the applicant agrees to on every form (applying.accept_policies) ----------------------------------------
_POLICY = re.compile(
    r"\b(privacy|gdpr|ccpa|cpra|data protection|personal (data|information)|cookies?|arbitrat\w+|non ?disclosure|nda|"
    r"confidentiality|polic(y|ies)|terms (of (use|service)|and conditions)|data (consent|processing|privacy|retention)|"
    r"class (\w+ ){0,3}(action|waiver)|jury (trial )?waiver)\b|"
    r"\b(collect\w*|stor(e|ing)|process\w*|us(e|ing)|retain\w*)\b.{0,60}\b(data|information|responses|answers)\b")
# another promise, a statement of fact, or being contacted: never agreed to as "a policy"
_MORE = re.compile(
    r"\b(certif\w+|attest\w*|accura\w+|truthful\w*|true (and|to)|falsif\w+|text messag\w+|sms|whatsapp|marketing|newsletter|"
    r"promotion\w*|talent (community|network|pool)|future (opportunities|openings|roles|positions)|job alerts?|"
    r"background|credit|drug|medical|criminal|convict\w*|non ?compet\w*|non ?solicit\w*|at will|"
    r"terms (and conditions )?of employment|employment (terms|agreement|contract)|signature|signed?|sponsor\w*|visas?|"
    r"authori[sz]ed to work|relocat\w*|salary|fees?|opt out|opting out|withdraw|do not (agree|consent|accept)|"
    r"(are|were|have) you|were you|do you have|will you|bound by|subject to an?|previous(ly)?|current employer)\b")
_AGREES = re.compile(r"(yes )?(i )?(have read )?(and )?(fully )?(agree|accept|acknowledge|consent|understand|confirm)\b|yes$|i have read\b")


# ---- statements about the applicant that ride along with a policy ("... and that I am a U.S. citizen") ------------------
# The owner, 2026-12-23: these come from setup. The box is ticked only when setup says every one of them is true.
_AM = r"(?:\bi am|\bi m|\band am|\band)(?: (?:currently|legally|lawfully|also|either))*"
_CITIZEN_WORD = r"(?:an? )?(?:u s|us|united states) citizen"
_RIDERS = [(key, re.compile(pattern)) for key, pattern in (
    ("citizen_or_resident", rf"{_AM} {_CITIZEN_WORD} or (?:an? )?(?:(?:u s|us|united states|lawful|legal) )*permanent resident\b"),
    ("citizen", rf"{_AM} (?:{_CITIZEN_WORD}|a citizen of (?:the )?(?:united states(?: of america)?|u s|usa))\b"),
    ("us_person", rf"{_AM} (?:an? )?(?:u s|us|united states) person\b"),
    ("adult", rf"{_AM} (?:(?:at least|over|over the age of) 18(?: years?)?(?: (?:of age|old))?|18(?: years?)?(?: (?:of age|old))? (?:or|and) (?:older|over|above))\b"),
    ("authorized", rf"{_AM} (?:authori[sz]ed|eligible) to work in (?:the )?(?:united states|u s|usa)\b"),
    ("clearance", r"\bi (?:currently )?(?:hold|have|possess|maintain) an? (?:(?:active|current|valid) )*(?:(?:u s|us) )?(?:government )?(?:security )?clearance\b"),
    ("never_fired", r"\bi have never been (?:terminated|fired|dismissed|discharged)(?: (?:from|by) (?:any|an|a|my) (?:(?:previous|prior|former|past) )?"
                    r"(?:job|employer|employment|position))?(?: for cause)?\b"),
    ("vaccinated", r"\bi (?:am|have been) (?:fully )?vaccinated(?: against covid 19)?\b"),
    ("repays", r"\b(?:i )?(?:agree |promise )?to (?:repay|reimburse) (?:the |any |all )?training (?:costs?|expenses|fees)(?: if i (?:leave|resign|quit)(?: early)?)?\b"),
)]
# the start of the setup question that settles it, and the answer that makes the statement true
_RIDER_ASKS = {"us_person": ("are you a u s person", "yes"), "adult": ("are you at least 18", "yes"),
               "never_fired": ("have you ever been fired", "no"), "vaccinated": ("are you vaccinated against covid 19", "yes"),
               "repays": ("would you repay training costs", "yes"), "clearance": ("do you hold a u s security clearance", None)}
_ABOUT_ME = re.compile(r"\bi (?:(?:hereby|also|further|currently|fully|voluntarily|freely|expressly|specifically|explicitly|do|have) )*+"
                       r"(?!e\b|agree|accept|acknowledge|consent|understand|confirm|certify|authori[sz]e|give|gave|grant|provide|permit|allow|submit|appl(?:y|ied)\b|"
                       r"click|check|select|may\b|can\b|want|wish|would|(?:carefully )?read\b|reviewed|received|understood|been (?:given|provided|informed|notified|made aware)|"
                       r"had (?:the|an) opportunity|am (?:submitting|applying|providing|aware|agreeing|consenting|acknowledging|giving|entitled|not required|under no)|"
                       r"will (?:comply|abide|adhere|follow|keep|maintain|not disclose|be (?:contacted|notified|asked|informed)|receive))\w+")
# the same without "I": "... and that my family members do not work here". What happens to "my data" is the policy itself.
_ABOUT_MINE = re.compile(r"\bmy (?!(?:personal |own |application |candidate |applicant |job |private |sensitive )*(?:data|information|details|application|rights?|privacy|consent|"
                         r"choices?|submission|signature|agreement|acceptance|acknowledge?ment|permission|resume|cv|profile|records?|account|email|request|use|candidacy|answers?|responses?)\b)\w+|"
                         r"\b(?:of mine|none of my|relatives?|family|spouse|household)\b")
_PLEDGE = re.compile(r"\b(?:agree\w*|commit|promise|willing|able|available) to (?:work|repay|reimburse|pay|relocate|travel|assign|undergo|take|start|attend)\b|"
                     r"\brepay\w*|\breimburs\w*|\bvaccinat\w*|\bimmuni[sz]\w*|\bterminated\b|\bfired\b|\binventions?\b|"
                     r"\b(?:belongs?|assigned) to the (?:company|employer)\b|\bon ?site\b|\b(?:u s|us|united states) (?:citizen|person)\b|\byears (?:old|of age)\b")


def _rider_true(key: str, profile: dict, said: dict) -> bool | None:
    """What setup says about one such statement; None when it doesn't settle it."""
    work = profile.get("work_authorization") or {}
    if key in _RIDER_ASKS:
        ask, want = _RIDER_ASKS[key]
        got = next((norm(a) for q, a in said.items() if norm(q).startswith(ask)), "")
        if key == "clearance":   # "Secret, inactive" doesn't settle "an active clearance"
            return False if got in ("no", "none") else None
        return got == want if got in ("yes", "no") else None
    value = {"citizen": lambda: _us_citizen(work), "citizen_or_resident": lambda: work.get("us_citizen_or_permanent_resident"),
             "authorized": lambda: work.get("authorized_to_work_in_us")}[key]()
    return value if isinstance(value, bool) else None


def riders(text, profile: dict | None, said: dict | None = None) -> tuple[str, dict[str, bool | None]]:
    """(the text without the statements about the applicant this file knows, for each one whether setup says it is true).
    `said`: the setup questions in plain words, with their answers."""
    text, found = norm(text or ""), {}
    for key, pattern in _RIDERS:
        text, hits = pattern.subn(" rider ", text)
        if hits:
            found[key] = _rider_true(key, profile or {}, said or {})
    text = " ".join(text.split())
    if found and re.search(r"\brider (?:or|unless|if|but|except|without|who|with|on|at|in|for|under|as|until)\b|"
                           r"\b(?:not|never|unless|if|whether)\b.*\brider\b", text):
        found["condition"] = None   # a condition or a second choice: another statement
    return text, found


def policy_agreement(field: dict, profile: dict | None = None, said: dict | None = None):
    """The value that agrees, when this field only asks for agreement to a policy or notice (privacy, data use, GDPR,
    arbitration, NDA, terms of use); None for anything that asks or promises more. A statement about the applicant beside
    the policy has to be true by setup, every word of it."""
    label, options, kind = norm(field.get("label") or ""), list(field.get("options") or []), field.get("kind")
    every = " | ".join([label, *map(norm, options)])
    said_text = " | ".join([label, *(norm(o) for o in options if not re.search(r"\b(not|no|decline|disagree)\b", norm(o)))])
    if not _POLICY.search(every) or not field.get("required") and _CHECKS.search(label):
        return None   # leave to check the answers or call the references goes along only where the form requires it
    rest, facts = riders(said_text, profile, said)
    sensitive = {"authorization", "clearance", "export", "record", "secret"} - ({"export"} if facts.get("us_person") else set())
    if not all(facts.values()) or _MORE.search(rest) or _ABOUT_ME.search(rest) or _ABOUT_MINE.search(rest) or _PLEDGE.search(rest) \
            or categories(rest) & sensitive:
        return None
    if "consent" not in categories(field.get("label"), options):
        return None   # "Do you have experience with GDPR?"
    if kind == "checkbox_single":
        return True
    if kind not in _CHOICE:
        return None
    yes = [o for o in options if _AGREES.match(norm(o)) and not re.search(r"\b(not|no|never|decline|disagree)\b", norm(o))]
    if len(yes) != 1:
        return None
    return [yes[0]] if kind == "checkbox" else yes[0]


# The owner, 2026-12-23: the standard notice about getting documents electronically is agreed to, and signed with the name in the profile
_E_RECORD = re.compile(r"\belectronic (?:records?|communications?)(?: and (?:electronic )?signatures?)? (?:disclosure|consent|agreement|notice)\b")
_E_AGREE = re.compile(r"\bconsent to (?:receiv\w+|the use of|us\w+)\b.{0,80}\belectronic|\bagree to (?:this|the) electronic\b")
_SIGN_NAME = re.compile(r"\b(?:signature below|sign\w* (?:with )?your (?:full |legal )*name|typ\w+ your (?:full |legal )*name|sign (?:here|below))\b")
# anything else signed along with it
_E_MORE = re.compile(r"\b(?:background|credit|consumer report\w*|drug|medical|criminal|convict\w*|felony|non ?compet\w*|non ?solicit\w*|arbitrat\w+|jury|class action|"
                     r"waive\w*|at will|salary|wages|deduct\w*|repay\w*|reimburs\w*|inventions?|certif\w+|attest\w*|citizen\w*|visas?|sponsor\w*|authori[sz]ed to work|"
                     r"text messag\w+|sms|automated|marketing|references|social security|date of birth|years of age|offer of employment|employment (?:agreement|contract))\b")


def electronic_records(field: dict, profile: dict | None):
    """Agreement to get this company's documents electronically: the applicant's name where the form wants it signed by
    name, else the choice that agrees. None when the text is about, or adds, anything else."""
    label, kind = norm(field.get("label") or ""), field.get("kind")
    if not field.get("required") or not _E_RECORD.search(label) or not _E_AGREE.search(label) or _E_MORE.search(label) \
            or _ABOUT_ME.search(label) or _PLEDGE.search(label):
        return None
    if kind == "text":
        name = (profile or {}).get("name") or {}
        first, last = str(name.get("first") or "").strip(), str(name.get("last") or "").strip()
        return f"{first} {last}" if first and last and _SIGN_NAME.search(label) else None
    return _pick(field, True)


# ---- the other consents on nearly every form (same switch) -------------------------------------------------------------
# The owner, 2026-12-23: these are answered too. Each has to be the only thing asked: one word about anything else and it stops.
_TEXTS = re.compile(r"\b(text messag\w+|sms)\b")
_TRUE = re.compile(r"\b(certif\w+|attest\w*|declare|confirm|acknowledge|affirm(?:ing)?)\b.*\b(information|answers?|responses|statements|application|above)\b"
                   r".*\b(true|accurate|correct|truthful|complete)\b|"
                   r"\b(certif\w+|attest\w*|declare|confirm|affirm)\b.*\b(true|accurate|correct|truthful)\b.*\b(information|answers|responses|statements)\b")
_OTHER_JOBS = re.compile(r"\b(consider\w*|keep|retain)\b.*\b(other|future|additional|similar)( \w+)? (opportunit\w+|openings?|roles?|positions?|jobs?)\b")
_EVERY_TRUE = set("""clicking submit affirming documents part you your candidacy rescission rescinded offer i hereby certify attest declare confirm acknowledge affirm agree understand and or that the this my a an any all of to in on
for by with is are be may will can could if as well such it have has provided given submitted supplied entered made contained herein above
information answers answer responses statements statement application materials resume form true accurate correct truthful complete completed
best knowledge belief ability false misleading falsified inaccurate incomplete falsification falsifications misrepresentation misrepresentations
misstatement misstatements omission omissions fact facts material result lead cause grounds disqualification disqualify disqualified me from
employment consideration considered further employed hired termination terminated dismissal discharge rejection rejected refusal withdrawal
withdrawn offer job hire hiring company immediate when discovered regardless time at which do you your checking box yes no not certification
required please select review reviewed read subsequently later thereafter afterwards selected""".split())
_EVERY_JOB = set("""i hereby authorize authorise agree consent acknowledge accept would like want do you your to be the a an and or for of in on
this that my me team talent acquisition recruiting recruitment recruiters hiring people consider considered consideration keep retain application resume
information profile file other future additional similar job jobs opportunity opportunities opening openings role roles position positions within at
with addition specific one am applying applied may match matches fit skills experience company s yes no not is are by checking box please select
required""".split())


_TITLE_CASE = re.compile(r"(?<![.?!:] )(?<!^)\b(?:To|Be|And|For|Considered|Receive|That|My|Is|Other)\b")
# The owner, 2026-12-23: automated calls get a yes only where the form can't be sent without it, otherwise no
_CALLS = re.compile(r"\b(?:automated|autodialed|auto dialed|pre ?recorded|phone|telephone)(?: \w+){0,2} calls?\b|\bautomated calls?\b")
_EVERY_CALL = _EVERY_JOB | set("""receive receiving automated autodialed auto dialed prerecorded pre recorded artificial voice calls call phone telephone
number contact contacted mobile cell about from regarding""".split())


def _said(field: dict, allowed: set[str], company: str, names_too: bool = False) -> bool:
    """Nothing in the label but the allowed words and the company's name. `names_too`: other capitalized names as well, for
    a company that calls itself something else ("the RV Tech team"); never for a statement about the applicant."""
    label = str(field.get("label") or "")
    text = f" {norm(label)} "
    for name in filter(None, (norm(company), norm(company).split(" ")[0])):
        text = text.replace(f" {name} ", " ")
    names = {w for word in re.findall(r"(?<![.?!:] )(?<!^)\b[A-Z][\w&.]*", label) for w in norm(word).split()} \
        if names_too and not _TITLE_CASE.search(label) else set()   # In Title Case every word would pass for a name
    return set(text.split()) <= allowed | names - _LOUD


# a capital letter must not hide a word that changes the question
_LOUD = set("""us u s usa gpa ai nda sms ead cpt opt dhs itar ear citizen citizenship visa felony clearance background drug credit weekends non
compete arbitration never convicted signature sponsorship government military relocate relocation salary not no""".split())


# "only allow checking my info and contacts if its required": the information given, and the references named
_CHECKS = re.compile(r"\b(?:verify|verif\w+|check|confirm|validate)\b(?: \w+){0,4} (?:information|answers|statements|application|accuracy|them)\b|\b(?:contact|call|speak (?:to|with)|reach out to|check)\b(?: \w+){0,5} references?\b")
_LETS = re.compile(r"\b(?:authori[sz]e|allow|permit|consent|agree|permission|may we|can we)\b")
_EVERY_CHECK = set("""i hereby certify attest declare confirm affirm acknowledge agree understand and or that the this my a an all of to in for by with is are be do does you your have has provided given submitted supplied entered
made contained herein above information answers answer responses statements statement application resume form true accurate correct truthful complete accuracy best knowledge belief any
authorize authorise consent allow permit permission give grant may can we us company verify verification verifying check checking validate contact contacting call speak reach out reference references listed named
professional personal them its representatives yes no please select checking box""".split())


def check_consent(field: dict, company: str = ""):
    """Leave to check the information in the application or to contact the references: yes where the form requires it. None when it says
    anything more (a background check, employers, a release from liability), and for an optional question, which stays blank."""
    text = norm(field.get("label") or "")
    if HOLD(field.get("label"), field.get("options") or []) or categories(field.get("label"), field.get("options") or []) - {"consent"} or re.search(r"\bany (?:company|information)\b|\binformation about\b", text):
        return None
    if not field.get("required") or not _CHECKS.search(text) or not _LETS.search(text) or not _said(field, _EVERY_CHECK, company) or re.search(r"\b(?:not|no|never)\b", text):
        return None
    if field.get("kind") in ("radio", "select", "combobox", "buttons", "checkbox") and not field.get("options"):
        return None
    return _pick(field, True)


def _pick(field: dict, agree: bool):
    """The one choice that plainly agrees (or refuses); a required single box can only be ticked."""
    options, kind = list(field.get("options") or []), field.get("kind")
    if kind == "checkbox_single":
        return True if agree else None
    if kind not in _CHOICE:
        return None
    no = [o for o in options if re.fullmatch(r"no|(?:no )?i (?:do not|don t) (?:agree|consent|certify|wish|want)(?: to (?:receiv\w+|get)"
                                             r"(?: sms| text)?(?: messages| updates| texts)?)?", norm(o))]
    yes = [o for o in options if re.fullmatch(r"(?:yes )?i (?:agree|consent|certify|accept|acknowledge|confirm|authori[sz]e)|yes", norm(o))]
    hits = yes if agree else no
    if len(hits) != 1:
        return None
    return hits if kind == "checkbox" else hits[0]


def consent_answer(field: dict, company: str = ""):
    """The usual answer to an everyday consent: yes to "my answers are true" and to being considered for other jobs, no to
    text messages. None for anything that says more."""
    label, options = field.get("label"), list(field.get("options") or [])
    text, kinds = norm(label or ""), categories(label, options)
    if kinds != {"consent"} or HOLD(label, options) or any(re.search(r"\b(background|credit|drug)\b", norm(o)) for o in options):
        return None
    if _TEXTS.search(text):
        return None if _TRUE.search(text) or _OTHER_JOBS.search(text) else _pick(field, False)
    if _CALLS.search(text):
        if not field.get("required") or not _said(field, _EVERY_CALL, company):
            return None
        refuses = any(re.search(r"\b(no|not|don t|decline|disagree)\b", norm(o)) for o in options)
        return _pick(field, not refuses)
    if re.search(r"\bnot (true|accurate|correct|complete|truthful)\b|\bdo not (certify|agree|consent)\b", text):
        return None
    if _TRUE.search(text) and _said(field, _EVERY_TRUE, company) or _OTHER_JOBS.search(text) and _said(field, _EVERY_JOB, company, names_too=True):
        return _pick(field, True)
    return None


# "acknowledge this by entering today's date" is filled in when all it acknowledges is a promise to tell the recruiter about changed
# answers, that the answers are true, or a policy that is agreed to anyway
_DATE_IT = re.compile(r"(?:please )?(?:(?:acknowledge|confirm|sign|agree to|indicate your (?:agreement|acknowledgement|acknowledgment)|show your agreement)(?: to)?(?: this| the above| this statement)?(?: below)? "
                      r"(?:by|with) (?:entering |typing |providing |writing |selecting |adding )?(?:today s|the current) date(?: below| here)?|"
                      r"(?:enter|type|provide|select|write|add) (?:today s|the current) date(?: below| here)? to (?:acknowledge|confirm|agree|sign)(?: to)?(?: this| the above| this statement)?)")
_HEADING = re.compile(r"(?:candidate |applicant )?(?:acknowledge?ment|certification|statement|declaration|please note|note)")
_CHANGES = r"(?:(?:any|these|those|the|such) )?(?:changes?|updates?)"
_ANSWERS = r"(?:(?:the|my|your|these|any) )?(?:responses|answers|information)(?: (?:provided|given|submitted))?(?: (?:herein|here|above|in this (?:application|form)))?"
_TELL = r"(?:you|i) (?:will|agree to) (?:promptly |immediately )?(?:share|communicate|notify|inform|tell|update|report|provide)"
_WHO = r"(?:your|my|the|our) (?:assigned )?(?:recruiter|recruiting team|hiring team|talent team)"
_KEEP_POSTED = re.compile(rf"if (?:there are {_CHANGES} (?:in|to) {_ANSWERS}|{_ANSWERS} changes?) {_TELL} (?:{_CHANGES} (?:with|to) {_WHO}|{_WHO}(?: (?:of|about) {_CHANGES})?)|"
                          rf"{_TELL} {_WHO} (?:of|about|if there are) {_CHANGES}(?: (?:in|to) {_ANSWERS})?")


def dated_acknowledgement(field: dict, company: str = "") -> str | None:
    """Today's date for "please acknowledge this by entering today's date". None when any sentence of it says something else."""
    label, kind = str(field.get("label") or ""), field.get("kind")
    if not field.get("required") or kind not in ("date", "date_parts", "text") or HOLD(label) or re.search(r"(?i)\bdd ?[/.-] ?mm\b", label):
        return None
    parts = [t for t in (norm(re.sub(r"(?i)\(?\bmm ?/ ?dd ?/ ?yyyy\b\)?", " ", s)) for s in re.split(r"[.!?:;\n]+", label)) if t]
    rest = [t for t in parts if not _DATE_IT.fullmatch(t)]
    if len(rest) == len(parts):
        return None
    said = [t for t in rest if not _HEADING.fullmatch(t)]
    for text in said:
        one = {"label": text, "kind": "checkbox_single", "options": [], "required": True}
        if not (_KEEP_POSTED.fullmatch(text) or consent_answer(one, company) is True or policy_agreement(one) is True):
            return None
    if not said:
        return None   # "acknowledge this": nothing here says what
    return f"{date.today():%m/%d/%Y}" if kind == "text" else date.today().isoformat()


# ---- answers (strict: the whole label, or nothing) -------------------------------------------------------------------
# the company's group, as "have you worked here or at a subsidiary?" names it
_GROUP_WORDS = ("subsidiary", "subsidiaries", "affiliate", "affiliates", "affiliated")
_GROUP_NAME = r"(?:subsidiary|subsidiaries|affiliate|affiliates|affiliated companies)"
_AND_OR = r"(?:or|and|and or)"
_OR_ITS_GROUP = (rf"(?: {_AND_OR}(?: (?:at|by|for|with))?(?: (?:any of|one of))? (?:our|its|their|a|an|any)(?: other)? "
                 rf"{_GROUP_NAME}(?: {_AND_OR}(?: (?:our|its|their|any))?(?: other)? {_GROUP_NAME})?)?")
_US = r"(?:the )?(?:united states of america|united states|u s a|u s|usa|us)"
_EMPLOYER = r"(?: for (?:any employer|any company|this position|this role|this job|our company|this company))?"
_HOW = r"(?:(?:currently|legally|lawfully) )*"
_AUTHORIZED = re.compile(rf"are you {_HOW}(?:authori[sz]ed|eligible|permitted) to (?:(?:legally|lawfully) )?work "
                         rf"(?:(?:lawfully|legally) )?in {_US}(?: (?:lawfully|legally))?{_EMPLOYER}")
_FUTURE = r"(?:(?:either )?now or in the future|now or will you in the future|currently or will you in the future|"\
          r"or will you in the future|in the future)"
_SPONSOR = re.compile(
    rf"(?:will|do|would) you (?P<when1>{_FUTURE} )?(?:(?:now|currently) )?(?:require|need) "
    rf"(?:(?:visa|employment visa|work visa|immigration|employer|company|employment) )?(?:visa )?sponsorship"
    rf"(?: for (?:an )?(?:employment visa status|employment visa|work visa|work authori[sz]ation|"
    rf"employment authori[sz]ation|employment|visa status|visa|immigration related (?:employment )?benefits?))?"
    rf"(?: (?:to (?:(?:legally|lawfully) )?(?:work|continue working)(?: (?:legally|lawfully))? )?in {_US})?"
    rf"{_EMPLOYER}(?P<when2> (?:either )?(?:now or )?in the future| now or in the future)?")
_PR = r"(?:(?:a )?(?:(?:u s|us|united states|lawful|legal) )*permanent resident(?: of " + _US + r")?"\
      r"(?: (?:or )?(?:a )?green card holder)?|(?:a )?(?:(?:u s|us) )?green card holder)"
_CITIZEN_OR_PR = re.compile(rf"are you (?:currently )?(?:either )?(?:a |an )?(?:u s|us|united states) citizen"
                            rf"(?: or)? (?:an? )?{_PR}")
_CITIZEN = re.compile(rf"are you (?:currently )?(?:a (?:u s|us|united states) citizen|a citizen of {_US})")
# brackets that only explain: the country's short form, the answer format, names of work visas (never OPT / CPT / EAD)
_VISA_WORD = r"(?:h ?-? ?1 ?-? ?b1?|tn|e-?3|o-?1|l-?1|visa|status|sponsorship|for example|such as|e\.?g\.?|i\.?e\.?|"\
             r"etc\.?|or|and|[,;:./ ])"
_HARMLESS = re.compile(rf"(?i)\(\s*(?:required|optional|yes\s*/\s*no|y\s*/\s*n|u\.?s\.?a?\.?|"
                       rf"(?:(?:e\.?g\.?|i\.?e\.?|for example|such as)[,:]?\s*){_VISA_WORD}+)\s*\)")
# a second look behind the anchored patterns: any of these turns the question into another one
_UNCLEAR = re.compile(r"\b(not|without|unless|except|other than|outside|or are you|permanent basis|indefinite\w*|"
                      r"opt|cpt|ead)\b")


def _core(label) -> str:
    """The label as the strict patterns read it; "" when it has something they can't read."""
    raw = str(label or "")
    if raw.count("?") > 1 or any(c.isalpha() and not c.isascii() for c in raw):
        return ""   # two questions, or words norm() would silently drop
    text = norm(_HARMLESS.sub(" ", raw))
    text = re.sub(r"^(?:(?:required|optional|voluntary|please (?:indicate|confirm)) )+", "", text)
    return re.sub(r"(?: (?:required|optional))+$", "", text)


def _yes_no(want: bool, options: list[str], question: str) -> str | None:
    """The one option that says yes (or no) and adds nothing the question didn't say."""
    word = "yes" if want else "no"
    hits = [o for o in options if norm(o).split(" ")[:1] == [word]]
    if len(hits) != 1:
        return None
    tail = norm(hits[0]).split(" ")[1:]
    allowed = set(question.split()) | {"i", "am", "do", "will", "would", "have", "a", "an", "the"}
    if not want:
        allowed |= {"not", "don", "t"}
    if set(tail) - allowed:
        return None
    # "Yes - I am a U.S. citizen" to "a citizen or permanent resident?" picks one side: a claim of its own
    sides = {"citizen", "permanent", "resident", "green", "now", "future", "currently", *_GROUP_WORDS}
    group = names_group(question)
    if group and want:
        sides |= {"here", "us"}   # the saved "yes" doesn't say whether it was the company or another in its group
    if (group or "or" in question.split()) and sides & set(tail) and "or" not in tail:
        return None
    if group and want and "or" in tail and set(_GROUP_WORDS) & set(tail) and not {"here", "us"} & set(tail):
        return None   # "Yes, at a subsidiary or affiliate" still leaves out the company itself
    return hits[0]


def names_group(label) -> bool:
    """The question also covers the company's subsidiaries or affiliates."""
    return bool(set(_GROUP_WORDS) & set(norm(label).split()))


def _boolean(want, field: dict, question: str) -> str | bool | None:
    if not isinstance(want, bool):
        return None
    kind = field.get("kind")
    if kind == "checkbox_single":
        return want
    if kind in _CHOICE:
        return _yes_no(want, list(field.get("options") or []), question)
    return ("Yes" if want else "No") if kind in _TEXT else None


def _is_us_name(country) -> bool | None:
    """None for an entry that mentions the U.S. along with something else: it can't be read either way."""
    name = norm(country)
    if re.fullmatch(rf"{_US}|u s of america|american", name):
        return True
    return None if re.search(r"\b(united states|usa|us|u s|american?)\b", name) else False


def _us_citizen(work: dict) -> bool | None:
    listed = work.get("citizenship") or []
    listed = [x for c in ([listed] if isinstance(listed, str) else listed) for x in str(c).split(",") if norm(x)]
    found = [_is_us_name(x) for x in listed]
    if not found or (None in found and True not in found):
        return None
    citizen = True in found
    if citizen and work.get("us_citizen_or_permanent_resident") is not True:
        return None   # the profile contradicts itself
    return citizen


def _work_answer(field: dict, profile: dict, text: str) -> str | bool | None:
    work = profile.get("work_authorization") or {}
    if text and re.fullmatch(r"(?:\d+ )?did you answer no to question \d+ you are not (?:legally )?authorized to work in the (?:united states|us|u s) or yes to question \d+ "
                    r"you will need (?:\w+ ){1,4}?to sponsor you for a (?:work )?visa", text):   # the two answers it asks back, both spelled out
        ok = work.get("authorized_to_work_in_us") is True and work.get("requires_sponsorship_now_or_future") is False
        return _boolean(False, field, text) if ok else None
    if not text or _UNCLEAR.search(text):
        return None
    if (m := _SPONSOR.fullmatch(text)):
        need = work.get("requires_sponsorship_now_or_future")
        # "yes, now or later" doesn't say whether it is needed today
        if need is True and not (m["when1"] or m["when2"] or re.match(r"will you (require|need)\b", text)):
            return None
        return _boolean(need, field, text)
    if _AUTHORIZED.fullmatch(text):
        # a visa ties the job to a sponsor: authorized, but not for just any employer
        if re.search(r"\bfor any (employer|company)$", text) \
                and work.get("requires_sponsorship_now_or_future") is not False:
            return None
        return _boolean(work.get("authorized_to_work_in_us"), field, text)
    if _CITIZEN_OR_PR.fullmatch(text):
        return _boolean(work.get("us_citizen_or_permanent_resident"), field, text)
    if _CITIZEN.fullmatch(text):
        return _boolean(_us_citizen(work), field, text)
    return None


# ---- voluntary self-identification -----------------------------------------------------------------------------------
_DECLINE = re.compile(r"(?:i )?(?:would )?(?:decline|(?:prefer|choose) not|(?:do not|don t) (?:wish|want))"
                      r"(?: to)?(?: (?:self identify|answer|disclose|say|respond|specify|provide this information))?")
_ASK = r"(?:(?:what is your|please (?:select|indicate|choose|identify) your|your) )?"
_EEO_LABEL = [(key, re.compile(_ASK + pattern)) for key, pattern in (
    ("gender_identity", r"gender identity"),
    ("gender", r"gender"),
    ("race", r"(?:race|race ethnicity|race and ethnicity|race or ethnicity|ethnicity)"),   # "ethnicity" over a yes/no about Hispanic origin finds no race in the list
    ("hispanic_or_latino", r"(?:(?:are you )?(?:of )?hispanic(?: or)? latino(?: ethnicity| origin)?)"),
    ("veteran", r"(?:protected )?veteran status"),
    ("disability", r"(?:disability|disability status|do you have a disability)"),
    ("sexual_orientation", r"sexual orientation"),
    ("transgender", r"(?:are you transgender|do you identify as transgender|transgender status)"),
)]
_GENDERS = {"male": {"male", "man"}, "female": {"female", "woman"}, "non binary": {"non binary", "nonbinary"}}
_HISPANIC = {"yes": {"yes", "yes hispanic or latino", "yes i am hispanic or latino", "hispanic or latino"},
             "no": {"no", "no not hispanic or latino", "not hispanic or latino", "no i am not hispanic or latino"}}
_DISABILITY = {
    "yes": {"yes", "yes i have a disability", "yes i have a disability or have had one in the past",
            "yes i have a disability or previously had a disability",
            "yes i have a disability or have a history record of having a disability"},
    "no": {"no", "no i do not have a disability", "no i don t have a disability",
           "no i do not have a disability and have not had one in the past",
           "no i don t have a disability and have not had one in the past"}}
_VETERAN = {
    "not_veteran": re.compile(r"(?:no )?(?:i am )?not a veteran(?: .*never served.*)?"),
    "not_protected": re.compile(r"(?:no )?i am not a protected veteran"),
    "protected": re.compile(r"(?:yes )?i am a protected veteran|i identify as one or more of the classifications of "
                            r"(?:a )?protected veterans?(?: listed above)?")}


def _one(options: list[str], test) -> str | None:
    hits = list(dict.fromkeys(o for o in options if test(norm(o))))
    return hits[0] if len(hits) == 1 else None


def _race(value: str, hispanic: str, options: list[str]) -> str | None:
    """A list that mixes "Hispanic or Latino" in with the races asks both facts at once."""
    mine, latin = norm(value), norm(hispanic)
    marker = r"\s*\(\s*not hispanic( or latino)?\s*\)"
    marked = [o for o in options if re.search(r"(?i)" + marker, o)]
    alone = [o for o in options if o not in marked and re.search(r"\b(hispanic|latin[aox])\b", norm(o))]
    if alone and latin == "yes":
        # with no "(Not Hispanic or Latino)" on the races, a race would be just as right
        return _one(alone, lambda n: n in _HISPANIC["yes"]) if marked else None
    if (alone or marked) and latin != "no":
        return None
    races = [o for o in options if o not in alone]
    hits = [o for o in races if norm(re.sub(r"(?i)" + marker, "", o)) == mine]
    return hits[0] if len(hits) == 1 else None


_NUMBERED = re.compile(r"^\s*\d{1,2}\s*[.)]\s+(?=\D)")
_TRAILS = re.compile(r"(?i)\s*\(\s*(?:united states(?: of america)?|u\.?\s?s\.?(?:\s?a\.?)?|candidates? only)\s*\)\s*$")


def plain_choice(option: str) -> str:
    """"2. Man", "White (United States of America)", "4. I decline (Candidate ONLY)": the choice without the list's number and the form's own notes."""
    text = _NUMBERED.sub("", str(option))
    while (shorter := _TRAILS.sub("", text)) != text and shorter.strip():
        text = shorter
    return text


def _identity(key: str, value: str, eeo: dict, options: list[str]) -> str | None:
    """The one choice that says what setup says. Read without the decoration, given back as the form writes it."""
    plain = [plain_choice(o) for o in options]
    pick = _identity_plain(key, value, eeo, plain)
    hits = list(dict.fromkeys(o for o, p in zip(options, plain) if p == pick)) if pick is not None else []
    return hits[0] if len(hits) == 1 else None


def _identity_plain(key: str, value: str, eeo: dict, options: list[str]) -> str | None:
    mine = norm(value)
    if not mine:
        return None
    if _DECLINE.fullmatch(mine):
        if key == "race" and norm(eeo.get("hispanic_or_latino")) == "yes" \
                and any(re.search(r"\b(hispanic|latin[aox])\b", norm(o)) for o in options):
            return None
        return _one(options, _DECLINE.fullmatch)
    if key in ("gender", "gender_identity"):
        if key == "gender_identity":
            plain = set().union(*_GENDERS.values())
            if any(norm(o) not in plain and not _DECLINE.fullmatch(norm(o)) for o in options):
                return None
        return _one(options, lambda n: n in _GENDERS.get(mine, ()))
    if key == "race":
        return _race(value, eeo.get("hispanic_or_latino", ""), options)
    if key == "hispanic_or_latino":
        return _one(options, lambda n: n in _HISPANIC.get(mine, ()))
    if key == "disability":
        return _one(options, lambda n: n in _DISABILITY.get(mine, ()))
    if key == "sexual_orientation":
        return _one(options, lambda n: n == mine)
    if key == "veteran":
        which = next((k for k, pat in _VETERAN.items() if pat.fullmatch(mine)), None)
        if not which:
            return None
        hit = _one(options, _VETERAN[which].fullmatch)
        if not hit and which == "not_veteran":   # no veteran at all is also no protected veteran
            hit = _one(options, _VETERAN["not_protected"].fullmatch)
        return hit
    return None


def disability_form(field: dict) -> bool:
    """The checkbox of the U.S. government's disability form (CC-305): its label is only "check one of the boxes below",
    its three answers are fixed."""
    said = [norm(o) for o in field.get("options") or []]
    return field.get("kind") in ("checkbox", "radio") and len(said) == 3 and any(n in _DISABILITY["yes"] - {"yes"} for n in said) \
        and any(n in _DISABILITY["no"] - {"no"} for n in said) and any(_DECLINE.fullmatch(n) for n in said) \
        and bool(re.fullmatch(r"please check one of the boxes(?: below)?", norm(field.get("label"))))


def disability_box(field: dict, profile: dict):
    """The setup answer on that form, else None."""
    eeo = profile.get("eeo") or {}
    value = _identity("disability", str(eeo.get("disability") or "").strip(), eeo, list(field.get("options") or []))
    return [value] if value and field.get("kind") == "checkbox" else value


_UPBRINGING = re.compile(r"\bmain (?:household )?earner\b|\bhousehold earner\b|\bfree school meals?\b|\btype of (?:secondary )?school did you (?:mainly |mostly )?attend\b"
                         r"|\b(?:education|qualifications?)\b.*\b(?:either|any|one|both) of your (?:parents?|guardians?)\b|\bsocio ?economic background\b")


def _upbringing(field: dict, profile: dict, text: str):
    """The voluntary questions about the home someone grew up in. Setup only says "decline" to those: picked when the list has exactly one such
    choice, else nothing."""
    if field.get("kind") not in _CHOICE or not _UPBRINGING.search(text) or re.search(r"\b(?:experience|support\w*|consent|contact|current|will|volunteer\w*|children|your household|documents|supervised|bursary)\b", text) or not _DECLINE.fullmatch(norm(str((profile.get("eeo") or {}).get("other_voluntary") or ""))):
        return None
    hits = [o for o in field.get("options") or [] if _DECLINE.fullmatch(norm(o)) or re.search(r"\b(?:prefer|choose) not to (?:say|answer|disclose)$", norm(o))]
    return None if len(hits) != 1 else hits if field["kind"] == "checkbox" else hits[0]


def _eeo_answer(field: dict, profile: dict, text: str) -> str | None:
    key = next((k for k, pat in _EEO_LABEL if pat.fullmatch(text)), None)
    if not key:
        return _upbringing(field, profile, text)
    eeo = profile.get("eeo") or {}
    stored = {"gender_identity": "gender", "transgender": "other_voluntary"}.get(key, key)
    value = str(eeo.get(stored) or "").strip()
    if key == "transgender" and not _DECLINE.fullmatch(norm(value)):
        return None   # the only thing other_voluntary can say for certain is "no thank you"
    kind = field.get("kind")
    if kind in _CHOICE:
        return _identity(key, value, eeo, list(field.get("options") or []))
    # a text box gets the profile's own words; "Race" typed by hand would lose the Hispanic half
    if kind in _TEXT and value and key not in ("race", "gender_identity", "transgender"):
        return value
    return None


# ---- address ---------------------------------------------------------------------------------------------------------
_STATES = dict(zip(
    "al ak az ar ca co ct de dc fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc nd oh ok or "
    "pa pr ri sc sd tn tx ut vt va wa wv wi wy".split(),
    ("alabama,alaska,arizona,arkansas,california,colorado,connecticut,delaware,district of columbia,florida,georgia,"
     "hawaii,idaho,illinois,indiana,iowa,kansas,kentucky,louisiana,maine,maryland,massachusetts,michigan,minnesota,"
     "mississippi,missouri,montana,nebraska,nevada,new hampshire,new jersey,new mexico,new york,north carolina,"
     "north dakota,ohio,oklahoma,oregon,pennsylvania,puerto rico,rhode island,south carolina,south dakota,tennessee,"
     "texas,utah,vermont,virginia,washington,west virginia,wisconsin,wyoming").split(",")))
_ADDRESS_LABEL = [(key, re.compile(pattern)) for key, pattern in (
    ("street", r"(?:(?:home|current|mailing) )?street(?: address)?(?: (?:line )?1)?|"
               r"(?:street )?address(?: line)? 1|address"),
    ("line2", r"(?:street )?address(?: line)? 2|apartment(?: or)?(?: suite)?(?: unit)?(?: number)?|"
              r"apt suite(?: unit)?(?: etc)?"),
    ("city", r"(?:(?:home|current) )?city(?: town)?|city of residence"),
    ("state", r"(?:(?:home|current) )?state(?: province)?(?: region)?|state of residence|"
              r"(?:what|which)(?: (?:u s|us))? state do you (?:currently )?(?:live|reside) in"),
    ("zip", r"zip(?: code)?|postal code|zip(?: code)? postal code|postal zip code|zip postcode"),
    ("county", r"county"),
    ("location", r"(?:what is your )?current location|where are you (?:currently )?(?:based|located)|"
                 r"where do you (?:currently )?(?:live|reside)|location city|current location city|(?:current )?city (?:and )?state"),
)]


def _state_names(state: str) -> tuple[str, str]:
    """(full name as written, two-letter code or "")."""
    s = norm(state)
    if s in _STATES:
        return _STATES[s].title().replace(" Of ", " of "), s.upper()
    code = next((c.upper() for c, name in _STATES.items() if name == s), "")
    return str(state).strip(), code


def as_shown(field: dict) -> dict | None:
    """A filled dropdown whose list wasn't opened (a draft from an earlier run), with what it shows as its only choice: it
    is kept when that is the applicant's answer. Anything else shown is no answer."""
    have = field.get("value")
    if field.get("kind") != "combobox" or [o for o in field.get("options") or [] if o] or not isinstance(have, str) or not have.strip():
        return None
    return {**field, "options": [have.strip()]}


def _address(field: dict, profile: dict, text: str) -> str | None:
    key = next((k for k, pat in _ADDRESS_LABEL if pat.fullmatch(text)), None)
    if not key:
        return None
    a = (profile.get("contact") or {}).get("address") or {}
    kind, options = field.get("kind"), list(field.get("options") or [])
    get = lambda k: str(a.get(k) or "").strip()  # noqa: E731
    city, (state, code) = get("city"), _state_names(get("state"))
    if key == "location":
        if not city or not state:
            return None
        value = f"{city}, {state}"
        if options and kind in _CHOICE:
            wanted = {norm(f"{city} {s}{tail}") for s in (state, code) if s
                      for tail in ("", " united states", " usa", " us")}
            return _one(options, lambda n: n in wanted)
        return value if kind in _TEXT or kind == "combobox" else None
    if key == "line2":
        return get("line2") if kind in _TEXT else None
    if text == "address" and kind != "text":
        return None   # a big box or a list for "Address" wants the whole of it
    value = state if key == "state" else get(key)
    if not value:
        return None
    if kind in _CHOICE:
        wanted = {norm(value)}
        if key == "state" and code:
            wanted |= {code.lower(), norm(f"{code} {state}"), norm(f"{state} {code}")}
        return _one(options, lambda n: n in wanted)
    return value if kind in _TEXT or (key == "zip" and kind == "number" and not value.startswith("0")) else None


# one box for the whole address; no mailing, permanent, home, work, employer, school or e-mail wording
_WHOLE_ADDRESS = re.compile(r"(?:what is )?(?:your )?(?:current )?(?:(?:(?:full|complete) )?(?:physical|residential) "
                            r"address|(?:full|complete) address)")
# parts of an address that neither _ADDRESS_LABEL nor `category` knows by these words alone
_OTHER_PART = re.compile(r"province|town|suite|unit(?: number)?|(?:house|building)(?: number)?")


def whole_address(field: dict, profile: dict, others: list[dict]) -> str | None:
    """"Physical Address" in one line. `others` is every other field on the page: a box of its own for a part changes
    what this one wants, so `answer`, which sees one field, never decides it. None when that can't be told."""
    wanted = _WHOLE_ADDRESS.fullmatch(_core(field.get("label")))
    if field.get("kind") != "text" or not wanted:
        return None
    parts = set()
    for other in others:
        text = _core(other.get("label"))
        key = "location" if text == "location" else next((k for k, pat in _ADDRESS_LABEL if pat.fullmatch(text)), None)
        if key:
            parts.add(key)
        elif _OTHER_PART.fullmatch(text) or category(other.get("label")) == "address":
            return None   # nobody can say what that box wants
    a = (profile.get("contact") or {}).get("address") or {}
    street, line2, city, state, zip_code = (str(a.get(k) or "").strip() for k in ("street", "line2", "city", "state", "zip"))
    if not (street and city and state and zip_code):
        return None
    if not parts:
        value = ", ".join(x for x in (street, line2, city, f"{_state_names(state)[0]} {zip_code}") if x)
    elif {"city", "state", "zip"} <= parts and "street" not in parts and not re.search(r"full|complete", wanted[0]) \
            and (not line2 or "line2" in parts):
        value = street
    else:
        return None
    limit = field.get("maxlength")
    return None if limit and len(value) > int(limit) > 0 else value   # a cut-off address is a wrong one


_ANY_WAY_THERE = set("""are have were did you ever previously currently presently now or been in within during the last past few one two three five ten year years month months time at any before this
through via by a an third party staffing employment recruiting temp temporary agency agencies firm company contractor contracting contract consultant consulting vendor supplier intern internship co op
employee worker staff temporarily directly indirectly either as on assignment capacity role basis full part work working worked employed""".split())


def _worked_here(field: dict, profile: dict, text: str, company: str) -> str | bool | None:
    names = "us|this company|our company|this organization" + (f"|{re.escape(norm(company))}" if norm(company) else "")
    how = r"(?:(?:previously|ever) )*"
    past = r"(?: (?:before|previously|in the past))?"
    pattern = (rf"(?:have you {how}(?:(?:worked (?:at|for)|been employed (?:at|by|with|for)) (?:{names})|"
               rf"(?:worked|been employed) here)|were you (?:previously )?employed (?:at|by) (?:{names}))"
               rf"{_OR_ITS_GROUP}{past}")
    said = norm((profile.get("defaults") or {}).get("previously_worked_here"))
    if not re.fullmatch(pattern, text):
        there = re.search(rf"\b(?:work(?:ed|ing)?|employed|interned|contracted|consulted|assigned|placed) (?:(?:at|for|by|to|with(?<=employed with)) (?:{names})|here)\b", text)
        rest = set((text[:there.start()] + text[there.end():]).split()) if there else {"?"}
        if said != "no" or not re.match(r"(?:are|have|were|did) you\b", text) or rest - _ANY_WAY_THERE - {w for w in rest if w.isdigit()}:
            return None   # never having worked there covers now, lately, as a contractor and through an agency; a yes would have to say which
        return _boolean(False, field, text)
    return _boolean({"yes": True, "no": False}.get(said), field, text)


def answer(field: dict, profile: dict, company: str = "") -> str | bool | list[str] | None:
    """The value for this field when its wording is unmistakable, else None. A choice is one of the field's options;
    a "checkbox" group gets a list of them, as approvals stores it. "" is an answer (no second address line)."""
    value = _decide(field, profile, company)
    return [value] if field.get("kind") == "checkbox" and isinstance(value, str) else value


def _decide(field: dict, profile: dict, company: str) -> str | bool | None:
    label = field.get("label") or ""
    text = _core(label)
    if not text or field.get("kind") == "file":
        return None
    found = category(label)
    if found == "authorization":
        return _work_answer(field, profile, text)
    if found == "history":
        return _worked_here(field, profile, text, company)
    if found == "identity":
        return _eeo_answer(field, profile, text)
    if found == "address" or (found is None and any(p.fullmatch(text) for _, p in _ADDRESS_LABEL)):
        return _address(field, profile, text)
    return None


def suggestion(label_or_field, answers: list) -> str:
    """The applicant's own setup answer for a question code won't decide: shown to them, never filled.
    "" when nothing matches or two matching entries disagree."""
    label = label_or_field.get("label", "") if isinstance(label_or_field, dict) else str(label_or_field or "")
    found = set()
    for pattern, value in answers or []:
        try:
            hit = re.search(str(pattern), label, re.IGNORECASE)
        except re.error:
            return ""   # it might have been the one that disagrees
        if hit:
            found.add(str(value if value is not None else "").strip())
    one = found.pop() if len(found) == 1 else ""
    return "" if "FILL_IN" in one else one
