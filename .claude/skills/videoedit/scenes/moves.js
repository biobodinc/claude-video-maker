/* Type and motion helpers. Every move sits at an absolute second on one paused timeline, so any frame can be drawn on its own. */
const tl = gsap.timeline({ paused: true });
const pick = (sel) => gsap.utils.toArray(sel);

// ---------------------------------------------------------------- type

/* Set text as large as its box allows, in balanced lines. *Stars* stress words; a | forces a line break. Runs once, before anything moves. */
function setType(sel, text, { width, height, most, least = 28, lines = 5, leading = 0.96 }) {
  const box = pick(sel)[0];
  const ruler = box.appendChild(document.createElement("span"));
  ruler.style.cssText = "position:absolute;visibility:hidden;white-space:pre;font-size:100px";
  const measure = (words) => ((ruler.textContent = words.map((w) => w.text).join(" ")), ruler.offsetWidth);
  const rows = text.split("|").map(stressed).filter((row) => row.length);
  const layouts = rows.length > 1 ? [rows] : Array.from({ length: Math.min(lines, rows[0].length) }, (_, i) => balance(rows[0], i + 1, measure));
  const sized = layouts.map((layout) => ({ layout, size: Math.min(most, (width / Math.max(...layout.map(measure))) * 100, height / (layout.length * leading)) }));
  const best = Math.max(...sized.map(({ size }) => size)), { layout, size } = sized.find((option) => option.size > best * 0.94);
  ruler.remove();
  box.style.fontSize = `${Math.max(least, Math.floor(size))}px`;
  box.style.lineHeight = leading;
  box.replaceChildren(...layout.map(line));
  if (size < least) note(`“${text.replace(/[*|]/g, "")}” does not fit: make it shorter.`);
  else if (size < 40) note(`“${text.replace(/[*|]/g, "")}” comes out small (${Math.floor(size)} px): make it shorter.`);
}

/* Something the storyboard should warn about. */
function note(text) { (window.__notes ||= []).push(text); }

/* "Edit *the story* first" -> [{text, stress}] */
function stressed(text) {
  let on = false;
  return text.trim().split(/\s+/).filter(Boolean).map((word) => {
    const starts = word.startsWith("*"), ends = /\*[.,!?:;]?$/.test(word);
    on ||= starts;
    const item = { text: word.replaceAll("*", ""), stress: on };
    if (ends) on = false;
    return item;
  });
}

/* Break words into n lines so the widest line is as narrow as it can be. */
function balance(words, n, measure) {
  const wrap = (limit) => words.reduce((rows, word) => {
    const last = rows.at(-1);
    if (last && measure([...last, word]) <= limit) last.push(word);
    else rows.push([word]);
    return rows;
  }, []);
  let low = Math.max(...words.map((word) => measure([word]))), high = measure(words);
  while (high - low > 2) {
    const middle = (low + high) / 2;
    if (wrap(middle).length <= n) high = middle; else low = middle;
  }
  return wrap(high);
}

function line(words) {
  const mask = document.createElement("span"), inner = mask.appendChild(document.createElement("span"));
  mask.className = "mask";
  mask.dataset.layoutAllowOverflow = "";                       // the type waits below its mask on purpose
  words.forEach((word, i) => {
    if (i) inner.append(" ");
    if (!word.stress) return inner.append(word.text);
    const run = i && words[i - 1].stress ? inner.lastElementChild ?? inner.lastChild : null;
    if (run?.classList?.contains("em")) {                      // two stressed words in a row share one block
      inner.lastChild.remove();
      return run.lastChild.append(" " + word.text);
    }
    const em = inner.appendChild(document.createElement("em"));
    em.className = "em";
    em.append(document.createElement("i"), Object.assign(document.createElement("span"), { textContent: word.text }));
  });
  return mask;
}

/* Lines that belong together look better at one size: the smallest any of them needed. */
function sameSize(boxes) {
  const size = Math.min(...pick(boxes).map((box) => parseFloat(box.style.fontSize)));
  for (const box of pick(boxes)) box.style.fontSize = `${size}px`;
}

/* Bring type down until it is no wider than its room. */
function shrink(sel, width) {
  for (const box of pick(sel)) {
    let size = parseFloat(getComputedStyle(box).fontSize);
    while (box.scrollWidth > width && size > 24) box.style.fontSize = `${(size -= 1)}px`;
  }
}

// ---------------------------------------------------------------- motion

const SIDES = { left: "inset(0% 100% 0% 0%)", right: "inset(0% 0% 0% 100%)", top: "inset(0% 0% 100% 0%)", bottom: "inset(100% 0% 0% 0%)" };
const OPEN = "inset(0% 0% 0% 0%)";

/* A field of colour (or a picture) sweeps in from one side, or away towards it. */
function wipe(sel, at, side = "left", d = MOTION.enter) { tl.fromTo(sel, { clipPath: SIDES[side] }, { clipPath: OPEN, duration: d, ease: "power4.inOut" }, at); }
function unwipe(sel, at, side = "left", d = MOTION.leave) { tl.to(sel, { clipPath: SIDES[side], duration: d, ease: "power3.in" }, at); }

