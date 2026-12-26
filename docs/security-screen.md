# Security screen

Date: 2026-12-21. Spec: `docs/superpowers/specs/2026-12-21-help-wanted-design.md`.

**Updated during phase 1, the same day.** Sections 1 to 6 describe the original commits as screened in phase 0. Fixes since then, in `Help-Wanted/`:

| Finding | State | Tested by |
|---|---|---|
| A1, A3 | **Fixed.** Only the Greenhouse, Ashby and Workday addresses in `sites.py` can be opened. The site is checked again before each fill, password, code and Submit. | `test_sites.py` |
| A2 | **Fixed.** | `test_apply_logic.py`, plus one live check: the real Gmail server was accepted and a fake one was refused before any login |
| A4 | **Fixed.** Only Ollama on this computer, or `claude -p`. Claude may fill forms, screen, run the final check and parse resumes, because those prompts no longer hold private facts (A11). Mail never goes to Claude. | `test_llm.py`, `test_modes.py`. Qwen and Gemma have answered for real; **the `claude` path has only been tested with a stand-in** |
| A7 | **Fixed.** Nothing runs while a `FILL_IN` is left. | `test_apply_logic.py` |
| A24 | **Fixed.** The build tool and its packages are pinned. | The locked install |
| A25 | **Dropped** from the copy. | |
| A34 | **Fixed.** Degrees follow the profile. If a list doesn't offer the applicant's degree, nothing is picked; a wrong degree on the page blocks Submit. | `test_degrees.py` |
| D1 | **Fixed.** `soupsieve` 4.1.4. | The locked install |

**Fixed before phase 3.** "Undone" means the rule was removed in a throwaway copy and a test failed.

| Finding | What it does now | Tested by |
|---|---|---|
| A5 | A real submission needs `applying.mode: submit` **and** `--submit`. Everything else, including `daily` and the schedule, is a dry run. | `test_modes.py` |
| A6 | Code fills facts. An approved answer is reused only for the same wording, field type and options. The model only suggests; new questions wait in `jobagent review`. No first, only or similar option is ever picked. | `test_planner.py`, `test_no_guessing.py`, `test_approvals.py`; undone |
| A8, A17, A35 | The final check needs a clear "ok", an explanation for every value on the page, the exact resume file (compared byte by byte) and a parsed resume. Anything else stops the job. Self-identification answers are compared with the applicant's own. A model's complaint is dropped only when code can disprove it from the parsed resume, or when it is about an answer the owner approved; then it goes in the review file. | `test_final_check.py`, `test_audit.py`; undone |
| A9 | An unknown resume type, or a missing or non-PDF file, stops the job. | `test_resume_types.py`; undone |
| A10, A27 | A posting that can't be read goes to "needs a look". The model can't skip a job without a ground the code can confirm. | `test_screen.py`, `test_jd.py`; undone |
| A11 | Legal, address, contact and self-identification facts are in no prompt, and a last check refuses to send one that holds them. Those questions are answered by code or by the owner. | `test_planner.py`, `test_final_check.py`; undone |
| A12 | Cookies are only rejected or closed. Terms stop the job. A plain privacy notice is accepted only if the owner said yes to that in setup. | `test_no_guessing.py` |
| A13 | After the Submit click a job is "submitted" or "unconfirmed", never "failed", and is not tried again, even when named. | `test_runner_safety.py`, `test_submit_marker.py`; undone |
| A14 | Only new wording about the application, after the click, counts as a confirmation. | `test_runner_safety.py`, `test_no_guessing.py`; undone |
| A15 | A dry run presses only a plain Next or Back button. **It still uploads the resume and types answers into the employer's page.** | `test_runner_safety.py`; undone |
| A16 | Legal questions are answered only when the wording is one the code knows. Negated, combined or unknown ones wait for the owner. Since 2026-12-23 a yes or no saved in setup is also used without asking, when every word of the question is explained by the setup question; "never worked there" holds for every company the resumes don't list (`meaning.saved`). | `test_legal.py`, `test_meaning.py`; undone |
| A18 | A limit on Submit clicks a day can be set (`applying.max_per_day`), confirmed or not; 0 submits nothing. The owner removed the default of 10 on 2026-12-23, so there is none unless it is set. | `test_runner_safety.py`, `test_modes.py`; undone |
| A19 | Codes are taken only from the site's own mail domains. A Workday account is created only if the applicant allowed it in setup (changed 2026-12-23, section 11). | `test_records.py`, `test_no_guessing.py` |
| A20 | Inbox scanning is off unless turned on, and runs only on the local model. Saved scan data is deleted once an application is confirmed as submitted (2026-12-22); the Markdown reports keep their copy. | `test_modes.py`, `test_records.py`, `test_inbox_deletion.py` |
| A21, A28 | Postings are fetched under an honest name, over https, from public addresses only, checked at every redirect. | `test_jd.py` |
| A23, A26, A29, A30 | Schedule runs the locked version. Reports and the CSV are escaped. A mail date without a time zone is read as UTC. | `test_records.py`, `test_runner_safety.py` |

