"""The finished video: one HyperFrames clip per beat and format, joined by FFmpeg.

A clip's name in cache/ carries a key made from everything that can change its pixels: its page, the
exact frames of footage it uses, the fonts and the renderer. After a revision only the beats whose key
changed are rendered again; the rest are joined from the cache.

The voice never goes through the clips. It is cut from the original in one pass and laid under the joined
picture, so there is no gap or click where two beats meet.
"""
from __future__ import annotations

import math
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

import numpy as np

from . import board, cutlist, review, scenes, style, sync
from .core import AUDIO_RATE, FORMATS, Problem, Video, alone, clock, digest, ffmpeg, fingerprint, memory_size, now, run, save_json, say, write_atomic
from .doctor import HYPERFRAMES, hyperframes_command
from .joins import FADE
from .media import Media, count_frames, from_saved, loudness_level, moving, normal_range, resized, steady, stream_sound, surroundings, wav_header

RECIPE = 2                                 # raise when conforming or rendering changes in a way the keys cannot see
VOICE = 2                                  # the same for the sound that goes under the clips
QUALITY = "looks"                          # HyperFrames' own name for a visually lossless render
MOST_AT_ONCE = 6                           # clips rendered side by side, however large the machine
PREROLL = 0.5                              # seconds decoded before the first wanted frame
SPARE = 3                                  # older versions of a clip kept per beat, so taking a change back costs nothing
PEAK = 0.84                                # -1.5 dBFS
MOST_GAIN = 20.0                           # dB
MOST_PUSH = 2.0                            # dB more, to make up for what easing off at the peaks takes back
BLOCK = 20 * AUDIO_RATE                    # samples of sound worked on at a time


@dataclass(frozen=True)
class Asset:
    """Footage prepared for one or more pages: the exact frames, at the size they are shown."""
    name: str                              # its file name inside assets/
    key: str
    make: Callable[[Path], None] = field(compare=False)


@dataclass(frozen=True)
class Clip:
    beat: str
    format: str
    frames: int
    page: str
    assets: Tuple[Asset, ...]
    key: str
    takes: Tuple[Dict[str, Any], ...] = field(compare=False, default=())

    @property
    def file(self) -> str:
        return f"{self.beat}-{self.format}-{self.key}.mp4"


# ---------------------------------------------------------------- what has to exist

def plan(video: Video, easel: Optional[board.Easel] = None) -> Tuple[board.Easel, List[Clip]]:
    """Every clip the current cut and storyboard need, whether or not it is in the cache."""
    easel, clips = easel or board.Easel(video), []
    source, media, look = video.source, from_saved(video.meta["source"]), easel.board["style"]
    shared = {name: _known(path) for name, path in style.css(look)[1].items()}
    for place in easel.placed:
        beat, visual = easel.beat(place), easel.visual(place["id"])
        roll, pieces = board.footage_file(video, visual), easel.timeline.pieces(place["from"], place["to"])
        for name in easel.board["formats"]:
            assets, page = {}, scenes.LOOKS[name]
            take, first = easel.take("take.mp4", visual), pieces[0][0]
            size = _shown_size(take, page, scenes.home(take, page))
            assets["take.mp4"] = Asset("take.mp4", digest(RECIPE, _known(source), pieces, size, str(video.fps)),
                                       lambda out, pieces=pieces, size=size: conform_take(video, media, pieces, size, out))
            assets["around.png"] = Asset("around.png", digest(RECIPE, _known(source), first, str(video.fps)),
                                         lambda out, first=first: surroundings(source, (first - 0.5) / float(video.fps), out, media))
            picture = None
            if roll:
                shot = easel.media(roll)
                file = "media.mp4" if moving(roll, shot) else "media.png"
                picture = easel.roll(file, roll, visual)
                assets[file] = _roll_asset(file, roll, shot, _shown_size(picture, page, page.full, 1.08), float(visual.get("start", 0)), beat.frames, video.fps)
            scene = scenes.build(beat, visual, look, name, take, picture)
            used = tuple(asset for file, asset in assets.items() if f"assets/{file}" in scene.html)
            key = digest(RECIPE, HYPERFRAMES, QUALITY, scene.html, [asset.key for asset in used], shared)
            clips.append(Clip(beat.id, name, beat.frames, scene.html, used, key, tuple(scene.takes)))
    return easel, clips


