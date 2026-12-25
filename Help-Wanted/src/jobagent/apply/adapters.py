"""Per-ATS knowledge: where the form starts, which buttons advance it, what success looks like, how to sign in."""
from __future__ import annotations

import html as htmllib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .. import reasons, sites
from ..rules import normalize_url
from ..sites import Blocked
from .forms import EDU_SECTION, WORK_SECTION, Snapshot, best_option

log = logging.getLogger("jobagent")


class Skip(Exception):
    """Rules say don't apply (closed, essay required, cover letter required)."""


class Failed(Exception):
    """Technical failure; retried on a later run."""


class Unconfirmed(Exception):
    """Submit was clicked but no confirmation was seen. Never retried automatically."""


# proof of a submission names the application (or applying): "thank you for your interest" alone never counts
_SUCCESS = re.compile(
    r"(?i)thank(s| you) for (applying|(your|submitting your|submitting an) application)|"
    r"(your )?application (has been |was )?(successfully )?(submitted|received)|your application (has been|was) sent|"
    r"we('ve| have) received your application|successfully submitted|submission (was )?successful"
)
_CONFIRM_URL = re.compile(r"(?i)/(confirmation|thanks|thank-you|success)\b")
# a status line, not job-description advice such as "If you have already applied for this position ... you may reapply"
_APPLIED = re.compile(r"(?i)(?<!if )(?<!when )(?<!once )you applied for this (?:job|position) on ([A-Za-z]+ \d{1,2}, \d{4})|"
                      r"(?<!if )(?<!when )(?<!once )you(?:'ve| have) already applied (?:for|to) this (?:job|position)")
_CLOSED = re.compile(
    r"(?i)no longer (accepting applications|available|open|active)|position (has been )?(filled|closed)|"
    r"job (posting )?(is )?(no longer|not) (available|found|active)|this (job|position|posting) (has )?(expired|closed)|"
    r"the page you (are looking for|requested) (doesn.t|does not|could not)|job not found"
)
# only controls that turn cookies down or close the banner: never accept, agree, allow or "OK"
_COOKIES = re.compile(
    r"(?i)^((reject|decline|deny)( all)?( (optional|non-essential|additional))?( cookies)?|continue without accepting|"
    r"(use )?only (strictly )?(necessary|essential|required)( cookies)?|"
    r"(use )?(strictly )?(necessary|essential|required)( cookies)? only)$")
_CLOSE = re.compile(r"(?i)^(close|dismiss|×|✕|✖)$")


def click_button(page: Page, btn: dict) -> None:
    sites.check_page(page)
    page.locator(f'[data-ja-id="{btn["id"]}"]').first.click(timeout=10000)


def settle(page: Page, ms: int = 2500) -> None:
    try:
        page.wait_for_load_state("domcontentloaded", timeout=20000)
    except PlaywrightError:
        pass
    page.wait_for_timeout(ms)


# Is this button inside a cookie banner (and not inside the application form)?
_IN_BANNER_JS = """(el) => {
  const FORM = 'input[type="file"], input[type="text"], input[type="email"], input[type="tel"], input:not([type]), '
    + 'textarea, select';
  for (let a = el.parentElement; a && a !== document.body && a !== document.documentElement; a = a.parentElement) {
    if (a.querySelector(FORM)) return false;
    const s = getComputedStyle(a);
    const boxed = s.position === 'fixed' || s.position === 'sticky'
      || a.matches('[role="dialog"], [role="alertdialog"], [aria-modal="true"], dialog');
    const t = a.innerText || '';
    const named = /cookie|consent|onetrust/i.test((a.id || '') + ' ' + (a.getAttribute('class') || ''));
    if ((named && t.length < 4000) || (boxed && t.length < 4000 && /cookie|consent|onetrust/i.test(t))) return true;
  }
  return false;
}"""

# A cookie banner still over the form (it offers no way to say no) is hidden, which accepts nothing.
_HIDE_BANNERS_JS = """() => {
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
                       return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const FORM = 'input[type="file"], input[type="text"], input[type="email"], input[type="tel"], input:not([type]), '
    + 'textarea, select';
  const covered = [...document.querySelectorAll('input:not([type="hidden"]), select, textarea, button, a, [role="button"]')]
    .filter((c) => vis(c) && (c.matches('input, select, textarea') || /apply|submit|next|continue/i.test(c.innerText || '')));
  const sel = '[id*="cookie" i], [class*="cookie" i], [id*="consent" i], [class*="consent" i], [id*="onetrust" i], '
    + '[role="dialog"], [role="alertdialog"], [aria-modal="true"]';
  let hidden = 0;
  for (const b of document.querySelectorAll(sel)) {
    if (b === document.body || b === document.documentElement || !vis(b) || b.querySelector(FORM)) continue;
    if (!/cookie|consent|onetrust/i.test((b.id || '') + ' ' + (b.getAttribute('class') || '') + ' ' + b.innerText)) continue;
    const over = covered.some((c) => {
      if (b.contains(c)) return false;
      const r = c.getBoundingClientRect();
      const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return !!top && b.contains(top);
    });
    if (over) { b.style.setProperty('display', 'none', 'important'); hidden += 1; }
  }
  return hidden;
}"""