**Found and fixed on the way:**
- Lever's location box took the first suggestion with the right city name, whatever the state. It now needs the same city and state.
- When a list lacked the applicant's major or degree, the final check could keep whatever the site had filled in. It now keeps it only if it is also true.

- Work entries labelled "Work Experience 3 — From" were not recognised as resume fields.
- First dry run on 10 real forms, 2026-12-21 (nothing submitted). It exposed the following, all fixed; each has a test that fails without the fix:
  - Ashby marks some required questions only in the title's CSS class, and names each box of a checkbox group separately. The program read them as optional and could leave them blank (`test_audit.py`).
  - "Any contractual restrictions on your employment?" wasn't seen as a legal question, so the model suggested an answer (`test_legal.py`).
  - A question about the applicant's home state reached the model, which suggested the wrong state (`test_planner.py`).
  - The model misread graduation windows and eligibility rules, so good jobs were skipped. Code now compares the dates and status rules (`test_screen.py`).
  - The final check took a three-question form for a review page, and the model invented fields when it was given none to check (`test_audit.py`).
- Several roles at one organization all took the first one's title and dates. They are now told apart by their order, and left for the owner when that isn't certain (`test_planner.py`; undone).
- Some PDFs were read with split words ("T ravel"), which could have ended up in forms (`test_resume_types.py`; undone).
- Three setup patterns matched inside other words: "year" and "military" both got the export-control answer as a suggestion.

**Local models, compared** with `scripts/compare_models.py` (fictional applicant, 31 questions, 7 small forms, one pass each; a small sample):

| | `qwen3.5:9b` | `gemma3:12b` |
|---|---|---|
| Right suggestion, of 18 that have one | 16 | 16 |
| Made something up, of 13 it should leave blank | 3 | 5 |
| Planted errors caught by the final check | 4 of 4 | 4 of 4 |
| False alarms on 3 correct forms | 0 | 0 |
| Seconds per call | 4 | 11 |

Qwen stays the default. Both wrote "0" or "No" for things the resume doesn't mention, so **read every suggestion marked `model` before approving it**. With Qwen, complete practice applications went through on both fake forms.

**Still open, all planned for later:** A22 (answers and screenshots are stored as plain files), A31, A32 and A33.

**Proven on real pages so far:** Greenhouse forms were filled, checked and sent, and their confirmation pages were recognised. Workday: three applications at one company were sent and confirmed on 2026-12-26; other companies' Workday forms got as far as the check before Submit. Since 2026-12-24 Ashby forms were sent too, and on 2026-12-26 the program read an emailed code and typed it in on three real Greenhouse forms.

## 1. Verdict (phase 0)

**Neither repo looks malicious, but neither is safe to use with real data yet.**

| Repo | Commit | Verdict |
|---|---|---|
| AutoApply | `e04107249c2dd04aa5cc5e39cc6398fb50e54f28` | **Blocked for real data.** Fix A1, A3 and A4 first. It can type your Workday password into a fake site. |
| ai-job-pilot | `79b1cae1b794808e993105583d901fbb9f95b933` | **Do not install or run it.** Borrow ideas only. No answer matcher is safe to copy unchanged. |

We found no hidden data collection, backdoor, disguised code or hidden instructions in what was read. The problems are missing checks. Your spec says to block on anything that sends data somewhere unexpected, and A1 to A4 and P1 do that.

**Recommendation:** go to phase 1 on these conditions:

1. Work in a private repo, with the example applicant only. No real profile, resume, password or Gmail login yet.
2. Fix A1, A3, A4 and A34, and pin the build tool (A24), before the setup interview collects real answers. A2 is already fixed in the English copy; its test must pass before Gmail is connected.
3. Fix A5 to A18 before the phase 3 dry run on real job pages.
4. Don't install the daily schedule (A5).

### Count

| | Critical | High | Medium | Low |
|---|---|---|---|---|
| AutoApply | 1 | 13 | 14 | 6 |
| ai-job-pilot | 1 | 12 | 9 | 5 |
| Dependencies | 0 | 0 | 1 | 1 |

**Severity:** *Critical* means a password, private file or computer can be taken. *High* means personal data reaches the wrong place, or a false, unapproved or duplicate application goes out. *Medium* needs another failure first, or weakens a safeguard. *Low* is minor or needs unusual conditions.

