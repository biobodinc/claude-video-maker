/** What still needs a person: flagged cuts, the join check, and the approval itself. */
import { clock, el, icon, length, plural } from "./dom.js";

const ANSWERS = { cut: "Cut it", restore: "Put it back", leave: "Leave it" };
const SETTLED = { cut: "You cut this.", restore: "You put this back.", leave: "You left this as it is." };

export class Checks extends EventTarget {
  constructor(rate, canListen) {
    super();
    Object.assign(this, { rate, canListen });
    this.body = el("div.scroll");
    this.node = el("section.panel.checks", { "aria-label": "Checks and approval" }, el("header", {}, el("h2", {}, "Check and approve")), this.body);
  }

  show({ cuts, clips, flags, joins, seconds, whole, listening }) {
    const open = flags.filter((flag) => flag.state === "open");
    this.body.replaceChildren(
      this.verdict(cuts, clips, open, seconds, whole),
      ...(flags.length ? [this.questions(flags, open)] : []),
      this.joinList(joins, listening),
    );
  }

  verdict(cuts, clips, open, seconds, whole) {
    const { approved, hook, version } = cuts;
    const facts = el("div.facts", {},
      el("p", {}, `${length(seconds, whole)} kept of ${length(whole)}, in ${plural(clips.length, "clip")}.`),
      hook && el("p.soft", {}, `${hook.asked ? "Hook" : "Hook (the first line)"}: “${hook.text}”${hook.note ? ` ${hook.note}` : ""}`));
    if (approved) {
      return el("div.verdict", {}, el("p.done", {}, icon("tick"), `Rough cut approved (version ${approved.version})`), facts,
        el("div.row", {}, el("button.small", { onclick: () => this.tell("approve", { undo: true }) }, "Take the approval back")));
    }
    return el("div.verdict", {}, facts, open.length > 0 && el("p", {}, `${plural(open.length, "thing")} below still ${open.length === 1 ? "needs" : "need"} your eye.`),
      el("div.row", {}, el("button.main", { onclick: () => this.tell("approve", { undo: false }) }, `Approve rough cut ${version}`)),
      el("p.soft", {}, "Nothing gets animated until you approve this and the storyboard."));
  }

  questions(flags, open) {
    return el("div", {}, el("h3", {}, open.length ? `To look at (${open.length})` : "Looked at"), el("div", { style: "display:grid;gap:8px;margin-top:8px" }, flags.map((flag) => {
      const settled = flag.state !== "open", answer = (state) => () => this.tell("answer", { id: flag.id, state });
      return el(`article.ask${settled ? ".settled" : ""}`, {}, el("p", {}, settled ? `${SETTLED[flag.state]} ` : "", flag.why),
        el("div.row", {}, el("button.small", { onclick: () => this.tell("hear", { in: flag.in, out: flag.out }) }, icon("play"), clock(flag.in / this.rate)),
          settled ? null : [el("button.small", { onclick: answer(flag.offer) }, ANSWERS[flag.offer]), el("button.small", { onclick: answer("leave") }, ANSWERS.leave)]));
    })));
  }

  joinList(joins, listening) {
    if (!joins) return el("p.soft", {}, "The joins have not been checked yet.");
    const { joins: list, clean, unheard } = joins;
    const title = !list.length ? "No joins in this cut" : clean === list.length && !unheard ? `All ${plural(list.length, "join")} clean` : `${clean} of ${plural(list.length, "join")} clean`;
    const how = !list.length ? "" : unheard ? `Measured. ${unheard} not listened to yet since ${unheard === 1 ? "it" : "they"} changed.` : "Each was measured, and heard again by the speech model.";
    return el("div", {}, el("h3", {}, title), el("p.soft", { style: "margin:4px 0 8px;font-size:15px" }, how),
      el("div.row", { style: "margin-bottom:8px" },
        list.length > 0 && el("button.small", { onclick: () => this.tell("playjoins") }, icon("play"), "Play every join"),
        unheard > 0 && this.canListen && el("button.small", { onclick: () => this.tell("listen"), disabled: listening }, listening ? "Listening…" : "Listen to the new ones")),
      el("ol.joins", {}, list.map((join) => el(`li${join.ok ? "" : ".bad"}`, {}, el("b", {}, join.id.slice(1)), el("span.time", {}, clock(join.out / this.rate)),
        el("span", {}, join.ok ? (join.heard === null ? "sounds clean, not heard again yet" : "clean") : join.notes.join("; ")),
        el("button.small.plain", { onclick: () => this.tell("hearjoin", { join }), "aria-label": `Play join ${join.id.slice(1)}` }, icon("play"))))));
  }

  tell(type, detail) {
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }
}
