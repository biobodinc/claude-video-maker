"""Ads made from pictures and a few words, with nobody talking.

An ad is its own kind of project. Without a recording there is no rough cut to approve: the storyboard says what is on screen,
in which order and for how long, and one approval of it is all that rendering waits for. The words are the person's own. They
are kept beside the plan, so anything else that turns up on screen is pointed out instead of slipping through.
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import adscenes, cutlist, scenes, sound, style
from .core import (AUDIO_RATE, FORMATS, MUSIC_TYPES, PICTURE_TYPES, TEXT_TYPES, VIDEO_TYPES, Problem, Project, Video, alone, changed_visual, clock, digest, fingerprint, load_json, merge, now, say,
                   save_json, slugify, write_atomic)
from .media import PLAYER_RATE, peaks, probe, read_sound, save_wav
from .pictures import MADE, Album, by_name, sheets

FPS = Fraction(30)
SHORTEST = 0.8                                                # seconds; anything shorter is a flash
LONGEST = 6.0                                                 # what a scene is given by itself, however much there is to read
USABLE = PICTURE_TYPES | MUSIC_TYPES | TEXT_TYPES
ASIDE = {".aae", ".xmp", ".db", ".ini"}                       # what phones and computers leave beside photos, and nobody means
TAKES = "An ad takes pictures, sound files and plain text (.txt or .md). Words in a Word, RTF or PDF file: read them yourself and give them with --text."


@dataclass
class Material:
    """What the person gave for one ad, as it is in their folders now."""
    pictures: List[Path]
    logo: Optional[Path]
    music: Optional[Path]
    words: str
    words_from: str                                           # the file they are in, or nothing when they were given in chat
    songs: List[Path]                                         # every sound file there, in case it is not clear which one is meant
    others: List[Path]                                        # what lies there too and can't be part of an ad


# ---------------------------------------------------------------- starting one

def start(project: Project, wanted: Sequence[str], slug: str = "", title: str = "", text: str = "", length: Optional[float] = None, logo: str = "", music: str = "", reference: str = "") -> Video:
    """Give an ad its own folder, or add to one that is there. The originals are read, never moved or changed."""
    project.make_folders()
    name = slugify(slug or title) if slug or title else ""
    old = Video(project, name).read("video") if name else None
    if old and old.get("kind") != "ad":
        raise Problem(f"“{name}” already exists and is made from a recording.", "Pick another name with --name.")
    places = [_place(project, one) for one in wanted] or ([] if old else [_only_album(project)])
    if not name:
        folder = next((place for place in places if place.is_dir() and place != project.raw), None)
        name = slugify(folder.name if folder else "ad")
        old = Video(project, name).read("video")
        if old:
            raise Problem(f"“{name}” is there already.", f"Add to it with: ve.py ad … --name {name}, or give the new ad a name of its own.")
    video = Video(project, name)
    video.make_folders()
    meta = old or {"kind": "ad", "title": title or name.replace("-", " ").capitalize(), "fps": str(FPS), "material": [], "text": "", "logo": "", "music": "", "length": None, "reference": "", "made": now()}
    meta["material"] += [project.relative(place) for place in places if project.relative(place) not in meta["material"]]
    if title:
        meta["title"] = title
    if text:
        meta["text"] = _given_text(text)
    if length is not None:
        meta["length"] = _length(length)
    if logo:
        meta["logo"] = project.relative(_file(project, logo, PICTURE_TYPES, places))
    if music:
        meta["music"] = "none" if music.lower() == "none" else project.relative(_file(project, music, MUSIC_TYPES, places))
    if reference:
        meta["reference"] = project.relative(project.find_media(reference, project.references, VIDEO_TYPES))
    video.write("video", meta)
    return video


def _place(project: Project, wanted: str) -> Path:
    """A folder of pictures or a single file, the way a person names it."""
    for candidate in (Path(wanted).expanduser(), project.root / wanted, project.raw / wanted, project.broll / wanted):
        if candidate.is_file() and candidate.suffix.lower() not in USABLE:
            raise Problem(f"An ad can't use {candidate.name}.", TAKES)
        if candidate.exists():
            return candidate.resolve()
    folders = [path for path in sorted(project.raw.iterdir()) if path.is_dir() and wanted.lower() in path.name.lower()]
    if len(folders) == 1:
        return folders[0].resolve()
    return project.find_media(wanted, project.raw, PICTURE_TYPES | MUSIC_TYPES | TEXT_TYPES)


def _only_album(project: Project) -> Path:
    found = project.new_albums()
    if len(found) == 1:
        return found[0][0]
    if not found:
        raise Problem("There are no new pictures in raw/.", "Put them in a folder there, like raw/spring-sale/, with the words in a text file.")
    raise Problem("There is more than one set of pictures in raw/.", "Say which: " + ", ".join(f"{_shown(project, place)} ({count})" for place, count in found))


def _file(project: Project, wanted: str, kinds: set, places: Sequence[Path]) -> Path:
    inside = [path for place in places for path in project.files_in(place) if path.suffix.lower() in kinds and wanted.lower() in path.name.lower()]
    exact = [path for path in inside if path.name.lower() == wanted.lower()] or inside
    return exact[0].resolve() if len(exact) == 1 else project.find_media(wanted, project.raw, kinds)


def _length(wanted: Any) -> Optional[float]:
    """How long the ad should be, in seconds. Nothing, or 0, lets the words decide."""
    if not wanted:
        return None
    if isinstance(wanted, bool) or not isinstance(wanted, (int, float)) or not 3 <= wanted <= 180:
        raise Problem(f"An ad can't be made {wanted} seconds long here.", "A number from 3 to 180, or 0 to let the words decide.")
    return float(wanted)


def _given_text(text: str) -> str:
    """The words themselves, or the name of a text file that holds them."""
    try:
        path = Path(text).expanduser()
        return path.read_text("utf-8-sig").strip() if len(text) < 300 and path.suffix.lower() in TEXT_TYPES and path.is_file() else text.strip()
    except OSError:
        return text.strip()


def _shown(project: Project, path: Path) -> str:
    return path.name if path == project.raw else path.relative_to(project.raw).as_posix() if project.raw in path.parents else path.name


def material(video: Video) -> Material:
    """Read the folders again each time: pictures that arrive later are simply there."""
    project, meta = video.project, video.meta
    files = [path for place in meta["material"] for path in sorted(project.files_in(project.absolute(place)), key=by_name)]
    of = lambda kinds: list(dict.fromkeys(path for path in files if path.suffix.lower() in kinds))
    shown, songs, papers = of(PICTURE_TYPES), of(MUSIC_TYPES), of(TEXT_TYPES)
    named = [path for path in shown if re.search(r"(^|[^a-z])logo([^a-z]|$)", path.stem.lower())]
    logo = project.absolute(meta["logo"]) if meta["logo"] else named[0] if named else None
    music = None if meta["music"] == "none" else project.absolute(meta["music"]) if meta["music"] else songs[0] if len(songs) == 1 else None
    words = meta["text"] or "\n".join(path.read_text("utf-8-sig", errors="replace").strip() for path in papers)
    others = [path for path in files if path.suffix.lower() not in USABLE | ASIDE and not (path.parent == project.raw and path.suffix.lower() in VIDEO_TYPES)]      # loose in raw/ it is a recording for a video of its own
    return Material([path for path in shown if path != logo], logo, music, words.strip(), "" if meta["text"] else ", ".join(path.name for path in papers), songs, others)


# ---------------------------------------------------------------- the storyboard

def save_plan(video: Video, plan: Dict[str, Any], change: bool = False, drop: Sequence[str] = (), note: str = "") -> Dict[str, Any]:
    """Make the storyboard from a plan, or change only the beats a plan names. Beats play in the order of the plan."""
    old, given = video.read("storyboard"), material(video)
    if change and not old:
        raise Problem(f"“{video.slug}” has no storyboard to change yet.", "Make it first, with --plan.")
    board = copy.deepcopy(old) if old else {
        "version": 0, "made": now(), "formats": list(FORMATS), "style": style.starting_style(), "reference": None, "length": video.meta["length"], "music": _music(video, given, True),
        "next": 1, "frames": 0, "beats": [], "approved": None}
    for key in ("formats", "reference"):
        if key in plan:
            board[key] = plan[key]
    if "length" in plan or not change:                                          # a whole plan takes what the ad has now
        board["length"] = _length(plan["length"]) if "length" in plan else video.meta["length"]
    if "music" in plan or not change:
        board["music"] = _music(video, given, plan.get("music", True))
    if "style" in plan:
        board["style"] = merge(board["style"], plan["style"])
    known = {beat["id"]: beat for beat in board["beats"]}
    unknown = [name for name in [*drop, *(entry["id"] for entry in plan.get("beats", []) if entry.get("id")), *(entry["after"] for entry in plan.get("beats", []) if entry.get("after"))] if name not in known]
    if unknown:
        raise Problem(f"There is no beat {', '.join(unknown)}.", "Leave the id out for a new beat. On the storyboard: " + (", ".join(known) or "nothing yet"))
    beats = [beat for beat in board["beats"] if beat["id"] not in drop] if change or "beats" not in plan else []
    finder = Finder(video, given)
    entries = [(entry, finder.settle(changed_visual(known.get(entry.get("id"), {}).get("visual"), entry.get("visual")))) for entry in plan.get("beats", [])]
    names = {} if change else _recognise(entries, board["beats"])
    for index, (entry, visual) in enumerate(entries):
        before = known.get(entry.get("id"), {})
        name = before.get("id") or names.get(index)
        fresh = {"id": name or f"b{board['next']}", "visual": visual, "why": str(entry.get("why", before.get("why", "")))[:400]}
        board["next"] += not name
        if entry.get("seconds", before.get("seconds")):
            fresh["seconds"] = entry.get("seconds", before.get("seconds"))
        if not change:
            beats.append(fresh)
        elif "after" in entry or not before:
            if "after" not in entry:
                raise Problem("A new beat needs a place.", 'Say after which one it comes, like "after": "b3", or "after": "" to open with it.')
            beats = [beat for beat in beats if beat["id"] != fresh["id"]]
            place = next((index for index, beat in enumerate(beats, 1) if beat["id"] == entry["after"]), 0)
            beats.insert(place, fresh)
        else:
            beats = [fresh if beat["id"] == fresh["id"] else beat for beat in beats]
    board["beats"] = beats
    _check(video, board)
    _set_lengths(board, video.fps)
    board["version"] += 1
    video.carry_approval(board, "storyboard", note)
    if board["length"] != video.meta["length"] and "length" in plan:
        video.write("video", {**video.meta, "length": board["length"]})
    video.write("storyboard", board)
    video.keep_history("storyboard", board)
    return board


def _recognise(entries: Sequence[Tuple[Dict[str, Any], Dict[str, Any]]], beats: Sequence[Dict[str, Any]]) -> Dict[int, str]:
    """In a new plan without IDs, the beats that were there before: their notes and rendered clips hang on their names.
    First the ones that show exactly the same, then the ones of the same kind in the same place."""
    taken, found = {entry["id"] for entry, _ in entries if entry.get("id")}, {}  # type: Any, Dict[int, str]
    alike = (lambda index, visual, place, beat: beat["visual"] == visual, lambda index, visual, place, beat: index == place and beat["visual"]["kind"] == visual.get("kind"))
    for same in alike:
        for index, (entry, visual) in enumerate(entries):
            twin = None if entry.get("id") or index in found else next((beat["id"] for place, beat in enumerate(beats) if beat["id"] not in taken and same(index, visual, place, beat)), None)
            if twin:
                found[index] = twin
                taken.add(twin)
    return found


class Finder:
    """Finds the pictures a plan names, first among this ad's own."""

    def __init__(self, video: Video, given: Optional[Material] = None) -> None:
        self.video, self.given, self.found = video, given or material(video), {}  # type: Video, Material, Dict[str, Optional[Path]]
        self.own = [*self.given.pictures, *([self.given.logo] if self.given.logo else [])]

    def __call__(self, name: str) -> Optional[Path]:
        if name not in self.found:
            self.found[name] = self._look(str(name))
        return self.found[name]

    def _look(self, name: str) -> Optional[Path]:
        project = self.video.project
        whole = [path for path in self.own if name in (path.name, project.relative(path))]
        part = whole or [path for path in self.own if name.lower() in path.name.lower()]
        if len(part) == 1 or whole:
            return part[0]
        if len(part) > 1:
            raise Problem(f"“{name}” matches more than one picture.", "Say which: " + ", ".join(path.name for path in part))
        for folder in (project.raw, project.broll):
            try:
                path = project.find_media(name, folder, PICTURE_TYPES)
            except Problem:
                continue
            return path if path.suffix.lower() in PICTURE_TYPES else None
        return None

    def settle(self, visual: Dict[str, Any]) -> Dict[str, Any]:
        """Write down exactly which files are meant, so what is approved can't quietly become another picture."""
        exact = lambda name: self.video.project.relative(self(name)) if name and self(name) else name
        visual = {**visual, **{key: exact(visual[key]) for key in ("file", "logo") if visual.get(key)}}
        if isinstance(visual.get("files"), list):
            visual["files"] = [exact(name) for name in visual["files"]]
        if visual.get("kind") == "end":
            if "logo" not in visual and self.given.logo:
                visual["logo"] = self.video.project.relative(self.given.logo)
            if not visual.get("logo") and not visual.get("name"):
                visual["name"] = self.video.meta["title"]
        return visual


