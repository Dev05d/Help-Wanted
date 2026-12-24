# Help-Wanted

A job-application agent that runs on your own computer. It pulls new North American internship postings from public GitHub lists. An LLM reads each job description against your profile. Then it fills in applications in a real browser. It can submit them, but only when you turn that on.

It answers from facts you give it, every run is a dry run unless you ask otherwise.

> The CLI messages, reports and logs are in English (converted from the original Simplified Chinese).
>
> Based on commit `e04107249c2dd04aa5cc5e39cc6398fb50e54f28` of [AutoApply](https://github.com/Maxwell-LuoJY/AutoApply), with
> changes for one user. Rules for coding agents are in `../AGENTS.md`; open problems are in `../docs/security-screen.md`.

---

## Contents

- [What it does](#what-it-does)
- [Supported application systems](#supported-application-systems)
- [Requirements](#requirements)
- [Setup](#setup)
- [Configuration files](#configuration-files)
- [Daily use](#daily-use)
- [Running it every day](#running-it-every-day)
- [Output](#output)
- [How it works](#how-it-works)
- [Limits](#limits)
- [Responsible use](#responsible-use)
- [Development](#development)
- [Credits](#credits)
- [License](#license)

## What it does

| Step | What happens |
|---|---|
| **Fetch** | Pulls the [SimplifyJobs](https://github.com/SimplifyJobs/Summer2027-Internships) and [SpeedyApply](https://github.com/speedyapply/2027-SWE-College-Jobs) internship lists and merges postings that appear in both. |
| **Rule filter** | Drops postings that are closed, outside the U.S., for another term, too old, or already applied to. Also drops postings that require citizenship (unless you are a citizen), are closed to your degree level, or come from companies on your blocklist. |
| **LLM screen** | Reads every job description against your profile: term, location, citizenship or clearance, degree level, graduation date and sponsorship. It returns *apply*, *skip* or *unsure*, plus a 0–100 fit score. |
| **Apply** | Opens the application in Playwright and reads every field. Name, contact details, links and files come straight from your files. The model may only *suggest* an answer to a new question; it waits in `jobagent review` until you approve it. |
| **Pre-submit audit** | Before Submit, it reads back what the page shows (on Workday, the whole Review page), checks identity and work-authorization answers by rule, and has the model compare the rest with your facts. If something can't be fixed, it doesn't submit. |
| **Inbox** | Off by default. With `daily.scan_inbox: true` the daily run lists assessments, interviews and to-dos from Gmail; `jobagent brief` and `jobagent inbox` scan when you run them. It never opens links from those emails. Once an application is confirmed as submitted, everything the scans saved is deleted from the database when the command ends. Reports in `daily_reports/` stay. |
| **Report** | Writes a daily report: what was submitted or filled, what needs you (links and reasons), and questions waiting for you. |

## Supported application systems

| System | Status |
|---|---|
| Greenhouse | Fills and submits. It may ask for an emailed code to confirm you are a person. **If Gmail is set up in `.env`, `apply --submit` reads that code from your inbox and types it for you.** If not, the window waits 15 minutes for you to type it. With `handover`, you always type it yourself. |
| Ashby | Fills and submits. |
| Workday | Fills and submits. Signs in with the one email and password you set with `jobagent setup --workday`. If you allowed it there, it also creates the account at each company and accepts Workday's account terms. Tried on one real site: it made the account and filled every page up to Submit. Not yet submitted for real. |
| Everything else, including Lever, Oracle and iCIMS | Never opened or filled. Listed for manual applying. |

The exact addresses are in `src/jobagent/sites.py`. The browser stops if a page redirects anywhere else.

## Requirements

- macOS or Linux. The built-in scheduler (`ops/`) uses macOS launchd; on Linux, use cron.
- [uv](https://docs.astral.sh/uv/), which also installs Python 3.11+.
- [Ollama](https://ollama.com) with a downloaded model. No other provider works, except your own Claude plan through the `claude` command. Claude never gets your address, phone, legal or self-identification answers, or your mail.
- Your resumes as text PDFs (not scans). `.docx` files are not used.
- Optional: a **Gmail** address with an [app password](https://support.google.com/accounts/answer/185833), for verification codes and confirmation emails. Leave it out if you want to type those codes yourself.
- Optional: one email and password for **Workday** sites. Use a password you use nowhere else.

## Setup

```bash
uv sync --extra dev --locked         # dependencies
uv run playwright install chromium   # browser used for applying
uv run jobagent init                 # creates config/*.yaml, .env, credentials.txt from the examples
uv run jobagent setup                # asks for every fact in plain words; stop and continue at any time
```

Then:

1. **Resumes.** The resume types are listed under `resumes:` in `config/settings.yaml`, each with a file in `materials/` (by default `Cyber.pdf`, `SWE.pdf`, `Generic.pdf`).
   - The first type whose `titles` pattern matches the job title is used; the type without `titles` covers the rest.
   - A resume tailored for one job goes in `materials/tailored/<job ID>.pdf` and replaces the type's file for that job.
   - If the right file is missing, isn't a PDF or points outside `materials/`, the job stops. Another resume is never sent instead.
2. **Profile.** `jobagent setup` fills in this file and `answers.yaml`. To do it by hand, replace every `FILL_IN` in `config/profile.yaml`: name, contact details, education (most recent first, with `level`), availability, work authorization, self-identification answers and defaults. Every comment explains how the field is used.
3. **Answers.** Go through `config/answers.yaml`. It holds regex → answer pairs for common extra questions. Replace every `FILL_IN` with your own answer, or delete the entry. Nothing runs while a `FILL_IN` is left in either file.
4. **Settings.** Check `config/settings.yaml`:
   - `term`, and the source URLs for the year you are applying in;
   - the daily caps;
   - `blocked_companies`, and `hold_companies` (companies you already applied to by hand);
   - `timezone`.
5. **Model.** Run `ollama pull` for the model named in `settings.yaml` under `llm`.
6. **Optional.**
   - Gmail: set `GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD` in `.env`.
   - Workday: run `uv run jobagent setup --workday`. It asks for one password, without showing it, and whether the program may create accounts with it. Both are saved in `credentials.txt`, which git ignores.
7. **Check:**
   ```bash
   uv run jobagent check --llm --mail   # ✅ / ⚠️ / ❌ for every part of the setup
   uv run jobagent resume parse         # required: resumes → config/resumes/*.yaml (review them)
   uv run jobagent resume parse --id <ID>   # the same for one tailored resume
   ```
8. **Dry run.** Fill a couple of applications without submitting:
   ```bash
   uv run jobagent run --limit 10            # fetch + screen 10 JDs + shortlist
   uv run jobagent apply --dry-run --target 2
   ```
   Open `reviews/<date>.md` to see every field it filled and why. Screenshots are in `data/screenshots/<date>/`.

## Configuration files

| File | In git? | What it holds |
|---|---|---|
| `config/profile.yaml` | no | Your facts, including every legal answer. |
| `config/answers.yaml` | no | Fixed answers to common extra questions (regex → answer). |
| `config/settings.yaml` | no | Term, sources, resume types, caps, workers, blocklist, mode (`dry_run` / `submit`). |
| `config/resumes/*.yaml` | no | Your resumes parsed into a structured form (`jobagent resume parse`). |
| `.env` | no | Gmail app password. |
| `credentials.txt` | no | The one email and password for all Workday sites, as plain text, and whether the program may create accounts. |
| `materials/` | no | Resume and transcript files. |
| `config/*.example.yaml`, `.env.example`, `credentials.example.txt` | yes | Templates copied by `jobagent init`. |

Everything personal is git-ignored. Keep it that way if you fork the repo. [Where personal details live](../docs/personal-data.md) lists every place and what it holds.

## Daily use

```bash
uv run jobagent run                     # fetch + screen + shortlist (no browser)
uv run jobagent run --apply             # ... then fill applications (dry run)
uv run jobagent apply                   # fill forms, screenshot, stop before Submit (dry run)
uv run jobagent apply --submit          # really submit in a visible window (also needs applying.mode: submit)
uv run jobagent apply --id <ID> --headed   # one job, with the browser window visible
uv run jobagent handover --id <ID>      # REAL: fills the form in Chrome, you check it and click Submit
uv run jobagent daily                   # the full daily job, as a dry run (--submit for real; --max 0 applies to nothing)
uv run jobagent daily --resume          # go on with the last run where it stopped
uv run jobagent ui                      # open the front end in your browser; start and stop runs there
uv run jobagent problems [ID]           # what went wrong in applications that couldn't be finished
uv run jobagent review                  # answer the new questions waiting for you
uv run jobagent dashboard               # confirm and save the answers given on the dashboard page

uv run jobagent stats                   # jobs per stage
uv run jobagent show <ID>               # everything stored about one job
uv run jobagent mark <ID> apply|next|skip|applied   # decide by hand (next = first in the next run)
uv run jobagent brief                   # scan Gmail; today's confirmations and open to-dos
uv run jobagent inbox list | done <ID>  # assessments, interviews and tasks from your inbox
```

A dry run never clicks Submit, but it does open the employer's page, upload your resume and type your answers there.

**Real submission needs two keys:** `applying.mode: submit` in `config/settings.yaml` *and* `--submit` on the command. Either one alone submits nothing. There is no daily limit unless you set `applying.max_per_day`.

- **Batches.** `apply --submit` keeps going until it has submitted `applying.batch_size` applications. It runs `applying.workers` browsers in parallel and never applies to two jobs at the same company at the same time. A failed job is skipped and the next one is tried. When the queue runs dry, it screens more postings. Adjust a single run with `--target N` and `--workers N`.
- **Front end.** `jobagent ui` opens a page that only this computer can reach. It shows every job with its link, what is held and why, what was sent automatically, your resumes, essay questions, tests and progress. You can answer questions, start a dry run of one job, and change the Gmail and Workday email and passwords there. It never shows a saved password.
- **Start and stop.** "Run the program" on the front end's Home page starts a practice or a real run, with the browser window shown or hidden, and shows a live log. A real run still needs `applying.mode: submit`, and asks you first. Stop ends it at the next safe point; afterwards you can continue where it stopped or start over.
- **Problems.** Every application that couldn't be finished leaves a report on the Problems page: the step, the page, the error and what happened before. Answers and contact details are left out.
- **New questions.** They wait in the front end or in `jobagent review`; the model only suggests. The job stays queued and is tried again once its questions are answered.
- **Legal answers** (work authorization, sponsorship, citizenship, clearance, convictions, self-identification and the like) come only from you, never from the model.
- **Unconfirmed submissions.** If Submit was clicked and no success page appeared, the job is blocked and never retried. Check your inbox first.
- **Applying by hand.** After you apply to a job yourself, run `jobagent mark <ID> applied`.
- **Companies you applied to outside the agent.** Put them in `hold_companies`. Their new postings are listed for you to decide on, not applied to.

### Handing a form over

`jobagent handover --id <ID>` is for a real application that you send yourself. The program never clicks Submit in this mode.

1. A Chrome window opens and the form is filled and checked. Don't touch it until the terminal says it is ready.
2. Check every answer, correct what is wrong, and click Submit.
3. The program notices the confirmation page and records the job as submitted. What you corrected is noted too.

To leave a form, close its tab and answer `no`. Any other answer counts as "may have been sent", and the job isn't offered again until you say so. A form with a new question, an essay or a failed check isn't handed over. It works on Greenhouse and Ashby and needs Google Chrome. Ashby saves answers on its site while they are typed, even if you never submit.

## A whole run

Start and stop it by hand in the front end, or in a terminal. `uv run jobagent daily` is a dry run unless you give it both keys. It runs these steps in order:

1. Fetches new postings.
2. Screens the last 24 hours first.
3. Applies (at most `daily.max_submissions`, if you set it) while older postings are screened in the background.
4. Writes `daily_reports/YYYY-MM-DD.md`.

With `daily.scan_inbox: true` it also scans your inbox before and after, and the report starts with the inbox briefing.

If a run was stopped or cut off, `--resume` continues it: finished applications are left alone, and an unfinished one is filled again from a clean form.

If you would rather have a schedule, there are two ways:

- **macOS launchd.** `ops/install_schedule.sh` runs it at 9:00 every day; `ops/uninstall_schedule.sh` removes the schedule. The log is written to `data/launchd.log`.
- **A scheduled task in your agent harness.** For example, a daily task in the Claude Code desktop app runs `uv run jobagent daily` and posts the report's manual-apply links in a new chat.

Two apply runs never overlap (`data/apply.lock`).

## Output

| Path | Content |
|---|---|
| `shortlists/YYYY-MM-DD.md` | Jobs ready to apply to, jobs that need your decision, and jobs whose JD couldn't be read. |
| `reviews/YYYY-MM-DD.md` | Every application or dry run: each field, the value filled, where it came from, and the audit result. |
| `run_logs/YYYY-MM-DD.md` | Run summary and what needs you. |
| `daily_reports/` | Daily report and inbox briefing. |
| `manual_apply.md` | Every job the agent could not finish, with a link and the reason. |
| `applications.csv` | Append-only record of submissions, failures and skips. |
| `data/` | SQLite database, screenshots, browser profiles (your career-site sign-ins), logs. |

## How it works

```
sources/ (Simplify, SpeedyApply) ─▶ rules.py (hard filters) ─▶ screen.py (LLM: eligibility + fit)
        ─▶ apply/runner.py ─▶ adapters.py (Greenhouse / Ashby / Workday; sites.py decides what may be opened)
                            ├─ forms.py + extract.js   read and fill every field
                            ├─ answers.py              profile facts → rules → LLM, with safety checks
                            ├─ audit.py                read back the page, rules + LLM judge, before Submit
                            └─ mail.py                 Gmail codes, activation links, confirmations
        ─▶ report.py / daily.py (shortlists, reviews, manual list, daily report)   inbox.py (recruiting emails)
```

- **Applications stop without submitting when:**
  - a cover letter or a no-AI essay is required;
  - a required question has no answer from your files or your approvals;
  - the right resume file is missing or hasn't been parsed;
  - a work-authorization answer contradicts your profile;
  - the page shows an access-denied page;
  - the site needs a login that isn't supported.
- **Only confirmed submissions count.** A job is recorded as submitted only after a success page. Anything less is "unconfirmed" and is never retried automatically, so nothing is submitted twice.
- **The local model is the bottleneck.** It answers one request at a time.

## Limits

- It is tuned for **U.S. internships** (Summer 2027 lists by default). For another season or year, change `term` and the two source URLs in `settings.yaml`.
- It assumes a U.S. address and phone number. Its degree rules cover Bachelor's, Master's and PhD students.
- The resume is chosen by job title only; check the `titles` patterns against your shortlist.
- Every site not on the allowed list still needs you.
- The LLM can be wrong. The audit catches most mistakes, but read `reviews/` in your first runs.
- CLI output and reports are in English.

## Responsible use

Every application this tool submits is sent in your name, and you are responsible for it. Before switching to `submit`:

- Check your profile and answers carefully.
- Read the dry-run reviews.
- Keep the daily caps reasonable.
- Respect each site's terms.

## Development

```bash
uv run pytest -q
```

Tests run against a fictional applicant in a temporary `JOBAGENT_HOME` (`tests/conftest.py`), so they never touch your config or data. Code lives in `src/jobagent/`.

## Credits

- **[AutoApply](https://github.com/Maxwell-LuoJY/AutoApply)** by Maxwell Luo ([@Maxwell-LuoJY](https://github.com/Maxwell-LuoJY)), MIT license. This project is built on its code, translated to English and changed.
- **[ai-job-pilot](https://github.com/summitsingh/ai-job-pilot)** by [@summitsingh](https://github.com/summitsingh), MIT license. A source of ideas, such as stopping when anything on a form doesn't match. None of its code is used here.

Neither author is involved in this version.

## License

[MIT](LICENSE) © 2026 Maxwell Luo
