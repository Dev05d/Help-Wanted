/* The frame: the side menu, the addresses, and which page is on screen. Each page is a module with view(page). */
import { add, api, cameFrom, count, el, empty, button, pageHead, pollRun, watchRun } from "/core.js";
import { view as home } from "/home.js";
import { view as needs } from "/needs.js";
import { view as essays } from "/essays.js";
import { view as classifier } from "/classifier.js";
import { view as jobs } from "/jobs.js";
import { view as job } from "/job.js";
import { view as sent } from "/sent.js";
import { view as resumes } from "/resumes.js";
import { view as tests } from "/tests.js";
import { view as problems } from "/problems.js";
import { view as progress } from "/progress.js";
import { view as settings } from "/settings.js";

const main = document.getElementById("main");
const menu = document.getElementById("menu");
const menuButton = document.getElementById("menu-button");

const VIEWS = { home, needs, essays, classifier, jobs, job, sent, resumes, tests, problems, progress, settings };
const TITLES = { home: "Home", needs: "Needs you", essays: "Essays", classifier: "Classifier test", jobs: "All jobs", job: "Job", sent: "Sent", resumes: "Resumes", tests: "Tests",
  problems: "Problems", progress: "Progress", settings: "Settings" };
const MOVED = { overview: "home", held: "needs", questions: "needs", submitted: "sent" };
const KINDS = [["questions", "Questions"], ["check_inbox", "Check your inbox"], ["unsure", "Take a look"],
  ["cover_letter", "Cover letters"], ["manual", "Apply by hand"]];

/* ---- the menu ---------------------------------------------------------------------------------------------------- */

let hasPlan = true;
let numbers = null;
let troubles = 0;

function drawMenu(at) {
  const line = (name, badge) => el("li", null, el("a", { href: `#/${name}`, "aria-current": (at.name === name && !(name === "needs" && at.params.get("tab"))) || (at.name === "job" && name === "jobs") ? "page" : null },
    TITLES[name], badge ? el("span", { class: "badge", text: count(badge) }) : null));
  const held = numbers ? Object.fromEntries(numbers.held.map((h) => [h.kind, h.count])) : {};
  if (numbers) held.questions = numbers.questions;
  const c = numbers ? numbers.counts : {};
  const kinds = KINDS.filter(([kind]) => held[kind]);
  const tab = at.params.get("tab");
  menu.replaceChildren(el("ul", null,
    line("home"),
    line("needs"),   // no sum here: one job can wait on several questions
    kinds.length ? el("li", null, el("ul", { class: "sub" }, kinds.map(([kind, label]) => el("li", null,
      el("a", { href: `#/needs?tab=${kind}`, "aria-current": at.name === "needs" && tab === kind ? "page" : null },
        label, el("span", { class: kind === "questions" ? "badge need" : "badge", text: count(held[kind]) })))))) : null,
    line("essays", c.essay),
    line("jobs", c.found),
    line("sent", c.submitted)),
  el("ul", { class: "second" }, line("resumes"), line("tests"), line("classifier"), line("problems", troubles), hasPlan ? line("progress") : null, line("settings")));
}

async function refreshMenu(at) {
  try {
    numbers = await api("/api/overview");
  } catch {
    return;   // the page itself says what is wrong
  }
  try {
    troubles = (await api("/api/problems")).length;
  } catch { /* the Problems page says what is wrong */ }
  if (route().raw === at.raw) drawMenu(at);
}

menuButton.addEventListener("click", () => {
  const open = menuButton.getAttribute("aria-expanded") !== "true";
  menuButton.setAttribute("aria-expanded", String(open));
  document.body.classList.toggle("menu-open", open);
});

/* ---- addresses --------------------------------------------------------------------------------------------------- */

function route() {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const [path] = raw.split("?");
  const params = new URLSearchParams(raw.includes("?") ? raw.slice(raw.indexOf("?") + 1) : "");
  const [first, ...rest] = path.split("/");
  let arg = rest.join("/");
  try {
    arg = decodeURIComponent(arg);
  } catch { /* a broken address stays as it is */ }
  if (first === "questions") params.set("tab", "questions");
  if (first === "held" && params.get("kind")) params.set("tab", params.get("kind"));
  if (["needs", "held"].includes(first) && params.get("tab") === "essay") return { raw, name: "essays", arg, params };   // its old address
  const name = (Object.hasOwn(MOVED, first) && MOVED[first]) || (Object.hasOwn(VIEWS, first) ? first : "home");
  return { raw, name, arg, params };
}

let visit = 0;

/* A page draws once its data is there; until then the old one stays, dimmed. Late answers for a page the owner has left are
   dropped through alive(). */
async function show(moved) {
  const at = route();
  const mine = ++visit;
  watchRun(null);
  document.body.classList.remove("menu-open");
  menuButton.setAttribute("aria-expanded", "false");
  drawMenu(at);
  refreshMenu(at);
  main.classList.add("waiting");
  const page = {
    at,
    alive: () => mine === visit,
    draw(...children) {
      if (!page.alive()) return;
      main.classList.remove("waiting");
      main.replaceChildren();
      add(main, children);
      const heading = main.querySelector("h1");
      if (at.name !== "job" && heading) Object.assign(cameFrom, { href: window.location.hash || "#/home", title: heading.textContent });
      document.title = `${heading ? heading.textContent : TITLES[at.name]} · Help Wanted`;
    },
    /* draw again with fresh data, for example after a change; the message is up to the page */
    async again(...args) {
      if (!page.alive()) return;
      refreshMenu(at);
      await run(page, args);
    },
    refreshMenu: () => refreshMenu(at),
  };
  await run(page, []);
  if (!page.alive()) return;
  if (moved) {
    window.scrollTo(0, 0);
    const heading = main.querySelector("h1");
    if (heading) heading.focus({ preventScroll: true });
  }
  pollRun();
}

async function run(page, args) {
  try {
    await VIEWS[page.at.name](page, ...args);
  } catch (error) {
    if (!page.alive()) return;
    page.draw(pageHead(TITLES[page.at.name]), empty(error.message, button("Try again", () => show(false))));
  }
}

document.getElementById("skip").addEventListener("click", (event) => {
  event.preventDefault();   // the address picks the page, so this link must not change it
  main.focus();
});
window.addEventListener("hashchange", () => show(true));
api("/api/progress").then((plan) => { hasPlan = plan.available; drawMenu(route()); }).catch(() => {});
show(false);
