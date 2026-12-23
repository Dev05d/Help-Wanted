/* How far the project is: what is next, the phases in order, and what was finished lately. */
import { ago, api, count, el, empty, pageHead, panel, tag } from "/core.js";

function state(status) {
  if (/^(done|complete)/i.test(status)) return { cls: "done", word: "Done", kind: "ready" };
  if (/^in progress/i.test(status)) return { cls: "doing", word: "In progress", kind: "need" };
  if (/^deferred/i.test(status)) return { cls: "later", word: "Put off", kind: "" };
  return { cls: "todo", word: status || "Not started", kind: "" };
}

function phase(item) {
  const now = state(item.status || "");
  return el("li", { class: `phase ${now.cls}` },
    el("div", { class: "phase-head" }, el("h3", { text: `${item.number}. ${item.name}` }), tag(now.word, now.kind)),
    item.goal ? el("p", { class: "soft", text: item.goal }) : null);
}

export async function view(page) {
  const data = await api("/api/progress");
  if (!page.alive()) return;
  const head = pageHead("Progress", "What is being built, and how far along it is.");
  if (!data.available) return page.draw(head, panel(null, empty("There's no project plan to show here.")));
  const { done, total } = data.requirements;
  page.draw(head,
    panel("Next up", data.todo.length ? el("ul", { class: "next" }, data.todo.map((text) => el("li", { text })))
      : empty("Nothing is listed.")),
    panel("The plan",
      total ? [el("p", { text: `${count(done)} of ${count(total)} requirements done` }),
        el("progress", { max: total, value: done, "aria-label": "Requirements done" })] : null,
      data.phases.length ? el("ol", { class: "phases" }, data.phases.map(phase)) : empty("No phases are listed.")),
    panel("Finished lately", data.recent.length ? el("ul", { class: "finished" }, data.recent.map((r) =>
      el("li", null, el("span", { class: "soft small" }, ago(r.date)), el("span", { text: r.description }))))
      : empty("Nothing is listed.")));
}
