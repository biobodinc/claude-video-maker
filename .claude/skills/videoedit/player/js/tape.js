/** The recording as a strip of tape: waveform, kept clips with draggable edges, flags, words and playhead. */
import { clock, el } from "./dom.js";
import { clipAt } from "./cuts.js";

const RULER = 20, BAND = 40, DEEP = 100, WORDS = 146, HEIGHT = 176;
const MAX_ZOOM = 420, SNAP = 7;                        // pixels per second, pixels
const STEPS = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600];

export class Tape extends EventTarget {
  constructor({ frames, rate, words, peaks }) {
    super();
    Object.assign(this, { frames, rate, words, peaks, seconds: frames / rate, zoom: 0, head: 0, model: { clips: [], flags: [], spelling: {} }, handles: new Map() });
    this.canvas = el("canvas", { "aria-hidden": "true" });
    this.headLine = el("div.head");
    this.pickBox = el("div.picked", { hidden: true });
    this.tip = el("div.tip", { hidden: true });
    this.over = el("div.over", {}, this.pickBox, this.headLine, this.tip);
    this.strip = el("div.strip", {}, this.canvas, this.over);
    this.window = el("div.window", { tabindex: "-1" }, this.strip);
    this.node = el("section.tape", { "aria-label": "Timeline of the recording" }, this.window);
    this.window.addEventListener("scroll", () => this.redraw());
    this.window.addEventListener("wheel", (event) => this.wheel(event), { passive: false });
    this.strip.addEventListener("pointerdown", (event) => this.press(event));
    new ResizeObserver(() => this.resize()).observe(this.window);
  }

  // ---------------------------------------------------------------- size and zoom

  get fit() { return this.window.clientWidth / this.seconds; }
  x(frame) { return (frame / this.rate) * this.zoom; }
  frameAt(clientX) {
    const x = clientX - this.strip.getBoundingClientRect().left;
    return Math.max(0, Math.min(this.frames, (x / this.zoom) * this.rate));
  }

  /** A place on the strip, moved in so that `room` pixels on both sides of it can be seen. */
  inView(x, room) {
    const { scrollLeft, clientWidth } = this.window;
    return Math.max(scrollLeft + room, Math.min(scrollLeft + clientWidth - room, x));
  }

  resize() {
    if (!this.window.clientWidth) return;
    const wasFit = !this.zoom || this.zoom <= (this.lastFit ?? 0) + 0.01;
    this.lastFit = this.fit;
    this.setZoom(wasFit ? this.fit : this.zoom);
  }

  /** Zoom while the given moment stays under the same spot on screen. */
  setZoom(zoom, around = this.head, screenX = null) {
    const place = screenX ?? Math.min(this.window.clientWidth, Math.max(0, this.x(around) - this.window.scrollLeft)) * (this.zoom ? 1 : 0);
    this.zoom = Math.min(MAX_ZOOM, Math.max(this.fit, zoom));
    this.strip.style.width = `${Math.max(this.window.clientWidth, this.seconds * this.zoom)}px`;
    this.window.scrollLeft = this.x(around) - place;
    this.setHead(this.head);
    this.redraw();
  }

  zoomBy(factor) { this.setZoom(this.zoom * factor); }

  wheel(event) {
    if (!event.ctrlKey && !event.metaKey) {
      if (Math.abs(event.deltaY) > Math.abs(event.deltaX) && this.zoom > this.fit + 0.01) {
        event.preventDefault();
        this.window.scrollLeft += event.deltaY;
      }
      return;
    }
    event.preventDefault();
    const left = this.window.getBoundingClientRect().left;
    this.setZoom(this.zoom * Math.exp(-event.deltaY * 0.004), this.frameAt(event.clientX), event.clientX - left);
  }

  // ---------------------------------------------------------------- what is shown

  show(model) {
    Object.assign(this.model, model);
    this.redraw();
  }

  setHead(frame, follow = false) {
    this.head = frame;
    const x = this.x(frame);
    this.headLine.style.transform = `translateX(${x}px)`;
    if (!follow) return;
    const { scrollLeft, clientWidth } = this.window;
    if (x < scrollLeft || x > scrollLeft + clientWidth * 0.92) this.window.scrollLeft = x - clientWidth * 0.12;
  }

  redraw() {
    if (this.waiting || !this.zoom) return;
    this.waiting = requestAnimationFrame(() => {
      this.waiting = 0;
      this.draw();
      this.placeHandles();
      this.placePick();
    });
  }

