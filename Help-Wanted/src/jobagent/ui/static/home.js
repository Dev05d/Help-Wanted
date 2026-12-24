import { add, ago, api, count, el, facts, fold, jobHref, linkButton, list, pageHead, panel, plural, watchRun, when } from "/core.js";
import { runPanel } from "/run.js";

/* What can wait on the owner, most useful first. [kind, title(n), why, button] */
const TODO = [
  ["questions", (n) => `${plural(n, "question")} to answer`, "These jobs wait until you answer.", "Answer questions"],
  ["check_inbox", (n) => `${plural(n, "application")} to check in your inbox`,
    "Submit was clicked but not confirmed. Look for an email before anything else.", "Check inbox"],
  ["unsure", (n) => `${plural(n, "job")} to take a look at`, "The program couldn't decide whether you qualify.", "Take a look"],
  ["cover_letter", (n) => `${plural(n, "job")} ${n === 1 ? "needs" : "need"} a cover letter`, "The form requires one.", "See cover letters"],
  ["manual", (n) => `${plural(n, "job")} to apply to by hand`, "The program couldn't finish these.", "See the list"],
];

function summary(data) {
  const c = data.counts, q = data.questions;
  if (!c.found) return "No jobs yet. Here is how to begin.";
  const ready = c.ready ? `${plural(c.ready, "job")} ${c.ready === 1 ? "is" : "are"} ready` : "no jobs are ready yet";
  if (q) return `${plural(q, "question")} ${q === 1 ? "is" : "are"} waiting for you, and ${ready}.`;
  if (c.held) return `${plural(c.held, "job")} ${c.held === 1 ? "needs" : "need"} you, and ${ready}.`;
  return `Nothing needs you right now, and ${ready}.`;
}

function todoPanel(data) {
  const held = Object.fromEntries(list(data.held).map((h) => [h.kind, h.count]));
  held.questions = data.questions;
  const rows = TODO.filter(([kind]) => held[kind]).map(([kind, title, why, label]) =>
    el("li", null,
      el("div", null, el("h3", { text: title(held[kind]) }), el("p", { class: "soft", text: why })),
      linkButton(`#/needs?tab=${kind}`, label, kind === "questions")));
  return panel("What needs you", rows.length ? el("ul", { class: "todo" }, rows)
    : el("p", { class: "soft", text: "You're all caught up. Nothing is waiting for you." }));
}

function essayPanel(data) {
  const n = data.counts.essay;
  return n ? panel("Essays", el("ul", { class: "todo" }, el("li", null,
    el("div", null, el("h3", { text: `${plural(n, "job")} ${n === 1 ? "asks" : "ask"} for an essay` }),
      el("p", { class: "soft", text: "They don't hold anything else up. You write it and send the application." })),
    linkButton("#/essays", "See essays")))) : null;
}

function pathPanel(data) {
  const c = data.counts;
  const stop = (href, n, name, about, cls) => el("li", { class: cls || null },
    el("a", { href }, el("span", { class: "stop-count", text: count(n) }), el("span", { class: "stop-name", text: name })),
    el("p", { class: "soft small", text: about }));
  return panel("Where your jobs stand",
    el("ol", { class: "path", "aria-label": "From found to sent" },
      stop("#/jobs", c.found, "Found", "Collected from job lists"),
      stop("#/jobs?group=unscreened", c.unscreened, "Not checked yet", "Still to be checked for fit"),
      stop("#/jobs?group=ready", c.ready, "Ready", "Fit you and can be filled in"),
      stop("#/needs", c.held, "Needs you", "Waiting on something from you"),
      stop("#/sent", c.submitted, "Sent", "Applications that went in", "done")),
    el("p", { class: "dropped" }, el("a", { href: "#/jobs?group=dropped", text: `${count(c.dropped)} dropped` }),
      " along the way, because they were too old, closed or not a match."),
    data.last_fetch ? el("p", { class: "soft small" }, "Job list last updated ", ago(data.last_fetch), ".") : null);
}

/* ---- lately ------------------------------------------------------------------------------------------------------ */

const PRACTICE = { dry_run: "filled in", needs_approval: "waiting for your answers", skip: "skipped", blocked: "stopped",
  failed: "didn't work", retry: "will try again later", unfinished: "not finished before it stopped", not_sent: "not sent" };
const REAL = { ...PRACTICE, not_sent: "not sent", daily_limit: "not sent, the daily limit was reached" };

