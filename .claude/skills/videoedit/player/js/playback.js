/**
 * Plays pieces of the recording back to back.
 *
 * Sound is the clock: every piece is scheduled to the sample, so a join sounds exactly as it will
 * in the finished video. Two stacked videos take turns: while one plays, the other is already
 * rolling up to the next cut, so the picture never stalls either. Without videos it plays sound alone.
 */
const RATE = 24000, HEADER = 44, CHUNK = 10 * RATE;       // the player's sound file: 16-bit mono WAV
const AHEAD = 3, BLOCK = 2;                               // seconds scheduled ahead, and at a time
const FADE = Math.round(0.008 * RATE);
const PREROLL = 0.18;

/** Reads the sound file in chunks, so an hour-long recording opens at once. */
class SoundFile {
  /** `source` is one address, or {parts: [addresses], chunks: how many chunks each part holds} for a hosted copy of a long recording. */
  constructor(source) {
    this.parts = source.parts ?? [source];
    this.each = source.chunks ?? Infinity;
    this.chunks = new Map();
    this.whole = new Map();
  }

  chunk(index) {
    if (!this.chunks.has(index)) this.chunks.set(index, this.fetchChunk(index).catch((error) => (this.chunks.delete(index), Promise.reject(error))));
    return this.chunks.get(index);
  }

  async fetchChunk(index) {
    const part = Math.floor(index / this.each), place = index % this.each, first = HEADER + place * CHUNK * 2;
    if (this.whole.has(part)) return this.cut(part, place);
    if (!this.parts[part]) return new Int16Array(0);
    const reply = await fetch(this.parts[part], { headers: { Range: `bytes=${first}-${first + CHUNK * 2 - 1}` } });
    if (reply.status === 416) return new Int16Array(0);
    if (!reply.ok) throw new Error(`The sound did not load (${reply.status}).`);
    const bytes = await reply.arrayBuffer();
    if (reply.status === 206) return new Int16Array(bytes, 0, bytes.byteLength >> 1);
    this.whole.set(part, new Int16Array(bytes, HEADER, (bytes.byteLength - HEADER) >> 1));       // this server sends whole files only
    return this.cut(part, place);
  }

  cut(part, place) {
    return this.whole.get(part).subarray(place * CHUNK, (place + 1) * CHUNK);
  }

  async samples(start, count) {
    const out = new Float32Array(count);
    for (let done = 0; done < count; ) {
      const place = start + done, index = Math.floor(place / CHUNK), offset = place - index * CHUNK;
      const chunk = await this.chunk(index), take = Math.min(count - done, CHUNK - offset);
      const source = chunk.subarray(offset, offset + take);
      for (let i = 0; i < source.length; i++) out[done + i] = source[i] / 32768;
      done += take;
    }
    return out;
  }
}

/** What is left to play from a moment of the recording on, as pieces. At the very end it starts over. */
export function piecesFrom(clips, rate, time) {
  const all = clips.map((clip) => ({ start: clip.in / rate, end: clip.out / rate }));
  const rest = all.filter((piece) => piece.end > time + 1.5 / rate);
  if (!rest.length) return all;
  if (rest[0].start < time) rest[0] = { ...rest[0], start: Math.floor(time * rate + 1e-3) / rate };
  return rest;
}

/** Clips that only touch play as one, as they do in the finished video. */
function joined(pieces) {
  const found = [];
  for (const { start, end } of pieces.filter((piece) => piece.end - piece.start > 0.001)) {
    const last = found.at(-1);
    if (last && Math.abs(last.end - start) < 1e-4) last.end = end;
    else found.push({ start, end });
  }
  return found;
}

export class Playback extends EventTarget {
  /** `videos` are two stacked <video> elements showing the same preview file, or an empty list. */
  constructor(videos, videoUrl, sound, rate) {
    super();
    Object.assign(this, { videos, rate, front: 0, time: 0, playing: false, run: 0, drift: [] });
    this.sound = new SoundFile(sound);
    for (const video of videos) {
      Object.assign(video, { muted: true, playsInline: true, preload: "auto", src: videoUrl });
      video.addEventListener("seeked", () => this.settle(video));
    }
    videos[0]?.classList.add("on");
  }

  /** Another sound from here on, as when an ad gets other music. */
  replace(sound) {
    this.pause();
    this.sound = new SoundFile(sound);
  }

  /** Show the frame at a moment of the recording. Fast scrubbing skips to the newest request. */
  seek(time) {
    if (this.playing) this.pause();
    this.time = Math.max(0, time);
    this.show(this.videos[this.front], this.time);
    this.dispatchEvent(new Event("time"));
  }

  show(video, time) {
    if (!video) return;
    const middle = (Math.floor(time * this.rate + 1e-3) + 0.5) / this.rate;
    if (video.seeking) video.wanted = middle;
    else if (Math.abs(video.currentTime - middle) > 1e-3) video.currentTime = middle;
  }

  settle(video) {
    if (video.wanted === undefined) return;
    const wanted = video.wanted;
    video.wanted = undefined;
    video.currentTime = wanted;
  }

