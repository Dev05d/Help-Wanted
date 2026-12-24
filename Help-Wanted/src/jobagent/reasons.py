"""Codes at the start of a stored reason ("CODE: message"). Code that needs to recognise a reason checks the code,
never the wording, so messages can be reworded or translated freely."""
from __future__ import annotations

import re

AFTER_CLICK = "AFTER_CLICK"    # Submit was clicked, the result is unknown: may already be submitted
ESSAY = "ESSAY"                # the form has an essay question: kept for the applicant
ESSAY_NO_AI = "ESSAY_NO_AI"    # the question asks for an answer written without AI
COVER_LETTER = "COVER_LETTER"  # the form requires a cover letter
UNANSWERED = "UNANSWERED"      # required questions with no known answer
TOO_OLD = "TOO_OLD"            # posted longer ago than max_age_days
NO_OPTION = "NO_OPTION"        # the wanted answer is not among a field's options
NEEDS_APPROVAL = "NEEDS_APPROVAL"  # new questions wait for `jobagent review`; the job stays in the queue
CLOSED = "CLOSED"              # the posting was closed: the same job may be posted again
DAILY_LIMIT = "DAILY_LIMIT"    # today's Submit clicks are used up; the job stays in the queue

_SEP = " ;; "
_HINT = " (add the answers to config/answers.yaml, then queue the job again)"


def has(reason: str | None, *codes: str) -> bool:
    """True if the reason carries one of the codes (also behind another prefix such as "screening rule: ")."""
    return any(re.search(rf"(?:^|\s){code}:", reason or "") for code in codes)


def closed(reason: str | None) -> bool:
    """The job was only given up because its posting was closed (older rows have the words without the code)."""
    return has(reason, CLOSED) or bool(re.match(r"(?:screening rule: )?(?:the job is closed\b)", reason or "", re.I))


def unanswered(questions: list[str]) -> str:
    return f"{UNANSWERED}: " + _SEP.join(q.replace(_SEP.strip(), ";") for q in questions) + _HINT


def unanswered_questions(reason: str) -> list[str]:
    """The questions put into a reason by unanswered()."""
    body = reason.split(f"{UNANSWERED}: ", 1)[-1].removesuffix(_HINT)
    return [q.strip() for q in body.split(_SEP) if q.strip()]
