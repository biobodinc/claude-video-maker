/**
 * Where the player reads and saves. On a computer that is the local server; on a hosted page it is
 * the files published beside the page, plus the page's own small database for what the person decides.
 */

export class Conflict extends Error {}

export async function connect() {
  const pack = await fetch("pack.json", { cache: "no-store" }).then((reply) => (reply.ok ? reply.json() : null)).catch(() => null);
  return pack?.hosted ? HostedDesk.open(pack) : ServerDesk.open();
}

class ServerDesk {
  static async open() {
    const slug = decodeURIComponent(location.pathname.split("/").filter(Boolean)[0] ?? "");
    return new ServerDesk(slug);
  }

  constructor(slug) {
    this.slug = slug;
    this.canListen = true;
    this.where = "Saved on this computer";
  }

  media(path) {
    return `media/${encodeURIComponent(this.slug)}/${path}`;
  }

  async ask(method, path, body) {
    const reply = await fetch(`api/${path}`, { method, body: body && JSON.stringify(body), headers: body ? { "Content-Type": "application/json" } : {} });
    const data = await reply.json().catch(() => ({}));
    if (reply.status === 409) throw new Conflict(data.error);
    if (!reply.ok) throw new Error(data.error || `The player's server answered ${reply.status}.`);
    return data;
  }

  videos() { return this.ask("GET", "videos"); }
  state() { return this.ask("GET", `${this.slug}/state`); }
  stamp() { return this.ask("GET", `${this.slug}/stamp`); }
  saveCut(change) { return this.ask("PUT", `${this.slug}/cuts`, change); }
  listen() { return this.ask("POST", `${this.slug}/listen`, {}); }
  approve(stage, version, undo = false) { return this.ask("POST", `${this.slug}/approve`, { stage, version, undo }); }
  addNote(note) { return this.ask("POST", `${this.slug}/notes`, note); }
  changeNote(id, change) { return this.ask("PATCH", `${this.slug}/notes/${id}`, change); }
  removeNote(id) { return this.ask("DELETE", `${this.slug}/notes/${id}`, {}); }
  send(stage) { return this.ask("POST", `${this.slug}/send`, { stage }); }
}

/** Everything the person changes is one document, so Claude can read it back in one go. */
class HostedDesk {
  static async open(pack) {
    const desk = new HostedDesk(pack);
    const db = await window.claude?.use?.("db").catch(() => null);
    if (db) {
      desk.doc = db.doc(`review/${pack.state.video.slug}`);
      const saved = await desk.doc.get().catch(() => null);
      if (saved?.exists && saved.data().pack === pack.made) desk.apply(structuredClone(saved.data()));
    }
    desk.where = desk.doc ? "Saved here. Claude can read it" : "Only kept in this tab";
    return desk;
  }

  constructor(pack) {
    this.pack = pack;
    this.slug = pack.state.video.slug;
    this.canListen = false;
    this.doc = null;
    this.mine = { pack: pack.made, cut: null, approved: {}, notes: pack.state.notes.notes, sent: {} };
    this.writing = Promise.resolve();
  }

  apply(mine) {
    this.mine = mine;
    const { state } = this.pack;
    if (mine.cut) Object.assign(state.cuts, mine.cut);
    if (state.cuts) state.cuts.approved = mine.approved.cut ?? null;
    if (state.board) state.board.approved = mine.approved.board ?? null;
    state.notes = { ...state.notes, notes: mine.notes, sent: mine.sent };
  }

  async write(change) {
    this.apply({ ...this.mine, ...change });
    if (!this.doc) return;
    const copy = structuredClone(this.mine);
    this.writing = this.writing.catch(() => {}).then(() => this.doc.set(copy));
    await this.writing;
  }

  media(path) { return `media/${path}`; }
  async videos() { return []; }
  async state() { return this.pack.state; }
  async stamp() { return { files: {}, jobs: {} }; }
  async listen() {}

  async saveCut({ clips, flags, spelling }) {
    const { cuts, joins } = this.pack.state, version = cuts.version + 1;
    const approved = cuts.approved && { ...cuts.approved, version };
    await this.write({ cut: { version, clips, flags, spelling }, approved: { ...this.mine.approved, cut: approved } });
    return { cuts, joins: { ...joins, ...recheck(joins, clips) } };
  }

  async approve(stage, version, undo = false) {
    await this.write({ approved: { ...this.mine.approved, [stage]: undo ? null : { version, at: new Date().toISOString(), via: "page" } } });
    return stage === "cut" ? this.pack.state.cuts : this.pack.state.board;
  }

  async addNote(note) {
    const highest = Math.max(0, ...this.mine.notes.map((n) => Number(n.id.slice(1))));
    await this.write({ notes: [...this.mine.notes, { reply: "", beat: "", at: 0, ...note, id: `n${highest + 1}`, state: "open", made: new Date().toISOString() }] });
  }

  changeNote(id, change) { return this.write({ notes: this.mine.notes.map((note) => (note.id === id ? { ...note, ...change } : note)) }); }
  removeNote(id) { return this.write({ notes: this.mine.notes.filter((note) => note.id !== id) }); }
  send(stage) { return this.write({ sent: { ...this.mine.sent, [stage]: new Date().toISOString() } }); }

  /** What to paste in the chat when this page cannot save for Claude to read. */
  summary() {
    return JSON.stringify(this.mine);
  }
}

/** Joins that did not move keep their verdict; new ones wait for Claude to listen to them. */
function recheck(before, clips) {
  const known = new Map(before.joins.map((join) => [`${join.out}-${join.in}`, join]));
  const joins = clips.slice(1).flatMap((right, i) => {
    const left = clips[i];
    if (left.out === right.in) return [];
    const old = known.get(`${left.out}-${right.in}`);
    return [{ id: "", at: 0, notes: [], ok: true, heard: null, gap: null, ...old, left: left.id, right: right.id, out: left.out, in: right.in }];
  });
  joins.forEach((join, i) => (join.id = `j${i + 1}`));
  return { joins, clean: joins.filter((j) => j.ok).length, to_check: joins.filter((j) => !j.ok).length, unheard: joins.filter((j) => j.heard === null).length };
}
