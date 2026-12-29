/** Notes for Claude, each on a moment of the video: write them while watching, then send them together. */
import { clock, el, icon, plural, toast } from "./dom.js";

export class Notes {
  /** `spot` tells about places: here() is the playhead's, of(note) is where a note sits now, name(place) puts it in words, go(place) jumps there. */
  constructor(app, stage, spot) {
    Object.assign(this, { app, stage, spot, place: null, editing: null });
    this.box = el("textarea", { id: `note-${stage}`, rows: "3", placeholder: "What should change here?", onfocus: () => this.open(), onkeydown: (event) => this.typing(event) });
    this.where = el("label", { for: `note-${stage}` });
    this.add = el("button.small", { type: "submit" });
    this.form = el("form.write", { onsubmit: (event) => (event.preventDefault(), this.save()) }, this.where, this.box,
      el("div.row", {}, this.add, this.cancel = el("button.small.plain", { type: "button", onclick: () => this.close() }, "Cancel")));
    this.list = el("ol.notes");
    this.foot = el("div.row");
    this.node = el("section.note-panel", { "aria-label": "Notes" }, el("h3", {}, "Notes for Claude"), this.form, this.list, this.foot);
    this.close();
    this.show();
  }

  get mine() {
    return this.app.state.notes.notes.filter((note) => note.stage === this.stage);
  }

  /** Notes written or changed after the last time they were sent. */
  get unsent() {
    const sent = this.app.state.notes.sent[this.stage] ?? "";
    return this.mine.filter((note) => note.state === "open" && (note.changed || note.made) > sent);
  }

  show() {
    const notes = this.mine.map((note) => ({ note, place: this.spot.of(note) })).sort((a, b) => (a.note.state === "done") - (b.note.state === "done") || a.place.at - b.place.at);
    this.list.replaceChildren(...notes.map(({ note, place }) => el(`li${note.state === "done" ? ".done" : ""}`, {},
      el("button.at", { onclick: () => this.spot.go(place), title: "Go there" }, icon("play"), this.spot.name(place)),
      el("p", {}, note.text), note.reply && el("p.reply", {}, el("b", {}, "Claude: "), note.reply),
      note.state === "done" ? el("p.soft", {}, icon("tick"), "Done")
        : el("div.row", {}, el("button.small.plain", { onclick: () => this.change(note) }, "Change"), el("button.small.plain", { onclick: () => this.act(this.app.desk.removeNote(note.id)) }, "Delete")))));
    const waiting = this.unsent.length, open = this.mine.filter((note) => note.state === "open").length;
    this.foot.replaceChildren(...(waiting ? [el("button.main", { onclick: () => this.send() }, `Send ${plural(waiting, "note")} to Claude`)]
      : open ? [el("p.soft", {}, `${plural(open, "note")} sent. Claude is on ${open === 1 ? "it" : "them"}.`)] : []));
    this.foot.hidden = !this.foot.childNodes.length;
  }

  // ---------------------------------------------------------------- writing

  /** Start a note at the playhead. */
  write(place = this.spot.here()) {
    this.place = place;
    this.box.focus();
    this.open();
  }

  open() {
    this.place ??= this.spot.here();
    this.spot.hold?.();
    this.where.textContent = this.editing ? "Change this note" : `Note at ${this.spot.name(this.place)}`;
    this.add.textContent = this.editing ? "Save the change" : "Add note";
    this.form.classList.add("open");
  }

  close() {
    Object.assign(this, { place: null, editing: null });
    this.box.value = "";
    this.box.blur();
    this.where.textContent = "Write a note at the playhead";
    this.form.classList.remove("open");
  }

  change(note) {
    this.editing = note.id;
    this.box.value = note.text;
    this.write(this.spot.of(note));
  }

  typing(event) {
    if (event.key === "Escape") this.close();
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) this.save();
  }

  save() {
    const text = this.box.value.trim(), { desk } = this.app;
    if (!text) return this.box.focus();
    const work = this.editing ? desk.changeNote(this.editing, { text }) : desk.addNote({ stage: this.stage, text, ...this.place });
    this.act(work).then((done) => done && this.close());
  }

  send() {
    this.act(this.app.desk.send(this.stage)).then((done) => done && toast(`Sent. ${this.app.desk.after}`));
  }

  async act(work) {
    try {
      await work;
      await this.app.refresh();
      return true;
    } catch (error) {
      toast(`That did not work: ${error.message}`);
      return false;
    }
  }

  /** Words typed but not added yet, so a page that reloads can put them back. */
  get draft() { return this.box.value ? { text: this.box.value, place: this.place } : null; }
  set draft(draft) {
    if (!draft) return;
    this.box.value = draft.text;
    this.place = draft.place;
    this.open();
  }
}