/* one activity as a sentence with a link to the job; only a confirmed submission is ever called sent */
function sentence({ job, mode, status }) {
  const link = el("a", { href: jobHref(job.id), text: `${job.title} at ${job.company}` });
  if (status === "submitted") return mode === "submit" ? ["The program sent your application for ", link] : ["You sent your application for ", link];
  if (status === "unconfirmed" || status === "submitting") return ["Submit was clicked for ", link, ", but it isn't confirmed. Check your inbox"];
  if (mode === "dry_run") return ["Practice run for ", link, `: ${PRACTICE[status] || "not finished"}`];
  if (mode === "hand_over") return [link, `, handed to you: ${REAL[status] || "not finished"}`];
  return ["Real run for ", link, `: ${REAL[status] || "not finished"}`];
}

function dayName(date) {
  const start = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((start(new Date()) - start(date)) / 86400000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return date.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
}

/* newest first; practice runs of one job on one day become one line that shows the latest result */
function merged(recent) {
  const out = [], practice = new Map();
  for (const item of list(recent)) {
    const date = new Date(item.at);
    const known = !Number.isNaN(date.getTime());
    const day = known ? dayName(date) : "Earlier";
    const key = item.mode === "dry_run" ? `${item.job.id}|${day}` : null;
    if (key && practice.has(key)) { practice.get(key).times += 1; continue; }
    const entry = { ...item, date: known ? date : null, day, times: 1 };
    if (key) practice.set(key, entry);
    out.push(entry);
  }
  return out;
}

/* shownDay: the day already headed just above, which is not headed again */
function days(entries, shownDay) {
  const groups = [];
  for (const entry of entries) {
    if (!groups.length || groups[groups.length - 1].day !== entry.day) groups.push({ day: entry.day, entries: [] });
    groups[groups.length - 1].entries.push(entry);
  }
  return groups.map((group) => el("div", { class: "day" }, group.day === shownDay ? null : el("h3", { text: group.day }),
    el("ul", null, group.entries.map((entry) => el("li", null,
      el("span", { class: "day-time soft small" }, entry.date
        ? el("time", { datetime: entry.at, title: when(entry.at), text: entry.date.toLocaleTimeString(undefined, { timeStyle: "short" }) }) : ""),
      el("p", null, sentence(entry), ".", entry.times > 1 ? el("span", { class: "soft", text: ` Run ${entry.times} times that day.` }) : null))))));
}

function latelyPanel(data) {
  const all = merged(data.recent);
  const rest = all.slice(6);
  return panel("Lately", all.length ? days(all.slice(0, 6)) : el("p", { class: "soft", text: "Nothing has happened yet." }),
    rest.length ? fold(`Show ${rest.length} earlier`, days(rest, all[5].day)) : null);
}

/* ---- setup ------------------------------------------------------------------------------------------------------- */

function setup(run) {
  const s = run || {};
  const value = (v) => (v === null || v === undefined || v === "" ? "Not set" : String(v));
  const limit = s.max_per_day;
  return fold("How the program is set up", el("section", { class: "panel" }, facts([
    ["Sending", { dry_run: "Practice only. Forms are filled in and nothing is submitted.",
      submit: "Real sending is allowed, but only in a run started with --submit." }[s.mode] || value(s.mode)],
    ["Looking for", value(s.term)],
    ["Oldest posting", s.max_age_days ? `${plural(s.max_age_days, "day")} old` : "No limit"],
    ["Essay questions", { draft: "Drafted for you to approve", by_hand: "Left to you" }[s.essays] || value(s.essays)],
    ["Daily limit", limit === null || limit === undefined || limit === "" ? "No limit on applications a day"
      : limit === 0 ? "0, so nothing is submitted" : `${plural(limit, "application")} a day`],
    ["AI model", value(s.model)],
  ])));
}

function beginning() {
  const step = (...parts) => el("li", null, parts);
  const command = (text) => el("code", { text });
  return panel("How to begin",
    el("ol", { class: "steps" },
      step("In the terminal, set up your details if you haven't: ", command("uv run jobagent setup")),
      step("Collect jobs: ", command("uv run jobagent fetch")),
      step("Check which ones suit you: ", command("uv run jobagent screen")),
      step("Come back here and reload the page.")));
}

export async function view(page, carried) {
  const [data, status] = await Promise.all([api("/api/overview"), api("/api/run")]);
  if (!page.alive()) return;
  const body = data.counts.found ? [todoPanel(data), essayPanel(data), pathPanel(data), latelyPanel(data)]
    : [beginning(), data.questions ? todoPanel(data) : null];
  const running = runPanel();
  page.draw(add(el("div", { class: "home" }), [pageHead("Home", summary(data)), running.node, body, setup(data.run)]));
  running.update(status);
  if (carried && carried.focus) running.focus();
  watchRun((run, finished) => {
    if (finished && run.kind !== "code_tests") page.again({ focus: running.node.contains(document.activeElement) });   // the counts changed
    else running.update(run);
  });
}
