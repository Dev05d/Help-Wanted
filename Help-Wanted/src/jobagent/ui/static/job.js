/* One job: what it is, what it waits for, what happened so far, and the decisions the owner can record. */
import { ago, announce, api, askFirst, button, cameFrom, el, empty, facts, fold, linkButton, list, modeName, noteLine, outside, pageHead,
  panel, resultName, runStarted, shown, statusTag, systemName, table, watchRun, when, working } from "/core.js";
import { lastList } from "/jobs.js";

const BASES = { fact: "Your setup", approved: "You approved it", meaning: "Matched to your setup", legal: "Your legal answers",
  resume: "Your resume", privacy: "Your rule for policy boxes", default: "Left empty", clear: "Cleared on purpose",
  audit: "Final check", "audit-fix": "Fixed by the final check" };

const WAITING = {
  questions: ["Some questions need your answer.", "Answer the questions"],
  essay: ["This form has an essay question. You write it and send it yourself.", "See the essay questions"],
  check_inbox: ["This may already have been sent. Look for a confirmation email, then record what you found below."],
  unsure: ["The program couldn't tell whether you qualify. Have a look and decide.", "See jobs to look at"],
  cover_letter: ["The form requires a cover letter.", "See jobs that need a cover letter"],
  manual: ["The program couldn't finish this one, so it is yours to apply to.", "See jobs to apply to by hand"],
};

const DECISIONS = [
  { decision: "applied", label: "I applied myself", about: "Records it as sent, so the program never applies to it again.",
    done: "Recorded: you applied to this job.", ask: "Record that you have already applied to this job yourself?", yes: "Yes, I applied" },
  { decision: "apply", label: "Put back in the queue", about: "A later real run may apply to it.", done: "Put back in the queue." },
  { decision: "next", label: "Do this one next", about: "Puts it first in line for the next real run.", done: "This job is next in line." },
  { decision: "skip", label: "Never apply", about: "Takes it off the list for good.", done: "The program will never apply to this job.",
    ask: "Never apply to this job? The program will leave it alone from now on.", yes: "Yes, never apply" },
];

const resultWords = (status) => (status === "submitting" ? "Stopped at Submit, unclear" : resultName(status));
const RESULT_KIND = { submitted: "sent", dry_run: "ready", needs_approval: "need", unconfirmed: "need", unfinished: "need", submitting: "need",
  blocked: "bad", failed: "bad" };

/* long text goes behind a fold */
const long = (text, label) => (text.length > 220 ? fold(label, el("p", { class: "pre", text })) : el("span", { class: "pre", text }));

function screenshots(attempt) {
  const shots = [];
  for (let n = 0; n < (attempt.screenshots || 0); n += 1) {   // the program counts screenshots from 0
    const src = `/files/screenshot?attempt=${encodeURIComponent(attempt.id)}&n=${n}`;
    shots.push(el("li", null, el("a", { href: src, target: "_blank", rel: "noopener noreferrer" }, `Screenshot ${n + 1}`,
      el("img", { src, alt: `Screenshot ${n + 1} of this attempt`, loading: "lazy" }))));
  }
  return shots.length ? el("ul", { class: "shots" }, shots) : null;
}

function attemptBody(attempt) {
  const answers = list(attempt.answers);
  return [
    attempt.reason ? el("div", { class: "why-run" }, long(attempt.reason, "Why it ended this way")) : null,
    attempt.final_url ? el("p", { class: "small" }, outside(attempt.final_url, "Page the run ended on")) : null,
    answers.length ? el("div", { class: "answers" }, table([
      { head: "Question", cell: (a) => el("span", { class: "pre", text: a.label }) },
      { head: "Answer", cell: (a) => el("span", null,
        el("span", { class: shown(a.value) ? "pre" : "soft", text: shown(a.value) || "No answer" }),
        a.error ? el("div", { class: "answer-error" }, el("span", { class: "tag bad", text: "Error" }), " ", a.error) : null) },
      { head: "Where it came from", cell: (a) => el("span", { class: "soft small", text: BASES[a.basis] || a.basis || "Not recorded" }) },
    ], answers, "Answers in this attempt")) : el("p", { class: "soft", text: "No answers were recorded." }),
    screenshots(attempt),
  ];
}

