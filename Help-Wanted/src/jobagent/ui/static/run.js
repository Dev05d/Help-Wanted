/* Home's "Run the program": start, stop, continue, and what it is doing while it works. */
import { api, askFirst, button, el, noteLine, plural, pollRun, runStarted, working } from "/core.js";

const chosen = { mode: "practice", most: "5", show: false };   // stays as the owner left it, between redraws and visits
const UNDONE = { stopped: "was stopped", crashed: "crashed", interrupted: "was interrupted" };
const MODES = [["practice", "Practice", "Forms are filled in, nothing is sent."], ["real", "Real", "Sends applications in your name."]];

const modeChoice = () => el("fieldset", null, el("legend", { text: "Kind of run" }), MODES.map(([value, name, about]) => {
  const radio = el("input", { type: "radio", name: "run-mode", value, onchange: () => { chosen.mode = value; } });
  radio.checked = chosen.mode === value;
  return el("label", { class: "choice" }, radio, el("span", null, el("strong", { text: name }), " ", about));
}));

function howMany() {
  const input = el("input", { type: "text", inputmode: "numeric", id: "run-most", "aria-describedby": "run-most-hint",
    oninput: () => { chosen.most = input.value; } });
  input.value = chosen.most;
  return el("div", { class: "field run-most" }, el("label", { for: "run-most", text: "How many applications" }), input,
    el("p", { class: "hint", id: "run-most-hint", text: "Leave empty for every ready job." }));
}

function showChoice() {
  const box = el("input", { type: "checkbox", "aria-describedby": "run-show-hint", onchange: () => { chosen.show = box.checked; } });
  box.checked = chosen.show;
  return [el("label", { class: "check" }, box, "Show the browser window"),
    el("p", { class: "hint", id: "run-show-hint", text: "Shown: you can watch it and solve a CAPTCHA. Hidden: a form with a CAPTCHA is left for you. "
      + "To change this during a run, stop it and continue." })];
}

/* the number typed: null for every ready job, undefined when it is no number from 1 to 500 */
function typed() {
  const text = chosen.most.trim();
  if (!text) return null;
  return /^\d{1,3}$/.test(text) && +text >= 1 && +text <= 500 ? +text : undefined;
}

export function runPanel() {
  const note = noteLine(), body = el("div"), ask = el("div");
  const heading = el("h2", { tabindex: "-1", text: "Run the program" });
  const log = el("pre", { class: "log", tabindex: "0", "aria-label": "What the program is doing" });
  const logBox = el("details", { class: "fold" }, el("summary", null, "Live log"), log);
  const node = el("section", { class: "panel" }, heading, body, ask, note, logBox);
  let drawn = "", wasRunning = null;

  /* a button that starts a run; a real one asks first and says how many it may send */
  function starter(label, mode, resume, last, cls) {
    const pressed = button(label, () => {
      note.say("");
      ask.replaceChildren();
      const most = resume ? null : typed();
      if (most === undefined) return note.say("Enter a whole number from 1 to 500, or leave it empty for every ready job.", "bad");
      const real = (mode || chosen.mode) === "real";
      const send = (by) => working(by, note, async () => {
        await api("/api/run/start", { mode: real ? "real" : "practice", show: chosen.show, resume, most, confirm: real });
        note.say("");
        runStarted("run", real ? "Real run" : "Practice run");
      });
      if (!real) return send(pressed);
      const left = last.target === null ? null : Math.max(0, last.target - last.counted);
      const how = !resume ? (most ? `up to ${plural(most, "application")}` : "an application to every ready job, up to any limit in your settings,")
        : left === null ? "applications to every ready job that is left" : `up to ${plural(left, "more application")}`;
      askFirst(ask, pressed, `${resume ? "Continue the real run" : "Start a real run"}? It clicks Submit and sends ${how} in your name.`,
        "Yes, send applications", send);
    }, cls);
    return pressed;
  }

  function stopping(run) {
    if (run.kind === "code_tests") return [el("p", { text: "The program checks are running. Start a run when they finish." })];
    const what = run.kind === "dry_run" ? `A practice run of one job is going: ${run.title}.`
      : run.title === "Real run" ? "A real run is going. It clicks Submit and sends applications in your name."
        : "A practice run is going. Forms are filled in, nothing is sent.";
    const stop = (force) => (by) => working(by, note, async () => {
      await api("/api/run/stop", { force });
      note.say("");
      await pollRun();
    });
    if (!run.stopping) {
      const pressed = button("Stop", () => stop(false)(pressed));
      return [el("p", null, el("strong", { text: what })), el("div", { class: "actions" }, pressed)];
    }
    const pressed = button("Stop at once", () => askFirst(ask, pressed,
      "Stop at once? The program is ended where it is. An application being sent at that moment goes on your Check your inbox list.",
      "Yes, stop at once", stop(true)));
    return [el("p", null, el("strong", { text: what })), el("p", { text: "Stopping at the next safe point…" }),
      el("div", { class: "actions" }, pressed)];
  }

  function controls(run) {
    if (run.running) return stopping(run);
    const last = run.last || { state: "never" };
    if (last.state === "running") return [el("p", { text: "A run is going in a terminal. Stop it there with Ctrl+C." })];
    const broke = run.exit && !run.stopping && run.kind !== "code_tests"
      ? el("p", { class: "note bad" }, "It stopped with an error. The end of what it printed, below, says why. ",
        el("a", { href: "#/problems" }, "See Problems")) : null;
    if (!UNDONE[last.state]) {
      return [broke, modeChoice(), howMany(), showChoice(), el("div", { class: "actions" }, starter("Start", null, false, last, "main"))];
    }
    const mode = last.mode === "submit" ? "real" : "practice";
    return [broke,
      el("p", null, el("strong", { text: `The last ${mode} run ${UNDONE[last.state]}: ${last.finished} finished, ${last.unfinished} not finished.` })),
      howMany(), el("p", { class: "hint", text: "The number is for starting over. Continuing keeps the number the run was started with." }),
      showChoice(),
      el("div", { class: "actions" }, starter("Continue where it stopped", mode, true, last, "main"), starter("Start over", mode, false, last)),
      el("details", { class: "fold" }, el("summary", null, "Choose a different kind of run"), modeChoice(),
        el("div", { class: "actions" }, starter("Start", null, false, last)))];
  }

  function update(run) {
    const last = run.last || {};
    const key = JSON.stringify([run.running, run.kind, run.stopping, run.exit, last.state, last.mode, last.finished, last.unfinished]);
    if (key !== drawn) {   // not on every poll, so that what the owner is using stays put
      const held = body.contains(document.activeElement) || ask.contains(document.activeElement);
      drawn = key;
      ask.replaceChildren();
      body.replaceChildren(...controls(run).flat().filter(Boolean));
      if (held) (body.querySelector("button") || heading).focus();
    }
    const text = run.kind === "code_tests" ? "" : (run.log || []).join("\n");
    logBox.hidden = !text;
    if (run.running !== wasRunning) {
      wasRunning = run.running;
      logBox.open = Boolean(run.running || (run.exit && !run.stopping));
    }
    if (log.textContent !== text) {
      const atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 8;   // a reader who scrolled up is left there
      log.textContent = text;
      if (atEnd) log.scrollTop = log.scrollHeight;
    }
  }

  return { node, update, focus: () => heading.focus({ preventScroll: true }) };
}
