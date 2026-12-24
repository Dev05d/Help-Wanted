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
- No button changes `applying.mode`. A single job's button only makes a dry run. Changed by the owner on 2026-12-23: the program is started and stopped by hand here, so "Run the program" can also make a real run. It needs `applying.mode: submit`, the choice "Real" and a confirmation each time (see "Running the program").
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

## Running the program (owner, 2026-12-23)
The owner: no scheduled run for now, but a start and stop button, a choice to see or hide the browser, a live log, and a stop that remembers which applications were finished.

- **Start** runs `jobagent daily`: practice (nothing is sent) or real.
- **Stop** writes the run's process ID to `data/stop-run`. The run looks at it before every page, field and Submit, and ends there. After a click on Submit it first waits for the result. "Stop at once" ends the process.
- **Continue** goes on with the same run: finished applications are left alone; one that was begun but not finished is filled again from a clean form, first. **Start over** takes the whole queue again. A submitted application is never sent twice either way.
- The tables `runs` and `run_jobs` hold this. An application is finished or not finished, nothing in between. A run that is "running" while nobody holds `data/apply.lock` was cut off, and can be continued too.
- The browser is shown or hidden for a whole run. To change it: stop, then continue.
- **Problems** lists a report for every application that couldn't be finished (`data/problems/`): the step, the page's questions, the error and the steps before it, without answers or contact details.

| Request | Answer |
|---|---|
| `GET /api/run` | as above, plus `stopping` and `last: {state, mode, started, ended, target, finished, unfinished, counted}`; a run shows its last 200 log lines |
| `POST /api/run/start` | `{mode: "practice"|"real", show, resume, most, confirm}`; a real one needs `confirm: true` |
| `POST /api/run/stop` | `{force}` |
| `GET /api/problems`, `GET /api/problem?id=` | the reports; one report also as plain text |

## Look and use (second version, 2026-12-23)
The owner found the first version stern: "make the UI nicer to look at and more intuitive", after asking for a friendlier name that isn't red or bold.

**Idea:** a tidy noticeboard. Calm grey-blue page, white panels, dark blue-grey text, and one marigold accent, the colour of a paper note, for the next thing to do. Green means sent. Red is only for errors. Rounded font for the name and headings, a plain readable one for text, sentence case everywhere, nothing in capitals. Panels have a thin border and no shadow. No gradients, no emoji, no icons that need guessing. Light and dark.

**How it works for the person using it:**
- Every page starts with one sentence that says what it is for, and has one clear main button at most.
- The side menu shows counts, so what needs the owner is visible from everywhere. On a phone it is behind a Menu button.
- A job looks the same in every list: title, company and place, how long ago it was posted, and a status in plain words. The whole title is the link; the posting link is always at the same place.
- Questions come one at a time, with how many are left. Legal ones are marked and never filled in ahead.
- Long reasons, old attempts and technical details are folded away until asked for.
- Anything that can't be undone, or could send something twice, asks first.

| Menu | Address | Holds |
|---|---|---|
| Home | `#/home` | What needs the owner, where the jobs stand, what happened lately |
| Needs you | `#/needs?tab=` `questions`, `check_inbox`, `unsure`, `cover_letter`, `manual` | Everything held, by kind |
| Essays | `#/essays` | Jobs whose form asks for an essay, apart from what needs the owner |
| All jobs | `#/jobs?group=&system=&q=&sort=&page=`, `#/job/ID` | Search, tabs with counts, one page per job |
| Sent | `#/sent` | Automatic, by the owner, unclear |
| Resumes, Tests, Progress, Settings | `#/resumes`, `#/tests`, `#/progress`, `#/settings` | As before |

Old addresses (`overview`, `held`, `questions`, `submitted`) lead to the new ones.

**Files:** `core.js` (building blocks, requests, the running job), `app.js` (menu and addresses), and one module per page: `home.js`, `needs.js`, `jobs.js`, `job.js`, `sent.js`, `resumes.js`, `tests.js`, `progress.js`, `settings.js`. Still no libraries and nothing from the network.

**Added to the data:** each `job` has `kind` (the held kind, or ""). `GET /api/jobs` takes `sort` (`newest` or `fit`) and answers `groups: {ready, held, essay, submitted, unscreened, dropped, all}`, the count per tab for the same search and system.