Line numbers refer to the original commits, not the English copy. Every finding was checked against the source, except those marked †, which come from an agent's reading only. Nothing was run, so effects are reasoned from the code.

## 2. AutoApply findings

### Fix before any real data

| ID | Severity | File and line | Finding | Fix |
|---|---|---|---|---|
| A1 | **Critical** | `src/jobagent/rules.py:55,69-73`; `src/jobagent/apply/adapters.py:474,592-650` | The site type is found by searching the **whole URL**. `https://evil.example/?x=.myworkdayjobs.com` counts as Workday, and the sign-in step then types your email and password with no check of the site. Job URLs come from two public lists. This applies to real submissions, or to dry runs with accounts allowed. | Compare the parsed hostname, require `https`, and check again right before every password entry. |
| A2 | **High** | `src/jobagent/apply/mail.py:39,88`; `src/jobagent/inbox.py:128,271`; `src/jobagent/onboard.py:119` | Gmail connections are encrypted but **don't check that the server is really Gmail**. `IMAP4_SSL` is called without a verified context, and Python's default here doesn't verify. Someone on the network path could capture the app password. Confirmed in the local Python 3.15 library code. | Pass `ssl.create_default_context()` in all five places. |
| A3 | **High** | `src/jobagent/apply/adapters.py:128,136-144,258-265`; `src/jobagent/rules.py:56`; `config/settings.example.yaml:21,25` | **No list of allowed sites.** Name, address, phone, demographic answers and resume go to any URL in the lists, any redirect and any "Apply" popup. The Greenhouse checks accept names such as `evilgreenhouse.io`. A real Gmail code could also be typed there (`adapters.py:296-307`). Both lists follow a moving branch. | Allow only known job-system hostnames. Recheck before each fill, upload, code entry and submit. Everything else goes to manual. |
| A4 | **High** | `.env.example:7`; `src/jobagent/config.py:57-64`; `src/jobagent/apply/answers.py:209-254,627-641`; `src/jobagent/apply/audit.py:190` | The model address defaults to **OpenAI's cloud**. Prompts hold your full facts, visa status, demographic answers and resume. A leftover `LLM_BASE_URL` in the shell overrides `.env`. | Refuse any address that isn't this computer. Send only the facts a question needs. |
| A34 | **High** | `src/jobagent/apply/answers.py:401-418`; `src/jobagent/apply/resume_fill.py:40-43`; `src/jobagent/apply/forms.py:177-180` | The author's own degree is built into the code. For any bachelor's student, "Bachelor of Engineering" is preferred over "Bachelor of Science", so the wrong degree could be reported. Missed in the first pass. | Match the exact degree in the profile. |

### Fix before the phase 3 dry run

