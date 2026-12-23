"""Which degree a text names: its level (bachelor, master, ...) and its type (science, engineering, arts, ...).

Forms word degrees in many ways ("Bachelor of Science (B.S.)", "BS", "Bachelors"). An option is acceptable when it names
the applicant's own type, or no type at all; a B.S. is never entered as a "Bachelor of Engineering" (finding A34).
Nothing here knows whose degree it is: the caller passes the text from profile.yaml or the parsed resume."""
from __future__ import annotations

import re

_LEVEL = [("master", r"\bmaster'?s?\b"), ("bachelor", r"\bbachelor'?s?\b|\bundergraduate\b"),
          ("phd", r"\bdoctor(ate|al)?\b|\bph\.? ?d\b"), ("associate", r"\bassociate'?s?\b")]
# (level, types) of each abbreviation, compared without dots and spaces
_ABBR = {
    "BS": ("bachelor", "science"), "BSC": ("bachelor", "science"), "BSCS": ("bachelor", "science"),
    "BA": ("bachelor", "arts"), "AB": ("bachelor", "arts"),
    "BE": ("bachelor", "engineering"), "BENG": ("bachelor", "engineering"), "BTECH": ("bachelor", "technology"),
    "BSE": ("bachelor", "science engineering"), "BBA": ("bachelor", "business"), "BFA": ("bachelor", "fine-arts"),
    "BASC": ("bachelor", "applied-science"),
    "MS": ("master", "science"), "MSC": ("master", "science"), "MSCS": ("master", "science"), "MA": ("master", "arts"),
    "ME": ("master", "engineering"), "MENG": ("master", "engineering"), "MTECH": ("master", "technology"),
    "MSE": ("master", "science engineering"), "MBA": ("master", "business"), "MFA": ("master", "fine-arts"),
    "PHD": ("phd", ""), "DPHIL": ("phd", ""),
}
_TYPE = [("applied-science", r"\bapplied (arts|science)\b"), ("fine-arts", r"\bfine arts\b"), ("science", r"\bsciences?\b"),
         ("engineering", r"\bengineering\b"), ("technology", r"\btechnology\b"), ("arts", r"\barts?\b"),
         ("business", r"\bbusiness\b")]
_FULL = {"science": "Science", "engineering": "Engineering", "technology": "Technology", "arts": "Arts",
         "business": "Business Administration", "fine-arts": "Fine Arts", "applied-science": "Applied Science"}
# fields a degree option may name instead of a type: "Master of Science in Medicine or Surgery"
_OTHER_FIELD = re.compile(r"(?i)\b(medicine|surgery|laws?|llb|llm|nursing|divinity|music|social work|public health|health|education|"
                          r"pharmacy)\b")
# an engineering or technology bachelor's / master's may take these when its own name isn't offered (Salesforce lists only BA / BS)
_NEAR = {"engineering": {"technology", "science"}, "technology": {"engineering", "science"}}


def _head(text: str) -> str:
    """The part that names the degree: no "(ex: BA, BS)" examples, no ", in progress", no field after "in"."""
    t = re.sub(r"(?i)\((ex|e\.g|for example|such as)\b[^)]*\)", " ", str(text or ""))
    return re.split(r"(?i)\s+in\s+|\s+-\s+in\s+", t, maxsplit=1)[0]


def _abbreviations(text: str) -> list[tuple[str, str]]:
    """Short ones count only in capitals or with dots: "be" and "me" are also words."""
    flat = re.sub(r"\b([BM])\. (?=[A-Z][a-z]*\.)", r"\1", _head(text)).replace(".", "")   # "B.S." and "B. S."
    return [_ABBR[t.upper()] for t in re.findall(r"[A-Za-z]+", flat) if t.upper() in _ABBR and (t[:2].isupper() or t[0].isupper() and len(t) > 2)]


def level_of(text: str) -> str | None:
    t = _head(text).lower()
    return next((lvl for lvl, pat in _LEVEL if re.search(pat, t)), None) or next((lvl for lvl, _ in _abbreviations(text)), None)


def types_of(text: str) -> frozenset[str]:
    """Every type the text names; empty for a general "Bachelor's degree"."""
    out = {t for _, types in _abbreviations(text) for t in types.split()}
    if (m := re.search(r"(?i)\b(?:bachelor|master|doctor|associate)'?s? of (.+)", _head(text))):
        phrase = re.sub(r"\(.*", "", m.group(1).lower())
        named = set()
        for name, pat in _TYPE:
            if re.search(pat, phrase):
                named.add(name)
                phrase = re.sub(pat, " ", phrase)
        out |= named or {"other"}
    return frozenset(out)


def fit(option: str, own: str, level: str | None = None) -> int:
    """How well a form's option describes the applicant's degree `own` (its text; `level` when the text doesn't say).
    4 names its type, 3 general, or the nearest type for an engineering degree, 0 another type or field, -1 another level."""
    level = level or level_of(own)
    if not level or level_of(option) != level:
        return -1
    if (field := _OTHER_FIELD.search(re.sub(r"\(.*?\)", " ", option))) and field.group(0).lower() not in str(own).lower():
        return 0
    offered, mine = types_of(option), types_of(own)
    if not offered:
        return 3
    if offered & mine:
        near = set().union(*(_NEAR.get(t, set()) for t in mine))
        return 4 if offered <= mine | near else 3   # "Arts or Science" is a general option for a B.S.
    return 3 if any(offered & _NEAR.get(t, set()) for t in mine) else 0


def words(own: str, level: str | None = None) -> list[str]:
    """Ways to write the applicant's degree, best first: its own name, the general names, its abbreviations."""
    level = level or level_of(own)
    title = {"bachelor": "Bachelor", "master": "Master", "associate": "Associate"}.get(level or "")
    if level == "phd":
        return ["Doctor of Philosophy", "Doctorate", "PhD", "Ph.D."]
    if not title:
        return [own] if own else []
    out = [f"{title} of {_FULL[t]}" for t in _FULL if t in types_of(own)]
    return out + [f"{title}'s Degree", f"{title}'s", f"{title}s", title] + [a.upper() for a in abbreviations(own, level)]


def abbreviations(own: str, level: str | None = None) -> list[str]:
    """Abbreviations that may stand for the degree, in lower case: its own type first, then the near ones."""
    level, mine = level or level_of(own), types_of(own)
    if level == "phd":
        return ["phd", "dphil"]
    near = set().union(*(_NEAR.get(t, set()) for t in mine)) if mine else set()
    ranked = [(0 if set(types.split()) & mine else 1, a.lower()) for a, (lvl, types) in _ABBR.items()
              if lvl == level and set(types.split()) & (mine | near)]
    return [a for _, a in sorted(ranked, key=lambda x: (x[0], "science" in _ABBR[x[1].upper()][1]))]
