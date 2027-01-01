/** Where each beat plays, in the current cut or in an ad. engine/board.py and engine/ads.py do the same sums; tests/test_parity.py keeps them in step. */

const LEAD = 0.12;                              // seconds a beat starts before its opening word

/** What each kind of visual is called on screen. */
export const KINDS = {
  talk: "You, talking", title: "Title", words: "Words on screen", list: "List", stat: "Number", compare: "Comparison",
  lower: "Name tag", broll: "B-roll", split: "Split screen", custom: "Custom graphic",
  photo: "Photo", product: "Product", photos: "Several photos", price: "Price", end: "Closing card",
};

/** What a beat is called: by the name its own page was given, otherwise by its kind. */
export const nameOf = ({ kind, called }) => called || KINDS[kind];

/** An ad's beats play in their own order, each for its own number of frames. */
export function laidOut(beats) {
  let at = 0;
  return beats.map(({ id, frames, line }) => ({ id, from: at, to: (at += frames), words: [], line }));
}

/** Beats that play, in order, as whole edit frames [from, to). A beat whose words are all trimmed is left out. */
export function resolve(beats, words, timeline, spelling) {
  const playing = timeline.words(words, spelling), place = new Map(words.map((word, i) => [word.id, i]));
  const clips = new Map(timeline.clips.map((clip, i) => [clip.id, { clip, start: timeline.starts[i] }]));
  const ordered = [...beats].sort((a, b) => place.get(a.anchor.word) - place.get(b.anchor.word));
  const placed = [];
  ordered.forEach((beat, index) => {
    const first = index ? place.get(beat.anchor.word) : 0;
    const last = index + 1 < ordered.length ? place.get(ordered[index + 1].anchor.word) : words.length;
    const at = playing.findIndex((word) => first <= place.get(word.id) && place.get(word.id) < last);
    if (at < 0) return;
    const mine = playing.slice(at).filter((word) => place.get(word.id) < last);
    const opening = playing[at], before = playing[at - 1], { clip, start } = clips.get(opening.clip);
    let from = before ? start : 0;
    if (before && before.clip === opening.clip) from += Math.floor(Math.max(before.source[1], opening.source[0] - LEAD) * timeline.fps + 0.5) - clip.in;
    if (placed.length) {
      from = Math.max(from, placed.at(-1).from + 1);
      placed.at(-1).to = from;
    }
    placed.push({ id: beat.id, from, to: timeline.frames, words: mine.map((word) => word.id), line: mine.map((word) => word.text).join(" ") });
  });
  return placed;
}
