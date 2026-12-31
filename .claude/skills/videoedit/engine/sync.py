"""Is the picture still on the voice? Checked at every cut and every place where two clips meet.

The finished file is compared with the recording itself, never with our own arithmetic:
  picture  the frames either side of a cut are matched against the recording's frames at and around
           where they should be, by undoing the zoom and position the page gave them;
  sound    a stretch of the finished sound is slid along the recording's own sound until it fits.
Graphics on top of the speaker are ignored: a pixel that fits no frame at all is not footage.

An ad has no recording to be in step with. There the finished file is compared with the clips it was joined
from, on both sides of every place where two of them meet, and its sound with the music's own file.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .core import FORMATS, Problem, Video, ffmpeg, run, tool
from .media import LISTEN_RATE, read_sound
from .rough import light_copy

LAGS = range(-2, 3)                        # frames early or late to try
AROUND = 6                                 # frames looked at either side of a seam
SHRINK = 4                                 # compare at a quarter of the size: plenty, and quick
OVERLAY = 26                               # grey levels off at every lag: something is drawn over the speaker here
REACH = 0.08                               # seconds the sound is slid either way
WINDOW = 1.2                               # seconds of sound compared either side
SAME = 0.6                                 # grey levels two decodes of one frame may differ by


def check(video: Video, easel: Any, clips: Sequence[Any], path: Path, level: Dict[str, Any]) -> Dict[str, Any]:
    """Every seam of one finished file. `wrong` counts the ones that are out of step."""
    if video.ad:
        return _check_ad(video, easel, clips, path)
    timeline, fps = easel.timeline, video.fps
    _count(path, timeline.frames, float(fps))
    picture = _Pictures(video, easel, clips, path)
    joins = {start: "cut" for _, _, start in timeline.runs()[1:]}
    places = {place["from"]: place["id"] for place in easel.placed}
    seams = sorted({0, *joins, *places, timeline.frames})
    finished, recording = read_sound(path), read_sound(video.source)
    with ThreadPoolExecutor(4) as pool:
        looks = list(pool.map(picture.judge, seams))
    found = []
    for frame, (lag, stray) in zip(seams, looks):
        late = _sound_offset(finished, recording, timeline, frame)
        kind = "start" if frame == 0 else "end" if frame == timeline.frames else joins.get(frame, "beat")
        notes = []
        if lag:
            notes.append(f"the picture is {abs(lag)} frame{'s' if abs(lag) != 1 else ''} {'late' if lag < 0 else 'early'}")
        if stray:
            notes.append(f"the frame {'before' if stray < 0 else 'after'} it shows the wrong moment")
        if late is not None and abs(late) > 0.5 / float(fps):
            notes.append(f"the sound is {abs(late) * 1000:.0f} ms {'late' if late > 0 else 'early'}")
        found.append({"frame": frame, "at": round(frame / float(fps), 3), "kind": kind, "beat": places.get(frame, ""), "picture": lag, "sound_ms": None if late is None else round(late * 1000, 1), "ok": not notes, "note": "; ".join(notes)})
    return {"seams": found, "wrong": sum(not seam["ok"] for seam in found), "cuts": len(joins), "seen": sum(seam["picture"] is not None for seam in found), "heard": sum(seam["sound_ms"] is not None for seam in found)}


def _check_ad(video: Video, easel: Any, clips: Sequence[Any], path: Path) -> Dict[str, Any]:
    """The frames either side of every beat edge are the ones their clips end and begin with, and the music is where it should be."""
    rate, frames, music = float(video.fps), easel.timeline.frames, easel.board.get("music")
    _count(path, frames, rate)
    size = tuple(FORMATS[clips[0].format][side] // SHRINK for side in ("width", "height"))
    ends = [*(place["from"] for place in easel.placed), frames]
    finished, song = read_sound(path), read_sound(video.project.absolute(music["file"])) if music else None

    def judge(index: int) -> bool:
        """Does the picture change clips exactly here?"""
        here, sides = ends[index], []
        if index:
            count = min(2, here - ends[index - 1])
            sides.append((here - count, count, clips[index - 1], here - ends[index - 1] - count))
        if index < len(clips):
            sides.append((here, min(2, ends[index + 1] - here), clips[index], 0))
        for at, count, clip, inside in sides:
            shown, meant = _frames(path, at, count, rate, size), _frames(video.cache / clip.file, inside, count, rate, size)
            if shown.shape != meant.shape or np.abs(shown - meant).mean(axis=(1, 2)).max() > SAME:
                return False
        return True

    with ThreadPoolExecutor(4) as pool:
        right = list(pool.map(judge, range(len(ends))))
    found = []
    for index, frame in enumerate(ends):
        late, notes = _music_offset(finished, song, music["start"], frame / rate, frames / rate) if music else None, []
        if not right[index]:
            notes.append("the picture does not change on the right frame")
        if late is not None and abs(late) > 0.5 / rate:
            notes.append(f"the music is {abs(late) * 1000:.0f} ms {'late' if late > 0 else 'early'}")
        found.append({"frame": frame, "at": round(frame / rate, 3), "kind": "start" if not index else "end" if frame == frames else "beat", "beat": clips[index].beat if index < len(clips) else "",
                      "picture": 0 if right[index] else None, "sound_ms": None if late is None else round(late * 1000, 1), "ok": not notes, "note": "; ".join(notes)})
    return {"seams": found, "wrong": sum(not seam["ok"] for seam in found), "cuts": 0, "seen": len(found), "heard": sum(seam["sound_ms"] is not None for seam in found), "ad": True}


def sentence(report: Dict[str, Any]) -> str:
    seams = report["seams"]
    if report["wrong"]:
        return f"{report['wrong']} of {len(seams)} places out of step"
    worst = max((abs(seam["sound_ms"]) for seam in seams if seam["sound_ms"] is not None), default=0.0)
    if report.get("ad"):
        return f"In step at all {len(seams)} places: every beat starts and ends on its exact frame" + (f", music within {max(1.0, worst):.0f} ms" if report["heard"] else "")
    hidden = len(seams) - report["seen"]
    return (f"In step at all {len(seams)} places ({report['cuts']} cuts, {len(seams) - report['cuts']} beat edges): picture on the exact frame, sound within {max(1.0, worst):.0f} ms"
            + (f". At {hidden} of them a graphic or B-roll covers the speaker, so only the sound could be compared" if hidden else ""))


def _count(path: Path, frames: int, rate: float) -> None:
    """Exactly the right frames, evenly spaced: no gap and no doubled frame where clips meet."""
    listing = run([tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time", "-of", "csv=p=0", path]).decode().split()
    times = np.sort(np.array([float(value.strip(",")) for value in listing]))
    if len(times) != frames:
        raise Problem(f"{path.name} has {len(times)} frames; the cut has {frames}.", "Run ve.py render again.")
    drift = np.abs(times - times[0] - np.arange(frames) / rate).max() if frames else 0.0
    if drift > 0.002:
        raise Problem(f"{path.name} has a gap of {drift * 1000:.0f} ms where two clips meet.", "Run ve.py render again.")


# ---------------------------------------------------------------- picture

class _Pictures:
    """Finished frames and recording frames, small and grey, fetched only around the seams."""

    def __init__(self, video: Video, easel: Any, clips: Sequence[Any], path: Path) -> None:
        self.path, self.preview, self.rate, self.timeline = path, light_copy(video), float(video.fps), easel.timeline
        look = FORMATS[clips[0].format] if clips else FORMATS["long"]
        self.size = (look["width"] // SHRINK, look["height"] // SHRINK)
        source = easel.meta["source"]
        self.shape = (480, max(2, 2 * round(480 * source["height"] / source["width"] / 2)))
        self.total = easel.meta["frames"]
        spans = {clip.beat: clip.takes for clip in clips}
        self.takes = [(place["from"], place["to"], spans.get(place["id"], ())) for place in easel.placed]

    def judge(self, seam: int) -> Tuple[Optional[int], int]:
        """How many recording frames the picture is off here (None: the speaker cannot be judged), and whether the
        frame just before (-1) or just after (1) the seam belongs to the other side of it."""
        first, last = max(0, seam - AROUND), min(self.timeline.frames, seam + AROUND)
        wanted = {frame: span for frame in range(first, last) for span in [self._span(frame)] if span}
        if len(wanted) < 3:
            return None, 0
        finished = _frames(self.path, first, last - first, self.rate, self.size)
        across = {}                                                               # what these two would show if the cut came a frame late or early
        if 0 < seam < self.timeline.frames and self.timeline.to_source(seam) != self.timeline.to_source(seam - 1) + 1:
            across = {seam - 1: self.timeline.to_source(seam), seam: self.timeline.to_source(seam - 1)}
        near = {frame: [self._inside(self.timeline.to_source(frame) + lag) for lag in LAGS] + ([across[frame]] if frame in across else []) for frame in wanted}
        recorded: Dict[int, np.ndarray] = {}
        for low, high in _stretches(sorted({source for sources in near.values() for source in sources})):
            recorded.update(enumerate(_frames(self.preview, low, high - low + 1, self.rate, self.shape), low))
        errors, share = {}, {}
        for frame, span in wanted.items():
            grid = self._grid(span, (frame - self._beat_start(frame)) / self.rate) if frame - first < len(finished) else None
            if grid is None:
                continue
            rows, columns, u, v = grid
            off = np.abs(np.stack([_sample(recorded[source], u, v) for source in near[frame]]) - finished[frame - first][rows, columns])
            footage = off[:len(LAGS)].min(axis=0) < OVERLAY
            share[frame] = footage.mean()
            if share[frame] > 0.12:                                               # otherwise covered, or restyled by a custom scene
                errors[frame] = off[:, footage].mean(axis=1)
        if len(errors) < 3:
            return None, 0
        middle, total = len(LAGS) // 2, np.sum([error[:len(LAGS)] for error in errors.values()], axis=0)
        lag = 0 if total[middle] <= total.min() * 1.06 + 1e-6 else LAGS[int(total.argmin())]      # 0 also when the right frame fits as well as any other
        usual = float(np.median([error[middle] for error in errors.values()]))
        for frame, side in ((seam - 1, -1), (seam, 1)):
            beside = [share.get(frame + side * step, 0.0) for step in (1, 2)]
            vanished = frame in share and min(beside) > 0.5 and share[frame] < min(beside) / 2
            error = errors.get(frame)
            if vanished or error is not None and (error[middle] > 3 * usual + 3 or len(error) > len(LAGS) and error[-1] < 0.7 * error[middle] - 0.5):
                return lag, side
        return lag, 0

    def _inside(self, source: int) -> int:
        return min(self.total - 1, max(0, source))

    def _beat_start(self, frame: int) -> int:
        return next(start for start, end, _ in self.takes if start <= frame < end)

    def _span(self, frame: int) -> Optional[Dict[str, Any]]:
        """Where the speaker sits in this frame, or None while something else has the screen."""
        for start, end, takes in self.takes:
            if start <= frame < end:
                moment = (frame - start) / self.rate
                return next((take for take in takes if take["from"] - 1e-6 <= moment < take["until"] - 1e-6), None)
        return None

    def _grid(self, span: Dict[str, Any], moment: float) -> Optional[Tuple[np.ndarray, ...]]:
        """Points of the finished frame that show the recording, and which point of the recording each one is."""
        (x, y, width, height), (px, py, w, h), (ox, oy) = span["box"], span["picture"], span["origin"]
        share = (moment - span["start"]) / max(1e-6, span["end"] - span["start"])
        zoom = span["zoom"][0] + (span["zoom"][1] - span["zoom"][0]) * share
        columns = np.arange(max(1, int(x / SHRINK) + 1), min(self.size[0], int((x + width) / SHRINK)) - 1, 2)
        rows = np.arange(max(1, int(y / SHRINK) + 1), min(self.size[1], int((y + height) / SHRINK)) - 1, 2)
        if len(columns) < 8 or len(rows) < 8:
            return None
        rows, columns = (axis.ravel() for axis in np.meshgrid(rows, columns, indexing="ij"))
        u = (((columns + 0.5) * SHRINK - x - ox) / zoom + ox - px) / w
        v = (((rows + 0.5) * SHRINK - y - oy) / zoom + oy - py) / h
        inside = (u > 0.004) & (u < 0.996) & (v > 0.004) & (v < 0.996)
        return rows[inside], columns[inside], u[inside], v[inside]


def _stretches(frames: List[int]) -> List[Tuple[int, int]]:
    """Runs of neighbouring frame numbers, so each is read in one go."""
    runs: List[List[int]] = []
    for frame in frames:
        if runs and frame - runs[-1][1] <= 3:
            runs[-1][1] = frame
        else:
            runs.append([frame, frame])
    return [(low, high) for low, high in runs]


def _frames(path: Path, first: int, count: int, rate: float, size: Tuple[int, int]) -> np.ndarray:
    seek = ["-ss", f"{(first - 0.5) / rate:.6f}"] if first else []
    # Numbered afresh: the half frame left over from the seek would otherwise make FFmpeg show the first one twice.
    look = f"setpts=N/({rate:.6f}*TB),scale={size[0]}:{size[1]}:flags=area,format=gray"
    raw = ffmpeg(*seek, "-i", path, "-frames:v", count, "-vf", look, "-r", f"{rate:.6f}", "-f", "rawvideo", "-", what=f"Looking at {path.name}")
    return np.frombuffer(raw, np.uint8).reshape(-1, size[1], size[0]).astype(np.float32)


def _sample(image: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """The recording's grey level between its pixels."""
    high, wide = image.shape
    x, y = np.clip(u * wide - 0.5, 0, wide - 1.001), np.clip(v * high - 0.5, 0, high - 1.001)
    left, top = x.astype(int), y.astype(int)
    dx, dy = x - left, y - top
    return (image[top, left] * (1 - dx) + image[top, left + 1] * dx) * (1 - dy) + (image[top + 1, left] * (1 - dx) + image[top + 1, left + 1] * dx) * dy