function history(attempts) {
  if (!attempts.length) return panel("What happened", el("p", { class: "soft", text: "Nothing has been tried on this job yet." }));
  const [newest, ...older] = attempts;
  return panel("What happened",
    el("p", { class: "attempt-line" }, el("span", { class: `tag ${RESULT_KIND[newest.status] || ""}`, text: resultWords(newest.status) }),
      el("strong", { text: modeName(newest.mode) }), el("span", { class: "soft", text: when(newest.at) })),
    attemptBody(newest),
    older.length ? el("div", { class: "older" }, el("h3", { text: "Earlier attempts" }), older.map((attempt) =>
      fold(`${modeName(attempt.mode)}, ${when(attempt.at)}: ${resultWords(attempt.status)}`, attemptBody(attempt)))) : null);
}

function waiting(job, questions) {
  const kind = job.kind || (questions.length ? "questions" : "");
  if (!WAITING[kind]) return null;
  let [text, label] = WAITING[kind];   // no label: it is settled on this page
  if (kind === "questions" && questions.length) {
    text = questions.length === 1 ? "1 question needs your answer." : `${questions.length} questions need your answer.`;
  }
  return el("div", { class: "callout" },
    el("p", null, el("strong", { text })),
    job.reason && kind !== "questions" ? el("div", { class: "small" }, long(job.reason, "Why")) : null,
    label ? el("p", null, el("a", { href: kind === "essay" ? "#/essays" : `#/needs?tab=${kind}` }, label)) : null);
}

function details(job) {
  // for a job that needs the owner, the reason is what holds it, and the box at the top already says it
  const why = job.kind || job.group === "submitted" ? "" : job.reason;
  return panel("Details", facts([
    ["Posted", job.posted ? [when(job.posted), ago(job.posted).textContent === when(job.posted) ? null : [" (", ago(job.posted), ")"]] : "Unknown"],
    ["Site", systemName(job.system)],
    ["Places", list(job.locations).join("; ") || "Not stated"],
    ["Resume used", job.resume || "Not chosen yet"],
    ["Match", typeof job.fit === "number" ? `${job.fit} of 100` : "Not scored"],
    job.how ? ["Sent", job.how === "automatic" ? "By the program" : "By you"] : null,
    why ? [job.group === "dropped" ? "Why it was dropped" : "Program's reasoning", long(why, "Read the reasoning")] : null,
  ]));
}

function decisions(page, job, message) {
  const note = noteLine();
  note.setAttribute("tabindex", "-1");
  if (message) note.say(message, "good");
  if (job.group === "submitted") {
    return { note, node: panel("Record a decision",
      el("p", { class: "soft", text: "This job is already recorded as sent, so there is nothing to decide." }), note) };
  }
  const box = el("div");
  const maybeSent = job.kind === "check_inbox" || (job.last && ["unconfirmed", "submitting"].includes(job.last.status));
  const notApproved = ["unscreened", "dropped"].includes(job.group);

  const rows = DECISIONS.map((choice) => {
    let { ask, yes, label, about } = choice;
    if (maybeSent && choice.decision === "applied") {
      label = "It was sent";
      about = "You found a confirmation. Records it as sent, so it is never sent twice.";
      ask = "Did a confirmation show that this application arrived?";
      yes = "Yes, it was sent";
    }
    if (choice.decision === "apply" || choice.decision === "next") {
      if (maybeSent) {
        ask = "This job may already have been sent. Check your inbox first. Sending it twice can count against you. Put it back anyway?";
        yes = "Yes, it was not sent";
      } else if (notApproved) {
        const reason = job.reason || job.status;
        ask = `The program hasn't approved this job (${job.status.toLowerCase()}${reason === job.status ? "" : `: ${reason.length > 200 ? `${reason.slice(0, 200)}…` : reason}`}). Put it in the queue anyway?`;
        yes = "Yes, queue it";
      }
    }
    const pressed = button(label, () => {
      note.say("");
      box.replaceChildren();
      if (ask) askFirst(box, pressed, ask, yes, send);
      else send(pressed);
    });
    const send = (by) => working(by, note, async () => {
      await api("/api/mark", { id: job.id, decision: choice.decision });
      announce(choice.done);
      await page.again({ marked: choice.done });
    });
    return el("li", null, pressed, el("span", { class: "soft small", text: about }));
  });
  return { note, node: panel("Record a decision", el("ul", { class: "decide" }, rows), box, note) };
}

