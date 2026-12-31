"""Turns one beat into one HyperFrames composition, for one format.

The storyboard still and the finished clip come from this same page, so what the person approves is
what gets rendered. Each kind of visual also states, in plain words, what moves.
"""
from __future__ import annotations

import html
import json
import unicodedata
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .core import FORMATS, SKILL, Problem
from .style import contrast, css as style_css

PAGE = SKILL / "scenes"
Box = Tuple[float, float, float, float]                       # x, y, width, height
COLUMN = 4 / 5                                                # the narrowest shape a speaker is shown in, as width to height


@dataclass(frozen=True)
class Look:
    """Where things may go in one format. The short numbers keep clear of the buttons TikTok, Reels and Shorts draw on top."""
    name: str
    width: int
    height: int
    safe: Box
    caption_bottom: int
    caption_width: int
    caption_size: int
    text: int                                                 # everyday type size
    seam: int                                                 # vertical: graphics sit above this line and the speaker below it

    @property
    def tall(self) -> bool:
        return self.height > self.width

    @property
    def full(self) -> Box:
        return 0, 0, self.width, self.height


# Capitals stand on their line, small letters hang below it. Where a look sets its headlines in small letters, masks, strips and highlights
# reach down to the end of their tails. A look in capitals gets nothing extra, so the clips it already has stay valid.
SMALL_LETTERS = """.head .mask{padding-bottom:.17em;margin-bottom:-.17em}
.head .em>i{top:.08em;bottom:var(--tail,.02em)}
.head.strips .mask{padding-bottom:.17em;margin-bottom:-.01em}
.head.strips .em>i{top:0;bottom:-.14em}
.who .mask.head{padding-bottom:.16em}
.head.rows{line-height:1.08}
"""
TAILS = frozenset("gjpqyQ,;" "\u0323\u0326\u0327\u0328" "друфцщџДЦЩ" "βγζημξρςφχψ")     # what hangs below the line, once accents are taken off their letters

LOOKS = {
    "long": Look("long", FORMATS["long"]["width"], FORMATS["long"]["height"], (120, 100, 1680, 880), 984, 1200, 52, 44, 0),
    "short": Look("short", FORMATS["short"]["width"], FORMATS["short"]["height"], (126, 296, 654, 952), 1240, 500, 66, 50, 1060),
}


