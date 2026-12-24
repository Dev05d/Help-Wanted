/* Essays: the jobs whose form asks for one. A list of its own, apart from what the program is waiting for. */
import { api, el, empty, jobHref, list, outside, pageHead, panel, places } from "/core.js";

function essayPanels(essays) {
  if (!essays.length) return panel(null, empty("No essays are waiting."));
  return essays.map(({ job, questions }) => el("section", { class: "panel needs-essay" },
    el("h2", { text: job.company || "Company unknown" }),
    el("p", null, el("a", { class: "job-title", href: jobHref(job.id) }, job.title || "Untitled job"),
      places(job.locations) ? el("span", { class: "soft", text: ` · ${places(job.locations)}` }) : null),
    list(questions).length ? el("ul", null, list(questions).map((text) => el("li", { class: "pre", text })))
      : el("p", { class: "soft", text: "Open the form to see what it asks." }),
    el("div", { class: "actions" },
      outside(job.url, "Open the form", `Open the form for ${job.title} at ${job.company} in a new tab`, "button"),
      el("a", { href: jobHref(job.id), "aria-label": `Job page for ${job.title} at ${job.company}` }, "Job page"))));
}

export async function view(page) {
  const essays = list((await api("/api/questions")).essays);
  if (!page.alive()) return;
  page.draw(pageHead("Essays", "The program leaves essays to you: write and send them on the employer's page, then mark the job as applied on its page here."),
    essayPanels(essays));
}
