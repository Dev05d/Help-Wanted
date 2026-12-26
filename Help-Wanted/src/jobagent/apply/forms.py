"""Form snapshots (extract.js), dropdown option discovery, and filling single fields."""
from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .. import config, degrees, reasons, sites

log = logging.getLogger("jobagent")

JS = Path(__file__).with_name("extract.js").read_text(encoding="utf-8")

TEXT_KINDS = {"text", "email", "tel", "url", "number", "date", "month", "textarea"}
CHOICE_KINDS = {"select", "radio", "buttons", "combobox", "checkbox"}
_NO_OPTIONS = re.compile(r"(?i)^(no options|no results|no matches|no items|loading|searching|type to search|start typing)")

# Headings of the repeated work / education sections (entries repeat them with a number: "Work History (Optional) 1").
# RBC "Your Experience", Marvell "Professional Experience", Jabil "Work or Other Experience", Salesforce
# "Work History (Optional)" / "Education (Required)". Shared by the Workday entry counter and both review-page checks;
# extract.js names the entries with its own copy (ENTRY), keep the two in step.
_SECTION_TAG = r"(?:\s*\((?:optional|required)\))?"
WORK_SECTION = (r"(?:(?:your |professional )?(?:work (?:or other )?)?experience|(?:your )?(?:employment|work) history)"
                + _SECTION_TAG)
EDU_SECTION = r"(?:your )?education" + _SECTION_TAG

# Marks the currently open dropdown's options with data-ja-opt=<index> and returns their texts.
# Selected "pills" of other Workday widgets also use promptOption, so anything inside a selected-items list is skipped.
_OPTIONS_JS = """() => {
  const sel = '[role="option"], [id*="-option-"], [data-automation-id="promptOption"]';
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
                       return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none'; };
  document.querySelectorAll('[data-ja-opt]').forEach((e) => e.removeAttribute('data-ja-opt'));
  const picked = [];
  for (const e of document.querySelectorAll(sel)) {
    if (!vis(e) || e.closest('[data-automation-id="selectedItemList"]')) continue;
    if (picked.some((p) => p.contains(e) || e.contains(p))) continue;
    const t = (e.innerText || '').replace(/\\s+/g, ' ').trim();
    if (!t) continue;
    e.setAttribute('data-ja-opt', String(picked.length));
    picked.push(e);
  }
  return picked.map((e) => (e.innerText || '').replace(/\\s+/g, ' ').trim());
}"""


# Scroll the open dropdown's list one screen further (Workday renders only the options in view). True if it moved.
_TOP_OF_LIST_JS = """() => { const o = document.querySelector('[data-ja-opt]');
  for (let a = o && o.parentElement; a; a = a.parentElement)
    if (/(auto|scroll)/.test(getComputedStyle(a).overflowY) && a.scrollHeight > a.clientHeight + 2) { a.scrollTop = 0; return; } }"""
_SCROLL_OPTIONS_JS = """(toEnd) => { const o = document.querySelector('[data-ja-opt]'); if (!o) return false;
  for (let a = o.parentElement; a; a = a.parentElement) {
    const s = getComputedStyle(a);
    if (/(auto|scroll)/.test(s.overflowY) && a.scrollHeight > a.clientHeight + 2) {
      const before = a.scrollTop; a.scrollTop = toEnd ? a.scrollHeight : before + Math.max(40, a.clientHeight - 30); return a.scrollTop > before; } }
  return false; }"""


@dataclass
class Snapshot:
    fields: list[dict]
    buttons: list[dict]
    errors: list[str]
    captcha: bool
    url: str
    title: str
    text: str
    frames: list[str]           # visible iframes ("host WxH"), for diagnosing stuck submits
    code_prompts: int = 0       # how often the visible page says "security code" or "verification code"


def snapshot(page: Page, root: str | None = None) -> Snapshot:
    for attempt in range(4):
        try:
            snap = Snapshot(**page.evaluate(JS, root))
        except PlaywrightError as e:
            # the page navigated mid-read (e.g. the confirmation page loading right after Submit): read it again
            if attempt == 3 or not re.search(r"(?i)execution context was destroyed|navigat|frame was detached", str(e)):
                raise
            page.wait_for_timeout(1500)
            continue
        seen: dict[tuple, int] = {}
        for f in snap.fields:  # position among same-label fields on this page
            k = (f["kind"], f.get("label") or "")
            f["nth"], seen[k] = seen.get(k, 0), seen.get(k, 0) + 1
        return snap
    raise AssertionError("unreachable")


def norm(s) -> str:
    return re.sub(r"[^a-z0-9+]+", " ", str(s).lower()).strip()


_DEGREE_WORDS = {"bachelor", "bachelors", "master", "masters", "doctor", "doctorate", "phd", "associate", "associates", "mba"}
_NEGATION = {"not", "no", "never", "non"}
_DEGREE_LEVEL = {"bachelors": "bachelor", "masters": "master", "doctorate": "doctor", "phd": "doctor", "associates": "associate"}


def _conflicts(a: str, b: str) -> bool:
    """Near-identical strings that still mean different things: another degree level, or one of them negated."""
    wa, wb = set(a.split()), set(b.split())
    # "bachelor s degree" and "bachelors degree" are the same level: compare levels, not spellings
    la, lb = {_DEGREE_LEVEL.get(x, x) for x in wa & _DEGREE_WORDS}, {_DEGREE_LEVEL.get(x, x) for x in wb & _DEGREE_WORDS}
    if la and lb and not (la & lb):
        return True
    return bool(wa & _NEGATION) != bool(wb & _NEGATION)


_US_NAMES = ("united states", "united states of america", "usa", "us", "u s", "u s a")


