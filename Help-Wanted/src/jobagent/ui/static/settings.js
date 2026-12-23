/* The Workday and Gmail accounts. A saved password is never sent to this page; typed ones are cleared once sent. */
import { api, button, el, fold, newId, noteLine, pageHead, panel, tag, working } from "/core.js";

function field(label, input, hint) {
  const id = newId("field");
  input.id = id;
  const help = hint ? el("p", { class: "hint", id: `${id}-hint`, text: hint }) : null;
  if (help) input.setAttribute("aria-describedby", help.id);
  return el("div", { class: "field" }, el("label", { for: id }, label), input, help);
}

const emailInput = (value) => el("input", { type: "email", autocomplete: "off", spellcheck: "false", value: value || "" });
const passwordInput = () => el("input", { type: "password", autocomplete: "new-password", spellcheck: "false", autocapitalize: "off" });

/* The password fields: in view when nothing is saved, behind "Change password" when something is. Closing the fields or
   leaving the page empties them. */
function passwordArea(saved, inputs, contents, reset) {
  let set = saved;
  const clear = () => {
    for (const input of inputs) input.value = "";
    reset();
  };
  const line = el("p");
  const fields = el("div", null, contents);
  const change = button("Change password", () => {
    open(true);
    inputs[0].focus();
  });
  const keep = button("Keep the saved password", () => {
    open(false);
    change.focus();
  }, "quiet");
  function open(yes) {
    if (!yes) clear();
    fields.hidden = !yes;
    change.hidden = yes || !set;
    keep.hidden = !yes || !set;
  }
  function saveState(now) {
    set = now;
    line.replaceChildren(now ? tag("Password saved", "ready") : tag("No password yet", "need"));
    open(!now);
  }
  saveState(saved);
  window.addEventListener("hashchange", clear, { once: true });
  window.addEventListener("pagehide", clear, { once: true });
  return { line, fields, change, keep, clear, saveState, isOpen: () => !fields.hidden };
}

const RULES = [
  ["12 to 64 characters", (p) => [...p].length >= 12 && [...p].length <= 64],
  ["A small letter", (p) => /[a-z]/.test(p)],
  ["A capital letter", (p) => /[A-Z]/.test(p)],
  ["A digit", (p) => /[0-9]/.test(p)],
  ["A symbol, such as ! or #", (p) => /[^A-Za-z0-9\s]/.test(p)],
  ["No spaces", (p) => p !== "" && !/\s/.test(p)],
  ["Not your email name (the part before @)", (p, again, email) => {
    const name = email.split("@")[0].toLowerCase();
    return p !== "" && name !== "" && !p.toLowerCase().includes(name);
  }],
  ["Both passwords are the same", (p, again) => p !== "" && p === again],
];

function workday(saved) {
  const email = emailInput(saved.email);
  const first = passwordInput();
  const second = passwordInput();
  const show = el("input", { type: "checkbox" });
  show.addEventListener("change", () => { first.type = second.type = show.checked ? "text" : "password"; });
  const rules = RULES.map(([words, met]) => {
    const said = el("span", { class: "unseen" });
    return { met, said, item: el("li", null, words, said) };
  });
  const tick = () => {
    for (const rule of rules) {
      const yes = rule.met(first.value, second.value, email.value.trim());
      rule.item.className = yes ? "met" : "";
      rule.said.textContent = yes ? ": done" : ": not yet";
    }
  };
  for (const input of [first, second, email]) input.addEventListener("input", tick);
  const password = passwordArea(saved.password_set, [first, second], [
    field("New password", first), field("Type it again", second),
    el("label", { class: "check" }, show, "Show what I'm typing"),
    saved.password_set ? el("p", { class: "hint", text: "This doesn't change accounts you already have. Change those on each company's site." }) : null,
    el("ul", { class: "rules", "aria-label": "Password rules" }, rules.map((r) => r.item)),
  ], () => {
    show.checked = false;
    first.type = second.type = "password";
    tick();
  });
  const create = el("input", { type: "checkbox", checked: Boolean(saved.create_accounts), "aria-describedby": "create-hint" });
  const note = noteLine();
  const save = el("button", { type: "submit" }, "Save Workday settings");

  const form = el("form", { novalidate: true, onsubmit: (event) => {
    event.preventDefault();
    const body = { email: email.value.trim(), create_accounts: create.checked };
    if (password.isOpen() && (first.value || second.value)) {
      if (first.value !== second.value) return note.say("The two passwords are not the same.", "bad");
      if (!rules.every((r) => r.met(first.value, second.value, body.email))) {
        return note.say("The password doesn't meet all the rules in the list yet.", "bad");
      }
      body.password = first.value;
    }
    return working(save, note, async () => {
      const request = api("/api/settings/workday", body);
      if (body.password) password.clear();
      delete body.password;
      const now = (await request).workday;
      email.value = now.email || "";
      create.checked = Boolean(now.create_accounts);
      password.saveState(now.password_set);
      note.say("Workday settings saved.", "good");
    });
  } },
  password.line,
  field("Email", email),
  password.change, password.fields, password.keep,
  el("label", { class: "choice" }, create, "Create accounts for me and accept Workday's account terms"),
  el("p", { class: "hint", id: "create-hint", text: "When a company's Workday site has no account for you, the program makes one " +
    "with this email and password and agrees to that account's terms. Switched off, it only signs in to accounts you already have." }),
  el("div", { class: "actions" }, save),
  note);

  return panel("Workday", el("p", { class: "soft", text: "One email and password for every company site that uses Workday." }), form);
}

