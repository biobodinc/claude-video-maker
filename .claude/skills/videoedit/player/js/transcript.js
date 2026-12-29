/** The transcript, line by line: what plays, what went and why. Words can be picked, cut, put back or respelled. */
import { clock, el } from "./dom.js";
import { wordPlays } from "./cuts.js";

const LINE_BREAK = 0.35;

export class Transcript extends EventTarget {
  constructor(words, rate) {
    super();
    Object.assign(this, { words, rate, spans: [], picked: null, current: -1 });
    this.count = el("span.soft");
    this.lines = el("div.scroll");
    this.node = el("section.panel.words", { "aria-label": "Transcript" }, el("header", {}, el("h2", {}, "Words"), this.count), this.lines);
    this.lines.addEventListener("pointerdown", (event) => this.press(event));
    this.lines.addEventListener("dblclick", (event) => this.respell(this.indexOf(event.target)));
  }

  show({ clips, spelling, flags, removed, pauses }) {
    const { words, rate } = this;
    const plays = words.map((word) => wordPlays(clips, word, rate));
    this.plays = plays;
    this.spelling = spelling;
    const reasons = new Map();
    for (const item of removed) {
      if (!item.words) continue;
      const [first, last] = item.words.map((id) => Number(id.slice(1)) - 1);
      for (let i = first; i <= last; i++) reasons.set(i, item);
    }
    const scroll = this.lines.scrollTop, rows = [];
    this.spans = [];
    let first = 0;
    for (let i = 1; i <= words.length; i++) {
      const breaks = i === words.length || plays[i] !== plays[i - 1] || reasons.get(i) !== reasons.get(i - 1) || words[i].start - words[i - 1].end > LINE_BREAK;
      if (!breaks) continue;
      rows.push(this.row(first, i - 1, plays[first], reasons.get(first), flags));
      if (i < words.length) rows.push(this.silence(i - 1, plays, clips, pauses));
      first = i;
    }
    this.lines.replaceChildren(...rows.filter(Boolean));
    this.lines.scrollTop = scroll;
    this.count.textContent = `${plays.filter(Boolean).length} of ${words.length} kept`;
    this.current = -1;
    this.pick(this.picked);
  }

  row(first, last, kept, reason, flags) {
    const start = this.words[first].start, end = this.words[last].end, open = (action) => () => this.tell(action, { first, last });
    const flagged = flags.some((flag) => flag.state === "open" && flag.in / this.rate < end && flag.out / this.rate > start);
    const text = el("p.text", {}, this.words.slice(first, last + 1).flatMap((word, n) => {
      const fixed = this.spelling[word.id];
      const span = el(`i${fixed ? ".fixed" : ""}`, { "data-word": first + n, title: fixed ? `Heard as “${word.text}”` : undefined }, fixed ?? word.text);
      this.spans[first + n] = span;
      return n ? [" ", span] : [span];
    }));
    const why = kept ? null : el("p.why", {}, reason ? reason.kind : "cut by hand",
      el("button.small", { onclick: open("restore"), "aria-label": `Put back: ${text.textContent}` }, "Put back"),
      el("button.small.plain", { onclick: open("hear") }, "Hear it"));
    return el(`div.line${kept ? "" : ".gone"}${flagged ? ".flagged" : ""}`, {},
      el("button.at", { onclick: () => this.tell("seek", { time: start }), "aria-label": `Go to ${clock(start)}` }, clock(start)), el("div", {}, text, why));
  }

  /** Say what happened to a longer silence: kept as a pause, or cut as dead air. */
  silence(index, plays, clips, pauses) {
    const a = this.words[index].end, b = this.words[index + 1].start;
    if (b - a < 0.7 || !plays[index] || !plays[index + 1]) return null;
    const left = clips.reduce((sum, clip) => sum + Math.max(0, Math.min(b, clip.out / this.rate) - Math.max(a, clip.in / this.rate)), 0);
    if (b - a - left > 0.3) return el("p.quiet", {}, `${(b - a).toFixed(1)} s of dead air cut to ${left.toFixed(1)} s`);
    return pauses.some((pause) => Math.abs(pause.start - a) < 0.05) ? el("p.quiet", {}, `pause of ${(b - a).toFixed(1)} s kept`) : null;
  }

  // ---------------------------------------------------------------- picking words

  indexOf(node) {
    const index = node?.closest?.("[data-word]")?.dataset.word;
    return index === undefined ? -1 : Number(index);
  }

  press(event) {
    const index = this.indexOf(event.target);
    if (index < 0 || event.button) return;
    const anchor = event.shiftKey && this.picked ? this.picked.anchor : index;
    this.tell("pick", { anchor, first: Math.min(anchor, index), last: Math.max(anchor, index) });
    if (event.pointerType === "touch") return;                    // a finger drag scrolls the list
    const move = (e) => {
      const over = this.indexOf(document.elementFromPoint(e.clientX, e.clientY));
      if (over >= 0) this.tell("pick", { anchor, first: Math.min(anchor, over), last: Math.max(anchor, over) });
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", () => window.removeEventListener("pointermove", move), { once: true });
  }

  pick(range) {
    if (this.picked) for (let i = this.picked.first; i <= this.picked.last; i++) this.spans[i]?.classList.remove("picked");
    this.picked = range;
    if (range) for (let i = range.first; i <= range.last; i++) this.spans[i]?.classList.add("picked");
  }

  /** Correct a misheard word where it stands. Captions and the storyboard use the new spelling. */
  respell(index) {
    if (index < 0) return;
    const span = this.spans[index], before = span.textContent;
    const box = el("input", { value: before, "aria-label": `Correct “${before}”`, style: `width:${Math.max(5, before.length + 3)}ch;padding:1px 5px;display:inline-block` });
    let finished = false;
    const finish = (save) => {
      if (finished) return;
      finished = true;
      const text = box.value.trim();
      box.replaceWith(span);
      if (save && text && text !== before) this.tell("spell", { index, text });
    };
    box.addEventListener("keydown", (event) => {
      event.stopPropagation();
      if (event.key === "Enter") finish(true);
      if (event.key === "Escape") finish(false);
    });
    box.addEventListener("blur", () => finish(true));
    span.replaceWith(box);
    box.focus();
    box.select();
  }

  // ---------------------------------------------------------------- following playback

  follow(time, playing) {
    let low = 0, high = this.words.length;
    while (low < high) {
      const middle = (low + high) >> 1;
      if (this.words[middle].start <= time + 0.02) low = middle + 1;
      else high = middle;
    }
    const index = low - 1, word = this.words[index], now = word && time < word.end + 0.25 ? index : -1;
    if (now === this.current) return;
    this.spans[this.current]?.classList.remove("now");
    this.current = now;
    const span = this.spans[now];
    if (!span) return;
    span.classList.add("now");
    if (!playing) return;
    const box = this.lines.getBoundingClientRect(), place = span.getBoundingClientRect();
    if (this.lines.scrollHeight > this.lines.clientHeight && (place.top < box.top + 30 || place.bottom > box.bottom - 50)) this.lines.scrollTop += place.top - box.top - box.height / 3;
  }

  tell(type, detail) {
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }
}