function notFound(page) {
  page.draw(pageHead("Job not found", "There is no job at this address. The link may be old."),
    linkButton("#/jobs", "See all jobs", true));
}

export async function view(page, carried) {
  const id = page.at.arg;
  if (!id) return notFound(page);
  let data;
  try {
    data = await api(`/api/job?id=${encodeURIComponent(id)}`);
  } catch (error) {
    if (error.status !== 404) throw error;
    if (page.alive()) notFound(page);
    return;
  }
  if (!page.alive()) return;
  const job = data.job;
  const attempts = list(data.attempts);
  const title = job.title || "Untitled job";

  /* the main action */
  const practice = ["greenhouse", "ashby"].includes(job.system);
  const note = noteLine();
  if (carried && carried.ran) note.say(carried.ran, carried.bad ? "bad" : "good");
  const broke = carried && carried.log ? [el("pre", { class: "log", tabindex: "0", "aria-label": "The last lines of the run", text: carried.log }),
    el("p", null, el("a", { href: "#/problems" }, "See Problems"))] : null;
  const posting = outside(job.url, "Open the posting", `Open the posting for ${title} at ${job.company} in a new tab`,
    practice ? null : job.group === "ready" ? "button main" : "button");
  let startedHere = Boolean(carried && carried.startedHere);
  let start = null;
  let action;
  if (practice) {
    const show = el("input", { type: "checkbox" });
    start = button("Try a practice run", () => working(start, note, async () => {
      await api("/api/dry-run", { id: job.id, show: show.checked });
      startedHere = true;
      note.say("Practice run started. This page updates when it finishes.", "good");
      runStarted("dry_run", `${job.company}: ${title}`);
    }), job.group === "ready" ? "main" : null);
    action = [
      el("div", { class: "actions" }, start, el("label", { class: "check" }, show, "Show the browser window"), posting),
      el("p", { class: "hint", text: "A practice run fills in the form and never submits it." }),
    ];
  } else {
    action = [el("div", { class: "actions" }, posting),
      job.group === "submitted" ? null : el("p", { class: "hint", text: "Practice runs work only for Greenhouse and Ashby jobs." })];
  }

  const decide = decisions(page, job, carried && carried.marked);
  page.draw(
    el("p", { class: "small back" }, el("a", { href: cameFrom.title === "All jobs" ? lastList : cameFrom.href }, `Back to ${cameFrom.title}`)),
    pageHead(title, [[job.company, list(job.locations).length > 3 ? `${job.locations.slice(0, 3).join("; ")} and ${job.locations.length - 3} more`
      : list(job.locations).join("; ")].filter(Boolean).join(" · "), " ", statusTag(job)]),
    waiting(job, list(data.questions)),   // what it waits for comes before anything the owner could start
    job.kind === "check_inbox" ? decide.node : null,   // it may be sent already, so settling that comes before anything else
    el("div", { class: "job-top" }, action, note, broke),
    job.kind && job.kind !== "check_inbox" ? decide.node : null,
    history(attempts),
    details(job),
    job.kind ? null : decide.node);
  if (carried && carried.marked) decide.note.focus({ preventScroll: true });
  if (carried && carried.ran && carried.refocus && start) start.focus({ preventScroll: true });

  const newest = attempts.length ? attempts[0].id : null;
  watchRun(async (run, finished) => {
    if (!finished || run.kind !== "dry_run") return;
    let fresh;
    try {
      fresh = await api(`/api/job?id=${encodeURIComponent(id)}`);
    } catch (error) {
      if (page.alive()) note.say(error.message, "bad");
      return;
    }
    if (!page.alive()) return;
    const latest = list(fresh.attempts)[0];
    const recorded = latest?.id !== newest;
    const error = Boolean(run.exit && !run.stopping);
    const short = run.stopping || (recorded && ["failed", "unfinished"].includes(latest?.status));
    const ran = error ? "The practice run stopped with an error. The last lines it printed are below."
      : short ? `The practice run ${run.stopping ? "was stopped. It " : ""}didn't get to the end.${recorded ? " See \"What happened\"." : ""}`
        : "The practice run has finished. Its result is under \"What happened\".";
    if (recorded || error) {
      await page.again({ ran, bad: error || short, log: error ? list(run.log).slice(-8).join("\n") : "", refocus: document.activeElement === start });
    } else if (startedHere) {
      note.say(short ? ran : "The practice run has finished, but it recorded nothing new for this job.");
    }
  });
}
