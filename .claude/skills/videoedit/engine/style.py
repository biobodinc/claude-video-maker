"""The look of a video: fonts, colours, motion and captions.

A new storyboard starts from the person's saved style when there is one (the codevideostyle skill),
and from the default below when there is not. Each video keeps its own copy, so changing one video
never changes another.
"""
from __future__ import annotations

import copy
import html
import os
import re
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .core import SKILL, Problem, Project, load_json, now, run, save_json, write_atomic

FONTS = SKILL / "scenes" / "fonts"
GSAP = Path("dist") / "vendor" / "npm" / "gsap@3.15.0" / "dist" / "gsap.min.js"      # inside the HyperFrames package
SAVED = SKILL.parent / "codevideostyle"
KEPT = ("fonts", "colours", "motion", "captions")                                      # what the person is asked about, and all that is saved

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
    "captions": {"long": False, "short": True, "words": 4, "size": 1.0, "look": "outline", "caps": False, "highlight": True},
    "sound": {"level": -14},                                  # LUFS, as loud as YouTube plays things; null leaves the voice as recorded
}

LIMITS = {"enter": (0.1, 1.5), "leave": (0.05, 1.0), "punch": (1.0, 1.5), "push": (0.0, 0.2), "words": (1, 8), "size": (0.7, 1.5)}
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


def licence(name: str) -> List[Path]:
    """The text that has to go wherever this font file goes. A font the person added by hand may have none."""
    if any(name in font["files"] for font in DEFAULT["fonts"].values()):
        return [FONTS / "OFL.txt"]                                                      # the two shipped fonts share one, a fetched font brings its own
    return [folder / f"{name.split('-latin')[0]}-LICENSE.txt" for folder in (SAVED / "fonts", FONTS) if (folder / f"{name.split('-latin')[0]}-LICENSE.txt").is_file()][:1]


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


def put_assets(project: Project, folder: Path, style: Dict[str, Any]) -> None:
    """GSAP and the fonts, next to the pages that use them."""
    from .doctor import hyperframes_folder
    package = hyperframes_folder(project)
    if not package:
        raise Problem("HyperFrames is not installed.", "Run: ve.py setup")
    folder.mkdir(parents=True, exist_ok=True)
    for name, path in {"gsap.min.js": package / GSAP, **css(style)[1]}.items():
        if not (folder / name).is_file():
            shutil.copyfile(path, folder / name)


# ---------------------------------------------------------------- more fonts

def fetch_font(family: str, weight: int = 700) -> Dict[str, Any]:
    """Get an open-licensed font from Fontsource by way of npm, and return what a style writes about it."""
    slug = re.sub(r"[^a-z0-9]+", "-", family.lower()).strip("-")
    names = [f"{slug}-{part}-{weight}-normal.woff2" for part in ("latin", "latin-ext")]
    if not (FONTS / names[0]).is_file():
        with tempfile.TemporaryDirectory(prefix="font-") as folder:
            try:
                run(["npm.cmd" if os.name == "nt" else "npm", "pack", f"@fontsource/{slug}", "--silent", "--pack-destination", folder], cwd=Path(folder), what="npm pack", timeout=180)
                package = next(Path(folder).glob("*.tgz"))
            except (Problem, StopIteration):
                raise Problem(f"Fontsource has no font called “{family}”.", "See the names at https://fontsource.org") from None
            with tarfile.open(package) as files:
                inside = {Path(member.name).name: member for member in files.getmembers() if member.isfile() and ("/files/" in member.name or member.name.endswith("/LICENSE"))}
                if names[0] not in inside:
                    there = sorted({int(found[1]) for name in inside for found in [re.fullmatch(rf"{re.escape(slug)}-latin-(\d+)-normal\.woff2", name)] if found})
                    raise Problem(f"{family} does not come in weight {weight}.", "It has: " + ", ".join(map(str, there)) if there else "It has no Latin letters.")
                for name, target in [*((name, name) for name in names), ("LICENSE", f"{slug}-LICENSE.txt")]:
                    if name in inside:
                        write_atomic(FONTS / target, files.extractfile(inside[name]).read())          # type: ignore[union-attr]
    return {"family": family, "weight": weight, "files": [name for name in names if (FONTS / name).is_file()]}


# ---------------------------------------------------------------- keeping a style (the codevideostyle skill)

GUIDE = """---
name: codevideostyle
description: The saved look for videos made in this project, with its fonts, colours, motion and captions. Use it whenever a video, title, caption, thumbnail or other on-screen graphic is made or restyled here, even if nobody mentions a style. The videoedit skill picks it up by itself for every new storyboard.
---

# codevideostyle: {name}

Saved {date} from `videos/{slug}`.

| | |
|---|---|
| Headlines | {headline} |
| Text and captions | {text} |
| Colours | {colours} |
| Motion | Things enter in {enter} s and leave in {leave} s, with `{ease}`. A cut inside a shot punches in {punch}×, and held shots creep in by {push}. |
| Captions | {captions} |

## Using it

- **A new video with videoedit**: nothing to do. New storyboards start from `style.json` next to this file.
- **A video that already has a storyboard**: `python3 .claude/skills/videoedit/ve.py style use <video>`. Its storyboard then needs approving again, because every still changes.
- **Any other graphic**: read `style.json` for the exact values and take the font files from `fonts/`. Their licence goes wherever they go.

## Changing it

Restyle a video through its storyboard plan (`"style": {{…}}`), look at the stills, and when the person likes it save again with
`python3 .claude/skills/videoedit/ve.py style save <video> --said "their words"`. Videos that are already made keep their own copy of the style they were made with.
"""


