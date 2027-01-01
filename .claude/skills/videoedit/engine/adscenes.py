"""What an ad shows: one beat of pictures and type as one HyperFrames page, for one format.

It stands on the same stage as the scenes for recordings (scenes.py), but nobody is talking here: pictures and a few words
carry it. A picture is shown the way it was made. A photo fills its room; a product that was cut out, or shot on one plain
colour, is shown whole on that colour. Type finds an ink that can be read on whatever it stands on, whatever the brand's colours.
"""
from __future__ import annotations

import html
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .pictures import SOFT, Facts, together
from .scenes import LOOKS, Beat, Box, Footage, Look, Scene, Stage, _fragment, css_box, plain
from .style import contrast

EARLY = 0.002                                                 # a change of picture lands this much before its frame, so rounding can never make it a frame late
FOCUS = (0.5, 0.4)                                            # what a crop keeps when nobody says: heads are above the middle
UNDER = 1600.0                                                # tall: from here down lies the app's own text, so a product stands above it
Picture = Tuple[Path, Facts]
Use = Tuple[Path, int, bool]                                  # an original, how wide a copy the page needs, and whether it is cut out of its plain colour


@dataclass(frozen=True)
class Field:
    """A colour, and what can be read on it."""
    colour: str
    ink: str
    mark: str                                                 # the block behind a stressed word, a price or an address
    mark_ink: str

    @property
    def css(self) -> str:
        return f"--field:{self.colour};--on:{self.ink};--mark:{self.mark};--mark-ink:{self.mark_ink}"


def field_of(style: Dict[str, Any], name: str) -> Field:
    """`name` is one of the look's colours, or a colour of its own, like #ffffff."""
    colours = style["colours"]
    colour = colours.get(name, name)
    ink = colours["accent_ink"] if colour == colours["accent"] else _clearest(colour, (colours["ink"], colours["ground"]))
    if contrast(ink, colour) < 3:
        ink = _clearest(colour, ("#000000", "#ffffff"))
    mark = next((colours[one] for one in ("accent", "ground", "ink", "support") if contrast(colours[one], colour) >= 2.6), ink)
    return Field(colour, ink, mark, _ink_on(colours, mark))


def _clearest(behind: str, options: Sequence[str]) -> str:
    return max(options, key=lambda one: contrast(one, behind))


def _ink_on(colours: Dict[str, str], mark: str) -> str:
    return colours["accent_ink"] if mark == colours["accent"] else _clearest(mark, (colours["ink"], colours["ground"], "#000000", "#ffffff"))


@dataclass
class AdStage(Stage):
    pictures: Dict[str, Picture] = field(default_factory=dict)              # the person's pictures, by the name the plan gives them
    uses: Dict[str, Use] = field(default_factory=dict)                      # by the file's name in assets/
    pulses: Sequence[float] = ()                                            # when the music has a beat while this scene is up, in its own seconds

    def copy(self, path: Path, facts: Facts, width: float, free: bool = False) -> str:
        """The name, inside assets/, of a copy wide enough for this."""
        name = f"pic{len(self.uses) + 1}.{'png' if facts.clear or facts.ground else 'jpg'}"
        self.uses[name] = (path, min(facts.width, max(20, math.ceil(width / 20) * 20)), free)
        if width > facts.width * SOFT:
            what = f"The product in {path.name}" if facts.clear or facts.ground else path.name
            self.advice.append(f"{what} is only {facts.width}×{facts.height}, so it looks soft at {self.shape}. A bigger version would be sharper.")
        return name

    def shot(self, file: str, box: Box, name: str, focus: Sequence[float] = FOCUS, contain: bool = False, grow: float = 1.0, free: bool = False) -> Box:
        """One of their pictures in a box. Returns where the whole picture lies in it."""
        path, facts = self.pictures[file]
        scale = (min if contain else max)(box[2] / facts.width, box[3] / facts.height)
        fitted, _ = self.picture(Footage(self.copy(path, facts, facts.width * scale * grow, free), facts.width, facts.height, (float(focus[0]), float(focus[1]))), box, name, contain)
        seen = min(1.0, box[2] / fitted[2]) * min(1.0, box[3] / fitted[3])
        if not contain and seen < 0.45:
            self.advice.append(f"Only {seen:.0%} of {path.name} is in view at {self.shape}. Check that the part that matters is there.")
        return fitted

    @property
    def shape(self) -> str:
        return "9:16" if self.look.tall else "16:9"

    def layer(self, colour: Field, box: Box, name: str) -> None:
        self.add(f'<div class="at on-own" id="{name}" style="{css_box(box)};{colour.css}"></div>')

    def come(self, name: str, at: float) -> None:
        """Type set with setType comes up line by line. In a scene that is simply there, only its stressed words still take their colour."""
        if self.instant:
            half = self.enter * 0.4                                         # the colour is halfway, and at its quickest, on the beat
            coloured = next((beat - half for beat in self.pulses if beat > half), 0.35)
        else:
            self.do("come", f"#{name} .mask > span", at, self.enter)
            coloured = at + self.enter * 0.55
        self.do("stress", f"#{name} .em", coloured)
        self.settle(coloured + self.enter * 1.15)

    def in_time(self, count: int) -> bool:
        """Whether this many things can come one by one on the beats of the music, and still be there for a while."""
        return 1 < count <= len(self.pulses) + 1 and self.pulses[count - 2] <= self.beat.seconds * 0.55

    def joins(self, index: int, count: int, usual: float) -> float:
        """When the next of several things comes: on the next beat of the music, or `usual` seconds after the last when it doesn't lead."""
        if not index or not self.in_time(count):
            return index * usual
        fps = float(self.beat.fps)
        return round(round(self.pulses[index - 1] * fps) / fps - EARLY, 4)


