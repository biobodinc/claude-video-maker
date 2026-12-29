"""The look of a video: fonts, colours, motion and captions.

A new storyboard starts from the person's saved style when there is one (the codevideostyle skill),
and from the default below when there is not. Each video keeps its own copy, so changing one video
never changes another.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .core import SKILL, Problem, load_json

FONTS = SKILL / "scenes" / "fonts"
SAVED = SKILL.parent / "codevideostyle"

DEFAULT: Dict[str, Any] = {
    "name": "Desk",
    "fonts": {
        "headline": {"family": "Big Shoulders Display", "weight": 900, "caps": True,
                     "files": ["big-shoulders-display-latin-900-normal.woff2", "big-shoulders-display-latin-ext-900-normal.woff2"]},
        "text": {"family": "Schibsted Grotesk", "weight": 700, "caps": False,
                 "files": ["schibsted-grotesk-latin-700-normal.woff2", "schibsted-grotesk-latin-ext-700-normal.woff2"]},
    },
    "colours": {"ground": "#171715", "ink": "#f4f2ea", "accent": "#ff5631", "accent_ink": "#1c0a05", "support": "#ffce3a"},
    "motion": {"enter": 0.5, "leave": 0.28, "ease": "power3.out", "punch": 1.14, "push": 0.04},
    "captions": {"long": False, "short": True, "words": 4, "look": "outline", "caps": False, "highlight": True},
    "sound": {"level": -14},                                  # LUFS, as loud as YouTube plays things; null leaves the voice as recorded
}

LIMITS = {"enter": (0.1, 1.5), "leave": (0.05, 1.0), "punch": (1.0, 1.5), "push": (0.0, 0.2), "words": (1, 8)}
CAPTION_LOOKS = ("outline", "box", "plain")


def starting_style() -> Dict[str, Any]:
    """The saved codevideostyle if the person kept one, otherwise the default."""
    saved = load_json(SAVED / "style.json")
    return fill(saved) if saved else copy.deepcopy(DEFAULT)


def fill(style: Dict[str, Any]) -> Dict[str, Any]:
    """Anything a style leaves out comes from the default."""
    full = copy.deepcopy(DEFAULT)
    for key, value in style.items():
        if key == "fonts":
            for role, font in value.items():
                full["fonts"][role] = {"caps": False, "files": [], **font}
        elif isinstance(value, dict):
            full.setdefault(key, {}).update(value)
        else:
            full[key] = value
    return full


def font_file(name: str) -> Path:
    """A font shipped with the skill or with the person's saved style."""
    for folder in (SAVED / "fonts", FONTS):
        if (folder / name).is_file():
            return folder / name
    raise Problem(f"The font file {name} is missing.", f"Put it in {SAVED / 'fonts'}.")


def check(style: Dict[str, Any]) -> List[str]:
    """Refuse a style that cannot be drawn; return advice about one that is hard to read."""
    problems, advice = [], []
    for name, value in style["colours"].items():
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
            problems.append(f"colour {name} should look like #1a2b3c, not {value}")
    for group in ("motion", "captions"):
        for name, value in style[group].items():
            low, high = LIMITS.get(name, (None, None))
            if low is not None and not (isinstance(value, (int, float)) and low <= value <= high):
                problems.append(f"{group} {name} should be between {low} and {high}, not {value}")
    if style["captions"]["look"] not in CAPTION_LOOKS:
        problems.append(f"captions look should be one of {', '.join(CAPTION_LOOKS)}")
    for role in ("headline", "text"):
        font = style["fonts"][role]
        if not font["files"]:
            problems.append(f"the {role} font {font['family']} has no files yet (get them with: ve.py font \"{font['family']}\" --weight {font['weight']})")
        for name in font["files"]:
            font_file(name)
    if problems:
        raise Problem("The style has mistakes in it.", "\n".join(problems))
    for front, back, least in (("ink", "ground", 4.5), ("accent_ink", "accent", 3.0), ("accent", "ground", 2.5)):
        ratio = contrast(style["colours"][front], style["colours"][back])
        if ratio < least:
            advice.append(f"{front} on {back} is hard to read ({ratio:.1f}:1, aim for {least}:1)")
    return advice


def contrast(a: str, b: str) -> float:
    def light(colour: str) -> float:
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        red, green, blue = (p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def css(style: Dict[str, Any]) -> Tuple[str, Dict[str, Path]]:
    """@font-face rules and variables, plus the font files they need."""
    faces, files = [], {}
    for font in style["fonts"].values():
        for name in font["files"]:
            files[name] = font_file(name)
            reach = "U+0100-02BA,U+1E00-1E9F,U+1EF2-1EFF,U+20A0-20C0" if "latin-ext" in name else "U+0000-00FF,U+0131,U+0152-0153,U+2000-206F,U+20AC,U+2122,U+2190-2193,U+2212"
            faces.append(f'@font-face{{font-family:"{font["family"]}";font-weight:{font["weight"]};src:url(assets/{name}) format("woff2");unicode-range:{reach}}}')
    names = {**{key.replace("_", "-"): value for key, value in style["colours"].items()}}
    for role, font in style["fonts"].items():
        names[f"{role}-font"] = f'"{font["family"]}",sans-serif'
        names[f"{role}-weight"] = font["weight"]
        names[f"{role}-case"] = "uppercase" if font["caps"] else "none"
    return "\n".join(faces) + "\n:root{" + ";".join(f"--{key}:{value}" for key, value in names.items()) + "}", files