def _roll_asset(name: str, path: Path, shot: Media, size: Tuple[int, int], start: float, frames: int, fps: Fraction) -> Asset:
    if name.endswith(".png"):
        return Asset(name, digest(RECIPE, _known(path), size), lambda out: conform_image(path, shot, size, out))
    return Asset(name, digest(RECIPE, _known(path), size, start, frames, str(fps)), lambda out: conform_roll(path, shot, start, frames, fps, size, out))


def changes(video: Video) -> Dict[str, Any]:
    """What rendering now would do: the beats it would render, and whether the finished videos would differ at all."""
    made = video.read("render")
    try:
        easel, clips = plan(video)
    except Problem:
        return {"beats": [], "differs": False}
    beats = {clip.beat for clip in clips if not (video.cache / clip.file).is_file()}
    return {"beats": [place["id"] for place in easel.placed if place["id"] in beats], "differs": not made or made.get("recipe") != _recipe(easel, clips)}


def _recipe(easel: board.Easel, clips: Sequence[Clip]) -> str:
    """The same recipe gives the same videos: these clips in this order, this loudness, these subtitles."""
    return digest(VOICE, [clip.file for clip in clips], easel.board["style"].get("sound"), subtitles(easel))


_seen: Dict[Tuple[str, int, int], str] = {}


def _known(path: Path) -> str:
    """A file's fingerprint, read once while it stays the same."""
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if key not in _seen:
        _seen[key] = fingerprint(path)
    return _seen[key]


def _shown_size(footage: scenes.Footage, look: scenes.Look, box: scenes.Box, spare: float = 1.2) -> Tuple[int, int]:
    """As large as the page shows it with a little for the zoom, but never larger than it was filmed."""
    _, _, width, _ = scenes.place(footage, box[2], box[3])
    scale = min(1.0, width * (1.0 if look.tall else spare) / footage.width)
    return tuple(max(2, 2 * round(side * scale / 2)) for side in (footage.width, footage.height))  # type: ignore[return-value]


# ---------------------------------------------------------------- footage, frame for frame

def _encode(fps: Fraction, out: Path) -> List[Any]:
    """Light to decode, with a key frame every half second, as HyperFrames wants its footage."""
    return ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-g", max(1, round(float(fps) / 2)), "-bf", "0", "-r", str(fps), "-map_metadata", "-1", out]


def conform_take(video: Video, media: Media, pieces: Sequence[Tuple[int, int]], size: Tuple[int, int], out: Path) -> None:
    """The recording's own frames for one beat, in order, and nothing else."""
    fps, inputs, chains = video.fps, [], []
    picture = ",".join(resized(video.source, media, f"{size[0]}:{size[1]}"))
    for index, (first, last) in enumerate(pieces):
        begin = max(0, first - math.ceil(fps * Fraction(PREROLL)))
        # Seeking a quarter of a frame early puts every wanted frame safely inside its own slot.
        inputs += ["-ss", f"{float((begin - Fraction(1, 4)) / fps):.6f}"] if begin else []
        inputs += ["-t", f"{float((last - begin + 2) / fps):.6f}", "-i", video.source]
        chains.append(f"[{index}:v:0]{steady(fps)},tpad=stop_mode=clone:stop=4,trim=start_frame={first - begin}:end_frame={last - begin},setpts=PTS-STARTPTS,{picture}[p{index}]")
    chains.append("".join(f"[p{index}]" for index in range(len(pieces))) + f"concat=n={len(pieces)}:v=1:a=0[v]")
    ffmpeg("-y", *inputs, "-filter_complex", ";".join(chains), "-map", "[v]", *_encode(fps, out), what="Cutting the recording for a beat")
    _exactly(out, sum(last - first for first, last in pieces))