def best_option(want, options: list[str], fuzzy: bool = True) -> str | None:
    """The option that clearly means `want`, else None: a wrong answer goes out in the applicant's name, so never the
    first, the shortest or a merely similar one. Exact, a synonym or state code, the one "Yes, ..." / "No, ..." without
    a condition, the one range holding a number, the only option containing the value (or contained in it) that adds no
    other meaning, then the degree rules."""
    w = _key(want)
    if not w or not options:
        return None
    pairs = [(o, _key(o)) for o in options]
    if set(w.split()) & _DEGREE_WORDS and not _other_field(w):
        # a degree: never one naming another field, even as a prefix match (J&J: "Master of Science" picked
        # "Master of Science in Medicine or Surgery")
        pairs = [(o, n) for o, n in pairs if not _other_field(n)]
    own = _own_degree(want) if set(w.split()) & _DEGREE_WORDS else None
    if own:  # nor one of another type: a B.S. is never "Bachelor of Engineering"
        pairs = [(o, n) for o, n in pairs if degrees.fit(o, own) != 0]
    exact = [o for o, n in pairs if n == w]
    if exact:
        return exact[0]
    if (code := _state_alias(str(want).strip())) and (hit := next((o for o, n in pairs if n == code), None)):
        return hit
    if w in _US_NAMES and len(us := [o for o, n in pairs if n in _US_NAMES]) == 1:
        return us[0]
    if w in ("yes", "no"):  # a bare yes/no: only the single option that starts with it and adds no condition
        starts = [(o, n) for o, n in pairs if n.split()[:1] == [w]]
        if len(starts) == 1 and not _adds_condition(set(starts[0][1].split()[1:]), _BARE_CONDITIONS):
            return starts[0][0]
        return None
    words = set(w.split())
    first = w.split()[0]
    if first in ("yes", "no") and not words & _YES_NO_CONDITIONS and not (first == "yes" and words & _NEGATION):
        if (hit := next((o for o, n in pairs if n == first), None)):
            return hit  # "No, I do not require sponsorship" on a plain Yes / No list
    if re.fullmatch(r"\$?\d+(\.\d+)?", str(want).strip()):
        inside = [(o, hit) for o in options if (hit := _in_range(float(str(want).strip().lstrip("$")), o)) is not None]
        if inside:
            hits = [o for o, hit in inside if hit]
            return hits[0] if len(hits) == 1 else None
    if (place := _city_state(str(want))):  # decided on the parts alone: the same city, then the same state
        hits = [o for o, _ in pairs if _is_place(o, *place)]
        return hits[0] if len(set(hits)) == 1 else None   # listed twice in the same words is one place, not two
    # no containment: an option that adds a word (a campus, a state, "Online") or drops one names something else.
    # The only harmless additions: brackets _key drops, a country after a place, "personal" / "phone" on a phone type.
    after = [o for o, _ in pairs if "," in o and norm(o.rsplit(",", 1)[1]) in _COUNTRIES
             and _key(o.rsplit(",", 1)[0]) == w]
    if after:
        return after[0] if len(set(after)) == 1 else None   # Greenhouse lists a city and its town alike
    if not fuzzy:
        return None
    for group in _SYNONYMS:  # same thing, different word ("Mobile" when the list says "Cell": Regeneron)
        if w in group:
            if (hit := next((o for o, n in pairs if n in group), None)):
                return hit
            inside = [o for o, n in pairs if any(g in group and n in (f"personal {g}", f"{g} phone") for g in group)]
            if len(inside) == 1:  # "Personal Cell" (Nelnet)
                return inside[0]
    level = next((lvl for lvl, names in _LEVELS.items() if words & names), None)
    if level and "high school" not in w:
        # "Bachelor's degree" when the list only has abbreviations (Wawa: A.A. / B.A. / B.S. / M.S. / PhD)
        # "B.E/B.Tech", and the abbreviation in brackets: "Bachelor of Science (B.S.)" (Regeneron)
        parts = {o: {norm(x).replace(" ", "") for x in re.split(r"[/,()]", o)} for o, _ in pairs}
        for abbr in degrees.abbreviations(own or "", level):
            if (hit := next((o for o, n in pairs if abbr in parts[o] and not _other_field(n)), None)):
                return hit
        # a general option of that level: "University/Bachelors Degree or Equivalent" (J&J)
        same = [o for o, n in pairs if set(n.split()) & _LEVELS[level] and set(n.split()) <= _GENERAL_DEGREE
                and not _crosses_degree(w, n)]
        if same:
            return min(same, key=lambda o: (not re.search(r"\b(degree|science|engineering)\b", norm(o)), len(o)))
    elif degrees.level_of(want) and degrees.types_of(want):  # "B.S. in Computer Science" when the list says "Bachelor of Science"
        mine = [o for o in options if degrees.fit(o, want) >= 1]
        return next((o for word in degrees.words(want) if (o := best_option(word, mine, fuzzy=False))), None)
    return None


# brackets that only restate the option, so "Asian (Not Hispanic or Latino)" is "Asian"
_GLOSS = re.compile(r"(?i)\((not hispanic or latino|school not listed|not listed|not found)\)")
_DIAL_CODE = re.compile(r"\s*\(?\+\d[\d ]{0,5}\)?\s*$")  # "United States +1"


# words a general degree option may hold besides its level; anything else names a field or a state of completion
_GENERAL_DEGREE = {"bachelor", "bachelors", "master", "masters", "phd", "doctorate", "doctoral", "doctor", "undergraduate",
                   "graduate", "degree", "level", "s", "of", "or", "and", "equivalent", "university", "science",
                   "sciences", "arts", "engineering", "technology", "business", "administration", "philosophy"}


def _drop_abbreviation(text: str) -> str:
    """"University of Michigan (UM)" is "University of Michigan": a bracket holding the initials of the name itself."""
    m = re.match(r"^(.*?)\s*\(([A-Za-z][A-Za-z.& ]{1,9})\)\s*$", text)
    if not m:
        return text
    words = [x.lower() for x in re.findall(r"[A-Za-z0-9]+", m.group(1))]
    short = re.sub(r"[^a-z]", "", m.group(2).lower())
    initials = {"".join(x[0] for x in words), "".join(x[0] for x in words if x not in ("of", "the", "and", "at", "for"))}
    return m.group(1) if short in initials else text


def _key(s) -> str:
    """norm() for comparing options: no dial code, restating brackets or leading "The"; "don't" reads as "do not"."""
    t = _GLOSS.sub(" ", _DIAL_CODE.sub("", str(s).strip()) or str(s))
    t = re.sub(r"(?i)^the\s+", "", re.sub(r"(?i)n['’]t\b", " not", _drop_abbreviation(t.strip())).strip())
    return norm(t)


_CONDITIONS = {"but", "only", "with", "without", "except", "future", "however", "if", "unless", "minor", "outlying",
               "less", "more", "than", "under", "over", "least", "most", "progress", "pursuing"}
_BARE_CONDITIONS = _CONDITIONS | {"not", "no", "never", "non"}
_YES_NO_CONDITIONS = {"but", "only", "with", "without", "except", "however", "if", "unless"}
# words that must be on both sides or neither
_MUST_AGREE = {"male", "female", "man", "woman", "transgender", "trans", "cisgender", "protected", "disabled",
               "unauthorized", "ineligible"}


def _adds_condition(extra: set[str], conditions: set[str]) -> bool:
    return bool(extra & conditions) or any(x.startswith("sponsor") for x in extra)


def _crosses_degree(a: str, b: str) -> bool:
    return _conflicts(a, b) or bool((set(a.split()) ^ set(b.split())) & _MUST_AGREE)


def _in_range(x: float, option: str) -> bool | None:
    """Whether a number lies in the range an option names ("2-4 years", "5+"); None if it names no range."""
    t = re.sub(r"[$,]", "", option.lower())
    num = r"(\d+(?:\.\d+)?)"
    if (m := re.search(rf"{num}\s*(?:-|–|—|to)\s*{num}", t)):
        return float(m.group(1)) <= x <= float(m.group(2))
    if (m := re.search(rf"{num}\s*(?:\+|or more)", t)):
        return x >= float(m.group(1))
    if (m := re.search(rf"(?:less than|under|fewer than)\s*{num}", t)):
        return x < float(m.group(1))
    if (m := re.search(rf"(?:more than|over|greater than)\s*{num}", t)):
        return x > float(m.group(1))
    return None


_US_STATES = dict(x.split(":") for x in (
    "al:alabama ak:alaska az:arizona ar:arkansas ca:california co:colorado ct:connecticut de:delaware fl:florida "
    "ga:georgia hi:hawaii id:idaho il:illinois in:indiana ia:iowa ks:kansas ky:kentucky la:louisiana me:maine "
    "md:maryland ma:massachusetts mi:michigan mn:minnesota ms:mississippi mo:missouri mt:montana ne:nebraska "
    "nv:nevada nh:new_hampshire nj:new_jersey nm:new_mexico ny:new_york nc:north_carolina nd:north_dakota oh:ohio "
    "ok:oklahoma or:oregon pa:pennsylvania ri:rhode_island sc:south_carolina sd:south_dakota tn:tennessee tx:texas "
    "ut:utah vt:vermont va:virginia wa:washington wv:west_virginia wi:wisconsin wy:wyoming "
    "dc:district_of_columbia").replace("_", "~").split())


