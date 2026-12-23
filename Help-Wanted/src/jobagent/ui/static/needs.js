/* Needs you: everything that is waiting for the owner, by kind. Questions come one at a time. */
import { add, announce, api, button, count, el, empty, fold, jobHref, jobList, jobRow, linkButton, list, newId, noteLine,
  outside, pageHead, panel, places, plural, shown, tabs, working } from "/core.js";

const KINDS = [
  ["questions", "Questions", "Answer one question at a time, so the program can finish these forms."],
  ["essay", "Essays", "The program leaves essays to you: write and send them on the employer's page, then mark the job as applied on its page here."],
  ["check_inbox", "Check your inbox", "These may already be sent, so look for a confirmation email before you do anything else."],
  ["unsure", "Take a look", "The program couldn't tell whether you qualify, so read each posting and decide on the job's page."],
  ["cover_letter", "Cover letters", "These need a cover letter, so write one, apply on the employer's page, then mark the job as applied."],
  ["manual", "Apply by hand", "The program couldn't finish these, so apply on the employer's page, then mark each job as applied."],
];
const LONG = 160;

/* what was typed or picked but not saved yet, by question id; it stays while the program's page is open */
const drafts = new Map();

/* ---- job lists --------------------------------------------------------------------------------------------------- */

function reason(text) {
  if (!text) return null;
  if (text.length <= LONG) return el("p", { class: "pre", text });
  const cut = text.slice(0, LONG - 30);
  return [el("p", { text: `${cut.slice(0, cut.lastIndexOf(" ") + 1 || cut.length).trim()}…` }),
    fold("Whole reason", el("p", { class: "pre", text }))];
}

function jobPanel(kind, jobs) {
  if (!jobs.length) return panel(null, empty("Nothing is waiting here."));
  return [
    kind === "check_inbox" ? el("div", { class: "callout" },
      el("p", null, el("strong", { text: "Search your email for each company's name." })),
      el("p", { text: "If a message says your application arrived, open the job and press 'It was sent'. If there is none, check on the employer's page before you apply again, so it isn't sent twice." })) : null,
    panel(null, jobList(jobs.map((job) => jobRow(job, { note: reason(job.reason) })))),
  ];
}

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

/* ---- one question ------------------------------------------------------------------------------------------------ */

const asWords = (q, value) => (q.kind === "checkbox_single" ? { yes: "Yes", no: "No" }[String(value).toLowerCase()] || shown(value) : shown(value));

/* The value a suggestion stands for, or null when the form can't take it. */
function suggested(q) {
  let value = q.suggestion;
  if (value === null || value === undefined || value === "" || (Array.isArray(value) && !value.length)) return null;
  if (q.kind === "checkbox_single") {
    value = value === true ? "yes" : value === false ? "no" : String(value).toLowerCase();
    return value === "yes" || value === "no" ? value : null;
  }
  const options = list(q.options);
  if (options.length && ![value].flat().every((v) => options.includes(v))) return null;
  return value;
}

/* the answer control that fits the kind: {node, get() -> value or null, set(value), focus()} */
function answerControl(q, questionId) {
  const name = newId("answer");
  const options = list(q.options);
  const many = q.kind === "checkbox" && options.length > 0;
  const choices = q.kind === "checkbox_single" ? [["yes", "Yes"], ["no", "No"]] : options.map((o) => [o, o]);

  if (many || (choices.length && choices.length <= 8)) {
    const inputs = choices.map(([value]) => el("input", { type: many ? "checkbox" : "radio", name, value }));
    return {
      node: el("fieldset", { "aria-describedby": questionId },
        el("legend", { class: many ? "needs-legend" : "unseen", text: many ? "Choose all that apply" : "Your answer" }),
        el("div", { class: many && choices.length > 4 ? "needs-grid" : null },
          choices.map(([, text], i) => el("label", { class: "choice" }, inputs[i], el("span", { text }))))),
      get() {
        const picked = inputs.filter((i) => i.checked).map((i) => i.value);
        return many ? (picked.length ? picked : null) : picked[0] ?? null;
      },
      set(value) {
        const wanted = value === null ? [] : [value].flat().map(String);
        for (const input of inputs) input.checked = wanted.includes(input.value);
      },
      focus: () => inputs[0].focus(),
    };
  }
  let control;
  if (choices.length) {
    control = el("select", { id: name }, el("option", { value: "" }, "Choose one"),
      choices.map(([value, text]) => el("option", { value }, text)));
  } else if (q.kind === "textarea") {
    control = el("textarea", { id: name });
  } else {
    control = el("input", { type: "text", id: name, autocomplete: "off" });
  }
  control.setAttribute("aria-describedby", questionId);
  return {
    node: el("div", { class: "field needs-field" }, el("label", { for: name }, "Your answer"), control),
    get: () => (control.value.trim() ? control.value : null),
    set(value) { control.value = value === null ? "" : shown(value); },
    focus: () => control.focus(),
  };
}