def conform_roll(path: Path, media: Media, start: float, frames: int, fps: Fraction, size: Tuple[int, int], out: Path) -> None:
    """B-roll at the edit's frame rate. It holds on its last frame when it is too short."""
    seek = ["-ss", f"{start:.6f}"] if start else []
    picture = ",".join(resized(path, media, f"{size[0]}:{size[1]}"))
    ffmpeg("-y", *seek, "-i", path, "-vf", f"{steady(fps)},tpad=stop_mode=clone:stop=-1,trim=end_frame={frames},{picture}", "-map", "0:v:0", *_encode(fps, out), what=f"Preparing {path.name}")
    _exactly(out, frames)


def conform_image(path: Path, media: Media, size: Tuple[int, int], out: Path) -> None:
    ffmpeg("-y", "-i", path, "-vf", ",".join([*normal_range(media), f"scale={size[0]}:{size[1]}:flags=lanczos"]), "-frames:v", "1", out, what=f"Preparing {path.name}")


def _exactly(path: Path, frames: int) -> None:
    found = count_frames(path)
    if found != frames:
        raise Problem(f"{path.name} came out with {found} frames instead of {frames}.", "Run the render again. If it repeats, the footage may be damaged at that point.")


# ---------------------------------------------------------------- rendering

class Progress:
    """How far a render is, for the terminal and for the player."""

    def __init__(self, video: Video, total: int) -> None:
        self.path, self.total, self.done, self.lock = video.work / "progress.json", total, 0, threading.Lock()
        self.tell("Preparing the footage")

    def tell(self, what: str) -> None:
        save_json(self.path, {"what": what, "done": self.done, "total": self.total, "at": time.time()})

    def step(self, line: str) -> None:
        with self.lock:
            self.done += 1
            say(line)
            self.tell("Rendering")

    def close(self) -> None:
        self.path.unlink(missing_ok=True)


