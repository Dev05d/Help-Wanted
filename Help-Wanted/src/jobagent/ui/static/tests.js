/* Practice runs on real forms (nothing sent), and the program's own checks. */
import { ago, api, button, count, el, empty, fold, jobList, jobRow, noteLine, pageHead, panel, plural, resultName, runStarted,
  tag, watchRun, working } from "/core.js";

const KINDS = { dry_run: "ready", needs_approval: "need", failed: "bad", blocked: "bad" };
const SUMMARY = [["dry_run", "filled in"], ["needs_approval", "waiting for your answers"], ["skip", "skipped"],
  ["blocked", "stopped"], ["failed", "failed"]];
const FIRST = 10;

let logOpen = false;   // stays as the owner left it while the run goes on, and between visits
let allRuns = false;

/* the reason itself when it is short, else its first words and the rest folded */
function why(reason) {
  if (!reason) return null;
  if (reason.length <= 120) return el("p", { class: "small soft", text: reason });
  const cut = reason.slice(0, 90);
  return [el("p", { class: "small soft", text: `${cut.slice(0, cut.lastIndexOf(" ") + 1 || cut.length).trim()}…` }),
    fold("Whole reason", el("p", { class: "small", text: reason }))];
}

function runRow(run) {
  return jobRow(run.job, {
    status: tag(resultName(run.status), KINDS[run.status]),
    date: ago(run.at),
    note: [run.answers ? el("span", { class: "small soft", text: plural(run.answers, "answer") }) : null,
      run.errors ? [" ", tag(`${plural(run.errors, "answer")} had a problem`, "bad")] : null,
      run.status !== "dry_run" ? why(run.reason) : null],
  });
}

function practice(data) {
  const runs = data.dry_runs || [];
  if (!runs.length) return [empty("No practice runs yet. Open a Greenhouse or Ashby job to start one.")];
  const totals = data.totals || {};
  const parts = SUMMARY.filter(([status]) => totals[status]).map(([status, words]) => `${count(totals[status])} ${words}`);
  for (const [status, n] of Object.entries(totals)) {
    if (!SUMMARY.some(([known]) => known === status)) parts.push(`${count(n)} ${resultName(status).toLowerCase()}`);
  }
  const rest = runs.slice(FIRST);
  let more = null;
  if (rest.length) {
    more = fold(`Show ${count(rest.length)} more`, jobList(rest.map(runRow)));
    more.open = allRuns;
    more.addEventListener("toggle", () => { allRuns = more.open; });
  }
  const summary = el("p", null, el("strong", { text: `${parts.join(", ")}.` }));
  return [summary, jobList(runs.slice(0, FIRST).map(runRow)), more].filter(Boolean);
}

/* the last result in one line */
function lastResult(code, running) {
  if (running) return el("p", null, el("strong", { text: "The checks are running now." }));
  if (code.state !== "passed" && code.state !== "failed") return el("p", { text: "The checks haven't been run yet." });
  const at = code.at ? [" ", ago(code.at)] : null;
  const total = code.passed + code.failed;
  if (code.state === "passed") {
    return el("p", null, tag("Passed", "ready"), " ", `All ${plural(total, "check")} passed`, at, ".");
  }
  return el("p", null, tag("Failed", "bad"), " ",
    code.failed ? [`${count(code.failed)} of ${plural(total, "check")} failed`, at, "."]
      : ["The checks didn't finish properly", at, "."]);
}

export async function view(page) {
  let data = await api("/api/tests");
  if (!page.alive()) return;

  const runs = el("div", null, practice(data));
  const result = el("div");
  const note = noteLine();
  const runNote = noteLine();
  const logText = el("pre", { class: "log", tabindex: "0", "aria-label": "What the checks are printing" });
  const logBox = fold("Show what the checks printed", logText);
  logBox.hidden = true;
  logBox.open = logOpen;
  logBox.addEventListener("toggle", () => {
    logOpen = logBox.open;
    logText.scrollTop = logText.scrollHeight;
  });
  let running = data.code.state === "running";
  let opened = false;   // a failed result opens the log once; the owner can close it again
  const start = button("Run the checks", () => working(start, note, async () => {
    await api("/api/code-tests", {});
    note.say("");
    running = true;
    logText.textContent = "";
    draw();
    runStarted("code_tests", "Code tests");
  }).then(() => { start.disabled = running; }), "main");

  function draw() {
    result.replaceChildren(lastResult(data.code, running));
    start.disabled = running;
    if (!running && data.code.state === "failed" && !opened) {
      opened = true;
      logBox.open = true;
    }
  }
  draw();

  watchRun((run, finished) => {
    if (run.kind === "code_tests") {
      const lines = (run.log || []).join("\n");
      logBox.hidden = !lines;
      if (logText.textContent !== lines) {
        logText.textContent = lines;
        logText.scrollTop = logText.scrollHeight;
      }
      if (running !== run.running) {
        running = run.running;
        if (running) opened = false;
        if (running || !finished) draw();
      }
    }
    if (finished) {
      if (run.kind !== "code_tests" && run.exit && !run.stopping) runNote.say("The run stopped with an error. Problems has the details.", "bad");
      api("/api/tests").then((fresh) => {
        if (!page.alive()) return;
        data = fresh;
        if (run.kind !== "code_tests") return runs.replaceChildren(...practice(fresh));
        running = false;
        opened = false;
        draw();
      }).catch((error) => { if (page.alive()) note.say(error.message, "bad"); });
    }
  });

  page.draw(
    pageHead("Tests", "Try the program out without sending anything."),
    panel("Program checks",
      el("p", { class: "soft", text: "Makes sure the program itself works. It uses a made-up applicant and visits no real site." }),
      result,
      el("div", { class: "actions" }, start,
        el("span", { class: "soft small", text: "Takes about 9 minutes. You can keep using the page." })),
      note, logBox),
    panel("Practice runs",
      el("p", { class: "soft", text: "Forms filled in on real company sites. Nothing was sent." }),
      runNote, runs));
}
