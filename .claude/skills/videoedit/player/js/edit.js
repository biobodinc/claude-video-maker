/** The edit tab: the finished video, its beats, notes on any moment of it, and what the sync check found. */
import { KINDS } from "./beats.js";
import { clock, el, icon, plural, toast } from "./dom.js";
import { Notes } from "./notes.js";
import { Strip } from "./strip.js";

export class Edit {
  constructor(app) {
    Object.assign(this, { app, desk: app.desk, rate: app.state.video.rate, beats: [] });
    this.video = el("video", { playsInline: true, preload: "auto", class: "on", onplay: () => this.playing(true), onpause: () => this.playing(false), ontimeupdate: () => this.showTime(), onseeked: () => this.showTime(), onended: () => this.playing(false),
      onerror: () => this.video.src && this.fail("Ask Claude to render it again.") });
    this.veil = el("p.veil.soon", {}, "Loading the video…");
    this.stage = el("div.stage.sheet", { onclick: () => this.toggle() }, this.video, this.veil);
    this.strip = new Strip("Beats of the finished video");
    this.news = el("div.news", { role: "status" });
    this.verdict = el("div.verdict");
    this.sync = el("div.sync");
    this.notes = new Notes(app, "edit", {
      here: () => this.here(), of: (note) => this.placeOf(note), hold: () => this.video.pause(), go: ({ at }) => this.seek(at),
      name: ({ beat, at }) => `${clock(at)}${this.number(beat) ? `, beat ${this.number(beat)}` : ""}`,
    });
    this.desktop = el("div.edit", {}, this.stage, this.makeTransport(), this.strip.node, el("section.panel.decide", { "aria-label": "Notes and checks" }, el("div.scroll", {}, this.notes.node, this.verdict, this.sync)));
    this.waiting = el("div.waiting");
    this.node = el("div.edit-tab", {}, this.news, this.desktop, this.waiting);
    this.strip.addEventListener("beat", ({ detail }) => this.jumpTo(detail.id));
    this.strip.addEventListener("seek", ({ detail }) => this.seek(detail.time));
    this.strip.addEventListener("pin", ({ detail }) => this.seek(this.placeOf(this.notes.mine.find((note) => note.id === detail.id)).at));
    this.update();
  }

  makeTransport() {
    const button = (spec, label, action, ...content) => el(spec, { onclick: action, "aria-label": label, title: label }, content);
    this.playButton = button("button.play", "Play or pause (Space)", () => this.toggle(), icon("play"));
    this.time = el("span.clock.time");
    this.shapes = this.app.shapes(() => this.load());
    return el("div.transport", {}, el("div.group", {}, button("button", "Previous beat (↑)", () => this.jump(-1), icon("back")), this.playButton, button("button", "Next beat (↓)", () => this.jump(1), icon("next"))),
      this.time, button("button", "Write a note here (N)", () => this.notes.write(), "Note here", el("kbd", {}, "N")), el("div.group.push", {}, this.shapes.node));
  }

  // ---------------------------------------------------------------- showing

  update() {
    const { render } = this.app.state;
    this.showNews();
    this.desktop.hidden = !render;
    this.waiting.hidden = Boolean(render);
    if (!render) return this.showGates();
    this.beats = render.beats.map((beat) => ({ ...beat, start: beat.from / this.rate, end: beat.to / this.rate, name: KINDS[beat.kind] }));
    this.seconds = render.frames / this.rate;
    this.load();
    this.notes.show();
    this.showStrip();
    this.showVerdict();
    this.showSync();
    this.showTime();
  }

  /** What has to happen before there is a video. */
  showGates() {
    const { cuts, board, jobs } = this.app.state, { ad } = this.app, busy = working(jobs), ready = (ad || cuts?.approved) && board?.approved;
    const gate = (done, name, link) => el(`li${done ? ".done" : ""}`, {}, done ? icon("tick") : el("i"), done ? `${name} approved` : [`${name} `, el("a", { href: link }, "needs your approval")]);
    this.waiting.replaceChildren(el("h2", {}, ready ? "Ready to render" : "Rendering waits for you"),
      el("ol.gates", {}, !ad && gate(cuts?.approved, "Rough cut", "#rough-cut"), board ? gate(board.approved, "Storyboard", "#storyboard") : el("li", {}, el("i"), "Storyboard: Claude is drawing it")),
      ...(ready && !this.desk.hosted && !busy ? [el("button.main", { onclick: () => this.render() }, "Render both videos")] : []));
  }