_US = {"united states", "united states of america", "usa", "u s a", "us", "u s"}
_COUNTRIES = _US | {"canada", "china", "india", "mexico", "germany", "united kingdom", "uk"}


def _state_code(text: str) -> str | None:
    """A U.S. state given as its full name or two-letter code, as the code."""
    t = norm(text.replace(".", ""))
    return t if t in _US_STATES else next((c for c, name in _US_STATES.items() if name.replace("~", " ") == t), None)


def _city_state(want: str) -> tuple[str, str] | None:
    """(city, state code) of a "City, State" or "City, State, United States" value."""
    parts = [p.strip() for p in want.split(",")]
    if len(parts) == 3 and norm(parts[2]) in _US:
        parts = parts[:2]
    code = _state_code(parts[1]) if len(parts) == 2 else None
    return (norm(parts[0]), code) if code and parts[0] else None


def _is_place(option: str, city: str, state: str) -> bool:
    """The option is that city in that state; after them only the country or a county may follow."""
    parts = [p.strip() for p in option.split(",")]
    return len(parts) >= 2 and norm(parts[0]) == city and _state_code(parts[1]) == state \
        and all(norm(p) in _US or norm(p).endswith(" county") for p in parts[2:])


def school_names(value: str) -> list[str]:
    """The value and, when it is one of the applicant's own schools, that school's name and aliases from profile.yaml."""
    for e in config.profile().get("education") or []:
        names = [str(n) for n in (e.get("school"), *(e.get("aliases") or [])) if n]
        if _key(value) in {_key(n) for n in names}:
            return list(dict.fromkeys([value, *names]))
    return [value]


def school_match(value: str, options: list[str]) -> str | None:
    """The one option that is this school under its name or an alias; never another campus or a longer name."""
    hits = {o for n in school_names(value) if (o := best_option(n, options, fuzzy=False))}
    return hits.pop() if len(hits) == 1 else None


def _state_alias(want: str) -> str | None:
    """A U.S. state's code for its name and, for a code written in capitals, its name."""
    names = {name.replace("~", " "): code for code, name in _US_STATES.items()}
    if want.lower() in names:
        return names[want.lower()]
    if re.fullmatch(r"[A-Z]{2}", want) and want.lower() in _US_STATES:
        return _US_STATES[want.lower()].replace("~", " ")
    return None


def _own_degree(want: str) -> str | None:
    """The degree a value stands for: itself when it names a type ("Bachelor of Science"), else the applicant's degree of
    that level in profile.yaml ("Bachelor's degree" → "B.S. in Computer Science")."""
    level = degrees.level_of(want)
    if not level or degrees.types_of(want):
        return want if level else None
    return next((str(e["degree"]) for e in config.profile().get("education") or [] if config.degree_level(e) == level
                 and degrees.level_of(e.get("degree")) == level), want)


_STRONG_OTHER = re.compile(r"\b(medicine|surgery|health|laws?|nursing|music|education|pharmacy|divinity)\b")
_WEAK_OTHER = re.compile(r"\b(arts?|business|administration|management)\b")


def _other_field(n: str) -> bool:
    """A degree naming another field than CS / AI engineering: "Master of Science in Medicine or Surgery", "Master of
    Business Administration"; "Arts or Science" is a general one."""
    return bool(_STRONG_OTHER.search(n) or (_WEAK_OTHER.search(n) and "science" not in n.split()))


_LEVELS = {"bachelor": {"bachelor", "bachelors", "undergraduate"}, "master": {"master", "masters", "graduate"},
           "phd": {"phd", "doctorate", "doctoral", "doctor"}}


_SYNONYMS = [{"mobile", "cell", "cellular", "cell phone", "mobile phone", "cellphone"},
             # RBC lists "USA": "United States" matched nothing and the box ended up on "Other"
             {"united states", "united states of america", "usa", "u s a", "us", "u s", "america"}]


def _loc(page: Page, jid: str):
    return page.locator(f'[data-ja-id="{jid}"]').first


def visible_option_texts(page: Page) -> list[str]:
    """Texts of the open dropdown's options; also tags them so click_option(i) can target one."""
    try:
        return page.evaluate(_OPTIONS_JS)
    except PlaywrightError:
        return []


def click_option(page: Page, index: int) -> None:
    page.locator(f'[data-ja-opt="{index}"]').first.click(timeout=5000)


# pre-filled dropdowns whose options are read again: resume parsing / drafts often hold a wrong pick (RBC's visa: F-1 OPT)
_RELOAD = re.compile(r"(?i)\bdegree\b|(visa|immigration) (status|type)")


_BROWSE = re.compile(r"(?i)^(all|partial list( \([^)]*\))?|search results?( \(\d+\))?)$")


_LONG = 60   # choices; in a longer list the classifier may say what to search for as well
_MAKES_NEW = re.compile(r"(?i)^(?:create|add|use)\b.*[\"\u201c\u201d]")   # 'Create "Springfield"' isn't a choice of the list
_NOTHING = re.compile(r"(?i)^no (?:options|results|matches|items)")


def _offered(page: Page) -> list[str]:
    return [t for t in visible_option_texts(page) if not _NO_OPTIONS.match(t) and not _MAKES_NEW.match(t) and not re.fullmatch(r"(?i)[-– ]*(?:please )?(?:select|choose)(?: one| an option)?[-–. ]*", t)]


def _wordings(value: str, label: str) -> list[str]:
    """What to type, one after the other: the answer itself, then other ways to write it."""
    if norm(value) in ("yes", "no"):
        return [value]
    terms = _search_terms(value, bool(_SCHOOL_LABEL.search(label)))
    if (state := _state_alias(value)):
        terms.append(state)
    if norm(value) in _US_NAMES:
        terms += ["United States", "USA", "US"]
    if "," in value:
        terms.append(value.split(",")[0])   # "Springfield, Illinois"
    return list(dict.fromkeys(t for t in terms if t.strip()))


def _look_up(page: Page, f: dict, loc, value: str, wanted: Callable[[dict], str | None], deep: bool = False) -> list[str] | None:
    """Setup's answer typed into the open list: the choices it finds, when they settle the question. Picks nothing and leaves no text
    behind. None: not settled this way, the whole list has to be read."""
    if not f.get("editable"):
        page.keyboard.type(value.split()[0][:12], delay=60)   # jumps there; a space would pick what is highlighted
        page.wait_for_timeout(500)
        texts = _offered(page)
        if page.evaluate("(id) => { const a = document.activeElement; return !!a && a.dataset.jaId !== id && a.tagName === 'INPUT' && !!a.value; }", f["id"]):
            page.keyboard.press("Control+A")   # the list has a search box of its own: leave nothing in it
            page.keyboard.press("Backspace")
        same = [t for t in texts if norm(t) == norm(value)]   # only a part of the list shows: nothing but the same words counts
        return texts if len(same) == 1 and wanted({**f, "options": texts, "typed": value, "deep": deep}) == same[0] else None
    before, first = loc.input_value(), _offered(page)
    school = bool(_SCHOOL_LABEL.search(f.get("label") or ""))
    try:
        for term in _wordings(value, f.get("label") or ""):
            loc.fill("")
            loc.press_sequentially(term[:60], delay=20)
            last, empty = None, 0
            for _ in range(14):
                page.wait_for_timeout(200)
                texts = _offered(page)
                if texts and texts == last:   # the search has settled
                    break
                empty = empty + 1 if any(_NOTHING.match(t) for t in visible_option_texts(page)) else 0
                if empty >= (8 if school else 3):   # a school may be searched for on the server
                    break
                last = texts
            same = any(norm(t) == norm(value) for t in texts)
            if texts and (same or texts != first) and wanted({**f, "options": texts, "typed": value, "deep": deep}) in texts:   # unchanged: it doesn't search
                return texts
        return None
    finally:
        _restore(loc, before)


