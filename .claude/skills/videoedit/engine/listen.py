"""Speech to words, with timings good enough to cut on.

Whisper is trained to write what someone *meant*, so over a whole recording it quietly drops
false starts and stretches the words around them. Editing needs exactly the parts it hides.
So the recording is heard twice: once whole, for wording, and once cut into phrases and
shuffled, so a false start never sits beside the retake it would be merged with. Whichever
hearing accounts for the sound best wins; a phrase that neither explains is heard alone.
"""
from __future__ import annotations

import os
import re
from bisect import bisect_left
from dataclasses import asdict, dataclass, replace
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .media import LISTEN_RATE
from .takes import capital, ends_sentence

HOP = 0.01                # loudness resolution, seconds
JOIN_GAP = 0.35           # quieter than this for this long separates two phrases
SHORTEST_SOUND = 0.08
LONGEST_PHRASE = 24.0
PHRASE_PAD = 0.12
WINDOW = 30               # Whisper always hears 30 s at a time
PACK_GAP = 0.8
UNEXPLAINED = 0.22        # seconds of sound without words that make a phrase worth a third hearing
Span = Tuple[float, float]


@dataclass
class Word:
    text: str
    start: float
    end: float
    sure: float = 1.0
    id: str = ""

    @property
    def middle(self) -> float:
        return (self.start + self.end) / 2


@dataclass
class Room:
    """Loudness landmarks of one recording, in dB."""
    floor: float
    speech: float
    on: float

    @classmethod
    def measure(cls, level: np.ndarray) -> "Room":
        heard = level[level > -100]
        if not len(heard):
            return cls(-90.0, -30.0, -60.0)
        floor, speech = float(np.percentile(heard, 12)), float(np.percentile(heard, 92))
        lift = min(18.0, max(7.0, 0.32 * (speech - floor)))
        return cls(round(floor, 1), round(speech, 1), round(floor + lift, 1))


def loudness(sound: np.ndarray, rate: int = LISTEN_RATE) -> np.ndarray:
    """dB in every 10 ms."""
    hop = int(rate * HOP)
    count = len(sound) // hop
    if not count:
        return np.zeros(0, np.float32)
    power = (sound[: count * hop].reshape(count, hop).astype(np.float64) ** 2).mean(axis=1)
    return (10 * np.log10(power + 1e-11)).astype(np.float32)


def loud_runs(level: np.ndarray, room: Room, join: float = JOIN_GAP, shortest: float = SHORTEST_SOUND) -> List[Span]:
    """Stretches of sound, bridging gaps shorter than `join`."""
    loud = np.flatnonzero(level > room.on)
    if not len(loud):
        return []
    breaks = np.flatnonzero(np.diff(loud) > join / HOP)
    firsts, lasts = np.r_[loud[0], loud[breaks + 1]], np.r_[loud[breaks], loud[-1]]
    spans = [(round(float(a) * HOP, 3), round(float(b + 1) * HOP, 3)) for a, b in zip(firsts, lasts)]
    return [span for span in spans if span[1] - span[0] >= shortest]


def split_long(span: Span, level: np.ndarray, longest: float = LONGEST_PHRASE) -> List[Span]:
    """Break a very long phrase at its quietest moment."""
    start, end = span
    if end - start <= longest:
        return [span]
    low, high = int((start + longest * 0.4) / HOP), int((start + longest) / HOP)
    window = np.convolve(level[low:high], np.ones(12) / 12, "same")
    middle = (low + int(np.argmin(window))) * HOP
    return [(start, round(middle, 3)), *split_long((round(middle, 3), end), level, longest)]


def voice_chance(sound: np.ndarray) -> np.ndarray:
    """Chance that each 32 ms holds a human voice (Silero, bundled with faster-whisper)."""
    from faster_whisper.vad import get_vad_model
    padded = np.pad(sound, (0, -len(sound) % 512)).astype(np.float32)
    return np.asarray(get_vad_model()(padded)).reshape(-1)


