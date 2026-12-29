"""The cut list: which frames of the recording play, in order, and why the rest does not.

Clips are whole frames, [in, out), so picture and sound always agree on where a cut is.
The list is the only thing that defines the edit; reasons and flags just explain it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .core import Problem, frame_time, now
from .listen import HOP
from .takes import Decision, Verdict, capital, decide, ends_sentence, plain, quote

Words = Sequence[Dict[str, Any]]
Clip = Dict[str, Any]


@dataclass
class Pacing:
    """How silence is treated, in seconds. Saved per video, so a slow talker can have a slower cut."""
    keep_up_to: float = 1.4     # a pause this long or shorter is part of the delivery
    dead_over: float = 2.2      # longer than this is dead air; in between is flagged for a person
    opening: float = 0.25       # breath before the first word
    ending: float = 0.7         # room after the last word
    least_gap: float = 0.03     # never closer than this to a sound that was cut


# ---------------------------------------------------------------- building the first cut

def first_cut(transcript: Dict[str, Any], level: np.ndarray, frames: int, fps: Fraction, hook: str = "", pacing: Optional[Pacing] = None) -> Dict[str, Any]:
    words = transcript["words"]
    if not words:
        raise Problem("I heard no words in this recording.", "Check that it has sound, and that the language is right (--language).")
    pacing = pacing or Pacing()
    decision = decide(words, hook)
    builder = _Builder(words, transcript, level, frames, fps, pacing, decision)
    clips = builder.clips()
    return {
        "version": 1,
        "fps": str(fps),
        "frames": frames,
        "made": now(),
        "clips": clips,
        "hook": {"words": [words[decision.hook[0]]["id"], words[decision.hook[1]]["id"]], "text": quote(words, *decision.hook, longest=30),
                 "note": decision.hook_note, "asked": hook} if decision.hook else None,
        "removed": sorted(builder.removed, key=lambda item: item["start"]),
        "pauses": builder.pauses,
        "flags": builder.flags,
        "spelling": {},
        "approved": None,
    }


class Breath:
    """Where to put cut points so a join sounds like a person breathing, not like an edit."""

    def __init__(self, words: Words, other_sounds: Sequence[Sequence[float]], level: np.ndarray, length: float, least_gap: float = 0.03) -> None:
        self.words, self.other, self.level, self.length, self.least_gap = words, sorted(tuple(s) for s in other_sounds), level, length, least_gap
        self.beat = 0.4

    def learn(self, kept: Sequence[int]) -> None:
        """How long this speaker usually rests between sentences."""
        rests = [self.words[b]["start"] - self.words[a]["end"] for a, b in zip(kept, kept[1:]) if b == a + 1 and ends_sentence(self.words[a]["text"])]
        rests = sorted(rest for rest in rests if 0.12 <= rest <= 1.0)
        self.beat = round(min(0.5, max(0.3, rests[len(rests) // 2])), 3) if rests else 0.4

    def across(self, a: Dict[str, Any], b: Dict[str, Any]) -> Tuple[float, float]:
        """Out point after word a and in point before word b, touching no sound between them."""
        new_line = ends_sentence(a["text"]) or (b["text"][:1].isupper() and plain(b["text"]) != "i")
        breath = self.beat if new_line else 0.24 if a["text"].endswith((",", ";", ":")) else 0.13
        after, before = self.sound_after(a["end"]), self.sound_before(b["start"])
        out_point = min(a["end"] + breath * 0.62, after - self.least_gap)
        in_point = max(b["start"] - breath * 0.38, before + self.least_gap)
        if out_point < a["end"]:
            out_point = self.quietest(a["end"] - 0.03, after + 0.02)
        if in_point > b["start"]:
            in_point = self.quietest(before - 0.02, b["start"] + 0.03)
        return out_point, max(in_point, out_point)

    def around(self, first: int, last: int) -> Tuple[float, float]:
        """A clean span holding words first..last, ending in the silence either side."""
        a, b = self.words[first], self.words[last]
        start = max(a["start"] - 0.12, (self.sound_before(a["start"]) + a["start"]) / 2, 0.0)
        end = min(b["end"] + 0.2, (self.sound_after(b["end"]) + b["end"]) / 2, self.length)
        return start, end

    def sound_after(self, moment: float) -> float:
        nexts = [w["start"] for w in self.words if w["start"] >= moment - 0.005 and w["end"] > moment + 0.01][:1]
        nexts += [start for start, _ in self.other if start >= moment][:1]
        return min(nexts, default=self.length + 1)

    def sound_before(self, moment: float) -> float:
        lasts = [w["end"] for w in self.words if w["end"] <= moment + 0.005 and w["start"] < moment - 0.01][-1:]
        lasts += [end for _, end in self.other if end <= moment][-1:]
        return max(lasts, default=-1.0)

    def quietest(self, start: float, end: float) -> float:
        first, last = max(0, int(start / HOP)), max(1, int(math.ceil(end / HOP)))
        piece = self.level[first:last]
        return (first + int(np.argmin(piece)) + 0.5) * HOP if len(piece) else (start + end) / 2


class _Builder:
    def __init__(self, words: Words, transcript: Dict[str, Any], level: np.ndarray, frames: int, fps: Fraction, pacing: Pacing, decision: Decision) -> None:
        self.words, self.frames, self.fps, self.pacing, self.decision = words, frames, fps, pacing, decision
        self.unclear = [tuple(span) for span in transcript.get("unclear", [])]
        self.kept = [i for i in range(len(words)) if i not in decision.cut]
        self.length = float(frames / fps)
        self.noises = [tuple(span) for span in transcript.get("noises", [])]
        self.breath = Breath(words, self.unclear + self.noises, level, self.length, pacing.least_gap)
        self.breath.learn(self.kept)
        self.removed: List[Dict[str, Any]] = []
        self.flags: List[Dict[str, Any]] = []
        self.pauses: List[Dict[str, Any]] = []

    def clips(self) -> List[Clip]:
        if not self.kept:
            raise Problem("Every word looked like a mistake, which cannot be right.", "Look at the transcript with: ve.py words <video>")
        first, last = self.words[self.kept[0]], self.words[self.kept[-1]]
        opening = max(self.breath.sound_before(first["start"]) + self.pacing.least_gap, first["start"] - self.pacing.opening, 0.0)
        ending = min(self.breath.sound_after(last["end"]) - self.pacing.least_gap, last["end"] + self.pacing.ending, self.length)
        self._note_edge_silence(opening, ending)
        edges, start = [], opening
        for left, right in zip(self.kept, self.kept[1:]):
            joint = self._between(left, right)
            if joint:
                edges.append((start, joint[0]))
                start = joint[1]
        edges.append((start, ending))
        self._explain_words()
        spans = [(to_frame(a, self.fps, self.frames), to_frame(b, self.fps, self.frames)) for a, b in edges]
        return number(merge([(a, max(b, a + 1)) for a, b in spans], bridge=1))

    def _between(self, left: int, right: int) -> Optional[Tuple[float, float]]:
        """Out and in point between two kept words, or None when nothing is cut there."""
        a, b = self.words[left], self.words[right]
        gap, edges = b["start"] - a["end"], self.breath.across(a, b)
        if right - left > 1:
            self._flag_unclear(a["end"], b["start"], cut=True)
            return edges
        if gap > self.pacing.dead_over:
            self.removed.append({"start": round(edges[0], 3), "end": round(edges[1], 3), "kind": "dead air", "why": f"{gap:.1f} s of silence", "sure": True})
            self._flag_unclear(a["end"], b["start"], cut=True)
            return edges
        if gap > self.pacing.keep_up_to:
            noisy, after = any(a["end"] <= start and end <= b["start"] for start, end in self.noises), a["text"].strip(".,;:!?…")
            self._flag("pause", edges, "cut", f"{gap:.1f} s of silence after “{after}”. Kept as a pause; tighten it if it drags." if not noisy else
                       f"A pause of {gap:.1f} s after “{after}”, with a noise in it. Kept; cutting it takes the noise out too.")
            return None
        if gap >= 0.7:
            self.pauses.append({"start": round(a["end"], 3), "end": round(b["start"], 3), "after": a["id"]})
        self._flag_unclear(a["end"], b["start"], cut=False)
        return None

    # ------------------------------------------------------------ explaining

    def _explain_words(self) -> None:
        for verdict in {id(v): v for v in self.decision.cut.values()}.values():
            a, b = self.words[verdict.first], self.words[verdict.last]
            self.removed.append({"start": a["start"], "end": b["end"], "kind": verdict.kind, "why": verdict.why, "sure": verdict.sure,
                                 "words": [a["id"], b["id"]], "text": quote(self.words, verdict.first, verdict.last, longest=40)})
            if not verdict.sure:
                self._flag_words("cut", verdict, "restore", f"Cut, but check it: {verdict.why}")
        for doubt in self.decision.doubts:
            self._flag_words("line", doubt, "cut", doubt.why)
        self.flags.sort(key=lambda flag: flag["in"])
        for index, flag in enumerate(self.flags, 1):
            flag["id"] = f"f{index}"

    def _flag(self, kind: str, span: Tuple[float, float], offer: str, why: str) -> None:
        self.flags.append({"id": "", "kind": kind, "in": to_frame(span[0], self.fps, self.frames), "out": to_frame(span[1], self.fps, self.frames),
                           "why": why, "offer": offer, "state": "open"})

    def _flag_words(self, kind: str, verdict: Verdict, offer: str, why: str) -> None:
        self._flag(kind, self.breath.around(verdict.first, verdict.last), offer, why)
        self.flags[-1]["words"] = [self.words[verdict.first]["id"], self.words[verdict.last]["id"]]

    def _flag_unclear(self, start: float, end: float, cut: bool) -> None:
        for a, b in self.unclear:
            if start - 0.05 <= a and b <= end + 0.05:
                self._flag("sound", (a - 0.05, b + 0.05), "restore" if cut else "cut",
                           "Cut a voice I could not make out." if cut else "There is a voice here I could not make out.")

    def _note_edge_silence(self, opening: float, ending: float) -> None:
        for start, end, why in ((0.0, opening, "before the first word"), (ending, self.length, "after the last word")):
            if end - start > 0.4:
                self.removed.append({"start": round(start, 3), "end": round(end, 3), "kind": "dead air", "why": why, "sure": True})


# ---------------------------------------------------------------- working with clips

def to_frame(seconds: float, fps: Fraction, frames: int) -> int:
    return min(frames, max(0, int(round(seconds * float(fps)))))


def merge(spans: Iterable[Tuple[int, int]], bridge: int = 0) -> List[Tuple[int, int]]:
    """Join spans that touch or nearly touch."""
    joined: List[Tuple[int, int]] = []
    for start, end in sorted(spans):
        if joined and start - joined[-1][1] <= bridge:
            joined[-1] = (joined[-1][0], max(joined[-1][1], end))
        elif end > start:
            joined.append((start, end))
    return joined


def number(spans: Iterable[Tuple[int, int]]) -> List[Clip]:
    return [{"id": f"c{index}", "in": start, "out": end} for index, (start, end) in enumerate(spans, 1)]


def check(clips: Sequence[Clip], frames: int) -> None:
    """Refuse a cut list that could not be played."""
    if not clips:
        raise Problem("The cut list is empty.", "Restore some words first.")
    last = 0
    for clip in clips:
        start, end = clip.get("in"), clip.get("out")
        if not isinstance(start, int) or not isinstance(end, int) or not 0 <= start < end <= frames:
            raise Problem(f"Clip {clip.get('id')} runs from {start} to {end}, outside the recording's {frames} frames.")
        if start < last:
            raise Problem(f"Clip {clip.get('id')} overlaps the clip before it.")
        last = end
    if len({clip.get("id") for clip in clips}) != len(clips):
        raise Problem("Two clips share an ID.")


def without(clips: Sequence[Clip], start: int, end: int) -> List[Clip]:
    """Cut a span of frames out."""
    spans = []
    for clip in clips:
        spans += [(clip["in"], min(clip["out"], start)), (max(clip["in"], end), clip["out"])]
    return renumber(clips, [span for span in spans if span[1] > span[0]])


def including(clips: Sequence[Clip], start: int, end: int, bridge: int = 0) -> List[Clip]:
    """Put a span of frames back, joining it to the clips it reaches. Splits made elsewhere stay."""
    spans, joined = [], (start, end)
    for clip in clips:
        if clip["out"] + bridge >= joined[0] and clip["in"] - bridge <= joined[1]:
            joined = (min(joined[0], clip["in"]), max(joined[1], clip["out"]))
        else:
            spans.append((clip["in"], clip["out"]))
    return renumber(clips, sorted([*spans, joined]))


def renumber(before: Sequence[Clip], spans: Sequence[Tuple[int, int]]) -> List[Clip]:
    """Keep a clip's ID while any of it survives, so notes and selections stay attached."""
    free = {clip["id"]: clip for clip in before}
    highest = max((int(clip["id"][1:]) for clip in before if clip["id"][1:].isdigit()), default=0)
    result = []
    for start, end in spans:
        match = next((c for c in free.values() if c["in"] < end and c["out"] > start), None)
        if match:
            free.pop(match["id"])
            result.append({**match, "in": start, "out": end})
        else:
            highest += 1
            result.append({"id": f"c{highest}", "in": start, "out": end})
    return result