  showStrip() {
    const { render, drawn } = this.app.state, { format } = this.app;
    const still = (beat) => drawn?.beats?.[beat.id]?.stills[format], late = new Set(this.app.state.changes?.beats);
    this.strip.show(this.beats.map((beat) => ({ ...beat, still: still(beat) && this.desk.media(`work/board/${still(beat)}`), mark: beat.missing ? "missing" : late.has(beat.id) ? "stale" : render.version > 1 && beat.fresh ? "new" : "" })), this.seconds,
      this.notes.mine.filter((note) => note.state === "open").map((note) => ({ id: note.id, at: this.placeOf(note).at, text: note.text })));
  }

  /** One line on top when the video on screen is not the newest, or a render is running. */
  showNews() {
    const { ad, store } = this.app, what = ad ? "The storyboard" : "The cut or the storyboard";
    const { render, changes, jobs, progress } = this.app.state, failed = jobs?.render?.state === "failed" && jobs.render.problem;
    const say = (...content) => (this.news.replaceChildren(...content), (this.news.hidden = !content.length));
    if (progress || working(jobs)) {
      const { what: doing = "Starting", done = 0, total = 0 } = progress ?? {};
      return say(el("p", {}, `${doing}${total ? `: ${done} of ${plural(total, "clip")}` : "…"}`), el("progress", total ? { max: total, value: done } : {}));
    }
    if (this.desk.hosted) return (ad || store.cuts.version === this.desk.pack.base.cut) && !changes?.differs ? say() : say(el("p", {}, `${what} changed after this video was made. Claude renders the changed beats once you tell it.`));
    if (failed) return say(el("p", {}, `The last render stopped: ${failed}`), el("button.small", { onclick: () => this.render() }, "Try again"));
    if (!render || !changes?.differs) return say();
    const names = changes.beats.map((id) => this.number(id, render.beats)).filter(Boolean), some = names.length && names.length === changes.beats.length;
    const { cuts, board } = this.app.state, waits = !ad && !cuts?.approved ? ["#rough-cut", "Approve the rough cut first"] : !board?.approved ? ["#storyboard", "Approve the storyboard first"] : null;
    say(el("p", {}, `${what} changed after this video was made. ${!changes.beats.length ? "Nothing has to be rendered, only joined again." : some ? `Only beat${names.length > 1 ? "s" : ""} ${listed(names)} will be rendered again.` : `${plural(changes.beats.length, "beat")} will be rendered.`}`),
      waits ? el("a", { href: waits[0] }, waits[1]) : el("button.small", { onclick: () => this.render() }, "Make the new version"));
  }

  showVerdict() {
    const { render } = this.app.state, { approved, version, files } = render, missing = this.beats.filter((beat) => beat.missing);
    this.verdict.replaceChildren(...[
      approved && el("p.done", {}, icon("tick"), `Finished video approved (version ${approved.version})`),
      missing.length > 0 && el("p", {}, `Beat${missing.length > 1 ? "s" : ""} ${listed(missing.map((beat) => this.number(beat.id)))} still ${missing.length > 1 ? "need" : "needs"} footage: ${missing.map((beat) => beat.missing).join(" ")}`),
      el("div.row", {}, approved ? el("button.small", { onclick: () => this.approve(true) }, "Take the approval back") : el("button.main", { onclick: () => this.approve(false) }, `Approve video ${version}`)),
      !this.desk.hosted && el("ul.files", {}, Object.values(files).map((file) => el("li", {}, el("a", { href: this.desk.media(`out/${file.file}`, version), download: file.file }, file.file), el("span.soft", {}, ` ${file.width}×${file.height}, ${(file.bytes / 1e6).toFixed(1)} MB`)))),
    ].filter(Boolean));
  }

  showSync() {
    const reports = Object.entries(this.app.state.render.sync), wrong = reports.flatMap(([format, report]) => report.seams.filter((seam) => !seam.ok).map((seam) => ({ ...seam, format })));
    const places = Math.max(...reports.map(([, report]) => report.seams.length)), names = reports.map(([format]) => this.app.formatName(format)).join(" and ");
    const { ad } = this.app, music = reports.some(([, report]) => report.heard);
    this.sync.replaceChildren(el("h3", {}, wrong.length ? `Out of step in ${plural(wrong.length, "place")}` : ad ? "In step at every beat" : "In step at every cut"),
      el("p.soft", {}, ad ? `Checked at the start and end of every beat, ${plural(places, "place")}, in ${names}: ${music ? "the picture changes on the exact frame, and the music plays from where it should" : "the picture changes on the exact frame. There is no sound"}.`
        : `Picture and sound were compared with the recording at ${plural(places, "place")}, every cut and beat edge, in ${names}.`),
      ...(wrong.length ? [el("ol.joins", {}, wrong.map((seam) => el("li.bad", {}, el("b", {}, this.app.formatName(seam.format)), el("span.time", {}, clock(seam.at)), el("span", {}, seam.note), el("button.small.plain", { onclick: () => this.seek(Math.max(0, seam.at - 1)), "aria-label": "Go there" }, icon("play")))))] : []));
  }

