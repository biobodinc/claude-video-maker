"""Subtitles as a file, for the sites that take one. Captions on the picture come a few words at a time; these come a sentence
at a time, on one or two lines, the way broadcasters set them: nothing flashes by, no word is left alone, and what follows a
deliberate pause is not given away before it is said."""

from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple

from .takes import ends_sentence, plain

Words = List[Dict[str, Any]]               # each with text, start and end, in seconds of the finished video

LINE = 42                                  # characters in a line, two lines at most
LONGEST, SHORTEST = 6.5, 1.0               # seconds on screen
PAUSE = 0.7                                # a silence that ends a subtitle, also inside a sentence
LINGER = 0.5                               # seconds it stays after the last word when nothing follows at once
LEAD = 0.03
DETERMINERS = frozenset("a an the my your his her its our their this that these those every each some any no".split())
CONJUNCTIONS = frozenset("and but or so because".split())
JOINING = CONJUNCTIONS | frozenset("""what which who how when where while if that than until before after with without of to in on at for from by as into
                                      over under between above through during about near""".split())             # a good word to start a line with
LEANS_ON = DETERMINERS | JOINING | frozenset("not very even i you he she it we they is are was were".split())     # what follows belongs with it


def srt(words: Sequence[Dict[str, Any]], length: float) -> str:
    """The .srt file for these words in a video of this many seconds."""
    parts = _parts(list(words))
    blocks = []
    for index, part in enumerate(parts):
        start, end = max(0.0, part[0]["start"] - LEAD), _until(parts, index, length)
        blocks.append(f"{index + 1}\n{_stamp(start)} --> {_stamp(end)}\n" + "\n".join(_text(line) for line in _lines(part)) + "\n")
    return "\n".join(blocks)


def _parts(words: Words) -> List[Words]:
    parts: List[Words] = [[]]
    for left, word in zip([None, *words], words):
        if left and (word["start"] - left["end"] >= PAUSE or ends_sentence(left["text"]) and not word["text"][:1].islower()):
            parts.append([])
        parts[-1].append(word)
    return _with_neighbours([piece for part in parts if part for piece in _divide(part)])


def _divide(part: Words) -> List[Words]:
    """A sentence too long to show at once, parted where it jars least."""
    if len(part) == 1 or _fits(part):
        return [part]
    brief = lambda side: side[-1]["end"] - side[0]["start"] < SHORTEST
    breath = lambda at: min(0.4, max(0.0, part[at]["start"] - part[at - 1]["end"]))
    at = min(range(1, len(part)), key=lambda at: _jar(part, at) - breath(at) + 0.5 * (brief(part[:at]) + brief(part[at:])))
    return _divide(part[:at]) + _divide(part[at:])


def _with_neighbours(parts: List[Words]) -> List[Words]:
    """“Seriously.” would flash by on its own. It goes with the line spoken closest to it."""
    index = 0
    while index < len(parts):
        near: List[Tuple[float, int]] = []
        if _until(parts, index, parts[-1][-1]["end"] + LINGER) - parts[index][0]["start"] < SHORTEST:
            for left in (index - 1, index):
                if 0 <= left < len(parts) - 1:
                    gap = parts[left + 1][0]["start"] - parts[left][-1]["end"]
                    if gap < PAUSE and _fits(parts[left] + parts[left + 1]):
                        near.append((gap, left))
        if near:
            index = min(near)[1]
            parts[index:index + 2] = [parts[index] + parts[index + 1]]
        else:
            index += 1
    return parts


def _until(parts: Sequence[Words], index: int, length: float) -> float:
    """It stays until the next one when that follows closely, and otherwise a moment longer than the words."""
    end = parts[index][-1]["end"]
    after = parts[index + 1][0]["start"] - LEAD if index + 1 < len(parts) else length
    return after if index + 1 < len(parts) and after - end < LINGER + 0.1 else min(after, end + LINGER)


# ---------------------------------------------------------------- where to break

def _fits(part: Words) -> bool:
    return part[-1]["end"] - part[0]["start"] <= LONGEST and max(len(_text(line)) for line in _lines(part)) <= LINE


def _lines(part: Words) -> List[Words]:
    """One line when it fits, else two."""
    if len(part) == 1 or len(_text(part)) <= LINE:
        return [part]
    wide = lambda at: max(0, max(len(_text(part[:at])), len(_text(part[at:]))) - LINE)
    at = min(range(1, len(part)), key=lambda at: (wide(at), _jar(part, at)))
    return [part[:at], part[at:]]


def _jar(part: Words, at: int) -> float:
    """How much a break before this word would jar: least in the middle, after a comma, and between phrases rather than inside one."""
    spoken = [plain(word["text"]) for word in part[max(0, at - 3):at + 2]] + [""]
    middle = min(3, at)
    before, word, after = spoken[:middle], spoken[middle], spoken[middle + 1]
    comma = part[at - 1]["text"].rstrip("”\"')")[-1:] in tuple(",;:–—")
    joins = word in JOINING and after not in CONJUNCTIONS                          # in “it goes in and stays”, “in” belongs to what came before it
    if comma or word in CONJUNCTIONS or before[-1] in ("you", "it") and joins:     # “it tells you / how fast it goes”, but not “and you / start”
        inside = 0.0
    else:
        inside = 0.35 if before[-1] in LEANS_ON else 0.2 if not joins and DETERMINERS.intersection(before[:-1]) else 0.0
    lopsided = abs(len(_text(part[:at])) - len(_text(part[at:]))) / len(_text(part))
    return lopsided + inside - 0.25 * comma - 0.2 * joins


def _text(words: Sequence[Dict[str, Any]]) -> str:
    return " ".join(word["text"] for word in words)


def _stamp(seconds: float) -> str:
    whole, thousandths = divmod(round(seconds * 1000), 1000)
    return f"{whole // 3600:02d}:{whole // 60 % 60:02d}:{whole % 60:02d},{thousandths:03d}"
