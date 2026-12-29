/** The rough cut tab: ties the picture, the tape, the words and the checks to one cut. */
import { Breath, Timeline, clipAt, cutWords, including, moveEdge, restoreWords, split, without } from "./cuts.js";
import { Checks } from "./checks.js";
import { Playback } from "./playback.js";
import { Tape } from "./tape.js";
import { Transcript } from "./transcript.js";
import { clock, el, icon, toast } from "./dom.js";

const JOIN_WINDOW = 1.4;                       // seconds played either side of a join

export class RoughCut {
  constructor(desk, state, store, peaks) {
    const { video, transcript } = state;
    Object.assign(this, { desk, store, video, words: transcript.words, transcript, rate: video.rate, frames: video.frames, picked: null, listening: false });
    this.quietest = (a, b) => quietest(peaks, a, b);
    const videos = [el("video", { tabindex: "-1" }), el("video", { tabindex: "-1" })];
    this.playback = new Playback(videos, desk.media("work/preview.mp4"), desk.media("work/player.wav"), video.rate);
    this.veil = el("p.veil", { hidden: true }, "Cut from the edit");
    this.stage = el("div.stage", { style: `--shape:${video.width}/${video.height}`, onclick: () => this.toggle() }, videos, this.veil);
    this.tape = new Tape({ frames: video.frames, rate: video.rate, words: transcript.words, peaks });
    this.text = new Transcript(transcript.words, video.rate);
    this.checks = new Checks(video.rate, desk.canListen);
    this.node = el("div.rough", {}, this.stage, this.text.node, this.checks.node, this.makeTransport(), this.tape.node);
    this.wire();
    this.refresh();
    this.showActions();
    this.seek(store.clips[0]?.in ?? 0);
  }

  // ---------------------------------------------------------------- layout and wiring

  makeTransport() {
    const button = (spec, label, action, ...content) => el(spec, { onclick: action, "aria-label": label, title: label }, content);
    this.playButton = button("button.play", "Play or pause (Space)", () => this.toggle(), icon("play"));
    this.time = el("span.clock.time");
    this.undoButton = button("button", "Undo (Ctrl or ⌘ Z)", () => this.store.undo(), icon("undo"), "Undo");
    this.redoButton = button("button", "Redo (Shift Ctrl or ⌘ Z)", () => this.store.redo(), icon("redo"));
    this.cutButton = button("button", "Cut what is picked (Delete)", () => this.cutPicked(), "Cut", el("kbd", {}, "Del"));
    this.backButton = button("button", "Put back what is picked (R)", () => this.restorePicked(), "Put back", el("kbd", {}, "R"));
    this.splitButton = button("button", "Split the clip at the playhead (S)", () => this.split(), "Split", el("kbd", {}, "S"));
    return el("div.transport", {},
      el("div.group", {}, button("button", "Previous cut (↑)", () => this.jump(-1), icon("back")), this.playButton, button("button", "Next cut (↓)", () => this.jump(1), icon("next"))),
      this.time, el("div.group", {}, this.splitButton, this.cutButton, this.backButton), el("div.group", {}, this.undoButton, this.redoButton),
      el("div.group.push", {}, button("button", "Zoom out", () => this.tape.zoomBy(1 / 1.7), "−"), button("button", "Show the whole recording", () => this.tape.setZoom(0), "Fit"),
        button("button", "Zoom in", () => this.tape.zoomBy(1.7), "+")));
  }

  wire() {
    const { store, playback, tape, text, checks } = this, on = (target, type, act) => target.addEventListener(type, (event) => act(event.detail ?? {}));
    on(store, "change", () => this.refresh());
    on(store, "saved", () => this.showChecks());
    on(playback, "time", () => this.showTime());
    on(playback, "state", () => this.playButton.replaceChildren(icon(playback.playing ? "pause" : "play")));
    on(tape, "scrub", ({ frame }) => this.seek(frame));
    on(tape, "pick", ({ frame }) => this.pickAt(frame));
    on(tape, "edge", (detail) => this.dragEdge(detail));
    on(text, "seek", ({ time }) => this.seek(time * this.rate));
    on(text, "pick", (range) => this.pickWords(range));
    on(text, "restore", ({ first, last }) => this.restore(first, last));
    on(text, "hear", ({ first, last }) => this.hear(this.words[first].start - 0.15, this.words[last].end + 0.2));
    on(text, "spell", ({ index, text: fixed }) => store.change({ spelling: { ...store.spelling, [this.words[index].id]: fixed } }));
    on(checks, "hear", (span) => this.hear(span.in / this.rate - 0.4, span.out / this.rate + 0.4));
    on(checks, "hearjoin", ({ join }) => this.playJoins([join]));
    on(checks, "playjoins", () => this.playJoins(store.joins.joins));
    on(checks, "answer", (answer) => this.answer(answer));
    on(checks, "approve", ({ undo }) => this.approve(undo));
    on(checks, "listen", () => (this.listening = true, this.showChecks(), this.desk.listen().catch((error) => toast(error.message))));
  }

