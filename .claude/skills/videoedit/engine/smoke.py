"""A quick proof that every tool works together, on any clip: words, a trimmed copy, a title, a captured frame.

Nothing here touches a video's own folder. The original clip is only read, and its fingerprint is compared afterwards.
"""
from __future__ import annotations

import shutil
import time
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

import numpy as np

from . import scenes, style
from .core import AUDIO_RATE, FORMATS, VIDEO_TYPES, Problem, Project, clock, ffmpeg, fingerprint, frame_at, load_json, now, run, save_json, say
from .doctor import DEFAULT_MODEL, ask_browser, hyperframes_command, model_folder
from .media import LISTEN_RATE, Media, colour_filters, count_frames, edit_rate, probe, read_sound, steady

FOLDER = "smoke-test"
TITLE = "It *works*"
LENGTH = 5.0                               # seconds kept in the trimmed copy, about


def pick_clip(project: Project, wanted: str = "") -> Path:
    """The clip asked for, or a test clip, or the smallest recording there is."""
    if wanted:
        return project.find_media(wanted, project.raw, VIDEO_TYPES)
    there = sorted((path for path in project.raw.glob("*") if path.suffix.lower() in VIDEO_TYPES), key=lambda path: ("test" not in path.name.lower(), path.stat().st_size))
    if not there:
        raise Problem("There is no clip to test with.", "Put any video with speech in raw/.")
    return there[0]