@dataclass
class Beat:
    """A beat as it plays in the current cut. Times are seconds from the beat's own start."""
    id: str
    frames: int
    fps: Fraction
    words: List[Dict[str, Any]]                               # id, text, start, end
    joins: List[float]                                        # moments inside the beat where the recording jumps
    last: bool = False                                        # the video ends with it

    @property
    def seconds(self) -> float:
        return float(self.frames / self.fps)

    def heard(self, word: Optional[str], until: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """That word; if it was trimmed away, the next one that is still there, before `until`."""
        if not word:
            return None
        return next((w for w in self.words if number(w["id"]) >= number(word) and (until is None or number(w["id"]) < number(until))), None)

    def when(self, word: Optional[str], until: Optional[str] = None) -> Optional[float]:
        heard = self.heard(word, until)
        return heard["start"] if heard else None if word else 0.0


@dataclass
class Footage:
    """A picture source: the speaker, or a B-roll clip or image. `name` is the file inside assets/."""
    name: str
    width: int
    height: int
    focus: Tuple[float, float] = (0.5, 0.4)                   # what a crop keeps in view: for the speaker, the middle of the face
    face: float = 0.0                                         # height of the face, as a share of the picture


@dataclass
class Scene:
    html: str
    settled: float                                            # when everything has arrived: the moment for the still
    moves: str
    advice: List[str]
    takes: List[Dict[str, Any]]                               # where the speaker's footage sits, for the sync check
    kind: str = ""


def home(take: Footage, look: Look) -> Box:
    """Where the speaker is while nothing else is on screen: the whole frame. An upright recording blown up to fill a wide
    frame would leave nothing but a face, so there they stand in the middle, with a blurred copy of the picture around them."""
    shape = take.width / take.height
    if look.tall or shape >= 1.2:
        return look.full
    width = 2 * round(look.height * max(shape, COLUMN) / 2)
    return (look.width - width) / 2, 0, width, look.height


# ---------------------------------------------------------------- the page being built

@dataclass
class Stage:
    beat: Beat
    look: Look
    style: Dict[str, Any]
    take: Optional[Footage]                                   # the speaker; an ad has none
    media: Optional[Footage]
    still: bool                                               # board stills show pictures where the render plays footage
    instant: bool = False                                     # everything is in place from the first frame
    body: List[str] = field(default_factory=list)
    script: List[str] = field(default_factory=list)
    said: List[str] = field(default_factory=list)
    advice: List[str] = field(default_factory=list)
    takes: List[Dict[str, Any]] = field(default_factory=list)
    settled: float = 0.0
    captions_from: Tuple[float, float] = (float("inf"), 0)    # from this moment, captions sit on this line instead
    also: str = ""                                            # a second pair of files in scenes/ this page needs, like "ads"

    # ------------------------------------------------------------ timing

    @property
    def enter(self) -> float:
        return round(min(self.style["motion"]["enter"], self.beat.seconds * 0.3), 3)

    @property
    def leave(self) -> float:
        return self.style["motion"]["leave"]

    def cue(self, at: Optional[float], room: float = 0.0) -> float:
        """A little before the word, so the eye and the ear agree, and early enough to finish."""
        latest = max(0.0, self.beat.seconds - self.enter - 0.35 - room)
        return round(min(max(0.0, (at or 0.0) - 0.08), latest), 3)

    def settle(self, moment: float) -> None:
        self.settled = max(self.settled, moment)

    def out(self) -> Optional[float]:
        """When overlays start leaving, so that the last frame is clear of them. None when the beat is too short to spend time on it,
        and at the end of the video: players stop on its last frame."""
        start = self.beat.seconds - self.leave - 1 / float(self.beat.fps)
        return round(start, 3) if start > self.settled + 0.5 and not self.beat.last else None

    # ------------------------------------------------------------ parts

    def add(self, markup: str) -> None:
        self.body.append(markup)

    def do(self, name: str, *values: Any) -> None:
        self.script.append(f"{name}({', '.join(json.dumps(round(value, 4) if isinstance(value, float) else value, ensure_ascii=False) for value in values)});")

    @property
    def home(self) -> Box:
        return home(self.take, self.look)

    def says(self, sentence: str) -> None:
        self.said.append(sentence)

    def picture(self, footage: Footage, box: Box, name: str, contain: bool = False) -> Tuple[Box, Tuple[float, float]]:
        """Footage filling a box, cropped around its focus. Returns where the whole picture lies and the focus point, in box pixels."""
        x, y, width, height = box
        fitted = place(footage, width, height, contain)
        px, py = fitted[0] + footage.focus[0] * fitted[2], fitted[1] + footage.focus[1] * fitted[3]
        origin = (min(width, max(0.0, px)), min(height, max(0.0, py)))
        spot = "left:{:.2f}px;top:{:.2f}px;width:{:.2f}px;height:{:.2f}px".format(*fitted)
        moving = Path(footage.name).suffix == ".mp4"
        source = (f'<video id="{name}" class="clip" src="assets/{footage.name}" data-start="0" data-duration="{seconds(self.beat)}" data-track-index="{len(self.body)}" muted playsinline style="{spot}"></video>'
                  if moving else f'<img id="{name}" src="assets/{footage.name}" alt="" style="{spot}">')
        self.add(f'<div class="window" id="{name}-window" style="left:{x:g}px;top:{y:g}px;width:{width:g}px;height:{height:g}px"><div class="frame" id="{name}-frame">'
                 f'<div class="shot" id="{name}-shot" style="transform-origin:{origin[0]:.2f}px {origin[1]:.2f}px">{source}</div></div></div>')
        return fitted, origin

    def speaker(self, box: Optional[Box] = None, zoom: float = 1.0, push: Optional[str] = "in", aside_at: Optional[float] = None) -> None:
        """The person talking. The framing steps closer and back at each cut inside the beat, so a jump cut looks meant.
        With `aside_at` they start at home and glide to their box at that moment."""
        full, box = self.home, box or self.home
        glides = aside_at is not None and aside_at > 0.05 and not self.instant
        if full != self.look.full and (glides or box == full):
            self.picture(Footage("around.png", self.look.width, self.look.height), self.look.full, "around")
            if glides:
                self.do("aside", "around", edges(self.look.full), edges(box), {"x": 0, "y": 0, "scale": 1}, aside_at, self.enter)
        fitted, origin = self.picture(self.take, box, "take")
        spans = [(0.0, self.beat.seconds, box, fitted, origin)]
        if glides:
            whole, arrived = place(self.take, full[2], full[3]), aside_at + self.enter
            grow = whole[2] / fitted[2]
            x, y = whole[0] - fitted[0] * grow, whole[1] - fitted[1] * grow
            self.do("aside", "take", edges(full), edges(box), {"x": round(x, 3), "y": round(y, 3), "scale": round(grow, 6)}, aside_at, self.enter)
            spans = [(0.0, aside_at, full, whole, (x + origin[0] * grow, y + origin[1] * grow)), (arrived, self.beat.seconds, box, fitted, origin)]
        slow, punch = self.style["motion"]["push"], self.style["motion"]["punch"]
        marks, closer = [0.0, *self.beat.joins, self.beat.seconds], zoom if zoom > 1 else punch
        for index, (start, end) in enumerate(zip(marks, marks[1:])):
            base = zoom if index % 2 == 0 else (closer if zoom == 1 else 1.0)
            first, last = (base, base + slow) if push == "in" else (base + slow, base) if push == "out" else (base, base)
            self.do("push", "#take-shot", first, last, start, end - start)
            for begin, stop, area, picture, centre in spans:
                if min(end, stop) > max(start, begin):
                    self.takes.append({"start": start, "end": end, "from": max(start, begin), "until": min(end, stop), "zoom": [first, last],
                                       "box": list(area), "picture": list(picture), "origin": list(centre)})

    def face(self, box: Optional[Box] = None, zoom: Optional[float] = None) -> Box:
        """Where the speaker's face is, in frame pixels, at its largest unless told otherwise."""
        x, y, width, height = box or self.home
        zoom = zoom or self.style["motion"]["punch"]
        px, py, w, h = place(self.take, width, height)
        cx, cy = px + self.take.focus[0] * w, py + self.take.focus[1] * h
        tall = self.take.face * h * zoom
        return x + cx - tall * 0.38, y + cy - tall / 2, tall * 0.76, tall

    def clear_of_face(self, height: float) -> float:
        """A bottom edge for something this tall: on the caption line, or above the head when the face is in the way."""
        look, (_, top, _, tall) = self.look, self.face()
        if top + tall < look.caption_bottom - height or not look.tall:
            return look.caption_bottom
        above = top - 26
        return above if above - height >= look.safe[1] else look.caption_bottom

    def field(self, colour: str, at: float, box: Optional[Box] = None) -> float:
        """A field of colour sweeps over the picture. Returns when type may start to land on it."""
        self.add(f'<div class="at on-{colour}" id="field" style="{css_box(box or self.look.full)}"></div>')
        self.sweep("#field", at)
        return 0.0 if self.instant else at + self.enter * 0.45

    def sweep(self, name: str, at: float) -> None:
        if not self.instant:
            self.do("wipe", name, at, "bottom" if self.look.tall else "left")

    def type(self, name: str, text: str, box: Box, most: int, *, kind: str = "head", ink: str = "ground", lines: int = 5, leading: float = 0.96, extra: str = "") -> None:
        """Type as large as its box allows. `ink` names what it stands on: a field, or the way its stressed words take colour."""
        x, y, width, height = box
        tail = ";--tail:-.09em" if kind == "head" and any(map(self.hangs, text.split("*")[1::2])) else ""
        self.add(f'<div class="at column {kind} ink-{ink}" id="{name}" style="{css_box(box)};{extra}{tail}"></div>')
        self.do("setType", f"#{name}", text, {"width": width, "height": height, "most": most, "lines": lines, "leading": self.leading(leading, text) if kind == "head" else leading})

    def leading(self, usual: float, text: str) -> float:
        """How far apart the lines of a headline stand. Small letters need more, or the tails of one line run into the next one or its highlight."""
        return max(usual, 1.12 if "*" in text else 1.06) if self.small else usual

    def hangs(self, text: str) -> bool:
        """Whether something in a headline reaches below its line."""
        return self.small and not TAILS.isdisjoint(unicodedata.normalize("NFD", text))

    @property
    def small(self) -> bool:
        return not self.style["fonts"]["headline"]["caps"]

    def arrive(self, name: str, at: float, quick: float = 1.0, still: bool = False) -> None:
        """Lines set with `type` come up one after another; then stressed words take their colour. `still`: they are simply there."""
        if still:
            self.do("marked", f"#{name} .em")
        else:
            self.do("rise", f"#{name} .mask > span", at, self.enter * quick)
            self.do("stress", f"#{name} .em", at + self.enter * 0.55)
            self.settle(at + self.enter * 1.7)

    def captions(self, wanted: bool) -> None:
        """What is being said, a few words at a time."""
        rules = self.style["captions"]
        if not wanted or not self.beat.words:
            return
        groups = caption_groups(self.beat.words, rules["words"], self.beat.seconds)
        look, data = self.look, []
        usual, (moment, moved) = self.clear_of_face(self.caption_height), self.captions_from
        for index, group in enumerate(groups):
            bottom = moved if (group["start"] + group["end"]) / 2 > moment else usual
            lines, place_in_group, markup = caption_lines(group["words"], 1 if not look.tall else 2), 0, ""
            for line in lines:
                words = []
                for word in line:
                    text = tidy(word["text"])
                    words.append(f'<b data-n="{place_in_group}">{html.escape(text.upper() if rules["caps"] else text)}</b>')
                    place_in_group += 1
                markup += f'<span class="fits">{" ".join(words)}</span>'
            self.add(f'<div class="cap {rules["look"]}" id="cap{index}" style="bottom:{look.height - bottom:g}px;font-size:{self.caption_size:g}px">{markup}</div>')
            data.append({"id": f"cap{index}", "start": group["start"], "end": group["end"], "words": [round(word["start"], 3) for word in group["words"]]})
        self.do("captions", data, look.caption_width, self.style["colours"]["support"] if rules["highlight"] else "")

    @property
    def caption_size(self) -> float:
        return round(self.look.caption_size * self.style["captions"].get("size", 1), 1)

    @property
    def caption_height(self) -> float:
        return self.caption_size * (2.4 if self.look.tall else 1.3)

    def page(self) -> str:
        colours, _ = style_css(self.style)
        name, body = f"{self.beat.id}-{self.look.name}", "\n".join([*self.body, *self.script])
        fonts = [f'{font["weight"]} 100px "{font["family"]}"' for font in self.style["fonts"].values()]
        letters = "Ag" + "".join(sorted({letter for letter in body if ord(letter) > 126}))
        motion = {"enter": self.enter, "leave": self.leave, "ease": self.style["motion"]["ease"]}
        rules, moves = ("".join((PAGE / f"{name}{kind}").read_text("utf-8") for name in names if name) for kind, names in ((".css", ("base", self.also)), (".js", ("moves", self.also))))
        return "\n".join([
            f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>{name}</title>',
            '<script src="assets/gsap.min.js"></script>',
            f"<style>{colours}\n{rules}{SMALL_LETTERS if self.small else ''}</style></head><body>",
            f'<div id="root" data-composition-id="{name}" data-start="0" data-duration="{seconds(self.beat)}" data-width="{self.look.width}" data-height="{self.look.height}" '
            f'data-fps="{rate(self.beat.fps)}" style="width:{self.look.width}px;height:{self.look.height}px">',
            *self.body, "</div>",
            f"<script>const MOTION = {json.dumps(motion)};\n{moves}",
            f"const FONTS = {json.dumps(fonts, ensure_ascii=False)}, LETTERS = {json.dumps(letters, ensure_ascii=False)};",
            # Type is measured, so it waits for its fonts. Without the two signals HyperFrames 0.10 gives up on such a page only after 45 seconds.
            "window.__hfTimelinesBuilding = true;",
            "Promise.all(FONTS.map((font) => document.fonts.load(font, LETTERS))).then(() => {", *(f"  {line}" for line in self.script),
            f"  tl.set({{}}, {{}}, {seconds(self.beat)});",
            f'  window.__timelines = window.__timelines || {{}};\n  window.__timelines["{name}"] = tl;',
            '  window.__hfTimelinesBuilding = false;\n  window.dispatchEvent(new Event("hf-timelines-built"));', "});</script></body></html>\n"])


# ---------------------------------------------------------------- geometry and text

def seconds(beat: Beat) -> str:
    return f"{beat.seconds:.6f}".rstrip("0").rstrip(".")


def rate(fps: Fraction) -> str:
    return str(fps.numerator) if fps.denominator == 1 else f"{fps.numerator}/{fps.denominator}"


def edges(box: Box) -> Dict[str, float]:
    return dict(zip(("left", "top", "width", "height"), box))


def css_box(box: Box) -> str:
    return ";".join(f"{name}:{value:g}px" for name, value in edges(box).items())


def place(footage: Footage, width: float, height: float, contain: bool = False) -> Box:
    """The whole picture's place when it covers a box with its focus as near the middle as it can be."""
    scale = (min if contain else max)(width / footage.width, height / footage.height)
    w, h = footage.width * scale, footage.height * scale
    if contain:
        return (width - w) / 2, (height - h) / 2, w, h
    x = min(0.0, max(width - w, width / 2 - footage.focus[0] * w))
    y = min(0.0, max(height - h, height * 0.42 - footage.focus[1] * h))
    return x, y, w, h


def tidy(text: str) -> str:
    """Captions read better without the full stops and commas."""
    return text.rstrip(",.;:") if not text.rstrip().endswith("...") else text


def caption_groups(words: Sequence[Dict[str, Any]], most: int, length: float) -> List[Dict[str, Any]]:
    """A few words at a time, breaking where the speaker does."""
    groups: List[List[Dict[str, Any]]] = [[]]
    for index, word in enumerate(words):
        last = words[index - 1] if index else None
        if groups[-1] and last and (len(groups[-1]) >= most or word["start"] - last["end"] >= 0.3 or last["text"].rstrip("”\"'")[-1:] in ".?!,;:"):
            groups.append([])
        groups[-1].append(word)
    for left, right in zip(groups, groups[1:]):                 # no lonely last word
        if len(right) == 1 and len(left) >= 3 and right[0]["start"] - left[-1]["end"] < 0.3 and left[-1]["text"][-1:] not in ".?!,;:":
            right.insert(0, left.pop())
    shown = []
    for index, group in enumerate(groups):
        after = groups[index + 1][0]["start"] if index + 1 < len(groups) else length
        end = after if after - group[-1]["end"] < 0.6 else group[-1]["end"] + 0.35
        shown.append({"words": group, "start": round(max(0.0, group[0]["start"] - 0.03), 3), "end": round(min(length, end - 0.03 if index + 1 < len(groups) and end == after else end), 3)})
    return shown


def caption_lines(words: Sequence[Dict[str, Any]], most: int) -> List[Sequence[Dict[str, Any]]]:
    """One line, or two of about the same length."""
    size = [len(word["text"]) + 1 for word in words]
    if most == 1 or sum(size) <= 14 or len(words) == 1:
        return [words]
    split = min(range(1, len(words)), key=lambda at: abs(sum(size[:at]) - sum(size[at:])))
    return [words[:split], words[split:]]


def number(word: str) -> int:
    """w0012 -> 12: a word's place in the recording."""
    return int(word[1:])


def spoken(stage: Stage, word: Optional[str]) -> str:
    heard = stage.beat.heard(word)
    return f" when you say “{tidy(heard['text'])}”" if heard and heard["start"] > 0.5 else ""


def plain(text: str) -> str:
    return " ".join(str(text).replace("*", "").replace("|", " ").split())


def number_of(value: Any) -> Tuple[float, int]:
    text = str(value).replace(",", "").strip()
    try:
        return float(text), len(text.partition(".")[2])
    except ValueError:
        raise Problem(f"“{value}” is not a number.", "Put the unit in prefix or suffix, like number 20 with suffix \" min\".")


# ---------------------------------------------------------------- the kinds of visual

def talk(stage: Stage, visual: Dict[str, Any]) -> None:
    zoom, push = float(visual.get("zoom", 1)), visual.get("push", "in")
    stage.speaker(zoom=zoom, push=push)
    where = "full frame" if stage.home == stage.look.full else "in front of a blurred copy of the picture"
    closer = ", framed closer" if zoom > 1 else ""
    stage.says(f"You, {where}{closer}, with a slow push {push}." if push in ("in", "out") else f"You, {where}{closer}. The camera holds still.")
    _label(stage, visual)


def title(stage: Stage, visual: Dict[str, Any]) -> None:
    over, text, look, zoom = visual.get("over", "footage"), visual["text"], stage.look, float(visual.get("zoom", 1))
    start, named = stage.cue(stage.beat.when(visual.get("at"))), f"“{plain(text)}”"
    if over == "footage" and not look.tall:
        stage.speaker(zoom=zoom)
        _big_strips(stage, text, start)
        stage.says(f"{named} is on screen from the first frame, beside you." if stage.instant else f"{named} runs in beside you, one line at a time{spoken(stage, visual.get('at'))}. You keep talking.")
    elif over == "footage":
        ready = _make_room(stage, start, "ground", visual, seam=790, zoom=zoom)
        x, y = look.safe[:2]
        stage.type("title", text, (x, y, 888 - x, 790 - y - 44), 330, extra="justify-content:flex-end")
        stage.arrive("title", ready + 0.05, still=stage.instant)
        stage.says(f"{named} is there from the first frame." if stage.instant else f"{named} rises into it, line by line.")
    else:
        stage.speaker(zoom=zoom)
        ready = _cover(stage, over, start, visual)
        stage.type("title", text, look.safe, 330 if look.tall else 460, ink=over)
        stage.arrive("title", ready, still=stage.instant)
        stage.says(f"{named} fills the frame." if stage.instant else f"{named} rises into it, as large as the frame allows.")


def words(stage: Stage, visual: Dict[str, Any]) -> None:
    """The line itself, set large, each word lighting up as it is said."""
    said, marked = stage.beat.words, {number(word) for word in visual.get("stress", [])}
    over, line = visual.get("over", "ground"), " ".join(tidy(word["text"]) if index + 1 < len(said) else word["text"] for index, word in enumerate(said))
    stage.speaker()
    stage.field(over, 0.0)
    stage.add(f'<div class="at" id="sheet" style="{css_box(stage.look.full)}">')      # the waiting words come in with the field, never before it
    stage.type("line", line, stage.look.safe, 220 if stage.look.tall else 300, ink=over, lines=6, leading=1.0)
    stage.add("</div>")
    stage.sweep("#sheet", 0.0)
    stage.do("splitWords", "#line", [index for index, word in enumerate(said) if number(word["id"]) in marked], "var(--ink)" if over == "accent" else "var(--accent)")
    stage.do("lightUp", "#line b", [round(word["start"], 3) for word in said])
    stage.settle(said[-1]["start"] + 0.2 if said else 0)
    stage.says("Your sentence fills the frame, and each word lights up as you say it.")


def bullets(stage: Stage, visual: Dict[str, Any]) -> None:
    look, items, numbered, zoom = stage.look, _items(stage, visual["items"]), bool(visual.get("numbered")), float(visual.get("zoom", 1))
    first = items[0]["when"] if items else 0.0
    opens = stage.cue(0.0 if visual.get("title") or stage.instant else first - 0.3)
    if look.tall:
        ready = _make_room(stage, opens, "ground", visual, zoom=zoom)
        x, width, top, bottom = look.safe[0], look.safe[2], look.safe[1], look.seam - 44
    else:
        split, right = 780, visual.get("side", "right") == "right"
        window = (0, 0, split, look.height) if right else (look.width - split, 0, split, look.height)
        stage.speaker(window, zoom=zoom, aside_at=opens)
        ready = 0.0 if stage.instant else opens + stage.enter * 0.5
        stage.says(f"{'You start on one side' if stage.instant else 'You glide to the ' + ('left' if right else 'right')} with a panel beside you.")
        x, width, top, bottom = (split + 100 if right else 120), look.width - split - 220, 120, 960
    if visual.get("title"):
        size = 48 if look.tall else 44
        stage.add(f'<div class="at text" id="list-title" style="left:{x}px;top:{top}px;width:{width}px;font-size:{size}px;color:var(--support)"><span class="mask" data-layout-allow-overflow><span>{html.escape(visual["title"])}</span></span></div>')
        stage.do("rise", "#list-title .mask > span", ready)
        top += size + (36 if look.tall else 52)
    each = min((bottom - top) / max(1, len(items)), 210 if look.tall else 250)
    lead = (150 if look.tall else 190) if numbered else (44 if look.tall else 54)
    for index, item in enumerate(items):
        y, high = top + index * each, each * 0.82
        at = max(ready, stage.cue(item["when"], room=0.1))
        if numbered:
            stage.add(f'<div class="at head" id="mark{index}" style="left:{x}px;top:{y:g}px;width:{lead - 30}px;height:{high:g}px;color:var(--accent);font-size:{min(each * 0.8, 150):g}px;line-height:{high:g}px">{index + 1}</div>')
            stage.do("pop", f"#mark{index}", at)
        else:
            stage.add(f'<div class="at" id="mark{index}" style="left:{x}px;top:{y + high * 0.1:g}px;width:16px;height:{high * 0.8:g}px;background:var(--accent);transform-origin:top"></div>')
            stage.do("grow", f"#mark{index}", at, 0.3, "scaleY")
        stage.type(f"item{index}", item["text"], (x + lead, y, width - lead, high), 104 if look.tall else 128, ink="tint", lines=2, leading=0.94)
        stage.arrive(f"item{index}", at + 0.05, quick=0.9)
        if index:
            stage.do("dim", f"#item{index - 1}, #mark{index - 1}", at)
    stage.do("sameSize", [f"#item{index}" for index in range(len(items))])
    names = ", ".join(f"“{plain(item['text'])}”" for item in items) or "nothing: every line it lists was trimmed"
    stage.says(f"Each item lands as you name it ({names}), and the one before it dims.")
    if len(items) > 6:
        stage.advice.append(f"{len(items)} items at once is a lot to read. Think about two beats.")


def stat(stage: Stage, visual: Dict[str, Any]) -> None:
    look, over = stage.look, visual.get("over", "accent")
    start = stage.cue(stage.beat.when(visual.get("at")), room=0.8)
    ready = _make_room(stage, start, over, visual)
    x, y, width, height = _graphic_box(look)
    value, places = number_of(visual["number"])
    before, after, digits, share = visual.get("prefix", ""), visual.get("suffix", ""), f"{value:,.{places}f}", 0.62
    stage.add(f'<div class="at head ink-{over}" id="number" style="{css_box((x, y, width, height * share))};display:flex;align-items:flex-end;white-space:pre;line-height:.8">'
              f'<span id="whole">{html.escape(before)}<span id="digits">{digits}</span>{html.escape(after)}</span></div>')
    run = min(1.4, max(0.5, stage.beat.seconds - ready - 0.9))
    stage.do("show", "#whole", ready, 0.15)
    stage.do("count", "#number", {"from": float(visual.get("from", 0)), "to": value, "places": places, "width": width, "height": height * share * 0.98}, ready, run)
    stage.type("label", visual["label"], (x, y + height * share + 40, width, height * (1 - share) - 40), 92 if look.tall else 104, kind="text", ink=over, lines=3, leading=1.12, extra="justify-content:flex-start")
    stage.arrive("label", ready + stage.enter * 0.4)
    stage.settle(ready + run + 0.1)
    stage.says(f"The number runs up to {plain(before)}{digits}{after} and “{plain(visual['label'])}” rises under it.")


def compare(stage: Stage, visual: Dict[str, Any]) -> None:
    """Two things side by side. With `value`s they become bars drawn to scale."""
    look, sides = stage.look, [visual["left"], visual["right"]]
    times = [stage.cue(stage.beat.when(sides[0].get("at"), sides[1].get("at")), room=0.5), stage.cue(stage.beat.when(sides[1].get("at")), room=0.2)]
    ready = _make_room(stage, max(0.0, times[0] - stage.enter * 0.6), "ground", visual)
    x, y, width, height = _graphic_box(look)
    values = [side.get("value") for side in sides]
    scaled, row = all(isinstance(value, (int, float)) and value > 0 for value in values), height / 2
    for index, side in enumerate(sides):
        at, top, bar = max(ready, times[index]), y + index * row, row * (0.54 if look.tall else 0.56)
        colour, ink = ("var(--ink)", "var(--ground)") if index == 0 else ("var(--accent)", "var(--accent-ink)")
        stage.add(f'<div class="at text" id="name{index}" style="left:{x}px;top:{top:g}px;font-size:{look.text}px"><span class="mask" data-layout-allow-overflow><span>{html.escape(side["name"])}</span></span></div>')
        stage.do("rise", f"#name{index} .mask > span", at)
        long, line = max(24.0, width * (values[index] / max(values)) if scaled else width), top + look.text * 1.5
        stage.add(f'<div class="at" id="bar{index}" style="{css_box((x, line, long, bar))};background:{colour};transform-origin:left"></div>')
        stage.do("grow", f"#bar{index}", at + 0.05, stage.enter * (1.5 if index == 0 else 1.0))
        inside = not scaled or long > width * 0.45
        spot = (x + 34, line, long - 68, bar) if inside else (x + long + 34, line, width - long - 34, bar)
        # A figure with tails, like "2 days", stands a little smaller and higher, so that they end inside the bar.
        leading, higher = (1.25, ";margin-top:-.095em") if stage.hangs(side["text"]) else (0.9, "")
        stage.type(f"value{index}", side["text"], spot, 180 if look.tall else 260, ink="same", lines=1 if scaled else 2, leading=leading, extra=f"color:{ink if inside else 'var(--ink)'}{higher}")
        stage.arrive(f"value{index}", at + stage.enter * 0.5)
    pair = [f"“{plain(side['name'])}: {plain(side['text'])}”" for side in sides]
    stage.says(f"{pair[0]} and {pair[1]} grow in {'as bars drawn to scale' if scaled else 'one above the other'}, each as you say it.")


def lower(stage: Stage, visual: Dict[str, Any]) -> None:
    look, name, role = stage.look, html.escape(visual["name"]), html.escape(visual.get("role", ""))
    stage.speaker(zoom=float(visual.get("zoom", 1)))
    start = 0.0 if stage.instant else stage.cue(max(0.4, stage.beat.when(visual.get("at")) or 0))
    size = 68 if look.tall else 84
    bottom = _strip_bottom(stage, size * 1.3) if look.tall else 940
    role_tag = f'<span class="mask text role" data-layout-allow-overflow><span>{role}</span></span>' if role else ""
    stage.add(f'<div class="at strips who{" row" if look.tall else ""}" id="who" style="--edge:{look.safe[0]}px;bottom:{look.height - bottom:g}px;font-size:{size}px"><span class="mask head" data-layout-allow-overflow><span>{name}</span></span>{role_tag}</div>')
    stage.do("shrink", "#who", look.safe[0] + (look.safe[2] if look.tall else 900))
    leaves = _strips_move(stage, "#who", start)
    stage.says(f"A name strip, “{plain(visual['name'])}{', ' + plain(visual['role']) if role else ''}”, runs in from the left edge{', holds, and leaves the same way' if leaves else ' and stays'}.")


def broll(stage: Stage, visual: Dict[str, Any]) -> None:
    move = visual.get("move", "in")
    if stage.media:
        stage.picture(stage.media, stage.look.full, "media", contain=visual.get("fit") == "contain")
        _drift(stage, move)
    else:
        _needed(stage, stage.look.full, visual)
    how = {"in": "slowly pushes in", "out": "slowly pulls back", "left": "drifts left", "right": "drifts right"}.get(move, "holds still")
    stage.says(f"Cuts to {visual.get('file') or 'the missing shot'} full frame, which {how} while you keep talking.")
    _label(stage, visual)


def split(stage: Stage, visual: Dict[str, Any]) -> None:
    """The speaker and something else, both on screen."""
    look, right = stage.look, visual.get("side", "right") == "right"
    if look.tall:
        media_box, take_box = (0, 0, look.width, 860), (0, 860, look.width, 1060)
    else:
        media_box, take_box = ((760, 0, 1160, look.height), (0, 0, 760, look.height)) if right else ((0, 0, 1160, look.height), (1160, 0, 760, look.height))
    opens = stage.cue(stage.beat.when(visual.get("at")))
    if look.tall:
        stage.captions_from = (0.0 if stage.instant else opens + stage.enter / 2, 900)      # on the seam between the two pictures
    if stage.media:
        stage.picture(stage.media, media_box, "media", contain=visual.get("fit") == "contain")
        _drift(stage, visual.get("move", "in"))
    else:
        _needed(stage, media_box, visual)
    stage.speaker(take_box, zoom=float(visual.get("zoom", 1)), aside_at=opens)
    stage.settle(opens + stage.enter + 0.1)
    where = "down" if look.tall else "to the left" if right else "to the right"
    shot = visual.get("file") or "the missing shot"
    stage.says(f"Starts split: {shot} {'above' if look.tall else 'beside'} you, moving slowly while you talk." if stage.instant
               else f"You glide {where}{spoken(stage, visual.get('at'))} and {shot} opens {'above' if look.tall else 'beside'} you, moving slowly while you talk.")


def custom(stage: Stage, visual: Dict[str, Any]) -> None:
    """A page fragment written for this video. It sees BEAT, tl and every helper in moves.js."""
    stage.speaker(zoom=float(visual.get("zoom", 1)))
    data = {"seconds": stage.beat.seconds, "format": stage.look.name, "width": stage.look.width, "height": stage.look.height, "safe": stage.look.safe,
            "words": [{"id": w["id"], "text": w["text"], "start": round(w["start"], 3), "end": round(w["end"], 3)} for w in stage.beat.words]}
    markup, script = _fragment(visual["markup"])
    stage.add(markup)
    stage.script.append(f"const BEAT = {json.dumps(data, ensure_ascii=False)};\n{script}")
    stage.settle(min(stage.beat.seconds - 0.1, float(visual.get("still", stage.beat.seconds * 0.7))))
    stage.says(visual["moves"])


KINDS: Dict[str, Callable[[Stage, Dict[str, Any]], None]] = {
    "talk": talk, "title": title, "words": words, "list": bullets, "stat": stat, "compare": compare, "lower": lower, "broll": broll, "split": split, "custom": custom,
}
NEEDS_MEDIA = {"broll", "split"}
OWN_WORDS = {"title", "words", "list", "stat", "compare"}       # these already put the point on screen, so captions stay off
REQUIRED = {"title": ["text"], "list": ["items"], "stat": ["number", "label"], "compare": ["left", "right"], "lower": ["name"], "broll": ["needs"], "split": ["needs"], "custom": ["page", "moves"]}


def build(beat: Beat, visual: Dict[str, Any], style: Dict[str, Any], look: str, take: Footage, media: Optional[Footage] = None, still: bool = False) -> Scene:
    """The composition for one beat in one format."""
    kind = visual["kind"]
    if kind in NEEDS_MEDIA and not media and not still:
        kind, visual = "talk", {"kind": "talk"}                  # rendering without the missing footage: show the speaker
    stage = Stage(beat, LOOKS[look], style, take, media, still, instant=visual.get("enter") == "cut")
    KINDS[kind](stage, visual)
    stage.captions(bool(visual.get("captions", style["captions"][look] and kind not in OWN_WORDS)))
    seen = [span for span in stage.takes if span["until"] - span["from"] > 0]
    jumps = sum(any(abs(span["start"] - join) < 1e-6 for span in seen) for join in beat.joins)
    if jumps and style["motion"]["punch"] > 1:
        stage.says(f"At the {'cut' if jumps == 1 else f'{jumps} cuts'} inside this beat the framing steps closer or back, so {'it looks' if jumps == 1 else 'they look'} meant.")
    settled = min(max(stage.settled, min(0.6, beat.seconds / 2)), max(0.0, beat.seconds - 1.5 / float(beat.fps)))
    return Scene(stage.page(), round(settled, 3), " ".join(stage.said), stage.advice, seen, kind)


# ---------------------------------------------------------------- shared pieces

def _graphic_box(look: Look) -> Box:
    x, y, width, height = look.safe
    return (x, y, width, look.seam - 44 - y) if look.tall else look.safe


def _colour_name(stage: Stage, colour: str) -> str:
    light = contrast(stage.style["colours"]["ground"], "#000000") > 8
    return "the accent colour" if colour == "accent" else f"a {'light' if light else 'dark'} field"


def _cover(stage: Stage, colour: str, at: float, visual: Dict[str, Any]) -> float:
    """A field over the whole picture. From when it has closed, the speaker is out of sight."""
    ready, closed = stage.field(colour, at), 0.0 if stage.instant else at + stage.enter
    for span in stage.takes:
        span["until"] = min(span["until"], closed)
    name = _colour_name(stage, colour)
    stage.says(f"Opens on {name}." if stage.instant else f"{name.capitalize()} sweeps over the picture{spoken(stage, visual.get('at'))}.")
    return ready


def _make_room(stage: Stage, at: float, colour: str, visual: Dict[str, Any], seam: int = 0, zoom: float = 1.0) -> float:
    """Room for a graphic. Wide: a field covers the picture. Tall: the speaker glides down and keeps talking below the field."""
    look = stage.look
    if not look.tall:
        stage.speaker(zoom=zoom)
        return _cover(stage, colour, at, visual)
    seam = seam or look.seam
    stage.add(f'<div class="at on-{colour}" id="field" style="{css_box((0, 0, look.width, seam))}"></div>')
    stage.speaker((0, seam, look.width, look.height - seam), zoom=zoom, aside_at=at)
    name = _colour_name(stage, colour)
    stage.says(f"Starts split, with {name} above you." if stage.instant else f"You glide down{spoken(stage, visual.get('at'))} and keep talking, while {name} opens above you.")
    return 0.0 if stage.instant else at + stage.enter * 0.5


def _items(stage: Stage, items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Items still in the cut. One whose words were all trimmed away goes with them."""
    kept = []
    for index, item in enumerate(items):
        until = next((later["at"] for later in items[index + 1:] if later.get("at")), None)
        when = stage.beat.when(item.get("at"), until)
        if when is None:
            stage.advice.append(f"“{plain(item['text'])}” left the list because its words were trimmed.")
        else:
            kept.append({**item, "when": when})
    return kept


def _big_strips(stage: Stage, text: str, start: float) -> None:
    """A headline on strips, on the roomier side of the face; under the face when neither side has room."""
    look, (left, _, wide, _) = stage.look, stage.face(zoom=1.0 + stage.style["motion"]["push"])
    x, _, width, _ = look.safe
    rooms = {"left": left - x - 40, "right": x + width - left - wide - 40}
    side = "left" if rooms["left"] >= min(520, rooms["right"]) else "right"
    room, height, lines = (rooms[side], 620, 4) if rooms[side] >= 420 else (1300, 300, 2)
    side = side if rooms[side] >= 420 else "left"
    stage.add(f'<div class="at head strips ink-ground {side}" id="title" style="--edge:{x}px;{side}:{x}px;bottom:{look.height - look.caption_bottom}px;width:{room:g}px"></div>')
    stage.do("setType", "#title", text, {"width": room - 60, "height": height, "most": 250, "lines": lines, "leading": 1.02})
    if stage.instant:
        stage.do("marked", "#title .em")
    else:
        _strips_move(stage, "#title", start, side)


def _label(stage: Stage, visual: Dict[str, Any]) -> None:
    """A small line of type on a strip, just above the captions."""
    if not visual.get("label"):
        return
    look, start = stage.look, stage.cue(stage.beat.when(visual.get("at")))
    height, most, width = (150, 64, look.safe[2]) if look.tall else (120, 60, 900)
    stage.add(f'<div class="at head strips ink-ground" id="label" style="--edge:{look.safe[0]}px;left:{look.safe[0]}px;bottom:{look.height - _strip_bottom(stage, 90):g}px;width:{width}px"></div>')
    stage.do("setType", "#label", visual["label"], {"width": width - 60, "height": height, "most": most, "lines": 2, "leading": 1.02})
    _strips_move(stage, "#label", start)
    stage.says(f"A small label, “{plain(visual['label'])}”, slides in{spoken(stage, visual.get('at'))}.")


def _strip_bottom(stage: Stage, height: float) -> float:
    """Room for a strip that touches neither the face nor the captions."""
    look = stage.look
    if not stage.style["captions"][look.name]:
        return stage.clear_of_face(height)
    line = stage.clear_of_face(stage.caption_height)
    if line < look.caption_bottom:                               # captions went above the head, so the usual line is free
        return look.caption_bottom
    return line - stage.caption_height - 14


def _strips_move(stage: Stage, name: str, start: float, side: str = "left") -> bool:
    """Strips run in and, when the beat is long enough, out again. Returns whether they leave."""
    stage.do("strips", name, start, stage.enter)
    stage.settle(start + stage.enter * 1.7 + 0.35)
    out = stage.out()
    if out is not None:
        stage.do("unwipe", f"{name} .mask", out, side)
    return out is not None


def _drift(stage: Stage, move: str) -> None:
    amount = 0.07
    if move in ("in", "out"):
        stage.do("push", "#media-shot", *((1.0, 1 + amount) if move == "in" else (1 + amount, 1.0)), 0, stage.beat.seconds)
    elif move in ("left", "right"):
        far = 3.2 if move == "left" else -3.2
        stage.do("slide", "#media-shot", {"scale": 1 + amount, "xPercent": far}, {"scale": 1 + amount, "xPercent": -far}, 0, stage.beat.seconds, "none")


def _needed(stage: Stage, box: Box, visual: Dict[str, Any]) -> None:
    size = 40 if stage.look.tall else 38
    stage.add(f'<div class="at" style="{css_box(box)}"><div class="needed text" style="font-size:{size}px"><b>Footage needed</b><span>{html.escape(visual["needs"])}</span></div></div>')


def _fragment(text: str) -> Tuple[str, str]:
    """Split a custom page fragment into its markup and its script."""
    markup, script, rest = "", "", text
    while "<script>" in rest:
        before, _, after = rest.partition("<script>")
        code, closed, rest = after.partition("</script>")
        if not closed:
            raise Problem("A custom scene has a <script> that never closes.")
        markup, script = markup + before, script + code
    return markup + rest, script