  // ---------------------------------------------------------------- the video

  /** Show the right file, and stay on the same moment when the shape or the version changes. */
  async load() {
    const { render } = this.app.state, file = render.files[this.app.format] ?? Object.values(render.files)[0], wanted = `${file.file} ${render.version}`, { video } = this;
    this.stage.dataset.shape = this.app.format;
    this.shapes.show();
    if (wanted === this.shown) return;
    this.shown = wanted;
    this.veil.hidden = false;
    if (this.strip.blocks) this.showStrip();
    const address = await this.desk.film(`out/${file.file}`, render.version).catch((error) => this.fail(error.message));
    if (!address || this.shown !== wanted) return;                               // something else was picked in the meantime
    const at = Math.min(video.currentTime, this.seconds - 1 / this.rate), going = !video.paused;
    video.src = address;
    video.addEventListener("loadedmetadata", () => {
      this.veil.hidden = true;
      if (at > 0) video.currentTime = at;
      if (going) video.play().catch(() => {});
    }, { once: true });
  }

  fail(why) {
    this.shown = "";
    this.veil.hidden = true;
    toast(`The finished video did not load. ${why}`);
  }

  playing(on) {
    this.playButton.replaceChildren(icon(on ? "pause" : "play"));
    cancelAnimationFrame(this.ticking);
    const tick = () => (this.showTime(), (this.ticking = requestAnimationFrame(tick)));
    if (on) tick();
  }

  showTime() {
    const time = this.video.currentTime;
    this.now = this.beats.findLast((beat) => beat.start <= time + 1e-3)?.id;
    this.time.replaceChildren(clock(time), el("small", {}, `of ${clock(this.seconds ?? 0)}`));
    this.strip.setTime(time, !this.video.paused);
  }

  toggle() {
    if (this.video.paused) this.video.play().catch((error) => toast(error.message));
    else this.video.pause();
  }

  seek(time) {
    const frame = Math.max(0, Math.min(this.app.state.render.frames - 1, Math.floor(time * this.rate + 1e-3)));
    this.video.currentTime = (frame + 0.5) / this.rate;
  }

  jumpTo(beat) {
    this.seek(this.beats.find((one) => one.id === beat).start);
  }

  jump(direction) {
    const at = this.beats.findIndex((beat) => beat.id === this.now), back = direction < 0 && this.video.currentTime > this.beats[at].start + 0.5;
    this.jumpTo(this.beats[Math.max(0, Math.min(this.beats.length - 1, back ? at : at + direction))].id);
  }

  // ---------------------------------------------------------------- places

  number(beat, beats = this.beats) { return beats.findIndex((one) => one.id === beat) + 1; }

  here() {
    const at = Math.round(this.video.currentTime * 100) / 100, beat = this.beats.find((one) => one.id === this.now);
    return { at, beat: beat?.id ?? "", into: beat ? Math.max(0, Math.round((at - beat.start) * 100) / 100) : 0 };
  }

  /** A note keeps its moment inside its beat, wherever that beat plays now. */
  placeOf(note) {
    const beat = this.beats.find((one) => one.id === note.beat);
    return { beat: beat ? note.beat : "", at: beat ? Math.min(beat.start + (note.into ?? 0), beat.end - 1 / this.rate) : Math.min(note.at, this.seconds ?? note.at) };
  }

  // ---------------------------------------------------------------- deciding

  render() {
    this.desk.render().then(() => this.app.refresh(), (error) => toast(error.message));
  }

  approve(undo) {
    const { desk, state, refresh } = this.app;
    desk.approve("edit", state.render.version, undo).then(async () => {
      await refresh();
      toast(undo ? "Approval taken back." : "Finished video approved.");
    }, (error) => toast(error.message));
  }

  key(event) {
    if (event.ctrlKey || event.metaKey || event.altKey || !this.app.state.render) return false;
    const step = event.shiftKey ? 1 : 1 / this.rate, go = (by) => (this.video.pause(), this.seek(this.video.currentTime + by));
    const acts = { " ": () => this.toggle(), arrowup: () => this.jump(-1), arrowdown: () => this.jump(1), arrowleft: () => go(-step), arrowright: () => go(step), n: () => this.notes.write() };
    return acts[event.key.toLowerCase()] ? acts[event.key.toLowerCase()]() : false;
  }

  wake() { this.update(); }
  hide() { this.video.pause(); }
}

const working = (jobs) => ["waiting", "running"].includes(jobs?.render?.state);
const listed = (names) => names.map(String).join(", ").replace(/, ([^,]*)$/, " and $1");