def _music(video: Video, given: Material, wanted: Any) -> Any:
    """The music as the storyboard keeps it: {file, start}. True takes what is there, which may be nothing yet: None. False or null is silence, on purpose: False."""
    if not wanted:
        return False
    wanted = {"file": wanted} if isinstance(wanted, str) else {} if wanted is True else wanted
    if not isinstance(wanted, dict) or not isinstance(wanted.get("start", 0), (int, float)) or wanted.get("start", 0) < 0:
        raise Problem("The plan's “music” can't be read.", 'Use true for the music that is there, false for silence, or {"file": "name.mp3", "start": 12} to start at second 12 of it.')
    if wanted.get("bpm") is not None and not (isinstance(wanted["bpm"], (int, float)) and 40 <= wanted["bpm"] <= 240):
        raise Problem("The music's “bpm” can't be right.", "It is how many beats the music has in a minute, from 40 to 240. Leave it out when you don't know.")
    if not (isinstance(wanted.get("fade", 0), (int, float)) and 0 <= wanted.get("fade", 0) <= 10):
        raise Problem("The music's “fade” can't be right.", "It is how many seconds the music takes to fade out at the end, from 0 to 10. Use 0 for a piece with an ending of its own.")
    path = _file(video.project, wanted["file"], MUSIC_TYPES, [video.project.absolute(place) for place in video.meta["material"]]) if wanted.get("file") else given.music
    if not path:
        return None
    return {**wanted, "file": video.project.relative(path), "start": float(wanted.get("start", 0))}


