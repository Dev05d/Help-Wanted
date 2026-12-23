/* The resume files: which jobs each one is for, and anything wrong with one. */
import { ago, api, count, el, empty, jobHref, pageHead, panel, plural } from "/core.js";

const NAMES = { swe: "Software engineering", cyber: "Cybersecurity", generic: "General", ai: "AI and machine learning",
  aiml: "AI and machine learning", ml: "Machine learning", appsec: "Application security", data: "Data" };
const resumeName = (key) => NAMES[key.toLowerCase()] || key.replace(/[_-]+/g, " ");
const PARSE = "uv run jobagent resume parse";

/* What is wrong with a resume and what to do about it, or null when all is well. */
function trouble(resume) {
  const say = (...words) => el("div", { class: "callout" }, el("p", null, words));
  const command = () => el("code", { text: PARSE });
  if (!resume.exists) {
    return say(`The file is missing. Put it at ${resume.file}. Jobs that need it wait; no other resume is sent instead.`);
  }
  if (/parsed copy/i.test(resume.problem || "")) {
    return say("The program's own copy of this resume can't be read. Run ", command(), " to make it again.");
  }
  if (resume.problem) return say(resume.problem);
  if (resume.parsed === "outdated") return say("The file changed. Run ", command(), " so the program reads the new version.");
  if (resume.parsed === "missing") return say("The program hasn't read this file yet. Run ", command(), ".");
  return null;
}

function row(resume, title, use) {
  const file = String(resume.file || "").split("/").pop();
  return el("li", { class: "job" },
    el("div", { class: "job-main" },
      el("h3", null, title),
      el("p", null, use),
      el("p", { class: "job-meta small" }, file, resume.modified ? [" · changed ", ago(resume.modified)] : null),
      trouble(resume)),
    el("div", null, resume.exists
      ? el("a", { class: "button", href: `/files/resume?key=${encodeURIComponent(resume.key)}`, target: "_blank",
        rel: "noopener noreferrer", "aria-label": `Open the ${resumeName(resume.key)} resume in a new tab` }, "Open")
      : null));
}

const openJobs = (n) => `${count(n)} open ${n === 1 ? "job" : "jobs"}`;

export async function view(page) {
  const data = await api("/api/resumes");
  if (!page.alive()) return;
  const types = data.types || [];
  const tailored = data.tailored || [];
  const allWell = types.length && ![...types, ...tailored].some(trouble);

  const main = types.map((r) => {
    let use = r.jobs ? `For ${openJobs(r.jobs)}` : "No open jobs need it right now";
    if (r.fallback) use = r.jobs ? `Used when no other fits · ${openJobs(r.jobs)}` : "Used when no other fits";
    return row(r, resumeName(r.key), use);
  });
  const own = tailored.map((r) => {
    const job = r.job;
    return row(r, job ? el("a", { href: jobHref(job.id) }, job.title || "Untitled job") : "A job that is no longer listed",
      job ? job.company : "");
  });
  const where = "To use a different resume for one job, save it as materials/tailored/<job ID>.pdf. " +
    "The job ID is at the end of that job page's address.";

  page.draw(
    pageHead("Resumes", "The files the program sends with applications, and which jobs get which."),
    panel("Your resumes",
      types.length ? el("ul", { class: "jobs" }, main) : empty("No resumes are set up yet."),
      allWell ? el("p", { class: "soft small",
        text: `All ${plural(types.length + tailored.length, "resume is", "resumes are")} up to date.` }) : null),
    tailored.length ? panel("Made for one job", el("ul", { class: "jobs" }, own), el("p", { class: "hint", text: where }))
      : el("p", { class: "soft" }, where));
}
