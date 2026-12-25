# The question classifier

How the program works out what a form question means when no rule knows it, how it was built, and what it got right and wrong. The numbers below
up to "How we got here" are from 2026-12-23, those of the finished version from 2026-12-24. Real form wordings and the owner's answers are not in this file.

## How it works

Setting `applying.classifier`: `true` answers by itself, `log` only writes open questions down (see "Log-only mode"), `false` is off. It needs Ollama 0.40.9 or later, the decision
model (`llm.sort_model`, `ollama pull d3:4b`), the local reading model (`llm.ollama_model`), `embeddinggemma:300m`, and the trained classifier's two private files
`data/classifier/own.json` and `own.f32`. Without those files the older, simpler version runs (topic by the decision model alone, setup's answer, claim check).

1. **Rules first.** Name, contact, saved approvals, the legal rules and `meaning.py` run as before. Only a *required* question none of them can answer goes further. Essays never do: a form with one, required or optional, is left to the owner.
2. **What is asked?** (`decide.py`) Two votes, half each: a small classifier trained on about 8,000 labelled questions, and the decision model, which picks from a shortlist of the
   146 known topics. Neither sees a fact about the owner at this step.
3. **Setup answers.** Topics that lead to the same answer count together: two likely meanings with one answer leave nothing unclear. `resolve.py` turns the topic into the answer the owner gave in setup, for exactly this field. No fact, no answer.
4. **A judge checks it.** The decision model gets the facts, the question and the answer, not the topic, and says how surely the answer is true. An unclear topic (under 0.5) needs a
   judge of at least 0.9.
5. **Legal questions** only ever get setup's own answer. The claim check (`understand.claims_that`) must agree that "Yes" states exactly this. When it is unsure, the reading model
   answers the question alone, and setup's answer is used only if both are the same and the judge is at least 0.9 sure.
6. **Everyday questions still open** are read by the local reading model from the saved facts and the resume, twice, the second time with the choices turned round. Both readings must
   agree, setup's own answer may not say something else, and the judge must be at least 0.7 sure.
7. **Follow-ups** ("If yes, please explain") to a "no" get N/A, but only about the question right before them.
8. **Otherwise the owner is asked.** Always for: whether a person or AI filled in the form, essays, opinions, years of experience, and facts setup doesn't hold.

All open questions of a page go through each model together, because the graphics card holds one of the two at a time. Everything runs on this computer, also when `llm.use` is
`claude`. The check before Submit still runs.

## The honest measure (third exam)

The two exams below left out questions that the answer script was too careful for, so their 90% and 91% are flattering. Since phase 3.4 a made-up
applicant with complete setup is used, with an answer key written without seeing the program's answers. "Right" is counted over **every** required question the applicant's facts settle.

The third exam, 448 required questions from companies no rule was written from, was run on two frozen versions:

| | Before phase 3.4 | After its rules |
|---|---|---|
| The two practice sets, 587 settled questions (the rules were written from their misses) | 52% | 86% |
| **Third exam: right** | 141 of 264 (53%) | **196 of 264 (74%)** |
| **Third exam: answers given that weren't right** | 13 of 154 (8.4%) | **17 of 213 (8.0%)** |
| of those, legal | 1 | 2 |

So the rules gained 33 points in practice and 21 on unseen companies: about a third of the gain was fitted to the practice questions, as the owner suspected, and the rules did not make the answers safer. **95% is not reached.**
The fourth exam, a sealed set of 550 questions from 51 companies, has not been opened.

## The first two exams

| | First exam | Second exam |
|---|---|---|
| Companies, new questions | 98, 841 | 104, 634 |
| Setup had the answer | 423 | 280 |
| Answered right | 381 (90%) | **256 (91%)** |
| Not right, of all answers given | 20 of 401 (5.0%) | **7 of 263 (2.7%)** |
| Wrong answer to a legal question | yes | none |

Questions worded exactly like a known one were left out, so this is harder than real forms.

"Not right" counts every answer the answer key doesn't support, also where it happened to be true. The second exam's seven were all everyday
questions, such as "Do you live near our office?" read as "Would you relocate?". Each of them has a word check now. **There has been no third exam**,
so the numbers after those checks are not measured on unseen companies.

Whole forms, all required questions except essays:

| | Rules alone | With the classifier |
|---|---|---|
| 207 forms of the second exam | 64% answered, 33 forms complete | 79%, 69 complete |
| 355 forms from the owner's job list (many wordings are in the bank) | 55%, 36 complete | 73%, 64 complete |

The goal was 95%. It is not reached, neither for the questions setup covers (91%) nor for whole forms (79%). On the owner's job list 1,113 required
questions are still asked. 262 of them are always the owner's (experience, interests, follow-ups, unclear ones). The other 851 are a mix: facts setup doesn't hold, and wordings the
word checks or `resolve.py` are too careful to answer. Most common: working for another named company, GPA, rules on using AI, export licences, sponsorship.

No wrong legal answer in the second exam doesn't prove there will be none. With n correct answers in a row, the true error rate can still be about 3/n.

## How we got here

**1. What there was.** 355 public Greenhouse forms from the job list were replayed through the rules: 55% of required questions answered, and only 21% of the
different wordings. Every new wording needed a new rule.

**2. Research.** The approaches compared: training a classifier, comparing sentence embeddings, and letting a language model choose. What decided it:
embeddings are bad at "with" against "without", a trained classifier needs far more examples than we have, and language models get much better at saying
"none of these" when they first see a shortlist. A model's own stated confidence is unreliable. Test questions must come from companies that aren't in
the examples, or the score is flattering.

**3. The bank.** Forms came from Greenhouse's public job board interface, read only. Sonnet subagents labelled every question by reading it, and other subagents wrote
the made-up half without seeing the real questions. A first list of about 125 meanings was corrected where labellers found gaps or twins.

**4. Models.** The owner asked for a small model with at most 4k of context, then suggested decision models. "Right" is the first choice, on unseen companies.

| Model | Kind | Questions | Right | Time each | |
|---|---|---|---|---|---|
| **d3:4b** | decision | 250 | **88%** | 0.21 s | chosen |
| kev:4b (q4) | decision | 250 | 77% | 0.26 s | |
| d1:3b | decision | 250 | 72% | 0.12 s | |
| d3:2b | decision | 100 | 79%, 81% with examples | 0.18 s | d3:4b had 85% on these 100 |
| tev1:4b (q4) | decision | 100 | 77% | 0.39 s | |
| qwen3.5:9b | chat | 48 | 92% | 1.35 s | other questions, so not comparable; too big for the 4k, small-model goal |
| qwen3.5:4b | chat | 100 | 78% | 1.8 s | |
| qwen3.5:2b | chat | 120 | 36% | | |
| no model, nearest question only | | 100 | 60% | | |
| gemma3:12b, d3.1-nano:2b | | | not measured | | stopped early; Mac only |

Decision models won for a second reason: they give a likelihood for each option. When `d3:4b` gave its choice 90% or more, it was right 98% of the time, which makes "ask when
unsure" possible. Showing it similar questions, or combining two models, helped little or not at all.

**5. Making it safe.** On practice questions the first version decided too little, because near-twins split the vote. Counting twins together and
reading "not" only in the question, not in its choices, fixed that: 105 of 112 right, none wrong.

**6. The first exam failed.** 20 of 401 answers weren't right, some badly: "Have you ever renounced your citizenship?" was read as "Are you a citizen?".
The practice set had been too small to show it. Three changes followed: a word check for every meaning that can be answered, asking twice for every question, and no longer
raising the likelihood of what was left after a word check removed options. A question starting with what, which or where can't get a "Yes" any more.

**7. The second exam** used 104 other companies, and its answer key was written before any model ran on it.

**A mistake on the way.** The first replay ran through the real planner, which put 856 questions in the owner's real waiting list. They were found by order and by
the record of real attempts, and removed; the 30 real ones stayed. Some of their suggested answers may have been lost. Nothing was approved or sent.
A replay must never call `approvals.propose`.

**8. Rules or strategy?** (phase 3.4) Most misses were questions the model had understood and the script didn't dare to answer, so rules were added until the
practice sets reached 84 to 88%. The owner suspected that this only covered edge cases. Three checks said the owner was partly right: the third exam (above); a
count, in which 27 of the 101 new lines that led to an answer were used by only one or two companies; and an independent review by a subagent, which broke several legal
answers with invented wordings. The shared cause: the script found the topic and then assumed the usual question. "Have you ever been denied work authorization?" got "Yes".

What was tried instead, and what came out:

| Idea | Result | |
|---|---|---|
| Ask the model what "Yes" would claim, legal questions | 64 traps written for it: answered 37, then 6. 173 of 180 right practice answers kept | built in |
| The same on 90 traps and 90 normal questions by a subagent that didn't know the check | traps answered 51, then 19, most of those truthfully; normal ones 78, then 74 | |
| The same for everyday questions | stopped 1 of 16 wrong answers | dropped |
| Only words the bank knows for that topic | stops most traps, but also 14 to 20% of the right answers | used only to raise the limit |
| Model labels written-out choices | 5 more right, none wrong, where the script found nothing; bad for places | built in, not for places |
| Drop the word checks and let the claim check decide | right for sponsorship, but wrong "No" answers about government work and past employers | dropped |

**9. Too careful** (after the third exam). Of 80 practice questions that were understood, settled by setup and still asked, the new claim check had stopped 21 wrongly: it compared a plain question with a description that lists several
things. Each legal meaning now has one clear statement. The other 59 were a few kinds, fixed as kinds: examples in brackets read as part of the question, a travel limit setup already answers, regions such as "East Coast" (a fixed list of
states), dates inside the applicant's availability, and two degrees in one question. Given the right meaning, the script now answers 531 of the 587 settled questions of the first two practice sets, none wrong.

**What is left** on wrong everyday answers: the topic is right but the form isn't ("please enter a number", "MM/DD/YYYY", a job in January). Dates are now written the way the box asks, and the rest is asked.

**Which questions setup can't answer.** Of 595 such questions in the three sets, 52% are about experience with something or years of it and 23% are essays. On the owner's own job list it is different: of 1,812
different required questions 86% ask for ordinary facts, 6% are about experience and 5% are essays.

## Improving it

- **Don't write a rule for one wording.** First ask whether a check for the whole kind would do, and measure it on companies the change wasn't made from.

- **More facts.** "Never laid off", "never worked for a government contractor", friends at the company, other countries and remote work have their own setup questions. 15 optional ones were added (`jobagent setup`): job title, year of study, languages, test score and others.
- **A question it got wrong:** add a made-up wording to `question_bank.tsv`, a word check in `understand.py` and a test in `test_understand.py`.
- **After any change to the limits, the word checks or the model,** measure on companies that were not used to make the change.
