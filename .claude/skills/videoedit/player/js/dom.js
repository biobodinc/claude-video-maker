/** Small DOM helpers. Text always goes in as text, never as markup. */

/** el("button.main#go", { onclick, title }, "Play", icon("play")) */
export function el(spec, props = {}, ...children) {
  const [, tag, id, classes] = spec.match(/^(\w+)(?:#([\w-]+))?((?:\.[\w-]+)*)$/);
  const node = document.createElement(tag);
  if (id) node.id = id;
  if (classes) node.className = classes.slice(1).replaceAll(".", " ");
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === false || value === null) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "style") node.style.cssText = value;
    else if (name in node && typeof value !== "string") node[name] = value;
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

const SHAPES = {
  play: "M5 3.5v13l11-6.5z",
  pause: "M5 4h4v12H5zM11 4h4v12h-4z",
  back: "M4 4h2.4v12H4zM16 4v12L7.6 10z",
  next: "M13.6 4H16v12h-2.4zM4 4l8.4 6L4 16z",
  undo: "M8 3 3 7.6 8 12V9.2h3.4a2.9 2.9 0 0 1 0 5.8H7v2h4.4a4.9 4.9 0 0 0 0-9.8H8z",
  redo: "M12 3l5 4.6L12 12V9.2H8.600a2.900 2.900 0 0 0 0 5.800H13v2H8.600a4.900 4.900 0 0 1 0-9.800H12z",
  tick: "M8 14.600 3.600 10.200 5 8.800l3 3L15 4.800l1.400 1.400z",
};

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", SHAPES[name]);
  svg.append(path);
  return svg;
}

/** 12.34 -> "0:12.3" */
export function clock(seconds) {
  const tenths = Math.round(Math.max(0, seconds) * 10);
  const minutes = Math.floor(tenths / 600), rest = tenths % 600;
  return `${minutes}:${String(Math.floor(rest / 10)).padStart(2, "0")}.${rest % 10}`;
}

/** A length to read: 27.0 s, or 5:36.9 from a minute on. */
export const length = (seconds, whole = seconds) => (whole < 60 ? `${seconds.toFixed(1)} s` : clock(seconds));

let toastTimer = 0;
export function toast(message) {
  const box = document.getElementById("toast");
  box.textContent = message;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.hidden = true), 5000);
}

export const plural = (count, one, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;