# ---------------------------------------------------------------- shared pieces

def _whole(facts: Facts, visual: Dict[str, Any]) -> bool:
    """Whether a picture is shown whole instead of filling its room."""
    return visual.get("fit", "whole" if facts.clear or facts.ground else "fill") == "whole"


def _behind(stage: AdStage, facts: Facts, visual: Dict[str, Any]) -> Field:
    """What a picture that is shown whole stands on: its own plain colour, or the look's colour that sets it off best."""
    if visual.get("behind") or facts.ground:
        return field_of(stage.style, visual.get("behind") or facts.ground)
    colours = stage.style["colours"]
    apart = lambda name: abs(math.log((_light(colours[name]) + 0.05) / (facts.light + 0.05)))
    return field_of(stage.style, next((name for name in ("accent", "ink", "support", "ground") if apart(name) > 0.8), max(("accent", "ink", "support", "ground"), key=apart)))


def _light(colour: str) -> float:
    return contrast(colour, "#000000") * 0.05 - 0.05


def _kept(text: str) -> str:
    """An amount and its unit stay on one line: 240 g, 60 cm, 29 €."""
    return re.sub(r"(?<=\d) (?=(?:[^\W\d_]{1,3}|[%€$£])(?:\W|$))", "\u00a0", text)


def _halves(look: Look, visual: Dict[str, Any], share: float = 0.49, seam: int = 806) -> Tuple[Box, Box, str]:
    """Room for type, room for a picture beside it, and the side the picture comes in from. Tall: the picture goes below, down to the edge."""
    if look.tall:
        # From 840 pixels down the apps have their buttons along the right side, so a room that reaches them is narrower.
        width = 762 if seam - 56 <= 840 else look.safe[2]
        return (look.safe[0], look.safe[1] + 16, width, seam - look.safe[1] - 72), (0, seam, look.width, look.height - seam), "bottom"
    wide, gap = round(look.width * share), 84
    if visual.get("side") == "left":
        return (wide + gap, look.safe[1], look.safe[0] + look.safe[2] - wide - gap, look.safe[3]), (0, 0, wide, look.height), "left"
    return (look.safe[0], look.safe[1], look.width - wide - gap - look.safe[0], look.safe[3]), (look.width - wide, 0, wide, look.height), "right"


def _beside(stage: AdStage, visual: Dict[str, Any], box: Box, side: str, name: str = "media") -> str:
    """A picture in its part of the frame. Returns what it does, in words."""
    file, (x, y, width, height) = visual.get("file", ""), box
    if file not in stage.pictures:
        _needed(stage, box, visual)
        return ""
    path, facts = stage.pictures[file]
    push = stage.style["motion"]["push"]
    if _whole(facts, visual):
        room, box = _above(stage.look, box), _above(stage.look, box, 24)
        stage.add(f'<div class="fill" id="{name}-side">')
        stage.layer(_behind(stage, facts, visual), box, f"{name}-field")
        edge = (24 if facts.ground else 90, 10 if facts.ground else 60)            # a product on a plain colour brings some room of its own
        inner = (room[0] + edge[0], room[1] + edge[1], room[2] - 2 * edge[0], room[3] - 2 * edge[1])
        stage.shot(file, inner, name, visual.get("focus", (0.5, 0.5)), contain=True)
        stage.add("</div>")
        stage.do("push", f"#{name}-shot", 1 - push, 1.0, 0, stage.beat.seconds)
        if stage.instant:
            return "The product keeps growing slowly towards you."
        stage.do("unveil", f"#{name}-side", box, side, 0, stage.enter)             # one clip for both, so the product never shows beside its colour
        stage.do("land", f"#{name}-window", 0, stage.enter * 1.4)
        stage.settle(stage.enter * 1.5)
        return f"Its colour sweeps in {'from below' if side == 'bottom' else f'from the {side}'}, the product lands on it and keeps growing slowly."
    stage.shot(file, box, name, visual.get("focus", FOCUS), grow=1 + push)
    stage.do("push", f"#{name}-shot", 1.0, 1 + push, 0, stage.beat.seconds)
    if stage.instant:
        return "The photo keeps moving slowly closer."
    stage.do("unveil", f"#{name}-window", (0, 0, width, height), side, 0, stage.enter)
    stage.settle(stage.enter)
    return f"The photo sweeps in {'from below' if side == 'bottom' else f'from the {side}'} and keeps moving slowly closer."


def _needed(stage: AdStage, box: Box, visual: Dict[str, Any]) -> None:
    stage.add(f'<div class="at" style="{css_box(box)}"><div class="needed text" style="font-size:40px"><b>Picture needed</b><span style="max-width:15em">{html.escape(str(visual.get("needs") or visual.get("file") or ""))}</span></div></div>')