def dismiss_cookies(page: Page, snap: Snapshot) -> None:
    """Turn a cookie banner down or close it; never accept. One with neither is left alone unless it covers the form."""
    for pattern in (_COOKIES, _CLOSE):
        for b in snap.buttons:
            if not pattern.match(b["text"].strip()):
                continue
            try:
                if not page.locator(f'[data-ja-id="{b["id"]}"]').first.evaluate(_IN_BANNER_JS, timeout=3000):
                    continue
                click_button(page, b)
                page.wait_for_timeout(500)
            except PlaywrightError:
                continue
            break
        else:
            continue
        break
    try:
        page.evaluate(_HIDE_BANNERS_JS)
    except PlaywrightError:
        pass


# A dialog over the form asking to acknowledge the privacy statement (Eightfold sites: PayPal's "Data Privacy Agreement").
# Acknowledged only when the applicant's saved answer allows it, and only for a pure notice: anything that also asks for
# terms, arbitration, a background check or marketing email is the applicant's call. Cookie banners are not these.
_PRIVACY_JS = """(click) => {
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
                       return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const boxes = document.querySelectorAll('[role="dialog"], [role="alertdialog"], [aria-modal="true"], dialog[open], ' +
                                          '[class*="modal" i], [class*="dialog" i]');
  let target = null, other = '';
  for (const d of boxes) {
    const t = (d.innerText || '').replace(/\\s+/g, ' ').trim();
    if (!vis(d) || !/privacy (statement|policy|notice|agreement)|data privacy/i.test(t) || /cookie/i.test(t)) continue;
    const ok = [...d.querySelectorAll('button, [role="button"], input[type="button"], input[type="submit"]')]
      .find((b) => vis(b)
        && /^(i )?(agree|accept|acknowledge)( (and|&) continue)?$/i.test((b.innerText || b.value || '').trim()));
    if (!ok) continue;
    if (/job (recommendation|alert)|marketing|newsletter|promotion|text message|\\bsms\\b|subscribe/i.test(t)) other = 'declined';
    else if (t.length > 1500
        || /\\bterms\\b|arbitrat|background (check|screen)|credit (check|report)|waive|talent (community|network)/i.test(t))
      other = other || 'other';
    else target = target || ok;
  }
  if (other) return other;
  if (!target) return '';
  if (!click) return 'present';
  target.click();
  return 'accepted';
}"""


def ctx_allows_privacy(ctx) -> bool:
    """The applicant's saved answer to "accept ordinary privacy notices?" (answers.yaml); anything but a clear yes is no."""
    from .answers import extra_answers
    said = [a for m, a in extra_answers() if re.search(m, "privacy notice", re.IGNORECASE)]
    return bool(said) and all(re.fullmatch(r"(?i)\s*(yes|true)[.!]?\s*", a) for a in said)


def accept_privacy_notice(page: Page, allowed: bool = False) -> bool:
    """Acknowledge a privacy-notice dialog, if the applicant allows that. True if one was accepted; raises Blocked when
    there is one and it isn't allowed, or it asks for more than reading a notice."""
    try:
        result = page.evaluate(_PRIVACY_JS, allowed)
    except PlaywrightError:
        return False
    if not result:
        return False
    if not allowed:
        raise Blocked("The site asks you to accept a privacy notice first; do it by hand or allow privacy notices in setup")
    if result == "declined":
        raise Blocked("The page opened a consent dialog that also signs you up for job recommendations / marketing email; the agent won't agree for you, apply by hand")
    if result != "accepted":
        raise Blocked("The page opened a privacy dialog that asks for more than reading a notice (terms or similar); "
                      "apply by hand")
    log.info("   Acknowledged the privacy-statement dialog (only confirms the statement was read)")
    page.wait_for_timeout(1000)
    return True


def already_applied_reason(when: str) -> str:
    return f"Already applied to this job{f' ({when})' if when else ''}: the site says so, nothing to submit"