def cut_words(clips: Sequence[Clip], breath: Breath, first: int, last: int, fps: Fraction, frames: int) -> List[Clip]:
    """Take words first..last out, leaving a natural breath where they were."""
    rate, words = float(fps), breath.words

    def plays(index: int) -> bool:
        middle = (words[index]["start"] + words[index]["end"]) / 2 * rate
        return any(clip["in"] <= middle < clip["out"] for clip in clips)

    before = next((i for i in range(first - 1, -1, -1) if plays(i)), None)
    after = next((i for i in range(last + 1, len(words)) if plays(i)), None)
    if before is None or after is None:                       # nothing plays on one side: cut right to that edge
        start = 0 if before is None else to_frame(min(words[before]["end"] + 0.7, breath.sound_after(words[before]["end"]) - breath.least_gap), fps, frames)
        end = frames if after is None else to_frame(max(words[after]["start"] - 0.25, breath.sound_before(words[after]["start"]) + breath.least_gap), fps, frames)
        return without(clips, start, end)
    out_point, in_point = breath.across(words[before], words[after])
    return without(clips, to_frame(out_point, fps, frames), to_frame(in_point, fps, frames))


def restore_words(clips: Sequence[Clip], breath: Breath, first: int, last: int, fps: Fraction, frames: int) -> List[Clip]:
    """Put words first..last back, closing a gap to a neighbour when only a short silence is left between them."""
    start, end = breath.around(first, last)
    return including(clips, to_frame(start, fps, frames), to_frame(end, fps, frames), bridge=round(0.2 * float(fps)))


