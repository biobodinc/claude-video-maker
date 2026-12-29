"""Checking every join: does it clip a word, leave a scrap behind, crowd the line, or change the room?

Two independent checks. The first measures the sound at each cut. The second plays the edited
sound back to the speech model and compares what it hears with what should be there, which
catches a clipped consonant that a level meter cannot see.
"""
from __future__ import annotations

from fractions import Fraction
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .core import now
from .cutlist import Timeline
from .listen import HOP, Listener, Room
from .media import LISTEN_RATE
from .takes import pairs, plain

FADE = 0.008            # a few milliseconds either side of a join, so the wave never jumps
CROWDED, LONG = 0.07, 1.0
ROOM_JUMP = 7.0         # dB
WINDOW = 1.9            # seconds of the edit to listen to either side of a join


def edited_sound(sound: np.ndarray, rate: int, timeline: Timeline) -> np.ndarray:
    """The sound of the edit: every clip end to end, each exactly as long as its picture."""
    fps, channels = timeline.fps, sound.shape[1:]
    out = np.zeros((round(timeline.frames * rate / fps), *channels), np.float32)
    for clip, start in zip(timeline.clips, timeline.starts):
        place, stop = round(start * rate / fps), round((start + clip["out"] - clip["in"]) * rate / fps)
        source = round(clip["in"] * rate / fps)
        piece = np.array(sound[source: source + stop - place], np.float32)
        soften(piece, rate)
        out[place: place + len(piece)] = piece
    return out