class Adapter:
    name = "generic"
    root: str | None = None
    NEXT = re.compile(r"(?i)^(next|continue|next step|proceed|save (and|&) continue|continue to review|"
                      r"(save (and|&) )?review( (my|your) application| application| and continue)?)$")
    # words that send or agree to something: a button with one is never clicked as "Next"
    SENDS = r"submit|appl(y|ying)|send|finish|confirm|agree|accept"
    SUCCESS = _SUCCESS
    SUBMIT = re.compile(r"(?i)^(submit( (my |your )?application)?|send( my)? application|finish|complete application)$")
    APPLY = re.compile(r"(?i)^(apply|apply now|apply for this (job|position|role)|i'?m interested|start application)$")

    def start_url(self, row) -> str:
        return row["url"]

    def open(self, page: Page, row, ctx, snapshot) -> None:
        sites.go(page, self.start_url(row))
        settle(page)
        snap = snapshot(page, None)
        dismiss_cookies(page, snap)
        if self.is_closed(snap):
            raise Skip(f"{reasons.CLOSED}: the job is closed or no longer accepts applications")
        if not [f for f in snap.fields if f["kind"] != "file"]:
            apply_btn = next((b for b in snap.buttons if self.APPLY.match(b["text"])), None)
            if apply_btn:
                try:
                    with page.context.expect_page(timeout=4000) as popup:
                        click_button(page, apply_btn)
                    new = popup.value
                    settle(new, 1000)
                    url = new.url
                    new.close()
                    sites.go(page, url)
                except PlaywrightError:
                    pass  # no new tab: the click opened the form in place (or did nothing)
                settle(page)

    def relevant(self, f: dict) -> bool:
        return True

    def _entries(self, page: Page) -> dict[str, int]:
        """Entries per section: the highest "Work Experience N" / "Education N" among field labels (the first entry
        of a section may have no Delete button, so buttons alone undercount). Only sections present on the page."""
        from .forms import snapshot
        sections = page.evaluate(_ENTRIES_JS, None)  # also tags each section's Add button
        out = {k: 0 for k in sections}
        for f in snapshot(page, self.root).fields:
            m = re.match(r"(?i)^(work experience|education) (\d+) —", f.get("label") or "")
            if m:
                k = "work" if m.group(1).lower().startswith("work") else "edu"
                if k in out:
                    out[k] = max(out[k], int(m.group(2)))
        page.evaluate(_ENTRIES_JS, None)  # re-tag: the snapshot doesn't touch buttons, but keep tags fresh
        return out

    def prepare(self, page: Page, ctx) -> bool:
        """Get the page ready before its fields are read (e.g. add missing entries). True if the page changed."""
        return accept_privacy_notice(page, ctx_allows_privacy(ctx))

    def check(self, page: Page, snap: Snapshot, ctx) -> list[str]:
        """Problems that must be fixed before leaving this page (e.g. missing work-experience entries)."""
        # PayPal's privacy dialog is hidden until the form is touched, then covers it: accept it and fill the page again
        return ["A privacy dialog covered the form; refill this page after acknowledging it"] \
            if accept_privacy_notice(page, ctx_allows_privacy(ctx)) else []

    def check_before_submit(self, page: Page, ctx) -> list[str]:
        """Last look at the final page before Submit; any problem stops the submission."""
        return []

    def back_button(self, snap: Snapshot) -> dict | None:
        """The button to the previous step of a multi-page form (single-page forms have none)."""
        return None

    def handle_auth(self, page: Page, snap: Snapshot, ctx) -> bool:
        if page.locator('input[type="password"]:visible').count():
            raise Blocked("Login or sign-up required, and automatic login isn't supported on this site; apply by hand")
        return False

    def is_submit_text(self, text: str) -> bool:
        return bool(re.search(rf"(?i)\b({self.SENDS})\b", text or ""))

    def _is_next(self, b: dict) -> bool:
        text = re.sub(r"[\s›»→>]+$", "", b["text"].strip())
        auto = b.get("auto") or ""  # ids are camelCase ("submitButton"): no word boundaries there
        return bool(self.NEXT.match(text)) and not self.is_submit_text(text) and not re.search(rf"(?i){self.SENDS}", auto)

    def next_button(self, snap: Snapshot) -> dict | None:
        """Only a button that is clearly a next / continue / review step; anything unknown is not clicked."""
        return next((b for b in snap.buttons if self._is_next(b)), None)

    def submit_button(self, snap: Snapshot) -> dict | None:
        return next((b for b in reversed(snap.buttons) if self.SUBMIT.match(b["text"])), None)

    def is_success(self, snap: Snapshot, before: Snapshot | None = None) -> bool:
        """Proof the application went out. With the page as it was before the click, the wording must be new, and the
        form gone or the address a new confirmation page."""
        if _APPLIED.search(snap.text):
            return False
        old = " ".join(before.text.lower().split()) if before else ""
        said = " ".join(snap.text.lower().split())
        if not any(m.group(0) not in old for m in self.SUCCESS.finditer(said)):
            return False
        if before is None:
            return True
        gone = not any(f["kind"] == "file" for f in snap.fields) and self.submit_button(snap) is None
        return gone or (snap.url != before.url and bool(_CONFIRM_URL.search(snap.url)))

    def is_closed(self, snap: Snapshot) -> bool:
        return bool(_CLOSED.search(snap.text[:3000]))

    def already_applied(self, snap: Snapshot) -> str | None:
        """'You've already applied for this job' / 'You applied for this job on October 27, 2026' → the date, or ''."""
        m = _APPLIED.search(snap.text[:3000])
        return None if m is None else (m.group(1) or "")

    def email_code_needed(self, page: Page, snap: Snapshot, before: Snapshot) -> bool:
        """The site asks for an emailed code, which it only does once the filled form was sent. `before`: the page as it
        was just before Submit."""
        return False

    def recover(self, page: Page, snap: Snapshot) -> bool:
        """Handle a transient error page (e.g. "Something went wrong, refresh the page"). True if it reloaded."""
        if re.search(r"(?i)something went wrong", snap.text) and re.search(r"(?i)refresh the page|try again", snap.text):
            page.reload(wait_until="domcontentloaded")
            settle(page, 4000)
            return True
        return False

    def email_code(self, ctx, since: datetime) -> str | None:
        return None


