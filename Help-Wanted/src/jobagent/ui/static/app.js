"use strict";

const main = document.getElementById("main");
const runLine = document.getElementById("run-line");
const announcer = document.getElementById("announce");

/* ---- building the page. Text only ever goes in as text. ---------------------------------------------------------- */

function el(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  add(node, children);
  return node;
}

function add(node, children) {
  for (const child of [children].flat(Infinity)) {
    if (child === null || child === undefined || child === false || child === "") continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

let ids = 0;
const newId = (stem) => `${stem}-${++ids}`;

const webAddress = (url) => typeof url === "string" && /^https?:\/\//i.test(url.trim());

function outside(url, label, about) {
  if (!webAddress(url)) return el("span", { class: "soft", text: "No link" });
  return el("a", { href: url.trim(), target: "_blank", rel: "noopener noreferrer", "aria-label": about || null }, label);
}

const jobHref = (id) => `#/job/${encodeURIComponent(id)}`;

function jobLink(job, label) {
  if (!job || job.id === undefined || job.id === null || job.id === "") return el("span", { text: label || (job && job.title) || "Unknown job" });
  return el("a", { href: jobHref(job.id) }, label || job.title || "Untitled job");
}

/* columns: [{head, cell(row), cls, lead}]. The first column marked lead names the row on narrow screens. */
function table(columns, rows, options) {
  const { caption, cls } = options || {};
  const head = el("tr", { role: "row" }, columns.map((c) => el("th", { scope: "col", role: "columnheader", class: c.cls }, c.head)));
  const body = rows.map((row) => el("tr", { role: "row" }, columns.map((c) => {
    const value = c.cell(row);
    const empty = value === null || value === undefined || value === "";
    const classes = [c.cls, c.lead && "lead", empty && "blank"].filter(Boolean).join(" ");
    return el(c.lead ? "th" : "td", { class: classes || null, "data-label": c.head, scope: c.lead ? "row" : null, role: c.lead ? "rowheader" : "cell" }, value);
  })));
  return el("table", { class: `stack${cls ? ` ${cls}` : ""}`, role: "table" },
    caption ? el("caption", { text: caption }) : null,
    el("thead", { role: "rowgroup" }, head),
    el("tbody", { role: "rowgroup" }, body));
}

/* a two column table of name and value */
function facts(pairs, cls) {
  return el("table", { class: cls || "facts" }, el("tbody", null, pairs.map(([name, value, rowClass]) =>
    el("tr", { class: rowClass }, el("th", { scope: "row" }, name), el("td", { class: cls && cls.includes("ledger") ? "num" : null }, value)))));
}

const empty = (text) => el("p", { class: "empty", text });
const section = (title, ...children) => el("section", null, el("h2", { text: title }), children);

function when(value) {
  if (!value) return "";
  const day = /^(\d{4})-(\d\d)-(\d\d)$/.exec(value);
  const date = day ? new Date(+day[1], day[2] - 1, +day[3]) : new Date(typeof value === "number" ? value * 1000 : value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString(undefined, day ? { dateStyle: "medium" } : { dateStyle: "medium", timeStyle: "short" });
}

const count = (n) => (typeof n === "number" ? n.toLocaleString() : String(n ?? 0));
const plural = (n, one, many) => `${count(n)} ${n === 1 ? one : many}`;
const list = (value) => (Array.isArray(value) ? value : []);

function shown(value) {
  if (value === true) return "Yes";
  if (value === false) return "No";
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map(shown).join(", ");
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

/* submitted is a dark green word, things that need the owner are red */
function statusText(job) {
  const cls = job.group === "submitted" ? "done" : job.group === "held" ? "need" : null;
  return el("span", { class: cls, text: job.status || job.stage || "" });
}

function announce(text) {
  announcer.textContent = "";
  window.setTimeout(() => { announcer.textContent = text; }, 30);
}

/* ---- talking to the program -------------------------------------------------------------------------------------- */

const EXPIRED = "This page has expired. Start `jobagent ui` again.";

async function api(path, body) {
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
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) throw new Error((data && data.error) || `The program answered with error ${response.status}.`);
  if (data === null) throw new Error("The program sent an answer this page can't read.");
  return data;
}

/* a line for messages that stays in the page, so that screen readers hear changes */
function noteLine() {
  const node = el("p", { class: "note", role: "status", "aria-live": "polite" });
  node.say = (text, kind) => {
    node.className = `note${kind ? ` ${kind}` : ""}`;
    node.textContent = text;
  };
  return node;
}

async function working(button, note, task) {
  button.disabled = true;
  note.say("Working…");
  try {
    await task();
  } catch (error) {
    note.say(error.message, "bad");
  } finally {
    button.disabled = false;
  }
}

/* ---- the run that is going --------------------------------------------------------------------------------------- */

let run = null;
let runTimer = 0;
let runAsked = 0;
let watchRun = null;   // set by the view on screen: (run, justFinished) => {}

async function pollRun() {
  window.clearTimeout(runTimer);
  const asked = ++runAsked;
  let next;
  try {
    next = await api("/api/run");
  } catch (error) {
    if (asked !== runAsked) return;
    if (run && run.running && error.message !== EXPIRED) runTimer = window.setTimeout(pollRun, 2000);
    else runLine.textContent = "";
    return;
  }
  if (asked !== runAsked) return;
  const finished = Boolean(run && run.running && !next.running);
  run = next;
  const kind = run.kind === "code_tests" ? "Code tests are running" : "A dry run is going";
  const line = run.running ? `${kind}${run.title && run.kind !== "code_tests" ? `: ${run.title}` : ""}` : "";
  if (runLine.textContent !== line) runLine.textContent = line;
  if (finished) announce(run.kind === "code_tests" ? "The code tests have finished." : "The dry run has finished.");
  if (watchRun) watchRun(run, finished);
  if (run.running) runTimer = window.setTimeout(pollRun, 2000);
}

/* ---- routing ----------------------------------------------------------------------------------------------------- */

let visit = 0;

function route() {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const [path, query] = [raw.split("?")[0], raw.includes("?") ? raw.slice(raw.indexOf("?") + 1) : ""];
  const [name, ...rest] = path.split("/");
  let arg = rest.join("/");
  try {
    arg = decodeURIComponent(arg);
  } catch {
    arg = rest.join("/");
  }
  return { name: name || "overview", arg, params: new URLSearchParams(query) };
}

const VIEWS = {
  overview: ["Overview", viewOverview],
  jobs: ["Jobs", viewJobs],
  job: ["Job", viewJob],
  held: ["Held", viewHeld],
  submitted: ["Submitted", viewSubmitted],
  questions: ["Questions", viewQuestions],
  tests: ["Tests", viewTests],
  resumes: ["Resumes", viewResumes],
  progress: ["Progress", viewProgress],
  settings: ["Settings", viewSettings],
};

/* A view gets a page to draw on. Once the owner has moved on, alive() is false and late answers are dropped. */
async function show(moveFocus) {
  const at = route();
  const [title, view] = VIEWS[at.name] || VIEWS.overview;
  const name = VIEWS[at.name] ? at.name : "overview";
  const mine = ++visit;
  watchRun = null;
  for (const link of document.querySelectorAll("header nav a")) {
    const current = link.dataset.view === (name === "job" ? "jobs" : name);
    if (current) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const heading = el("h1", { tabindex: "-1", text: title });
  const body = el("div", null, el("p", { class: "empty", role: "status", text: "Loading…" }));
  main.replaceChildren(heading, body);
  document.title = `${title} · Help Wanted`;
  window.scrollTo(0, 0);
  if (moveFocus) heading.focus({ preventScroll: true });
  const page = {
    at,
    heading,
    alive: () => mine === visit,
    title(text) {
      heading.textContent = text;
      document.title = `${text} · Help Wanted`;
    },
    draw(...children) {
      body.replaceChildren();
      add(body, children);
    },
  };
  await load(page, view);
  if (page.alive()) pollRun();
}

async function load(page, view) {
  try {
    await view(page);
  } catch (error) {
    if (!page.alive()) return;
    page.draw(el("p", { class: "note bad", role: "alert", text: error.message }),
      error.message === EXPIRED ? null : el("p", null, el("button", { type: "button", onclick: () => show(true) }, "Try again")));
  }
}

/* ---- overview ---------------------------------------------------------------------------------------------------- */

async function viewOverview(page) {
  const data = await api("/api/overview");
  if (!page.alive()) return;
  const c = data.counts || {};
  const link = (href, text) => el("a", { href }, text);
  const line = (label, href, key, cls) => [link(href, label), count(c[key]), cls];
  const counts = facts([
    line("Found", "#/jobs", "found"),
    line("Still open", "#/jobs", "open"),
    line("Not screened yet", "#/jobs?group=unscreened", "unscreened"),
    line("Dropped", "#/jobs?group=dropped", "dropped"),
    line("Ready to apply", "#/jobs?group=ready", "ready"),
    line("Held for you", "#/held", "held"),
    line("Submitted", "#/submitted", "submitted"),
    line("Sent automatically", "#/submitted", "automatic", "sub"),
    line("Sent by you", "#/submitted", "by_hand", "sub"),
  ], "ledger");

  const needs = list(data.held).filter((h) => h.count).map((h) =>
    [link(`#/held?kind=${encodeURIComponent(h.kind)}`, h.title), el("span", { class: "need", text: count(h.count) })]);
  const needsYou = [
    data.questions ? facts([[link("#/questions", "Questions waiting for your answer"), el("span", { class: "need", text: count(data.questions) })]], "ledger") : null,
    needs.length ? [el("h3", { text: "Held jobs, by kind" }), facts(needs, "ledger")] : null,
  ].filter(Boolean);

  const settings = data.run || {};
  const limit = settings.max_per_day;
  const value = (v) => (v === null || v === undefined || v === "" ? "Not set" : shown(v));
  page.draw(
    el("div", { class: "two" },
      section("From found to submitted", counts, data.last_fetch ? el("p", { class: "soft", text: `Jobs last collected ${when(data.last_fetch)}` }) : null),
      section("Needs you", needsYou.length ? needsYou : empty("Nothing needs you right now."))),
    section("Latest activity", list(data.recent).length ? table([
      { head: "When", cls: "nowrap", cell: (r) => when(r.at) },
      { head: "Company", cls: "c-company", cell: (r) => (r.job ? r.job.company : "") },
      { head: "Job", lead: true, cell: (r) => jobLink(r.job) },
      { head: "Run", cls: "nowrap", cell: (r) => modeName(r.mode) },
      { head: "Result", cls: "nowrap", cell: (r) => resultName(r.status) },
      { head: "Reason", cell: (r) => r.reason },
    ], data.recent) : empty("Nothing has happened yet.")),
    section("Run settings in force", facts([
      ["Mode", RUN_MODES[settings.mode] || value(settings.mode)],
      ["Term", value(settings.term)],
      ["Oldest posting used", settings.max_age_days ? `${settings.max_age_days} days` : "No limit"],
      ["Essay questions", { draft: "Drafted for you to approve", by_hand: "Left to you" }[settings.essays] || value(settings.essays)],
      ["Submissions a day", limit === null || limit === undefined || limit === "" ? "No limit" : limit === 0 ? "0, so nothing is submitted" : count(limit)],
      ["Model", value(settings.model)],
    ])));
}

const modeName = (mode) => ({ dry_run: "Dry run", submit: "Real run", hand_over: "Handed to you" }[mode] || mode || "");
const RESULTS = { submitted: "Submitted", dry_run: "Filled", needs_approval: "Waiting for answers", skip: "Skipped", blocked: "Stopped",
  failed: "Failed", unconfirmed: "Unclear", submitting: "Submitting", retry: "Try again later", not_sent: "Not sent", daily_limit: "Daily limit reached" };
const resultName = (status) => RESULTS[status] || status || "";
const RUN_MODES = { dry_run: "Dry runs only", submit: "Real submissions allowed, but only when a run is started with --submit" };

/* ---- jobs -------------------------------------------------------------------------------------------------------- */

const GROUPS = [["", "All"], ["ready", "Ready to apply"], ["held", "Held"], ["submitted", "Submitted"],
  ["unscreened", "Not screened yet"], ["dropped", "Dropped"]];

function jobsHref(group, system, q, page) {
  const params = new URLSearchParams({ group, system, q, page: String(page) });
  return `#/jobs?${params}`;
}

async function viewJobs(page) {
  const group = page.at.params.get("group") || "";
  const system = page.at.params.get("system") || "";
  const q = page.at.params.get("q") || "";
  const number = Math.max(1, parseInt(page.at.params.get("page"), 10) || 1);
  const data = await api(`/api/jobs?${new URLSearchParams({ group, system, q, page: String(number) })}`);
  if (!page.alive()) return;

  const select = (id, options, chosen) => el("select", { id }, options.map(([value, text]) =>
    el("option", { value, selected: value === chosen }, text)));
  const search = el("input", { type: "search", id: "f-q", value: q, autocomplete: "off" });
  const groups = select("f-group", GROUPS, group);
  const systemNames = list(data.systems).includes(system) || !system ? list(data.systems) : [system, ...data.systems];
  const systems = select("f-system", [["", "All"], ...systemNames.map((s) => [s, s])], system);
  const filters = el("form", {
    class: "filters", role: "search",
    onsubmit: (event) => {
      event.preventDefault();
      const next = jobsHref(groups.value, systems.value, search.value.trim(), 1);
      if (window.location.hash === next) show(true);
      else window.location.hash = next;
    },
  },
  el("div", { class: "grow" }, el("label", { for: "f-q" }, "Company, title or location"), search),
  el("div", null, el("label", { for: "f-group" }, "Group"), groups),
  el("div", null, el("label", { for: "f-system" }, "System"), systems),
  el("button", { type: "submit" }, "Search"),
  group || system || q ? el("a", { href: "#/jobs" }, "Clear filters") : null);

  const pages = data.pages || 1;
  const pager = pages > 1 ? el("nav", { class: "pager", "aria-label": "Pages" },
    data.page > 1 ? el("a", { href: jobsHref(group, system, q, data.page - 1) }, "Previous page") : null,
    el("span", { text: `Page ${count(data.page)} of ${count(pages)}` }),
    data.page < pages ? el("a", { href: jobsHref(group, system, q, data.page + 1) }, "Next page") : null) : null;

  const jobs = list(data.jobs);
  page.draw(filters,
    el("p", { class: "soft", role: "status", text: plural(data.total || 0, "job", "jobs") }),
    jobs.length ? table(jobColumns(), jobs, { cls: "jobs-table" })
      : empty(group || system || q ? "No jobs match these filters." : "No jobs have been collected yet."),
    pager);
}

function jobColumns() {
  return [
    { head: "Company", cls: "c-company", cell: (j) => j.company },
    { head: "Title", cls: "c-title", lead: true, cell: (j) => jobLink(j) },
    { head: "Posting", cls: "nowrap", cell: (j) => outside(j.url, "Posting", `Posting for ${j.title} at ${j.company}, opens in a new tab`) },
    { head: "System", cls: "nowrap", cell: (j) => j.system },
    { head: "Location", cell: (j) => places(j.locations) },
    { head: "Posted", cls: "nowrap", cell: (j) => when(j.posted) },
    { head: "Resume", cell: (j) => j.resume },
    { head: "Fit", cls: "num", cell: (j) => (j.fit === null || j.fit === undefined ? "" : j.fit) },
    { head: "Status", cls: "c-status", cell: statusText },
  ];
}

function places(locations) {
  const all = list(locations);
  return all.length > 3 ? `${all.slice(0, 3).join("; ")} and ${all.length - 3} more` : all.join("; ");
}

/* ---- one job ----------------------------------------------------------------------------------------------------- */

const BASES = { fact: "your setup", approved: "you approved it", meaning: "matched to your setup",
  legal: "your legal answers", resume: "your resume", audit: "final check" };

const MARKS = [
  { decision: "apply", label: "Put back in the queue", done: "Put back in the queue." },
  { decision: "next", label: "Make it next in line", done: "This job is next in line." },
  { decision: "skip", label: "Skip for good", done: "Skipped for good.", confirm: "Skip this job for good? The program won't apply to it.", yes: "Yes, skip it for good" },
  { decision: "applied", label: "I applied by hand", done: "Marked as applied by you.", confirm: "Mark this job as one you have already applied to?", yes: "Yes, I applied" },
];

async function viewJob(page, carried) {
  const id = page.at.arg;
  if (!id) {
    page.draw(empty("No job was chosen."), el("p", null, el("a", { href: "#/jobs" }, "See all jobs")));
    return;
  }
  const data = await api(`/api/job?id=${encodeURIComponent(id)}`);
  if (!page.alive()) return;
  const job = data.job;
  page.title(job.title || "Untitled job");

  const actions = noteLine();
  if (carried) actions.say(carried, "good");
  const confirmBox = el("div");
  const redraw = async (message) => {
    if (!page.alive()) return;
    await load(page, (p) => viewJob(p, message));
    if (page.alive() && message) page.heading.focus({ preventScroll: true });
  };

  // back in the queue means a real run may send it, so a job that may be sent already needs a second look
  const risky = job.group === "submitted" || (job.last && ["unconfirmed", "submitting"].includes(job.last.status));
  const again = { confirm: "This job may already have been sent. Check your inbox first. Sending it twice can count against you. Put it back anyway?",
    yes: "Yes, it was not sent" };
  const unchecked = { confirm: "The program hasn't approved this job. Put it in the queue anyway?", yes: "Yes, queue it" };

  const buttons = MARKS.map((choice) => {
    const requeue = choice.decision === "apply" || choice.decision === "next";
    const mark = requeue && risky ? { ...choice, ...again }
      : requeue && ["unscreened", "dropped"].includes(job.group) ? { ...choice, ...unchecked } : choice;
    const button = el("button", { type: "button", class: "plain" }, mark.label);
    const send = (pressed) => working(pressed, actions, async () => {
      await api("/api/mark", { id: job.id, decision: mark.decision });
      announce(mark.done);
      await redraw(mark.done);
    });
    button.addEventListener("click", () => {
      actions.say("");
      confirmBox.replaceChildren();
      if (!mark.confirm) return send(button);
      const yes = el("button", { type: "button" }, mark.yes);
      const no = el("button", { type: "button", class: "plain", onclick: () => { confirmBox.replaceChildren(); button.focus(); } }, "Cancel");
      yes.addEventListener("click", () => send(yes));
      confirmBox.append(el("div", { class: "confirm", role: "group", "aria-label": "Please confirm" },
        el("p", { text: mark.confirm }), el("div", { class: "actions" }, yes, no)));
      no.focus();
      return null;
    });
    return button;
  });

  let dryRun = null;
  if (/^(greenhouse|ashby)$/i.test(job.system || "")) {
    const showBox = el("input", { type: "checkbox" });
    const button = el("button", { type: "button" }, "Dry run");
    button.addEventListener("click", () => working(button, actions, async () => {
      await api("/api/dry-run", { id: job.id, show: showBox.checked });
      actions.say("Dry run started. This page updates when it finishes.", "good");
      run = { running: true, kind: "dry_run", title: job.title };
      pollRun();
    }));
    dryRun = el("div", null,
      el("div", { class: "actions" }, button, el("label", { class: "choice" }, showBox, "Show the browser window")),
      el("p", { class: "hint", text: "A dry run fills in the form and does not submit it." }));
  } else {
    dryRun = el("p", { class: "hint", text: "Dry runs work only for Greenhouse and Ashby jobs." });
  }

  const attempts = list(data.attempts);
  page.draw(
    el("p", null, outside(job.url, "Open the posting", `Open the posting for ${job.title} at ${job.company} in a new tab`)),
    facts([
      ["Company", job.company],
      ["Status", statusText(job)],
      job.reason ? ["Reason", job.reason] : null,
      ["System", job.system || "Unknown"],
      ["Location", list(job.locations).join("; ") || "Not stated"],
      ["Posted", when(job.posted) || "Unknown"],
      ["Resume", job.resume || "Not chosen"],
      ["Fit", job.fit === null || job.fit === undefined ? "Not scored" : String(job.fit)],
      job.how ? ["Sent", job.how === "automatic" ? "Automatically" : "By you"] : null,
    ].filter(Boolean)),
    section("What you can do", dryRun, el("div", { class: "actions", role: "group", "aria-label": "Mark this job" }, buttons), confirmBox, actions),
    list(data.questions).length ? section("Waiting for your answer",
      el("ul", null, data.questions.map((question) => el("li", { text: question.label }))),
      el("p", null, el("a", { href: "#/questions" }, "Answer on the Questions page"))) : null,
    section("Attempts", attempts.length ? attempts.map(attemptBlock) : empty("No attempt has been made on this job.")));

  watchRun = (state, finished) => {
    if (finished && state.kind === "dry_run") redraw("The dry run has finished. The newest attempt is listed below.");
  };
}

function attemptBlock(attempt) {
  const answers = list(attempt.answers);
  const shots = [];
  for (let n = 0; n < (attempt.screenshots || 0); n += 1) {   // the program counts screenshots from 0
    const src = `/files/screenshot?attempt=${encodeURIComponent(attempt.id)}&n=${n}`;
    shots.push(el("li", null,
      el("a", { href: src, target: "_blank", rel: "noopener noreferrer" }, `Screenshot ${n + 1}`,
        el("img", { src, alt: `Screenshot ${n + 1} of this attempt`, loading: "lazy" }))));
  }
  return el("article", { class: "attempt" },
    el("h3", { text: `${modeName(attempt.mode) || "Attempt"}, ${when(attempt.at)}` }),
    el("p", null, "Result: ", el("strong", { text: resultName(attempt.status) || "Unknown" }), attempt.reason ? `. ${attempt.reason}` : ""),
    attempt.final_url && webAddress(attempt.final_url) ? el("p", null, outside(attempt.final_url, "Page the run ended on")) : null,
    answers.length ? table([
      { head: "Question", lead: true, cell: (a) => a.label },
      { head: "Answer", cell: (a) => el("div", null,
        el("span", { class: "pre", text: shown(a.value) || "No answer" }),
        a.error ? el("div", { class: "need", text: `Error: ${a.error}` }) : null) },
      { head: "Where it came from", cell: (a) => BASES[a.basis] || a.basis || "" },
    ], answers) : empty("No answers were recorded."),
    shots.length ? el("ul", { class: "shots" }, shots) : null);
}

/* ---- held -------------------------------------------------------------------------------------------------------- */

async function viewHeld(page) {
  const data = await api("/api/held");
  if (!page.alive()) return;
  const groups = list(data.groups).filter((g) => list(g.jobs).length);
  if (!groups.length) {
    page.draw(empty("No jobs are held."));
    return;
  }
  const sections = groups.map((group) => {
    const heading = el("h2", { tabindex: "-1", text: `${group.title} (${count(group.jobs.length)})` });
    return { kind: group.kind, heading, node: el("section", null, heading,
      el("p", { text: group.explain }),
      group.kind === "questions" ? el("p", null, el("a", { href: "#/questions" }, "Answer the questions")) : null,
      table([
        { head: "Company", cls: "c-company", cell: (j) => j.company },
        { head: "Title", lead: true, cell: (j) => jobLink(j) },
        { head: "Posting", cls: "nowrap", cell: (j) => outside(j.url, "Posting", `Posting for ${j.title} at ${j.company}, opens in a new tab`) },
        { head: "Status", cell: statusText },
        { head: "Reason", cell: (j) => j.reason },
        { head: "Posted", cls: "nowrap", cell: (j) => when(j.posted) },
      ], group.jobs)) };
  });
  page.draw(sections.map((s) => s.node));
  const wanted = sections.find((s) => s.kind === page.at.params.get("kind"));
  if (wanted) {
    wanted.heading.scrollIntoView();
    wanted.heading.focus({ preventScroll: true });
  }
}

/* ---- submitted --------------------------------------------------------------------------------------------------- */

async function viewSubmitted(page) {
  const data = await api("/api/submissions");
  if (!page.alive()) return;
  const block = (title, items, none, explain) => section(`${title} (${count(list(items).length)})`,
    explain ? el("p", { text: explain }) : null,
    list(items).length ? table([
      { head: "Time", cls: "nowrap", cell: (i) => when(i.at) },
      { head: "Company", cls: "c-company", cell: (i) => i.job.company },
      { head: "Title", lead: true, cell: (i) => jobLink(i.job) },
      { head: "Posting", cls: "nowrap", cell: (i) => outside(i.job.url, "Posting", `Posting for ${i.job.title} at ${i.job.company}, opens in a new tab`) },
      { head: "System", cls: "nowrap", cell: (i) => i.job.system },
    ], items) : empty(none));
  page.draw(
    block("Sent automatically", data.automatic, "Nothing has been sent automatically."),
    block("Sent by you", data.by_hand, "You haven't marked any job as applied by hand."),
    block("Unclear, check your inbox", data.unclear, "Nothing is unclear.",
      list(data.unclear).length ? "Submit was clicked but no confirmation was seen. Look for an email from the employer before doing anything else." : null));
}

/* ---- questions --------------------------------------------------------------------------------------------------- */

const SCOPES = { general: "Every company", company: "This company", job: "This job" };
const SOURCES = { "setup answers": "your setup answers", model: "the model, so check it" };

function answerFields(question) {
  const name = newId("answer");
  const options = list(question.options);
  const many = question.kind === "checkbox" && options.length > 0;
  const choices = question.kind === "checkbox_single" ? [["yes", "Yes"], ["no", "No"]] : options.map((o) => [o, o]);
  const legend = "Your answer";

  if (many || (choices.length && choices.length <= 8)) {
    const inputs = choices.map(([value]) => el("input", { type: many ? "checkbox" : "radio", name, value }));
    return {
      node: el("fieldset", null, el("legend", { text: legend }),
        choices.map(([, text], i) => el("label", { class: "choice" }, inputs[i], el("span", { text })))),
      get() {
        const picked = inputs.filter((i) => i.checked).map((i) => i.value);
        return many ? (picked.length ? picked : null) : picked[0] ?? null;
      },
      set(value) {
        const wanted = [value].flat().map(String);
        for (const input of inputs) input.checked = wanted.includes(input.value);
      },
    };
  }
  let control;
  if (choices.length) {
    control = el("select", { id: name }, el("option", { value: "" }, "Choose one"),
      choices.map(([value, text]) => el("option", { value }, text)));
  } else if (question.kind === "textarea") {
    control = el("textarea", { id: name });
  } else {
    control = el("input", { type: "text", id: name, autocomplete: "off" });
  }
  return {
    node: el("div", { class: "field wide" }, el("label", { for: name }, legend), control),
    get: () => (control.value.trim() ? control.value : null),
    set(value) { control.value = shown(value); },
  };
}

/* The value a suggestion stands for, or null when the form can't take it. */
function suggested(question) {
  let value = question.suggestion;
  if (value === null || value === undefined || value === "" || (Array.isArray(value) && !value.length)) return null;
  if (question.kind === "checkbox_single") {
    value = value === true ? "yes" : value === false ? "no" : String(value).toLowerCase();
    return value === "yes" || value === "no" ? value : null;
  }
  const options = list(question.options);
  if (options.length && ![value].flat().every((v) => options.includes(v))) return null;
  return value;
}

function questionBlock(question, answered) {
  const fields = answerFields(question);
  const scopes = list(question.scopes);
  const note = noteLine();
  const save = el("button", { type: "submit" }, "Save answer");
  const dismiss = el("button", { type: "button", class: "plain" }, "Dismiss");
  const scopeName = newId("scope");
  const radios = scopes.map((scope) => el("input", { type: "radio", name: scopeName, value: scope, checked: scopes.length === 1 }));
  const chosenScope = () => radios.find((r) => r.checked)?.value;
  const refresh = () => { save.disabled = !chosenScope(); };
  refresh();

  const value = suggested(question);
  const rawSuggestion = shown(question.suggestion);
  let suggestion = null;
  if (rawSuggestion) {
    const source = question.source && question.source !== "none" ? (SOURCES[question.source] || question.source) : "";
    if (question.legal) {
      suggestion = el("div", { class: "suggestion" },
        el("p", null, "Your saved answer: ", el("strong", { class: "pre", text: rawSuggestion })),
        value === null ? el("p", { class: "soft", text: "It doesn't match the choices here, so answer by hand." })
          : el("p", null, el("button", { type: "button", class: "plain", onclick: () => { fields.set(value); note.say("Filled in. Check it, then save."); } }, "Use it")));
    } else {
      suggestion = el("div", { class: "suggestion" },
        el("p", null, "Suggestion: ", el("strong", { class: "pre", text: question.kind === "checkbox_single" && value ? (value === "yes" ? "Yes" : "No") : rawSuggestion })),
        source ? el("p", { class: "soft", text: `From ${source}` }) : null);
      if (value !== null) fields.set(value);
    }
  }

  const jobs = list(question.jobs);
  const block = el("article", { class: "question" });
  const finish = (button, body, message) => working(button, note, async () => {
    await api("/api/question", body);
    announce(message);
    answered();
  }).then(refresh);

  const form = el("form", {
    onsubmit: (event) => {
      event.preventDefault();
      const answer = fields.get();
      if (answer === null) return note.say(question.kind === "checkbox" && list(question.options).length ? "Choose at least one option." : "Give an answer first.", "bad");
      if (!chosenScope()) return note.say("Choose how widely the answer may be used.", "bad");
      return finish(save, { id: question.id, action: "approve", value: answer, scope: chosenScope() }, "Answer saved.");
    },
    onchange: refresh,
  },
  suggestion,
  fields.node,
  el("fieldset", null, el("legend", { text: "Use this answer for" }),
    radios.map((radio) => el("label", { class: "choice" }, radio, SCOPES[radio.value] || radio.value))),
  el("div", { class: "actions" }, save, dismiss),
  note);
  dismiss.addEventListener("click", () => finish(dismiss, { id: question.id, action: "skip" }, "Question dismissed. A later run will ask it again."));

  add(block, [
    el("h3", { class: "pre", text: question.label }),
    el("p", { class: "soft" }, question.company || "Company unknown",
      question.legal ? [". ", el("span", { class: "need", text: "Legal question: answer only what you know to be true." })] : null),
    jobs.length ? el("ul", null, jobs.map((j) => el("li", null, jobLink({ id: j.job_id, title: j.title })))) : null,
    form,
  ]);
  return block;
}

async function viewQuestions(page) {
  const data = await api("/api/questions");
  if (!page.alive()) return;
  const questions = list(data.questions);
  const heading = el("h2", { tabindex: "-1" });
  const holder = el("div");
  const done = noteLine();
  let left = questions.length;
  const title = () => { heading.textContent = `Waiting for your answer (${count(left)})`; };
  title();
  if (!questions.length) holder.append(empty("No questions are waiting."));
  for (const question of questions) {
    let block = null;
    block = questionBlock(question, () => {
      if (!page.alive()) return;
      // one answer can settle the same question elsewhere, but redrawing would lose what is typed in the other forms
      block.remove();
      left -= 1;
      title();
      done.say(left ? "Done. Reload the page to see whether that settled other questions too." : "Done. No questions are waiting.", "good");
      heading.focus();
    });
    holder.append(block);
  }

  const essays = list(data.essays);
  page.draw(
    el("section", null, heading, done, holder),
    section("Essay questions",
      essays.length ? [el("p", { text: "These are kept for you to write yourself, on the employer's page." }),
        essays.map((essay) => el("div", { class: "entry" },
          el("h3", null, essay.job.company ? `${essay.job.company}: ` : "", jobLink(essay.job)),
          el("p", null, outside(essay.job.url, "Open the posting", `Open the posting for ${essay.job.title} in a new tab`)),
          el("ul", null, list(essay.questions).map((text) => el("li", { class: "pre", text })))))]
        : empty("No essay questions are waiting.")));
}

/* ---- tests ------------------------------------------------------------------------------------------------------- */

const CODE_STATES = { never: "Never run", running: "Running now", passed: "Passed", failed: "Failed" };

async function viewTests(page) {
  const data = await api("/api/tests");
  if (!page.alive()) return;
  const code = data.code || { state: "never" };
  const note = noteLine();
  const button = el("button", { type: "button" }, "Run the code tests");
  button.disabled = code.state === "running";
  const state = el("div");
  const log = el("pre", { class: "log", tabindex: "0", "aria-label": "Test log", hidden: true });

  const drawState = (now) => {
    const cls = now.state === "failed" ? "need" : now.state === "passed" ? "done" : null;
    state.replaceChildren(facts([
      ["Last result", el("span", { class: cls, text: CODE_STATES[now.state] || now.state })],
      now.at ? ["When", when(now.at)] : null,
      now.state === "passed" || now.state === "failed" ? ["Tests", `${count(now.passed)} passed, ${count(now.failed)} failed`] : null,
      now.seconds ? ["Took", `${Math.round(now.seconds)} seconds`] : null,
      now.summary ? ["Summary", now.summary] : null,
    ].filter(Boolean)));
  };
  drawState(code);

  button.addEventListener("click", () => working(button, note, async () => {
    await api("/api/code-tests", {});
    note.say("Started.", "good");
    drawState({ state: "running" });
    run = { running: true, kind: "code_tests" };
    pollRun();
  }).then(() => { button.disabled = Boolean(run && run.running && run.kind === "code_tests"); }));

  watchRun = (now, finished) => {
    if (now.kind === "code_tests") {
      const lines = list(now.log).join("\n");
      log.hidden = !lines;
      if (log.textContent !== lines) {
        log.textContent = lines;
        log.scrollTop = log.scrollHeight;
      }
      button.disabled = now.running;
    }
    if (finished) {
      api("/api/tests").then((fresh) => {
        if (!page.alive()) return;
        if (now.kind === "code_tests") {
          drawState(fresh.code || { state: "never" });
          note.say("Finished.", "good");
        } else drawRuns(fresh);
      }).catch((error) => { if (page.alive()) note.say(error.message, "bad"); });
    }
  };

  const runs = el("div");
  const drawRuns = (fresh) => {
    const rows = list(fresh.dry_runs);
    const totals = Object.entries(fresh.totals || {});
    runs.replaceChildren();
    add(runs, [
      totals.length ? el("p", { text: `Latest results: ${totals.map(([status, n]) => `${count(n)} ${resultName(status).toLowerCase()}`).join(", ")}.` }) : null,
      rows.length ? table([
        { head: "When", cls: "nowrap", cell: (r) => when(r.at) },
        { head: "Company", cls: "c-company", cell: (r) => r.job.company },
        { head: "Job", lead: true, cell: (r) => jobLink(r.job) },
        { head: "Result", cls: "nowrap", cell: (r) => resultName(r.status) },
        { head: "Reason", cell: (r) => r.reason },
        { head: "Answers", cls: "num", cell: (r) => count(r.answers) },
        { head: "Errors", cls: "num", cell: (r) => el("span", { class: r.errors ? "need" : null, text: count(r.errors) }) },
        { head: "Screenshots", cls: "num", cell: (r) => count(r.screenshots) },
      ], rows) : empty("No dry runs yet. Open a Greenhouse or Ashby job to start one."),
    ]);
  };
  drawRuns(data);

  page.draw(section("Practice runs on real forms", runs), section("Code tests", state, el("div", { class: "actions" }, button), note, log));
}

/* ---- resumes ----------------------------------------------------------------------------------------------------- */

const PARSED = { ready: "Up to date", outdated: "Out of date", missing: "Not made yet" };

function fileSize(bytes) {
  if (!bytes) return "";
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1048576).toFixed(1)} MB`;
}

async function viewResumes(page) {
  const data = await api("/api/resumes");
  if (!page.alive()) return;
  const columns = (tailored) => [
    { head: tailored ? "Key" : "Type", lead: true, cell: (r) => el("span", null, r.key, r.fallback ? el("span", { class: "soft", text: " (used when no other fits)" }) : null) },
    tailored ? { head: "Made for", cell: (r) => (r.job ? el("span", null, r.job.company ? `${r.job.company}: ` : "", jobLink(r.job)) : "") } : null,
    { head: "File", cell: (r) => (r.exists ? r.file : el("span", { class: "need", text: `${r.file || "File"} is missing` })) },
    { head: "Changed", cell: (r) => when(r.modified) },
    { head: "Size", cls: "num", cell: (r) => fileSize(r.size) },
    { head: "Parsed copy", cell: (r) => el("span", { class: r.parsed === "ready" ? null : "need", text: PARSED[r.parsed] || r.parsed }) },
    { head: "Jobs using it", cls: "num", cell: (r) => count(r.jobs) },
    { head: "Problem", cell: (r) => (r.problem ? el("span", { class: "need", text: r.problem }) : "") },
    { head: "Open", cell: (r) => (r.exists ? el("a", { href: `/files/resume?key=${encodeURIComponent(r.key)}`, target: "_blank", rel: "noopener noreferrer", "aria-label": `Open the ${r.key} resume in a new tab` }, "Open") : "") },
  ].filter(Boolean);
  page.draw(
    section("Resume types", list(data.types).length ? table(columns(false), data.types) : empty("No resume types are set up.")),
    section("Tailored resumes", list(data.tailored).length ? table(columns(true), data.tailored) : empty("No tailored resumes yet.")));
}

/* ---- progress ---------------------------------------------------------------------------------------------------- */

async function viewProgress(page) {
  const data = await api("/api/progress");
  if (!page.alive()) return;
  document.getElementById("nav-progress").hidden = !data.available;
  if (!data.available) {
    page.draw(empty("There is no project plan to show."));
    return;
  }
  const req = data.requirements || { done: 0, total: 0 };
  page.draw(
    section("Requirements",
      el("p", { text: `${count(req.done)} of ${count(req.total)} done` }),
      req.total ? el("progress", { max: req.total, value: req.done, "aria-label": "Requirements done" }) : null),
    section("Phases", list(data.phases).length ? table([
      { head: "Phase", cls: "nowrap", cell: (p) => p.number },
      { head: "Name", lead: true, cell: (p) => p.name },
      { head: "Goal", cell: (p) => p.goal },
      { head: "Status", cell: (p) => el("span", { class: /^(done|complete)/i.test(p.status || "") ? "done" : null, text: p.status }) },
    ], data.phases) : empty("No phases are listed.")),
    el("div", { class: "two" },
      section("Next", list(data.todo).length ? el("ul", null, data.todo.map((text) => el("li", { text }))) : empty("Nothing is listed.")),
      section("Finished lately", list(data.recent).length ? table([
        { head: "Date", cls: "nowrap", cell: (r) => when(r.date) },
        { head: "What", lead: true, cell: (r) => r.description },
      ], data.recent) : empty("Nothing is listed."))));
}

/* ---- settings ---------------------------------------------------------------------------------------------------- */

function field(label, input, hint) {
  const id = newId("field");
  input.id = id;
  const help = hint ? el("p", { class: "hint", id: `${id}-hint`, text: hint }) : null;
  if (help) input.setAttribute("aria-describedby", help.id);
  return el("div", { class: "field" }, el("label", { for: id }, label), input, help);
}

const passwordInput = () => el("input", { type: "password", autocomplete: "new-password", spellcheck: "false" });

const savedText = (set) => (set ? "A password is saved. Leave empty to keep it." : "No password is saved yet.");

function passwordProblem(password) {
  if (password.length < 12 || password.length > 64) return "The password must be 12 to 64 characters long.";
  if (/\s/.test(password)) return "The password can't contain spaces.";
  if (!/[a-z]/.test(password) || !/[A-Z]/.test(password) || !/[0-9]/.test(password) || !/[^A-Za-z0-9]/.test(password)) {
    return "The password needs a small letter, a capital, a digit and a symbol.";
  }
  return "";
}

async function viewSettings(page) {
  const data = await api("/api/settings");
  if (!page.alive()) return;
  page.draw(
    el("p", { text: "Passwords are saved only on this computer, as plain text, in files git ignores. This page never shows a saved password." }),
    el("div", { class: "two" }, workdayForm(data.workday || {}), gmailForm(data.gmail || {})));
}

function workdayForm(saved) {
  const email = el("input", { type: "email", autocomplete: "off", value: saved.email || "" });
  const first = passwordInput();
  const second = passwordInput();
  const create = el("input", { type: "checkbox", checked: Boolean(saved.create_accounts) });
  const state = el("p", { class: "hint", text: savedText(saved.password_set) });
  const note = noteLine();
  const button = el("button", { type: "submit" }, "Save Workday settings");
  const form = el("form", {
    novalidate: true,
    onsubmit: (event) => {
      event.preventDefault();
      const body = { email: email.value.trim(), create_accounts: create.checked };
      if (first.value || second.value) {
        if (first.value !== second.value) return note.say("The two passwords are not the same.", "bad");
        const problem = passwordProblem(first.value);
        if (problem) return note.say(problem, "bad");
        body.password = first.value;
      }
      return working(button, note, async () => {
        const request = api("/api/settings/workday", body);
        first.value = "";
        second.value = "";
        delete body.password;
        const now = await request;
        const workday = now.workday || now;
        email.value = workday.email || "";
        create.checked = Boolean(workday.create_accounts);
        state.textContent = savedText(workday.password_set);
        note.say("Workday settings saved.", "good");
      });
    },
  },
  field("Email", email),
  state,
  field("New password", first, "12 to 64 characters, no spaces, with a small letter, a capital, a digit and a symbol."),
  field("New password again", second),
  el("label", { class: "choice" }, create, "The program may create accounts and accept Workday's account terms"),
  el("div", { class: "actions" }, button),
  note);
  return section("Workday", form);
}

function gmailForm(saved) {
  const address = el("input", { type: "email", autocomplete: "off", value: saved.address || "" });
  const password = passwordInput();
  const state = el("p", { class: "hint", text: savedText(saved.password_set) });
  const note = noteLine();
  const button = el("button", { type: "submit" }, "Save Gmail settings");
  const test = el("button", { type: "button", class: "plain" }, "Test the connection");
  const tested = noteLine();
  test.addEventListener("click", () => working(test, tested, async () => {
    const result = await api("/api/settings/gmail/test", {});
    tested.say(result.message || (result.ok ? "The connection works." : "The connection failed."), result.ok ? "good" : "bad");
  }));
  const form = el("form", {
    novalidate: true,
    onsubmit: (event) => {
      event.preventDefault();
      tested.say("");
      const body = { address: address.value.trim() };
      if (password.value) body.password = password.value;
      return working(button, note, async () => {
        const request = api("/api/settings/gmail", body);
        password.value = "";
        delete body.password;
        const now = await request;
        const gmail = now.gmail || now;
        address.value = gmail.address || "";
        state.textContent = savedText(gmail.password_set);
        note.say("Gmail settings saved.", "good");
      });
    },
  },
  field("Address", address),
  state,
  field("New app password", password, "An app password is a separate password that Google makes for one program."),
  el("div", { class: "actions" }, button),
  note);
  return section("Gmail", form,
    el("p", { class: "hint", text: "The test uses the saved settings, so save first." }),
    el("div", { class: "actions" }, test), tested);
}

/* ---- start ------------------------------------------------------------------------------------------------------- */

document.getElementById("skip").addEventListener("click", (event) => {
  event.preventDefault();   // the hash picks the view, so the link must not change it
  main.focus();
});
window.addEventListener("hashchange", () => show(true));
api("/api/progress").then((data) => { document.getElementById("nav-progress").hidden = !data.available; }).catch(() => {});
show(false);
