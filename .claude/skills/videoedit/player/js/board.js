/** The storyboard tab: every beat with its line, its stills and what will move, and a run-through of them against the voice, or an ad's music. */
import { KINDS, laidOut, resolve } from "./beats.js";
import { Timeline } from "./cuts.js";
import { clock, el, icon, length, plural, toast } from "./dom.js";
import { Notes } from "./notes.js";
import { Playback, piecesFrom } from "./playback.js";
import { Strip } from "./strip.js";

const FORMAT_NAMES = { long: "16:9", short: "9:16" };

export class Storyboard {
  constructor(app) {
    const { desk, state, ad } = app;
    Object.assign(this, { app, desk, ad, store: app.store, rate: state.video.rate, words: state.transcript?.words ?? [], placed: [], heard: state.video.sound });
    this.playback = new Playback([], "", desk.sound(this.heard), this.rate);
    this.picture = el("img", { alt: "" });
    this.stage = el("div.stage.sheet", { onclick: () => this.toggle() }, this.picture);
    this.strip = new Strip("Beats");
    this.cards = el("ol.beats");
    this.verdict = el("div.verdict");
    this.notes = new Notes(app, "board", {
      here: () => this.placeOf(this.now), of: (note) => this.placeOf(note.beat, note.at), hold: () => this.playback.pause(),
      name: ({ beat, at }) => (this.number(beat) ? `beat ${this.number(beat)}` : `${clock(at)}, on a beat that is gone`), go: ({ beat }) => this.jumpTo(beat),
    });
    this.side = el("div.side", {}, this.stage, this.makeTransport(), this.strip.node, el("section.panel.decide", { "aria-label": "Notes and approval" }, el("div.scroll", {}, this.verdict, this.notes.node)));
    this.node = el("div.board", {}, el("section.panel.list", { "aria-label": "Beats" }, this.cards), this.side);
    this.wire();
    this.update();
  }

  makeTransport() {
    const button = (spec, label, action, ...content) => el(spec, { onclick: action, "aria-label": label, title: label }, content);
    this.playButton = button("button.play", "Play or pause (Space)", () => this.toggle(), icon("play"));
    this.time = el("span.clock.time");
    this.shapes = this.app.shapes(() => this.showStill());
    return el("div.transport", {}, el("div.group", {}, button("button", "Previous beat (↑)", () => this.jump(-1), icon("back")), this.playButton, button("button", "Next beat (↓)", () => this.jump(1), icon("next"))),
      this.time, el("div.group.push", {}, this.shapes.node));
  }

  wire() {
    this.store?.addEventListener("change", () => this.update());
    this.playback.addEventListener("time", () => this.showTime());
    this.playback.addEventListener("state", () => this.playButton.replaceChildren(icon(this.playback.playing ? "pause" : "play")));
    this.strip.addEventListener("beat", ({ detail }) => this.jumpTo(detail.id));
    this.strip.addEventListener("seek", ({ detail }) => this.seek(Math.floor(detail.time * this.rate)));
  }

  // ---------------------------------------------------------------- showing

  /** Work the beats out again from the cut as it is this second. An ad plays through from its first frame to its last. */
  update() {
    const { board, drawn, jobs, video } = this.app.state;
    this.clips = this.ad ? [{ id: "c1", in: 0, out: board.frames }] : this.store.clips;
    this.timeline = new Timeline(this.clips, this.rate);
    this.placed = this.ad ? laidOut(board.beats) : resolve(board.beats, this.words, this.timeline, this.store.spelling);
    if (video.sound !== this.heard) this.playback.replace(this.desk.sound((this.heard = video.sound)));
    this.beats = new Map(board.beats.map((beat) => [beat.id, beat]));
    const failed = jobs?.board?.state === "failed" ? jobs.board.problem : "";
    this.views = new Map(this.placed.map((place) => {
      const entry = drawn?.beats?.[place.id], fresh = entry && entry.line === place.line && entry.frames === place.to - place.from && drawn.from?.[1] === board.version;
      return [place.id, { place, beat: this.beats.get(place.id), entry, late: fresh ? "" : this.desk.hosted ? `From before ${this.ad ? "the last change" : "your trim"}` : failed ? "Could not be drawn again" : "Drawing again…" }];
    }));
    const looks = JSON.stringify([this.placed, [...this.views.values()].map(({ entry, late }) => [entry, late]), board.version, failed]);
    if (looks !== this.looks) {
      this.looks = looks;
      this.cards.replaceChildren(...this.placed.map((place, i) => this.card(this.views.get(place.id), i + 1)), ...this.resting(board));
      if (failed) this.cards.prepend(el("li.ask", {}, el("p", {}, `The stills could not be drawn again: ${failed}`)));
    }
    this.strip.show(this.placed.map((place) => ({ id: place.id, start: place.from / this.rate, end: place.to / this.rate, line: place.line, name: KINDS[this.beats.get(place.id).visual.kind], mark: this.views.get(place.id).entry?.missing ? "missing" : "" })), this.timeline.seconds);
    this.now = undefined;
    this.showVerdict();
    this.notes.show();
    this.showTime();
  }