def _type(stage: AdStage, visual: Dict[str, Any], box: Box, on: Field, at: float, *, middle: str = "", room: float = 0.0, most: int = 0, lines: int = 5, align: str = "center") -> None:
    """A headline with a small line under it. `middle` is markup that goes between them and takes `room` pixels."""
    x, y, width, height = box
    text, note, gap = visual.get("text", ""), visual.get("note", ""), 26 if stage.look.tall else 30
    small = min(150.0, height * 0.3) if note else 0.0
    stage.add(f'<div class="at stack ink-own" id="type" style="{css_box(box)};{on.css};gap:{gap}px;justify-content:{align}">'
              + ('<div class="head" id="title"></div>' if text else "") + middle + ('<div class="text" id="note"></div>' if note else "") + "</div>")
    if text:
        left = height - room - small - gap * (bool(note) + bool(middle))
        stage.do("headline", "#title", text, {"width": width, "height": left, "most": most or (200 if stage.look.tall else 240), "lines": lines, "leading": stage.leading(0.96, text)})
        stage.come("title", at)
    if note:
        stage.do("setType", "#note", note, {"width": width, "height": small, "most": 54, "least": 26, "lines": 3, "leading": 1.2})


def _note(stage: AdStage, visual: Dict[str, Any], at: float) -> None:
    """The small line follows the rest."""
    if visual.get("note") and not stage.instant:
        stage.do("rise", "#note .mask > span", at, stage.enter * 0.9)
        stage.settle(at + stage.enter)


def _lines(visual: Dict[str, Any], how: str) -> str:
    return f"“{plain(visual['text'])}” {how}." if visual.get("text") else ""


def _above(look: Look, box: Box, more: float = 0.0) -> Box:
    """The part of a box where a product is seen. Tall: the lowest part of the screen lies under the app's own text, so the product stands above it.
    The product's own colour ends a little (`more`) below that, and the scene's colour closes the picture off."""
    return (*box[:3], min(box[3], UNDER + more - box[1])) if look.tall else box


def _room(stage: AdStage, visual: Dict[str, Any]) -> Box:
    """Where a picture that is shown whole stands: beside the headline's strips, or below them, so they don't cover it."""
    if stage.look.tall:
        return (60, 800, 960, 800) if visual.get("text") else (50, 250, 980, 1130)
    return (830, 40, 1050, 1000) if visual.get("text") else (200, 40, 1520, 1000)


def _strips(stage: AdStage, visual: Dict[str, Any], at: float, fields: Sequence[Field] = ()) -> None:
    """A headline over a photo. Each line sits on its own strip, so it can be read on any picture.
    `fields` are the colours it lies on when the pictures are shown whole: a stressed word in the same colour would look like a hole."""
    if not visual.get("text"):
        return
    look, on, colours, whole = stage.look, field_of(stage.style, visual.get("on", "ground")), stage.style["colours"], bool(fields)
    under = [field.colour for field in fields]
    if on.mark in under:
        mark = next((colours[one] for one in ("support", "ink", "accent") if colours[one] not in under and contrast(colours[one], on.colour) >= 2.6), on.mark)
        on = Field(on.colour, on.ink, mark, _ink_on(colours, mark))
    x, y, width, height = look.safe
    top = visual.get("at", "top" if whole and look.tall else "bottom") == "top"
    width = 762 if look.tall and top else width if look.tall else 800 if whole else 1240
    spot = f"top:{y}px" if top else f"bottom:{look.height - y - height + 12}px"
    stage.add(f'<div class="at stack strips-on ink-own" id="type" style="left:{x}px;width:{width}px;{spot};{on.css};--edge:{x}px"><div class="head strips own" id="title"></div>'
              + (f'<div class="text strips own small" id="note" style="--field:{on.mark};color:{on.mark_ink}"></div>' if visual.get("note") else "") + "</div>")
    stage.do("headline", "#title", visual["text"], {"width": width - 70, "height": 430 if look.tall else 420, "most": 170 if look.tall else 200, "lines": 4 if look.tall else 3, "leading": 1.02})
    if visual.get("note"):
        stage.do("setType", "#note", visual["note"], {"width": width - 90, "height": 130, "most": 50, "least": 26, "lines": 2, "leading": 1.2})
    if stage.instant:
        stage.come("title", 0)
    else:
        stage.do("strips", "#title", at, stage.enter)
        stage.settle(at + stage.enter * 1.7 + 0.2)
        if visual.get("note"):
            stage.do("strips", "#note", at + stage.enter * 0.7, stage.enter)
            stage.settle(at + stage.enter * 2.2)
    stage.says(_lines(visual, "is there from the first frame" if stage.instant else "runs in on strips, line by line"))


# ---------------------------------------------------------------- the scenes

