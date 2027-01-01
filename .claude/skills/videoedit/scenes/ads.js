
// ---------------------------------------------------------------- only in ads

/* Break words into n lines like the one in moves.js, but keep a stressed phrase on one line unless that makes the type much smaller. */
function balance(words, n, measure) {
  const wrap = (parts, limit) => parts.reduce((rows, part) => {
    const last = rows.at(-1);
    if (last && measure([...last, ...part]) <= limit) last.push(...part);
    else rows.push([...part]);
    return rows;
  }, []);
  const narrowest = (parts) => {
    let low = Math.max(...parts.map(measure)), high = measure(words);
    while (high - low > 2) {
      const middle = (low + high) / 2;
      if (wrap(parts, middle).length <= n) high = middle; else low = middle;
    }
    return { rows: wrap(parts, high), high };
  };
  const single = words.map((word) => [word]), loose = narrowest(single);
  const whole = narrowest(words.reduce((parts, word, i) => (word.stress && i && words[i - 1].stress ? parts.at(-1).push(word) : parts.push([word]), parts), []));
  return (whole.high <= loose.high * 1.22 ? whole : loose).rows;
}

/* Where the ink of some words is, in em of the type of a box: how high capitals are, how far the words reach over them and under the line, and where that line is. */
function ink(box, text) {
  const css = getComputedStyle(box), pen = document.createElement("canvas").getContext("2d");
  pen.font = `${css.fontWeight} 100px ${css.fontFamily}`;
  const capital = pen.measureText("H"), all = pen.measureText(css.textTransform === "uppercase" ? text.toUpperCase() : text), high = capital.actualBoundingBoxAscent / 100;
  const line = parseFloat(css.lineHeight) / parseFloat(css.fontSize), foot = (line + (capital.fontBoundingBoxAscent - capital.fontBoundingBoxDescent) / 100) / 2;
  return { high, over: Math.max(0, all.actualBoundingBoxAscent / 100 - high), under: Math.max(0, all.actualBoundingBoxDescent / 100), line, foot };
}

/* A dollar sign or a comma reaches past the colour block behind a stressed phrase, and there its ink can't be seen. So the block, and the mask around it, grow by as much. */
const reaches = ({ over, under }) => over > 0.03 || under > 0.05;
function cover(ems) {
  const { high, over, under, line, foot } = ink(ems[0], ems.map((em) => em.textContent).join(" ")), size = parseFloat(getComputedStyle(ems[0]).fontSize);
  const grow = (side, wanted) => ems.forEach((em) => {
    const colour = em.firstChild, mask = em.closest(".mask"), edge = side.toLowerCase();
    const inside = Math.min(wanted, parseFloat(getComputedStyle(colour)[edge]) / size);                 // it only ever grows
    colour.style[edge] = `${inside.toFixed(3)}em`;
    if (-inside * size <= parseFloat(getComputedStyle(mask)[`padding${side}`])) return;
    mask.style[`padding${side}`] = `${(-inside).toFixed(3)}em`;
    if (!em.closest(".strips")) mask.style[`margin${side}`] = `${inside.toFixed(3)}em`;
  });
  if (over > 0.03) grow("Top", foot - high - over - 0.05);
  if (under > 0.05) grow("Bottom", Math.max(high + 0.025 - foot, line - foot - under - 0.05));          // not into the next line
}

/* A headline in the lines that make it largest. A short word such as “in” or “for” only gets a line to itself, or the end of one, when that makes the type clearly larger.
   Where the plan breaks the lines itself, a phrase stressed across a break stays stressed on both. */
function headline(sel, text, room) {
  const box = pick(sel)[0], words = stressed(text.replaceAll("|", " ")), signs = words.some((word) => word.stress && reaches(ink(box, word.text)));
  if (signs) room = { ...room, leading: Math.max(1.04, room.leading ?? 0.96) };
  const { width, height, most, lines = 5, leading = 0.96 } = room;
  const written = (rows) => rows.map((row) => row.map((word) => (word.stress ? `*${word.text}*` : word.text)).join(" ")).join("|");
  if (text.includes("|")) {
    let at = 0;
    text = written(text.split("|").map((row) => words.slice(at, (at += stressed(row).length))));
  } else if (words.length > 1) {
    const ruler = box.appendChild(document.createElement("span"));
    ruler.style.cssText = "position:absolute;visibility:hidden;white-space:pre;font-size:100px";
    const measure = (some) => ((ruler.textContent = some.map((word) => word.text).join(" ")), ruler.offsetWidth);
    const small = ({ text }) => /^\p{L}{1,3}$/u.test(text);
    const awkward = (rows) => (rows.length > 1 ? rows.reduce((worth, row, i) => worth * (row.length === 1 && small(row[0]) ? 0.8 : i + 1 < rows.length && small(row.at(-1)) ? 0.93 : 1), 1) : 1);
    const options = Array.from({ length: Math.min(lines, words.length) }, (_, i) => balance(words, i + 1, measure))
      .map((rows) => ({ rows, worth: Math.min(most, (width / Math.max(...rows.map(measure))) * 100, height / (rows.length * leading)) * awkward(rows) }));
    const best = Math.max(...options.map(({ worth }) => worth));
    text = written(options.find(({ worth }) => worth > best * 0.94).rows);
    ruler.remove();
  }
  setType(sel, text, room);
  if (signs) cover([...box.querySelectorAll(".em")]);
}

