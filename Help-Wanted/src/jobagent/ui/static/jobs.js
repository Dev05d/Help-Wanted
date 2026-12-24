/* All jobs: search as you type, one tab per group, site and order, and the list a page at a time. */
import { api, button, count, el, empty, jobList, jobRow, list, noteLine, pageHead, plural, systemName, tabs, linkButton } from "/core.js";

const GROUPS = [["", "All"], ["ready", "Ready"], ["held", "Needs you"], ["essay", "Essays"], ["submitted", "Sent"], ["unscreened", "Not checked yet"],
  ["dropped", "Dropped"]];
const ORDERS = [["newest", "Newest"], ["fit", "Best match"]];

/* where the list was last, for the way back from a job */
export let lastList = "#/jobs";
let left = null;   // {hash, y}: how far down the list was when a job was opened

function hrefFor(at) {
  const params = new URLSearchParams();
  if (at.group) params.set("group", at.group);
  if (at.system) params.set("system", at.system);
  if (at.q) params.set("q", at.q);
  if (at.sort !== "newest") params.set("sort", at.sort);
  if (at.page > 1) params.set("page", String(at.page));
  const query = String(params);
  return query ? `#/jobs?${query}` : "#/jobs";
}

const fetchJobs = (at) => api(`/api/jobs?${new URLSearchParams({ group: at.group, system: at.system, q: at.q.trim(),
  sort: at.sort, page: String(at.page) })}`);

function note(job) {
  if (job.group === "ready" && typeof job.fit === "number") return el("span", { class: "soft small", text: `Match ${job.fit} of 100` });
  if (job.group !== "dropped") return null;
  // a job that passed the check and then closed still carries the reason it passed
  const why = job.status === "Closed" && job.stage === "eligible" ? "The posting has closed." : job.reason;
  return why ? el("span", { class: "soft small why", title: why, text: why }) : null;
}

export async function view(page) {
  const params = page.at.params;
  const at = {
    group: GROUPS.some(([g]) => g === params.get("group")) ? params.get("group") : "",
    system: params.get("system") || "",
    q: params.get("q") || "",
    sort: params.get("sort") === "fit" ? "fit" : "newest",
    page: Math.max(1, parseInt(params.get("page"), 10) || 1),
  };
  let data = await fetchJobs(at);
  if (at.page > data.pages) {   // an old address past the last page
    at.page = data.pages;
    data = await fetchJobs(at);
  }
  if (!page.alive()) return;

  const search = el("input", { type: "search", id: "jobs-q", value: at.q, autocomplete: "off" });
  const sites = list(data.systems).includes(at.system) || !at.system ? list(data.systems) : [at.system, ...list(data.systems)];
  const site = el("select", { id: "jobs-site" }, [["", "All sites"], ...sites.map((s) => [s, systemName(s)])]
    .map(([value, text]) => el("option", { value, selected: value === at.system }, text)));
  const order = el("select", { id: "jobs-sort" }, ORDERS.map(([value, text]) =>
    el("option", { value, selected: value === at.sort }, text)));

  const tabsHere = el("div");
  const total = el("p", { class: "soft", role: "status" });
  const problem = noteLine();
  const results = el("div");
  let timer = 0;
  let asked = 0;

  const remember = () => {
    lastList = hrefFor(at);
    window.history.replaceState(null, "", lastList);   // no hashchange, and no history step per letter
  };

  const draw = (fresh) => {
    const groups = fresh.groups || {};
    tabsHere.replaceChildren(tabs("Which jobs", GROUPS.map(([group, label]) => ({ label, count: groups[group || "all"] || 0,
      current: group === at.group, href: hrefFor({ ...at, group, page: 1 }) }))));
    total.textContent = plural(fresh.total, "job");
    const rows = list(fresh.jobs);
    const pager = fresh.pages > 1 ? el("nav", { class: "pager", "aria-label": "Pages" },
      fresh.page > 1 ? linkButton(hrefFor({ ...at, page: fresh.page - 1 }), "Previous page") : el("span"),
      el("span", { class: "soft", text: `Page ${count(fresh.page)} of ${count(fresh.pages)}` }),
      fresh.page < fresh.pages ? linkButton(hrefFor({ ...at, page: fresh.page + 1 }), "Next page") : el("span")) : null;
    let nothing = null;
    if (!rows.length) {
      if (at.q.trim() || at.system) nothing = empty("No jobs match your search.", button("Clear the search", clear));
      else if (at.group && groups.all) nothing = empty("There are no jobs in this list right now.", linkButton(hrefFor({ ...at, group: "", page: 1 }), "Show all jobs"));
      else nothing = empty("No jobs have been collected yet.");
    }
    results.replaceChildren(...[nothing || jobList(rows.map((job) => jobRow(job, { note: note(job) }))), pager].filter(Boolean));
  };

  const load = async () => {
    window.clearTimeout(timer);
    if (!page.alive()) return;
    const mine = ++asked;
    try {
      const fresh = await fetchJobs(at);
      if (mine !== asked || !page.alive()) return;   // a later search has been sent
      problem.say("");
      draw(fresh);
    } catch (error) {
      if (mine === asked && page.alive()) problem.say(error.message, "bad");
    }
  };

  /* any change of search, site or order starts again from the first page */
  const changed = (wait) => {
    at.q = search.value;
    at.system = site.value;
    at.sort = order.value;
    at.page = 1;
    remember();
    window.clearTimeout(timer);
    asked += 1;   // an answer still on its way is for the old words
    if (wait) timer = window.setTimeout(load, wait);
    else load();
  };

  function clear() {
    search.value = "";
    site.value = "";
    at.group = "";
    changed(0);
    search.focus();
  }

  search.addEventListener("input", () => changed(250));
  site.addEventListener("change", () => changed(0));
  order.addEventListener("change", () => changed(0));
  results.addEventListener("click", (event) => {
    if (event.target.closest("a.job-title")) left = { hash: window.location.hash, y: window.scrollY };
  });

  lastList = hrefFor(at);
  draw(data);
  const field = (label, control) => el("div", null, el("label", { for: control.id }, label), control);
  page.draw(
    pageHead("All jobs", "Every job the program has found. Search, or pick a list."),
    el("form", { class: "toolbar", role: "search", onsubmit: (event) => { event.preventDefault(); changed(0); } },
      field("Search company, title or place", search), field("Site", site), field("Sort by", order)),
    tabsHere,
    el("section", { class: "panel" }, total, problem, results));

  if (left && left.hash === window.location.hash) {
    const { y } = left;
    left = null;
    window.setTimeout(() => { if (page.alive()) window.scrollTo(0, y); }, 0);   // after the frame has gone to the top
  }
}