  // ---------------------------------------------------------------- showing

  refresh(clips = this.store.clips) {
    const { store } = this;
    this.timeline = new Timeline(clips, this.rate);
    this.tape.show({ clips, flags: store.flags, spelling: store.spelling });
    this.text.show({ clips, spelling: store.spelling, flags: store.flags, removed: store.cuts.removed, pauses: store.cuts.pauses });
    this.undoButton.disabled = !store.past.length;
    this.redoButton.disabled = !store.future.length;
    if (this.picked && !this.picked.words) this.pickAt((this.picked.in + this.picked.out) / 2);
    this.showChecks();
    this.showTime();
  }

  showChecks() {
    const { store } = this;
    this.checks.show({ cuts: store.cuts, clips: store.clips, flags: store.flags, joins: store.joins, seconds: this.timeline.seconds, whole: this.frames / this.rate, listening: this.listening });
  }

  /** The playhead moves on the recording; the clock shows its place in the edit. */
  showTime() {
    const { time, playing } = this.playback, frame = Math.floor(time * this.rate + 1e-3), place = this.timeline.toEdit(frame);
    this.frame = frame;
    this.tape.setHead(time * this.rate, playing);
    this.text.follow(time, playing);
    this.veil.hidden = place !== null;
    const shown = place === null ? "cut" : clock(place / this.rate);
    this.time.replaceChildren(shown, el("small", {}, `of ${clock(this.timeline.seconds)}`));
  }

  // ---------------------------------------------------------------- playing

  seek(frame) {
    this.playback.seek(Math.max(0, Math.min(this.frames - 1, frame)) / this.rate);
  }

  toggle() {
    if (this.playback.playing) return this.playback.pause();
    const { clips } = this.store, here = this.playback.time;
    let rest = clips.map((clip) => ({ start: clip.in / this.rate, end: clip.out / this.rate })).filter((piece) => piece.end > here + 1.5 / this.rate);
    if (!rest.length) rest = clips.map((clip) => ({ start: clip.in / this.rate, end: clip.out / this.rate }));
    else if (rest[0].start < here) rest[0] = { ...rest[0], start: Math.floor(here * this.rate + 1e-3) / this.rate };
    this.start(rest);
  }

  start(pieces, options) {
    return this.playback.play(pieces, options).catch((error) => toast(error.message));
  }

  /** Play a stretch of the recording as it was filmed, cut parts included. */
  hear(start, end) {
    this.start([{ start: Math.max(0, start), end: Math.min(this.frames / this.rate, end) }]);
  }

  playJoins(joins) {
    const { clips } = this.store, seconds = (frame) => frame / this.rate;
    this.start(joins.flatMap((join) => {
      const left = clips.find((clip) => clip.id === join.left), right = clips.find((clip) => clip.id === join.right);
      if (!left || !right) return [];
      return [{ start: Math.max(seconds(left.in), seconds(left.out) - JOIN_WINDOW), end: seconds(left.out) },
        { start: seconds(right.in), end: Math.min(seconds(right.out), seconds(right.in) + JOIN_WINDOW) }];
    }));
  }

  jump(direction) {
    const places = this.store.clips.map((clip) => clip.in), here = this.frame;
    const next = direction > 0 ? places.find((place) => place > here) : places.findLast((place) => place < here - 3);
    this.seek(next ?? (direction > 0 ? this.store.clips.at(-1).out - 1 : places[0]));
  }

  // ---------------------------------------------------------------- picking

  pickWords(range) {
    this.picked = { words: range, in: this.words[range.first].start * this.rate, out: this.words[range.last].end * this.rate };
    this.text.pick(range);
    this.tape.pick(this.picked);
    this.seek(this.picked.in);
    this.showActions();
  }