def _check(video: Video, board: Dict[str, Any]) -> None:
    """Refuse a storyboard that could not be drawn, listing everything wrong with it at once."""
    wrong: List[str] = []
    if not board["beats"]:
        wrong.append("the storyboard has no beats")
    if [name for name in board["formats"] if name not in FORMATS] or not board["formats"]:
        wrong.append(f"formats should be some of {', '.join(FORMATS)}")
    colours = {name for name in board["style"]["colours"]}
    for beat in board["beats"]:
        visual, name = beat["visual"], beat["id"]
        kind = visual.get("kind")
        if kind not in adscenes.KINDS:
            wrong.append(f"{name}: “{kind}” is not something an ad can show. Kinds: {', '.join(adscenes.KINDS)}")
            continue
        wrong += [f"{name}: a {kind} needs “{key}”" for key in adscenes.REQUIRED.get(kind, []) if not visual.get(key)]
        wrong += [f"{name}: “{visual[key]}” is not a colour. Use {', '.join(sorted(colours))}, or one like #1a2b3c" for key in ("field", "behind", "on") if visual.get(key) and visual[key] not in colours and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(visual[key]))]
        if kind in ("photo", "product") and not visual.get("file") and not visual.get("needs"):
            wrong.append(f"{name}: a {kind} needs a “file”, or “needs” with a picture still to be made")
        if kind == "photos" and not (isinstance(visual.get("files"), list) and 2 <= len(visual["files"]) <= 6):
            wrong.append(f"{name}: “files” should be a list of two to six pictures")
        elif kind == "photos" and visual.get("how", "cuts") not in ("cuts", "grid", "pair"):
            wrong.append(f"{name}: “how” is cuts, grid or pair")
        elif kind == "photos" and visual.get("how") == "pair" and len(visual["files"]) != 2:
            wrong.append(f"{name}: a pair is two pictures")
        if kind == "list" and not (isinstance(visual.get("items"), list) and 1 <= len(visual["items"]) <= 6 and all(isinstance(item, str) or (isinstance(item, dict) and item.get("text")) for item in visual["items"])):
            wrong.append(f"{name}: “items” should be a list of one to six short lines")
        if kind == "custom" and visual.get("page") and not (video.dir / visual["page"]).is_file():
            wrong.append(f"{name}: there is no file {visual['page']} in videos/{video.slug}/")
        if "seconds" in beat and not (isinstance(beat["seconds"], (int, float)) and SHORTEST <= beat["seconds"] <= 60):
            wrong.append(f"{name}: “seconds” should be a number from {SHORTEST} to 60")
    if not wrong and board["length"]:
        fixed, free = sum(beat.get("seconds", 0) for beat in board["beats"]), sum("seconds" not in beat for beat in board["beats"])
        if not free and abs(fixed - board["length"]) > 0.05:
            wrong.append(f"every beat has its own length, and together they last {fixed:g} s instead of {board['length']:g} s: change them, or change “length”")
        elif free and board["length"] - fixed < free * SHORTEST:
            wrong.append(f"{board['length']:g} s is too short for this many beats: {len(board['beats'])} of them, {fixed:g} s already given away")
    if wrong:
        raise Problem("The plan has mistakes in it.", "\n".join(wrong))
    for line in style.check(board["style"]):
        say(f"! {line}")