def voice_in(span: Span, chance: np.ndarray) -> float:
    """How sure we are that a span has a voice in it: its best quarter second."""
    piece = chance[int(span[0] / 0.032): max(int(span[0] / 0.032) + 1, int(np.ceil(span[1] / 0.032)))]
    if not len(piece):
        return 0.0
    return float(np.sort(piece)[-min(8, len(piece)):].mean())


# ---------------------------------------------------------------- does the wording fit the sound?

def letters(text: str) -> int:
    return len(re.sub(r"[^\w]", "", text)) or 1


def unexplained(phrase: Span, words: Sequence[Word], level: np.ndarray, room: Room) -> float:
    """Seconds of sound in a phrase that the words do not account for. A dropped false start shows up here."""
    loud = level > room.on

    def sounding(start: float, end: float) -> float:
        return float(loud[max(0, int(start / HOP)): max(0, int(end / HOP))].sum()) * HOP

    start, end = phrase
    covered = np.zeros(int((end - start) / HOP) + 1, bool)
    missing = 0.0
    for word in words:
        longest = 0.42 + 0.085 * letters(word.text)
        missing += max(0.0, sounding(word.start, word.end) - longest) + (0.15 if word.end - word.start < 0.03 else 0.0)
        covered[max(0, int((word.start - start - 0.06) / HOP)): max(0, int((word.end - start + 0.06) / HOP))] = True
    heard = loud[int(start / HOP): int(start / HOP) + len(covered)]
    return missing + float((heard & ~covered[: len(heard)]).sum()) * HOP


def score(phrase: Span, words: Sequence[Word], level: np.ndarray, room: Room) -> float:
    """How good a hearing is: Whisper's certainty, less the sound it leaves unexplained.

    It drops little words far more often than it invents them, so each extra word counts slightly in favour.
    """
    if not words:
        return -9.0
    certainty = sum(word.sure for word in words) / len(words) + 0.02 * len(words)
    return certainty - 2.0 * unexplained(phrase, words, level, room) / (phrase[1] - phrase[0] + 0.3)


def by_phrase(words: Iterable[Word], phrases: Sequence[Span]) -> Dict[Span, List[Word]]:
    """File each word under the phrase it ends in: Whisper's starts wander back into silence, its ends do not."""
    filed: Dict[Span, List[Word]] = {phrase: [] for phrase in phrases}
    starts = [phrase[0] for phrase in phrases]
    for word in words:
        index = bisect_left(starts, word.end - 0.04) - 1
        near = [phrases[i] for i in (index, index + 1) if 0 <= i < len(phrases)]
        if near:
            home = near[0] if index >= 0 and word.end <= phrases[index][1] + 0.04 else min(near, key=lambda p: max(p[0] - word.middle, word.middle - p[1]))
            if max(home[0] - word.end, word.start - home[1]) < 0.3:
                filed[home].append(word)
    return filed


def settle(phrase: Span, words: List[Word], level: np.ndarray, room: Room) -> List[Word]:
    """Move word edges onto the sound itself: Whisper's own edges drift into the silence around a phrase."""
    if not words:
        return []
    start, end = phrase
    fixed = [replace(word, start=min(max(word.start, start), end), end=min(max(word.end, start), end)) for word in words]
    fixed[0].start, fixed[-1].end = start, end
    for quiet in quiet_runs(level, room, start, end):
        middle = (quiet[0] + quiet[1]) / 2
        for left, right in zip(fixed, fixed[1:]):
            if left.middle < middle < right.middle and abs((left.end + right.start) / 2 - middle) < 0.3:
                left.end, right.start = quiet
                break
    for left, right in zip(fixed, fixed[1:]):
        if right.start < left.end:
            left.end = right.start = round((left.end + right.start) / 2, 3)
    return [replace(word, start=round(word.start, 3), end=round(max(word.end, word.start + 0.02), 3)) for word in fixed]


