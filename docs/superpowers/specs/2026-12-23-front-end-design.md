# Front end: design

**Asked for by the owner, 2026-12-23**, as the milestone before anything else: one place to see everything. All jobs with their links, held jobs, what was submitted automatically, tests, project progress, resumes, essay questions, and a form to change the Gmail and Workday email and passwords.

`uv run jobagent ui` starts it and opens the browser. It replaces the online review page and the planned Google Sheet for use at this computer. Pausing from a phone (phase 5) stays separate.

## Approaches
| Approach | For | Against |
|---|---|---|
| **Local web page served by the program (chosen)** | Private; no new packages; can use the program's own checks | Only on this computer |
| Online page (like the review page) | Works on a phone | Resumes, answers and passwords must not leave this computer |
| Desktop app | Own window | New packages, more to maintain |

## Not in it
- No button submits an application or changes `applying.mode`. The strongest action is a dry run of one job.
- Saved passwords are never sent to the page. It only learns whether one is set.

## Files
```
src/jobagent/ui/__init__.py    empty
src/jobagent/ui/server.py      HTTP, security, routing. Knows no SQL
src/jobagent/ui/data.py        everything the pages read, plus question and mark actions
src/jobagent/ui/accounts.py    reading and saving the Gmail and Workday settings
src/jobagent/ui/runs.py        one background run at a time: a dry run, or the code tests
src/jobagent/ui/static/        index.html, style.css, app.js (no libraries, no build step, nothing from the network)
```

## Security
- Listens on `127.0.0.1` only. The Host header must be exactly `127.0.0.1:<port>`; anything else is 403 (stops DNS rebinding).
- Each start makes a random key. The browser opens `/?key=...`, which sets an HttpOnly, SameSite=Strict cookie and redirects to `/`. Every other request needs the cookie (compared with `hmac.compare_digest`), static files too.
- A POST also needs `Origin: http://127.0.0.1:<port>`, `Content-Type: application/json`, the header `X-Help-Wanted: 1`, and at most 64 KB.
- Every response: `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, and the CSP `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`. So no inline scripts, styles or style attributes.
- Requests name things by ID or key, never by path. Resumes go through `resume.source(key)`. A screenshot is number n of attempt a, must resolve inside `data/screenshots` and end in `.png`.
- Job text is untrusted. The page only uses `textContent`, and links only `https:` and `http:` addresses, with `rel="noopener noreferrer"`.
- Request bodies are never logged. No error message contains a submitted value.
- Errors are `{"error": "plain sentence"}` with 400, 403, 404, 409 or 500.

## Data format
`job` everywhere below:
```
{id, company, title, url, system, locations: [str], posted: "YYYY-MM-DD" or "", stage, reason, resume, fit: int or null,
 group: "ready"|"held"|"submitted"|"unscreened"|"dropped", status: "short plain words",
 how: "automatic"|"by_hand"|"", last: {at, mode, status} or null}
```
`group` comes from the stage and the latest attempt:
- submitted: stage `applied`. `how` is "automatic" if an attempt has mode `submit` and status `submitted`, else "by_hand"
- held: stage `manual`, `unsure`, `blocked`, `failed`; stage `skip` with an ESSAY, ESSAY_NO_AI or COVER_LETTER reason; stage `eligible` where the latest attempt is an essay or cover letter skip, or `needs_approval` with a question still waiting
- ready: any other `eligible` job that is still active
- unscreened: `new`, `pending`, `error`
- dropped: everything else

| Request | Answer |
|---|---|
| `GET /api/overview` | `{counts: {found, open, ready, held, submitted, automatic, by_hand, unscreened, dropped}, held: [{kind, title, count}], questions: int, recent: [{at, job, mode, status, reason}] (12), run: {mode, term, max_age_days, essays, max_per_day, model}, last_fetch}` |
| `GET /api/jobs?group=&system=&q=&page=1` | `{total, page, pages, systems: [str], jobs: [job]}`, 100 a page, newest first; empty `group` means all; `q` matches company, title or location |
| `GET /api/job?id=` | `{job, attempts: [{id, at, mode, status, reason, answers: [{label, value, basis, error}], screenshots: int, final_url}], questions: [question]}`, newest attempt first |
| `GET /api/held` | `{groups: [{kind, title, explain, jobs: [job]}]}`; kinds `questions`, `essay`, `check_inbox` (reason AFTER_CLICK), `unsure`, `cover_letter`, `manual` |
| `GET /api/submissions` | `{automatic: [item], by_hand: [item], unclear: [item]}`, item = `{job, at, attempt_id or null}` |
| `GET /api/questions` | `{questions: [question], essays: [{job, questions: [str]}]}` |
| `GET /api/tests` | `{dry_runs: [{attempt_id, job, at, status, reason, answers: int, errors: int, screenshots: int}] (latest per job), totals: {status: int}, code: {state: "never"|"running"|"passed"|"failed", at, passed, failed, seconds, summary}}` |
| `GET /api/resumes` | `{types: [{key, file, exists, size, modified, parsed: "ready"|"outdated"|"missing", jobs: int, fallback: bool, problem}], tailored: [same, plus job or null]}` |
| `GET /api/progress` | `{available: bool, phases: [{number, name, goal, status}], requirements: {done, total}, todo: [str], recent: [{description, date}]}` |
| `GET /api/settings` | `{workday: {email, password_set, create_accounts}, gmail: {address, password_set}}` |
| `GET /api/run` | `{running, kind: "dry_run"|"code_tests"|"", title, started, exit: int or null, log: [last 40 lines]}` |
| `GET /files/resume?key=` | the PDF, inline |
| `GET /files/screenshot?attempt=&n=` | the PNG |
| `POST /api/question` | `{id, action: "approve"|"skip", value, scope}` → `{ok: true}` |
| `POST /api/mark` | `{id, decision: "apply"|"next"|"skip"|"applied"}` → `{ok: true}` |
| `POST /api/settings/workday` | `{email, password (left out = keep), create_accounts: bool}` → the settings |
| `POST /api/settings/gmail` | `{address, password (left out = keep)}` → the settings |
| `POST /api/settings/gmail/test` | `{}` → `{ok: bool, message}` |
| `POST /api/dry-run` | `{id, show: bool}` → `{ok: true}`, 409 if a run is going |
| `POST /api/code-tests` | `{}` → `{ok: true}`, 409 if a run is going |

`question` = `{id, company, jobs: [{job_id, title}], label, kind, options: [str], scopes: ["general"|"company"|"job"], suggestion, source, legal: bool}`. The value to send back is a string, a list for `checkbox` with options, and "yes" or "no" for `checkbox_single`. Legal questions show the saved answer as a suggestion but are never preselected.

## Look
The name is the brief: a "Help Wanted" sign and the classified ads. The name is in a soft, rounded font at normal weight, warm white on a charcoal bar (owner, 2026-12-23: friendlier, not red or bold). Everything else is a plain working tool: white page, black text, dense tables with hairline rules, like ad columns. Red is kept for things that need the owner; submitted is marked in a dark green word, not a pill. System fonts only (`"Nimbus Sans Narrow", "Arial Narrow", "Liberation Sans Narrow"` for headings, `Comfortaa` or the computer's rounded font for the name; Helvetica or Arial for text). Follows the computer's light or dark setting. No gradients, no shadows, no icons, no emoji, no rows of number cards. Works from 380 px wide up, and by keyboard.