  card({ place, beat, entry, late }, number) {
    const seconds = (place.to - place.from) / this.rate, formats = this.app.formats;
    const opening = !this.ad && this.words.find((word) => word.id === beat.anchor.word), moved = opening && place.words[0] !== opening.id && number > 1;
    return el("li.beat", { "data-beat": place.id },
      el("header", {}, el("b", {}, String(number)), el("h3", {}, KINDS[beat.visual.kind]), el("span.soft.time", {}, `${clock(place.from / this.rate)}, ${seconds.toFixed(1)} s`)),
      el(`div.stills${late ? ".late" : ""}`, {}, formats.map((format) => el(`button.still.${format}`, { onclick: () => (this.shapes.pick(format), this.jumpTo(place.id)), "aria-label": `Beat ${number}, ${FORMAT_NAMES[format]} still` },
        entry?.stills[format] ? el("img", { src: this.desk.media(`work/board/${entry.stills[format]}`), alt: "", loading: "lazy" }) : null)), late && el("span.late-word", {}, late)),
      el("div.about", {}, place.line ? el("blockquote", {}, `“${place.line}”`) : el("p.soft", {}, "No words on screen."),
        entry && el("p.moves", {}, el("b", {}, "Moves: "), moves(entry.moves, formats)),
        beat.why && el("p.soft", {}, beat.why),
        entry?.missing && el("div.ask", {}, el("p", {}, el("b", {}, this.ad ? "Picture needed. " : "Missing footage. "), entry.missing, this.ad ? ". Nothing is rendered before it is there." : " Until then this beat shows you talking.")),
        entry?.advice.map((line) => el("p.advice", {}, line)),
        moved && el("p.soft", {}, `Its opening word “${this.store.spelling[opening.id] ?? opening.text}” was trimmed, so it starts on the next one.`),
        el("div.row", {}, el("button.small", { onclick: () => this.playBeat(place.id) }, icon("play"), "Play this beat"), el("button.small.plain", { onclick: () => (this.jumpTo(place.id), this.notes.write(this.placeOf(place.id))) }, "Write a note"))));
  }

  /** Beats with nothing left to say in this cut. */
  resting(board) {
    const gone = board.beats.filter((beat) => !this.views.has(beat.id));
    return gone.length ? [el("li.gone", {}, el("p.soft", {}, `${plural(gone.length, "beat")} left out because all of ${gone.length === 1 ? "its" : "their"} words are trimmed: ${gone.map((beat) => `“${beat.anchor.text}…”`).join(", ")} ${gone.length === 1 ? "It comes" : "They come"} back when the words do.`))] : [];
  }

  showVerdict() {
    const { board, cuts, drawn, reference_pace: pace } = this.app.state, { approved, version } = board;
    const missing = this.placed.filter((place) => this.views.get(place.id).entry?.missing).length, every = this.timeline.seconds / this.placed.length;
    const facts = el("div.facts", {}, el("p", {}, `${plural(this.placed.length, "beat")} in ${length(this.timeline.seconds)}, so a new picture every ${every.toFixed(1)} s.${pace ? ` Your reference changes every ${pace.median.toFixed(1)} s.` : ""}`),
      this.ad && el("p", {}, board.music ? `Music: ${board.music.file.split("/").at(-1)}. Press play to hear it under the stills.` : "There is no music, so this ad is silent."),
      missing > 0 && el("p", {}, `${plural(missing, "beat")} still ${missing === 1 ? "needs" : "need"} ${this.ad ? "a picture" : "footage"}.`));
    const next = this.ad || cuts.approved ? null : el("p", {}, "The rough cut still needs your approval too. ", el("a", { href: "#rough-cut" }, "Go to it"));
    const act = (undo) => this.approve(undo);
    this.verdict.replaceChildren(...[
      approved ? el("p.done", {}, icon("tick"), `Storyboard approved (version ${approved.version})`) : null, facts,
      approved ? el("div.row", {}, el("button.small", { onclick: () => act(true) }, "Take the approval back"))
        : el("div.row", {}, el("button.main", { onclick: () => act(false), disabled: !drawn?.beats }, `Approve storyboard ${version}`)),
      next, !approved && el("p.soft", {}, `Nothing gets animated until you approve this${this.ad ? "" : " and the rough cut"}.`),
    ].filter(Boolean));
  }

