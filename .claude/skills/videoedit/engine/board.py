"""The storyboard: which stretch of speech gets which visual, and a drawn still of each one.

A beat is anchored to its opening word, not to a time. When the cut is trimmed, every beat finds
its place again: if its opening word went, it starts at the next word it still has, and if all its
words went it rests, unseen, until some of them come back. Beat IDs are never reused.
"""
from __future__ import annotations

import copy
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import ads, cutlist, rough, scenes, style
from .core import FORMATS, IMAGE_TYPES, VIDEO_TYPES, Problem, Video, alone, changed_visual, clock, digest, fingerprint, load_json, merge, now, save_json, say
from .doctor import ask_browser
from .media import from_saved, moving, probe, still, surroundings
from .takes import ends_sentence

LEAD = 0.12                                                   # seconds a beat starts before its opening word
EARLY = 0.002                                                 # a reframing lands this much before its frame, so rounding can never make it a frame late
STILL_SCALE = 0.5
STILL_BOX = (1920, 1920)                                      # the most a frame grabbed for a still may measure
GRAB = 2                                                      # raise when frames are taken from footage in another way: every still is then drawn again
USUAL_FACE = 0.4                                              # height of a talking head, as a share of the shorter side of the picture
IDEAL, SHORT, TINY, LONGEST = 5.0, 1.8, 1.1, 8.0              # seconds, for the suggested split


# ---------------------------------------------------------------- where each beat plays in the current cut

def resolve(beats: Sequence[Dict[str, Any]], words: Sequence[Dict[str, Any]], timeline: cutlist.Timeline, spelling: Dict[str, str]) -> List[Dict[str, Any]]:
    """Beats that play, in order, as whole edit frames [from, to). player/js/beats.js does the same sums.

    A beat's edges are worked out on the recording's own clock, so a trim somewhere else never moves them inside the
    recording, and the beat's finished clip stays valid.
    """
    playing, place = timeline.words(words, spelling), {word["id"]: index for index, word in enumerate(words)}
    ordered = sorted(beats, key=lambda beat: place[beat["anchor"]["word"]])
    clips = {clip["id"]: (clip, start) for clip, start in zip(timeline.clips, timeline.starts)}
    placed: List[Dict[str, Any]] = []
    for index, beat in enumerate(ordered):
        first = 0 if index == 0 else place[beat["anchor"]["word"]]
        last = place[ordered[index + 1]["anchor"]["word"]] if index + 1 < len(ordered) else len(words)
        mine = [k for k, word in enumerate(playing) if first <= place[word["id"]] < last]
        if not mine:
            continue
        opening, before = playing[mine[0]], playing[mine[0] - 1] if mine[0] else None
        clip, start = clips[opening["clip"]]
        if before is None:
            start = 0
        elif before["clip"] == opening["clip"]:
            start += math.floor(max(before["source"][1], opening["source"][0] - LEAD) * float(timeline.fps) + 0.5) - clip["in"]
        if placed:
            start = max(start, placed[-1]["from"] + 1)
            placed[-1]["to"] = start
        placed.append({"id": beat["id"], "from": start, "to": timeline.frames, "words": [playing[k]["id"] for k in mine], "line": " ".join(playing[k]["text"] for k in mine)})
    return placed


def scene_beat(place: Dict[str, Any], words: Sequence[Dict[str, Any]], timeline: cutlist.Timeline, spelling: Dict[str, str]) -> scenes.Beat:
    """A placed beat with its words and jumps on its own clock."""
    rate, mine = float(timeline.fps), set(place["words"])
    length = (place["to"] - place["from"]) / rate
    shift = {clip["id"]: (start - clip["in"] - place["from"]) / rate for clip, start in zip(timeline.clips, timeline.starts)}
    heard = [{"id": word["id"], "text": word["text"], **{name: round(min(length, max(0.0, moment + shift[word["clip"]])), 3) for name, moment in zip(("start", "end"), word["source"])}}
             for word in timeline.words(words, spelling) if word["id"] in mine]
    joins = [round((begin - place["from"]) / rate - EARLY, 4) for _, _, begin in timeline.runs() if place["from"] < begin < place["to"]]
    return scenes.Beat(place["id"], place["to"] - place["from"], timeline.fps, heard, joins, last=place["to"] == timeline.frames)


# ---------------------------------------------------------------- a first split, for whoever plans the visuals