def load_dropdown_options(page: Page, fields: list[dict], wanted: Callable[[dict], str | None] | None = None, limit: int = 5000) -> None:
    """The choices of each empty custom dropdown. With `wanted` (setup's answer to a field, answers.to_type) that answer is typed first,
    then its other wordings; only when no choice found this way settles the question is the list read to its end.
    Type-ahead ones (no list until typing) stay empty when nothing is found."""
    for f in fields:
        prefilled_degree = bool(f.get("value")) and _RELOAD.search(f.get("label") or "")
        if f["kind"] != "combobox" or f.get("options"):
            continue
        if f.get("value") and not prefilled_degree:  # pre-filled degree dropdowns are re-read: resume parsing often picks the wrong level
            # a draft from an earlier run: its answer can only be checked against the choices. A box that is typed into or searched is left alone
            if wanted is None or not f.get("required") or f.get("editable") or f.get("prompt") or norm(wanted({**f, "options": []}) or "") == norm(f["value"]):
                continue
        loc = _loc(page, f["id"])
        try:
            loc.scroll_into_view_if_needed(timeout=3000)
            value = wanted({**f, "options": []}) if wanted and f.get("editable") and not f.get("prompt") and not f.get("value") else None
            loc.click(timeout=3000)
            for _ in range(4 if value else 0):
                page.wait_for_timeout(200)
                if visible_option_texts(page):
                    break
            if value and not _offered(page):
                continue   # it only lists what is typed: searched for when it is filled in, and what it suggests now isn't the whole list
            if not value:
                page.wait_for_timeout(700)
            found = _look_up(page, f, loc, value, wanted) if value else None
            if value and found is None:
                if not visible_option_texts(page):   # looking closed it
                    loc.click(timeout=3000)
                page.wait_for_timeout(700)
                page.evaluate(_TOP_OF_LIST_JS)
                page.wait_for_timeout(200)
            texts = _offered(page)
            stale, deeper = 0, wanted if not value and not f.get("value") else None   # looking could clear a pre-filled box
            for _ in range(40):  # long lists render a screenful at a time (Wawa's degrees: B.S. was out of view)
                if found is not None:
                    break
                if deeper and len(texts) > _LONG:
                    value, deeper = deeper({**f, "options": [], "deep": True}), None
                    if value and f.get("prompt"):
                        found = []   # Workday picks a single hit by itself: searched for when it is filled in
                        break
                    if value and (found := _look_up(page, f, loc, value, wanted, True)) is not None:
                        break
                    if value:   # from the top again: the search moved the list
                        if not visible_option_texts(page):
                            loc.click(timeout=3000)
                            page.wait_for_timeout(700)
                        page.evaluate(_TOP_OF_LIST_JS)
                        page.wait_for_timeout(300)
                        texts, stale = _offered(page), 0
                if stale > 2 or not page.evaluate(_SCROLL_OPTIONS_JS, stale == 2):   # everything was there already: once to the end, in case that loads more
                    break
                page.wait_for_timeout(250)
                have = set(texts)
                fresh = [t for t in _offered(page) if t not in have]
                texts, stale = texts + fresh, 0 if fresh else stale + 1
            if found is not None:
                f["options"], f["option_count"] = found, len(found)
                log.info("   Found by typing: %s", (f.get("label") or "")[:80])
                continue
            if _RELOAD.search(f.get("label") or "") and len(texts) >= 6:
                # lists that don't scroll as a container: walk them by keyboard, to the end (J&J / Regeneron list
                # hundreds of international degrees before the bachelor's ones; it stops once nothing new shows)
                texts += _arrow_scan(page, texts, batches=150)
            if f.get("prompt") and texts and all(_BROWSE.match(t) for t in texts):
                texts = []   # headings to browse by, not answers: the value is searched for instead
            f["options"], f["option_count"] = texts[:limit], len(texts)
        except PlaywrightError:
            pass
        finally:
            page.keyboard.press("Escape")
            page.wait_for_timeout(200)


def _arrow_scan(page: Page, seen: list[str], want: str | None = None, batches: int = 30) -> list[str]:
    """Press ArrowDown through an open list so it renders the options further down. Returns the new option texts;
    with `want`, stops at the first batch that shows a matching option (still highlighted, not picked)."""
    new, stale = [], 0
    for _ in range(batches):
        for _ in range(5):
            page.keyboard.press("ArrowDown")
        page.wait_for_timeout(150)
        texts = [t for t in visible_option_texts(page) if not _NO_OPTIONS.match(t)]
        fresh = [t for t in texts if t not in seen and t not in new]
        new += fresh
        if want is not None and best_option(want, texts):
            break
        stale = 0 if fresh else stale + 1
        if stale >= 2:
            break
    return new


def _set_input_checked(page: Page, jid: str, want: bool = True) -> None:
    el = _loc(page, jid)
    if el.is_checked() == want:
        return
    eid = el.get_attribute("id")
    if eid:
        lab = page.locator(f'label[for="{eid}"]').first
        if lab.count() and lab.is_visible():
            lab.click(timeout=5000)
            if el.is_checked() == want:
                return
    try:
        el.set_checked(want, force=True, timeout=5000)
    except PlaywrightError:
        el.evaluate("e => e.click()")


def _search_terms(value: str, school: bool = False) -> list[str]:
    """Type-ahead searches are often prefix matches: try the value, then without a leading article, then shorter. A school
    is also searched by its other names in profile.yaml."""
    terms = [value, re.sub(r"(?i)^(the|a|an)\s+", "", value)]
    words = terms[-1].split()
    if len(words) > 3:
        terms.append(" ".join(words[:3]))
    terms += school_names(value) if school else []
    return list(dict.fromkeys(t for t in terms if t))


# What a school list calls "my school isn't here": usually "Other"; Eversource asks for "Not Found"
UNLISTED_SCHOOL = ["Other", "Not Found", "Not Listed", "School Not Listed", "Other - Not Listed"]


# Majors many discipline lists leave out, and the broader fields they sit in (Greenhouse's Discipline list has no
# "Artificial Intelligence": Scout Motors' box stayed blank, 2026-11-10). Earlier picks of the closest field were accepted.
_MAJOR_LABEL = re.compile(r"(?i)field of study|\bmajor\b|discipline|area of study")
_BROADER_MAJOR = [
    (re.compile(r"(?i)artificial intelligence|machine learning|\bai\b"),
     ["Computer Science", "Computer Engineering", "Computer and Information Science", "Engineering"]),
    (re.compile(r"(?i)data science|analytics"), ["Data Science", "Statistics", "Computer Science", "Mathematics"]),
    # some Workday lists have only the wider name; "Computer Science and ..." is another major
    (re.compile(r"(?i)^(?:.* in )?computer science$"), ["Computer and Information Science", "Computer and Information Sciences"]),
]


