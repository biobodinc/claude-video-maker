/** Opens the video, switches between the three steps, and keeps up with changes made on disk. */
import { connect } from "./backend.js";
import { Storyboard } from "./board.js";
import { clock, el, icon, toast } from "./dom.js";
import { Edit } from "./edit.js";
import { RoughCut } from "./rough.js";
import { CutStore } from "./store.js";

const LOOK_EVERY = 1500;
const view = document.getElementById("view"), tabs = document.getElementById("tabs"), saved = document.getElementById("saved"), copy = document.getElementById("copy");

const STEPS = [
  { id: "rough-cut", name: "Rough cut", doc: "cuts", missing: "No rough cut yet. Ask Claude to run it, or use: ve.py rough",
    make: async (app) => {
      const [peaks, preview] = await Promise.all([app.desk.peaks(), app.desk.film("work/preview.mp4"), document.fonts.load("500 12px Barlow"), document.fonts.load("600 13px 'Barlow Condensed'")]);
      return new RoughCut(app.desk, app.state, app.store, peaks, preview);
    } },
  { id: "storyboard", name: "Storyboard", doc: "board", missing: "No storyboard yet. Claude draws it while you review the rough cut.", missingAd: "No storyboard yet. Claude makes it from your pictures and words.", make: (app) => new Storyboard(app) },
  { id: "edit", name: "Edit", doc: "render", early: true, make: (app) => new Edit(app) },
];
const SHAPES = { long: "16:9", short: "9:16" };

class App {
  constructor(desk, state, before) {
    const ad = state.video.kind === "ad", steps = ad ? STEPS.filter((step) => step.doc !== "cuts") : STEPS;      // nobody talks in an ad, so there is nothing to cut
    const first = steps.find((step) => step.id === before.step) ?? steps.find((step) => !state[step.doc]?.approved) ?? steps.at(-1);
    Object.assign(this, { desk, state, before, ad, steps, first, views: {}, format: before.format ?? "long" });
    this.refresh = this.refresh.bind(this);
    if (state.cuts) this.store = watchSaving(new CutStore(desk, state), desk);
    this.showWhere();
  }

  /** The step on screen. Without one in the address, the first that waits for them: they come to look at what is new. */
  get step() { return this.steps.find((step) => `#${step.id}` === location.hash) ?? this.first; }
  get formats() { return this.state.board?.formats ?? Object.keys(SHAPES); }
  formatName(format) { return SHAPES[format]; }

  /** The 16:9 and 9:16 buttons. Both tabs share the choice. */
  shapes(changed) {
    const node = el("div.shapes", { role: "group", "aria-label": "Shape" });
    const pick = (format) => (this.format = format, changed());
    const show = () => {
      if (!this.formats.includes(this.format)) this.format = this.formats[0];
      node.hidden = this.formats.length < 2;
      node.replaceChildren(...this.formats.map((format) => el(`button.${format}`, { "aria-pressed": String(format === this.format), onclick: () => pick(format) }, SHAPES[format])));
    };
    return { node, show, pick };
  }

  async open() {
    const { step, steps, state, views } = this;
    for (const other of Object.values(views)) if (other !== views[step.id]) other.hide?.();
    this.drawTabs();
    if (!state[step.doc] && !(step.early && state[steps[0].doc])) {
      const { missing, missingAd } = step.early ? steps[0] : step;
      return view.replaceChildren(el("p.empty", {}, this.ad ? missingAd : missing));
    }
    if (!views[step.id]) {
      views[step.id] = await step.make(this);
      if (views[step.id].notes) views[step.id].notes.draft = this.before.drafts?.[step.id];
    }
    if (this.step !== step) return;                                              // they moved on while it was being made
    view.replaceChildren(views[step.id].node);
    views[step.id].wake?.();
    this.offerMissed();
  }

  /** Trims made on the last copy of a hosted page, after Claude had read it. They are one Undo away. */
  offerMissed() {
    const { missed } = this.desk;
    if (!missed || !this.store) return;
    this.desk.missed = null;
    this.store.past.push(missed);
    this.store.tell("change");
    toast("Your last trims reached this page after Claude made it. Press Undo on the rough cut to get them back.");
  }

  drawTabs() {
    tabs.replaceChildren(...this.steps.map((step) => {
      const doc = this.state[step.doc], mark = doc?.approved ? icon("tick") : doc ? el("i.dot", { title: "Waiting for you" }) : null;
      return el("button", { role: "tab", "aria-selected": String(step === this.step), onclick: () => (location.hash = step.id) }, step.name, mark);
    }));
  }

