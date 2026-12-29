/**
 * Where the player reads and saves. On a computer that is the local server; on a hosted page it is
 * the files published beside the page, plus the page's own small database for what the person decides.
 */

const WAIT_FOR_SAVED = 8000;                    // ms the hosted page waits for its database before it opens without it

export class Conflict extends Error {}

export async function connect() {
  const pack = await fetch("pack.json", { cache: "no-store" }).then((reply) => (reply.ok ? reply.json() : null)).catch(() => null);
  return pack?.hosted ? HostedDesk.open(pack) : new ServerDesk(decodeURIComponent(location.pathname.split("/").filter(Boolean)[0] ?? ""));
}

class ServerDesk {
  hosted = false;
  where = "Saved on this computer";
  after = "Claude carries on from here.";

  constructor(slug) {
    this.slug = slug;
  }

  /** `version` keeps the browser from showing an older file with the same name. */
  media(path, version) { return `media/${encodeURIComponent(this.slug)}/${path}${version ? `?v=${version}` : ""}`; }
  sound() { return this.media("work/player.wav"); }

  async peaks() {
    const reply = await fetch(this.media("work/peaks.bin"));
    if (!reply.ok) throw new Error("the waveform is missing. Close the player and open it again.");
    return new Uint8Array(await reply.arrayBuffer());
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
  render() { return this.ask("POST", `${this.slug}/render`, {}); }
  approve(stage, version, undo = false) { return this.ask("POST", `${this.slug}/approve`, { stage, version, undo }); }
  addNote(note) { return this.ask("POST", `${this.slug}/notes`, note); }
  changeNote(id, change) { return this.ask("PATCH", `${this.slug}/notes/${id}`, change); }
  removeNote(id) { return this.ask("DELETE", `${this.slug}/notes/${id}`, {}); }
  send(stage) { return this.ask("POST", `${this.slug}/send`, { stage }); }
}

const DOC_OF = { cut: "cuts", board: "board", edit: "render" };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** Everything the person changes is one document, so Claude can read it back in one go. */
class HostedDesk {
  hosted = true;
  where = "Only kept in this tab";
  after = "Now tell Claude in the chat, or with a comment here, so it can carry on.";

  static async open(pack) {
    const desk = new HostedDesk(pack);
    await Promise.race([desk.reachDatabase(), new Promise((go) => setTimeout(go, WAIT_FOR_SAVED))]);
    return desk;
  }

  constructor(pack) {
    this.pack = pack;
    this.slug = pack.state.video.slug;
    this.doc = null;
    this.changes = 0;
    this.writing = Promise.resolve();
    this.start = { pack: pack.made, base: pack.base, had: pack.state.notes.notes.map((note) => note.made), cut: null, approved: this.given(), notes: pack.state.notes.notes, sent: {} };
    this.mine = structuredClone(this.start);
  }

  /** Approvals that were already there when this page was published. */
  given() {
    return Object.fromEntries(Object.entries(DOC_OF).map(([stage, name]) => [stage, this.pack.state[name]?.approved ?? null]));
  }

  /** The database can take a minute to answer, so this may finish long after the page has opened. */
  async reachDatabase() {
    const db = await Promise.resolve(globalThis.claude?.use?.("db")).catch(() => null);
    if (!db) return;
    const doc = db.doc(`review/${this.slug}`), saved = await doc.get().catch(() => null);
    if (!saved) return;
    if (saved.exists) this.merge(saved.data());
    this.doc = doc;
    this.where = "Saved here. Claude can read it";
    this.changes++;
    if (!same(this.mine, saved.exists ? saved.data() : this.start)) this.write({}).catch(() => {});
    doc.onSnapshot((snapshot) => snapshot.exists && !same(snapshot.data(), this.mine) && !this.busy && this.merge(snapshot.data(), true));
  }

  /** Take what was saved before, or on another device. Anything changed here while waiting for it stays. */
  merge(theirs, newer = false) {
    if (theirs.pack !== this.pack.made) return;                                    // decisions about an older copy; Claude has already read them
    const pick = (key) => (newer || same(this.mine[key], this.start[key]) ? structuredClone(theirs[key]) : this.mine[key]);
    const notes = newer ? structuredClone(theirs.notes) : [...theirs.notes, ...this.mine.notes.filter((note) => !theirs.notes.some((other) => other.made === note.made))];
    this.apply({ ...this.mine, cut: pick("cut"), approved: pick("approved"), sent: pick("sent"), notes });
    this.changes++;
  }

  apply(mine) {
    this.mine = mine;
    const { state } = this.pack;
    if (mine.cut) Object.assign(state.cuts, mine.cut, { approved: mine.approved.cut });
    for (const [stage, name] of Object.entries(DOC_OF)) if (state[name]) state[name].approved = mine.approved[stage] ?? null;
    state.notes = { ...state.notes, notes: mine.notes, sent: mine.sent };
  }

  async write(change) {
    this.apply({ ...this.mine, ...change });
    if (!this.doc) return;
    const copy = structuredClone(this.mine);
    this.busy = true;
    this.writing = this.writing.catch(() => {}).then(() => this.doc.set(copy)).finally(() => (this.busy = !same(copy, this.mine)));
    await this.writing;
  }

  media(path) { return `media/${path}`; }
  sound() { return { parts: this.pack.sound.parts.map((name) => this.media(name)), chunks: this.pack.sound.chunks }; }
  async peaks() { return Uint8Array.from(atob(this.pack.peaks), (letter) => letter.charCodeAt(0)); }
  async videos() { return []; }
  async state() { return this.pack.state; }
  async stamp() { return { files: { page: this.changes }, jobs: {} }; }

  async saveCut({ clips, flags, spelling }) {
    const { cuts, joins } = this.pack.state, version = cuts.version + 1;
    const cut = cuts.approved && { ...cuts.approved, version };
    await this.write({ cut: { version, clips, flags, spelling }, approved: { ...this.mine.approved, cut } });
    this.pack.state.joins = { ...joins, ...recheck(joins, clips) };
    return { cuts: this.pack.state.cuts, joins: this.pack.state.joins };
  }

  async approve(stage, version, undo = false) {
    await this.write({ approved: { ...this.mine.approved, [stage]: undo ? null : { version, at: new Date().toISOString(), via: "page" } } });
    return this.pack.state[DOC_OF[stage]];
  }

  async addNote(note) {
    const highest = Math.max(0, ...this.mine.notes.map((n) => Number(n.id.slice(1))));
    await this.write({ notes: [...this.mine.notes, { beat: "", at: 0, into: 0, ...note, id: `n${highest + 1}`, state: "open", made: new Date().toISOString(), reply: "" }] });
  }

  changeNote(id, change) { return this.write({ notes: this.mine.notes.map((note) => (note.id === id ? { ...note, ...change, changed: new Date().toISOString() } : note)) }); }
  removeNote(id) { return this.write({ notes: this.mine.notes.filter((note) => note.id !== id) }); }
  send(stage) { return this.write({ sent: { ...this.mine.sent, [stage]: new Date().toISOString() } }); }

  /** What to paste in the chat when this page cannot save for Claude to read. */
  summary() {
    return `My decisions on “${this.pack.state.video.title}”, for ve.py receive:\n${JSON.stringify(this.mine)}`;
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