| ID | Severity | File and line | Finding | Fix |
|---|---|---|---|---|
| A5 | **High** | `src/jobagent/cli.py:93`; `src/jobagent/daily.py:36`; `ops/com.jobagent.daily.plist:12`; `ops/install_schedule.sh:9-12` | `jobagent daily` **submits for real by default**, ignoring `applying.mode: dry_run`. The schedule runs it every day at 9:00. | Obey the setting and require an explicit `--submit`. |
| A6 | **High** | `src/jobagent/apply/answers.py:43,53-56,650-666`; `src/jobagent/apply/forms.py:138,314-319,347-352,519-521,536-540` | Guessed answers get submitted. The model ticks "I certify" and terms boxes and writes essays without approval. Unmatched fields can become "N/A", the first option or a loose match. | Unknown means stop. Legal boxes and essays need your approval. |
| A7 | **High** | `config/answers.example.yaml` (whole file); `src/jobagent/onboard.py:63-80` | Setup installs **example answers that would be sent as yours**: no convictions, yes to a background check, no non-compete, F-1/OPT status. `check` spots an unedited profile but not unedited answers. | Ship them blank and refuse to run until each is confirmed. |
| A8 | **High** | `src/jobagent/apply/audit.py:55,154,207-216,264-267` | The final check **passes when unsure**. An empty model reply counts as a pass, and the attached file is never checked. | Require an explicit pass, treat unsure as stop, and check the file name and checksum. |
| A9 | **High** | `src/jobagent/apply/runner.py:101`; `src/jobagent/resume.py:46,108`; `src/jobagent/apply/answers.py:290`; `src/jobagent/apply/adapters.py:564` | An unknown resume type **silently becomes SDE**, and a missing PDF becomes the `.docx`. Only two types exist (`resume.py:21`, `rules.py:235-243`, `cli.py:52`). | Stop on an unknown type or missing file. |
| A10 | **High** | `src/jobagent/screen.py:186-189` | A job whose description can't be read is marked eligible and **applied to without screening** for citizenship, clearance or degree. | Send it to "needs a look". |
| A11 | **High** | `src/jobagent/apply/answers.py:24-70,551-583,627-645` | Text on a job page goes into the same prompt as all your facts. One "ignore instructions" sentence is the only defence, so a hostile question could draw out private facts. Multiple-choice answers are also cached and reused at other employers. | Fewer facts per question, approval for free text, no cache across employers. |
| A12 | **High** | `src/jobagent/apply/adapters.py:50,65-73,79-110,647-649` | It clicks "I accept", "Agree" or "OK" anywhere on the page, accepts privacy dialogs and ticks Workday's account terms, even in a dry run. | Reject cookies only. Stop on terms. |
| A13 | **High** | `src/jobagent/apply/runner.py:38-39,432,440-442,568-571,627-646` | **Possible duplicates.** Some failures after the Submit click are filed as "apply by hand", without the "may already be sent" warning. An uncertain result is saved as "failed" in the CSV history. Naming a job with `--id` skips the history check. | Any result after the click that isn't a confirmation becomes "unconfirmed", which always blocks. |
| A14 | Medium | `src/jobagent/apply/adapters.py:38-41`; `src/jobagent/apply/runner.py:416-418` | "Thank you for your interest" anywhere on the page counts as proof of submission. | Require new text or a new URL after the click. |
| A15 | Medium | `src/jobagent/apply/runner.py:524-534,555-557`; `src/jobagent/apply/adapters.py:697-701` | A **dry run still sends data**: files upload while filling, and Next and Continue are clicked. A Workday button with an unexpected label counts as Next. | Tell the user, and block unknown buttons in dry runs. |
| A16 | Medium | `src/jobagent/apply/answers.py:93-110,324-329,523-543` | The work-authorization double-check skips negative and combined questions and ignores clearance and export control. | Use approved answers for exact questions. Otherwise stop. |
| A17 | Medium | `src/jobagent/apply/adapters.py:406-410`; `src/jobagent/apply/audit.py:162-171` | With no current parsed resume, the "all jobs and schools present" check expects zero entries and passes. | Refuse to submit without one. |
| A18 | Medium | `src/jobagent/daily.py:62`; `src/jobagent/apply/runner.py:675,760,816` | `--max 0` turns into the default limit. Uncertain submissions don't count toward the limit. | Treat 0 as zero and count every Submit click. |

### Fix later, or remove

| ID | Severity | File and line | Finding | Fix |
|---|---|---|---|---|
| A19 | Medium | `src/jobagent/apply/mail.py:36-60`; `src/jobagent/apply/adapters.py:667-688` | The app password can read the whole mailbox (opened read-only). Senders are matched loosely, and the Workday activation link is opened automatically, limited to the current site (see A1). | Use the separate Gmail account from the spec. Check the exact sender domain. |
| A20 | Medium | `src/jobagent/inbox.py:125-176,219-226,376-379` | Inbox scanning sends sender, subject, up to 1,500 characters and links to the model. A crafted email could put a bad link in the briefing or close a real interview reminder. | Leave inbox scanning out. |
| A21 | Medium | `src/jobagent/jd.py:151-156,247-248` | It fetches any listed URL and follows redirects, which could reach addresses on your home network. | Use the allowed-site list. |
| A22 | Medium | `src/jobagent/apply/runner.py:458-465,593-602,864-895`; `src/jobagent/apply/answers.py:581`; `src/jobagent/apply/browser.py:18-27`; `src/jobagent/onboard.py:33-38` | Answers, screenshots, sign-in cookies and `credentials.txt` are stored as plain text. Only `.env` and `credentials.txt` get restricted permissions. | Private folders, a retention limit, and 1Password. |
| A23 | Medium | `ops/com.jobagent.daily.plist:12` | The schedule runs whatever code is in the folder and may update packages first. | Use `uv run --frozen` from a screened commit. |
| A24 | Medium | `pyproject.toml:24-26` | The build tool `hatchling` isn't pinned, so an install runs its newest version. | Pin it before the first install. |
| A25 | Medium | `.claude/hooks/auto-commit.sh:9-19` | Commits every file at the end of a turn, blocking only obvious secret names. A resume in the wrong folder would be committed. It is not active and doesn't push. | Dropped from the English copy. |
| A26 | Medium | `src/jobagent/report.py:21-22,66-67,115,144-151`; `src/jobagent/apply/runner.py:877-882` | Job titles and URLs go into Markdown reports unescaped, so a listing could insert links or text aimed at an agent reading them. | Escape text and allow only `https` links. |
| A27 | Medium | `src/jobagent/screen.py:209-222` | Eligibility rests on the model's reading of untrusted job text. | Add fixed keyword checks. |
| A28 | Low | `src/jobagent/http.py:10-14` | Page fetches pretend to be Chrome on a Mac. | Use an honest client name. |
| A29 | Low | `src/jobagent/apply/mail.py:48-52` | An email with no time zone in its date would crash the wait for a code. | Assume UTC. |
| A30 | Low | `src/jobagent/history.py:60-68` | Company and title are written to the CSV as is, so a spreadsheet could run them as formulas. | Prefix risky values. |
| A31 | Low | `src/jobagent/config.py:59`; `src/jobagent/apply/mail.py:33`; `src/jobagent/llm.py:126`; `src/jobagent/apply/runner.py:242,344` | Secrets are shared with child processes such as the browser. Some answers reach the logs. | Pass secrets directly and redact logs. |
| A32 | Low | `src/jobagent/apply/extract.js:10-13` | It reuses an ID the page may have set, so a page could misdirect clicks on itself. | Always overwrite the ID. |
| A33 | Low | `src/jobagent/apply/forms.py:372-384` | Saves page HTML to disk, only if `JOBAGENT_DEBUG_DIR` is set. | Remove it. |