  /** An ad has no trims to save, only decisions: say where those are kept. */
  showWhere() {
    if (!this.ad) return;
    const { desk, state } = this;
    saved.textContent = `${desk.where}${state.board ? ` · version ${state.board.version}` : ""}`;
    copy.hidden = !desk.hosted || Boolean(desk.doc);
  }

  key(event) {
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName) || event.isComposing) return;
    if (event.key === " " && event.target.closest("button, a")) return;          // Space presses the focused button
    if (this.views[this.step.id]?.key?.(event) !== false) event.preventDefault();
  }

  // ---------------------------------------------------------------- changes made by Claude while the page is open

  async keepUp() {
    const stamp = await this.desk.stamp().then(JSON.stringify).catch(() => null);
    if (stamp && this.seen && stamp !== this.seen) await this.refresh().catch(() => {});
    this.seen = stamp ?? this.seen;
    setTimeout(() => this.keepUp(), LOOK_EVERY);
  }

  /** Read everything again and show it. A trim that is still being saved is left alone. */
  async refresh() {
    const state = await this.desk.state(), { store } = this;
    Object.assign(this.state, { jobs: {}, progress: null }, state);
    if (store && state.cuts && !store.unsaved && !store.saving) {
      if (state.cuts.version !== store.cuts.version) store.adopt(state.cuts, state.joins);
      else Object.assign(store, { cuts: { ...store.cuts, approved: state.cuts.approved }, joins: state.joins });
      store.tell("saved");
    } else if (!store && state.cuts) this.store = watchSaving(new CutStore(this.desk, state), this.desk);
    for (const one of Object.values(this.views)) one.update?.(this.state);
    this.showWhere();
    this.drawTabs();
    this.offerMissed();
    if (!this.views[this.step.id]) await this.open();
  }

  /** What a hosted page puts back when a new version of it loads. */
  remember() {
    return { step: this.step.id, format: this.format, drafts: Object.fromEntries(Object.entries(this.views).flatMap(([id, one]) => (one.notes?.draft ? [[id, one.notes.draft]] : []))) };
  }
}

function watchSaving(store, desk) {
  const show = (text, trouble = false) => (saved.textContent = text, saved.classList.toggle("trouble", trouble), (copy.hidden = !desk.hosted || Boolean(desk.doc)));
  const settled = () => show(`${desk.where} · version ${store.cuts.version}`);
  store.addEventListener("saving", () => show("Saving…"));
  store.addEventListener("saved", settled);
  store.addEventListener("trouble", () => show(store.problem, true));
  settled();
  addEventListener("beforeunload", (event) => (store.unsaved || store.saving) && event.preventDefault());
  return store;
}

function listVideos(videos) {
  if (!videos.length) return view.replaceChildren(el("p.empty", {}, "No videos yet. Put a recording in raw/, or a folder of pictures for an ad, and ask Claude to make the video."));
  view.replaceChildren(el("div.videos", {}, el("h2", {}, "Your videos"), videos.map((video) => el("a", { href: video.slug },
    el("strong", {}, video.title), el("span.soft.time", {}, clock(video.duration)),
    el("span", {}, video.approved.edit ? "Finished" : video.approved.board ? "Storyboard approved" : video.approved.cut ? "Rough cut approved" : "Waiting for your review")))));
}

async function start(before) {
  const desk = await connect();
  if (!desk.slug) return listVideos(await desk.videos());
  const app = new App(desk, await desk.state(), before ?? {});
  globalThis.videodesk = app;                                   // for tests, and for a look around from the console
  document.title = document.getElementById("title").textContent = app.state.video.title;
  copy.onclick = () => navigator.clipboard.writeText(desk.summary()).then(() => toast("Copied. Paste it in the chat with Claude."), () => toast("The browser did not allow copying."));
  globalThis.claude?.hot?.snapshot?.(() => app.remember());
  addEventListener("hashchange", () => app.open());
  addEventListener("keydown", (event) => app.key(event));
  addEventListener("click", ({ detail, target }) => detail && target.closest("button")?.blur());        // after a mouse click, Space plays again
  await app.open();
  app.keepUp();
}

const failed = (error) => view.replaceChildren(el("p.empty", {}, `The player could not open: ${error.message}`));
const hot = globalThis.claude?.hot;
if (hot?.ready) hot.ready((data) => start(data).catch(failed));
else start(hot?.data).catch(failed);