# Greenhouse blocks: count school--N / company…--N ids; with a kind, click that block's "Add another" button
# (the one inside the smallest container holding the block's first field).
_GH_BLOCKS_JS = """(add) => {
  const ids = Array.from(document.querySelectorAll('[id]')).map((e) => e.id);
  // employment ids are "company-name--0" on some boards and "company-name-0" on others
  const count = (re) => new Set(ids.filter((i) => re.test(i)).map((i) => i.match(/(\\d+)$/)[1])).size;
  const out = {edu: count(/^school--\\d+$/), work: count(/^(company|employer)[\\w-]*?-{1,2}\\d+$/)};
  if (!add) return out;
  const first = document.getElementById(add === 'edu' ? 'school--0' : ids.find((i) => /^(company|employer)[\\w-]*?-{1,2}0$/.test(i)));
  for (let a = first && first.parentElement; a; a = a.parentElement) {
    const btn = Array.from(a.querySelectorAll('button, a')).find((b) => /^\\+?\\s*add another/i.test((b.innerText || '').trim()));
    if (btn) { btn.click(); return true; }
  }
  return false;
}"""


class Greenhouse(Adapter):
    name = "greenhouse"
    root = "#application-form, form#application_form, form"
    SUBMIT = re.compile(r"(?i)^submit( application)?$")

    def start_url(self, row) -> str:
        # The embed form never redirects; job-boards.greenhouse.io/{board}/jobs/{id} redirects to the company's
        # own careers site when the company has set one up, and that page hides the form in an iframe.
        url = row["url"]
        m = re.search(r"greenhouse\.io/([\w-]+)/jobs/(\d+)", url) if sites.system_of(url) == "greenhouse" else None
        if m and m.group(1) != "embed":
            board, jid = m.group(1), m.group(2)
        else:
            qs = dict(parse_qsl(urlsplit(url).query))
            jid = qs.get("gh_jid") or qs.get("token")
            via = json.loads(row["screen_json"] or "{}").get("jd_via", "")
            board = qs.get("for") or (via.split(":", 1)[1] if via.startswith("greenhouse:") else None)
        if not re.fullmatch(r"[\w-]+", board or "") or not re.fullmatch(r"\d+", jid or ""):
            return url  # a company page whose Greenhouse board isn't known: refused by the site list, apply by hand
        return f"https://job-boards.greenhouse.io/embed/job_app?for={board}&token={jid}"

    def open(self, page: Page, row, ctx, snapshot) -> None:
        sites.go(page, self.start_url(row))
        settle(page)
        snap = snapshot(page, None)
        dismiss_cookies(page, snap)
        if self.is_closed(snap):
            raise Skip(f"{reasons.CLOSED}: the job is closed or no longer accepts applications")

    def prepare(self, page: Page, ctx) -> bool:
        """Education / employment blocks: "Add another" until every school and job on the resume has one."""
        changed, targets = False, resume_targets(ctx)
        for _ in range(8):
            counts = page.evaluate(_GH_BLOCKS_JS, None)
            short = [k for k, n in targets.items() if counts.get(k) and counts[k] < n]
            if not short or not page.evaluate(_GH_BLOCKS_JS, short[0]):
                break
            page.wait_for_timeout(1000)
            changed = True
        return changed

    def check(self, page: Page, snap: Snapshot, ctx) -> list[str]:
        counts, targets = page.evaluate(_GH_BLOCKS_JS, None), resume_targets(ctx)
        names = {"work": "work experience", "edu": "education"}
        problems = [f"only {counts[k]} {names[k]} entries (the resume has {n})"
                    for k, n in targets.items() if counts.get(k) and counts[k] < n]
        # a section the block counter can't read ("company-name-0" ids once): never submit unchecked
        problems += [f"the page has a {names[k]} section whose structure isn't recognized, so it can't be confirmed as filled"
                     for k in sections_on_page(snap) if targets.get(k) and not counts.get(k)]
        return problems + entry_problems(snap, ctx)

    def email_code_needed(self, page: Page, snap: Snapshot, before: Snapshot) -> bool:
        # a box that wasn't there before Submit, and new words about a code: a job description may say "security code" too
        old = {f["id"] for f in before.fields}
        new = [f for f in snap.fields if f["kind"] in ("text", "number", "tel") and f["id"] not in old]
        return bool(new) and (snap.code_prompts > before.code_prompts
                              or any(re.search(r"(?i)(security|verification) code", f.get("label") or "") for f in new))

    def email_code(self, ctx, since: datetime) -> str | None:
        if ctx.mailbox is None:
            raise Blocked("Greenhouse asks for an emailed code: set GMAIL_APP_PASSWORD in .env (see README)")
        # "Copy and paste this code into the security code field on your application: XXXXXXXX"
        company = ctx.row["company"] if ctx.row is not None else None
        return ctx.mailbox.wait_for("greenhouse", re.compile(r"(?i)(?:application|code)\s*:\s*([A-Za-z0-9]{8})\b"), since,
                                    about=company, domains=("greenhouse.io", "greenhouse-mail.io"))


class Lever(Adapter):
    name = "lever"
    root = "form"
    SUBMIT = re.compile(r"(?i)^submit( application)?$")

    def start_url(self, row) -> str:
        return normalize_url(row["url"]) + "/apply"

    def check(self, page: Page, snap: Snapshot, ctx) -> list[str]:
        pick_lever_location(page, ctx.profile)
        return super().check(page, snap, ctx)