# ---------------------------------------------------------------- how long

def _said(visual: Dict[str, Any]) -> List[str]:
    """Everything a beat puts into words, a page of its own included."""
    return [*adscenes.texts(visual), *adscenes.written(visual.get("markup", "")), *(visual.get("says") or [])]


def reading(visual: Dict[str, Any]) -> float:
    """Seconds a stranger needs to take the words in, on a phone, the first time."""
    count = sum(len(text.split()) for text in _said(visual))
    return 0.4 + 0.27 * count if count else 0.0


def natural(visual: Dict[str, Any]) -> float:
    """How long a beat lasts when nobody says: as long as it takes to read and to see."""
    kind, read = visual["kind"], reading(visual)
    pictures = len(visual.get("files") or [])
    least = {"photo": 1.4, "product": 1.9, "photos": pictures * 0.55 if visual.get("how", "cuts") == "cuts" else 1.2 + pictures * 0.3, "title": 1.3, "list": 1.6, "price": 2.0, "end": 2.6, "custom": 2.5}[kind]
    return round(min(LONGEST, max(least, read + {"price": 0.6, "end": 1.0, "photo": 0.2}.get(kind, 0.3))), 2)


def _set_lengths(board: Dict[str, Any], fps: Fraction) -> None:
    """Whole frames for every beat, together exactly the length that was asked for."""
    beats, total = board["beats"], board["length"]
    free = sum(natural(beat["visual"]) for beat in beats if "seconds" not in beat)
    share = (total - sum(beat.get("seconds", 0) for beat in beats)) / free if total and free else 1.0
    edge, last = 0.0, 0
    for beat in beats:
        edge += beat["seconds"] if "seconds" in beat else natural(beat["visual"]) * share
        until = round(edge * fps)
        beat["frames"], last = until - last, until
        beat["line"] = " / ".join(adscenes.texts(beat["visual"]))
    board["frames"] = last