### Worth keeping

- It records "submitting" before the click and never refills after it (`runner.py:388-408,560-567,606-624`).
- Email is opened read-only, and there is no code to send or delete it.
- `extract.js` makes no network calls.
- There is no `eval`, `exec` or shell command in the Python source. Database values are passed safely.

## 3. ai-job-pilot findings

Your plan borrows logic from `hard_patterns.py`, `templates.py`, `map.py` and `fill.py`. Each has problems that would put false answers on applications.

| ID | Severity | File and line | Finding |
|---|---|---|---|
| P1 | **Critical** | `map.py:564-583`; `fill.py:898-902`; `hard_patterns.py:651-658`; `common.py:55-62,116-131` | The model can choose **any file to upload**, such as a private key. With a remote browser, that path also goes unquoted into a remote shell, so it could run commands. |
| P2 | **High** | `map.py:515-533` | Fields the rules chose to skip for a missing fact go to the model, which may invent an answer. |
| P3 | **High** | `map.py:91-97` | The "never let the model decide" list misses convictions, citizenship, non-compete and export control. |
| P4 | **High** | `templates.py:661-675,717-720`; `map.py:135-138` | Sponsorship set to **"No" is answered "Yes"** on lists. "Do not require sponsorship" is also read as needing it. |
| P5 | **High** | `templates.py:65-90,959-968`; `map.py:115` | "Authorized to work **without visa sponsorship**?" gets past the exclusion and can be answered "Yes" for someone who needs it. |
| P6 | **High** | `templates.py:116-146,692-723`; `map.py:657-664` | Almost any text in the work-status field, such as "pending", counts as authorized. "Yes" can also match the first longer option starting with "Yes". |
| P7 | **High** | `templates.py:356-362,610-617,183-194`; `map.py:154-206` | "Yes, I worked here before" can turn into "No", and a veteran can become "not a veteran". "Have you ever worked with Kubernetes?" is treated as a past-employer question. |
| P8 | **High** | `templates.py:404-421,442-446,505-513` | The author's own facts are hard-coded: 8 years of experience, BS Computer Science, graduated 2021. |
| P9 | **High** | `templates.py:1000-1003`; `modal_common.py:59-92`; `facts.example.json:2` | Says **"No" to having used AI**, which would be false here. |
| P10 | **High** | `templates.py:982-997,726-738,975-980` | Fixed "No" to military and referral questions, and automatic consent to most acknowledgements. |
| P11 | **High** | `fill.py:614-624,226-227,447-451,969-1012`; `hard_patterns.py:30-40` | The read-back check is too loose. "Male" matches "female", an expected "No" matches "not-found", and a click counts as verified even if nothing changed. |
| P12 | **High** | `batch_apply.py:141-168`; `ats_fill.py:144-145`; `submit_only.py:17-28` | Batch mode can submit a form that failed its own checks, after one "y". |
| P13 | **High** | `fill.py:1030,1108`; `AGENTS.md:64` | Submitting is the default unless `--no-submit` is given. |
| P14 | Medium | `fill.py:983-998`; `hard_patterns.py:590-632` | Any attached file passes. If no resume field is found, the first file box is used. |
| P15 | Medium | `verify.py:35-58` | The model alone can declare an application confirmed. |
| P16 | Medium | `map.py:553-557`; `model.py:33-35,105-110` | The whole facts file goes to the model address, which can be any host. |
| P17 | Medium | `AGENTS.md:41`; `SKILL.md:39`; `README.md:54`; `docs/multi-machine.md:16,23` | Setup opens Chrome's control port with `--remote-allow-origins='*'`. Any local program could control that browser. |
| P18 | Medium | `launch_browsers.py:124` | `--password-store=basic` weakens protection of saved passwords and cookies. |
| P19 | Medium | `templates.py:99-111`; `facts.example.json` | Falls back silently to example facts, including "US citizen" and "no disability". |
| P20 | Medium | `SKILL.md:28-30`; `docs/agent-setup.md:25-52` | Tells an agent to install the latest unscreened code and add a permanent skill. Not followed. |
| P21 | Medium | `templates.py:836-880,1009-1010` | A referrer's or manager's name can be filled with yours, and signature boxes are signed for you. |
| P22 | Medium | `map.py:273-283` | Loose key matching can put an answer in the wrong field. |
| P23 | Low | `dist/jobpilot-0.1.0*` | Old built packages that differ from the source. Every Python file in the wheel matches an earlier commit. Never install them. |
| P24 | Low | `common.py:31,76-87`; `fill.py:1054-1056`; `ats_fill.py:92`; `tracker.py:198-199` | Uses shared `/tmp` folders for code, answers and screenshots. |
| P25 | Low | `set_select.py:14-42` | Builds page scripts from text without proper escaping. |
| P26 | Low | `application_progress.py:133-141` | An optional mode runs a Gmail script from outside the repo, which was not screened. |
| P27 | Low | `prompts/*.log`; `docs/audits/`† | Development logs contain the author's usernames and text aimed at agents. Ignored. |