  draw() {
    const { canvas, window: view, model } = this, width = view.clientWidth, density = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(width * density)) {
      Object.assign(canvas, { width: Math.round(width * density), height: HEIGHT * density });
      canvas.style.cssText = `width:${width}px;height:${HEIGHT}px`;
    }
    const pen = canvas.getContext("2d"), style = getComputedStyle(this.node), colour = (name) => resolve(style, name);
    const left = view.scrollLeft, shown = [left / this.zoom, (left + width) / this.zoom];
    pen.setTransform(density, 0, 0, density, 0, 0);
    pen.clearRect(0, 0, width, HEIGHT);
    const at = (frame) => this.x(frame) - left;
    this.drawRuler(pen, shown, left, colour("--soft"));
    pen.fillStyle = hatch(pen, colour("--line"), left);
    pen.fillRect(0, BAND, width, DEEP);
    this.drawWave(pen, 0, width, left, colour("--soft"), 0.75);
    pen.font = "600 13px 'Barlow Condensed'";
    model.clips.forEach((clip, i) => {
      const a = at(clip.in), b = at(clip.out);
      if (b < 0 || a > width) return;
      pen.fillStyle = colour("--tape");
      pen.beginPath();
      pen.roundRect(a, BAND, Math.max(2, b - a), DEEP, 4);
      pen.fill();
      this.drawWave(pen, Math.max(0, a), Math.min(width, b), left, colour("--tape-ink"), 1);
      pen.fillStyle = colour("--tape-ink");
      if (b - a > 26) pen.fillText(String(i + 1), a + 9, BAND + 14);
    });
    for (const flag of model.flags) {
      if (flag.state !== "open") continue;
      pen.fillStyle = colour("--mark");
      pen.beginPath();
      pen.roundRect(at(flag.in) - 1, 24, Math.max(10, at(flag.out) - at(flag.in) + 2), 11, 3);
      pen.fill();
    }
    this.drawWords(pen, shown, left, colour);
  }

  drawRuler(pen, [from, to], left, ink) {
    const step = STEPS.find((s) => s * this.zoom >= 62) ?? 600;
    pen.fillStyle = ink;
    pen.font = "500 12px Barlow";
    for (let t = Math.floor(from / step) * step; t <= to; t += step) {
      const x = Math.round(t * this.zoom - left);
      pen.fillRect(x, RULER - 5, 1, 5);
      pen.fillText(step < 1 ? clock(t) : clock(t).slice(0, -2), x + 4, RULER - 6);
    }
  }

  drawWave(pen, fromX, toX, left, ink, strength) {
    const { peaks, zoom } = this, middle = BAND + DEEP / 2, perPixel = 100 / zoom;       // one peak every 10 ms
    pen.fillStyle = ink;
    pen.globalAlpha = strength;
    for (let x = Math.floor(fromX); x < toX; x++) {
      const first = Math.floor((x + left) * perPixel), last = Math.max(first + 1, Math.floor((x + 1 + left) * perPixel));
      let top = 0;
      for (let i = first; i < last && i < peaks.length; i++) if (peaks[i] > top) top = peaks[i];
      const tall = Math.max(1, Math.sqrt(top / 255) * (DEEP - 16));                     // square root keeps quiet speech visible
      pen.fillRect(x, middle - tall / 2, 1, tall);
    }
    pen.globalAlpha = 1;
  }

  drawWords(pen, [from, to], left, colour) {
    if (this.zoom < 38) return;
    pen.font = "500 14px Barlow";
    let free = -Infinity;
    for (const word of this.words) {
      if (word.end < from || word.start > to) continue;
      const x = word.start * this.zoom - left, text = this.model.spelling[word.id] ?? word.text, wide = pen.measureText(text).width;
      if (x < free) continue;
      const kept = clipAt(this.model.clips, ((word.start + word.end) / 2) * this.rate);
      pen.fillStyle = colour(kept ? "--ink" : "--soft");
      pen.fillText(text, x, WORDS + 14);
      if (!kept) pen.fillRect(x, WORDS + 9, wide, 1.5);
      free = x + wide + 5;
    }
  }

  // ---------------------------------------------------------------- clip edges

  /** One real button per edge in sight, so edges work with a mouse, a finger or the arrow keys. */
  placeHandles() {
    const { scrollLeft, clientWidth } = this.window, used = new Set();
    this.model.clips.forEach((clip, i) => {
      for (const side of ["in", "out"]) {
        const x = this.x(clip[side]), key = `${clip.id}-${side}`;
        if (x < scrollLeft - 40 || x > scrollLeft + clientWidth + 40) continue;
        used.add(key);
        if (!this.handles.has(key)) this.handles.set(key, this.makeHandle(clip.id, side));
        const handle = this.handles.get(key);
        handle.style.left = `${x}px`;
        handle.setAttribute("aria-label", `${side === "in" ? "Start" : "End"} of clip ${i + 1}, ${clock(clip[side] / this.rate)}. Arrow keys move it by one frame.`);
      }
    });
    for (const [key, handle] of this.handles) if (!used.has(key)) (handle.remove(), this.handles.delete(key));
  }

  makeHandle(id, side) {
    const handle = el(`button.edge.${side}`, {
      onpointerdown: (event) => this.grab(event, id, side, handle),
      onkeydown: (event) => {
        const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
        if (!step) return;
        event.preventDefault();
        event.stopPropagation();
        const clip = this.model.clips.find((c) => c.id === id);
        this.tell("edge", { id, side, frame: clip[side] + step * (event.shiftKey ? 10 : 1), done: true });
      },
    });
    this.over.append(handle);
    return handle;
  }

  grab(event, id, side, handle) {
    if (event.button) return;
    event.preventDefault();
    event.stopPropagation();
    handle.focus({ preventScroll: true });
    handle.setPointerCapture(event.pointerId);
    handle.classList.add("held");
    const start = this.model.clips.find((clip) => clip.id === id)[side], from = this.frameAt(event.clientX), head = this.head;
    let frame = start, moved = false;
    const move = (e) => {
      const raw = start + this.frameAt(e.clientX) - from;
      moved ||= Math.abs(raw - start) * this.zoom / this.rate > 2;
      if (!moved) return;
      frame = Math.round(e.altKey ? raw : this.snap(raw, head));
      this.tell("edge", { id, side, frame, done: false });
      const clip = this.model.clips.find((c) => c.id === id);
      this.tip.hidden = false;
      this.tip.textContent = this.describeEdge(clip, side);
      this.tip.style.left = `${this.inView(this.x(clip[side]), this.tip.offsetWidth / 2 + 4)}px`;
    };
    const drop = (e) => {
      handle.removeEventListener("pointermove", move);
      handle.classList.remove("held");
      this.tip.hidden = true;
      if (moved) this.tell("edge", { id, side, frame: e.type === "pointercancel" ? start : frame, done: true });
      else this.tell("scrub", { frame: start, done: true });
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", drop, { once: true });
    handle.addEventListener("pointercancel", drop, { once: true });
  }

  /** Edges stick to just outside words, and to where the playhead was when the drag began. Hold Alt to place them freely. */
  snap(frame, head) {
    const reach = (SNAP / this.zoom) * this.rate, time = frame / this.rate;
    let best = Math.abs(head - frame) < reach ? head : null;
    for (const word of this.words) {
      if (word.end < time - 1 || word.start > time + 1) continue;
      for (const place of [(word.start - 0.05) * this.rate, (word.end + 0.06) * this.rate]) {
        if (Math.abs(place - frame) < Math.min(reach, best === null ? Infinity : Math.abs(best - frame))) best = place;
      }
    }
    return best ?? frame;
  }

  describeEdge(clip, side) {
    const inside = this.words.filter((word) => { const m = ((word.start + word.end) / 2) * this.rate; return clip.in <= m && m < clip.out; });
    const word = side === "in" ? inside[0] : inside.at(-1);
    return `${clock(clip[side] / this.rate)}${word ? `  ${side === "in" ? "starts" : "ends"} with “${this.model.spelling[word.id] ?? word.text}”` : ""}`;
  }

  // ---------------------------------------------------------------- picking and scrubbing

  pick(span) {
    this.picked = span;
    this.placePick();
  }

  placePick() {
    this.pickBox.hidden = !this.picked;
    if (!this.picked) return;
    this.pickBox.style.left = `${this.x(this.picked.in) - 2}px`;
    this.pickBox.style.width = `${this.x(this.picked.out) - this.x(this.picked.in) + 4}px`;
  }

  press(event) {
    if (event.button || event.pointerType === "touch") return this.tap(event);
    event.preventDefault();
    const scrub = (e, done) => this.tell("scrub", { frame: this.frameAt(e.clientX), done });
    const y = event.clientY - this.strip.getBoundingClientRect().top;
    scrub(event, false);
    if (y >= BAND) this.tell("pick", { frame: this.frameAt(event.clientX) });
    this.strip.setPointerCapture(event.pointerId);
    const move = (e) => scrub(e, false);
    this.strip.addEventListener("pointermove", move);
    const end = (e) => (this.strip.removeEventListener("pointermove", move), scrub(e, true));
    this.strip.addEventListener("pointerup", end, { once: true });
  }

  /** On a touch screen a drag scrolls the tape, so only a tap moves the playhead. */
  tap(event) {
    if (event.button) return;
    this.strip.addEventListener("click", (e) => {
      this.tell("scrub", { frame: this.frameAt(e.clientX), done: true });
      this.tell("pick", { frame: this.frameAt(e.clientX) });
    }, { once: true });
  }

  tell(type, detail) {
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }
}

/** Canvas needs real colours, so light-dark() is resolved through a throwaway element. */
const seen = new Map();
function resolve(style, name) {
  const raw = style.getPropertyValue(name).trim(), key = `${style.colorScheme}|${matchMedia("(prefers-color-scheme: dark)").matches}|${document.documentElement.dataset.theme}|${raw}`;
  if (!seen.has(key)) {
    const probe = el("i", { style: `color:var(${name});display:none` });
    document.body.append(probe);
    seen.set(key, getComputedStyle(probe).color);
    probe.remove();
  }
  return seen.get(key);
}

let hatching = null;
function hatch(pen, colour, left) {
  if (hatching?.colour !== colour) {
    const tile = el("canvas", { width: 8, height: 8 }), brush = tile.getContext("2d");
    brush.strokeStyle = colour;
    brush.lineWidth = 1.2;
    for (const shift of [-8, 0, 8]) (brush.moveTo(shift - 1, 9), brush.lineTo(shift + 9, -1));
    brush.stroke();
    hatching = { colour, pattern: pen.createPattern(tile, "repeat") };
  }
  hatching.pattern.setTransform(new DOMMatrix().translate(-(left % 8), 0));
  return hatching.pattern;
}
