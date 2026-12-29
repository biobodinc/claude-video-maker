/**
 * Clip arithmetic. A cut is a list of {id, in, out} in whole frames of the recording, in order.
 * engine/cutlist.py does the same sums for the command line; tests/test_parity.py keeps the two in step.
 */

export const MIN_CLIP = 2;          // frames

/** Keep a clip's ID while any of it survives, so notes and selections stay attached. */
function renumber(before, spans) {
  const free = new Map(before.map((clip) => [clip.id, clip]));
  let highest = Math.max(0, ...before.map((clip) => Number(clip.id.slice(1)) || 0));
  return spans.map(([start, end]) => {
    const match = [...free.values()].find((clip) => clip.in < end && clip.out > start);
    if (!match) return { id: `c${++highest}`, in: start, out: end };
    free.delete(match.id);
    return { ...match, in: start, out: end };
  });
}

/** Cut a span of frames out. */
export function without(clips, start, end) {
  const spans = clips.flatMap((clip) => [
    [clip.in, Math.min(clip.out, start)],
    [Math.max(clip.in, end), clip.out],
  ]);
  return renumber(clips, spans.filter(([a, b]) => b > a));
}

/** Put a span of frames back, joining it to the clips it reaches. Splits made elsewhere stay. */
export function including(clips, start, end, bridge = 0) {
  const spans = [];
  let joined = [start, end];
  for (const clip of clips) {
    if (clip.out + bridge >= joined[0] && clip.in - bridge <= joined[1]) {
      joined = [Math.min(joined[0], clip.in), Math.max(joined[1], clip.out)];
    } else spans.push([clip.in, clip.out]);
  }
  return renumber(clips, [...spans, joined].sort((a, b) => a[0] - b[0]));
}

/** Split the clip playing at a frame in two. Null when there is nothing to split there. */
export function split(clips, frame) {
  const clip = clipAt(clips, frame);
  if (!clip || frame - clip.in < MIN_CLIP || clip.out - frame < MIN_CLIP) return null;
  return renumber(clips, clips.flatMap((c) => (c === clip ? [[c.in, frame], [frame, c.out]] : [[c.in, c.out]])));
}

/** Drag one edge of a clip. It stops at its neighbours and never closes the clip. */
export function moveEdge(clips, id, side, frame, frames) {
  const index = clips.findIndex((clip) => clip.id === id);
  if (index < 0) return clips;
  const clip = clips[index];
  const [low, high] = side === "in"
    ? [clips[index - 1]?.out ?? 0, clip.out - MIN_CLIP]
    : [clip.in + MIN_CLIP, clips[index + 1]?.in ?? frames];
  const place = Math.max(low, Math.min(high, Math.round(frame)));
  return clips.map((c) => (c === clip ? { ...c, [side]: place } : c));
}

export const clipAt = (clips, frame) => clips.find((clip) => clip.in <= frame && frame < clip.out);

/** 'the' as the first word of a sentence. Names like iPhone stay as they are. */
function capital(text) {
  const found = /^(["'“‘(\[]*)(\p{L})(.*)$/su.exec(text);
  return found && found[3] === found[3].toLowerCase() ? found[1] + found[2].toUpperCase() + found[3] : text;
}

/** Converts between recording frames and frames of the finished edit. */
export class Timeline {
  constructor(clips, fps) {
    this.clips = clips;
    this.fps = fps;
    this.starts = [];
    this.frames = clips.reduce((total, clip) => (this.starts.push(total), total + clip.out - clip.in), 0);
  }

  get seconds() {
    return this.frames / this.fps;
  }

  /** Edit frame for a recording frame, or null when that frame was cut. */
  toEdit(frame) {
    const index = this.clips.findIndex((clip) => clip.in <= frame && frame < clip.out);
    return index < 0 ? null : this.starts[index] + frame - this.clips[index].in;
  }

  toSource(frame) {
    for (let i = this.clips.length - 1; i >= 0; i--) {
      if (frame >= this.starts[i]) return Math.min(this.clips[i].in + frame - this.starts[i], this.clips[i].out);
    }
    return this.clips[0]?.in ?? 0;
  }

  /**
   * Words that play, with their times in the edit and corrected spelling. A word plays when its middle does.
   * A sentence starts with a capital, also when a cut or a pause made it start there.
   */
  words(words, spelling = {}) {
    const found = [];
    for (const word of words) {
      const index = this.clips.findIndex((clip) => plays(clip, word, this.fps));
      if (index < 0) continue;
      const clip = this.clips[index];
      const offset = (this.starts[index] - clip.in) / this.fps, before = found.at(-1);
      const opens = !before || (endsSentence(before.text) && word.start - before.source[1] >= 0.3);
      found.push({
        ...word,
        text: spelling[word.id] ?? (opens ? capital(word.text) : word.text),
        start: Math.max(word.start, clip.in / this.fps) + offset,
        end: Math.min(word.end, clip.out / this.fps) + offset,
        clip: clip.id,
        source: [word.start, word.end],
      });
    }
    return found;
  }
}

const middle = (word, fps) => ((word.start + word.end) / 2) * fps;
const plays = (clip, word, fps) => clip.in <= middle(word, fps) && middle(word, fps) < clip.out;
export const wordPlays = (clips, word, fps) => clips.some((clip) => plays(clip, word, fps));

const endsSentence = (text) => /[.!?。！？]['"”’)]*$/.test(text) && !/(\.\.\.|…)['"”’)]*$/.test(text);
const letters = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}_]/gu, "");
const LEAST_GAP = 0.03;