**Safe to borrow as ideas:** the "any mismatch blocks submit" structure (`fill.py:62-78`), the list of legal phrases as a stop list, and field grouping. Rewrite option matching as exact matches with an approved alias list. Write the work-authorization, sponsorship, experience and education rules from scratch.

## 4. Where your data goes (AutoApply)

| Data | Goes to | Finding |
|---|---|---|
| Workday email and password | The sign-in form on whatever page is open | A1 |
| Gmail app password | `imap.gmail.com`, server not verified | A2 |
| Name, contact, address, demographics, visa status | The job page and the model address | A3, A4, A11 |
| Resume and transcript | The job page. Resume text also goes to the model. | A3, A4 |
| Email codes and links | Code: the open page. Link: opened in the browser. | A3, A19 |
| Recruiting email text | The model address and local database | A20 |
| Answers and screenshots | Local files only | A22 |

**Addresses AutoApply can contact**
- **Mail and model:** `imap.gmail.com` and the `LLM_BASE_URL` host.
- **Job lists:** `raw.githubusercontent.com`.
- **Job systems:** Greenhouse, Lever, Ashby, Workday, SmartRecruiters, Oracle, Workable, BambooHR and Dover.
- **Anything else:** any URL in a job list (A3).

**ai-job-pilot** contacts the job page, the model address (local by default) and Chrome's control port. It can also use SSH, Notion or Google Sheets if set up.

## 5. Inventory

| Check | AutoApply (55 files) | ai-job-pilot (124 files) |
|---|---|---|
| Shell commands | None in Python. Three scripts in `ops/` and `.claude/`. | `ssh`, `scp`, Chrome, `espeak`, `pdftotext`, Windows `schtasks` |
| Binary files | None | Two old packages in `dist/` (P23) |
| Encoded text | None | Base64 to pass page scripts, readable in source |
| Hidden characters | Three intentional markers in `tests/test_sources.py:46,60,70` | None |
| Real secrets | None found | None found |
| Symlinks | None | None |
| Text aimed at agents | `AGENTS.md`, `CLAUDE.md` | `AGENTS.md`, `SKILL.md`, `docs/agent-setup.md`, logs |

The agent files were read as untrusted text and not followed. AutoApply's `AGENTS.md:27` tells an agent to run the tests before and after every change.

## 6. Dependencies (AutoApply `uv.lock`)

- All 35 locked packages come from PyPI. Every locked hash matches PyPI, and none were withdrawn.
- **Look-alike names:** `httpx2` and `httpcore2` resemble `httpx`, but PyPI lists the pydantic organization as owner, and `openai` 3.41.0 requires `httpx2`. `httpx2-jsfetch` has little public history, but doesn't install on Linux or Mac.

| ID | Severity | Location | Finding | Fix |
|---|---|---|---|---|
| D1 | Medium | `uv.lock`, `soupsieve` 2.10 and 3.0.4 | Known problems: CVE-2026-126190 (both versions), plus CVE-2026-126191 and CVE-2026-126193 (2.10). AutoApply doesn't appear to call the affected feature. | Use Python 3.11.5 or later and `soupsieve` 4.0.0 or later. |
| D2 | Low | ai-job-pilot `pyproject.toml` | `fpdf2` isn't pinned. | Not needed if nothing is installed. |

The lookups sent only public package names and versions to PyPI and OSV.

## 7. English conversion