def photo(stage: AdStage, visual: Dict[str, Any]) -> None:
    """One picture over the whole frame, with an optional line on it."""
    file, look = visual.get("file", ""), stage.look
    fields = [_behind(stage, stage.pictures[file][1], visual)] if file in stage.pictures and _whole(stage.pictures[file][1], visual) else []
    if file not in stage.pictures:
        _needed(stage, look.full, visual)
    elif fields:
        stage.layer(fields[0], look.full, "media-field")
        stage.shot(file, _room(stage, visual), "media", contain=True)
        stage.do("push", "#media-shot", 0.93, 1.0, 0, stage.beat.seconds)
        stage.says("The picture stands on its own colour and slowly comes closer.")
    else:
        fitted = stage.shot(file, look.full, "media", visual.get("focus", FOCUS), grow=1.08)
        _move(stage, visual, fitted)
    _strips(stage, visual, 0.12, fields)


def _move(stage: AdStage, visual: Dict[str, Any], fitted: Box) -> None:
    """Something always moves, or a photo looks like a slide. A photo much wider than the frame pans, so more of it is seen."""
    spare, seconds = fitted[2] - stage.look.width, stage.beat.seconds
    move = visual.get("move") or ("pan" if spare > stage.look.width * 0.25 else ("in", "out")[int(stage.beat.id[1:] or 0) % 2] if stage.beat.id[1:].isdigit() else "in")
    if move == "pan" and spare > 0:
        reach = stage.look.width * 0.12
        stage.do("slide", "#media-shot", {"x": min(-fitted[0], reach)}, {"x": -min(spare + fitted[0], reach)}, 0, seconds, "none")
        stage.says("The camera pans slowly across the photo.")
    elif move in ("left", "right"):
        far = 3.2 if move == "left" else -3.2
        stage.do("slide", "#media-shot", {"scale": 1.08, "xPercent": far}, {"scale": 1.08, "xPercent": -far}, 0, seconds, "none")
        stage.says(f"The photo drifts slowly to the {move}.")
    elif move != "none":
        stage.do("push", "#media-shot", *((1.08, 1.0) if move == "out" else (1.0, 1.08)), 0, seconds)
        stage.says("The camera slowly backs away from the photo." if move == "out" else "The camera slowly moves in on the photo.")


def product(stage: AdStage, visual: Dict[str, Any]) -> None:
    """A picture beside the type, or below it."""
    room, box, side = _halves(stage.look, visual)
    on = field_of(stage.style, visual.get("field", "ground"))
    stage.layer(on, stage.look.full, "back")
    said = _beside(stage, visual, box, side)
    _type(stage, visual, room, on, 0.0)
    _note(stage, visual, stage.enter * 0.7)
    if visual.get("tag"):
        spot = f"left:{stage.look.safe[0]}px;top:{stage.look.safe[1] + stage.look.safe[3] - 130}px" if stage.look.tall else f"{'left' if side == 'left' else 'right'}:70px;bottom:{stage.look.height - stage.look.safe[1] - stage.look.safe[3]}px"
        stage.add(f'<div class="at head tag" id="tag" style="{spot};background:{on.mark};color:{on.mark_ink}">{html.escape(plain(visual["tag"]))}</div>')
        stage.do("centre", "#tag")
        stage.do("fit", "#tag", {"width": 420, "height": 130, "most": 100})
        if not stage.instant:
            stage.do("slam", "#tag", stage.enter * 1.6, stage.enter * 0.8)
            stage.settle(stage.enter * 2.5)
    stage.says(" ".join(filter(None, (said, _lines(visual, "is there from the first frame" if stage.instant else "comes up line by line"), f"“{plain(visual['tag'])}” drops in." if visual.get("tag") and not stage.instant else ""))))


def photos(stage: AdStage, visual: Dict[str, Any]) -> None:
    """Several pictures: one after another over the whole frame, or together in a grid."""
    files = [file for file in visual.get("files", []) if file in stage.pictures]
    if len(files) < len(visual.get("files", [])) or not files:
        _needed(stage, stage.look.full, {"needs": visual.get("needs") or ", ".join(file for file in visual.get("files", []) if file not in stage.pictures)})
        return _strips(stage, visual, 0.12)
    if visual.get("how", "cuts") == "pair":
        apart = _pairs(stage, visual, files)
        if not apart:
            return _pair(stage, visual, files)
        stage.advice.append(apart)
    if visual.get("how", "cuts") != "cuts":
        return _grid(stage, visual, files)
    look, frames, fps, times = stage.look, stage.beat.frames, float(stage.beat.fps), []
    starts = [round(index * frames / len(files)) for index in range(len(files))]
    beats = [0, *(min((round(pulse * fps) for pulse in stage.pulses), key=lambda one: abs(one - start), default=0) for start in starts[1:])]
    starts = beats if len(set(beats)) == len(files) else starts                           # with music whose speed is known, they change on its beats
    for index, file in enumerate(files):
        facts = stage.pictures[file][1]
        stage.add(f'<div class="fill turn" id="turn{index}">')
        if _whole(facts, visual):
            stage.layer(_behind(stage, facts, visual), look.full, f"shot{index}-field")
            stage.shot(file, _room(stage, visual), f"shot{index}", contain=True)
        else:
            stage.shot(file, look.full, f"shot{index}", visual.get("focus", FOCUS), grow=1.08)
        stage.add("</div>")
        first, until = [*starts, frames][index:index + 2]
        times.append(max(0.0, round(first / fps - EARLY, 4)))
        stage.do("push", f"#shot{index}-shot", *((1.0, 1.07) if not _whole(facts, visual) else (0.94, 1.0)), times[-1], (until - first) / fps + 0.05)
    stage.do("turns", ".turn", times)
    stage.settle(times[-1] + min(0.1, 0.5 * frames / len(files) / fps))
    stage.says(f"{len(files)} pictures follow each other{', changing on the beat of the music' if starts is beats else f', {frames / fps / len(files):.1f} s each'}, every one moving a little closer.")
    shown = [stage.pictures[file][1] for file in files]
    _strips(stage, visual, 0.12, [_behind(stage, facts, visual) for facts in shown] if all(_whole(facts, visual) for facts in shown) else [])