  /** Play [{start, end}] (recording seconds) back to back. */
  async play(pieces, { ended } = {}) {
    this.pause();
    const run = ++this.run;
    let at = 0;
    this.pieces = joined(pieces).map(({ start, end }) => {
      const first = Math.round(start * RATE), count = Math.round(end * RATE) - first;
      const piece = { start, first, count, at, length: count / RATE };
      at += count / RATE;
      return piece;
    });
    if (!this.pieces.length) return;
    this.context ??= new AudioContext({ sampleRate: RATE });
    if (this.context.state !== "running") await this.context.resume();
    await this.sound.samples(this.pieces[0].first, 1);
    if (run !== this.run) return;
    Object.assign(this, { playing: true, ended, index: 0, cued: -1, next: { piece: 0, offset: 0 }, sources: new Set() });
    this.gain = new GainNode(this.context);
    this.gain.connect(this.context.destination);
    this.startAt = this.context.currentTime + 0.12;
    const video = this.videos[this.front];
    this.show(video, this.pieces[0].start);
    this.dispatchEvent(new Event("state"));
    this.schedule(run);
    this.tick(run);
  }

  pause() {
    this.run++;
    if (!this.playing) return;
    this.playing = false;
    clearTimeout(this.timer);
    cancelAnimationFrame(this.frame);
    const { gain, context } = this;
    gain.gain.setTargetAtTime(0, context.currentTime, 0.006);
    const old = this.sources;
    setTimeout(() => (old.forEach((source) => source.stop()), gain.disconnect()), 60);
    for (const video of this.videos) {
      video.pause();
      video.playbackRate = 1;
    }
    this.show(this.videos[this.front], this.time);
    this.dispatchEvent(new Event("state"));
  }

  /** Seconds of this run that have been heard so far. */
  heard() {
    const stamp = this.context.getOutputTimestamp?.();
    const audible = stamp?.performanceTime
      ? stamp.contextTime + (performance.now() - stamp.performanceTime) / 1000
      : this.context.currentTime - (this.context.outputLatency || 0);
    return Math.min(audible, this.context.currentTime) - this.startAt;
  }

  async schedule(run) {
    while (run === this.run && this.next.piece < this.pieces.length) {
      const piece = this.pieces[this.next.piece], { offset } = this.next;
      const when = this.startAt + piece.at + offset / RATE;
      if (when > this.context.currentTime + AHEAD) break;
      const count = Math.min(piece.count - offset, BLOCK * RATE);
      const samples = await this.sound.samples(piece.first + offset, count);
      if (run !== this.run) return;
      soften(samples, offset, piece.count);
      const buffer = this.context.createBuffer(1, count, RATE);
      buffer.copyToChannel(samples, 0);
      const source = new AudioBufferSourceNode(this.context, { buffer });
      source.connect(this.gain);
      source.onended = () => this.sources.delete(source);
      const late = this.context.currentTime - when;
      if (late > 0.05) this.startAt += late + 0.05;                    // the network was slow: wait for the sound, keep it whole
      source.start(this.startAt + piece.at + offset / RATE);
      this.sources.add(source);
      this.next = offset + count >= piece.count ? { piece: this.next.piece + 1, offset: 0 } : { piece: this.next.piece, offset: offset + count };
    }
    if (run === this.run) this.timer = setTimeout(() => this.schedule(run), 250);
  }

  tick(run) {
    if (run !== this.run) return;
    this.frame = requestAnimationFrame(() => this.tick(run));
    const heard = this.heard();
    if (heard < 0) return;
    let index = this.index;
    while (index < this.pieces.length && heard >= this.pieces[index].at + this.pieces[index].length) index++;
    if (index >= this.pieces.length) return this.finish();
    if (index !== this.index) this.cutTo(index);
    const piece = this.pieces[index];
    this.time = piece.start + heard - piece.at;
    this.follow(this.videos[this.front], this.time);
    this.cue(heard);
    this.dispatchEvent(new Event("time"));
  }

  /** Get the hidden video rolling so it reaches the next cut exactly when the sound does. */
  cue(heard) {
    const next = this.pieces[this.index + 1];
    if (!next || !this.videos.length) return;
    const video = this.videos[1 - this.front], lead = next.at - heard, roll = Math.min(PREROLL, next.start);
    if (this.cued !== this.index + 1) {
      this.cued = this.index + 1;
      video.pause();
      video.playbackRate = 1;
      video.currentTime = next.start - roll;
    } else if (lead <= roll && video.paused && !video.seeking) video.play().catch(() => {});
  }

  cutTo(index) {
    this.index = index;
    if (!this.videos.length) return;
    this.videos[this.front].pause();
    this.videos[this.front].classList.remove("on");
    this.front = 1 - this.front;
    this.videos[this.front].classList.add("on");
  }

  /** Keep the picture on the sound: nudge small drifts, jump over big ones. */
  follow(video, target) {
    if (!video) return;
    if (video.paused) video.play().catch(() => {});
    if (video.seeking) return;
    const drift = video.currentTime - target;
    this.drift.push(drift);
    if (this.drift.length > 600) this.drift.shift();
    if (Math.abs(drift) > 0.3) video.currentTime = target + 0.04;
    const rate = Math.abs(drift) < 0.015 ? 1 : 1 - Math.max(-0.3, Math.min(0.3, drift * 3));
    if (Math.abs(video.playbackRate - rate) > 0.01) video.playbackRate = rate;
  }

  finish() {
    const last = this.pieces.at(-1), { ended } = this;
    this.time = last.start + last.length - 1 / this.rate;
    this.pause();
    this.dispatchEvent(new Event("time"));
    ended?.();
  }
}

/** The same few milliseconds of fade the finished video gets at each join. */
function soften(samples, offset, whole) {
  for (let i = 0; i < samples.length; i++) {
    const edge = Math.min(offset + i, whole - 1 - offset - i);
    if (edge < FADE) samples[i] *= edge / FADE;
    else if (offset + i >= FADE) i = Math.max(i, whole - FADE - offset - 1);
  }
}