The English version is in `Help-Wanted/`, uncommitted. The original checkout is unchanged. ai-job-pilot had no Chinese text.

- **No Chinese characters remain** in code, messages, comments, settings or tests. The model prompts that asked for Chinese now ask for English.
- **Checks no longer depend on wording.** The new file `src/jobagent/reasons.py` holds codes such as `AFTER_CLICK` and `NO_OPTION`, and the code looks for those. This covers `runner.py`, `audit.py`, `report.py`, `daily.py` and `history.py`.
- **The CSV history** now has English column names and statuses. An old Chinese-language `applications.csv` would not be recognised, but you don't have one.
- **Left out on purpose:** `AGENTS.md`, `CLAUDE.md`, `.claude/` and `README.zh-CN.md`.
- **Gmail connections now check the server.** All five go through `open_gmail()` in `mail.py`, which refuses any server that can't prove it is `imap.gmail.com`.
- **No one's answers are left in the templates.** `config/profile.example.yaml` and `config/answers.example.yaml` now hold `FILL_IN`. The program stops until all are replaced, and yes/no work questions must be true or false. The old example answers moved to `tests/fixtures/answers.yaml`, where only the tests use them.
- **Small behaviour changes:** `credentials.txt` accepts only English labels, lists split only on English punctuation, and a skipped job counts as "cover letter" only if it has that code.

**How it was checked:** I compared the structure of every Python file with the original, ignoring text. Only the changes above differ. Log messages have the right number of values.

**Phase 1 ran it for the first time**, with the fictional applicant only. All tests pass. It has not opened a real job page, used a real model or submitted anything.

**Removed in phase 1:** the `openai` package and the packages only it needed, including `httpx2` and `httpcore2`.

## 8. What was not checked in phase 0

- Nothing was run. Whether a real site or model would trigger each problem is untested.
- The code inside the dependencies was not read, only their source, hashes and known problems.
- The current contents of the two public job lists were not read.
- ai-job-pilot's logs, tests and some docs were searched, not read in full.
- AutoApply's larger test files were searched by agents, and I read only parts of them.
- Playwright's browser download and `hatchling` are outside the lock file and were not screened.

**Method:** two Haiku agents did the inventory and five Sonnet agents did the reading. I then checked their claims against the source and dropped or corrected overstated ones.

## 9. Dashboard page (2026-12-21)

The review page is a private artifact, so its contents are stored on claude.ai. `dashboard.py` decides what goes there: employers' questions, suggestions that aren't private, job names and the build plan. Work authorization, export control, clearance, convictions, work history, address, age and self-identification questions are sent without any answer. Answers coming back can only answer a waiting question; a private value from the page is refused, and "use my saved answer" is saved only after a typed yes in the terminal. Tested in `test_dashboard.py`, with a rehearsal on a copy of the data.

**Fixed 2026-12-23:** "use my saved answer" could offer a saved "No" to "have you worked here before?" at a past employer, because it skipped the check the form filler makes. It now checks every resume and `other_employers`, and offers nothing if a resume can't be read. Tested in `test_dashboard.py`; the tests fail without the fix. No wrong answer had been saved or sent.

## 10. Matching questions by meaning (2026-12-21)

`meaning.py` can fill a legal question in wording nobody has approved, so it is off by default. It fills only work authorization, sponsorship, the 18-or-older question, location, relocation, on-site work, enrollment and how the job was found, from the applicant's setup, plus earlier non-legal answers. Tested in `test_meaning.py` against 59 traps such as "without sponsorship", "not authorized", other countries and conditions.

**Fixed 2026-12-22: Ashby saves answers before Submit.** Ashby's page sends each answer to its server as it is typed (`ApiSetFormValue`), seen on 2026-12-21. A dry run there submits nothing, but the employer's system may hold an unfinished draft. Our first dry runs did this. `nosend.py` now stops every request that carries form data in a dry run (tested in `test_nosend.py`, and on real Ashby pages). City and school lookups still go out. Real submission runs are not restricted.

## 11. Workday accounts with one password (2026-12-23)

The applicant chose one email and password for every Workday site. `jobagent setup --workday` asks for it without showing it, and saves it as plain text in `credentials.txt` (readable only by the applicant, ignored by git). It also asks whether the program may create accounts and accept Workday's account terms. Without a plain "yes" there, nothing is created.

- The password is typed only on a Workday address, checked right before each time.
- It signs in first. An account is created at most once per job. A refused password or an existing account stops the job, and no other password is tried.
- Only the account's own terms box is ticked.

Tested in `test_workday_account.py` on a made-up page. **Not yet tried on a real Workday site.** Known risks: one leaked password opens every account, and the file is plain text (A22). In a dry run, Workday sign-in stays off unless `--allow-accounts` is given, because Workday saves each step with the employer.

