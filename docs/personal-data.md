# Where personal details live

Every place that holds, or can hold, personal details, and what kind. No real values are written here. Git ignores every path in the first table, and `Help-Wanted/tests/test_personal_data.py` checks that.

## On your computer, never in git

Paths are from the top of the project.

| Path | What it contains | How it gets there |
|---|---|---|
| `Help-Wanted/.env` | Gmail address and app password | You type it, in the file or in `jobagent ui` |
| `Help-Wanted/credentials.txt` | The one email and password for all Workday sites, as plain text | `jobagent setup --workday` or `jobagent ui`; typing is hidden |
| `Help-Wanted/config/profile.yaml` | Name, address, phone, email, links, schools, degrees, dates, GPA, work authorization, citizenship, clearance, self-identification, standard answers | `jobagent setup` |
| `Help-Wanted/config/answers.yaml` | Your saved answers to common questions, legal ones included | `jobagent setup` |
| `Help-Wanted/config/settings.yaml` | Your time zone, resume types and blocked companies | You, from the example file |
| `Help-Wanted/config/resumes/` | Your resumes as structured text: jobs, clubs, projects, schools | `jobagent` reads your PDFs |
| `Help-Wanted/materials/` | Resume and transcript files | You |
| `Help-Wanted/graphify-out/` | A map of the code (graphify), no private files | Only if you made one |
| `Help-Wanted/data/jobagent.db` | Jobs found, where you applied, the answers given on each form, and details from scanned emails until they are deleted | Every run |
| `Help-Wanted/data/approved.json` | Answers you approved, with the company | `jobagent ui`, `review` or `dashboard` |
| `Help-Wanted/data/pending.json` | Questions waiting for you, with suggested answers | Every run |
| `Help-Wanted/data/dashboard/` | Questions prepared for the review page | `jobagent dashboard` |
| `Help-Wanted/data/dashboard-answers.json` | Answers you gave on the review page | The review page |
| `Help-Wanted/data/ui/` | Output of runs started in the front end: companies and questions | `jobagent ui` |
| `Help-Wanted/data/classifier/` | Real form questions with the companies that ask them, their meanings, test results, and a copy of the waiting list from 2026-12-23. `sandbox/real/` (since 2026-12-24): the applicant's setup and resume as text for the local models, an answer key and answers made from them, and links to `config/` and `materials/` | Building and testing the classifier (`docs/classifier.md`) |
| `Help-Wanted/data/classifier-log.json`, `classifier-answers.json`, `classifier-marks.json` | Questions from practice runs with their company, what the classifier would have answered (your details included), and what you marked right or wrong | Dry runs with `applying.classifier: log`, the classifier's test run, and the Classifier test page |
| `Help-Wanted/data/screenshots/` | Pictures of filled forms, with everything on them | Every form |
| `Help-Wanted/data/browser-profile/` | Cookies and sign-ins of the program's browser, also in `browser-profile-1` and so on | The browser |
| `Help-Wanted/data/problems/` | Reports of applications that couldn't be finished: company, job, the form's questions and the error. Answers and contact details are blanked out, but check before sharing one | Every run |
| `Help-Wanted/data/launchd.log` | Output of scheduled runs on a Mac: companies and questions | The schedule |
| `Help-Wanted/applications.csv` | Every company and role you applied to, with the result | Every submission |
| `Help-Wanted/manual_apply.md` | Jobs left for you, with links and reasons | Every run |
| `Help-Wanted/daily_reports/` | What was sent, what needs you, and email summaries | Daily runs and `jobagent brief` |
| `Help-Wanted/reviews/` | Filled answers for you to check | Every run |
| `Help-Wanted/run_logs/` | Results of each run by company | Every run |
| `Help-Wanted/shortlists/` | Jobs that fit you, with scores | `jobagent` screening |
| `sandbox-autoapply/` | A test copy of the original program. It can hold the same kinds of files | Only if you made one |
| `.tools/` | Local tools and backups. A backup holds everything the project ever held | Only if you made one |

## Outside this folder

Git can't protect these.

| Place | What it contains |
|---|---|
| Employers' application sites | Everything you submit. Some sites also save answers while you type |
| Your Gmail account | Confirmations, codes and recruiter emails |
| The review page on claude.ai, if you use one | Employers' questions, job names and suggestions that aren't private. Never your legal, address or self-identification answers |
| `~/.claude/projects/`, if you work on this with Claude Code | Conversations and notes about you |
| The folder named in `JOBAGENT_DEBUG_DIR`, if you set it | Saved pieces of form pages |
| A file you name with `--export` or `--out` | Questions or test results. Save it in `Help-Wanted/data/` |

## In git: keep these clean

| Path | Rule |
|---|---|
| `Help-Wanted/tests/`, `Help-Wanted/scripts/` | Only the made-up applicant, Alex Rivera. Never copy a real form's exact wording, a real employer or dates from a real resume |
| `Help-Wanted/config/*.example.yaml`, `Help-Wanted/.env.example`, `Help-Wanted/credentials.example.txt` | Empty templates. Never fill these in; copy them first |
| Code comments, docs and commit messages | No company you applied to, no answer you gave, nothing about you |
| Planning notes (`.planning/`), if you keep them | They can name companies, so leave them out of anything public |

## Before you publish or push

1. `git status` shows none of the files in the first table.
2. Search the files **and the history** for your name, email, school and the companies you applied to. Deleting a line does not remove it from older commits.
3. Check the author name and email on your commits.