/** Where to put cut points so a join sounds like a person breathing, not like an edit. */
export class Breath {
  /** `sounds` are [start, end] seconds of noises that are not words. `level(a, b)` finds the quietest moment between two times. */
  constructor(words, sounds, length, quietest) {
    Object.assign(this, { words, sounds: [...sounds].sort((a, b) => a[0] - b[0]), length, quietest, beat: 0.4 });
  }

  /** How long this speaker usually rests between sentences. */
  learn(playing) {
    const rests = [];
    this.words.forEach((word, i) => {
      const next = this.words[i + 1];
      if (next && playing(word) && playing(next) && endsSentence(word.text)) rests.push(next.start - word.end);
    });
    const usual = rests.filter((rest) => rest >= 0.12 && rest <= 1).sort((a, b) => a - b);
    this.beat = usual.length ? Math.min(0.5, Math.max(0.3, usual[Math.floor(usual.length / 2)])) : 0.4;
    return this;
  }

  /** Out point after word a and in point before word b, touching no sound between them. */
  across(a, b) {
    const newLine = endsSentence(a.text) || (/^\p{Lu}/u.test(b.text) && letters(b.text) !== "i");
    const breath = newLine ? this.beat : /[,;:]$/.test(a.text) ? 0.24 : 0.13;
    const after = this.soundAfter(a.end), before = this.soundBefore(b.start);
    let outPoint = Math.min(a.end + breath * 0.62, after - LEAST_GAP);
    let inPoint = Math.max(b.start - breath * 0.38, before + LEAST_GAP);
    if (outPoint < a.end) outPoint = this.quietest(a.end - 0.03, after + 0.02);
    if (inPoint > b.start) inPoint = this.quietest(before - 0.02, b.start + 0.03);
    return [outPoint, Math.max(inPoint, outPoint)];
  }

  /** A clean span holding words first..last, ending in the silence either side. */
  around(first, last) {
    const a = this.words[first], b = this.words[last];
    return [
      Math.max(a.start - 0.12, (this.soundBefore(a.start) + a.start) / 2, 0),
      Math.min(b.end + 0.2, (this.soundAfter(b.end) + b.end) / 2, this.length),
    ];
  }

  soundAfter(moment) {
    const word = this.words.find((w) => w.start >= moment - 0.005 && w.end > moment + 0.01);
    const sound = this.sounds.find(([start]) => start >= moment);
    return Math.min(word?.start ?? this.length + 1, sound?.[0] ?? this.length + 1);
  }

  soundBefore(moment) {
    const word = this.words.findLast((w) => w.end <= moment + 0.005 && w.start < moment - 0.01);
    const sound = this.sounds.findLast(([, end]) => end <= moment);
    return Math.max(word?.end ?? -1, sound?.[1] ?? -1);
  }
}

/** Take words first..last out, leaving a natural breath where they were. */
export function cutWords(clips, breath, first, last, fps, frames) {
  const { words } = breath;
  const at = (seconds) => Math.min(frames, Math.max(0, Math.round(seconds * fps)));
  const playing = (i) => wordPlays(clips, words[i], fps);
  let before = first - 1, after = last + 1;
  while (before >= 0 && !playing(before)) before--;
  while (after < words.length && !playing(after)) after++;
  if (before >= 0 && after < words.length) {
    const [outPoint, inPoint] = breath.across(words[before], words[after]);
    return without(clips, at(outPoint), at(inPoint));
  }
  const start = before < 0 ? 0 : at(Math.min(words[before].end + 0.7, breath.soundAfter(words[before].end) - LEAST_GAP));
  const end = after >= words.length ? frames : at(Math.max(words[after].start - 0.25, breath.soundBefore(words[after].start) + LEAST_GAP));
  return without(clips, start, end);
}

/** Put words first..last back, closing a gap to a neighbour when only a short silence is left between them. */
export function restoreWords(clips, breath, first, last, fps, frames) {
  const at = (seconds) => Math.min(frames, Math.max(0, Math.round(seconds * fps)));
  const [start, end] = breath.around(first, last);
  return including(clips, at(start), at(end), Math.round(0.2 * fps));
}

/** The cut after a person answered a flag with "cut", "restore" or "leave". A flag about words cuts like words do: with a breath left, and no scraps. */
export function answer(clips, breath, flag, state, fps, frames) {
  if (state === "leave") return clips;
  if (!flag.words) return (state === "cut" ? without : including)(clips, flag.in, flag.out);
  const [first, last] = flag.words.map((id) => breath.words.findIndex((word) => word.id === id));
  return (state === "cut" ? cutWords : restoreWords)(clips, breath, first, last, fps, frames);
}