def _side_by_side(clips: int) -> Tuple[int, int]:
    """How many clips to render at once, and with how many browsers each. One browser per core is quickest, as long as memory allows."""
    cores, memory = os.cpu_count() or 2, memory_size() / 2 ** 30
    room = max(1, min(cores, MOST_AT_ONCE, int(memory / 2)))
    together = min(room, clips)
    return together, max(1, room // together)


def render_clips(video: Video, easel: board.Easel, clips: Sequence[Clip], progress: Progress) -> None:
    """Render what the cache does not hold yet, several clips side by side."""
    build = video.work / "build"
    shutil.rmtree(build, ignore_errors=True)
    footage = build / "footage"
    footage.mkdir(parents=True)
    video.cache.mkdir(parents=True, exist_ok=True)
    wanted = {f"{asset.key}{Path(asset.name).suffix}": asset for clip in clips for asset in clip.assets}
    with ThreadPoolExecutor(min(3, os.cpu_count() or 2)) as pool:
        list(pool.map(lambda item: item[1].make(footage / item[0]), wanted.items()))
    together, browsers = _side_by_side(len(clips))
    progress.tell("Rendering")

    def render(clip: Clip) -> None:
        began, folder = time.monotonic(), build / f"{clip.beat}-{clip.format}"
        style.put_assets(video.project, folder / "assets", easel.board["style"])
        for asset in clip.assets:
            _link(footage / f"{asset.key}{Path(asset.name).suffix}", folder / "assets" / asset.name)
        (folder / "index.html").write_text(clip.page, encoding="utf-8")
        command, env = hyperframes_command(video.project)
        # HyperFrames would let only one render run at a time, and keep a copy of every page in the home folder.
        # These share the machine by _side_by_side, and whatever they leave behind goes with the build folder.
        run([*command, "render", folder, "-o", folder / "clip.mp4", "--fps", scenes.rate(video.fps), "-q", QUALITY, "--workers", browsers, "--frames-cache-dir", "off", "--quiet"],
            env={**env, "HYPERFRAMES_RENDER_LOCK": "off", "HYPERFRAMES_HISTORY_ROOT": str(build / "history")}, what=f"HyperFrames, rendering {clip.beat} ({FORMATS[clip.format]['label']})", timeout=1800)
        _exactly(folder / "clip.mp4", clip.frames)
        os.replace(folder / "clip.mp4", video.cache / clip.file)
        shutil.rmtree(folder)
        progress.step(f"  {clip.beat} {FORMATS[clip.format]['label']}: {clip.frames / float(video.fps):.1f} s of video in {time.monotonic() - began:.0f} s")

    with ThreadPoolExecutor(together) as pool:
        list(pool.map(render, sorted(clips, key=lambda clip: -clip.frames)))       # the longest first, so the last ones finish together
    shutil.rmtree(build)


def _link(source: Path, target: Path) -> None:
    try:
        os.link(source, target)
    except OSError:                                                               # another disk, or a file system without links
        shutil.copyfile(source, target)


def _tidy(video: Video, clips: Sequence[Clip]) -> None:
    """Keep what is in use and a few earlier versions of each beat; clear the rest."""
    used = {clip.file for clip in clips}
    groups: Dict[str, List[Path]] = {}
    for path in sorted(video.cache.glob("b*.mp4"), key=lambda path: -path.stat().st_mtime):
        if path.name not in used:
            groups.setdefault(path.name.rsplit("-", 1)[0], []).append(path)
    for spare in groups.values():
        for path in spare[SPARE:]:
            path.unlink()


# ---------------------------------------------------------------- the voice

def programme(video: Video, timeline: cutlist.Timeline, out: Path, level: Optional[float]) -> Dict[str, Any]:
    """The whole edit's sound, cut from the original in one pass and brought to an even level."""
    plain = out.with_suffix(".plain.wav")
    total = _write_wav(plain, _cut_sound(video, timeline))
    was = loudness_level(plain) if level is not None else None
    if total != round(timeline.frames * AUDIO_RATE / timeline.fps):
        raise Problem("The cut sound is not as long as the cut picture.", "The recording's sound may be damaged. Try: ve.py doctor")
    if was is None or was == level:
        os.replace(plain, out)
        return {"file": out.name, "was": was, "now": was, "gain": 0.0, "level": level}
    gain, now = _to_level(plain, out, was, min(level, was + MOST_GAIN))
    plain.unlink()
    return {"file": out.name, "was": was, "now": now, "gain": round(gain, 1), "level": level}


def _to_level(plain: Path, out: Path, was: float, level: float) -> Tuple[float, float]:
    """Bring the sound to this level, measured on the result. Returns the gain it took and the level it reached."""
    gain, most = level - was, level - was + MOST_PUSH
    while True:
        _write_wav(out, _levelled(plain, 10 ** (gain / 20)))
        now = loudness_level(out) or level
        more = min(level - now, most - gain)
        if more < 0.25:
            return gain, now
        gain += more


def _cut_sound(video: Video, timeline: cutlist.Timeline) -> Iterator[np.ndarray]:
    """The sound of each stretch that plays, in order, faded for a few milliseconds at both ends. Never more than a block or two in memory."""
    sample = lambda frame: round(frame * AUDIO_RATE / timeline.fps)
    recording = _Reader(stream_sound(video.source))
    for first, last, start in timeline.runs():
        source, length = sample(first), sample(start + last - first) - sample(start)
        ramp = max(1, min(int(FADE * AUDIO_RATE), length // 2) - 1)
        for done in range(0, length, BLOCK):
            place = np.arange(done, min(length, done + BLOCK))
            edge = np.minimum(1.0, np.minimum(place, length - 1 - place) / ramp).astype(np.float32)
            yield recording.read(source + done, len(place)) * edge[:, None]


class _Reader:
    """Reads forward through decoded sound, as if past its end there were silence."""

    def __init__(self, blocks: Iterator[np.ndarray]) -> None:
        self.blocks, self.held, self.base = blocks, np.zeros((0, 2), np.float32), 0

    def read(self, at: int, count: int) -> np.ndarray:
        while self.base + len(self.held) < at + count:
            block = next(self.blocks, None)
            if block is None:
                block = np.zeros((at + count - self.base - len(self.held), 2), np.float32)
            keep = min(max(0, at - self.base), len(self.held))
            self.held, self.base = np.concatenate([self.held[keep:], block]), self.base + keep
        return self.held[at - self.base: at - self.base + count]


def _write_wav(path: Path, blocks: Iterator[np.ndarray]) -> int:
    total = 0
    with path.open("wb") as out:
        out.write(wav_header(0, AUDIO_RATE, 2))
        for block in blocks:
            out.write((np.clip(block, -1.0, 1.0) * 32767).astype("<i2").tobytes())
            total += len(block)
        out.seek(0)
        out.write(wav_header(total, AUDIO_RATE, 2))
    return total


def _levelled(path: Path, gain: float) -> Iterator[np.ndarray]:
    """Turn the sound up or down, easing off for the few peaks that would go over. Nothing is delayed."""
    sound = np.memmap(path, "<i2", "r", offset=44).reshape(-1, 2)
    hop = AUDIO_RATE // 1000
    peaks = np.concatenate([np.abs(sound[at: at + hop * 60000].astype(np.float32)).max(axis=1) for at in range(0, len(sound), hop * 60000)]) / 32768 * gain
    peaks = np.pad(peaks, (0, -len(peaks) % hop)).reshape(-1, hop).max(axis=1)
    need = np.minimum(1.0, PEAK / np.maximum(peaks, 1e-6))
    reach = 6                                                                     # milliseconds looked at either side
    low = np.min(np.lib.stride_tricks.sliding_window_view(np.pad(need, reach, mode="edge"), 2 * reach + 1), axis=1)
    smooth = np.convolve(np.pad(low, reach // 2, mode="edge"), np.ones(reach + 1) / (reach + 1), "valid")
    centres = (np.arange(len(smooth)) + 0.5) * hop
    for at in range(0, len(sound), BLOCK):
        block = sound[at: at + BLOCK].astype(np.float32) / 32768
        yield block * (np.interp(np.arange(at, at + len(block)), centres, smooth) * gain).astype(np.float32)[:, None]


# ---------------------------------------------------------------- joining

def join(video: Video, clips: Sequence[Clip], sound: Path, out: Path) -> None:
    """Put the clips end to end without encoding them again, and lay the voice underneath."""
    listing = video.work / f"{out.stem}.txt"
    listing.write_text("".join("file '{}'\n".format(str((video.cache / clip.file).as_posix()).replace("'", "'\\''")) for clip in clips), encoding="utf-8")
    fresh = out.with_name(f".{out.name}")
    ffmpeg("-y", "-f", "concat", "-safe", "0", "-i", listing, "-i", sound, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", "-f", "mp4", fresh, what="Joining the clips")
    listing.unlink()
    os.replace(fresh, out)


def subtitles(easel: board.Easel) -> str:
    """The whole edit as an .srt file, for the sites that take one."""
    words = easel.timeline.words(easel.words, easel.cuts["spelling"])
    stamp = lambda seconds: "{:02d}:{:02d}:{:02d},{:03d}".format(int(seconds // 3600), int(seconds // 60 % 60), int(seconds % 60), int(round(seconds % 1 * 1000)) % 1000)
    blocks = []
    for group in scenes.caption_groups(words, 8, easel.timeline.seconds):
        lines = [" ".join(word["text"] for word in line) for line in scenes.caption_lines(group["words"], 2 if sum(len(word["text"]) + 1 for word in group["words"]) > 42 else 1)]
        blocks.append(f"{len(blocks) + 1}\n{stamp(group['start'])} --> {stamp(group['end'])}\n" + "\n".join(lines) + "\n")
    return "\n".join(blocks)


# ---------------------------------------------------------------- the whole step

def render(video: Video) -> Dict[str, Any]:
    """Build both videos from the approved cut and storyboard."""
    review.must_be_approved(video, "cut", "board")
    video.check_original()
    with alone(video.work / "render.lock", "Another render of this video is running. Waiting for it."):
        return _render(video)


def _render(video: Video) -> Dict[str, Any]:
    began = time.monotonic()
    easel, clips = plan(video)
    fresh = [clip for clip in clips if not (video.cache / clip.file).is_file()]
    beats = {clip.beat for clip in fresh}
    say(f"{len(fresh)} of {len(clips)} clips to render" + (f" ({', '.join(sorted(beats, key=lambda name: int(name[1:])))})" if fresh and len(fresh) < len(clips) else "") + (f"; {len(clips) - len(fresh)} unchanged" if len(fresh) < len(clips) else ""))
    progress = Progress(video, len(fresh))
    try:
        if fresh:
            render_clips(video, easel, fresh, progress)
        progress.tell("Joining")
        video.out.mkdir(parents=True, exist_ok=True)
        sound = video.work / "programme.wav"
        level = programme(video, easel.timeline, sound, easel.board["style"].get("sound", {}).get("level"))
        files = {}
        for name in easel.board["formats"]:
            out = video.out / f"{video.slug}-{name}.mp4"
            join(video, [clip for clip in clips if clip.format == name], sound, out)
            files[name] = {"file": out.name, "bytes": out.stat().st_size, "width": FORMATS[name]["width"], "height": FORMATS[name]["height"]}
        write_atomic(video.out / f"{video.slug}.srt", subtitles(easel).encode("utf-8"))
        progress.tell("Checking the sync at every cut")
        checks = {name: sync.check(video, easel, [clip for clip in clips if clip.format == name], video.out / files[name]["file"], level) for name in files}
    finally:
        progress.close()
    _tidy(video, clips)
    before, recipe = video.read("render") or {}, _recipe(easel, clips)
    same = before.get("recipe") == recipe                                         # made once more: it keeps its number, their approval and what was new in it
    new = {beat["id"] for beat in before["beats"] if beat["fresh"]} if same else beats
    result = {
        "version": before.get("version", 0) + (not same), "at": now(), "cut_version": easel.cuts["version"], "board_version": easel.board["version"], "frames": easel.timeline.frames,
        "recipe": recipe, "files": files, "subtitles": f"{video.slug}.srt", "sound": level, "took": round(time.monotonic() - began), "rendered": len(beats),
        "beats": [{"id": place["id"], "from": place["from"], "to": place["to"], "line": place["line"], "kind": easel.beats[place["id"]]["visual"]["kind"],
                   "missing": board.missing(video, easel.visual(place["id"])), "fresh": place["id"] in new,
                   "clips": {clip.format: clip.file for clip in clips if clip.beat == place["id"]}} for place in easel.placed],
        "sync": checks, "approved": before["approved"] if same else None,
    }
    video.write("render", result)
    return result


def describe(video: Video, result: Dict[str, Any]) -> str:
    """What was made, for the terminal."""
    lines, seconds = [], result["frames"] / float(video.fps)
    for name, file in result["files"].items():
        report = result["sync"][name]
        lines.append(f"✓ {FORMATS[name]['label']}: videos/{video.slug}/out/{file['file']}  {file['width']}×{file['height']}, {clock(seconds)}, {file['bytes'] / 1e6:.1f} MB")
        lines.append(f"  {'✓' if not report['wrong'] else '✗'} {sync.sentence(report)}")
        lines += [f"    at {clock(seam['at'])}: {seam['note']}" for seam in report["seams"] if not seam["ok"]]
    sound = result["sound"]
    if sound["was"] is not None and abs(sound["gain"]) >= 0.5:
        lines.append(f"  Voice {'raised' if sound['gain'] > 0 else 'lowered'} by {abs(sound['gain']):.1f} dB, to {sound['now']:.0f} LUFS")
    for beat in result["beats"]:
        if beat["missing"]:
            lines.append(f"! {beat['id']} shows you talking for now. Missing: {beat['missing']}")
    lines.append(f"Rendered {result['rendered']} of {len(result['beats'])} beats in {result['took']} s.")
    return "\n".join(lines)