def broader_majors(value: str) -> list[str]:
    return next((alts for pat, alts in _BROADER_MAJOR if pat.search(value or "")), [])


def _fill_combobox(page: Page, f: dict, value: str) -> str | None:
    """Pick an option in a custom dropdown / type-ahead. A major that was searched for and isn't there may become the broader
    field it belongs to. A school is only ever the applicant's own, never "Other" (owner, 2026-12-23): not found, the job stops."""
    label = f.get("label") or ""
    school = bool(_SCHOOL_LABEL.search(label))
    seen: list[str] = []
    err = _fill_combobox_once(page, f, value, school, seen)
    if err and school and not seen:   # nothing was offered at all: a slow or failed search, not a missing school
        page.wait_for_timeout(2000)
        err = _fill_combobox_once(page, f, value, school, seen)
    if not err or not reasons.has(err, reasons.NO_OPTION) or _resembles(value, seen, label):
        return err  # something like it is listed (two campuses): "not listed" would be false
    if not school and _MAJOR_LABEL.search(label):
        for broader in broader_majors(value):
            page.keyboard.press("Escape")
            if _fill_combobox_once(page, f, broader, False, []) is None:
                log.info("   \"%s\": the list has no \"%s\", picked \"%s\"", label[:50], value[:40], broader)
                return None
    return err


_SCHOOL_LABEL = re.compile(r"(?i)school|university|institution|college")


def _resembles(value: str, seen: list[str], label: str = "") -> bool:
    """A listed option holds every word of the value, or is part of it: the value may well be in the list. The known
    broader field of a major is no such look-alike."""
    if _MAJOR_LABEL.search(label):
        wider = {norm(m) for m in broader_majors(value)}
        seen = [t for t in seen if norm(t) not in wider]
    return any((words := set(_key(name).split())) <= (theirs := set(_key(t).split()))
               or (len(theirs) >= 2 and theirs <= words) for name in school_names(value) for t in seen)


# What a dropdown shows as picked: the visible value chips of its control, else its own value / text.
_SHOWN_JS = """(e) => {
  const vis = (x) => { const r = x.getBoundingClientRect(); return r.width > 0 && r.height > 0
                       && getComputedStyle(x).visibility !== 'hidden'; };
  const control = e.closest('[class*="control"], [class*="Control"]');
  const chips = control ? [...control.querySelectorAll('[class*="singleValue"], [class*="single-value"], '
    + '[class*="multiValue"], [class*="multi-value"]')].filter(vis).map((x) => x.innerText) : [];
  return chips.length ? chips : [e.tagName === 'INPUT' ? e.value : e.innerText];
}"""


def _shows(shown: str, option: str) -> bool:
    """The page shows the chosen option (a phone country list may show just its dial code)."""
    s = norm(shown)
    return bool(s) and (s == norm(option) or (s.startswith("+") and norm(option).endswith(" " + s)))


def _poll(page: Page, check: Callable[[], bool], tries: int = 6) -> bool:
    """True as soon as the check passes; gives the page up to ~1.5 s to catch up."""
    for n in range(tries):
        if check():
            return True
        if n < tries - 1:
            page.wait_for_timeout(250)
    return False


def _fill_combobox_once(page: Page, f: dict, value: str, school: bool, seen: list[str]) -> str | None:
    loc = _loc(page, f["id"])
    texts: list[str] = []
    before = loc.input_value() if f.get("editable") else None
    match = school_match if school else best_option
    known = match(value, f.get("options") or [])  # from the whole list, when it was read
    for term in _search_terms(value, school) if f.get("editable") else [value]:
        loc.scroll_into_view_if_needed(timeout=5000)
        loc.click(timeout=5000)
        if f.get("editable"):
            loc.fill("")
            loc.press_sequentially(term[:60], delay=30)
        deadline, nudged, jumped, scrolls = time.time() + 7, False, False, 0
        while time.time() < deadline:
            page.wait_for_timeout(400)
            texts = [t for t in visible_option_texts(page) if not _NO_OPTIONS.match(t)]
            if not texts:
                if not nudged and time.time() > deadline - 5:
                    loc.press("ArrowDown")  # some menus only open on keyboard input
                    nudged = True
                continue
            seen.extend(t for t in texts if t not in seen)
            opt = match(value, texts) or _heard_here(f, value, texts)
            if known and opt != known:
                opt = known if known in texts else None  # a screenful alone can make a near miss look like the only one
            if opt is None and not f.get("editable") and not jumped:
                page.keyboard.type(value[:12], delay=60)  # long listboxes scroll to the typed prefix
                jumped, deadline = True, time.time() + 4
                continue
            if opt is None and not f.get("editable") and scrolls < 40 and page.evaluate(_SCROLL_OPTIONS_JS):
                scrolls, deadline = scrolls + 1, time.time() + 2  # not in view yet: scroll the list further
                continue
            if opt is None and not f.get("editable") and scrolls < 40:
                scrolls = 40  # once: walk the list by keyboard until the option is rendered
                _arrow_scan(page, texts, want=value, batches=150)
                deadline = time.time() + 2
                continue
            if opt is None:
                break
            click_option(page, texts.index(opt))
            page.wait_for_timeout(300)
            shown: list[str] = []

            def picked() -> bool:
                shown[:] = _loc(page, f["id"]).evaluate(_SHOWN_JS)
                return any(_shows(x, opt) for x in shown)

            if _poll(page, picked):
                return None
            page.keyboard.press("Escape")
            _restore(loc, before)
            return f"picked {opt!r}, but the page shows {', '.join(shown)[:80]!r}"
        page.keyboard.press("Escape")
    _restore(loc, before)  # never leave the search text behind as an answer
    shown = ", ".join(texts[:6]) or "none"
    if (dump := os.environ.get("JOBAGENT_DEBUG_DIR")):  # what the open list really looks like, for debugging
        try:
            loc.click(timeout=3000)
            page.wait_for_timeout(800)
            visible_option_texts(page)  # tags the open list's options with data-ja-opt
            html = page.evaluate("""() => { const o = document.querySelector('[data-ja-opt="0"]'); if (!o) return 'no option';
              const chain = []; for (let a = o; a && a !== document.body; a = a.parentElement) {
                const st = getComputedStyle(a);
                chain.push([a.tagName, a.getAttribute('role'), a.getAttribute('data-automation-id'), a.scrollHeight, a.clientHeight,
                            st.overflowY, a.children.length].join(':')); }
              const list = o.closest('[role="listbox"]') || o.parentElement;
              return JSON.stringify(chain) + ' ||| ' + list.outerHTML.slice(0, 30000); }""")
            Path(dump, f"dropdown-{re.sub(r'[^a-z0-9]+', '-', (f.get('label') or '').lower())[:40]}.html").write_text(html)
            page.keyboard.press("Escape")
        except PlaywrightError:
            pass
    return f"{reasons.NO_OPTION}: {value!r} is not in the dropdown (options seen: {shown})"