/* "Use this answer again?" in words; with one allowed reach it is only said */
function scopeControl(q) {
  const jobs = list(q.jobs);
  const several = jobs.length > 1;
  const words = { general: "For every company", company: `Only for ${q.company}`, job: several ? `Only for this job: ${jobs[0].title}` : "Only for this job" };
  let scopes = list(q.scopes).filter((s) => (s !== "company" || q.company) && (s !== "job" || jobs.length));
  if (!scopes.length) scopes = list(q.scopes);
  if (scopes.length === 1) {
    const only = scopes[0];
    const text = only === "company" ? `This answer will be used only for ${q.company}.`
      : only === "job" ? (several ? `This answer will be used only for one job, ${jobs[0].title}. The others will ask again.` : "This answer will be used only for this job.")
        : "This answer will be used for every company.";
    return { node: el("p", { class: "hint", text }), get: () => only, set() {}, focus() {} };
  }
  const name = newId("scope");
  const radios = scopes.map((value) => el("input", { type: "radio", name, value }));
  return {
    node: el("fieldset", null, el("legend", { text: "Use this answer again?" }),
      el("div", { class: "needs-scopes" }, scopes.map((s, i) => el("label", { class: "choice" }, radios[i], el("span", { text: words[s] || s }))))),
    get: () => radios.find((r) => r.checked)?.value || null,
    set(value) { for (const r of radios) r.checked = r.value === value; },
    focus: () => radios[0].focus(),
  };
}