def answer(clips: Sequence[Clip], breath: Breath, flag: Dict[str, Any], state: str, fps: Fraction, frames: int) -> List[Clip]:
    """The cut after a person answered a flag with 'cut', 'restore' or 'leave'. A flag about words cuts like words do: with a breath left, and no scraps."""
    if state == "leave":
        return list(clips)
    if "words" in flag:
        ids = [word["id"] for word in breath.words]
        return (cut_words if state == "cut" else restore_words)(clips, breath, *(ids.index(name) for name in flag["words"]), fps, frames)
    return (without if state == "cut" else including)(clips, flag["in"], flag["out"])


class Timeline:
    """Converts between recording frames and frames of the finished edit."""

    def __init__(self, clips: Sequence[Clip], fps: Fraction) -> None:
        self.clips, self.fps, self.starts, total = list(clips), fps, [], 0
        for clip in self.clips:
            self.starts.append(total)
            total += clip["out"] - clip["in"]
        self.frames = total

    @property
    def seconds(self) -> float:
        return float(self.frames / self.fps)

    def to_edit(self, frame: int) -> Optional[int]:
        """Edit frame for a recording frame, or None when that frame was cut."""
        for clip, start in zip(self.clips, self.starts):
            if clip["in"] <= frame < clip["out"]:
                return start + frame - clip["in"]
        return None

    def to_source(self, frame: int) -> int:
        for clip, start in zip(reversed(self.clips), reversed(self.starts)):
            if frame >= start:
                return min(clip["in"] + frame - start, clip["out"])
        return self.clips[0]["in"]

    def pieces(self, first: int, last: int) -> List[Tuple[int, int]]:
        """Recording spans that play during edit frames [first, last)."""
        found = []
        for clip, start in zip(self.clips, self.starts):
            a, b = max(first, start), min(last, start + clip["out"] - clip["in"])
            if b > a:
                found.append((clip["in"] + a - start, clip["in"] + b - start))
        return found

    def runs(self) -> List[Tuple[int, int, int]]:
        """[recording in, recording out, edit start] of every stretch that plays without a jump. Clips that only touch are one."""
        found: List[List[int]] = []
        for clip, start in zip(self.clips, self.starts):
            if found and found[-1][1] == clip["in"]:
                found[-1][1] = clip["out"]
            else:
                found.append([clip["in"], clip["out"], start])
        return [(first, last, start) for first, last, start in found]

    def words(self, words: Words, spelling: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
        """Words that play, with their times in the edit and their corrected spelling. A word plays when its middle does.

        A sentence starts with a capital, also when a cut or a pause made it start there."""
        rate, found, spelling = float(self.fps), [], spelling or {}
        for word in words:
            middle = (word["start"] + word["end"]) / 2 * rate
            for clip, start in zip(self.clips, self.starts):
                if clip["in"] <= middle < clip["out"]:
                    offset = (start - clip["in"]) / rate
                    opens = not found or ends_sentence(found[-1]["text"]) and word["start"] - found[-1]["source"][1] >= 0.3
                    found.append({**word, "text": spelling[word["id"]] if word["id"] in spelling else capital(word["text"]) if opens else word["text"],
                                  "start": round(max(word["start"], clip["in"] / rate) + offset, 3),
                                  "end": round(min(word["end"], clip["out"] / rate) + offset, 3), "clip": clip["id"],
                                  "source": [word["start"], word["end"]]})
                    break
        return found
