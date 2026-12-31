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
  async film(path, version) { return this.media(path, version); }
  sound(version) { return this.media("work/player.wav", version); }

  async peaks() {
    const reply = await fetch(this.media("work/peaks.bin"));
    if (!reply.ok) throw new Error("the recording or its light copy is missing. Check that it is still in raw/, then close the player and open it again.");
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
const TROUBLE = {
  invalid_argument: "you can look at this page, but not change it",
  resource_exhausted: "too much changed at once. Wait a moment and try again",
  quota_exceeded: "this page has no room left for more",
};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const moment = () => new Date().toISOString();

/** Everything the person decides is one small document (`mine`), so Claude can read it back in one go. */
class HostedDesk {
  hosted = true;
  after = "Now tell Claude in the chat, or with a comment here, so it can carry on.";

  static async open(pack) {
    const desk = new HostedDesk(pack);
    await Promise.race([desk.reachDatabase(), new Promise((go) => setTimeout(go, WAIT_FOR_SAVED))]);
    return desk;
  }

  constructor(pack) {
    Object.assign(this, { pack, slug: pack.state.video.slug, doc: null, changes: 0, busy: false, missed: null, saving: Promise.resolve(), films: new Map() });
    this.given = Object.fromEntries(Object.entries(DOC_OF).map(([stage, name]) => [stage, pack.state[name]?.approved ?? null]));
    const { notes, sent } = pack.state.notes;
    this.start = { pack: pack.made, base: pack.base, had: notes.map((note) => note.made), cut: null, approved: {}, withdrawn: {}, notes, sent };
    this.mine = structuredClone(this.start);
  }

  get where() { return this.doc ? "Saved here. Claude can read it" : "Only kept in this tab"; }

  // ---------------------------------------------------------------- the page's own database

  /** It can take a minute to answer, so this may finish long after the page has opened. */
  async reachDatabase() {
    const db = await Promise.resolve(globalThis.claude?.use?.("db")).catch(() => null);
    if (!db) return;
    const doc = db.doc(`review/${this.slug}`);
    await new Promise((heard) => doc.onSnapshot((snapshot) => {
      if (snapshot.metadata.fromCache || snapshot.metadata.hasPendingWrites) return;              // the store's own answer follows
      this.hear(doc, snapshot.exists ? structuredClone(snapshot.data()) : null);
      heard();
    }, () => (this.doc = null, this.changes++, heard())));
  }

  /** What the database holds: once on opening, then whenever another tab or device changes it. */
  hear(doc, theirs) {
    const first = !this.doc, changed = !same(this.mine, this.start);
    this.doc = doc;
    if (first) {
      if (theirs) this.merge(theirs);
      if (changed) this.write({}).catch(() => {});                                                 // decisions made while the database was being reached
    } else if (!theirs || theirs.pack !== this.pack.made || this.busy || same(theirs, this.mine)) return;
    else this.apply(theirs);
    this.changes++;
  }

  /** Decisions saved earlier. What was changed here while waiting for them stays. */
  merge(theirs) {
    const news = theirs.notes.filter((note) => !this.mine.notes.some((other) => other.made === note.made));
    if (theirs.pack !== this.pack.made) return this.carry(theirs, news);
    const pick = (key) => (same(this.mine[key], this.start[key]) ? theirs[key] : this.mine[key]);
    const added = this.mine.notes.filter((note) => !this.start.had.includes(note.made));
    this.apply({ ...this.mine, cut: pick("cut"), approved: pick("approved"), withdrawn: pick("withdrawn"), sent: pick("sent"), notes: number([...theirs.notes, ...added]) });
  }

  /** The last copy of this page may hold things Claude had not read when it made this one. */
  carry(theirs, news) {
    const { taken } = this.pack, read = taken?.pack === theirs.pack ? taken.page_cut : theirs.base.cut;
    if (theirs.cut && theirs.cut.version !== read) this.missed = theirs.cut;
    this.apply({ ...this.mine, notes: number([...this.mine.notes, ...news.filter((note) => note.state === "open" && !theirs.had.includes(note.made))]) });
  }

  /** Show `mine` over what the page was published with. */
  apply(mine) {
    this.mine = mine;
    const { state } = this.pack;
    if (mine.cut) state.cuts = { ...state.cuts, ...mine.cut };
    for (const [stage, name] of Object.entries(DOC_OF)) {
      if (!state[name]) continue;
      const approved = mine.approved[stage] ?? (mine.withdrawn[stage] ? null : this.given[stage]);
      state[name] = { ...state[name], approved: approved && { ...approved, version: state[name].version } };      // their own trims keep their approval
    }
    state.notes = { ...state.notes, notes: mine.notes, sent: mine.sent };
  }

  async write(change) {
    const before = this.mine;
    this.apply({ ...before, ...change });
    if (!this.doc) return;
    const copy = structuredClone(this.mine), saving = this.saving.then(() => this.put(copy));
    this.busy = true;
    this.saving = saving.catch(() => {});
    try {
      await saving;
    } catch (error) {
      if (same(copy, this.mine)) this.apply(before);
      throw new Error(TROUBLE[error.code] ?? "Claude's storage did not answer. Try again in a moment");
    } finally {
      if (same(copy, this.mine)) this.busy = false;
    }
  }

  async put(copy) {
    try {
      await this.doc.set(copy);
    } catch (error) {
      if (error.code !== "unavailable") throw error;
      await new Promise((go) => setTimeout(go, 400 + Math.random() * 600));
      await this.doc.set(copy);
    }
  }

  // ---------------------------------------------------------------- reading

  media(path) { return this.pack.stills[path.replace("work/board/", "")] ?? `media/${path}`; }

  /** The whole file in memory, so seeking never waits for the network. */
  film(path) {
    if (!this.films.has(path)) {
      this.films.set(path, fetch(this.media(path)).then(async (reply) => {
        if (!reply.ok) throw new Error(`${path} answered ${reply.status}`);
        return URL.createObjectURL(new Blob([await reply.arrayBuffer()], { type: "video/mp4" }));
      }).catch((error) => (this.films.delete(path), Promise.reject(error))));
    }
    return this.films.get(path);
  }

  sound() { return { parts: this.pack.sound.parts.map((name) => this.media(name)), chunks: this.pack.sound.chunks }; }
  async peaks() { return Uint8Array.from(atob(this.pack.peaks), (letter) => letter.charCodeAt(0)); }
  async videos() { return []; }
  async state() { return this.pack.state; }
  async stamp() { return { files: { page: this.changes }, jobs: {} }; }

  // ---------------------------------------------------------------- deciding

  async saveCut({ clips, flags, spelling }) {
    const { cuts, joins } = this.pack.state;
    await this.write({ cut: { version: cuts.version + 1, clips, flags, spelling } });
    this.pack.state.joins = { ...joins, ...recheck(joins, clips) };
    return { cuts: this.pack.state.cuts, joins: this.pack.state.joins };
  }

  async approve(stage, version, undo = false) {
    const approved = { ...this.mine.approved }, withdrawn = { ...this.mine.withdrawn };
    delete approved[stage];
    delete withdrawn[stage];
    if (undo) withdrawn[stage] = moment();
    else approved[stage] = { version, at: moment(), via: "page" };
    await this.write({ approved, withdrawn });
    return this.pack.state[DOC_OF[stage]];
  }

  async addNote(note) {
    await this.write({ notes: number([...this.mine.notes, { beat: "", at: 0, into: 0, ...note, id: "", state: "open", made: moment(), reply: "" }]) });
  }

  changeNote(id, change) { return this.write({ notes: this.mine.notes.map((note) => (note.id === id ? { ...note, ...change, changed: moment(), reply: "" } : note)) }); }
  removeNote(id) { return this.write({ notes: this.mine.notes.filter((note) => note.id !== id) }); }
  send(stage) { return this.write({ sent: { ...this.mine.sent, [stage]: moment() } }); }

  /** What to paste in the chat when this page cannot save for Claude to read. */
  summary() {
    return `My decisions on “${this.pack.state.video.title}”, for ve.py receive:\n${JSON.stringify(this.mine)}`;
  }
}

/** Notes keep the ID they have, unless another note has it already. */
function number(notes) {
  const used = new Set();
  let highest = Math.max(0, ...notes.map((note) => Number(note.id.slice(1)) || 0));
  return notes.map((note) => {
    const id = note.id && !used.has(note.id) ? note.id : `n${++highest}`;
    used.add(id);
    return { ...note, id };
  });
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