def pick_lever_location(page: Page, profile: dict) -> bool:
    """Lever's "Current location" keeps only a suggestion picked from its dropdown (the hidden selectedLocation);
    typed text alone was cleared, and Simbe, Humble and Pattern failed on it five times. True if one was picked."""
    box, chosen = page.locator("#location-input"), page.locator("#selected-location")
    if not box.count() or not chosen.count() or chosen.first.input_value():
        return False
    a = profile["contact"]["address"]
    try:
        box.first.click()
        box.first.fill("")
        box.first.type(f"{a['city']}, {a['state']}", delay=40)
        hits = page.locator(".dropdown-location")
        hits.filter(has_text=a["city"]).first.wait_for(state="visible", timeout=8000)
        texts = [t.strip() for t in hits.all_inner_texts()]
        # the same city in the same state: another state's town of that name is not where the applicant lives
        if (pick := best_option(f"{a['city']}, {a['state']}", texts)) is None:
            log.info("   Lever \"Current location\": none of the suggestions is the applicant's city")
            box.first.fill("")
            return False
        hits.nth(texts.index(pick)).click()
        page.wait_for_timeout(500)
        return bool(chosen.first.input_value())
    except PlaywrightError:
        log.info("   Lever \"Current location\": no suggestion could be picked")
        return False


class Ashby(Adapter):
    name = "ashby"
    root = "form, main"
    SUBMIT = re.compile(r"(?i)^submit( application)?$")

    def start_url(self, row) -> str:
        return normalize_url(row["url"]) + "/application"

    def relevant(self, f: dict) -> bool:
        # the "autofill from resume" drop zone at the top is not a form question
        return not (f["kind"] == "file" and not re.search(r"(?i)resume|cv|cover|transcript", f["label"]))


# Workday "My Experience": count "Work Experience N" / "Education N" entries per section and tag each section's
# Add / Add Another button with data-ja-add=work|edu. Walks the page in document order between section headings.
_ENTRIES_JS = """(deleteLast) => {
  const txt = (e) => (e.innerText || '').replace(/\\s+/g, ' ').trim();
  // forms.WORK_SECTION / EDU_SECTION, filled in below (never the page title "My Experience")
  const SECTION = {work: new RegExp(__WORK__, 'i'), edu: new RegExp(__EDU__, 'i')};
  const out = {}, dels = {}; let cur = null, curTag = null;
  document.querySelectorAll('[data-ja-add]').forEach((e) => e.removeAttribute('data-ja-add'));
  for (const el of document.querySelectorAll('h1, h2, h3, h4, h5, [role="heading"], button')) {
    const t = txt(el);
    if (el.tagName !== 'BUTTON') {
      const key = Object.keys(SECTION).find((k) => SECTION[k].test(t));
      if (key) { cur = key; curTag = el.tagName; out[key] = out[key] || 0; dels[key] = dels[key] || []; continue; }
      if (cur && el.tagName === curTag) cur = null;   // the next section started
      continue;
    }
    if (!cur) continue;
    if (/^delete$/i.test(t)) { out[cur] += 1; dels[cur].push(el); }   // every entry has its own Delete button
    else if (/^add( another)?$/i.test(t) && !el.closest('[data-ja-add]')) el.setAttribute('data-ja-add', cur);
  }
  if (deleteLast) {
    const list = dels[deleteLast] || [];
    if (!list.length) return false;
    list[list.length - 1].click();
    return true;
  }
  return out;
}""".replace("__WORK__", json.dumps(f"^{WORK_SECTION}$")).replace("__EDU__", json.dumps(f"^{EDU_SECTION}$"))

# Click the delete button next to every uploaded resume file (a name in `known`, the applicant's resume file names)
# that isn't the current one. It climbs from the name only while the box names no other file, so that it can't press
# the delete button of the current upload or of one that isn't the applicant's.
_REMOVE_OLD_RESUMES_JS = """([current, known]) => {
  const txt = (e) => (e.innerText || '').trim();
  let n = 0;
  for (const el of document.querySelectorAll('div, span, a, p')) {
    const t = txt(el);
    if (el.children.length || !known.includes(t) || t === current) continue;
    let box = el;
    for (let d = 0; d < 6 && box; d++, box = box.parentElement) {
      if (Array.from(box.querySelectorAll('div, span, a, p')).some((o) =>
          !o.children.length && txt(o) !== t && /\\.(pdf|docx?|rtf|txt|png|jpe?g)$/i.test(txt(o)))) break;
      const del = Array.from(box.querySelectorAll('button')).find((b) =>
        /delete|remove|trash/i.test((b.getAttribute('aria-label') || '') + ' ' + (b.getAttribute('data-automation-id') || '') + ' ' + txt(b)));
      if (del) { del.click(); n += 1; break; }
    }
  }
  return n;
}"""


def resume_targets(ctx) -> dict[str, int]:
    """How many jobs / schools the resume lists (from config/resumes/<KIND>.yaml)."""
    from ..resume import of, structured
    data = structured(of(ctx.row)) or {}
    return {"work": len(data.get("experience") or []), "edu": len(data.get("education") or [])}