/* The questions tab: its own state, redrawn inside `holder` without leaving the page. */
function questionFlow(page, first, onCount) {
  let questions = first;
  let at = 0;
  let settled = 0;   // answered or removed during this visit
  let saved = 0;
  let busy = false;
  const holder = el("div", { class: "needs-flow" });

  function go(index, message) {
    at = Math.max(0, Math.min(index, questions.length));
    draw(message);
    const heading = holder.querySelector(".needs-question");
    holder.firstElementChild.scrollIntoView({ block: "nearest" });
    heading.focus({ preventScroll: true });
    announce([message, at < questions.length ? `Question ${settled + at + 1} of ${settled + questions.length}: ${questions[at].label}` : heading.textContent]
      .filter(Boolean).join(" "));
  }

  /* after a save or a removal: fresh questions (one answer can settle several), then the next one in the old order */
  async function moveOn(done, word) {
    const order = questions.map((q) => q.id);
    drafts.delete(done);
    let fresh;
    try {
      fresh = list((await api("/api/questions")).questions);
    } catch {
      fresh = questions.filter((q) => q.id !== done);
    }
    if (!page.alive()) return;
    const here = new Map(fresh.map((q, i) => [q.id, i]));
    for (const id of order) if (!here.has(id)) drafts.delete(id);
    settled += Math.max(0, questions.length - fresh.length);
    const next = order.slice(order.indexOf(done) + 1).find((id) => here.has(id));
    questions = fresh;
    onCount(fresh.length);
    page.refreshMenu();
    const left = fresh.length ? `${plural(fresh.length, "question")} left.` : "No questions left.";
    go(next === undefined ? fresh.length : here.get(next), `${word} ${left}`);
  }

  function endCard(message) {
    const left = questions.length;
    return el("section", { class: "panel needs-ask needs-end" },
      message ? el("p", { class: "note good", text: message }) : null,
      el("h2", { class: "needs-question", tabindex: "-1", text: left ? "That was the last one" : saved ? "All done, thank you" : "No questions are waiting" }),
      el("p", { text: left ? `${plural(left, "question is", "questions are")} still waiting for you. You can go through them now or come back later.`
        : saved ? "The program can carry on with these forms. Nothing has been sent from here." : "There is nothing to answer right now." }),
      el("div", { class: "actions" },
        left ? button("Go through them again", () => go(0), "main") : linkButton("#/jobs?group=ready", "See the jobs that are ready", true),
        left ? linkButton("#/jobs?group=ready", "See the jobs that are ready") : null,
        left ? button("Back", () => go(left - 1), "quiet") : null));
  }

  function card(q, message) {
    const id = newId("question");
    const jobs = list(q.jobs);
    const field = answerControl(q, id);
    const scope = scopeControl(q);
    const note = noteLine();
    const draft = drafts.get(q.id);
    const value = suggested(q);
    const raw = shown(q.suggestion);
    const keep = () => drafts.set(q.id, { value: field.get(), scope: scope.get() });

    let hint = null;
    let legal = null;
    if (q.legal) {
      legal = el("div", { class: "callout" },
        el("p", null, el("strong", { text: "Legal question. " }), "Your answer goes to the employer as your own statement."),
        raw ? el("p", null, "Your saved answer: ", el("strong", { class: "pre", text: asWords(q, q.suggestion) })) : null,
        raw && value === null ? el("p", { text: "It doesn't match the choices here, so choose yourself." }) : null,
        value !== null ? el("p", null, button("Use this answer", () => {
          field.set(value);
          keep();
          note.say("Filled in. Check it, then press Save and next.");
        })) : null);
    } else if (raw) {
      const from = { model: "Suggested by the model, so please check it.", "setup answers": "From your setup answers." }[q.source] || "A suggestion, so please check it.";
      hint = el("p", { class: "hint", text: value === null ? `The suggestion "${raw}" doesn't match the choices here, so choose yourself.` : from });
    }
    if (draft) {
      field.set(draft.value);
      scope.set(draft.scope);
    } else if (!q.legal && value !== null) {
      field.set(value);
    }

    const save = el("button", { type: "submit", class: "main" }, "Save and next");
    const remove = button("Remove this question", () => {
      if (busy) return;
      busy = true;
      working(remove, note, async () => {
        await api("/api/question", { id: q.id, action: "skip" });
        await moveOn(q.id, "Removed.");
      }).finally(() => { busy = false; });
    }, "quiet");
    const removeHint = newId("remove");
    remove.setAttribute("aria-describedby", removeHint);
    const move = (to) => () => { if (!busy) go(to); };
    const back = button("Back", move(at - 1));
    back.disabled = at === 0;

    const form = el("form", {
      oninput: keep,
      onchange: keep,
      onsubmit: (event) => {
        event.preventDefault();
        if (busy) return;
        const answer = field.get();
        const reach = scope.get();
        if (answer === null) {
          field.focus();
          const what = q.kind === "checkbox" && list(q.options).length ? "Choose at least one" : list(q.options).length || q.kind === "checkbox_single" ? "Choose an answer" : "Type an answer";
          return note.say(reach ? `${what} first.` : `${what}, and say whether to use it again.`, "bad");
        }
        if (!reach) {
          scope.focus();
          return note.say("Say whether to use this answer again, then save.", "bad");
        }
        busy = true;
        working(save, note, async () => {
          await api("/api/question", { id: q.id, action: "approve", value: answer, scope: reach });
          saved += 1;
          await moveOn(q.id, "Saved.");
        }).finally(() => { busy = false; });
      },
    },
    legal, hint, field.node, scope.node,
    el("div", { class: "actions" }, save, button("Later", move(at + 1)), back),
    note,
    el("div", { class: "needs-remove" }, remove,
      el("span", { class: "hint", id: removeHint, text: "It will be asked again if the form still needs it." })));

    const number = settled + at + 1;
    const total = settled + questions.length;
    const jobLink = (j) => el("a", { href: jobHref(j.job_id) }, j.title || "Untitled job");
    return el("section", { class: "panel needs-ask" },
      message ? el("p", { class: "note good", text: message }) : null,
      el("p", { class: "soft small", text: `Question ${count(number)} of ${count(total)}` }),
      el("progress", { class: "needs-bar", max: total, value: number, "aria-label": `Question ${number} of ${total}` }),
      el("p", { class: "needs-for" }, el("strong", { text: q.company || "Company unknown" }),
        jobs.length ? [" · ", jobLink(jobs[0])] : null),
      jobs.length > 1 ? fold(`Also asked for ${plural(jobs.length - 1, "more job")}`,
        el("ul", null, jobs.slice(1).map((j) => el("li", null, jobLink(j))))) : null,
      el("h2", { class: "needs-question pre", id, tabindex: "-1", text: q.label }),
      form);
  }

  function everything() {
    const companies = new Map();
    questions.forEach((q, i) => {
      const name = q.company || "Company unknown";
      if (!companies.has(name)) companies.set(name, []);
      companies.get(name).push([q, i]);
    });
    return el("div", { class: "needs-all" }, fold(`See all questions (${count(questions.length)})`,
      [...companies].map(([name, rows]) => el("div", null, el("h3", { text: name }),
        el("ul", null, rows.map(([q, i]) => el("li", null,
          el("button", { type: "button", class: "quiet", "aria-current": i === at ? "true" : null, onclick: () => { if (!busy) go(i); } }, q.label))))))));
  }

  function draw(message) {
    holder.replaceChildren();
    add(holder, [at < questions.length ? card(questions[at], message) : endCard(message), questions.length ? everything() : null]);
  }

  draw();
  return holder;
}

