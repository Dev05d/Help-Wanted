/* Applications the program couldn't finish: what happened, and a report to copy when asking for a fix. */
import { add, ago, api, button, el, empty, facts, jobHref, list, modeName, noteLine, pageHead, panel, plural, resultName, tag } from "/core.js";

const block = (title, lines, label) => (lines.length ? [el("h3", { text: title }),
  el("pre", { class: "log", tabindex: "0", "aria-label": label || title, text: lines.join("\n") })] : null);

function details(found) {
  const r = found.report, page = r.page || {}, error = r.error || {};
  const fields = list(page.fields).map((f) => `${f.question || "(no label)"} [${f.kind}${f.required ? ", required" : ""}, ${f.filled ? "filled" : "blank"}]`);
  const note = noteLine(), shownText = el("pre", { class: "log", tabindex: "0", "aria-label": "The whole report", text: found.text });
  shownText.hidden = true;
  const copy = button("Copy report", async () => {
    try {
      await navigator.clipboard.writeText(found.text);
      note.say("Report copied.", "good");
    } catch {   // no clipboard: show the text, selected
      shownText.hidden = false;
      window.getSelection().selectAllChildren(shownText);
      note.say("The report is selected below. Copy it with Ctrl+C.");
    }
  });
  return [facts([["Page", page.address || ""], ["Page title", page.title || ""], ["Errors on the page", list(page.errors).join("; ")]]),
    block("Questions on the page", fields), block("What the program did", list(r.steps).map(String), "Steps"),
    error.type ? block("Error", [`${error.type}: ${error.message}`, error.trace || ""]) : null,
    el("div", { class: "actions" }, copy), note, shownText];
}

function entry(report) {
  const job = report.job || {};
  const box = el("div", null, el("p", { class: "soft", text: "Loading…" }));
  const more = el("details", { class: "fold" }, el("summary", null, "Details"), box);
  let loaded = false;
  more.addEventListener("toggle", async () => {
    if (!more.open || loaded) return;
    loaded = true;
    try {
      const found = await api(`/api/problem?id=${encodeURIComponent(report.id)}`);
      box.replaceChildren();
      add(box, details(found));
    } catch (error) {
      loaded = false;
      box.replaceChildren(el("p", { class: "note bad", text: error.message }));
    }
  });
  return panel(el("a", { href: jobHref(job.id) }, `${job.title || "Untitled job"} at ${job.company || "an unknown company"}`),
    el("p", { class: "attempt-line" }, tag(resultName(report.result), "bad"), el("strong", { text: modeName(report.mode) }),
      el("span", { class: "soft" }, ago(report.at)), report.times > 1 ? el("span", { class: "soft", text: `Seen ${plural(report.times, "time")}` }) : null),
    el("p", { class: "pre", text: report.reason }),
    report.doing ? el("p", { class: "soft small", text: `What it was doing: ${report.doing}` }) : null,
    more);
}

export async function view(page) {
  const reports = list(await api("/api/problems"));
  if (!page.alive()) return;
  page.draw(pageHead("Problems", "Applications the program couldn't finish. Reports stay on this computer and hold questions but not answers."),
    reports.length ? reports.map(entry) : empty("No problems recorded."));
}