def in_words(style: Dict[str, Any]) -> Dict[str, str]:
    """A style in plain sentences."""
    font = lambda role: f"{style['fonts'][role]['family']}, weight {style['fonts'][role]['weight']}" + (", capitals" if style["fonts"][role]["caps"] else "")
    captions = style["captions"]
    shown = " and ".join(label for key, label in (("long", "the 16:9 video"), ("short", "the 9:16 video")) if captions[key]) or "neither video, unless a beat asks for them"
    look = {"outline": "outlined", "box": "in a box", "plain": "plain"}[captions["look"]]
    return {
        "headline": font("headline"), "text": font("text"), "colours": ", ".join(f"{key.replace('_', ' ')} `{value}`" for key, value in style["colours"].items()),
        "captions": f"On {shown}: up to {captions['words']} words at a time, {look}" + (f", at {captions['size']:.0%} of the usual size" if captions["size"] != 1 else "") + (", with the word being said in the support colour" if captions["highlight"] else "") + (", capitals" if captions["caps"] else "") + ".",
    }


def keep(style: Dict[str, Any], slug: str, name: str = "") -> Path:
    """Write the codevideostyle skill: the values, the fonts themselves, and a page that says when to use them."""
    style = {"name": name or style["name"], **{part: copy.deepcopy(style[part]) for part in KEPT}}
    check(style)
    before = {path.name: path.read_bytes() for font in style["fonts"].values() for file in font["files"] for path in (font_file(file), *licence(file))}         # read first: they may come from the folder about to change
    shutil.rmtree(SAVED / "fonts", ignore_errors=True)
    for file, data in before.items():
        write_atomic(SAVED / "fonts" / file, data)
    save_json(SAVED / "style.json", style)
    motion = {key: f"{value:g}" for key, value in style["motion"].items() if key != "ease"}
    motion["push"] = f"{style['motion']['push']:.0%}"
    write_atomic(SAVED / "SKILL.md", GUIDE.format(name=style["name"], date=now()[:10], slug=slug, ease=style["motion"]["ease"], **motion, **in_words(style)).encode("utf-8"))
    return SAVED


def card(project: Project, style: Dict[str, Any], out: Path) -> Path:
    """One picture of a style: its type, colours and captions, to decide whether it is worth keeping."""
    from .doctor import ask_browser
    rules, _ = css(style)
    words, captions = in_words(style), style["captions"]
    folder = Path(tempfile.mkdtemp(prefix="style-", dir=out.parent))
    try:
        put_assets(project, folder / "assets", style)
        ink = {"ground": "ink", "ink": "ground", "accent": "accent_ink", "accent_ink": "accent", "support": "ground"}
        chips = "".join(f'<li style="background:{value};color:{style["colours"][ink.get(key, "ground")]}"><b>{key.replace("_", " ")}</b>{value}</li>' for key, value in style["colours"].items())
        sample = ["say", "it", "like", "this"][: captions["words"]]
        said = " ".join(f'<b style="color:var(--support)">{word}</b>' if captions["highlight"] and index == len(sample) - 1 else word for index, word in enumerate(sample))
        look = {"outline": "text-shadow:0 0 6px #000,0 0 6px #000,0 0 6px #000", "box": "background:var(--ground);padding:.1em .4em", "plain": ""}[captions["look"]]
        case = "uppercase" if captions["caps"] else "none"
        (folder / "card.html").write_text(f"""<!doctype html><meta charset="utf-8"><title>{html.escape(style['name'])}</title><style>{rules}
body{{margin:0;width:1200px;background:var(--ground);color:var(--ink);font:var(--text-weight) 22px/1.35 var(--text-font)}}
h1{{margin:0;padding:56px 56px 0;font:var(--headline-weight) 150px/.92 var(--headline-font);text-transform:var(--headline-case)}} h1 em{{font-style:normal;background:var(--accent);color:var(--accent-ink);padding:0 .12em}}
ul{{display:grid;grid-template-columns:repeat({len(style['colours'])},1fr);list-style:none;margin:44px 0 0;padding:0}} li{{padding:64px 20px 18px}} li b{{display:block}}
section{{display:grid;grid-template-columns:1fr 1fr;gap:48px;padding:40px 56px 52px}} p{{margin:0 0 10px}} .cap{{display:grid;place-items:center;background:color-mix(in srgb,var(--ink) 34%,var(--ground));font-size:46px;text-transform:{case}}} .cap span{{{look}}}
</style><h1>{html.escape(style['name'])}<br>keeps <em>its look</em></h1><ul>{chips}</ul><section><div><p>{html.escape(words['headline'])}</p><p>{html.escape(words['text'])}</p>
<p>In over {style['motion']['enter']:g} s, out over {style['motion']['leave']:g} s</p></div><div class="cap"><span>{said}</span></div></section>""", encoding="utf-8")
        ask_browser(project, {"task": "shot", "url": (folder / "card.html").as_uri(), "out": str(out), "width": 1200, "height": 300, "fullPage": True, "steps": [{"until": "document.fonts.status === 'loaded'"}]})
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return out