def quiet_runs(level: np.ndarray, room: Room, start: float, end: float, shortest: float = 0.07) -> List[Span]:
    first, piece = int(start / HOP), level[int(start / HOP): int(end / HOP)] <= room.on
    edges = np.flatnonzero(np.diff(np.r_[0, piece.astype(np.int8), 0]))
    return [((first + int(a)) * HOP, (first + int(b)) * HOP) for a, b in zip(edges[::2], edges[1::2]) if (b - a) * HOP >= shortest]


# ---------------------------------------------------------------- Whisper

class Listener:
    """One loaded speech model."""

    def __init__(self, model_path: str, language: Optional[str], names: str = "") -> None:
        from faster_whisper import BatchedInferencePipeline, WhisperModel
        cores = os.cpu_count() or 4
        self.model = WhisperModel(model_path, device="auto", compute_type="int8", cpu_threads=cores if cores <= 4 else min(8, cores // 2))
        self.batched = BatchedInferencePipeline(self.model)
        self.language, self.names = language, names or None

    def whole(self, sound: np.ndarray) -> List[Word]:
        """The recording from start to end, with each sentence in its context."""
        segments, info = self.model.transcribe(sound, language=self.language, word_timestamps=True, vad_filter=False,
                                               condition_on_previous_text=False, beam_size=5, hotwords=self.names)
        self.language = self.language or info.language
        return _words(segments)

    def shuffled(self, sound: np.ndarray, phrases: Sequence[Span], floor: float) -> Dict[Span, List[Word]]:
        """Phrases in windows that never hold two neighbours, with a breath of room noise between them."""
        return self._windows(sound, pack(phrases), floor)

    def alone(self, sound: np.ndarray, phrases: Sequence[Span], floor: float) -> Dict[Span, List[Word]]:
        """Each phrase with nothing else to hear. Slowest, and hides the least."""
        return self._windows(sound, [[phrase] for phrase in phrases], floor)

    def _windows(self, sound: np.ndarray, windows: List[List[Span]], floor: float) -> Dict[Span, List[Word]]:
        """Hear several 30 s windows, each made of separate phrases, and put the words back where they were said."""
        if not windows:
            return {}
        noise = np.random.default_rng(1).normal(0, 10 ** (floor / 20), int(PACK_GAP * LISTEN_RATE)).astype(np.float32)
        size, filled, places = WINDOW * LISTEN_RATE, [], []
        for window in windows:
            parts, position, place = [], 0, {}
            for phrase in window:
                first, last = max(0, int((phrase[0] - PHRASE_PAD) * LISTEN_RATE)), int((phrase[1] + PHRASE_PAD) * LISTEN_RATE)
                piece = sound[first:last]
                place[(position / LISTEN_RATE, (position + len(piece)) / LISTEN_RATE)] = (phrase, first / LISTEN_RATE)
                parts += [piece, noise]
                position += len(piece) + len(noise)
            whole = np.concatenate(parts)[:size]
            filled.append(np.pad(whole, (0, size - len(whole))))
            places.append(place)
        clips = [{"start": index * WINDOW, "end": (index + 1) * WINDOW} for index in range(len(windows))]
        segments, _ = self.batched.transcribe(np.concatenate(filled), language=self.language, word_timestamps=True, vad_filter=False,
                                              clip_timestamps=clips, batch_size=4, beam_size=5, hotwords=self.names)
        local: List[List[Word]] = [[] for _ in windows]
        for word in _words(segments):
            index = min(int(word.middle // WINDOW), len(windows) - 1)
            local[index].append(replace(word, start=word.start - index * WINDOW, end=word.end - index * WINDOW))
        heard: Dict[Span, List[Word]] = {}
        for place, words in zip(places, local):
            for span, found in by_phrase(words, list(place)).items():
                phrase, source = place[span]
                heard[phrase] = [replace(word, start=word.start - span[0] + source, end=word.end - span[0] + source) for word in found]
        return heard


def pack(phrases: Sequence[Span], lanes: int = 3) -> List[List[Span]]:
    """Deal phrases into lanes like cards, then fill windows from each lane."""
    windows: List[List[Span]] = []
    for lane in range(lanes):
        window, used = [], 0.0  # type: List[Span], float
        for phrase in phrases[lane::lanes]:
            need = phrase[1] - phrase[0] + 2 * PHRASE_PAD + PACK_GAP
            if window and used + need > WINDOW - 1:
                windows.append(window)
                window, used = [], 0.0
            window.append(phrase)
            used += need
        if window:
            windows.append(window)
    return windows


def _words(segments: Iterable[Any]) -> List[Word]:
    """Flatten Whisper's segments, gluing back the pieces it splits off hyphenated words and numbers like 1,000."""
    found: List[Word] = []
    for segment in segments:
        previous = None
        for piece in segment.words or []:
            text, glued = piece.word.strip(), re.match(r"[-'’.,/%&]\w", piece.word)
            if glued and previous:
                previous.text, previous.end, previous.sure = previous.text + text, float(piece.end), min(previous.sure, float(piece.probability))
            elif re.search(r"\w", text):
                previous = Word(text, float(piece.start), float(piece.end), float(piece.probability))
                found.append(previous)
    return found


INVENTED = {"thank you", "thanks for watching", "you", "bye", "the end", "thank you for watching", "subtitles by the amara org community"}


def believable(phrase: Span, words: List[Word], voice: float) -> bool:
    """Whisper writes stock phrases over breaths and clicks. Only believe those when a voice is really there."""
    if not words:
        return False
    said = re.sub(r"[^\w ]", "", " ".join(word.text for word in words).lower())
    average = sum(word.sure for word in words) / len(words)
    if voice < 0.35:
        return False
    if said in INVENTED and (average < 0.6 or voice < 0.7):
        return False
    return len(words) <= 3 + 8 * (phrase[1] - phrase[0])


def transcribe(sound: np.ndarray, listener: Listener, report: Callable[[str], None] = lambda line: None) -> Dict[str, Any]:
    """Words with timings, plus the sounds that turned out not to be words."""
    level = loudness(sound)
    room = Room.measure(level)
    phrases = [part for span in loud_runs(level, room) for part in split_long(span, level)]
    chance = voice_chance(sound)
    voice = {phrase: voice_in(phrase, chance) for phrase in phrases}
    spoken = [phrase for phrase in phrases if voice[phrase] >= 0.35]

    hearings = [listener.shuffled(sound, spoken, room.floor), by_phrase(listener.whole(sound) if spoken else [], spoken)]
    best = {p: max((heard[p] for heard in hearings), key=lambda words: score(p, words, level, room)) for p in spoken}
    unsettled = [p for p in spoken if not best[p] or unexplained(p, best[p], level, room) > UNEXPLAINED]
    report(f"heard {len(spoken)} phrases twice" + (f", and {len(unsettled)} a third time on their own" if unsettled else ""))
    alone = listener.alone(sound, unsettled, room.floor)
    for phrase in unsettled:
        best[phrase] = max([best[phrase], alone[phrase]], key=lambda words: score(phrase, words, level, room))

    words: List[Word] = []
    unclear: List[Span] = []
    for phrase in spoken:
        if believable(phrase, best[phrase], voice[phrase]):
            words += settle(phrase, best[phrase], level, room)
        elif phrase[1] - phrase[0] >= 0.25:
            unclear.append(phrase)
    for number, word in enumerate(words, 1):
        word.id = f"w{number:04d}"
        before = words[number - 2] if number > 1 else None
        if not before or ends_sentence(before.text) and word.start - before.end >= 0.3:       # phrases are heard on their own, so some start in lower case
            word.text = capital(word.text)
    return {
        "language": listener.language,
        "words": [{"id": w.id, "text": w.text, "start": w.start, "end": w.end, "sure": round(w.sure, 2)} for w in words],
        "sounds": [list(p) for p in phrases],
        "unclear": [list(p) for p in unclear],
        "noises": [list(p) for p in phrases if p not in spoken],
        "room": asdict(room),
    }
