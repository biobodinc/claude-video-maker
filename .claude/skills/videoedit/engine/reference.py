"""What a reference video does: how often its picture changes, how fast it talks, its colours, and a sheet of its shots to look at.

The numbers are for pacing. For style, look at the sheet: where type sits, how big it is, what moves in between.
"""
from __future__ import annotations

import html
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import numpy as np

from .core import VIDEO_TYPES, Problem, Video, clock, now, save_json, say, tool
from .doctor import ask_browser
from .media import Media, probe, read_sound, resized, still

WIDE, HIGH = 48, 27                        # frames are compared this small
STEP = 9.0                                 # grey levels a hard cut changes the picture by, at the very least
TIMES = 4.0                                # and how many times more than the frames around it
SPOKEN = 180                               # seconds of speech listened to: enough for a steady figure
CELLS = 24                                 # shots on the sheet
OPENING = 10.0                             # seconds that count as the opening


def study(video: Video, path: Path, listener: Any = None) -> Dict[str, Any]:
    """Measure a reference and draw its sheet into the video's work folder."""
    media = probe(path)
    if not media.width:
        raise Problem(f"{path.name} has no picture.", "Put a video in references/.")
    rate = min(30.0, float(media.fps))
    changes, motion, colours = _watch(path, media, rate)
    marks = [0.0, *(round(change / rate, 3) for change in changes), round(media.duration, 3)]
    shots = [[a, b] for a, b in zip(marks, marks[1:]) if b - a > 0.02]
    lengths = np.array([b - a for a, b in shots])
    result = {
        "file": path.name, "at": now(), "seconds": round(media.duration, 2), "width": media.width, "height": media.height, "shots": shots,
        "pace": {"median": round(float(np.median(lengths)), 2), "usual": [round(float(np.percentile(lengths, share)), 2) for share in (25, 75)],
                 "per_minute": round(len(shots) / media.duration * 60, 1), "opening": sum(a < OPENING for a, _ in shots), "still": round(float(np.mean(motion < 0.35)), 2)},
        "colours": colours, "speech": _speech(path, media, listener), "sheet": "reference.jpg",
    }
    _sheet(video, path, media, result)
    save_json(video.work / "reference.json", result)
    return result