def _grid(stage: AdStage, visual: Dict[str, Any], files: List[str]) -> None:
    look, on = stage.look, field_of(stage.style, visual.get("field", "ground"))
    stage.layer(on, look.full, "back")
    room, area, _ = _halves(look, visual, 0.6) if visual.get("text") else ((0, 0, 0, 0), look.full, "")
    shown = [stage.pictures[file][1] for file in files]
    whole = all(_whole(facts, visual) for facts in shown)
    seen, area = (_above(look, area), _above(look, area, 24)) if whole else (area, area)
    cells, gap, step = _cells(seen, shown), 12, min(0.2, stage.beat.seconds * 0.35 / len(files))
    for index, (file, (x, y, width, height)) in enumerate(zip(files, cells)):
        facts, name = stage.pictures[file][1], f"cell{index}"
        last = y + height > seen[1] + seen[3] - 1
        box = (x + gap / 2 * (x > area[0]), y + gap / 2 * (y > area[1]), width - gap / 2 * ((x > area[0]) + (x + width < area[0] + area[2] - 1)), height - gap / 2 * ((y > area[1]) + (not last)))
        cell = (*box[:3], area[1] + area[3] - box[1]) if last else box                       # the lowest row goes down to the end of the area
        stage.add(f'<div class="fill" id="{name}">')
        if _whole(facts, visual):
            stage.layer(_behind(stage, facts, visual), cell, f"{name}-field")
            edge = 0.02 if facts.ground else 0.09
            stage.shot(file, (box[0] + box[2] * edge, box[1] + box[3] * edge, box[2] * (1 - 2 * edge), box[3] * (1 - 2 * edge)), name + "-pic", contain=True)
        else:
            stage.shot(file, box, name + "-pic", visual.get("focus", FOCUS), grow=1.05)
        stage.add("</div>")
        stage.do("push", f"#{name}-pic-shot", *((0.95, 1.0) if _whole(facts, visual) else (1.0, 1.05)), 0, stage.beat.seconds)
        if not stage.instant:
            # Every cell opens inside its own bounds: the clip is reckoned on the whole frame, which this layer covers.
            stage.do("unveil", f"#{name}", cell, "top", stage.joins(index, len(files), step), stage.enter * 0.9)
    stage.settle(0.0 if stage.instant else stage.joins(len(files) - 1, len(files), step) + step + stage.enter)
    if visual.get("text"):
        _type(stage, visual, room, on, 0.0)
        _note(stage, visual, stage.enter * 0.7)
    stage.says(" ".join(filter(None, (f"{len(files)} pictures {'stand' if stage.instant else 'open one after another'} in a grid and keep moving slowly.", _lines(visual, "is there from the first frame" if stage.instant else "comes up line by line")))))


def _pair(stage: AdStage, visual: Dict[str, Any], files: List[str]) -> None:
    """Two products on one colour, the second in front of the first. As they overlap, both are larger than side by side."""
    look, on, shown = stage.look, field_of(stage.style, visual.get("field", "ground")), [stage.pictures[file][1] for file in files]
    stage.layer(on, look.full, "back")
    room, area, side = _halves(look, visual, 0.6) if visual.get("text") else ((0, 0, 0, 0), look.full, "bottom")
    (x, y, width, height), panel, edge = _above(look, area), _above(look, area, 24), 16 if look.tall else 36
    stage.add('<div class="fill" id="pair">')
    stage.layer(_behind(stage, next((facts for facts in shown if facts.ground), shown[0]), visual), panel, "pair-field")
    for index, (file, (left, top, wide, high)) in enumerate(zip(files, together(shown, width - 2 * edge, height - 2 * edge))):
        box = (round(x + edge + left, 2), round(y + edge + top, 2), round(wide, 2), round(high, 2))
        stage.add(f'<div class="fill lifted" id="pair{index}" style="transform-origin:{box[0] + box[2] / 2:g}px {box[1] + box[3] / 2:g}px">')
        stage.shot(file, box, f"pair{index}-pic", (0.5, 0.5), contain=True, free=True)
        stage.add("</div>")
        stage.do("push", f"#pair{index}-pic-shot", 1 - stage.style["motion"]["push"], 1.0, 0, stage.beat.seconds)
    stage.add("</div>")
    second = stage.joins(1, 2, 0.0 if stage.instant else 0.25)
    if not stage.instant:
        stage.do("unveil", "#pair", panel, side, 0, stage.enter)
        stage.do("land", "#pair0", 0, stage.enter * 1.4)
    if second:
        stage.do("hit", "#pair1", second, stage.enter)
        stage.settle(second + stage.enter * 0.9)
    if visual.get("text"):
        _type(stage, visual, room, on, 0.0)
        _note(stage, visual, stage.enter * 0.7)
    first = "One product is there from the first frame" if stage.instant else "One product lands"
    stage.says(" ".join(filter(None, (f"{first}, the other joins in front of it {'on the next beat of the music' if stage.in_time(2) else 'right after'}, and both keep growing slowly." if second else
                                      "Both products are there from the first frame, one in front of the other, and keep growing slowly.",
                                      _lines(visual, "is there from the first frame" if stage.instant else "comes up line by line")))))


