"""The sound of a whole video, made in one pass and laid under the joined picture.

For a recording it is the voice, cut from the original. For an ad it is the music, or silence when there is none.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple

import numpy as np

from . import cutlist
from .core import AUDIO_RATE, Problem, Video
from .joins import FADE
from .media import loudness_level, probe, stream_sound, wav_header

PEAK = 0.84                                # -1.5 dBFS
MOST_GAIN = 20.0                           # dB
MOST_PUSH = 2.0                            # dB more, to make up for what easing off at the peaks takes back
BLOCK = 20 * AUDIO_RATE                    # samples of sound worked on at a time
EASE_IN, EASE_OUT = 0.05, 1.2              # seconds music takes to come in, when it doesn't start at its own beginning, and to go, when nobody says how many


def programme(video: Video, timeline: cutlist.Timeline, out: Path, level: Optional[float], music: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The whole edit's sound in one pass, brought to an even level."""
    plain, length = out.with_suffix(".plain.wav"), round(timeline.frames * AUDIO_RATE / timeline.fps)
    total = _write_wav(plain, _under(video, length, music) if video.ad else _cut_sound(video, timeline))
    was = loudness_level(plain) if level is not None else None
    if total != length:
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


def _under(video: Video, length: int, music: Optional[Dict[str, Any]]) -> Iterator[np.ndarray]:
    """An ad's sound: the music from where it should start, gone by the last frame or by its own end. Silence without any."""
    first = round(music["start"] * AUDIO_RATE) if music else 0
    ends = max(1, min(length, music_left(video, music, first))) if music else length
    goes = max(1, min((music or {}).get("fade", EASE_OUT) * AUDIO_RATE, ends / 2))
    song, comes = _Reader(stream_sound(video.project.absolute(music["file"])) if music else iter(())), EASE_IN * AUDIO_RATE if first else 1
    for done in range(0, length, BLOCK):
        place = np.arange(done, min(length, done + BLOCK))
        near = np.clip(np.minimum((place + 1) / comes, (ends - place) / goes), 0.0, 1.0)
        yield song.read(first + done, len(place)) * ((1 - np.cos(np.pi * near)) / 2).astype(np.float32)[:, None]


def music_left(video: Video, music: Dict[str, Any], first: int) -> int:
    """How many samples of the music there are from its starting point on."""
    path = video.project.absolute(music["file"])
    if not path.is_file():
        raise Problem(f"The music “{path.name}” is not there any more.", f"Put it back as {music['file']}, or choose another with \"music\" in a change to the storyboard.")
    return round(probe(path).duration * AUDIO_RATE) - first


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