  /** Pick the clip, or the cut stretch, under a frame of the tape. */
  pickAt(frame) {
    const { clips } = this.store, clip = clipAt(clips, frame);
    this.picked = clip ? { clip: clip.id, in: clip.in, out: clip.out }
      : { gap: true, in: clips.findLast((c) => c.out <= frame)?.out ?? 0, out: clips.find((c) => c.in > frame)?.in ?? this.frames };
    this.text.pick(null);
    this.tape.pick(this.picked);
    this.showActions();
  }

  unpick() {
    this.picked = null;
    this.text.pick(null);
    this.tape.pick(null);
    this.showActions();
  }

  showActions() {
    this.cutButton.disabled = !this.picked || Boolean(this.picked.gap);
    this.backButton.disabled = !this.picked || Boolean(this.picked.clip);
  }

  // ---------------------------------------------------------------- editing

  get breath() {
    const sounds = [...this.transcript.unclear, ...this.transcript.noises], playing = new Set(this.timeline.words(this.words).map((word) => word.id));
    return new Breath(this.words, sounds, this.frames / this.rate, this.quietest).learn((word) => playing.has(word.id));
  }

  change(clips) {
    if (!clips.length) return toast("That would leave nothing in the edit.");
    this.store.change({ clips });
  }

  cutPicked() {
    const { picked, store } = this;
    if (!picked || picked.gap) return;
    if (picked.words) this.change(cutWords(store.clips, this.breath, picked.words.first, picked.words.last, this.rate, this.frames));
    else this.change(without(store.clips, picked.in, picked.out));
  }

  restorePicked() {
    if (!this.picked || this.picked.clip) return;
    if (this.picked.words) this.restore(this.picked.words.first, this.picked.words.last);
    else this.change(including(this.store.clips, this.picked.in, this.picked.out));
  }

  restore(first, last) {
    this.change(restoreWords(this.store.clips, this.breath, first, last, this.rate, this.frames));
  }

  split() {
    const clips = split(this.store.clips, this.frame);
    if (!clips) return toast("Put the playhead inside a clip to split it.");
    this.change(clips);
    this.pickAt(this.frame);
  }

  dragEdge({ id, side, frame, done }) {
    const clips = moveEdge(this.store.clips, id, side, frame, this.frames), clip = clips.find((c) => c.id === id);
    if (done) return this.change(clips);
    this.tape.show({ clips });
    this.seek(side === "in" ? clip.in : clip.out - 1);
  }

  /** Move the edge of the clip under the playhead to the playhead. */
  trimTo(side) {
    const clip = clipAt(this.store.clips, this.frame);
    if (clip) this.dragEdge({ id: clip.id, side, frame: side === "in" ? this.frame : this.frame + 1, done: true });
  }

  answer({ id, state }) {
    const { store } = this, flag = store.flags.find((f) => f.id === id);
    const clips = state === "cut" ? without(store.clips, flag.in, flag.out) : state === "restore" ? including(store.clips, flag.in, flag.out) : store.clips;
    store.change({ clips, flags: store.flags.map((f) => (f === flag ? { ...f, state } : f)) });
  }

  approve(undo) {
    this.store.approve(undo).then(() => toast(undo ? "Approval taken back." : "Approved. The storyboard is next."), (error) => toast(error.message));
  }

  // ---------------------------------------------------------------- keys

  key(event) {
    const command = event.ctrlKey || event.metaKey, name = event.key.toLowerCase();
    if (command && name === "z") return event.shiftKey ? this.store.redo() : this.store.undo();
    if (command && name === "y") return this.store.redo();
    if (command || event.altKey) return false;
    const step = event.shiftKey ? this.rate : 1;
    const acts = {
      " ": () => this.toggle(), arrowleft: () => this.seek(this.frame - step), arrowright: () => this.seek(this.frame + step), arrowup: () => this.jump(-1), arrowdown: () => this.jump(1),
      s: () => this.split(), delete: () => this.cutPicked(), backspace: () => this.cutPicked(), r: () => this.restorePicked(), i: () => this.trimTo("in"), o: () => this.trimTo("out"), escape: () => this.unpick(),
    };
    return acts[name] ? acts[name]() : false;
  }

  hide() {
    this.playback.pause();
  }
}

/** The quietest 10 ms between two times. */
function quietest(peaks, from, to) {
  let best = Math.max(0, Math.floor(from * 100));
  for (let i = best; i < Math.min(peaks.length, Math.ceil(to * 100)); i++) if (peaks[i] < peaks[best]) best = i;
  return (best + 0.5) / 100;
}