function gmail(saved) {
  const address = emailInput(saved.address);
  const appPassword = passwordInput();
  const show = el("input", { type: "checkbox" });
  show.addEventListener("change", () => { appPassword.type = show.checked ? "text" : "password"; });
  const password = passwordArea(saved.password_set, [appPassword], [
    field("App password", appPassword, "16 letters from Google. Spaces are fine. This is not your normal Gmail password."),
    el("label", { class: "check" }, show, "Show what I'm typing"),
    fold("How to get an app password", el("ol", { class: "small" },
      ["Open your Google Account.", "Go to Security.", "Turn on 2-Step Verification if it is off.",
        "Find App passwords, make one, and copy the 16 letters here."].map((text) => el("li", { text })))),
  ], () => {
    show.checked = false;
    appPassword.type = "password";
  });
  const note = noteLine();
  const tested = noteLine();
  const save = el("button", { type: "submit" }, "Save Gmail settings");
  const test = button("Test the connection", () => working(test, tested, async () => {
    const result = await api("/api/settings/gmail/test", {});
    tested.say(result.message || (result.ok ? "The connection works." : "The connection failed."), result.ok ? "good" : "bad");
  }));
  const testing = el("div", null,
    el("div", { class: "actions" }, test, el("span", { class: "soft small", text: "Uses the saved settings." })), tested);
  testing.hidden = !saved.password_set;

  const form = el("form", { novalidate: true, onsubmit: (event) => {
    event.preventDefault();
    tested.say("");
    const body = { address: address.value.trim() };
    if (password.isOpen() && appPassword.value) {
      if (!/^[A-Za-z]{16}$/.test(appPassword.value.replace(/ /g, ""))) {
        return note.say("A Gmail app password is 16 letters. Spaces are fine.", "bad");
      }
      body.password = appPassword.value;
    }
    return working(save, note, async () => {
      const request = api("/api/settings/gmail", body);
      if (body.password) password.clear();
      delete body.password;
      const now = (await request).gmail;
      address.value = now.address || "";
      password.saveState(now.password_set);
      testing.hidden = !now.password_set;
      note.say("Gmail settings saved.", "good");
    });
  } },
  password.line,
  field("Gmail address", address),
  password.change, password.fields, password.keep,
  el("div", { class: "actions" }, save),
  note);

  return panel("Gmail", el("p", { class: "soft", text: "Lets the program read emailed codes and confirmations." }), form, testing);
}

export async function view(page) {
  const data = await api("/api/settings");
  if (!page.alive()) return;
  page.draw(
    pageHead("Settings", "The two accounts the program signs in with."),
    el("p", { class: "soft small kept", text: "Saved only on this computer, as plain text, in files git ignores. " +
      "A saved password is never shown here again." }),
    el("div", { class: "two" }, workday(data.workday), gmail(data.gmail)));
}