def close_list(page: Page) -> None:
    """Close whatever dropdown is open. In a two-level menu one Escape only goes back to the first list, and an open list
    covers the fields below it."""
    for _ in range(4):
        page.keyboard.press("Escape")
        if not visible_option_texts(page):
            return
        page.wait_for_timeout(250)


_HEARD_LABEL = re.compile(r"(?i)\bhow did you (first |initially )?(hear|learn|find)\b")


def _under_heading(label: str, value: str, texts: list[str]) -> str | None:
    """The second list of a "How did you hear" menu, once its heading was the applicant's answer: a choice that says the
    same, else the only one there is. Several others are not guessed between."""
    if not _HEARD_LABEL.search(label):
        return None
    from .meaning import _SITE_WORDS, _heard_option
    if (source := re.fullmatch(r"(.+) sources?", norm(value))):   # under "Initech Source": "Initech.com", "Initech Careers Site"
        own = [t for t in texts if re.fullmatch(rf"{re.escape(source[1])}(?: com| (?:(?:careers?|jobs?|company|corporate) )*(?:web ?)?(?:site|page|website))", norm(t))]
        if len(own) == 1:
            return own[0]
    if (pick := _heard_option(texts, value)):
        return pick
    # the only one there is, unless it names a place: "Facebook" as the one choice under "Job Board" would be untrue
    plain = _SITE_WORDS | {"other", "online", "internet", "external", "board", "boards", "source", "sources"} | set(norm(value).split())
    return texts[0] if len(texts) == 1 and set(norm(texts[0]).split()) <= plain else None


def _heard_here(f: dict, value: str, texts: list[str]) -> str | None:
    """The choice for "How did you hear about us?" when the list could only be read while filling: by the same rule as when it is read before."""
    if not _HEARD_LABEL.search(f.get("label") or "") or not f.get("company"):
        return None
    from .meaning import heard_pick
    return heard_pick(texts, value, f["company"])


def _kept_the_number(label: str, value: str, got: str) -> bool:
    """A pay box that keeps only digits: "$31 or more" shows as "31". Fine for hourly pay when that is the only number in the answer."""
    numbers = re.findall(r"\d+(?:\.\d+)?", value.replace(",", ""))
    return bool(re.search(r"(?i)\b(?:hourly|per hour|an hour)\b", label)) and len(numbers) == 1 and got.strip().lstrip("$") in (numbers[0], f"{numbers[0]}.00")


def kept_number(page: Page, f: dict, value) -> str | None:
    """What such a pay box holds after it was filled, so the checks before submitting compare with that; None for any other field."""
    if f.get("kind") != "text" or not isinstance(value, str) or norm(value) == norm(f.get("value") or ""):
        return None
    try:
        got = _loc(page, f["id"]).input_value(timeout=3000)
    except PlaywrightError:
        return None
    return got if norm(got) != norm(value) and _kept_the_number(f.get("label") or "", value, got) else None


def _restore(loc, before: str | None) -> None:
    """Put a text box back as it was."""
    if before is None:
        return
    try:
        if loc.input_value() != before:
            loc.fill(before, timeout=3000)
    except PlaywrightError:
        pass


def _pill_texts(page: Page, f: dict) -> list[str]:
    try:
        return _loc(page, f["id"]).evaluate(
            "e => Array.from((e.closest('[data-automation-id=\"multiSelectContainer\"]') || e.parentElement)"
            ".querySelectorAll('[data-automation-id=\"selectedItem\"]')).map((p) => p.innerText.trim())")
    except PlaywrightError:
        return []


def skill_match(want: str, options: list[str]) -> str | None:
    """Skills: the exact name, or the name plus a qualifier ("Python (Programming Language)"); never "Python IDLE"."""
    w = norm(want)
    exact = [o for o in options if norm(o) == w]
    if exact:
        return exact[0]
    qualified = [o for o in options if re.match(rf"(?i)^\s*{re.escape(want.strip())}\s*\(", o)]
    return min(qualified, key=len) if qualified else None


def _fill_prompt(page: Page, f: dict, value: str, strict: bool = False) -> str | None:
    """Workday prompt: pick the matching option (searching for it if need be), and confirm the selection shows it.
    A school is only ever the applicant's own, as in _fill_combobox."""
    label = f.get("label") or ""
    school = bool(_SCHOOL_LABEL.search(label))
    if not strict:
        _clear_wrong_pills(page, f, value)
    seen: list[str] = []
    err = _fill_prompt_once(page, f, value, strict, school, seen)
    if err and school and not seen:
        page.wait_for_timeout(2000)
        err = _fill_prompt_once(page, f, value, strict, school, seen)
    if not err or strict or _resembles(value, seen, label):
        return err
    if not school and _MAJOR_LABEL.search(label):
        # Visa's Workday "Field of Study" prompt has no "Artificial Intelligence" either (the dropdown case is above)
        for broader in broader_majors(value):
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
            if _fill_prompt_once(page, f, broader, False, False, []) is None:
                log.info("   \"%s\": the list has no \"%s\", picked \"%s\"", label[:50], value[:40], broader)
                return None
    return err


def _remove_new_pills(page: Page, f: dict, before: list[str]) -> None:
    """Take back what this fill added (Workday auto-picks a lone search hit, related or not)."""
    box = page.locator('[data-automation-id="multiSelectContainer"]').filter(has=_loc(page, f["id"])).first
    for _ in range(10):
        pills = box.locator('[data-automation-id="selectedItem"]')
        texts = [t.strip() for t in pills.all_inner_texts()]
        new = next((i for i, t in enumerate(texts) if t not in before), None)
        if new is None:
            return
        try:
            charm = pills.nth(new).locator('[data-automation-id="DELETE_charm"]').first
            if charm.count():
                charm.click(force=True, timeout=3000)
            else:
                pills.nth(new).focus(timeout=3000)
                page.keyboard.press("Delete")
            page.wait_for_timeout(600)
        except PlaywrightError:
            return


def _remove_pills_not_matching(page: Page, f: dict, wanted: list[str]) -> None:
    """Multi-pick prompts (skills): drop selected items that don't match any wanted value."""
    box = page.locator('[data-automation-id="multiSelectContainer"]').filter(has=_loc(page, f["id"])).first
    for _ in range(30):
        pills = box.locator('[data-automation-id="selectedItem"]')
        texts = [t.strip() for t in pills.all_inner_texts()]
        bad = next((i for i, t in enumerate(texts) if not any(skill_match(w, [t]) for w in wanted)), None)
        if bad is None:
            return
        try:
            pills.nth(bad).locator('[data-automation-id="DELETE_charm"]').first.click(force=True, timeout=3000)
            page.wait_for_timeout(600)
        except PlaywrightError:
            return


def _clear_wrong_pills(page: Page, f: dict, value: str) -> None:
    """A single-pick prompt already holding something else: remove it first, or the new pick never replaces it."""
    have = _pill_texts(page, f)
    school = bool(_SCHOOL_LABEL.search(f.get("label") or ""))
    if not have or any(school_match(value, [h]) if school else best_option(value, [h], fuzzy=False) for h in have):
        return
    box = page.locator('[data-automation-id="multiSelectContainer"]').filter(has=_loc(page, f["id"])).first
    for _ in range(len(have)):
        try:
            charm = box.locator('[data-automation-id="DELETE_charm"]').first
            if charm.count():
                charm.click(force=True, timeout=3000)  # a real click: Workday ignores synthetic events here
            else:
                pill = box.locator('[data-automation-id="selectedItem"]').first
                pill.focus(timeout=3000)
                page.keyboard.press("Delete")      # the pill's own hint: "press delete to clear value"
            page.wait_for_timeout(800)
        except PlaywrightError:
            break


