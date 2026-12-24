/* Classifier test: what the question classifier would have answered in practice runs. It fills in nothing; the owner marks each answer. */
import { ago, api, button, count, el, empty, fold, jobHref, list, newId, noteLine, pageHead, panel, plural, shown, tag, working } from "/core.js";

const said = (value) => (Array.isArray(value) ? value.join(", ") : shown(value));
const blank = (value) => value === null || value === undefined || value === "" || (Array.isArray(value) && !value.length);

function summary(data) {
  const c = data.counts;
  const marked = c.right + c.wrong;
  return panel("So far",
    el("p", { text: `${plural(c.questions, "question")} written down, ${count(c.answered)} answered by the classifier, ${count(marked)} marked by you.` }),
    marked ? el("p", null, el("strong", { text: `${(100 * c.right / marked).toFixed(1)}% right` }), ` (${count(c.right)} of ${count(marked)} marked)`) : null,
    data.on ? null : el("p", { class: "soft", text: "Log-only mode is off, so practice runs write nothing down. Set applying.classifier to log in settings.yaml." }));
}

function questionPanel(q, page) {
  const note = noteLine();
  const choices = list(q.options);
  const parts = [
    el("p", { class: "small soft" }, el("a", { href: jobHref(q.job_id) }, `${q.company || "Company unknown"}: ${q.title || "Untitled job"}`), ` · ${ago(q.at)}`),
    el("h2", { class: "pre", text: q.label }),
    choices.length ? fold(plural(choices.length, "choice"), el("ul", null, choices.map((text) => el("li", { text })))) : null,
  ];
  if (blank(q.value)) {
    parts.push(el("p", { class: "soft", text: q.looked ? "The classifier wasn't sure, so it would ask you." : "The classifier hasn't looked at this one yet." }));
    return el("section", { class: "panel" }, parts);
  }
  const sure = typeof q.sure === "number" ? ` (${Math.round(100 * q.sure)}% sure)` : "";
  parts.push(el("p", null, "It would answer: ", el("strong", { class: "pre", text: said(q.value) }), sure));
  if (q.mark) parts.push(el("p", null, tag(q.mark.right ? "You said right" : "You said wrong", q.mark.right ? "ready" : "bad"), q.mark.answer ? ` Right answer: ${q.mark.answer}` : null));
  const id = newId("right-answer");
  const box = el("input", { id, type: "text", maxlength: "2000", autocomplete: "off" });
  if (q.mark && q.mark.answer) box.value = q.mark.answer;
  const save = (right) => (event) => working(event.currentTarget, note, async () => {
    await api("/api/classifier/mark", { id: q.id, value: q.value, right, answer: right ? "" : box.value });
    await page.again();
  });
  parts.push(el("div", { class: "actions" }, button("Right", save(true)), button("Wrong", save(false))),
    el("label", { for: id, text: "If it's wrong, the right answer (optional)" }), box, note);
  return el("section", { class: "panel" }, parts);
}

export async function view(page) {
  const data = await api("/api/classifier");
  if (!page.alive()) return;
  const all = list(data.questions);
  const open = all.filter((q) => !blank(q.value) && !q.mark);
  const rest = all.filter((q) => blank(q.value) || q.mark);
  page.draw(pageHead("Classifier test", "What the question classifier would have answered in practice runs. It fills in nothing."),
    summary(data),
    all.length ? null : panel(null, empty("No questions yet. Do a practice run of a job first.")),
    open.map((q) => questionPanel(q, page)),
    rest.length ? fold(`${plural(rest.length, "other question")}: marked, unsure or not looked at`, rest.map((q) => questionPanel(q, page))) : null);
}
