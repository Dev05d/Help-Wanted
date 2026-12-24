/* Building blocks shared by every page. Text only ever goes in as text, never as HTML. */

/* ---- elements ---------------------------------------------------------------------------------------------------- */

/* el("a", {class: "x", href: "...", onclick: fn, text: "..."}, child, ...). null, false and "" children are left out. */
export function el(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  return add(node, children);
}

export function add(node, children) {
  for (const child of [children].flat(Infinity)) {
    if (child === null || child === undefined || child === false || child === "") continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

let ids = 0;
export const newId = (stem) => `${stem}-${++ids}`;

/* ---- values as words --------------------------------------------------------------------------------------------- */

export const list = (value) => (Array.isArray(value) ? value : []);
export const count = (n) => (typeof n === "number" ? n.toLocaleString() : String(n ?? 0));
export const plural = (n, one, many) => `${count(n)} ${n === 1 ? one : many || `${one}s`}`;

/* any stored value as text */
export function shown(value) {
  if (value === true) return "Yes";
  if (value === false) return "No";
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map(shown).join(", ");
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function toDate(value) {
  if (!value) return null;
  const day = /^(\d{4})-(\d\d)-(\d\d)$/.exec(value);
  const date = day ? new Date(+day[1], day[2] - 1, +day[3]) : new Date(value);
  return Number.isNaN(date.getTime()) ? null : { date, dayOnly: Boolean(day) };
}

/* "Dec 23, 2026, 3:11 PM", or only the day when there is no time */
export function when(value) {
  const found = toDate(value);
  if (!found) return value ? String(value) : "";
  return found.date.toLocaleString(undefined, found.dayOnly ? { dateStyle: "medium" } : { dateStyle: "medium", timeStyle: "short" });
}

/* "today", "yesterday", "5 days ago", then the date; the full time shows on hover */
export function ago(value) {
  const found = toDate(value);
  if (!found) return el("span", { text: value ? String(value) : "" });
  const start = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((start(new Date()) - start(found.date)) / 86400000);
  let text = when(value);
  if (days === 0) text = found.dayOnly ? "today" : `today, ${found.date.toLocaleTimeString(undefined, { timeStyle: "short" })}`;
  else if (days === 1) text = "yesterday";
  else if (days > 1 && days <= 30) text = `${days} days ago`;
  return el("time", { datetime: String(value), title: when(value), text });
}

export const places = (locations) => {
  const all = list(locations);
  return all.length > 2 ? `${all.slice(0, 2).join("; ")} and ${all.length - 2} more` : all.join("; ");
};

const SYSTEMS = { greenhouse: "Greenhouse", ashby: "Ashby", workday: "Workday", lever: "Lever", icims: "iCIMS", oracle: "Oracle",
  smartrecruiters: "SmartRecruiters", successfactors: "SuccessFactors", tiktok: "TikTok", amazon: "Amazon", google: "Google", other: "Other site" };
export const systemName = (system) => SYSTEMS[system] || system || "Unknown";

export const modeName = (mode) => ({ dry_run: "Practice run", submit: "Real run", hand_over: "Handed to you" }[mode] || mode || "Attempt");
const RESULTS = { submitted: "Submitted", dry_run: "Filled in", needs_approval: "Waiting for your answers", skip: "Skipped", blocked: "Stopped",
  failed: "Failed", unfinished: "Not finished", unconfirmed: "Unclear", submitting: "Submitting", retry: "Try again later", not_sent: "Not sent", daily_limit: "Daily limit reached" };
export const resultName = (status) => RESULTS[status] || status || "Unknown";

/* ---- links ------------------------------------------------------------------------------------------------------- */

const webAddress = (url) => typeof url === "string" && /^https?:\/\//i.test(url.trim());

/* a link that leaves the program: a new tab, and only for web addresses */
export function outside(url, label, about, cls) {
  if (!webAddress(url)) return el("span", { class: "soft", text: "No link" });
  return el("a", { href: url.trim(), target: "_blank", rel: "noopener noreferrer", class: cls || null,
    "aria-label": about || null }, label);
}

export const jobHref = (id) => `#/job/${encodeURIComponent(id)}`;

/* the last page that was not a job, for the way back; app.js keeps it up to date */
export const cameFrom = { href: "#/jobs", title: "All jobs" };

/* ---- page parts -------------------------------------------------------------------------------------------------- */

/* the top of every page: its title, one sentence that says what it is for, and at most one main button or link */
export const pageHead = (title, sentence, action) => el("div", { class: "page-head" },
  el("div", null, el("h1", { tabindex: "-1", text: title }), sentence ? el("p", { class: "lead" }, sentence) : null),
  action ? el("div", { class: "page-action" }, action) : null);

/* a white panel; title is optional, aside goes to the right of the title */
export const panel = (title, ...children) => el("section", { class: "panel" }, title ? el("h2", null, title) : null, children);

/* a link that looks like a button; main = the marigold one */
export const linkButton = (href, label, main) => el("a", { class: main ? "button main" : "button", href }, label);
export const button = (label, onclick, cls) => el("button", { type: "button", class: cls || null, onclick }, label);

/* a small coloured word: kind is "need", "sent", "ready", "bad" or "" */
export const tag = (text, kind) => el("span", { class: kind ? `tag ${kind}` : "tag", text });

export function statusTag(job) {
  const kind = { held: "need", submitted: "sent", ready: "ready" }[job.group] || "";
  return tag(job.status || job.stage || "Unknown", kind);
}

/* items: [{href, label, count, current}] */
export const tabs = (label, items) => el("nav", { class: "tabs", "aria-label": label }, items.map((item) =>
  el("a", { href: item.href, "aria-current": item.current ? "page" : null }, item.label,
    item.count === undefined ? null : el("span", { class: "tab-count", text: count(item.count) }))));

/* folded away until asked for */
export const fold = (label, ...children) => el("details", { class: "fold" }, el("summary", null, label), children);

/* names and values: pairs of [name, value]; empty pairs are left out */
export const facts = (pairs) => el("dl", { class: "facts" }, pairs.filter((p) => p && p[1] !== "" && p[1] !== null && p[1] !== undefined)
  .map(([name, value]) => el("div", null, el("dt", { text: name }), el("dd", null, value))));

/* nothing to show: say so kindly, and what to do next if there is something */
export const empty = (text, action) => el("div", { class: "empty" }, el("p", { text }), action || null);

/* A real table, for data that is compared across columns. columns: [{head, cell(row), num}]. On a phone each row
   becomes a block with its column names. */
export function table(columns, rows, label) {
  return el("table", { role: "table", "aria-label": label || null },
    el("thead", { role: "rowgroup" }, el("tr", { role: "row" }, columns.map((c) =>
      el("th", { scope: "col", role: "columnheader", class: c.num ? "num" : null }, c.head)))),
    el("tbody", { role: "rowgroup" }, rows.map((row) => el("tr", { role: "row" }, columns.map((c, i) => {
      const value = c.cell(row);
      const blank = value === null || value === undefined || value === "";
      return el(i ? "td" : "th", { role: i ? "cell" : "rowheader", scope: i ? null : "row", "data-label": c.head,
        class: [c.num && "num", blank && "blank"].filter(Boolean).join(" ") || null }, value);
    })))));
}

/* One job, the same in every list. options: {note: text or node shown under it, date: node in place of the posted date,
   status: node in place of the usual status} */
export function jobRow(job, options) {
  const { note, date, status } = options || {};
  const meta = [job.company, places(job.locations)].filter(Boolean).join(" · ");
  return el("li", { class: "job" },
    el("div", { class: "job-main" },
      el("a", { class: "job-title", href: jobHref(job.id) }, job.title || "Untitled job"),
      el("p", { class: "job-meta" }, meta),
      note ? el("div", { class: "job-note" }, note) : null),
    el("div", { class: "job-side" },
      status || statusTag(job),
      el("span", { class: "job-date" }, date || (job.posted ? ["Posted ", ago(job.posted)] : "")),
      outside(job.url, "Posting", `Open the posting for ${job.title} at ${job.company} in a new tab`, "job-link")));
}

export const jobList = (rows) => el("ul", { class: "jobs" }, rows);

/* a line for messages; it stays on the page, so screen readers hear a change */
export function noteLine() {
  const node = el("p", { class: "note", role: "status", "aria-live": "polite" });
  node.say = (text, kind) => {   // kind: "good", "bad" or nothing
    node.className = `note${kind ? ` ${kind}` : ""}`;
    node.textContent = text;
  };
  return node;
}

/* Runs a task for a button: off while it works, and any error goes to the note line. */
export async function working(pressed, note, task) {
  pressed.disabled = true;
  note.say("Working…");
  try {
    await task();
  } catch (error) {
    note.say(error.message, "bad");
  } finally {
    pressed.disabled = false;
  }
}

/* Asks in the page before something that can't be undone. box: an empty element; from: the button that was pressed. */
export function askFirst(box, from, question, yes, action) {
  const close = () => { box.replaceChildren(); from.focus(); };
  const go = button(yes, () => action(go), "main");
  const no = button("Cancel", close);
  box.replaceChildren(el("div", { class: "confirm", role: "group", "aria-label": "Please confirm" },
    el("p", { text: question }), el("div", { class: "actions" }, go, no)));
  no.focus();
}

const announcer = document.getElementById("announce");
export function announce(text) {
  announcer.textContent = "";
  window.setTimeout(() => { announcer.textContent = text; }, 30);
}

/* ---- talking to the program -------------------------------------------------------------------------------------- */

const EXPIRED = "This page has expired. Start `jobagent ui` again.";

/* GET without a body, POST with one. Throws an Error with a sentence that can be shown. */
export async function api(path, body) {
  const options = { credentials: "same-origin", cache: "no-store" };
  if (body !== undefined) {
    options.method = "POST";
    options.headers = { "Content-Type": "application/json", "X-Help-Wanted": "1" };
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Can't reach the program. Check that `jobagent ui` is still running.");
  }
  if (response.status === 403) throw new Error(EXPIRED);
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error((data && data.error) || `The program answered with error ${response.status}.`);
    error.status = response.status;
    throw error;
  }
  if (data === null) throw new Error("The program sent an answer this page can't read.");
  return data;
}

/* ---- the run that is going --------------------------------------------------------------------------------------- */

const runLine = document.getElementById("run-line");
let run = null;
let timer = 0;
let asked = 0;
let watcher = null;

/* A page that cares calls this once per visit: callback(run, justFinished). Leaving the page ends it. */
export const watchRun = (callback) => { watcher = callback; };

/* how a run that was just watched ended, in one sentence; only a run that got to the end has "finished" */
export function ending(run) {
  if (run.kind === "code_tests") return "The program checks have finished.";
  const what = run.kind === "run" ? "The run" : "The practice run";
  if (run.stopping) return `${what} was stopped.`;
  if (run.exit) return `${what} stopped with an error.`;
  const last = run.last || {};
  if (run.kind === "run" && Date.parse(last.ended) >= Date.parse(run.started) - 1000) {   // this run's own record
    if (last.state === "stopped") return "The run was stopped.";
    if (last.state === "crashed") return "The run stopped before it was finished.";
  }
  return `${what} has finished.`;
}

export async function pollRun() {
  window.clearTimeout(timer);
  const mine = ++asked;
  let next;
  try {
    next = await api("/api/run");
  } catch (error) {
    if (mine !== asked) return;
    if (run && run.running && error.message !== EXPIRED) timer = window.setTimeout(pollRun, 2000);
    else runLine.textContent = "";
    return;
  }
  if (mine !== asked) return;
  const finished = Boolean(run && run.running && !next.running);
  run = next;
  const line = !run.running ? "" : run.kind === "code_tests" ? "The program checks are running"
    : run.kind === "run" ? `${run.title} is going` : `Practice run: ${run.title}`;
  if (runLine.textContent !== line) runLine.textContent = line;
  if (finished) announce(ending(run));
  if (watcher) watcher(run, finished);
  if (run.running) timer = window.setTimeout(pollRun, 2000);
  else if (watcher && run.last?.state === "running") timer = window.setTimeout(pollRun, 5000);   // one started in a terminal
}

/* call right after starting a run, so its end is noticed even if it is quick */
export function runStarted(kind, title) {
  run = { running: true, kind, title, log: [] };
  pollRun();
}