def entry_problems(snap: Snapshot, ctx) -> list[str]:
    """Experience / education entries on any site: every resume school and job present (sites may re-sort them),
    and no entry with an empty school, degree, job title, company or start date."""
    from ..resume import of, structured
    data = structured(of(ctx.row)) or {}
    bare = lambda v: re.sub(r"(?i)^the\s+", "", v or "").strip()  # noqa: E731
    problems, on_page = [], {"edu": [], "work": []}
    for f in snap.fields:
        label = f.get("label") or ""
        if re.match(r"(?i)^education \d+ — (school or university|school|university)\b", label):
            on_page["edu"].append(bare(f.get("value")))
        elif re.match(r"(?i)^work experience \d+ — (company|company name|employer)\b", label):
            on_page["work"].append(bare(f.get("value")))
    others = sum(norm_other(v) in _UNLISTED for v in on_page["edu"])
    for school in (e.get("school", "") for e in data.get("education") or []):
        if on_page["edu"] and not best_option(bare(school), [v for v in on_page["edu"] if v], fuzzy=False):
            if others:
                others -= 1  # "Other": the school isn't in this employer's list
            else:
                problems.append(f"education is missing {school} (the page shows: {', '.join(v or 'blank' for v in on_page['edu'])})")
    for job in (e.get("company", "") for e in data.get("experience") or []):
        first = re.split(r"\s+[—-]\s+", job)[0]
        if on_page["work"] and not any(best_option(first, [v], fuzzy=False) or best_option(job, [v], fuzzy=False)
                                       for v in on_page["work"] if v):
            problems.append(f"work experience is missing {job} (the page shows: {', '.join(v or 'blank' for v in on_page['work'])})")
    key = re.compile(r"(?i)^(work experience \d+|education \d+) — (job title|title|company|company name|from|"
                     r"start date year|school or university|school|degree)\b|^work experience \d+ — start date month\b")
    empty = [f["label"] for f in snap.fields if key.match(f.get("label") or "") and not f.get("value")]
    if empty:
        problems.append("these experience fields are blank: " + "; ".join(empty[:6]))
    return problems


_SECTION_LABELS = {
    "work": (re.compile(r"(?i)^(company( name)?|employer( name)?)$"), re.compile(r"(?i)^(job )?title$")),
    "edu": (re.compile(r"(?i)^(school( name)?|university|school or university)$"),),
}


def sections_on_page(snap: Snapshot) -> set[str]:
    """Experience / education sections the form shows, judged from field labels alone ("Company name" + "Title")."""
    bases = [re.sub(r"^.*—\s*", "", f.get("label") or "").strip() for f in snap.fields]
    return {k for k, pats in _SECTION_LABELS.items() if all(any(p.match(b) for b in bases) for p in pats)}


def norm_other(v: str) -> str:
    return re.sub(r"[^a-z]+", "", v.lower())


_UNLISTED = {"other", "notfound", "notlisted", "schoolnotlisted", "othernotlisted"}  # forms.UNLISTED_SCHOOL, normalized