def soften(piece: np.ndarray, rate: int) -> None:
    """Fade both ends by a few milliseconds, in place."""
    size = min(int(FADE * rate), len(piece) // 2)
    if size:
        ramp = np.linspace(0, 1, size, dtype=np.float32).reshape(-1, *([1] * (piece.ndim - 1)))
        piece[:size] *= ramp
        piece[-size:] *= ramp[::-1]


def measure(level: np.ndarray, room: Room, timeline: Timeline, words: Sequence[Dict[str, Any]] = ()) -> List[Dict[str, Any]]:
    """Instant check from loudness and word timings."""
    rate, found = float(timeline.fps), []
    loud = level > room.on

    def at(seconds: float) -> int:
        return min(len(level), max(0, int(round(seconds / HOP))))

    for index in range(len(timeline.clips) - 1):
        left, right = timeline.clips[index], timeline.clips[index + 1]
        if left["out"] == right["in"]:
            continue                                      # a split with nothing taken out plays straight through
        out_point, in_point = at(left["out"] / rate), at(right["in"] / rate)
        notes = []
        for point, moment, side in ((out_point, left["out"] / rate, "off the end of"), (in_point, right["in"] / rate, "off the start of")):
            halved = next((w for w in words if w["start"] + 0.04 < moment < w["end"] - 0.04), None)
            if halved:
                notes.append(f"cuts {side} “{halved['text']}”")
            elif loud[max(0, point - 2): point + 2].all():
                notes.append(f"cuts {side} a sound")
        before = np.flatnonzero(loud[at(left["in"] / rate): out_point])
        after = np.flatnonzero(loud[in_point: at(right["out"] / rate)])
        quiet_out = (out_point - at(left["in"] / rate) - 1 - before[-1]) * HOP if len(before) else 9.0
        quiet_in = after[0] * HOP if len(after) else 9.0
        gap = float(quiet_out + quiet_in)
        if gap < CROWDED:
            notes.append(f"only {gap * 1000:.0f} ms between the words")
        elif gap > LONG:
            notes.append(f"{gap:.1f} s of silence is left across the join")
        tone = [_tone(level, loud, out_point - 45, out_point), _tone(level, loud, in_point, in_point + 45)]
        if None not in tone and abs(tone[0] - tone[1]) > ROOM_JUMP:
            notes.append(f"the background noise changes by {abs(tone[0] - tone[1]):.0f} dB")
        found.append({"id": f"j{len(found) + 1}", "left": left["id"], "right": right["id"], "out": left["out"], "in": right["in"],
                      "at": round(timeline.starts[index + 1] / rate, 3), "gap": round(min(gap, 9.0), 2), "ok": not notes, "notes": notes, "heard": None})
    return found


def carry_over(found: List[Dict[str, Any]], earlier: Sequence[Dict[str, Any]]) -> None:
    """A join that has not moved since it was last listened to keeps that verdict."""
    known = {(join["out"], join["in"]): join["heard"] for join in earlier if join.get("heard") is not None}
    for join in found:
        misses = known.get((join["out"], join["in"]))
        if misses is not None:
            join.update(heard=misses, notes=join["notes"] + misses, ok=join["ok"] and not misses)


def _tone(level: np.ndarray, loud: np.ndarray, start: int, end: int) -> Optional[float]:
    piece, quiet = level[max(0, start): end], ~loud[max(0, start): end]
    usable = piece[quiet & (piece > -100)] if len(piece) else piece
    return float(np.median(usable)) if len(usable) >= 5 else None


def listen_again(joins: List[Dict[str, Any]], sound: np.ndarray, room: Room, timeline: Timeline, words: Sequence[Dict[str, Any]], listener: Listener) -> None:
    """Hear the edit around each join and compare it with the words that should be there. `heard` becomes the list of misses."""
    edit, expected = edited_sound(sound, LISTEN_RATE, timeline), timeline.words(words)
    spans = {join["id"]: _span(join["at"], expected, timeline.seconds) for join in joins}
    todo = sorted({span for span in spans.values() if span})
    heard = listener.shuffled(edit, todo, room.floor)

    def misses(join: Dict[str, Any], source: Dict) -> List[str]:
        span = spans[join["id"]]
        return _differences([w for w in expected if span[0] - 0.01 <= w["start"] and w["end"] <= span[1] + 0.01], source[span], join["at"])

    doubtful = [join for join in joins if spans[join["id"]] and misses(join, heard)]
    second = listener.alone(edit, sorted({spans[join["id"]] for join in doubtful}), room.floor)
    for join in joins:
        found = misses(join, second) if join in doubtful else []          # only believe a miss that both hearings agree on
        join.update(heard=found, notes=join["notes"] + found, ok=join["ok"] and not found)


def _span(at: float, expected: Sequence[Dict[str, Any]], length: float) -> Optional[Tuple[float, float]]:
    """A stretch around a join that starts and ends between words."""
    near = [w for w in expected if w["end"] > at - WINDOW and w["start"] < at + WINDOW]
    return (round(max(0.0, near[0]["start"]), 3), round(min(length, near[-1]["end"]), 3)) if near else None


def _differences(should: Sequence[Dict[str, Any]], heard: Sequence[Any], at: float) -> List[str]:
    wanted, got = [plain(w["text"]) for w in should], [plain(w.text) for w in heard]
    matched = pairs(wanted, got)
    found_wanted, found_got = {i for i, _ in matched}, {j for _, j in matched}
    beside = {i for i, w in enumerate(should) if w["end"] <= at + 0.02}
    left, right = max(beside, default=-1), min(set(range(len(should))) - beside, default=-1)
    notes = []
    for index, side in ((left, "before"), (right, "after")):
        if index >= 0 and index not in found_wanted:
            notes.append(f"“{should[index]['text']}” {side} the join did not come through clearly")
    if left >= 0 and right >= 0 and left in found_wanted and right in found_wanted:
        low, high = dict(matched)[left], dict(matched)[right]
        extra = [heard[j].text for j in range(low + 1, high) if j not in found_got]
        if extra:
            notes.append(f"something extra is heard at the join: “{' '.join(extra)}”")
    return notes


def report(joins: List[Dict[str, Any]], version: int) -> Dict[str, Any]:
    return {"cut_version": version, "at": now(), "joins": joins, "clean": sum(join["ok"] for join in joins),
            "to_check": sum(not join["ok"] for join in joins), "unheard": sum(join["heard"] is None for join in joins)}