  approve(undo) {
    const { desk, state, refresh } = this.app;
    desk.approve("board", state.board.version, undo).then(async () => {
      await refresh();
      toast(undo ? "Approval taken back." : `Storyboard approved. ${desk.after}`);
    }, (error) => toast(error.message));
  }

  showTime() {
    const { time, playing } = this.playback, frame = this.timeline.toEdit(Math.floor(time * this.rate + 1e-3)) ?? 0, seconds = frame / this.rate;
    const now = this.placed.findLast((place) => place.from <= frame)?.id;
    this.frame = frame;
    this.time.replaceChildren(clock(seconds), el("small", {}, `of ${clock(this.timeline.seconds)}`));
    this.strip.setTime(seconds, playing);
    if (now === this.now) return;
    this.now = now;
    this.showStill();
    for (const card of this.cards.children) card.toggleAttribute("aria-current", card.dataset.beat === now);
    const card = [...this.cards.children].find((one) => one.dataset.beat === now);
    if (card && this.node.isConnected && this.cards.scrollHeight > this.cards.clientHeight + 4) this.cards.scrollTo({ top: card.offsetTop - 8, behavior: "smooth" });
  }

  showStill() {
    const { format } = this.app, name = this.views.get(this.now)?.entry?.stills[format];
    this.stage.dataset.shape = format;
    this.shapes.show();
    if (name) this.picture.src = this.desk.media(`work/board/${name}`);
    this.picture.hidden = !name;
  }

  // ---------------------------------------------------------------- moving about

  number(beat) { return this.placed.findIndex((place) => place.id === beat) + 1; }

  placeOf(beat, at = 0) {
    const place = this.placed.find((one) => one.id === beat);
    return { beat, at: place ? Math.round((place.from / this.rate) * 100) / 100 : at };
  }

  seek(frame) {
    this.playback.seek(this.timeline.toSource(Math.max(0, Math.min(this.timeline.frames - 1, frame))) / this.rate);
  }

  jumpTo(beat) {
    const place = this.placed.find((one) => one.id === beat);
    if (place) this.seek(place.from);
  }

  jump(direction) {
    const at = this.number(this.now) - 1, back = direction < 0 && this.frame > this.placed[at].from + this.rate / 2;
    this.jumpTo(this.placed[Math.max(0, Math.min(this.placed.length - 1, back ? at : at + direction))].id);
  }

  toggle() {
    if (this.playback.playing) return this.playback.pause();
    this.start(piecesFrom(this.clips, this.rate, this.playback.time));
  }

  playBeat(beat) {
    const { from, to } = this.placed.find((place) => place.id === beat), { clips } = this, { starts } = this.timeline;
    this.start(clips.flatMap((clip, i) => {
      const first = Math.max(from, starts[i]), last = Math.min(to, starts[i] + clip.out - clip.in);
      return last > first ? [{ start: (clip.in + first - starts[i]) / this.rate, end: (clip.in + last - starts[i]) / this.rate }] : [];
    }));
  }

  start(pieces) {
    this.playback.play(pieces).catch((error) => toast(error.message));
  }

  key(event) {
    if (event.ctrlKey || event.metaKey || event.altKey) return false;
    const acts = { " ": () => this.toggle(), arrowup: () => this.jump(-1), arrowdown: () => this.jump(1), arrowleft: () => this.jump(-1), arrowright: () => this.jump(1), n: () => this.notes.write() };
    return acts[event.key.toLowerCase()] ? acts[event.key.toLowerCase()]() : false;
  }

  wake() { this.update(); }
  hide() { this.playback.pause(); }
}

/** What will move: once when both shapes move alike, otherwise one line each. */
function moves(entry, formats) {
  const texts = formats.map((format) => entry[format]);
  return texts.every((text) => text === texts[0]) ? texts[0] : formats.map((format, i) => el("span.shape-moves", {}, el("i", {}, FORMAT_NAMES[format]), ` ${texts[i]}`));
}