/* ---- the page ---------------------------------------------------------------------------------------------------- */

export async function view(page) {
  const [held, asked] = await Promise.all([api("/api/held"), api("/api/questions")]);
  if (!page.alive()) return;
  const jobs = Object.fromEntries(list(held.groups).map((g) => [g.kind, list(g.jobs)]));
  const questions = list(asked.questions);
  const essays = list(asked.essays);
  const counts = Object.fromEntries(KINDS.map(([kind]) => [kind, (jobs[kind] || []).length]));
  counts.questions = questions.length || counts.questions;
  counts.essay = essays.length;

  const wanted = page.at.params.get("tab");
  const found = KINDS.find(([kind]) => kind === wanted) || KINDS.find(([kind]) => counts[kind]);
  if (!found) {
    page.draw(pageHead("Needs you", "Everything that waits for you shows up here."),
      panel(null, empty("Nothing needs you right now.", linkButton("#/jobs", "See all jobs"))));
    return;
  }
  const [current, title, sentence] = found;
  const bar = el("div", { class: "needs-tabs" });   // only on a phone, where the menu is folded away
  const drawTabs = () => bar.replaceChildren(tabs("Kinds of things that need you", KINDS
    .filter(([kind]) => counts[kind] || kind === current)
    .map(([kind, label]) => ({ href: `#/needs?tab=${kind}`, label, count: counts[kind], current: kind === current }))));
  drawTabs();

  let body;
  if (current === "questions" && (questions.length || !jobs.questions?.length)) {
    body = questionFlow(page, questions, (n) => { counts.questions = n; drawTabs(); });
  } else if (current === "essay") {
    body = essayPanels(essays);
  } else {
    body = jobPanel(current, jobs[current] || []);
  }
  page.draw(pageHead(title, sentence), bar, body);
}