class Workday(Adapter):
    """Multi-step Workday flow: Apply → sign in → steps with Save and Continue → Submit. An account is created, and its
    terms accepted, only when the applicant allowed that in `jobagent setup --workday`."""

    name = "workday"
    root = '[data-automation-id="applyFlowPage"], main, body'
    SUBMIT = re.compile(r"(?i)^submit$")
    SUCCESS = re.compile(r"(?i)application (has been |was )?(successfully )?submitted|successfully submitted|"
                         r"thank(s| you) for applying")
    NO_ACCOUNT = ("This Workday site needs an account: create it by hand once, or let the program do it with "
                  "`jobagent setup --workday`, then run this job again")
    _EXISTS = re.compile(r"(?i)already (exists|registered|in use|been used)|account exists")

    def open(self, page: Page, row, ctx, snapshot) -> None:
        sites.go(page, row["url"])
        settle(page, 3500)
        snap = snapshot(page, None)
        dismiss_cookies(page, snap)
        if self.is_closed(snap):
            raise Skip(f"{reasons.CLOSED}: the job is closed or no longer accepts applications")
        for _ in range(10):  # the job page renders grey placeholders first (Palo Alto Networks: >4 s)
            apply = page.locator('[data-automation-id="adventureButton"]').first
            if not apply.count():
                # an earlier attempt left a draft: the job page then offers "Continue Application" instead of Apply
                apply = page.locator('a:visible, button:visible').filter(
                    has_text=re.compile(r"^\s*continue application\s*$", re.IGNORECASE)).first  # no inline (?i): Playwright passes it to JS
            if apply.count() or self.already_applied(snapshot(page, None)) is not None:
                break
            page.wait_for_timeout(2000)
        if not apply.count():
            if (when := self.already_applied(snapshot(page, None))) is not None:
                raise Skip(already_applied_reason(when))
            raise Failed("No Apply button found on the Workday page")
        apply.click()
        settle(page, 2500)
        for auto in ("autofillWithResume", "applyManually"):  # let Workday parse the resume, then correct it
            btn = page.locator(f'[data-automation-id="{auto}"]').first
            if btn.count() and btn.is_visible():
                btn.click()
                settle(page, 2500)
                break

    def _targets(self, ctx) -> dict[str, int]:
        return resume_targets(ctx)

    def prepare(self, page: Page, ctx) -> bool:
        """My Experience: add Work Experience / Education entries until the resume's count, drop old resume files."""
        changed = self._remove_old_resumes(page, ctx)
        targets = self._targets(ctx)
        for _ in range(8):  # resume parsing can invent entries (e.g. a project read as a job): delete the extras
            entries = self._entries(page)
            extra = [k for k, n in targets.items() if n and entries.get(k, 0) > n]
            if not extra:
                break
            if not page.evaluate(_ENTRIES_JS, extra[0]):
                break
            page.wait_for_timeout(1500)
            changed = True
        for _ in range(8):
            entries = self._entries(page)
            short = [k for k, n in targets.items() if k in entries and entries[k] < n]
            if not short:
                break
            try:
                page.locator(f'[data-ja-add="{short[0]}"]').first.click(timeout=5000)
            except PlaywrightError:
                break
            page.wait_for_timeout(1500)
            changed = True
        return changed

    def check(self, page: Page, snap: Snapshot, ctx) -> list[str]:
        problems = []
        entries, targets = self._entries(page), self._targets(ctx)
        names = {"work": "work experience", "edu": "education"}
        for k, n in targets.items():
            if k in entries and entries[k] < n:
                problems.append(f"only {entries[k]} {names[k]} entries (the resume has {n})")
        return problems + entry_problems(snap, ctx)

    def check_before_submit(self, page: Page, ctx) -> list[str]:
        """Review page: every resume job and school must appear (when the form has those sections at all)."""
        text = page.locator("body").inner_text()
        targets, problems = self._targets(ctx), []
        for key, section, name in (("work", WORK_SECTION, "Work Experience"), ("edu", EDU_SECTION, "Education")):
            n = targets.get(key, 0)
            if not n or not re.search(rf"(?im)^\s*{section}\s*$", text):
                continue  # this form has no such section
            got = len(set(re.findall(rf"(?im)^\s*{section} (\d+)\s*$", text)))
            if got < n:
                problems.append(f"the Review page shows only {got} {name} entries (the resume has {n})")
        return problems

    def back_button(self, snap: Snapshot) -> dict | None:
        return next((b for b in snap.buttons if re.match(r"(?i)^(back|previous)$", b["text"])), None)

    def _remove_old_resumes(self, page: Page, ctx) -> bool:
        """Drafts keep earlier uploads; leave only the current resume file attached."""
        from ..resume import file_names, of, source
        current = source(of(ctx.row)).name
        try:
            n = page.evaluate(_REMOVE_OLD_RESUMES_JS, [current, file_names()])
        except PlaywrightError:
            return False
        if n:
            log.info("   Removed %d old resume file(s) from the draft", n)
            page.wait_for_timeout(1500)
        return bool(n)

    def relevant(self, f: dict) -> bool:
        # page-header widgets (site search, language and settings menus) aren't application questions
        return not re.search(r"(?i)^search|skip to main content", f.get("label", ""))

    def _auth_page(self, page: Page) -> bool:
        return page.locator('input[type="password"]:visible, [data-automation-id="password"]:visible, '
                            '[data-automation-id="signInSubmitButton"]:visible, '
                            '[data-automation-id="createAccountSubmitButton"]:visible, '
                            'button:has-text("Sign in with email"):visible').count() > 0

    _NEEDS_VERIFY = re.compile(r"(?i)verify your (email|account)|verification (email|link)|activate your account|"
                               r"check your email|confirm your email|(is|has) not (yet )?(been )?(verified|activated)|"
                               r"resend (account )?verification")

    def _visible(self, page: Page, auto: str):
        loc = page.locator(f'[data-automation-id="{auto}"]:visible').first
        return loc if loc.count() else None

    @staticmethod
    def _on_workday(page: Page) -> None:
        """The email, password and activation link are for Workday only, not for the other allowed sites."""
        url = page.evaluate("() => location.href")
        if sites.system_of(url) != "workday":
            raise Blocked(sites.refusal(url))

    def handle_auth(self, page: Page, snap: Snapshot, ctx) -> bool:
        """Sign in to the account the applicant made. Whenever Workday asks to verify the email address, open the
        activation link from its email and sign in again. With no account there, create one if they allowed it, else stop."""
        if not self._auth_page(page):
            return False
        if ctx.mode != "submit" and not ctx.accounts_in_dry_run:
            raise Blocked("Dry run stopped at the Workday sign-in page (dry runs don't sign in by default)")
        if ctx.credentials is None:
            raise Blocked("Workday needs an account: no email / password found in credentials.txt")
        email_addr, password = ctx.credentials
        ctx.workday_auth_attempts += 1
        if ctx.workday_auth_attempts > 3:
            raise Blocked("Workday sign-in failed several times; sign in by hand, then run this job again")

        def fill(auto, value):
            if (loc := self._visible(page, auto)):
                self._on_workday(page)  # right before each value: this types the password
                loc.fill(value)

        def press(auto):
            self._on_workday(page)
            page.locator(f'[data-automation-id="{auto}"]').first.click(force=True)
            settle(page, 3500)

        if (btn := page.locator('button:has-text("Sign in with email"):visible').first).count():
            btn.click()  # newer tenants show Apple / Google / email choices first
            settle(page, 1500)

        # the site may open on its "create account" form: go to "sign in"
        if self._visible(page, "createAccountSubmitButton") and (link := self._visible(page, "signInLink")):
            link.click()
            settle(page, 1500)
        if self._visible(page, "signInSubmitButton"):
            ctx.workday_signin_tried = True
            fill("email", email_addr)
            fill("password", password)
            press("signInSubmitButton")
            if not self._auth_page(page):
                return True  # signed in
            if self._NEEDS_VERIFY.search(page.locator("body").inner_text()[:4000]):
                self._verify_via_email(page, ctx)  # account made earlier, never activated
                return True
            if not (link := self._visible(page, "createAccountLink")):
                return True  # still loading, perhaps: the next pass tries again, a few times at most
            if ctx.workday_account_created and ctx.mailbox is not None and not getattr(ctx, "workday_verified", False):
                self._verify_via_email(page, ctx)   # many sites say "wrong password" until the address is confirmed; the password isn't tried again before that
                return True
            if ctx.workday_account_created:
                raise Blocked("The new Workday account was made, but signing in to it failed; sign in by hand, then run this job again")
            if not ctx.create_accounts:
                raise Blocked(self.NO_ACCOUNT)
            link.click()
            settle(page, 1500)
        if self._visible(page, "createAccountSubmitButton"):
            if not ctx.create_accounts or ctx.workday_account_created:
                raise Blocked(self.NO_ACCOUNT)
            self._create_account(page, ctx, fill, press)
        return True

    def _create_account(self, page: Page, ctx, fill, press) -> None:
        """Once per job. Whatever the site answers other than a new account stops the job: no other password is tried."""
        email_addr, password = ctx.credentials
        fill("email", email_addr)
        fill("password", password)
        fill("verifyPassword", password)
        box = page.locator('[data-automation-id="createAccountCheckbox"]').first   # the account's own terms, nothing else
        if box.count() and not box.is_checked():
            self._on_workday(page)
            box.check(force=True)
        ctx.workday_account_created = True
        press("createAccountSubmitButton")
        for _ in range(8):   # some sites sign the new account straight in, a few seconds later
            if not self._auth_page(page):
                break
            text = page.locator("body").inner_text()[:4000]
            if self._EXISTS.search(text):
                raise Blocked("This Workday site already has an account for your email, with another password: sign in by "
                              "hand and change it, then run this job again")
            if verify := self._NEEDS_VERIFY.search(text):
                self._verify_via_email(page, ctx)
            if verify or not self._visible(page, "createAccountSubmitButton"):
                break   # back on the sign-in form: the next pass signs in
            page.wait_for_timeout(1000)
        else:
            raise Blocked("Workday didn't accept the new account; the password may not meet this company's rules. Create the "
                          "account by hand, then run this job again")
        log.info("   Created a Workday account at %s", urlsplit(page.url).netloc)

    def _verify_via_email(self, page: Page, ctx) -> None:
        """Open the /activate/ link Workday emailed for this site, then come back to the sign-in page."""
        if ctx.mailbox is None:
            raise Blocked("The Workday account needs email verification: set GMAIL_APP_PASSWORD in .env (see README)")
        self._on_workday(page)
        host = urlsplit(page.url).netloc
        tenant = host.split(".")[0]
        # Activation links are valid for 24 h, so an account made on an earlier day can use an older email.
        day_ago = datetime.now(timezone.utc) - timedelta(hours=23)
        pattern = re.compile(rf"(https://{re.escape(host)}/[^\s\"'<>]*?/activate/[^\s\"'<>]+)")
        log.info("   Workday (%s) needs email verification, waiting for the message...", tenant)
        link = ctx.mailbox.wait_for("workday", pattern, day_ago, timeout=180,
                                    domains=("myworkday.com", "workday.com", "myworkdayjobs.com"))
        if not link:
            raise Blocked(f"The Workday ({tenant}) verification email didn't arrive within a few minutes; verify by hand, then apply")
        sites.go(page, htmllib.unescape(link))
        settle(page, 4000)
        ctx.workday_verified = True
        # The link redirects back to the application; Workday then asks to sign in with the now-active account.
        if (sign_in := self._visible(page, "signInLink")):
            sign_in.click()
            settle(page, 1500)

    def next_button(self, snap: Snapshot) -> dict | None:
        footer = [b for b in snap.buttons if b.get("auto") == "pageFooterNextButton"]
        if footer:  # the step's own button: if it says something else, nothing else on the page is "Next" either
            return footer[0] if self._is_next(footer[0]) else None
        return super().next_button(snap)

    def submit_button(self, snap: Snapshot) -> dict | None:
        return next((b for b in snap.buttons if b.get("auto") == "pageFooterNextButton" and self.SUBMIT.match(b["text"])), None)


ADAPTERS = {a.name: a for a in (Greenhouse(), Lever(), Ashby(), Workday())}


def adapter_for(ats: str) -> Adapter:
    return ADAPTERS.get(ats) or Adapter()