# ---------------------------------------------------------------- sound

def _sound_offset(finished: np.ndarray, recording: np.ndarray, timeline: Any, frame: int) -> Optional[float]:
    """Seconds the finished sound is late against the recording, worst of the two sides of a seam. None when both are silent."""
    rate, found = float(timeline.fps), []
    for first, last, start in timeline.runs():
        end = start + last - first
        for low, high in ((max(start, frame - round(WINDOW * rate)), min(end, frame)), (max(start, frame), min(end, frame + round(WINDOW * rate)))):
            if high - low >= round(0.25 * rate) and (low == frame or high == frame):
                offset = _slide(finished, low / rate, recording, (first + low - start) / rate, (high - low) / rate)
                if offset is not None:
                    found.append(offset)
    return max(found, key=abs) if found else None


def _music_offset(finished: np.ndarray, song: np.ndarray, start: float, at: float, length: float) -> Optional[float]:
    """The same for an ad's music, which plays through from its starting point."""
    found = [_slide(finished, low, song, start + low, high - low) for low, high in ((max(0.0, at - WINDOW), at), (at, min(length, at + WINDOW))) if high - low >= 0.25]
    return max((offset for offset in found if offset is not None), key=abs, default=None)


def _slide(finished: np.ndarray, at: float, recording: np.ndarray, source: float, length: float) -> Optional[float]:
    reach = round(REACH * LISTEN_RATE)
    a, size = round(at * LISTEN_RATE), round(length * LISTEN_RATE)
    piece = finished[a: a + size]
    low = round(source * LISTEN_RATE) - reach
    wide = recording[max(0, low): low + size + 2 * reach]
    if low < 0:
        wide = np.concatenate([np.zeros(-low, np.float32), wide])
    wide = np.pad(wide, (0, max(0, size + 2 * reach - len(wide))))
    if len(piece) < size or np.sqrt(np.mean(piece ** 2)) < 2e-3:
        return None
    spectrum = 1 << int(np.ceil(np.log2(len(wide) + size)))
    fit = np.fft.irfft(np.fft.rfft(wide, spectrum) * np.conj(np.fft.rfft(piece, spectrum)), spectrum)[: 2 * reach + 1]
    energy = np.cumsum(np.concatenate([[0.0], wide.astype(np.float64) ** 2]))
    fit = fit / np.sqrt(np.maximum(energy[size: size + 2 * reach + 1] - energy[: 2 * reach + 1], 1e-9) * max(float((piece.astype(np.float64) ** 2).sum()), 1e-9))
    best = int(fit.argmax())
    return None if fit[best] < 0.6 else (reach - best) / LISTEN_RATE