## 12. The front end (2026-12-23)

`jobagent ui` serves a page with everything on it: jobs, answers, screenshots, resumes, and a form for the Gmail and Workday passwords. The rules are in `docs/superpowers/specs/2026-12-23-front-end-design.md`, under Security. In short:

- It listens on this computer only, and every request needs a random key made at each start. Requests that come from other websites are refused.
- A saved password is never sent to the page. It only says whether one is saved.
- Nothing on it can change the submit setting. A single job can only get a dry run. Since later that day a whole real run can be started there, on the owner's request (section 14).
- Text from job pages is shown as plain text and can't run as code.

Tested in `test_ui_server.py`, `test_ui_data.py` and `test_ui_pages.py`. Known risk: any program running under your own account can already read the same files, and the front end doesn't change that. The passwords are still plain text on disk (A22).

## 13. Audit of a clone (2026-12-23)

**Fixed.** Tested in `test_meaning.py`; each test failed before the fix.

- A box about another person, such as "First name of the employee who referred you", got the applicant's own name, email or link. It now stays blank, and a required one is asked.
- After an earlier application to the same company, "Have you applied for a security clearance before?" got "Yes". Applying for a clearance, a visa or OPT no longer counts as applying to the company. The clearance question uses its own setup answer.

**Fixed later that day** (section 14). With `applying.accept_policies` on, a checkbox that joins a policy with a statement of fact ("I acknowledge the privacy policy and that I am a U.S. citizen") was ticked without comparing the fact with setup (`legal.policy_agreement`). The check before Submit didn't catch it.

## 14. Fixes after the audit (2026-12-23)

What was wrong and what happens now is in `docs/audit-2026-12-23.md`. What matters for safety:

- **Facts beside a policy.** The owner's yes to policies covers the policy only. A fact joined to it is compared with setup, before filling and again before Submit.
- **Electronic documents.** The standard "electronic record and signature disclosure" is signed with the name in the profile, on the owner's request, only with `applying.accept_policies` and only when required. A text that adds anything else (a background check, arbitration, a statement of fact) still waits. Tested in `test_audit_fixes.py`.
- **Your last word.** "Never apply" and "I applied myself" are read again in the same database step that records the click on Submit, so one can't slip in between.
- **A real run can be started from the page.** It needs the same two keys as before (`applying.mode: submit` and the choice "Real", which passes `--submit`), plus a confirmation that the server checks. All rules in section 12 apply to the new requests.
- **Stopping** never happens between the click on Submit and its result, unless "Stop at once" is chosen. Then the application is recorded as "may have been sent" and never repeated.
- **Problem reports** leave out contact details and answers. They still name companies and questions, so they stay in the git-ignored `data/`, readable only by you.

Tested with the made-up applicant and made-up pages: `test_audit_fixes.py`, `test_runs.py`, `test_ui_server.py`, `test_ui_pages.py`. Not tested on a real employer's site.

## 15. The question classifier (2026-12-23)

Off by default (`applying.classifier`). How it works and what was measured: `docs/classifier.md`. What matters for safety:

- **The model never sees or gives an answer.** It weighs a fixed list of meanings on this computer; anything outside the list is dropped. The question is untrusted text, so the worst it can do is
  steer the choice to another meaning on the list, which the word checks can still reject. The answer is always the one from setup.
- **Legal questions.** Which setup answer is asked for may now be decided with a model's help, which wasn't so before. It is asked twice, needs 70%, and the words must fit. The answer is still only what
  the owner stated, and a missing one still stops the job.
- **A legal answer needs the right claim, not only the right topic** (phase 3.4). An independent review found invented wordings that got a false legal answer, such as being asked about a *denied* work permit. The model is now also asked
  what a "Yes" would state, and can only stop the answer. Tested with stand-ins for the model, and measured with the real one on 154 trap questions.
- **Known risk.** In the third exam 17 of 213 answers weren't right, 2 of them legal. That was before the check above, which hasn't been measured on unseen companies. Of the 90 independent traps about five still got an answer that setup doesn't
  support; two of those (laid off, government contractors) are now setup questions of their own. **Turning it on for real applications isn't advised yet.**

Tested in `test_understand.py` and `test_resolve.py`. Not tested on a real employer's site.

## 16. Boxes that got the wrong name (2026-12-24)

**Fixed.** Tested in `test_planner.py`; the tests fail without the fixes. Found in a test on forms, with nothing sent.

- "First Name and Last Name" in one box got only the first name. It now gets both.
- In a block about a reference, an emergency contact or a supervisor, a plain "Full Name", "Company" or "Phone" box got the applicant's own details. Such boxes, and those around "Relationship to you", now stay blank, and a required one is asked.
