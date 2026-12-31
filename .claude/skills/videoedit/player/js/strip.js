/** The beats drawn to scale on a strip of tape. Click a beat to jump to it; drag along the ruler to scrub. */
import { clock, el } from "./dom.js";

const RULER_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600], LABEL_ROOM = 58;
const SMALLEST = 62, WIDEST = 40000;            // px: a usual beat, and the whole strip

export class Strip extends EventTarget {
  constructor(label) {
    super();
    this.ruler = el("div.ruler", { onpointerdown: (event) => this.scrub(event) });
    this.row = el("div.row-of-beats");
    this.pins = el("div.pins");
    this.head = el("div.head");
    this.inner = el("div.inner", {}, this.ruler, this.row, this.pins, this.head);
    this.node = el("div.beat-strip", { role: "group", "aria-label": label }, this.inner);
    this.beats = [];
    this.seconds = 0;
    new ResizeObserver(() => this.layout()).observe(this.node);
  }

  /** beats: [{id, start, end, name, still, mark}], pins: [{id, at, text}] */
  show(beats, seconds, pins = []) {
    Object.assign(this, { beats, seconds, marks: pins });
    this.now = undefined;
    this.blocks = beats.map((beat, i) => el(`button.block${beat.mark ? `.${beat.mark}` : ""}`, { title: `${i + 1}. ${beat.name}${beat.line ? `: ${beat.line}` : ""}`, "aria-label": `Beat ${i + 1}, ${clock(beat.start)}, ${beat.name}`, onclick: () => this.tell("beat", { id: beat.id }) },
      beat.still && el("img", { src: beat.still, alt: "", loading: "lazy", draggable: "false" }), el("b", {}, String(i + 1)), el("span", {}, beat.name)));
    this.row.replaceChildren(...this.blocks);
    this.flags = pins.map((pin) => el("button.pin", { title: pin.text, "aria-label": `Note at ${clock(pin.at)}: ${pin.text}`, onclick: () => this.tell("pin", { id: pin.id }) }));
    this.pins.replaceChildren(...this.flags);
    this.layout();
  }

  layout() {
    const room = this.node.clientWidth;
    if (!room || !this.seconds) return;
    const lengths = this.beats.map((beat) => beat.end - beat.start).sort((a, b) => a - b), usual = lengths[lengths.length >> 1] || 1;
    this.scale = Math.max(room / this.seconds, Math.min(SMALLEST / usual, WIDEST / this.seconds));
    this.inner.style.width = `${Math.round(this.seconds * this.scale)}px`;
    this.beats.forEach((beat, i) => Object.assign(this.blocks[i].style, { left: `${beat.start * this.scale}px`, width: `${(beat.end - beat.start) * this.scale}px` }));
    this.marks.forEach((pin, i) => (this.flags[i].style.left = `${pin.at * this.scale}px`));
    const step = RULER_STEPS.find((seconds) => seconds * this.scale >= LABEL_ROOM) ?? RULER_STEPS.at(-1);
    this.ruler.replaceChildren(...Array.from({ length: Math.ceil(this.seconds / step) }, (_, i) => el("i", { style: `left:${i * step * this.scale}px` }, clock(i * step).replace(/\.0$/, ""))));
    this.setTime(this.time ?? 0);
  }

  setTime(time, playing = false) {
    this.time = time;
    if (!this.scale) return;
    const x = time * this.scale, { node } = this;
    this.head.style.transform = `translateX(${x}px)`;
    const now = this.beats.findLast((beat) => beat.start <= time + 1e-6)?.id;
    if (now !== this.now) {
      this.now = now;
      this.beats.forEach((beat, i) => this.blocks[i].toggleAttribute("aria-current", beat.id === now));
    }
    const hidden = x < node.scrollLeft + 8 || x > node.scrollLeft + node.clientWidth - 24;
    if (hidden && !this.scrubbing) node.scrollTo({ left: Math.max(0, x - node.clientWidth * (playing ? 0.12 : 0.4)), behavior: "auto" });
  }

  scrub(event) {
    if (event.button) return;
    const go = ({ clientX }) => this.tell("seek", { time: Math.max(0, Math.min(this.seconds, (clientX - this.inner.getBoundingClientRect().left) / this.scale)) });
    this.scrubbing = true;
    this.ruler.setPointerCapture(event.pointerId);
    this.ruler.onpointermove = go;
    this.ruler.onpointerup = this.ruler.onpointercancel = () => (this.ruler.onpointermove = null, this.scrubbing = false);
    go(event);
  }

  tell(type, detail) {
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }
}
