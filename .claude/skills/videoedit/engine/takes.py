"""Deciding which words stay: the hook and the last complete take of each line.

Pure logic on a list of words, with no audio or files, so every rule can be tested in
milliseconds. The guiding rule: a wrong cut costs more than a missed one. When the evidence
is thin the words stay in with a flag; when a scrap is almost surely a mistake it goes, with
a flag, and one click brings it back.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

PAUSE = 0.5                 # a gap this long always ends an attempt
NEAR, NEAR_ATTEMPTS = 45.0, 8
FAR, FAR_ATTEMPTS = 240.0, 60   # only for whole passages recorded again
SAME_LINE = 0.8             # similarity at which two finished lines count as takes of one line
MAYBE_SAME = 0.62
CERTAIN_WORD = 0.75         # below this a differing word may just be misheard

FILLERS = {"um", "uh", "uhm", "umm", "er", "erm", "hmm", "hm", "mm", "mhm", "ah", "eh"}
DOUBLED_ON_PURPOSE = {"very", "really", "so", "no", "many", "much", "far", "long", "bye", "ha", "yes", "yeah", "never", "too", "blah",
                      "big", "now", "wait", "go", "knock", "hey", "well", "had", "that", "way", "all", "more", "her", "there"}
CONNECTORS = {"and", "by", "after", "to", "or", "upon", "for", "on", "in"}
LITTLE = {"a", "an", "the", "and", "or", "but", "so", "to", "of", "in", "on", "at", "is", "it", "its", "that", "this", "you", "i", "we", "they",
          "he", "she", "be", "are", "was", "were", "with", "for", "as", "then", "just", "do", "dont", "your", "my", "our", "their", "will", "can",
          "have", "has", "im", "ive", "youre", "were", "theyre", "well", "really", "very", "actually", "basically", "there", "from", "by"}
SMALL_NUMBERS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
                 "eighteen nineteen").split()
TENS = {20: "twenty", 30: "thirty", 40: "forty", 50: "fifty", 60: "sixty", 70: "seventy", 80: "eighty", 90: "ninety"}

# Small talk that may surround an aside, but is never proof of one.
SOFT = r"(?:sorry|okay|ok|no|nope|wait|hold on|hang on|ugh|oops|whoops|shoot|damn|right|alright|all right|yes|yeah|yep|yup|cool|great|perfect|so|and|but|well|actually|please|hmm|um|uh|er|ah)"
AGAIN = r"(?:again|over again|over|once more|one more time|from the top|from the start|from the beginning|a different way|differently)"
THING = r"(?:that|this|it|the)?\s*(?:line|one|part|bit|sentence|take|whole thing|intro|hook)?"
# Talking about the recording. Nobody says these to an audience.
STRONG = (rf"(?:(?:let me|lemme|ill|im going to|im gonna|i need to|i want to|i have to|can i|i should)\s+(?:just\s+)?(?:do|try|start|redo|restart|retake|rephrase|take|run|go|read)\s*{THING}\s*{AGAIN}?"
          rf"|scratch that|strike that|take (?:two|three|four|five|six|seven)|(?:i|that) (?:messed|screwed) (?:that |it )?up"
          rf"|that was (?:bad|wrong|terrible|awful|not it|not good)|what was i saying|where was i|is (?:this|it) (?:on|recording)|(?:are )?(?:we|you) (?:rolling|recording)"
          rf"|testing(?: testing)?(?: one two(?: three)?)?|(?:mic|sound|audio) check|check one two(?: three)?)")
# Judging the take just given. An audience may hear these as well ("No, that's too long"), so they only count right before a new take.
VERDICT = (r"(?:(?:thats|that was|that is|its|it was|this is|that (?:sounds|sounded|feels|felt)|that came out|i said (?:that|it))\s+(?:(?:just|way|a bit|a little|kind of|so|all|still|not)\s+)*"
           r"(?:too )?(?:long|short|fast|slow|loud|quiet|much|complicated|wrong|bad|weird|boring|clunky|awkward|off|right|good|terrible|awful)"
           r"|(?:way |a bit )?too (?:long|short|fast|slow|loud|quiet|much|complicated)|(?:that|it) didnt work|not like that|i cant (?:talk|speak)(?: today)?|what am i saying|i (?:forgot|lost) my (?:line|words|place))")
# Could be said to an audience too ("If it fails, try it again").
WEAK = rf"(?:(?:do|say|try|start|redo|restart|retake|take)(?:ing)?\s*{THING}\s*{AGAIN}|(?:let me|ill) say {THING}\s*{AGAIN}|(?:one|once) more(?: time| take)?|from the top|cut that(?: out| bit| part)?|redo|again|three two one|and action|{VERDICT})"
SOFT_ONLY = re.compile(rf"^(?:{SOFT}\s*)+$")
STRONG_ONLY = re.compile(rf"^(?:{SOFT}\s*)*{STRONG}(?:\s*(?:{SOFT}|{STRONG}|{WEAK}))*$")
WEAK_ONLY = re.compile(rf"^(?:{SOFT}\s*)*{WEAK}(?:\s*(?:{SOFT}|{WEAK}))*$")
# The last thing on a recording, said to the camera and not to the audience.
SIGN_OFF = re.compile(rf"^(?:{SOFT}\s*)*(?:i (?:think|guess) (?:that was|thats|this was|we) (?:it|all|good|got it|have it)|(?:i think )?(?:we|i) got it|did (?:we|you|i) get (?:it|that)"
                      rf"|(?:how )?was that(?: (?:good|ok|okay|fine|it))?|cut|and cut|(?:you can )?(?:stop|turn (?:it|that|this) off)(?: the)?(?: recording| camera)?(?: now)?)(?:\s*(?:{SOFT}|cut))*$")
MAYBE_SIGN_OFF = re.compile(rf"^(?:{SOFT}\s*)*(?:thats|that was|this was|were|we are) (?:it|all|done)$|^(?:{SOFT}\s*)*done$")
Words = Sequence[Dict[str, Any]]


@dataclass
class Attempt:
    """Words said in one go: up to a pause or the end of a sentence."""
    first: int
    last: int
    tokens: List[str]
    certain: List[bool]
    finished: bool
    comma: bool
    start: float
    end: float
    gap_after: float = 99.0
    aside: str = ""

    def __len__(self) -> int:
        return len(self.tokens)


@dataclass
class Verdict:
    """Why a run of words was cut, or why it stayed but deserves a look (kind 'doubt')."""
    first: int
    last: int
    kind: str
    why: str
    sure: bool = True


@dataclass
class Decision:
    cut: Dict[int, Verdict] = field(default_factory=dict)
    doubts: List[Verdict] = field(default_factory=list)
    hook: Optional[Tuple[int, int]] = None
    hook_note: str = ""
    protected: Set[int] = field(default_factory=set)

    def drop(self, verdict: Verdict) -> bool:
        """Cut a run of words, unless the hook is in it."""
        indexes = range(verdict.first, verdict.last + 1)
        if self.protected.intersection(indexes):
            return False
        for index in indexes:
            self.cut.setdefault(index, verdict)
        return True

    def doubt(self, first: int, last: int, why: str) -> None:
        if all(verdict.first != first for verdict in self.doubts):
            self.doubts.append(Verdict(first, last, "doubt", why, sure=False))


# ---------------------------------------------------------------- comparing words

def plain(text: str) -> str:
    """'Twenty,' and '20' and 'twenty' are the same word to a listener."""
    word = re.sub(r"[^\w]", "", text.lower())
    if word.isdigit() and len(word) <= 2:
        number = int(word)
        if number < 20:
            return SMALL_NUMBERS[number]
        return TENS[number // 10 * 10] + (SMALL_NUMBERS[number % 10] if number % 10 else "")
    return word


def same(a: str, b: str) -> bool:
    if a == b:
        return True
    return min(len(a), len(b)) >= 4 and SequenceMatcher(None, a, b).ratio() >= 0.8


def broken_off(a: str, b: str) -> bool:
    """'la' as the start of 'last': a word someone stopped in the middle of."""
    return 0 < len(a) < len(b) and b.startswith(a)


def pairs(a: Sequence[str], b: Sequence[str], a_breaks_off: bool = False) -> List[Tuple[int, int]]:
    """Longest run of matching words, in order. The last word of a broken-off line may be half a word."""
    rows = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]

    def match(i: int, j: int) -> bool:
        return same(a[i], b[j]) or (a_breaks_off and i == len(a) - 1 and broken_off(a[i], b[j]))

    for i in range(len(a) - 1, -1, -1):
        for j in range(len(b) - 1, -1, -1):
            rows[i][j] = 1 + rows[i + 1][j + 1] if match(i, j) else max(rows[i + 1][j], rows[i][j + 1])
    found, i, j = [], 0, 0
    while i < len(a) and j < len(b):
        if match(i, j) and rows[i][j] == 1 + rows[i + 1][j + 1]:
            found.append((i, j))
            i, j = i + 1, j + 1
        elif rows[i + 1][j] >= rows[i][j + 1]:
            i += 1
        else:
            j += 1
    return found


def likeness(a: Sequence[str], b: Sequence[str]) -> float:
    return 2 * len(pairs(a, b)) / (len(a) + len(b)) if a and b else 0.0


def swaps_meaning(a: Sequence[str], a_certain: Sequence[bool], b: Sequence[str], b_certain: Sequence[bool]) -> bool:
    """'the left knob' against 'the right knob': each line has a real word the other lacks, so they are two points."""
    matched = pairs(a, b)
    in_a, in_b = {i for i, _ in matched}, {j for _, j in matched}
    only_a = [t for i, t in enumerate(a) if i not in in_a and t not in LITTLE and a_certain[i]]
    only_b = [t for j, t in enumerate(b) if j not in in_b and t not in LITTLE and b_certain[j]]
    return bool(only_a and only_b)


# ---------------------------------------------------------------- attempts

def ends_sentence(text: str) -> bool:
    return bool(re.search(r"[.!?。！？]['\"”’)]*$", text)) and not re.search(r"(\.\.\.|…)['\"”’)]*$", text)


def capital(text: str) -> str:
    """'the' as the first word of a sentence. Names like iPhone stay as they are."""
    found = re.match(r"""(["'“‘(\[]*)([^\W\d_])(.*)$""", text, re.S)
    return found[1] + found[2].upper() + found[3] if found and found[3] == found[3].lower() else text


def attempts(words: Words, skip: Optional[Dict[int, Any]] = None) -> List[Attempt]:
    found: List[Attempt] = []
    run: List[int] = []

    def close(next_start: Optional[float]) -> None:
        spoken = [i for i in run if plain(words[i]["text"])]
        if spoken:
            last = run[-1]
            gap = 99.0 if next_start is None else next_start - words[last]["end"]
            found.append(Attempt(run[0], last, [plain(words[i]["text"]) for i in spoken], [words[i].get("sure", 1.0) >= CERTAIN_WORD for i in spoken],
                                 ends_sentence(words[last]["text"]), words[last]["text"].endswith((",", ";", ":")), words[run[0]]["start"], words[last]["end"], gap))
        run.clear()

    indexes = [i for i in range(len(words)) if not skip or i not in skip]
    for position, index in enumerate(indexes):
        run.append(index)
        if position + 1 == len(indexes):
            close(None)
            break
        following = words[indexes[position + 1]]
        gap = following["start"] - words[index]["end"]
        new_sentence = ends_sentence(words[index]["text"]) and gap >= 0.05
        fresh_start = gap >= 0.35 and following["text"][:1].isupper() and plain(following["text"]) != "i"
        if gap >= PAUSE or new_sentence or fresh_start:
            close(following["start"])
    return found


def quote(words: Words, first: int, last: int, longest: int = 9) -> str:
    text = [word["text"] for word in words[first:last + 1]]
    return " ".join(text) if len(text) <= longest else " ".join(text[:longest]) + " …"


# ---------------------------------------------------------------- the rules

def decide(words: Words, hook: str = "") -> Decision:
    """Run every rule, most certain first. Later rules only see words still standing."""
    decision = Decision()
    _find_hook(words, hook, decision)
    _stutters(words, decision)
    _takes(words, decision)
    _sign_off(words, decision)
    _fillers(words, decision)
    _loose_ends(words, decision)
    if decision.hook is None:
        decision.hook = _opening_line(attempts(words, decision.cut))
    return decision


def _opening_line(lines: Sequence[Attempt]) -> Optional[Tuple[int, int]]:
    """With no hook named, the first line that stays is the hook: up to its full stop, or three breaths."""
    first = next((index for index, line in enumerate(lines) if len(line) >= 3), None)
    if first is None:
        return None
    last = next((line for line in lines[first:first + 3] if line.finished), lines[first])
    return lines[first].first, last.last


def _find_hook(words: Words, hook: str, decision: Decision) -> None:
    """The last finished take of the line the person named. Nothing may cut it."""
    wanted = [plain(word) for word in hook.split() if plain(word)]
    if not wanted:
        return
    lines, options = attempts(words), []  # type: List[Attempt], List[Tuple[float, Attempt, Attempt]]
    for index, head in enumerate(lines):
        tokens: List[str] = []
        for tail in lines[index: index + 4]:
            tokens += tail.tokens
            options.append((likeness(wanted, tokens), head, tail))
            if len(tokens) > len(wanted) * 1.6:
                break
    best = max((option[0] for option in options), default=0.0)
    if best < 0.55:
        decision.hook_note = f"I could not find the hook “{hook}” in this recording."
        return
    _, head, tail = [option for option in options if option[0] >= max(0.55, best - 0.08)][-1]
    decision.hook = (head.first, tail.last)
    decision.protected = set(range(head.first, tail.last + 1))
    if best < 0.8:
        decision.hook_note = f"The closest match to your hook is “{quote(words, head.first, tail.last)}”."


def _stutters(words: Words, decision: Decision) -> None:
    """'and then and then we', said without a pause: the first copy goes."""
    tokens = [plain(word["text"]) for word in words]
    index = 0
    while index < len(tokens):
        index = _chant(tokens, index) or index
        for size in range(8, 0, -1):
            a, b = tokens[index:index + size], tokens[index + size:index + 2 * size]
            if len(b) < size or not all(x and y and same(x, y) for x, y in zip(a, b)):
                continue
            if any(ends_sentence(words[i]["text"]) or words[i + 1]["start"] - words[i]["end"] >= PAUSE for i in range(index, index + 2 * size - 1)):
                continue                                               # separate takes, judged below
            if size == 1 and a[0] in DOUBLED_ON_PURPOSE:
                continue
            decision.drop(Verdict(index, index + size - 1, "stutter", f"said twice in a row: “{quote(words, index, index + size - 1)}”",
                                  sure=size > 1 or a[0] in LITTLE))
            index += size - 1
            break
        index += 1


def _chant(tokens: Sequence[str], index: int) -> int:
    """'better and better and better' is a figure of speech, not a stammer. Returns where it ends, or 0."""
    word, end = tokens[index], index
    while end + 2 < len(tokens) and tokens[end + 1] in CONNECTORS and tokens[end + 1] == tokens[index + 1] and same(tokens[end + 2], word):
        end += 2
    return end if end - index >= 4 else 0


def _takes(words: Words, decision: Decision) -> None:
    """Compare every attempt with what follows it, and keep the last complete one."""
    lines = attempts(words, decision.cut)
    for line in lines:
        said = " ".join(line.tokens)
        line.aside = "strong" if STRONG_ONLY.match(said) else "weak" if WEAK_ONLY.match(said) else ""
    speech = [line for line in lines if not line.aside]
    asides = [line for line in lines if line.aside]
    gone: List[Attempt] = []
    retaken: List[Tuple[Attempt, Attempt]] = []
    passages: List[Tuple[Attempt, List[Attempt]]] = []

    for index, line in enumerate(speech):
        for ahead in range(index + 1, min(len(speech), index + 1 + FAR_ATTEMPTS)):
            later = speech[ahead]
            distance = later.start - line.end
            if distance > FAR:
                break
            near = distance <= NEAR and ahead - index <= NEAR_ATTEMPTS
            if not near and len(line) < 5:
                break
            between = speech[index + 1:ahead]
            cue = next((a for a in asides if line.last < a.first < later.first), None)
            verdict = _compare(words, line, speech[ahead:ahead + 5], cue, adjacent=ahead == index + 1)
            if not verdict:
                continue
            if verdict.kind != "doubt" and near and _goes_back(between, later, asides):
                passages.append((later, between))
            elif verdict.kind != "doubt" and not _all_retaken(between, gone, speech[ahead:]):
                # Something new sits between the two: a callback, not a retake, or a line redone out of order.
                if len(line) >= 4:
                    decision.doubt(line.first, line.last, f"“{quote(words, line.first, line.last)}” comes back {distance:.0f} s later. A second take, or on purpose?")
                break
            if verdict.kind == "doubt":
                decision.doubt(verdict.first, verdict.last, verdict.why)
            elif decision.drop(verdict):
                retaken.append((line, later))
                if verdict.first == line.first:
                    gone.append(line)
            break

    for later, between in passages:
        _drop_the_rest(words, later, [line for line in between if line.first not in decision.cut], decision)
    _abandoned_retries(words, [line for line in speech if line not in gone], decision)
    for aside in asides:
        between_takes = any(before.last < aside.first < after.first for before, after in retaken)
        before_the_start = not any(line.last < aside.first and line.first not in decision.cut for line in speech)
        if between_takes or aside.aside == "strong":
            decision.drop(Verdict(aside.first, aside.last, "aside", f"talking about the recording: “{quote(words, aside.first, aside.last)}”", sure=between_takes or before_the_start))


def _goes_back(between: Sequence[Attempt], later: Attempt, asides: Sequence[Attempt]) -> bool:
    """'No, that's too long', and then a line from before once more: everything since that line belonged to the old take."""
    after = between[-1].last if between else later.first
    cue = next((a for a in asides if after < a.first and a.last < later.first), None)
    return cue is not None and "say" not in cue.tokens and (cue.aside == "strong" or len(between) <= 2)


def _drop_the_rest(words: Words, later: Attempt, lines: Sequence[Attempt], decision: Decision) -> None:
    """Lines of the old take that were not said again go as well. That loses something, so a person should look."""
    runs: List[List[Attempt]] = []
    for line in lines:
        if runs and line.first == runs[-1][-1].last + 1:
            runs[-1].append(line)
        else:
            runs.append([line])
    for run in runs:
        first, last = run[0].first, run[-1].last
        decision.drop(Verdict(first, last, "earlier take", f"said before going back to “{quote(words, later.first, later.last)}”: “{quote(words, first, last)}”", sure=False))


def _all_retaken(between: Sequence[Attempt], gone: Sequence[Attempt], rest: Sequence[Attempt]) -> bool:
    """When a passage is recorded again, every line between two takes is a take too: of a line before, or of one still to come."""
    following = [token for attempt in rest for token in attempt.tokens]
    return all(len(line) <= 2 or any(likeness(line.tokens, old.tokens) >= 0.7 for old in gone)
               or len(pairs(line.tokens, following)) / len(line) >= 0.7 for line in between)


def _compare(words: Words, line: Attempt, ahead: Sequence[Attempt], cue: Optional[Attempt], adjacent: bool) -> Optional[Verdict]:
    """Is `line` an earlier go at what starts at ahead[0]?"""
    later, said = ahead[0], quote(words, line.first, line.last)
    redo = cue is not None and cue.aside == "strong"
    stream: List[str] = []
    certain: List[bool] = []
    stops: List[int] = []
    for attempt in ahead:
        stream += attempt.tokens
        certain += attempt.certain
        stops.append(len(stream))
        if len(stream) > len(line) + 8:
            break

    # A broken-off start: everything said so far comes again, and this time it goes on.
    matched = pairs(line.tokens, stream[: len(line) + 2 + len(line) // 4], a_breaks_off=True)
    opens_alike = bool(matched) and matched[0][0] <= len(line) // 5 and matched[0][1] <= 1
    if not line.finished and opens_alike:
        share = len(matched) / len(line)
        nothing_new = matched[-1][0] == len(line) - 1 or not line.certain[-1]   # its last word comes again too, so it holds nothing extra
        goes_on = len(stream) > matched[-1][1] + 1
        if share >= 0.75 and nothing_new and goes_on and (len(line) >= 2 or line.gap_after >= 0.2 and adjacent):
            return Verdict(line.first, line.last, "false start", f"started, stopped, then said in full: “{said}”")
        if adjacent and not line.comma and len(matched) >= 2 and share >= 0.4 and line.gap_after >= 0.25:
            return Verdict(line.first, line.last, "false start", f"stopped partway, then said differently: “{said}”", sure=False)

    # Two finished goes at the same line: the later one wins.
    size = min(stops, key=lambda stop: (-round(likeness(line.tokens, stream[:stop]), 3), stop))
    alike = likeness(line.tokens, stream[:size])
    last = next(attempt for attempt, stop in zip(ahead, stops) if stop == size)
    complete = last.finished or last.gap_after >= PAUSE
    two_points = swaps_meaning(line.tokens, line.certain, stream[:size], certain[:size])
    if complete and alike >= 0.95 and adjacent and line.finished and not redo:
        rhetorical = cue is not None and "say" in " ".join(plain(w["text"]) for w in words[cue.first:cue.last + 1])
        if (len(line) <= 3 and line.gap_after < 1.0) or (rhetorical and max(line.gap_after, cue.gap_after) < 1.0):
            return Verdict(line.first, line.last, "doubt", f"“{said}” is said twice. For emphasis, or a second take?", sure=False)
    if complete and alike >= (0.5 if redo else SAME_LINE) and (redo or not two_points) and (len(line) >= 2 or alike >= 0.99):
        return Verdict(line.first, line.last, "earlier take", f"an earlier take of the same line: “{said}”", sure=alike >= 0.7)
    if complete and adjacent and len(line) >= 4 and alike >= MAYBE_SAME and (not two_points or line.gap_after >= 1.5):
        return Verdict(line.first, line.last, "doubt", f"“{said}” is close to the line after it. An earlier take, or two points?", sure=False)
    if complete and adjacent and len(line) >= 4 and line.finished and later.finished and line.gap_after >= 1.0 and likeness(line.tokens, later.tokens) >= 0.4 and _opens_like(line, later):
        return Verdict(line.first, line.last, "doubt", f"“{said}” and the line after it start the same way. Two takes in other words, or two points?", sure=False)

    # A pickup: went back a few words and carried on from there.
    if adjacent and not line.finished:
        for size in range(min(len(line) - 1, len(later) - 1, 8), 0, -1):
            tail, head = line.tokens[-size:], later.tokens[:size]
            repeated = all(same(a, b) for a, b in zip(tail[:-1], head)) and (same(tail[-1], head[-1]) or broken_off(tail[-1], head[-1]))
            if repeated and (size >= 2 or len(tail[0]) >= 4 or not line.comma and line.gap_after >= 0.25 and same(tail[0], head[0])):
                first = _index_of(words, line, len(line) - size)
                return Verdict(first, line.last, "false start", f"went back and picked up again from “{quote(words, first, line.last)}”")
    return None


def _opens_like(line: Attempt, later: Attempt) -> bool:
    """The same first two words, and not just 'you can' or 'it is': one of them has to carry meaning."""
    first_two = list(zip(line.tokens, later.tokens))[:2]
    return len(first_two) == 2 and all(same(a, b) for a, b in first_two) and any(a not in LITTLE for a, _ in first_two)


def _index_of(words: Words, line: Attempt, position: int) -> int:
    """Word index of an attempt's nth token (words with no letters have no token)."""
    seen = -1
    for index in range(line.first, line.last + 1):
        seen += bool(plain(words[index]["text"]))
        if seen == position:
            return index
    return line.last


def _abandoned_retries(words: Words, lines: Sequence[Attempt], decision: Decision) -> None:
    """A finished line, then a retry that stops partway and is never completed: the finished take is the one to keep."""
    for index, line in enumerate(lines):
        if line.finished or line.comma or len(line) < 2 or line.gap_after < PAUSE:
            continue
        for earlier in lines[max(0, index - 3):index]:
            matched = pairs(line.tokens, earlier.tokens[: len(line) + 1], a_breaks_off=True)
            copy = len(matched) == len(line) < len(earlier) and matched[0] == (0, 0)
            if copy and line.start - earlier.end < NEAR:
                decision.drop(Verdict(line.first, line.last, "false start", f"a retry that was never finished: “{quote(words, line.first, line.last)}”",
                                      sure=len(line) >= 3 and line.gap_after >= 0.8))
                break


def _sign_off(words: Words, decision: Decision) -> None:
    """'I think that was it. Cut.' at the very end, after a pause."""
    lines = attempts(words, decision.cut)
    said = [_as_heard(line) for line in lines]
    rest = [line.start - before.end for before, line in zip(lines, lines[1:])]     # rest[i] comes before lines[i + 1]
    first = len(lines)
    while first > 1 and (SIGN_OFF.match(said[first - 1]) or SOFT_ONLY.match(said[first - 1])):
        first -= 1
    while first < len(lines) and rest[first - 1] < 0.8:
        first += 1
    if any(SIGN_OFF.match(text) for text in said[first:]):
        a, b = lines[first].first, lines[-1].last
        decision.drop(Verdict(a, b, "aside", f"said to the camera at the end: “{quote(words, a, b)}”", sure=False))
    elif len(lines) > 1 and MAYBE_SIGN_OFF.match(said[-1]) and rest[-1] >= 1.0:
        a, b = lines[-1].first, lines[-1].last
        decision.doubt(a, b, f"“{quote(words, a, b)}” is the last thing you say. To your audience, or to the camera?")


def _as_heard(line: Attempt) -> str:
    """What was said, without the last words if those were hardly heard: they may be any word."""
    sure = max((n for n, certain in enumerate(line.certain, 1) if certain), default=len(line))
    return " ".join(line.tokens[:sure])


def _fillers(words: Words, decision: Decision) -> None:
    """'Um' beside a pause can go without a trace; one inside flowing speech cannot, so it stays."""
    standing = [i for i in range(len(words)) if i not in decision.cut]
    for position, index in enumerate(standing):
        if plain(words[index]["text"]) not in FILLERS:
            continue
        before = words[index]["start"] - words[standing[position - 1]]["end"] if position else 9.0
        after = words[standing[position + 1]]["start"] - words[index]["end"] if position + 1 < len(standing) else 9.0
        if max(before, after) >= 0.2 and min(before, after) >= 0.03:
            decision.drop(Verdict(index, index, "filler", f"filler: “{words[index]['text']}”"))


def _loose_ends(words: Words, decision: Decision) -> None:
    """Short unfinished scraps that nothing explains, and stray 'okay's, are for a person to judge."""
    lines = attempts(words, decision.cut)
    for index, line in enumerate(lines):
        before = line.start - lines[index - 1].end if index else 9.0
        if decision.hook and decision.hook[0] <= line.first <= decision.hook[1]:
            continue
        said = quote(words, line.first, line.last)
        beside_cut = (line.first - 1) in decision.cut or (line.last + 1) in decision.cut
        following = words[lines[index + 1].first]["text"] if index + 1 < len(lines) else "A"
        answers = index > 0 and words[lines[index - 1].last]["text"].endswith("?") and before < 1.5
        if SOFT_ONLY.match(" ".join(line.tokens)) and not answers:
            apart = before >= (0.3 if (line.first - 1) in decision.cut else PAUSE) and line.gap_after >= 0.3     # said right after a line that stays, it belongs to that line
            if beside_cut and apart:
                before_the_start = index == 0 and line.gap_after >= 1.0
                decision.drop(Verdict(line.first, line.last, "aside", f"muttered {'before you start' if before_the_start else 'between takes'}: “{said}”", sure=before_the_start))
            elif min(before, line.gap_after) >= 1.0:
                decision.doubt(line.first, line.last, f"“{said}” stands on its own. Part of the video?")
        elif not line.finished and not line.comma and len(line) <= 6 and line.gap_after >= 1.0 and following[:1].isupper():
            decision.doubt(line.first, line.last, f"“{said}” sounds unfinished.")