def suggest(words: Sequence[Dict[str, Any]], timeline: cutlist.Timeline, spelling: Dict[str, str]) -> List[List[Dict[str, Any]]]:
    """Playing words in beats of one thought each: sentences, with tiny ones joined and long ones divided at a breath."""
    playing = timeline.words(words, spelling)
    sentences: List[List[Dict[str, Any]]] = [[]]
    for left, word in zip([None, *playing], playing):
        if left and (ends_sentence(left["text"]) or word["start"] - left["end"] > 0.7 or (word["clip"] != left["clip"] and word["text"][:1].isupper())):
            sentences.append([])
        sentences[-1].append(word)
    length = lambda group: group[-1]["end"] - group[0]["start"]
    beats = [part for sentence in sentences if sentence for part in _divide(sentence, length)]
    while True:
        joins = []
        for index, (left, right) in enumerate(zip(beats, beats[1:])):
            gap, short = right[0]["start"] - left[-1]["end"], min(length(left), length(right))
            if length(left) + length(right) < IDEAL and (short < TINY and gap < 0.7 or short < SHORT and gap < 0.35):
                joins.append((gap, index))
        if not joins:
            return beats
        at = min(joins)[1]
        beats[at:at + 2] = [beats[at] + beats[at + 1]]


def _divide(sentence, length) -> List[List[Dict[str, Any]]]:
    if length(sentence) <= LONGEST or len(sentence) < 6:
        return [sentence]
    middle = (sentence[0]["start"] + sentence[-1]["end"]) / 2

    def cost(at: int) -> float:
        left, right = sentence[at - 1], sentence[at]
        breath = (right["start"] - left["end"]) + (0.5 if left["text"][-1:] in ",;:" else 0)
        return abs(right["start"] - middle) / length(sentence) - breath
    at = min(range(3, len(sentence) - 2), key=cost)
    return _divide(sentence[:at], length) + _divide(sentence[at:], length)


# ---------------------------------------------------------------- planning

def save_plan(video: Video, plan: Dict[str, Any], change: bool = False, drop: Sequence[str] = (), note: str = "") -> Dict[str, Any]:
    """Make the board from a plan, or change only the beats a plan names. The words decide where each beat starts."""
    if video.ad:
        return ads.save_plan(video, plan, change, drop, note)
    words, old = video.need("transcript", f"Run: ve.py rough {video.slug}")["words"], video.read("storyboard")
    video.need("cuts", f"Run: ve.py rough {video.slug}")
    if change and not old:
        raise Problem(f"“{video.slug}” has no storyboard to change yet.", "Make it first, with --plan.")
    board = copy.deepcopy(old) if old else {
        "version": 0, "made": now(), "formats": list(FORMATS), "face": find_face(video), "style": style.starting_style(), "reference": None, "next": 1, "beats": [], "heard": {}, "approved": None}
    for key in ("face", "formats", "reference"):
        if key in plan:
            board[key] = plan[key]
    if "style" in plan:
        board["style"] = merge(board["style"], plan["style"])
    beats = [beat for beat in board["beats"] if beat["id"] not in drop]
    unknown = [name for name in drop if name not in {beat["id"] for beat in board["beats"]}]
    if unknown:
        raise Problem(f"There is no beat {', '.join(unknown)}.", "Beats: " + ", ".join(beat["id"] for beat in board["beats"]))
    fresh = [_read_beat(entry, index, words, beats) for index, entry in enumerate(plan.get("beats", []), 1)]
    if not change and "beats" in plan:
        beats = [beat for beat in beats if beat["id"] in {entry["id"] for entry in fresh}]
    for entry in fresh:
        if not entry["id"]:
            entry["id"], board["next"] = f"b{board['next']}", board["next"] + 1
        beats = [beat for beat in beats if beat["id"] != entry["id"]] + [entry]
    order = {word["id"]: index for index, word in enumerate(words)}
    board["beats"] = sorted(beats, key=lambda beat: order[beat["anchor"]["word"]])
    _check(video, board, words)
    board["heard"] = {name: [words[order[name]]["text"], words[order[name]]["start"]] for name in sorted(_mentioned(board))}
    board["version"] += 1
    video.carry_approval(board, "storyboard", note)
    video.write("storyboard", board)
    video.keep_history("storyboard", board)
    return board