class Smoke:
    def __init__(self, project: Project, clip: Path) -> None:
        self.project, self.clip, self.folder = project, clip, project.root / FOLDER
        self.results: List[Dict[str, Any]] = []
        self.media: Media = probe(clip)
        self.fps: Fraction = edit_rate(self.media.fps)
        self.words: List[Dict[str, Any]] = []
        self.span: Tuple[int, int] = (0, 0)

    # ------------------------------------------------------------ the steps

    def hear(self) -> str:
        """faster-whisper: words with timings, in order, sitting on sound."""
        from .listen import Listener, transcribe
        folder = model_folder(self.project, DEFAULT_MODEL)
        if not (folder / "model.bin").is_file():
            raise Problem("The speech model is not downloaded.", "Run: ve.py setup")
        sound = read_sound(self.clip)
        words = transcribe(sound, Listener(str(folder), "en", ""), lambda line: None)["words"]
        if len(words) < 3:
            raise Problem(f"Only {len(words)} words were heard in {self.clip.name}.", "Use a clip with clear speech.")
        for left, right in zip(words, words[1:]):
            if not 0 <= left["start"] < left["end"] <= self.media.duration + 0.1 or right["start"] < left["start"]:
                raise Problem(f"The timing of “{left['text']}” makes no sense: {left['start']} to {left['end']} s.")
        inside = np.zeros(len(sound), bool)
        for word in words:
            inside[int(word["start"] * LISTEN_RATE): int(word["end"] * LISTEN_RATE)] = True
        loud = lambda part: 10 * np.log10(float(np.mean(part ** 2)) + 1e-10) if len(part) else -100.0
        on, off = loud(sound[inside]), loud(sound[~inside])
        if on < off + 6:
            raise Problem(f"The word timings do not sit on the speech: {on:.0f} dB inside words, {off:.0f} dB between them.")
        self.words = words
        sample = ", ".join(f"{word['text']} {word['start']:.2f}–{word['end']:.2f}" for word in words[:5])
        return f"{len(words)} words, {on - off:.0f} dB louder inside words than between them. First: {sample}"

    def trim(self) -> str:
        """FFmpeg: a frame-exact copy of a few seconds, picture and sound the same length."""
        if self.words:
            first = next((index for index, word in enumerate(self.words) if index == 0 or self.words[index - 1]["text"][-1:] in ".?!"), 0)
            last = max((index for index in range(first, len(self.words)) if self.words[index]["end"] - self.words[first]["start"] <= LENGTH), default=first)
            start, end = max(0.0, self.words[first]["start"] - 0.15), min(self.media.duration, self.words[last]["end"] + 0.25)
        else:
            start, end = 0.0, min(LENGTH, self.media.duration)
        a, b = frame_at(start, self.fps), max(frame_at(start, self.fps) + round(2 * self.fps), frame_at(end, self.fps))
        b = min(b, int(self.media.duration * self.fps))
        self.span, out = (a, b), self.folder / "trimmed.mp4"
        look = ",".join([steady(self.fps), f"trim=start_frame={a}:end_frame={b}", "setpts=PTS-STARTPTS", "scale=1920:1080:force_original_aspect_ratio=decrease:force_divisible_by=2",
                         *colour_filters(self.media), "format=yuv420p", "setsar=1"])
        sample = lambda frame: round(frame * AUDIO_RATE / self.fps)
        ffmpeg("-y", "-i", self.clip, "-filter_complex", f"[0:v:0]{look}[v];[0:a:0]aresample={AUDIO_RATE}:async=1000:first_pts=0,atrim=start_sample={sample(a)}:end_sample={sample(b)},asetpts=PTS-STARTPTS[a]",
               "-map", "[v]", "-map", "[a]", "-r", str(self.fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-g", max(1, round(float(self.fps) / 2)), "-c:a", "aac", "-b:a", "192k",
               "-map_metadata", "-1", "-movflags", "+faststart", out, what="Trimming a copy")
        frames, made = count_frames(out), probe(out)
        if frames != b - a:
            raise Problem(f"The trimmed copy has {frames} frames instead of {b - a}.")
        heard = len(read_sound(out)) / LISTEN_RATE
        if abs(heard - frames / float(self.fps)) > 0.05:
            raise Problem(f"The trimmed copy has {frames / float(self.fps):.2f} s of picture and {heard:.2f} s of sound.")
        return f"{clock(a / float(self.fps))} to {clock(b / float(self.fps))} of the clip: {frames} frames, {frames / float(self.fps):.2f} s of picture and of sound"

    def title(self) -> str:
        """HyperFrames: a short title over the trimmed copy."""
        look, frames = style.starting_style(), min(self.span[1] - self.span[0], round(3 * self.fps))
        page, copy = self.folder / "title", probe(self.folder / "trimmed.mp4")
        shutil.rmtree(page, ignore_errors=True)
        beat = scenes.Beat("title", frames, self.fps, [{"id": "w1", "text": "test", "start": 0.0, "end": frames / float(self.fps)}], [])
        scene = scenes.build(beat, {"kind": "title", "text": TITLE, "over": "footage", "captions": False}, look, "long", scenes.Footage("take.mp4", copy.width, copy.height, (0.5, 0.42), 0.4))
        style.put_assets(self.project, page / "assets", look)
        shutil.copyfile(self.folder / "trimmed.mp4", page / "assets" / "take.mp4")
        (page / "index.html").write_text(scene.html, encoding="utf-8")
        command, env = hyperframes_command(self.project)
        run([*command, "render", page, "-o", self.folder / "title.mp4", "--fps", scenes.rate(self.fps), "-q", "looks", "--quiet", "--frames-cache-dir", "off"],
            env={**env, "HYPERFRAMES_HISTORY_ROOT": str(page / "history")}, what="HyperFrames", timeout=600)
        shutil.rmtree(page)
        made = probe(self.folder / "title.mp4")
        found = count_frames(self.folder / "title.mp4")
        if found != frames or (made.width, made.height) != (FORMATS["long"]["width"], FORMATS["long"]["height"]):
            raise Problem(f"The title came out as {found} frames at {made.width}×{made.height} instead of {frames} at 1920×1080.")
        return f"{found} frames at {made.width}×{made.height}"

    def frame(self) -> str:
        """Playwright: open the rendered title in a real browser, seek, and capture what it shows."""
        name = "title.mp4" if (self.folder / "title.mp4").is_file() else "trimmed.mp4"
        moment = min(1.6, probe(self.folder / name).duration * 0.6)
        page = self.folder / "frame.html"
        page.write_text(f'<!doctype html><title>Test frame</title><style>body{{margin:0;background:#000}}video{{display:block;width:100vw;height:100vh;object-fit:contain}}</style><video src="{name}" muted preload="auto"></video>', encoding="utf-8")
        try:
            reply = ask_browser(self.project, {"task": "shot", "url": page.as_uri(), "out": str(self.folder / "frame.png"), "width": 1920, "height": 1080, "steps": [
                {"until": "document.querySelector('video').readyState >= 2"}, {"run": f"document.querySelector('video').currentTime = {moment:.4f}"},
                {"until": f"(() => {{ const v = document.querySelector('video'); return !v.seeking && v.readyState >= 2 && Math.abs(v.currentTime - {moment:.4f}) < 0.05 }})()"}, {"pause": 250}],
                "read": "({ width: document.querySelector('video').videoWidth, height: document.querySelector('video').videoHeight, at: document.querySelector('video').currentTime })"})
        finally:
            page.unlink()
        small = "scale=96:54:flags=area:in_color_matrix=bt709,format=rgb24"                # colour, not grey: FFmpeg makes grey from a PNG and from a video with different weights
        read = lambda *source: np.frombuffer(ffmpeg(*source, "-frames:v", 1, "-vf", small, "-f", "rawvideo", "-", what="Reading the frame"), np.uint8).reshape(54, 96, 3).astype(np.float32)
        seen, real = read("-i", self.folder / "frame.png"), read("-ss", f"{moment:.4f}", "-i", self.folder / name)
        off = float(np.abs(seen - real).mean())
        if seen.std(axis=(0, 1)).max() < 2:
            raise Problem("The captured frame is blank.", "The browser could not show the video.")
        if off > 6:
            raise Problem(f"The browser shows a different picture than FFmpeg finds at {moment:.1f} s (off by {off:.0f} of 255).")
        return f"captured at {reply['value']['at']:.2f} s in Chromium, the same picture FFmpeg finds there (off by {off:.1f} of 255)"

    # ------------------------------------------------------------ running them

    def run(self) -> Dict[str, Any]:
        before = fingerprint(self.clip)
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.mkdir()
        steps: List[Tuple[str, Callable[[], str]]] = [("Word timings (faster-whisper)", self.hear), ("Trimmed copy (FFmpeg)", self.trim),
                                                      ("Short title (HyperFrames)", self.title), ("Captured frame (Playwright)", self.frame)]
        for label, step in steps:
            began, problem = time.monotonic(), ""
            try:
                detail = step()
            except Problem as trouble:
                detail, problem = "", f"{trouble} {trouble.fix}".strip()
            self.results.append({"step": label, "ok": not problem, "detail": detail or problem, "seconds": round(time.monotonic() - began, 1)})
            say(f"{'✗' if problem else '✓'} {label}: {detail or problem}")
        same = fingerprint(self.clip) == before
        self.results.append({"step": "Original clip untouched", "ok": same, "detail": self.clip.name, "seconds": 0})
        say(f"{'✓' if same else '✗'} {self.clip.name} is {'exactly as it was' if same else 'CHANGED'}")
        setup = load_json(self.project.tools / "setup.json", {}) or {}
        report = {"at": now(), "clip": self.project.relative(self.clip), "steps": self.results, "setup_trouble": setup.get("trouble", [])}
        save_json(self.folder / "report.json", report)
        return report