def _fill_prompt_once(page: Page, f: dict, value: str, strict: bool, school: bool, seen: list[str]) -> str | None:
    def match(texts: list[str]) -> str | None:
        if strict:
            return skill_match(value, texts)
        return school_match(value, texts) if school else best_option(value, texts)

    loc = _loc(page, f["id"])
    before = _pill_texts(page, f)
    if any(match([p]) for p in before):
        return None
    loc.scroll_into_view_if_needed(timeout=5000)
    try:
        loc.click(timeout=5000)
    except PlaywrightError:
        loc.click(force=True, timeout=5000)  # an already-selected pill sits on top of the search box
    page.wait_for_timeout(1000)
    clicked = None

    def done() -> bool:
        new = [p for p in _pill_texts(page, f) if p not in before]
        if not new:
            return False
        if all(match([p]) or (clicked and _shows(p, clicked)) for p in new):
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
            return True
        _remove_new_pills(page, f, before)
        loc.click(force=True, timeout=5000)
        page.wait_for_timeout(500)
        return False

    texts: list[str] = []
    for depth in range(4):
        texts = [t for t in visible_option_texts(page) if not _NO_OPTIONS.match(t)]
        seen.extend(texts)
        opt = match(texts)
        if opt is None and depth and clicked and clicked not in texts and not strict:
            opt = _under_heading(f.get("label") or "", value, texts)
        if opt is None and depth == 0:
            opt = _heard_here(f, value, texts)
        if opt is None and depth == 0:  # not in the first list: search for it
            for term in _search_terms(value, school):
                loc.fill(term[:40])
                loc.press("Enter")
                # school lists are searched on the server and can take a few seconds
                page.wait_for_timeout(4000 if school else 1800)
                if done():  # a single search hit gets selected automatically
                    return None
                texts = [t for t in visible_option_texts(page) if not _NO_OPTIONS.match(t)]
                seen.extend(texts)
                if (opt := match(texts)) is not None:
                    break
        if opt is None:
            break
        clicked = opt
        try:
            click_option(page, texts.index(opt))
        except PlaywrightError:
            pass  # the list may have closed because the selection already happened
        page.wait_for_timeout(1200)
        if done():
            return None
    _remove_new_pills(page, f, before)
    try:
        loc.fill("", timeout=3000)
    except PlaywrightError:
        pass
    close_list(page)
    log.info("   \"%s\": no choice fits %r. Offered: %s", (f.get("label") or "")[:50], value[:40], " | ".join(dict.fromkeys(t[:40] for t in seen))[:1500])
    return f"{reasons.NO_OPTION}: could not pick {value!r} (options seen: {', '.join(texts[:6]) or 'none'})"


