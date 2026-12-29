/** Opens the video, switches between the three steps, and keeps up with changes made on disk. */
import { connect } from "./backend.js";
import { CutStore } from "./store.js";
import { RoughCut } from "./rough.js";
import { clock, el } from "./dom.js";

const LOOK_EVERY = 1500;
const view = document.getElementById("view"), tabs = document.getElementById("tabs"), saved = document.getElementById("saved");

const STEPS = [
  { id: "rough-cut", name: "Rough cut", ready: (state) => state.cuts, missing: "No rough cut yet. Ask Claude to run it, or use: ve.py rough" },
  { id: "storyboard", name: "Storyboard", ready: (state) => state.board, missing: "No storyboard yet. Claude draws it while you review the rough cut." },
  { id: "edit", name: "Edit", ready: (state) => state.render, missing: "Nothing is rendered yet. Rendering starts once you approve the rough cut and the storyboard." },
];

async function start() {
  const desk = await connect();
  if (!desk.slug) return listVideos(await desk.videos());
  const state = await desk.state();
  document.title = state.video.title;
  document.getElementById("title").textContent = state.video.title;
  const app = { desk, state, views: {} };
  globalThis.videodesk = app;                                   // for tests, and for a look around from the console
  if (state.cuts) app.store = watchSaving(new CutStore(desk, state), desk);
  drawTabs(app);
  addEventListener("hashchange", () => openStep(app));
  addEventListener("keydown", (event) => keys(app, event));
  await openStep(app);
  keepUp(app);
}

function listVideos(videos) {
  if (!videos.length) return view.replaceChildren(el("p.empty", {}, "No videos yet. Put a recording in raw/ and ask Claude to edit it."));
  view.replaceChildren(el("div", { style: "max-width:720px;margin:32px auto;padding:0 16px;display:grid;gap:8px" }, el("h2", {}, "Your videos"),
    videos.map((video) => el("a", { href: video.slug, style: "color:inherit;text-decoration:none;display:flex;gap:16px;padding:14px;background:var(--panel);border:1px solid var(--line);border-radius:7px" },
      el("strong", {}, video.title), el("span.soft.time", {}, clock(video.duration)),
      el("span", { style: "margin-left:auto" }, video.approved.board ? "Storyboard approved" : video.approved.cut ? "Rough cut approved" : "Waiting for your review")))));
}

function watchSaving(store, desk) {
  const show = (text, trouble = false) => (saved.textContent = text, saved.classList.toggle("trouble", trouble));
  store.addEventListener("saving", () => show("Saving…"));
  store.addEventListener("saved", () => show(`${desk.where} · version ${store.cuts.version}`));
  store.addEventListener("trouble", () => show(store.problem, true));
  show(`${desk.where} · version ${store.cuts.version}`);
  addEventListener("beforeunload", (event) => (store.unsaved || store.saving) && event.preventDefault());
  return store;
}

// ---------------------------------------------------------------- steps

const currentStep = () => STEPS.find((step) => `#${step.id}` === location.hash) ?? STEPS[0];

function drawTabs(app) {
  tabs.replaceChildren(...STEPS.map((step) => el("button", { role: "tab", "aria-selected": String(step === currentStep()), onclick: () => (location.hash = step.id) }, step.name)));
}

async function openStep(app) {
  const step = currentStep();
  for (const other of Object.values(app.views)) if (other !== app.views[step.id]) other.hide?.();
  drawTabs(app);
  if (!step.ready(app.state)) return view.replaceChildren(el("p.empty", {}, step.missing));
  app.views[step.id] ??= await makeView(app, step.id);
  view.replaceChildren(app.views[step.id].node);
  app.views[step.id].wake?.();
}

async function makeView(app, id) {
  const { desk, state, store } = app;
  if (id === "rough-cut") {
    const [reply] = await Promise.all([fetch(desk.media("work/peaks.bin")), document.fonts.load("500 12px Barlow"), document.fonts.load("600 13px 'Barlow Condensed'")]);
    return new RoughCut(desk, state, store, new Uint8Array(await reply.arrayBuffer()));
  }
  throw new Error(`There is no step called ${id}.`);
}

function keys(app, event) {
  if (/^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName) || event.isComposing) return;
  if (event.key === " " && event.target.closest("button, a")) return;               // Space presses the focused button
  if (app.views[currentStep().id]?.key?.(event) !== false) event.preventDefault();
}

// ---------------------------------------------------------------- changes made by Claude while the page is open

function keepUp(app) {
  let last = null;
  const look = async () => {
    const stamp = await app.desk.stamp().catch(() => null);
    if (stamp) {
      const text = JSON.stringify(stamp);
      if (last !== null && text !== last) await absorb(app, stamp);
      last = text;
    }
    setTimeout(look, LOOK_EVERY);
  };
  look();
}

async function absorb(app, stamp) {
  const { store } = app, state = await app.desk.state();
  Object.assign(app.state, state);
  if (store && state.cuts && !store.unsaved && !store.saving) {
    if (state.cuts.version !== store.cuts.version) store.adopt(state.cuts, state.joins);
    else Object.assign(store, { cuts: { ...store.cuts, approved: state.cuts.approved }, joins: state.joins });
  } else if (!store && state.cuts) app.store = watchSaving(new CutStore(app.desk, state), app.desk);
  const listening = ["waiting", "running"].includes(stamp.jobs.listen?.state);
  if (app.views["rough-cut"]) (app.views["rough-cut"].listening = listening, app.views["rough-cut"].showChecks());
  for (const later of Object.values(app.views)) later.update?.(state, stamp);
  if (!app.views[currentStep().id] && currentStep().ready(state)) await openStep(app);
}

start().catch((error) => view.replaceChildren(el("p.empty", {}, `The player could not open: ${error.message}`)));