def _frames(path: Path, media: Media, rate: float, block: int = 600) -> Iterator[np.ndarray]:
    small = ",".join([f"fps={rate:.5f}", *resized(path, media, f"{WIDE}:{HIGH}", "rgb", "area")])
    command = [tool("ffmpeg"), "-hide_banner", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:v:0", "-vf", small, "-f", "rawvideo", "-"]
    size, seen = WIDE * HIGH * 3, False
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as feed:
        while True:
            data = feed.stdout.read(size * block)                                 # type: ignore[union-attr]
            if len(data) >= size:
                seen = True
                yield np.frombuffer(data[: len(data) // size * size], np.uint8).reshape(-1, HIGH, WIDE, 3)
            if len(data) < size * block:
                break
    if not seen:
        raise Problem(f"FFmpeg can't read the picture of {path.name}.", "Save it again as an MP4, or use another reference.")


def _watch(path: Path, media: Media, rate: float) -> Tuple[List[int], np.ndarray, List[List[Any]]]:
    """Frames where a new shot starts, how much the picture moves between them, and its main colours."""
    steps, samples, last = [], [], None
    for frames in _frames(path, media, rate):
        grown = frames.astype(np.float32) if last is None else np.concatenate([last, frames]).astype(np.float32)
        steps.append(np.abs(np.diff(grown, axis=0)).mean(axis=(1, 2, 3)))
        samples.append(frames[:: max(1, round(rate))])
        last = frames[-1:]
    if not steps:
        raise Problem(f"{path.name} could not be read.", "Try another copy of the video.")
    step = np.concatenate(steps)
    reach = max(3, round(rate * 0.4))
    around = np.lib.stride_tricks.sliding_window_view(np.pad(step, reach, mode="reflect") if len(step) > reach else np.pad(step, reach), 2 * reach + 1)
    calm = np.median(around, axis=1)
    changes: List[int] = []
    for at in np.flatnonzero((step > STEP) & (step > TIMES * calm + 2)):
        if not changes or at + 1 - changes[-1] > max(2, rate * 0.1):              # a flash of one or two frames is one change, not two
            changes.append(int(at) + 1)
    quiet = np.ones(len(step), bool)
    quiet[[change - 1 for change in changes]] = False
    return changes, step[quiet] if quiet.any() else np.zeros(1), _colours(np.concatenate(samples))


def _colours(frames: np.ndarray, count: int = 6) -> List[List[Any]]:
    """The colours that fill most of the picture, with the share each one has."""
    pixels = frames.reshape(-1, 3).astype(np.float32)
    rng = np.random.default_rng(1)
    pixels = pixels[rng.permutation(len(pixels))[:20000]]
    centres = pixels[:1]
    while len(centres) < count:                                                   # start far apart
        centres = np.concatenate([centres, pixels[np.linalg.norm(pixels[:, None] - centres[None], axis=2).min(axis=1).argmax()][None]])
    for _ in range(12):
        nearest = np.linalg.norm(pixels[:, None] - centres[None], axis=2).argmin(axis=1)
        centres = np.stack([pixels[nearest == index].mean(axis=0) if (nearest == index).any() else centre for index, centre in enumerate(centres)])
    shares = np.bincount(nearest, minlength=count) / len(pixels)
    return [["#{:02x}{:02x}{:02x}".format(*(int(round(value)) for value in centres[index])), round(float(shares[index]), 2)] for index in np.argsort(-shares) if shares[index] >= 0.02]


def _speech(path: Path, media: Media, listener: Any) -> Optional[Dict[str, Any]]:
    if not media.audio or listener is None:
        return None
    from .listen import transcribe
    words = transcribe(read_sound(path)[: SPOKEN * 16000], listener, lambda line: None)["words"]
    if len(words) < 8:
        return None
    talking = sum(word["end"] - word["start"] for word in words) + sum(min(0.6, max(0.0, b["start"] - a["end"])) for a, b in zip(words, words[1:]))
    opening = [word["text"] for word in words if word["start"] < words[0]["start"] + 6]
    return {"per_minute": round(len(words) / talking * 60), "first_word": round(words[0]["start"], 2), "opening": " ".join(opening)}


def _sheet(video: Video, path: Path, media: Media, result: Dict[str, Any]) -> None:
    """One picture per shot with its time and length. The opening is shown in full, the rest evenly."""
    shots = result["shots"]
    first = min(len(shots), CELLS // 2 if len(shots) > CELLS else CELLS)
    rest = range(first, len(shots))
    picked = [*range(first), *(rest[round(i * (len(rest) - 1) / max(1, CELLS - first - 1))] for i in range(CELLS - first) if len(rest) and len(shots) > CELLS)]
    picked = sorted(set(picked))
    folder = Path(tempfile.mkdtemp(prefix="reference-", dir=video.work))
    try:
        def shoot(index: int) -> None:
            start, end = shots[index]
            still(path, min(start + (end - start) * 0.6, max(0.0, media.duration - 0.1)), folder / f"{index}.jpg", (480, 480), media)
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(shoot, picked))
        columns = 4 if media.width >= media.height else 8
        cells = "".join(f'<figure><img src="{index}.jpg"><figcaption><b>{clock(shots[index][0])}</b> {shots[index][1] - shots[index][0]:.1f} s</figcaption></figure>' for index in picked)
        (folder / "sheet.html").write_text(
            f'<!doctype html><meta charset="utf-8"><title>{html.escape(path.name)}</title><style>body{{margin:16px;background:#171715;color:#f4f2ea;font:600 17px/1.3 system-ui,sans-serif;display:grid;gap:12px;grid-template-columns:repeat({columns},1fr)}}'
            "figure{margin:0}img{width:100%;display:block}figcaption{padding:4px 0;color:#b9b6aa}b{color:#fff}</style>" + cells, encoding="utf-8")
        ask_browser(video.project, {"task": "shot", "url": (folder / "sheet.html").as_uri(), "out": str(video.work / "reference.jpg"), "width": 1600, "height": 200, "fullPage": True})
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def find(video: Video, name: str = "") -> Path:
    """The reference to study: the one named now, the one named when the video was started, or the only one there is."""
    project = video.project
    if name:
        return project.find_media(name, project.references, VIDEO_TYPES)
    if video.meta.get("reference"):
        return project.absolute(video.meta["reference"])
    there = [path for path in sorted(project.references.glob("*")) if path.suffix.lower() in VIDEO_TYPES]
    if len(there) == 1:
        return there[0]
    raise Problem("There is no reference video yet." if not there else "There is more than one reference video.",
                  "Put one in references/ and name it: ve.py reference <video> <file>" if not there else "Name one: " + ", ".join(path.name for path in there))


def describe(result: Dict[str, Any], folder: str) -> str:
    pace, speech = result["pace"], result["speech"]
    low, high = pace["usual"]
    lines = [f"{result['file']}: {clock(result['seconds'])}, {result['width']}×{result['height']}, {len(result['shots'])} shots",
             f"  A new picture every {pace['median']:.1f} s (mostly {low:.1f} to {high:.1f} s), {pace['opening']} in the first {OPENING:.0f} s"
             + (", mostly held still" if pace["still"] > 0.6 else ", mostly moving" if pace["still"] < 0.25 else "")]
    if speech:
        lines.append(f"  Speech: {speech['per_minute']} words a minute, starting at {speech['first_word']:.1f} s: “{speech['opening']} …”")
    lines.append("  Colours: " + ", ".join(f"{colour} {share:.0%}" for colour, share in result["colours"]))
    lines.append(f"  Its shots, to look at for style: {folder}/reference.jpg")
    return "\n".join(lines)