_MONTHS = {name: i for i, name in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def date_parts(value, fmt: str) -> list[str] | None:
    """Split a date answer ("07/2026", "Jul 2026", "2026-07-15", "10/28/2026") into the picker's parts, e.g. MM/YYYY."""
    v = str(value).strip().lower()
    year = next((n for n in re.findall(r"\d+", v) if len(n) == 4), None)
    small = [int(n) for n in re.findall(r"\d+", v) if len(n) <= 2]
    named = next((i for name, i in _MONTHS.items() if re.search(rf"\b{name}", v)), None)
    month = named or (small.pop(0) if small else None)
    day = small.pop(0) if small else 1
    want = fmt.split("/")
    if year is None or ("MM" in want and not (month and 1 <= month <= 12)) or not 1 <= day <= 31:
        return None
    return [{"MM": f"{month or 1:02d}", "DD": f"{day:02d}", "YYYY": year}[w] for w in want]


_PART_VALUE_JS = "e => (e.value || e.getAttribute('aria-valuenow') || e.getAttribute('aria-valuetext') || '').replace(/\\D/g, '')"


def _fill_date_parts(page: Page, f: dict, value) -> str | None:
    """Workday date picker: focus each part (month, day, year) and type its digits, then check what stuck."""
    parts = date_parts(value, f["format"])
    if parts is None:
        return f"wrong date format: {value!r} (needs {f['format']})"
    for pid, digits in zip(f["part_ids"], parts):
        el = _loc(page, pid)
        try:
            el.click(timeout=3000, force=True)
        except PlaywrightError:
            el.focus(timeout=3000)
        page.keyboard.type(digits, delay=60)
        page.wait_for_timeout(150)
    page.keyboard.press("Tab")
    page.wait_for_timeout(300)
    got = [_loc(page, pid).evaluate(_PART_VALUE_JS) for pid in f["part_ids"]]
    if [int(g) if g else None for g in got] != [int(d) for d in parts]:
        return f"date not entered: wanted {'/'.join(parts)}, the page shows {'/'.join(g or '?' for g in got)}"
    return None


_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def iso_date(value: str, kind: str) -> str | None:
    """A date as a <input type="date"> ("2028-03-01") or type="month" ("2028-03") wants it. The planner writes
    "03/2028" or "March 2028"; those inputs reject anything but ISO (Notion's Graduation Date stayed empty)."""
    v = str(value).strip()
    if (m := re.fullmatch(r"(\d{4})-(\d{1,2})(?:-(\d{1,2}))?", v)):
        year, month, day = m.groups()
    elif (m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", v)):
        month, day, year = m.groups()
    elif (m := re.fullmatch(r"(\d{1,2})/(\d{4})", v)):
        (month, year), day = m.groups(), None
    elif (m := re.fullmatch(r"(?i)([a-z]{3})[a-z]*\.? (\d{4})", v)) and m.group(1).lower() in _MONTHS:
        month, year, day = str(_MONTHS[m.group(1).lower()]), m.group(2), None
    else:
        return None
    if not 1 <= int(month) <= 12:
        return None
    # no day given: the 15th, so a site that shifts midnight to the previous day (Notion showed 02/29/2028 for
    # 2028-03-01) still shows the right month
    return f"{year}-{int(month):02d}" if kind == "month" else f"{year}-{int(month):02d}-{int(day or 15):02d}"


def _same_text(shown: str, value: str, phone: bool) -> bool:
    if phone:
        a, b = re.sub(r"\D", "", shown), re.sub(r"\D", "", value)
        short, long = sorted((a, b), key=len)
        # a widget may add or strip the country code, nothing else
        return a == b or (len(short) >= 7 and len(long) - len(short) <= 3 and long.endswith(short))
    return " ".join(shown.split()).casefold() == " ".join(value.split()).casefold()


def _tick(page: Page, jid: str, want: bool) -> str | None:
    _set_input_checked(page, jid, want)
    if _poll(page, lambda: _loc(page, jid).is_checked() == want):
        return None
    return f"the box did not stay {'ticked' if want else 'unticked'}"


_CARRIES_FILE = re.compile(r"(?i)multipart/|application/(?:pdf|octet-stream|msword|vnd\.)")


class Upload:
    """Watches what a page sends when a file is chosen. Many sites (Greenhouse, Lever, Ashby) send it to their storage at once, so a chosen file
    isn't an uploaded one: the site may refuse it, or the connection may break."""

    def __init__(self, page: Page):
        self.page, self.begun, self.ended, self.bad = page, [], [], []
        self._on = {"request": self._begin, "response": self._answer, "requestfailed": self._fail}

    def __enter__(self) -> "Upload":
        for event, act in self._on.items():
            self.page.on(event, act)
        return self

    def __exit__(self, *exc) -> None:
        for event, act in self._on.items():
            self.page.remove_listener(event, act)

    def _begin(self, request) -> None:
        if request.method in ("POST", "PUT", "PATCH") and _CARRIES_FILE.match(request.headers.get("content-type") or ""):
            self.begun.append(request)

    def _answer(self, response) -> None:
        if response.request in self.begun:
            self.ended.append(response.request)
            if response.status >= 400:
                self.bad.append(f"error {response.status}")

    def _fail(self, request) -> None:
        if request in self.begun and request not in self.ended:   # "aborted" after an answer: the page only didn't read the rest of it
            self.ended.append(request)
            self.bad.append(str(request.failure or "no connection"))

    def problem(self, first: float = 3.5, longest: float = 90) -> str | None:
        """Wait until everything sent has an answer. None: the site took the file, or it leaves only with the form itself."""
        start = time.monotonic()
        while (waited := time.monotonic() - start) < first or len(self.ended) < len(self.begun):
            if waited > longest:
                return "the site didn't finish taking the file"
            self.page.wait_for_timeout(250)
        return f"the site didn't take the file ({self.bad[-1][:80]})" if self.bad else None


def fill_field(page: Page, f: dict, value, resolve_file: Callable[[str], Path | None]) -> str | None:
    """Set one field and read it back. Returns an error message (instead of raising) when the field can't be set or
    doesn't show what was entered. Raises Blocked, before anything is typed or uploaded, if the page has left the
    allowed sites."""
    sites.check_page(page)
    kind, loc = f["kind"], _loc(page, f["id"])
    try:
        if kind in TEXT_KINDS:
            if kind in ("date", "month"):
                value = iso_date(str(value), kind) or value
            loc.scroll_into_view_if_needed(timeout=5000)
            before = loc.input_value(timeout=5000)
            loc.fill(str(value), timeout=8000)
            label = f.get("label") or ""
            phone = kind == "tel" or bool(re.search(r"(?i)phone|mobile number", label)
                                          and not re.search(r"(?i)type|extension|country", label))
            if not _poll(page, lambda: _same_text(loc.input_value(), str(value), phone)):
                got = loc.input_value()
                if _kept_the_number(label, str(value), got):
                    return None
                _restore(loc, before)
                return f"the text did not stick: wanted {str(value)[:60]!r}, the page shows {got[:60]!r}"
        elif kind == "select":
            opt = best_option(value, f.get("options") or [])
            if opt is None:
                return f"{reasons.NO_OPTION}: no option {value!r}"
            loc.select_option(label=opt, timeout=8000)
            if not _poll(page, lambda: _shows(loc.evaluate(
                    "e => e.selectedIndex >= 0 ? e.options[e.selectedIndex].text : ''"), opt)):
                return f"the choice {opt!r} did not stick"
        elif kind in ("radio", "buttons"):
            opt = best_option(value, f["options"])
            if opt is None:
                return f"{reasons.NO_OPTION}: no option {value!r}"
            oid = f["option_ids"][f["options"].index(opt)]
            if kind == "radio":
                return _tick(page, oid, True)
            button = _loc(page, oid)
            if button.get_attribute("aria-pressed") != "true":  # a second click would unpick it
                button.click(timeout=5000)
            if not _poll(page, lambda: _loc(page, oid).get_attribute("aria-pressed") == "true"):
                return f"the choice {opt!r} did not stick"
        elif kind == "checkbox":
            if value == []:  # tick none: a box a saved draft already ticked is unticked
                errs = [_tick(page, oid, False) for oid in f.get("option_ids") or []]
                return next((e for e in errs if e), None)
            wanted = value if isinstance(value, list) else [value]
            picks = [best_option(want, f["options"]) for want in wanted]
            if None in picks:  # resolve all first: a partly ticked list is a wrong answer too
                return f"{reasons.NO_OPTION}: no option {wanted[picks.index(None)]!r}"
            errs = [_tick(page, f["option_ids"][f["options"].index(opt)], True) for opt in picks]
            return next((e for e in errs if e), None)
        elif kind == "checkbox_single":
            return _tick(page, f["id"], value is True or norm(value) in ("true", "yes", "1"))
        elif kind == "combobox" and f.get("prompt") and re.search(r"(?i)skill", f.get("label") or "") \
                and len(parts := [v.strip() for v in re.split(r"[,;]", str(value)) if v.strip()]) > 1:
            # Workday "Type to Add Skills" takes one skill per pick: add each one not already there; ok if any stuck
            _remove_pills_not_matching(page, f, parts)  # e.g. "Python IDLE" picked by an earlier, looser run
            have = _pill_texts(page, f)
            todo = [v for v in parts[:40] if not any(skill_match(v, [h]) for h in have)]
            errs = [e for e in (_fill_prompt(page, f, v, strict=True) for v in todo) if e]
            return errs[0] if todo and len(errs) == len(todo) and not have else None
        elif kind == "combobox":
            return _fill_prompt(page, f, str(value)) if f.get("prompt") else _fill_combobox(page, f, str(value))
        elif kind == "date_parts":
            return _fill_date_parts(page, f, value)
        elif kind == "file":
            path = resolve_file(str(value))
            if path is None:
                return f"no file to upload: {value!r}"
            loc.set_input_files(str(path), timeout=15000)
        else:
            return f"unknown field type {kind}"
    except PlaywrightError as e:
        return f"{type(e).__name__}: {str(e).splitlines()[0][:160]}"
    return None


# Workday keeps the same URL and page header (the job title) on every step: the active step and the step's heading tell them apart
_PAGE_SIG_JS = """() => { const q = (s) => { const e = document.querySelector(s); return e ? e.innerText.trim() : ''; };
  return [location.pathname, q('[data-automation-id="pageHeaderTitleText"], h1'),
          q('[data-automation-id="progressBarActiveStep"]') || q('[aria-current="step"]'),
          q('[data-automation-id="applyFlowPage"] h2') || q('main h2') || q('h2')].join('|'); }"""


def page_signature(page: Page) -> str:
    """Which page / form step we're on: a change mid-fill means the page moved on (e.g. an Enter submitted it)."""
    try:
        return page.evaluate(_PAGE_SIG_JS)
    except PlaywrightError:
        return ""


def still_on_page(page: Page, f: dict) -> bool:
    """The field we are about to fill is still there: the page was redrawn, not left (Eightfold's sidebar marks the
    section in view as the current step, so the page signature changes as the agent works down one long form)."""
    try:
        return _loc(page, f["id"]).count() > 0
    except PlaywrightError:
        return False


def is_empty(f: dict) -> bool:
    v = f.get("value")
    return v in (None, "", [], False) or isinstance(v, str) and not v.strip()  # a box holding only spaces is blank


def missing_required(fields: list[dict]) -> list[str]:
    return [f["label"] or f["id"] for f in fields if f.get("required") and is_empty(f)]