/* Type comes up from behind its own baseline. The parent must be a .mask. */
function rise(sel, at, d = MOTION.enter, stagger = 0.06) { tl.fromTo(sel, { yPercent: 115 }, { yPercent: 0, duration: d, ease: MOTION.ease, stagger }, at); }
/* Stressed words that wear their colour from the first frame. */
function marked(sel) { gsap.set(pick(sel).map((word) => word.lastChild), { color: "var(--em-ink)" }); }
/* The colour block behind a stressed word draws itself, and the word takes its ink. */
function stress(sel, at, d = MOTION.enter * 0.8) {
  const words = pick(sel);
  if (!words.length) return;
  tl.fromTo(words.map((word) => word.firstChild), { scaleX: 0 }, { scaleX: 1, duration: d, ease: "power4.inOut" }, at);
  tl.to(words.map((word) => word.lastChild), { color: "var(--em-ink)", duration: d * 0.4, ease: "none" }, at + d * 0.35);
}
/* Something small lands with a little weight. */
function pop(sel, at, d = MOTION.enter * 0.8) { tl.fromTo(sel, { scale: 0 }, { scale: 1, duration: d, ease: "back.out(1.7)" }, at); }
/* A bar or line grows from its start. */
function grow(sel, at, d = MOTION.enter, axis = "scaleX") { tl.fromTo(sel, { [axis]: 0 }, { [axis]: 1, duration: d, ease: "power3.inOut" }, at); }
function show(sel, at, d = 0.25) { tl.fromTo(sel, { opacity: 0 }, { opacity: 1, duration: d, ease: "power1.out" }, at); }
function dim(sel, at, to = 0.4, d = 0.3) { tl.to(sel, { opacity: to, duration: d, ease: "power1.out" }, at); }
/* Constant, barely visible movement that keeps a held shot alive. */
function push(sel, from, to, at, d) { tl.fromTo(sel, { scale: from }, { scale: to, duration: d, ease: "none", immediateRender: at === 0 }, at); }
/* The speaker leaves the full frame for a part of it: the window closes in while the picture inside resettles around the face. */
function aside(name, from, to, frame, at, d) {
  tl.fromTo(`#${name}-window`, from, { ...to, duration: d, ease: "power3.inOut" }, at);
  tl.fromTo(`#${name}-frame`, frame, { x: 0, y: 0, scale: 1, duration: d, ease: "power3.inOut" }, at);
}
function slide(sel, from, to, at, d, ease = "power4.inOut") { tl.fromTo(sel, from, { ...to, duration: d, ease, immediateRender: at === 0 }, at); }

/* A number, as large as its room allows, runs from one value to another. The value is written by a setter, because a seek does not fire onUpdate. */
function count(sel, { from, to, places, width, height }, at, d) {
  const box = pick(sel)[0], whole = box.querySelector("#whole"), digits = box.querySelector("#digits");
  const text = (n) => n.toLocaleString("en-US", { minimumFractionDigits: places, maximumFractionDigits: places });
  const wide = (n) => ((digits.textContent = text(n)), whole.offsetWidth);
  box.style.fontSize = "100px";
  digits.style.fontVariantNumeric = "tabular-nums";
  box.style.fontSize = `${Math.floor(Math.min((width / Math.max(wide(from), wide(to))) * 100, height / 0.76))}px`;
  if (to >= from) Object.assign(digits.style, { display: "inline-block", minWidth: `${(wide(to), digits.offsetWidth)}px`, textAlign: "right" });      // growing numbers keep their right edge
  const state = { value: from, get n() { return this.value; }, set n(value) { this.value = value; digits.textContent = text(value); } };
  state.n = from;
  tl.to(state, { n: to, duration: d, ease: "power2.inOut" }, at);
}

/* Captions, one group on screen at a time. The word being said takes the highlight colour. */
function captions(groups, width, highlight) {
  shrink(".cap .fits", width);
  for (const group of groups) {
    tl.set(`#${group.id}`, { visibility: "visible" }, group.start);
    tl.set(`#${group.id}`, { visibility: "hidden" }, group.end);
    if (highlight) group.words.forEach((at, i) => {
      tl.set(`#${group.id} b[data-n="${i}"]`, { color: highlight }, at);
      if (i + 1 < group.words.length) tl.set(`#${group.id} b[data-n="${i}"]`, { color: "inherit" }, group.words[i + 1]);
    });
  }
}

// ---------------------------------------------------------------- for particular scenes

/* Strips run in from the edge, and their words follow. */
function strips(sel, at, d) {
  const right = pick(sel)[0].classList.contains("right");
  pick(`${sel} .mask`).forEach((mask, i) => {
    const start = at + i * 0.09;
    wipe(mask, start, right ? "right" : "left", d);
    tl.fromTo(mask.firstChild, { xPercent: right ? 14 : -14 }, { xPercent: 0, duration: d * 1.2, ease: MOTION.ease }, start + d * 0.25);
    stress(mask.querySelectorAll(".em"), start + d * 0.9);
  });
}

/* Wrap every word in its own <b>, keeping the lines. The marked ones take a colour of their own. */
function splitWords(sel, marked, colour) {
  for (const inner of pick(`${sel} .mask > span`)) {
    const words = inner.textContent.split(" ");
    inner.replaceChildren(...words.flatMap((word, i) => [i ? " " : "", Object.assign(document.createElement("b"), { textContent: word })]));
  }
  pick(`${sel} b`).forEach((word, i) => marked.includes(i) && (word.style.color = colour));
}

function lightUp(sel, times) {
  pick(sel).forEach((word, i) => tl.fromTo(word, { opacity: 0.2 }, { opacity: 1, duration: 0.14, ease: "power1.out" }, Math.max(0, (times[i] ?? times.at(-1)) - 0.04)));
}