def _pairs(stage: AdStage, visual: Dict[str, Any], files: List[str]) -> str:
    """Why two pictures can't stand in front of each other, or nothing when they can."""
    for file in files:
        path, facts = stage.pictures[file]
        if not _whole(facts, visual) or not (facts.clear or facts.ground):
            return f"{path.name} is a photo, not a product on a plain colour, so the two stand side by side."
        if not facts.shape:
            return f"The outline of {path.name} melts into the colour around it, so it can't be cut out and the two stand side by side."
    grounds = [facts.ground for facts in (stage.pictures[file][1] for file in files) if facts.ground]
    if len(grounds) == 2 and max(abs(int(grounds[0][at:at + 2], 16) - int(grounds[1][at:at + 2], 16)) for at in (1, 3, 5)) > 8:
        return "The two products stand on different colours, so they are shown side by side."
    return ""


def _cells(area: Box, shown: Sequence[Facts]) -> List[Box]:
    """Rows of cells whose shape comes closest to the pictures' own."""
    x, y, width, height = area
    wanted, best = sum(math.log(facts.width / facts.height) for facts in shown) / len(shown), []
    for rows in range(1, len(shown) + 1):
        counts = [len(shown) // rows + (row >= rows - len(shown) % rows) for row in range(rows)]
        off = sum(count * abs(math.log((width / count) / (height / rows)) - wanted) for count in counts)
        best.append((off, counts))
    counts = min(best, key=lambda one: one[0])[1]
    return [(x + width / count * place, y + height / len(counts) * row, width / count, height / len(counts)) for row, count in enumerate(counts) for place in range(count)]


def title(stage: AdStage, visual: Dict[str, Any]) -> None:
    """Only type, as large as it goes."""
    on, (x, y, width, height) = field_of(stage.style, visual.get("field", "ground")), stage.look.safe
    stage.layer(on, stage.look.full, "back")
    # Tall: it keeps growing until the end, and must not grow under what the apps draw at the edges.
    room = (x + 10, y + 50, width - 20, height - 100) if stage.look.tall else stage.look.safe
    _type(stage, visual, room, on, 0.0, most=300 if stage.look.tall else 330, lines=6 if stage.look.tall else 4)
    _note(stage, visual, stage.enter * 0.8)
    stage.do("push", "#type", 1.0, 1.03, 0, stage.beat.seconds)
    stage.says(f"{_lines(visual, 'is there from the first frame and keeps growing slowly' if stage.instant else 'comes up line by line and keeps growing slowly')}")


def bullets(stage: AdStage, visual: Dict[str, Any]) -> None:
    """Short points, one after another, with an optional heading and picture."""
    look, items = stage.look, [plain(item["text"] if isinstance(item, dict) else item) for item in visual["items"]]
    room, box, side = _halves(look, visual)
    on, picture = field_of(stage.style, visual.get("field", "ground")), bool(visual.get("file") or visual.get("needs"))
    stage.layer(on, look.full, "back")
    said = _beside(stage, visual, box, side) if picture else ""
    room = room if picture else look.safe
    heading = visual.get("text", "")
    tall = room[3] * (0.7 if heading else 1.0) - (30 if heading else 0) - (90 if visual.get("note") else 0)
    rows = "".join(f'<div class="row"><span class="dot" id="dot{index}"></span><span class="mask" id="row{index}"><span>{_kept(html.escape(item))}</span></span></div>' for index, item in enumerate(items))
    _type(stage, visual, room, on, 0.0, middle=f'<div class="rows head" id="rows" style="gap:.3em">{rows}</div>', room=tall, lines=2, most=190)
    stage.do("fit", "#rows", {"width": room[2], "height": tall, "most": 100 if picture else 130 if heading else 170, "what": " / ".join(items)})
    first, step = stage.enter * 0.7 if heading else 0.0, min(0.6, stage.beat.seconds * 0.6 / len(items))
    for index in range(len(items)):
        if not stage.instant:
            stage.do("pop", f"#dot{index}", first + index * step, stage.enter * 0.8)
            stage.do("come", f"#row{index} > span", first + index * step, stage.enter)
    if not stage.instant:
        stage.settle(first + (len(items) - 1) * step + stage.enter)
    _note(stage, visual, first + len(items) * step)
    stage.says(" ".join(filter(None, (said, _lines(visual, "comes first" if not stage.instant else "stands on top"), f"{len(items)} points {'are there from the first frame' if stage.instant else 'come in one after another'}."))))


def price(stage: AdStage, visual: Dict[str, Any]) -> None:
    """The price, as large as it goes, with the old one struck out."""
    look, was = stage.look, str(visual.get("was") or "")
    on, picture = field_of(stage.style, visual.get("field", "ground")), bool(visual.get("file") or visual.get("needs"))
    room, box, side = _halves(look, visual)
    stage.layer(on, look.full, "back")
    said = _beside(stage, visual, box, side) if picture else ""
    room = room if picture else look.safe
    tall = room[3] * (0.5 if visual.get("text") else 0.7)
    old = f'<span class="was" id="was">{html.escape(was)}<i id="line"></i></span>' if was else ""
    high = " high" if tall > room[2] * 0.5 else ""            # with room above, the old price stands over the new one, and both get larger
    _type(stage, visual, room, on, 0.0, middle=f'<div class="head prices{high}" id="prices">{old}<span class="now" id="now">{html.escape(str(visual["price"]))}</span></div>', room=tall, lines=3, most=170)
    stage.do("centre", "#now")
    stage.do("fit", "#prices", {"width": room[2] - 10, "height": tall, "most": 420, "what": f"{was} {visual['price']}".strip()})
    at = 0.15 + stage.enter * 0.6 if visual.get("text") else 0.0
    if not stage.instant:
        if was:
            if at:
                stage.do("show", "#was", at, 0.2)
            stage.do("grow", "#line", at + 0.3, stage.enter * 0.7)
        stage.do("slam", "#now", at + (0.5 if was else 0.0), stage.enter * 0.9)
        stage.settle(at + (0.5 if was else 0.0) + stage.enter)
        _note(stage, visual, at + (0.7 if was else 0.25))
    stage.says(" ".join(filter(None, (said, _lines(visual, "comes up first" if not stage.instant else "stands above it"), "The prices are there from the first frame." if stage.instant else f"“{was}” is struck out and “{visual['price']}” drops in." if was else f"“{visual['price']}” drops in."))))


def end(stage: AdStage, visual: Dict[str, Any]) -> None:
    """The closing card: who it is, what to do and where. Everything stays until the last frame."""
    look, logo = stage.look, stage.pictures.get(visual.get("logo") or "")
    on, picture = field_of(stage.style, visual.get("field") or _card(stage, logo)), bool(visual.get("file") or visual.get("needs"))
    # Tall: with only a name, an address or a small line above it, the picture gets all the room they don't need.
    tight = look.tall and picture and not visual.get("text")
    high = {"name": 168, "address": 100, "note": 84} if tight else {"name": 260, "address": 150, "note": 90}
    needs = [200 if logo else high["name"], *(high[part] for part in ("address", "note") if visual.get(part))]
    room, box, side = _halves(look, visual, seam=look.safe[1] + 72 + sum(needs) + 36 * (len(needs) - 1) if tight else 1010)
    x, y, width, height = room if picture else look.safe
    width = min(width, look.safe[2])                                                      # as wide as on every other closing card
    stage.layer(on, look.full, "back")
    said = _beside(stage, visual, box, side) if picture else ""
    parts, gap, left = [], 36 if look.tall else 48, float(height)
    if logo:
        path, facts = logo
        fit = min(min(width, 900) / facts.width, (200 if picture else 240) / facts.height)
        size = (facts.width * fit, facts.height * fit)
        parts.append(f'<img id="logo" src="assets/{stage.copy(path, facts, size[0])}" alt="" style="width:{size[0]:.2f}px;height:{size[1]:.2f}px;display:block">')
        left -= size[1] + gap
        if facts.clear and abs(math.log((_light(on.colour) + 0.05) / (facts.light + 0.05))) < 0.6:
            stage.advice.append(f"{path.name} is hard to see on this colour. Give the card another field, or use a version of the logo made for it.")
    elif visual.get("name"):
        parts.append('<div class="head" id="name"></div>')
        left -= high["name"] + gap
    address, note = plain(visual.get("address", "")), visual.get("note", "")
    left -= (high["address"] + gap if address else 0) + (high["note"] + gap if note else 0)
    parts += ['<div class="head" id="title"></div>'] if visual.get("text") else []
    parts += [f'<div class="text address" id="address">{html.escape(address)}</div>'] if address else []
    parts += ['<div class="text" id="note"></div>'] if note else []
    stage.add(f'<div class="at stack ink-own" id="type" style="{css_box((x, y, width, height))};{on.css};gap:{gap}px;justify-content:center">{"".join(parts)}</div>')
    at, step, order = 0.0, stage.enter * 0.45, []
    if logo:
        if not stage.instant:
            stage.do("land", "#logo", at, stage.enter * 1.2)
        order.append("the logo")
    elif visual.get("name"):
        stage.do("setType", "#name", visual["name"], {"width": width, "height": high["name"], "most": 250, "lines": 1, "leading": 1})
        stage.come("name", at)
        order.append(f"“{plain(visual['name'])}”")
    if visual.get("text"):
        at += step * bool(order)
        stage.do("headline", "#title", visual["text"], {"width": width, "height": left, "most": 110 if visual.get("name") and not logo else 170 if look.tall else 200, "lines": 4 if look.tall or picture else 2, "leading": stage.leading(0.98, visual["text"])})
        stage.come("title", at)
        order.append(f"“{plain(visual['text'])}”")
    if address:
        at += step
        stage.do("fit", "#address", {"width": width, "height": high["address"], "most": 76 if look.tall else 104, "what": address})
        if not stage.instant:
            stage.do("wipe", "#address", at, "left")
        order.append(f"“{address}”")
    if note:
        at += step
        stage.do("setType", "#note", note, {"width": width, "height": high["note"], "most": 44, "least": 26, "lines": 2, "leading": 1.2})
        if not stage.instant:
            stage.do("rise", "#note .mask > span", at, stage.enter * 0.9)
        order.append(f"“{plain(note)}”")
    if not stage.instant:
        stage.settle(at + stage.enter * 1.3)
    listed = ", ".join(order[:-1]) + (" and " if len(order) > 1 else "") + order[-1] if order else ""
    stage.says(" ".join(filter(None, (said, listed and f"{listed[:1].upper() + listed[1:]} {'are there from the first frame' if stage.instant else 'come in one after another'} and stay until the end."))))


def _card(stage: AdStage, logo: Optional[Picture]) -> str:
    """The closing card's colour: the accent, unless their logo would drown in it."""
    if not logo or not logo[1].clear:
        return logo[1].ground if logo and logo[1].ground else "accent"
    colours = stage.style["colours"]
    return max(("accent", "ground", "ink", "support"), key=lambda name: min(1.3, abs(math.log((_light(colours[name]) + 0.05) / (logo[1].light + 0.05)))))


def custom(stage: AdStage, visual: Dict[str, Any]) -> None:
    """A page fragment written for this ad. It sees BEAT with its pictures, tl and every helper in moves.js and ads.js."""
    look, shown = stage.look, []
    for file in [name for name in [visual.get("file"), *visual.get("files", [])] if name]:
        if file not in stage.pictures:
            return _needed(stage, look.full, {**visual, "needs": visual.get("needs") or file})
        path, facts = stage.pictures[file]
        shown.append({"src": f"assets/{stage.copy(path, facts, min(facts.width, look.width * 1.1))}", "width": facts.width, "height": facts.height, "clear": facts.clear, "ground": facts.ground})
    data = {"seconds": stage.beat.seconds, "format": look.name, "width": look.width, "height": look.height, "safe": look.safe, "pictures": shown}
    markup, script = _fragment(visual["markup"])
    for index, one in enumerate(shown, 1):
        markup = markup.replace(f"assets/{index}\"", one["src"] + '"')
    stage.add(markup)
    stage.script.append(f"const BEAT = {json.dumps(data, ensure_ascii=False)};\n{script}")
    stage.settle(min(stage.beat.seconds - 0.1, float(visual.get("still", stage.beat.seconds * 0.7))))
    stage.says(visual["moves"])


KINDS: Dict[str, Callable[[AdStage, Dict[str, Any]], None]] = {
    "photo": photo, "product": product, "photos": photos, "title": title, "list": bullets, "price": price, "end": end, "custom": custom,
}
REQUIRED = {"product": ["text"], "photos": ["files"], "title": ["text"], "list": ["items"], "price": ["price"], "custom": ["page", "moves"]}


def files_of(visual: Dict[str, Any]) -> List[str]:
    """Every picture a visual asks for, by the name the plan gives it."""
    return [name for name in dict.fromkeys([visual.get("file"), *(visual.get("files") or []), visual.get("logo")]) if name]


def texts(visual: Dict[str, Any]) -> List[str]:
    """All the words a visual puts on screen, in reading order."""
    items = [item.get("text", "") if isinstance(item, dict) else item for item in visual.get("items") or []]
    return [plain(text) for text in ["" if visual.get("logo") else visual.get("name"), visual.get("text"), *items, visual.get("was"), visual.get("price"), visual.get("tag"), visual.get("address"), visual.get("note")] if text]


def written(markup: str) -> List[str]:
    """The words in the markup of a page of its own. What its script writes is not seen here; the plan lists that under “says”."""
    bare = re.sub(r"(?is)<(style|script)\b.*?</\1>|<!--.*?-->", "\n", markup)
    return [line for line in (html.unescape(part).strip() for part in re.split(r"<[^>]*>|\n", bare)) if line]


def build(beat: Beat, visual: Dict[str, Any], style: Dict[str, Any], look: str, pictures: Dict[str, Picture], still: bool = False, first: bool = False,
          pulses: Sequence[float] = ()) -> Tuple[Scene, Dict[str, Use]]:
    """The composition for one beat in one format, and the copies of pictures it needs. The first beat of an ad opens with its words in place:
    its first frame is what people see before they press play. `pulses` are the seconds at which the music has a beat after the scene has opened."""
    stage = AdStage(beat, LOOKS[look], style, None, None, still, instant=visual.get("enter", "cut" if first else "") == "cut", also="ads", pictures=pictures, pulses=pulses)
    KINDS[visual["kind"]](stage, visual)
    settled = min(max(stage.settled, min(0.6, beat.seconds / 2)), max(0.0, beat.seconds - 1.5 / float(beat.fps)))
    return Scene(stage.page(), round(settled, 3), " ".join(line for line in stage.said if line), list(dict.fromkeys(stage.advice)), [], visual["kind"]), stage.uses
