import { ago, api, el, jobList, jobRow, list, pageHead, panel, plural, fold, tag } from "/core.js";

function sentence(automatic, byHand, unclear) {
  const sent = automatic + byHand;
  const unsure = unclear ? `${plural(unclear, "application")} ${unclear === 1 ? "is" : "are"} not confirmed` : "";
  if (!sent) return unclear ? `No applications are confirmed as sent yet, and ${unsure}.` : "No applications have been sent yet.";
  const who = automatic && byHand ? `${automatic} by the program and ${byHand} by you` : automatic ? "all by the program" : "all by you";
  const first = sent === 1 ? `1 application sent, ${automatic ? "by the program" : "by you"}` : `${plural(sent, "application")} sent, ${who}`;
  return unclear ? `${first}. ${unsure}.` : `${first}.`;
}

const rows = (items, row) => jobList(list(items).map(row));

/* a section with jobs is a panel; an empty one is only a heading and a short line */
const section = (title, items, none, ...children) => (list(items).length ? panel(title, children)
  : el("section", { class: "none-yet" }, el("h2", { text: title }), el("p", { class: "soft", text: none })));

const dated = (word, at) => (at ? [word, ago(at)] : "Date not recorded");

const sentRow = ({ job, at }) => jobRow(job, { date: dated("Sent ", at), note: job.reason && job.reason !== job.status ? el("span", { class: "soft", text: job.reason }) : null });

const unclearRow = ({ job, at }) => jobRow(job, { date: dated("Tried ", at), status: tag("Not confirmed", "need"),
  note: job.reason ? fold("What the program saw", el("p", { class: "soft", text: job.reason })) : null });

export async function view(page) {
  const data = await api("/api/submissions");
  if (!page.alive()) return;
  const automatic = list(data.automatic), byHand = list(data.by_hand), unclear = list(data.unclear);
  const unsure = section("Not sure", unclear, "Nothing is in doubt.",
    el("div", { class: "callout" }, el("p", { text: "Submit was clicked but no confirmation was seen. Look in your inbox for an email from the employer. Then open the job and record what you found." })),
    rows(unclear, unclearRow));
  const byProgram = section("Sent by the program", automatic, "The program hasn't sent any applications.", rows(automatic, sentRow));
  const byYou = section("Sent by you", byHand, "You haven't recorded any applications of your own.", rows(byHand, sentRow));
  page.draw(pageHead("Sent", sentence(automatic.length, byHand.length, unclear.length)),
    unclear.length ? [unsure, byProgram, byYou] : [byProgram, byYou, unsure]);
}