/* A price or a tag stands in the middle of its box by its figures, with room for what reaches over and under them: a dollar sign, a comma. In em, so before fit. */
function centre(sel) {
  const box = pick(sel)[0], { high, over, under, line, foot } = ink(box, box.textContent), room = Math.min(0.26, Math.max(0.13, Math.max(over, under) + 0.1));
  box.style.paddingTop = `${Math.max(0, room - (foot - high)).toFixed(3)}em`;
  box.style.paddingBottom = `${Math.max(0, room - (line - foot)).toFixed(3)}em`;
}

/* Type, rows or a price at the largest size that fits its room. Everything inside is measured in em. */
function fit(sel, { width, height, most, least = 26, what = "" }) {
  const box = pick(sel)[0], unbroken = getComputedStyle(box).whiteSpace === "pre";
  const narrow = () => (unbroken ? box.offsetWidth <= width + 1 : pick(`${sel} .mask`).every((mask) => mask.scrollWidth <= mask.clientWidth + 1));  // lines that may break only need room for their longest word
  const fits = (size) => ((box.style.fontSize = `${size}px`), narrow() && box.offsetHeight <= height + 1);
  if (!unbroken) box.style.maxWidth = `${width}px`;
  let low = least, high = most;
  if (!fits(most)) while (high - low > 0.5) { const middle = (low + high) / 2; if (fits(middle)) low = middle; else high = middle; } else low = most;
  box.style.fontSize = `${Math.floor(low)}px`;
  if (!unbroken) pick(`${sel} .mask > span`).forEach(even);
  if (what && low <= least + 1) note(`“${what}” does not fit: make it shorter.`);
  else if (what && low < 36) note(`“${what}” comes out small (${Math.floor(low)} px): make it shorter.`);
}

/* A row that runs over more lines gets lines about as long as each other, the first one rather longer than shorter. */
function even(line) {
  const high = line.offsetHeight, full = line.offsetWidth;
  if (high < parseFloat(getComputedStyle(line).fontSize) * 1.6) return;
  let low = 0, wide = full;
  while (wide - low > 2) {
    const middle = (low + wide) / 2;
    line.style.width = `${middle}px`;
    if (line.offsetHeight <= high && line.scrollWidth <= line.clientWidth + 1) wide = middle; else low = middle;
  }
  line.style.width = `${Math.min(full, wide * 1.15)}px`;
}

/* The beats of an ad are short and cut hard into each other. So what opens a beat, at second 0, is partly there on its very first frame:
   a cut never shows an empty screen. */
const opens = (at) => at <= 0;

/* Lines of type come up from behind their own baseline. */
function come(sel, at, d) {
  tl.fromTo(sel, { yPercent: (i) => (opens(at) && !i ? 60 : 115) }, { yPercent: 0, duration: d, ease: MOTION.ease, stagger: 0.06 }, at);
}
/* A product comes up from below and lands with a little weight. */
function land(sel, at, d) {
  tl.fromTo(sel, { yPercent: 14, scale: 0.86 }, { yPercent: 0, scale: 1, duration: d, ease: "back.out(1.5)" }, at);
  if (!opens(at)) tl.fromTo(sel, { opacity: 0 }, { opacity: 1, duration: d * 0.35, ease: "none" }, at);
}
/* A price drops onto the screen and is there. */
function slam(sel, at, d) {
  tl.fromTo(sel, { scale: opens(at) ? 1.4 : 1.7 }, { scale: 1, duration: d, ease: "expo.out" }, at);
  if (!opens(at)) tl.fromTo(sel, { opacity: 0 }, { opacity: 1, duration: d * 0.25, ease: "none" }, at);
}
/* Something joins in: it is there at once, a little too large, and settles. For the moment a beat of the music falls on. */
function hit(sel, at, d) {
  if (!opens(at)) { gsap.set(sel, { visibility: "hidden" }); tl.set(sel, { visibility: "visible" }, at); }
  tl.fromTo(sel, { scale: 1.1 }, { scale: 1, duration: d, ease: "expo.out", immediateRender: opens(at) }, at);
}
/* Pictures take turns: each stays until the next one's moment. */
function turns(sel, times) {
  pick(sel).forEach((shot, i) => {
    if (i) gsap.set(shot, { visibility: "hidden" });
    if (i) tl.set(shot, { visibility: "visible" }, times[i]);
    if (i + 1 < times.length) tl.set(shot, { visibility: "hidden" }, times[i + 1]);
  });
}
/* A part of the frame opens from one of its sides, with everything in it. The layer is larger than the part, whose bounds are given in the layer's pixels. */
function unveil(sel, [x, y, width, height], side, at, d) {
  const { clientWidth: wide, clientHeight: high } = pick(sel)[0], open = [y, wide - x - width, high - y - height, x];
  const edge = { bottom: 0, left: 1, top: 2, right: 3 }[side], shut = (edge % 2 ? width : height) * (opens(at) ? 0.7 : 1);
  const inset = (sides) => `inset(${sides.map((value) => `${value}px`).join(" ")})`;
  tl.fromTo(sel, { clipPath: inset(open.map((value, i) => value + (i === edge ? shut : 0))) }, { clipPath: inset(open), duration: d, ease: "power4.out" }, at);
}