def _read_beat(entry: Dict[str, Any], index: int, words: Sequence[Dict[str, Any]], beats: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """One beat of a plan. The same ID, or the same opening word, means the same beat as before."""
    known = {beat["id"]: beat for beat in beats}
    before = known.get(entry.get("id", ""))
    if entry.get("id") and not before:
        raise Problem(f"Beat {index} of the plan says it is {entry['id']}, which is not on the board.", "Leave the id out for a new beat. On the board: " + (", ".join(known) or "nothing yet"))
    if not entry.get("at") and not before:
        raise Problem(f"Beat {index} of the plan has no opening word.", 'Give it one, like "at": "w12". See them with: ve.py beats <video>')
    anchor = before["anchor"]["word"] if before and not entry.get("at") else _word(entry["at"], words, f"beat {index}")
    before = before or next((beat for beat in beats if beat["anchor"]["word"] == anchor), None)
    visual = changed_visual((before or {}).get("visual"), entry.get("visual")) or {"kind": "talk"}
    place = int(anchor[1:]) - 1
    return {"id": before["id"] if before else "", "anchor": {"word": anchor, "text": " ".join(word["text"] for word in words[place:place + 4])},
            "visual": _names(visual, words, f"beat {index}"), "why": str(entry.get("why", (before or {}).get("why", "")))[:400]}


def _word(text: Any, words: Sequence[Dict[str, Any]], where: str) -> str:
    digits = str(text).strip().lower().lstrip("w")
    if not digits.isdigit() or not 1 <= int(digits) <= len(words):
        raise Problem(f"“{text}” in {where} is not a word of this recording.", f"Words run from w1 to w{len(words)}.")
    return words[int(digits) - 1]["id"]


def _names(value: Any, words: Sequence[Dict[str, Any]], where: str) -> Any:
    """Every word a visual points at (`at`, `stress`), however deep, as a full word ID."""
    if isinstance(value, dict):
        return {key: _word(item, words, where) if key == "at" and item else [_word(one, words, where) for one in item] if key == "stress" else _names(item, words, where) for key, item in value.items()}
    return [_names(item, words, where) for item in value] if isinstance(value, list) else value


def _mentioned(board: Dict[str, Any]) -> set:
    found = {beat["anchor"]["word"] for beat in board["beats"]}

    def walk(value: Any) -> None:
        for key, item in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
            if key == "at" and item:
                found.add(item)
            found.update(item if key == "stress" else ())
            walk(item)
    for beat in board["beats"]:
        walk(beat["visual"])
    return found


def follow(video: Video) -> None:
    """After a second transcription words have new IDs: point every beat at the same words again."""
    board = video.read("storyboard")
    if not board or video.ad:
        return
    words, plain = video.need("transcript", "")["words"], lambda text: "".join(letter for letter in text.lower() if letter.isalnum())

    def twin(name: str) -> int:
        text, start = board["heard"][name]
        return min(range(len(words)), key=lambda index: abs(words[index]["start"] - start) + (0 if plain(words[index]["text"]) == plain(text) else 3.0))

    def rename(value: Any, first: int, last: int) -> Any:
        new = lambda name: words[min(max(twin(name), first), last)]["id"]
        if isinstance(value, dict):
            return {key: new(item) if key == "at" and item else [new(one) for one in item] if key == "stress" else rename(item, first, last) for key, item in value.items()}
        return [rename(item, first, last) for item in value] if isinstance(value, list) else value

    places: List[int] = []
    for beat in board["beats"]:
        places.append(max(twin(beat["anchor"]["word"]), places[-1] + 1 if places else 0))
    kept = [(beat, place) for beat, place in zip(board["beats"], places) if place < len(words)]
    ends = [place - 1 for _, place in kept[1:]] + [len(words) - 1]
    board["beats"] = [{**beat, "anchor": {"word": words[place]["id"], "text": " ".join(word["text"] for word in words[place:place + 4])}, "visual": rename(beat["visual"], place if index else 0, end)}
                      for index, ((beat, place), end) in enumerate(zip(kept, ends))]
    order = {word["id"]: word for word in words}
    board["heard"] = {name: [order[name]["text"], order[name]["start"]] for name in sorted(_mentioned(board))}
    video.write("storyboard", board)


def _check(video: Video, board: Dict[str, Any], words: Sequence[Dict[str, Any]]) -> None:
    """Refuse a board that could not be drawn, listing everything wrong with it at once."""
    wrong: List[str] = []
    face = board["face"]
    if not (isinstance(face, list) and len(face) == 3 and all(isinstance(value, (int, float)) and 0 < value < 1 for value in face)):
        wrong.append('the face should be [x, y, height] as shares of the recording, like [0.5, 0.42, 0.36]')
    beats, order = board["beats"], {word["id"]: index for index, word in enumerate(words)}
    if not beats:
        wrong.append("the board has no beats")
    if len({beat["anchor"]["word"] for beat in beats}) != len(beats):
        wrong.append("two beats open on the same word")
    if [name for name in board["formats"] if name not in FORMATS] or not board["formats"]:
        wrong.append(f"formats should be some of {', '.join(FORMATS)}")
    for index, beat in enumerate(beats):
        visual, name = beat["visual"], beat["id"]
        kind = visual.get("kind")
        if kind not in scenes.KINDS:
            wrong.append(f"{name}: “{kind}” is not a kind of visual. Kinds: {', '.join(scenes.KINDS)}")
            continue
        wrong += [f"{name}: a {kind} needs “{key}”" for key in scenes.REQUIRED.get(kind, []) if not visual.get(key) and visual.get(key) != 0]
        first, last = 0 if index == 0 else order[beat["anchor"]["word"]], order[beats[index + 1]["anchor"]["word"]] if index + 1 < len(beats) else len(words)
        wrong += [f"{name}: {word} is outside this beat ({words[first]['id']} to {words[last - 1]['id']})" for word in _mentioned({"beats": [beat]}) if not first <= order[word] < last]
        if kind == "custom" and visual.get("page") and not (video.dir / visual["page"]).is_file():
            wrong.append(f"{name}: there is no file {visual['page']} in videos/{video.slug}/")
        if kind == "list" and visual.get("items") and not all(isinstance(item, dict) and item.get("text") for item in visual["items"]):
            wrong.append(f'{name}: each list item needs a text, like {{"text": "Cut the dead air", "at": "w55"}}')
        if kind == "compare" and not all(isinstance(visual.get(side), dict) and visual[side].get("name") and visual[side].get("text") for side in ("left", "right")):
            wrong.append(f"{name}: both sides of a compare need a name and a text")
    if wrong:
        raise Problem("The plan has mistakes in it.", "\n".join(wrong))
    for line in style.check(board["style"]):
        say(f"! {line}")


# ---------------------------------------------------------------- footage

def footage_file(video: Video, visual: Dict[str, Any]) -> Optional[Path]:
    """The B-roll a visual asks for, or None while it is missing."""
    if visual["kind"] not in scenes.NEEDS_MEDIA or not visual.get("file"):
        return None
    try:
        return video.project.find_media(visual["file"], video.project.broll, VIDEO_TYPES | IMAGE_TYPES)
    except Problem:
        return None


def wanted(video: Video) -> Optional[List[Any]]:
    """What the stills have to be drawn from: cut version, board version and the footage in B-roll/. None without a storyboard."""
    if video.ad:
        return ads.wanted(video)
    cuts, board = video.read("cuts"), video.read("storyboard")
    if not cuts or not board:
        return None
    files = [footage_file(video, beat["visual"]) for beat in board["beats"] if beat["visual"].get("file")]
    return [cuts["version"], board["version"], digest([[path.name, path.stat().st_mtime_ns, path.stat().st_size] if path else None for path in files])]


def drawn(video: Video) -> Dict[str, Any]:
    """The stills as they were last drawn."""
    return load_json(video.work / "board.json", {}) or {}


def missing(video: Video, visual: Dict[str, Any]) -> str:
    """What still has to be filmed or found, in the words of the plan."""
    if visual["kind"] not in scenes.NEEDS_MEDIA or footage_file(video, visual):
        return ""
    named = f" Put it in B-roll/ as {visual['file']}." if visual.get("file") else " Put it in B-roll/ and tell Claude its name."
    return visual["needs"].rstrip(".") + "." + named


def find_face(video: Video) -> List[float]:
    """A guess at the face, from what moves in the picture: its middle and its height. A plan can correct it after a look at a still."""
    import numpy as np
    from .core import ffmpeg
    wide, high, source = 96, 54, video.meta["source"]
    height = round(USUAL_FACE * min(1.0, source["width"] / source["height"]), 3)
    raw = np.frombuffer(ffmpeg("-i", rough.light_copy(video), "-vf", f"select='not(mod(n,{max(1, video.meta['frames'] // 60)}))+not(mod(n-3,{max(1, video.meta['frames'] // 60)}))',scale={wide}:{high},format=gray",
                               "-fps_mode", "passthrough", "-f", "rawvideo", "-", what="Looking for the speaker"), np.uint8)
    pictures = raw[: len(raw) // (wide * high) * wide * high].reshape(-1, high, wide).astype(np.float32)
    if len(pictures) < 4:
        return [0.5, 0.42, height]
    moved = np.abs(pictures[1::2][: len(pictures) // 2] - pictures[0::2][: len(pictures) // 2]).clip(0, 60)
    energy = np.median(moved, axis=0) + 0.25 * moved.mean(axis=0)
    energy[energy < np.percentile(energy, 80)] = 0
    if energy.sum() <= 0:
        return [0.5, 0.42, height]
    columns, window = energy.sum(axis=0), round(wide * 0.3)
    running = np.convolve(columns, np.ones(window), "valid")
    at = int(np.argmax(running))                               # the busiest third of the picture; a lamp or a clock elsewhere is ignored
    if running[at] < 0.55 * columns.sum():
        return [0.5, 0.42, height]
    here = energy[:, at:at + window]
    x = float((here.sum(axis=0) * (np.arange(at, at + window) + 0.5)).sum() / here.sum() / wide)
    y = float((here.sum(axis=1) * (np.arange(high) + 0.5)).sum() / here.sum() / high)
    return [round(x, 3), round(min(0.6, max(0.25, y)), 3), height]


# ---------------------------------------------------------------- drawing the stills

def easel_of(video: Video) -> Any:
    """The right easel for this video. Both kinds answer to the same names."""
    return ads.Easel(video) if video.ad else Easel(video)


class Easel:
    """Everything needed to build scenes for one video at its current cut and board."""
    lacks = "Missing footage"

    def __init__(self, video: Video) -> None:
        self.video, self.meta = video, video.meta
        self.words = video.need("transcript", f"Run: ve.py rough {video.slug}")["words"]
        self.cuts = video.need("cuts", f"Run: ve.py rough {video.slug}")
        self.board = video.need("storyboard", f"Make it with: ve.py board {video.slug} --plan plan.json")
        self.timeline = rough.timeline_of(video, self.cuts)
        self.placed = resolve(self.board["beats"], self.words, self.timeline, self.cuts["spelling"])
        self.beats = {beat["id"]: beat for beat in self.board["beats"]}
        self.seen: Dict[Path, Any] = {}

    def beat(self, place: Dict[str, Any]) -> scenes.Beat:
        return scene_beat(place, self.words, self.timeline, self.cuts["spelling"])

    def visual(self, name: str) -> Dict[str, Any]:
        visual = self.beats[name]["visual"]
        if visual["kind"] == "custom":
            visual = {**visual, "markup": (self.video.dir / visual["page"]).read_text("utf-8")}
        return visual

    def media(self, path: Path) -> Any:
        if path not in self.seen:
            self.seen[path] = probe(path)
        return self.seen[path]

    def take(self, name: str, visual: Dict[str, Any]) -> scenes.Footage:
        source, (x, y, height) = self.meta["source"], visual.get("face") or self.board["face"]
        return scenes.Footage(name, source["width"], source["height"], (x, y), height)

    def roll(self, name: str, path: Path, visual: Dict[str, Any]) -> scenes.Footage:
        media = self.media(path)
        return scenes.Footage(name, media.width, media.height, tuple(visual.get("media_focus", (0.5, 0.5))))  # type: ignore[arg-type]

    def remarks(self) -> List[str]:
        return []

    def missing(self, visual: Dict[str, Any]) -> str:
        return missing(self.video, visual)

    def advice(self, beat: scenes.Beat, visual: Dict[str, Any]) -> List[str]:
        return _advice(self, beat, visual, footage_file(self.video, visual))

    def sketch(self, place: Dict[str, Any], name: str) -> Tuple[scenes.Scene, Dict[str, Tuple[str, Callable[[Path], Any]]]]:
        """The scene for a still, and for each file its page uses the name it is kept under and how to make it."""
        video, beat, visual, recording = self.video, self.beat(place), self.visual(place["id"]), from_saved(self.meta["source"])
        path = footage_file(video, visual)
        shot = ("media.jpg" if moving(path, self.media(path)) else "media.png") if path else ""
        take, media = self.take("take.jpg", visual), self.roll(shot, path, visual) if path else None
        scene = scenes.build(beat, visual, self.board["style"], name, take, media, still=True)
        frame = self.timeline.to_source(place["from"] + int(scene.settled * float(video.fps)))
        second = (frame - 0.5) / float(video.fps)
        files: Dict[str, Tuple[str, Callable[[Path], Any]]] = {"take.jpg": (f"take-{frame}-{GRAB}.jpg", lambda out: still(video.source, second, out, STILL_BOX, recording))}
        if "assets/around.png" in scene.html:
            files["around.png"] = (f"around-{frame}-{GRAB}.png", lambda out: surroundings(video.source, second, out, recording))
        if path:
            moment = min(float(visual.get("start", 0)) + scene.settled, max(0.0, self.media(path).duration - 0.1)) if shot.endswith("jpg") else 0.0
            files[shot] = (f"media-{digest(GRAB, fingerprint(path), round(moment, 2))}{Path(shot).suffix}", lambda out: still(path, moment, out, STILL_BOX, self.media(path)))
        return scene, files


def start_of(video: Video, name: str) -> float:
    """The second of the edit at which a beat opens."""
    easel = easel_of(video)
    place = next((place for place in easel.placed if place["id"] == name), None)
    if not place:
        raise Problem(f"There is no beat {name} playing.", "Beats: " + ", ".join(place["id"] for place in easel.placed))
    return float(place["from"] / video.fps)


def draw(video: Video) -> Dict[str, Any]:
    """Bring every still up to date with the cut and the board. Only what changed is drawn again."""
    if video.ad:
        ads.make_ready(video)
    with alone(video.work / "board.lock"):
        return _draw(video)


def _draw(video: Video) -> Dict[str, Any]:
    source, easel, pages = wanted(video), easel_of(video), video.work / "pages"
    style.put_assets(video.project, pages / "assets", easel.board["style"])
    grabs: Dict[Path, Callable[[Path], Any]] = {}
    shots, entries, notes = [], {}, drawn(video).get("notes", {})
    for place in easel.placed:
        beat, visual = easel.beat(place), easel.visual(place["id"])
        entry = {"line": place["line"], "frames": beat.frames, "missing": easel.missing(visual), "advice": easel.advice(beat, visual), "stills": {}, "moves": {}, "settled": {}}
        for name in easel.board["formats"]:
            scene, files = easel.sketch(place, name)
            entry["moves"][name] = scene.moves
            entry["advice"] += [line for line in scene.advice if line not in entry["advice"]]
            page = scene.html
            for plain, (exact, make) in files.items():
                grabs[pages / "assets" / exact] = make
                page = page.replace(f"assets/{plain}", f"assets/{exact}")
            still_name = f"{beat.id}-{name}-{digest(page, scene.settled)}.jpg"
            entry["stills"][name], entry["settled"][name] = still_name, scene.settled
            page_file(video, beat.id, name).write_text(page, encoding="utf-8")
            if not (video.work / "board" / still_name).is_file():
                size = FORMATS[name]
                shots.append({"url": page_file(video, beat.id, name).as_uri(), "out": str(video.work / "board" / still_name), "timeline": f"{beat.id}-{name}", "at": scene.settled, "width": size["width"], "height": size["height"]})
        entries[beat.id] = entry
    needed = {path: grab for path, grab in grabs.items() if not path.is_file()} if shots else {}
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda item: item[1](item[0]), needed.items()))
    (video.work / "board").mkdir(parents=True, exist_ok=True)
    if shots:
        found = ask_browser(video.project, {"task": "stills", "pages": shots, "scale": STILL_SCALE})["notes"]
        notes.update({Path(shot["out"]).name: found[shot["timeline"]] for shot in shots})
    notes = {still_name: notes.get(still_name, []) for entry in entries.values() for still_name in entry["stills"].values()}
    for entry in entries.values():
        entry["advice"] += [f"{FORMATS[name]['label']}: {line}" for name, still_name in entry["stills"].items() for line in notes[still_name]]
    result = {"at": now(), "from": source, "beats": entries, "notes": notes}
    save_json(video.work / "board.json", result)
    _tidy(video.work / "board", {name for entry in entries.values() for name in entry["stills"].values()})
    _tidy(pages / "assets", {path.name for path in grabs}, "take-*", "around-*", "media-*", "picture-*")
    return result


def page_file(video: Video, beat: str, name: str) -> Path:
    """The page a still was drawn from."""
    return video.work / "pages" / f"{beat}-{name}.html"


def _tidy(folder: Path, keep: set, *patterns: str) -> None:
    """Remove pictures this module drew and no longer uses."""
    for pattern in patterns or ("*.jpg",):
        for path in folder.glob(pattern):
            if path.name not in keep:
                path.unlink()


def _advice(easel: Easel, beat: scenes.Beat, visual: Dict[str, Any], path: Optional[Path]) -> List[str]:
    lines = []
    if beat.seconds < 1.0 and visual["kind"] != "talk":
        lines.append(f"Only {beat.seconds:.1f} s long: hard to take in.")
    if beat.seconds > 12:
        lines.append(f"{beat.seconds:.0f} s on one visual is long. Think about splitting it.")
    if path and path.suffix.lower() in VIDEO_TYPES:
        left = easel.media(path).duration - float(visual.get("start", 0))
        if left < beat.seconds - 0.05:
            lines.append(f"{path.name} has only {max(0, left):.1f} s to show and this beat lasts {beat.seconds:.1f} s, so it will hold on its last frame.")
    return lines


# ---------------------------------------------------------------- what Claude reads

def describe_split(video: Video) -> str:
    """The suggested beats with every word's ID, ready to plan against."""
    if video.ad:
        return ads.describe(video)
    words, cuts = video.need("transcript", f"Run: ve.py rough {video.slug}")["words"], video.need("cuts", f"Run: ve.py rough {video.slug}")
    lines = []
    for index, group in enumerate(suggest(words, rough.timeline_of(video, cuts), cuts["spelling"]), 1):
        named = " ".join(f"w{int(word['id'][1:])}·{word['text']}" for word in group)
        lines.append(f"{index:>2}. {clock(group[0]['start'])}  {group[-1]['end'] - group[0]['start']:.1f} s  {named}")
    return "\n".join(lines)


def skeleton(video: Video) -> Dict[str, Any]:
    """The suggested split as a plan to fill in."""
    if video.ad:
        return ads.skeleton(video)
    words, cuts = video.need("transcript", "")["words"], video.need("cuts", "")
    groups = suggest(words, rough.timeline_of(video, cuts), cuts["spelling"])
    return {"beats": [{"at": f"w{int(group[0]['id'][1:])}", "line": " ".join(word["text"] for word in group), "visual": {"kind": "talk"}, "why": ""} for group in groups]}


def _moves(moves: Dict[str, str]) -> List[str]:
    """What moves, once when both formats move alike."""
    return list(moves.values())[:1] if len(set(moves.values())) == 1 else [f"{FORMATS[name]['label']}: {text}" for name, text in moves.items()]


def describe(video: Video, drawing: Dict[str, Any]) -> str:
    easel, lines, rate = easel_of(video), [], float(video.fps)
    for number, place in enumerate(easel.placed, 1):
        entry, beat = drawing["beats"][place["id"]], easel.beats[place["id"]]
        lines.append(f"{number:>2}. {place['id']:<4} {clock(place['from'] / rate)}  {(place['to'] - place['from']) / rate:.1f} s  {beat['visual']['kind']}" + (f": “{place['line']}”" if place["line"] else ""))
        lines += [f"        {text}" for text in _moves(entry["moves"])]
        lines += [f"      ! {easel.lacks}: {entry['missing']}"] if entry["missing"] else []
        lines += [f"      ! {line}" for line in entry["advice"]]
    resting = [beat["id"] for beat in easel.board["beats"] if beat["id"] not in drawing["beats"]]
    if resting:
        lines.append(f"Resting, because all their words are trimmed: {', '.join(resting)}")
    lines += [f"! {line}" for line in easel.remarks()]
    gone = sum(bool(entry["missing"]) for entry in drawing["beats"].values())
    lines.append(f"{len(easel.placed)} beats, {easel.timeline.seconds:.1f} s, version {easel.board['version']}, " + ("approved" if easel.board["approved"] else "not approved yet") + (f", {gone} {'still without a picture' if video.ad else 'with missing footage'}" if gone else "") + (f", {easel.summary()}" if video.ad else "") + ".")
    return "\n".join(lines)