# ---------------------------------------------------------------- their words

TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+(?:['’][^\W\d_]+)*|[€$£¥₹%]")


def _tokens(text: str) -> List[str]:
    """Words, amounts and currency signs, each on its own, so that €29 and 29 € are the same and €29 and $29 are not."""
    found = []
    for token in TOKEN.findall(text.lower().replace("’", "'")):
        if token[0].isdigit():
            whole, part = re.fullmatch(r"(.*?)(?:[.,](\d{1,2}))?", token).groups()  # type: ignore[union-attr]
            token = re.sub(r"\D", "", whole) + (f".{part.ljust(2, '0')}" if part and int(part) else "")
        found.append(token)
    return found


def not_theirs(words: str, visual: Dict[str, Any]) -> List[str]:
    """Lines on screen with a word, a number or a sign that the person never gave."""
    given = set(_tokens(words))
    return [text for text in _said(visual) if set(_tokens(text)) - given]


# ---------------------------------------------------------------- drawing it

def laid_out(beats: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Where every beat plays. The player works this out as well: laidOut in player/js/beats.js."""
    placed, at = [], 0
    for beat in beats:
        placed.append({"id": beat["id"], "from": at, "to": at + beat["frames"], "words": [], "line": beat["line"]})
        at += beat["frames"]
    return placed


class Easel:
    """Everything needed to build the scenes of one ad from its storyboard. The counterpart of board.Easel."""
    lacks = "Picture needed"

    def __init__(self, video: Video) -> None:
        self.video, self.meta, self.words = video, video.meta, []  # type: Video, Dict[str, Any], List[Any]
        self.board = video.need("storyboard", f"Make it with: ve.py board {video.slug} --plan plan.json")
        self.timeline = cutlist.Timeline([{"id": "c1", "in": 0, "out": self.board["frames"]}], video.fps)
        self.given, self.album, self.placed = material(video), Album(video), laid_out(self.board["beats"])
        self.beats, self.find = {beat["id"]: beat for beat in self.board["beats"]}, Finder(video, self.given)

    def beat(self, place: Dict[str, Any]) -> scenes.Beat:
        return scenes.Beat(place["id"], place["to"] - place["from"], self.video.fps, [], [], last=place is self.placed[-1])

    def visual(self, name: str) -> Dict[str, Any]:
        visual = self.beats[name]["visual"]
        return {**visual, "markup": (self.video.dir / visual["page"]).read_text("utf-8")} if visual["kind"] == "custom" else visual

    def shown(self, visual: Dict[str, Any]) -> Dict[str, adscenes.Picture]:
        """The pictures a visual uses that are there and can be read."""
        paths = {name: self.find(name) for name in adscenes.files_of(visual)}
        return {name: (path, self.album.facts(path)) for name, path in paths.items() if path}

    def missing(self, visual: Dict[str, Any]) -> str:
        gone = [name for name in adscenes.files_of(visual) if not self.find(name)]
        if gone or (visual["kind"] in ("photo", "product") and not visual.get("file")) or (visual.get("needs") and not adscenes.files_of(visual)):
            return str(visual.get("needs") or ", ".join(gone))
        return ""

    def advice(self, beat: scenes.Beat, visual: Dict[str, Any]) -> List[str]:
        lines, needs, foreign = [], reading(visual), not_theirs(self.given.words, visual)
        if foreign:
            stop = "" if foreign[-1][-1:] in tuple(".!?…") else "."
            lines.append(f"Not from your text: {', '.join(f'“{text}”' for text in foreign)}{stop} Check that {'it is' if len(foreign) == 1 else 'they are'} true and wanted.")
        if needs * 0.72 > beat.seconds:
            lines.append(f"A lot to read in {beat.seconds:.1f} s: give it about {needs:.1f} s, or use fewer words.")
        if visual["kind"] == "photos" and visual.get("how", "cuts") == "cuts" and beat.seconds / len(visual["files"]) < 0.3:
            lines.append(f"Each picture is up for only {beat.seconds / len(visual['files']):.1f} s: too short to see what it is.")
        return lines

    def music_there(self) -> bool:
        return bool(self.board["music"]) and self.video.project.absolute(self.board["music"]["file"]).is_file()

    def music_print(self) -> Any:
        """The music as the finished videos depend on it: another file under the same name counts as a change."""
        music = self.board["music"]
        path = self.video.project.absolute(music["file"]) if music else None
        return [music["start"], fingerprint(path) if path.is_file() else "gone", *([music["fade"]] if "fade" in music else [])] if path else None

    def remarks(self) -> List[str]:
        """What to know about the ad as a whole."""
        calm = sum(natural(beat["visual"]) if "seconds" not in beat else beat["seconds"] for beat in self.board["beats"])
        lines = [f"It moves fast: reading everything at ease takes about {calm:.0f} s. Fewer words or fewer beats would calm it down."] if calm > self.timeline.seconds * 1.3 else []
        if not self.given.words:
            lines.append("They gave no words, so every line on screen is a proposal of yours.")
        music, end, long = self.board["music"], self.timeline.seconds, lambda length: f"{length:g} s" if length else "as long as its words need"
        if music is None and self.given.music:
            lines.append(f"There is music now ({self.given.music.name}), and this storyboard is silent. Put it under the ad with a change that says \"music\": true.")
        if self.meta["length"] != self.board["length"]:
            lines.append(f"The ad should be {long(self.meta['length'])} now, and this storyboard was made to be {long(self.board['length'])}. A change that gives the \"length\" brings them together.")
        if music:
            try:
                left = sound.music_left(self.video, music, round(music["start"] * AUDIO_RATE)) / AUDIO_RATE
                lines += [f"The music ends at {clock(max(0.0, left))} and the ad at {clock(end)}, so the rest is silent. Start the music earlier, take another piece, or make the ad shorter."] if left < end - 0.5 else []
            except Problem as problem:
                lines.append(f"{problem} {problem.fix}")
            pulse, fps = 60 / music["bpm"] if music.get("bpm") else 0, float(self.video.fps)
            late = [place["id"] for place in self.placed[1:] if pulse and abs(math.remainder(place["from"] / fps, pulse)) > 1.01 / fps]
            if late:
                lines.append(f"{', '.join(late)}: {'starts' if len(late) == 1 else 'start'} between two beats of the music. One beat lasts {pulse:.6f} s, so give the scenes \"seconds\" that are a multiple of that.")
        return lines

    def summary(self) -> str:
        """What the ad sounds like, for the last line of the storyboard."""
        music = self.board["music"]
        return f"music: {Path(music['file']).name}{' from ' + clock(music['start']) if music['start'] else ''}" if music else "no sound"

    def _scene(self, place: Dict[str, Any], name: str, still: bool) -> Tuple[scenes.Scene, Dict[str, adscenes.Use]]:
        visual = self.visual(place["id"])
        return adscenes.build(self.beat(place), visual, self.board["style"], name, self.shown(visual), still, first=place is self.placed[0], pulses=self.pulses(place))

    def pulses(self, place: Dict[str, Any]) -> List[float]:
        """When the music has a beat while a scene is up, in the scene's own seconds. One that falls on the cut itself is left out. Nothing when nobody said how fast the music is."""
        bpm, opens, closes = (self.board["music"] or {}).get("bpm"), place["from"] / self.video.fps, place["to"] / self.video.fps
        if not bpm:
            return []
        beat = 60 / bpm
        moments = [number * beat - float(opens) for number in range(math.ceil(float(opens) / beat), math.ceil(float(closes) / beat))]
        return [round(moment, 4) for moment in moments if moment > min(0.12, beat / 4)]

    def sketch(self, place: Dict[str, Any], name: str) -> Tuple[scenes.Scene, Dict[str, Tuple[str, Callable[[Path], Any]]]]:
        """The scene for a still, and for each file its page uses the name it is kept under and how to make it."""
        scene, uses = self._scene(place, name, True)
        return scene, {file: (f"picture-{digest(self._key(*use))}{Path(file).suffix}", lambda out, use=use: self._copy(*use, out)) for file, use in uses.items()}

    def clip(self, place: Dict[str, Any], name: str) -> Tuple[scenes.Scene, Dict[str, Tuple[str, Callable[[Path], Any]]]]:
        """The scene as it is rendered, and for each file its page uses a fingerprint and how to make it."""
        scene, uses = self._scene(place, name, False)
        return scene, {file: (digest(self._key(*use)), lambda out, use=use: self._copy(*use, out)) for file, use in uses.items()}

    def _copy(self, path: Path, width: int, free: bool, out: Path) -> None:
        self.album.ready(path, width, out, free)

    def _key(self, path: Path, width: int, free: bool) -> List[Any]:
        return [MADE, self.album.print(path), width, *(["cut out"] if free else [])]


def must_be_complete(video: Video) -> None:
    """A finished ad has no place for a card that says a picture is needed."""
    easel = Easel(video)
    gone = [f"{name}: {needed}" for name, beat in easel.beats.items() for needed in [easel.missing(beat["visual"])] if needed]
    if gone:
        raise Problem("Some pictures are still missing, so nothing is rendered yet.", "\n".join([*gone, "Put them beside the others and name them in a change to the storyboard, or give those beats something else to show."]))


def wanted(video: Video) -> Optional[List[Any]]:
    """What the stills have to be drawn from: the storyboard and the pictures. None without a storyboard."""
    board = video.read("storyboard")
    if not board:
        return None
    find = Finder(video)
    files = [find(name) for beat in board["beats"] for name in adscenes.files_of(beat["visual"])]
    return [0, board["version"], digest([[path.name, path.stat().st_mtime_ns, path.stat().st_size] if path else None for path in files], find.given.words)]


def make_ready(video: Video) -> None:
    """What the player plays while the storyboard is reviewed: the same sound the finished videos get."""
    board = video.read("storyboard")
    if not board:
        return
    easel, out = Easel(video), video.work / "player.wav"
    music = board["music"] if easel.music_there() else None                     # gone: the storyboard says so, and rendering waits for it
    level, note = board["style"].get("sound", {}).get("level"), video.work / "sound.json"
    key = digest(easel.music_print(), easel.timeline.frames, level)
    with alone(video.work / "light.lock"):
        if out.is_file() and (load_json(note) or {}).get("key") == key:
            return
        whole = video.work / "preview.wav"
        sound.programme(video, easel.timeline, whole, level, music)
        light = read_sound(whole, PLAYER_RATE)
        save_wav(out, light, PLAYER_RATE)
        write_atomic(video.work / "peaks.bin", peaks(light, PLAYER_RATE).tobytes())
        whole.unlink()
        save_json(note, {"key": key})


# ---------------------------------------------------------------- what Claude reads

def describe(video: Video) -> str:
    """Their words and pictures, ready to plan with."""
    given, album, lines, meta = material(video), Album(video), [], video.meta
    looked = album.look_at([*given.pictures, *([given.logo] if given.logo else [])])
    lines.append(f"Their words{f' ({given.words_from})' if given.words_from else ''}:" if given.words else "! No words yet. Give them with --text \"…\", or put a text file beside the pictures.")
    lines += [f"    {line.strip()}" for line in given.words.splitlines() if line.strip()]
    lines.append(f"Pictures ({len(given.pictures)}):" if given.pictures else "! No pictures yet.")
    for path in given.pictures:
        found = looked[path]
        lines.append(f"  ! {path.name}: {found} {found.fix}" if isinstance(found, Problem) else f"    {path.name:<32} {found.width}×{found.height}, {found.words}")
    if given.logo:
        found = looked[given.logo]
        lines.append(f"  ! Logo {given.logo.name}: {found} {found.fix}" if isinstance(found, Problem) else f"Logo: {given.logo.name}, {found.width}×{found.height}, {found.words}")
    else:
        lines.append(f"Logo: none, so the closing card shows the name “{meta['title']}”.")
    if given.music:
        lines.append(f"Music: {given.music.name}, {clock(probe(given.music).duration)}")
    elif len(given.songs) > 1 and meta["music"] != "none":
        lines.append(f"! Which music? {', '.join(path.name for path in given.songs)}. Choose with --music.")
    else:
        lines.append("Music: none, so the ad will be silent.")
    if given.others:
        lines.append(f"! Not used: {', '.join(path.name for path in given.others[:8])}{f' and {len(given.others) - 8} more' if len(given.others) > 8 else ''}. {TAKES}")
    lines.append(f"Length: {meta['length']:g} s" if meta["length"] else "Length: as long as the words take to read")
    good = [path for path, found in looked.items() if not isinstance(found, Problem)]
    lines += [f"Look at them: {path}" for path in (sheets(album, good) if good else [])]
    return "\n".join(lines)


def skeleton(video: Video) -> Dict[str, Any]:
    """A first plan to fill in: their lines beside their pictures, in the order they gave them."""
    given = material(video)
    words, shown = [line.strip() for line in given.words.splitlines() if line.strip()], [path.name for path in given.pictures]
    beats: List[Dict[str, Any]] = [{"visual": {"kind": "photo", "file": name, **({"text": words[index]} if index < len(words) else {})}, "why": ""} for index, name in enumerate(shown)]
    beats += [{"visual": {"kind": "title", "text": line}, "why": ""} for line in words[len(shown):-1]]
    beats.append({"visual": {"kind": "end", **({"text": words[-1]} if len(words) > len(shown) else {})}, "why": ""})
    return {"length": video.meta["length"], "beats": beats}
