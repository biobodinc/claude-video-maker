"""The rough cut, step by step: bring a recording in, hear it, cut it, check the joins, trim it."""
from __future__ import annotations

import io
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import ads, cutlist, joins
from .core import VIDEO_TYPES, Problem, Project, Video, alone, clock, fingerprint, frame_time, now, say, slugify, write_atomic
from .doctor import DEFAULT_MODEL, model_folder
from .listen import Listener, Room, loudness, transcribe
from .media import LISTEN_RATE, PLAYER_RATE, as_saved, edit_rate, make_proxy, peaks, probe, read_sound, save_wav


def start(project: Project, recording: str, slug: str = "", title: str = "", hook: str = "", reference: str = "",
          language: str = "en", model: str = DEFAULT_MODEL, names: str = "") -> Video:
    """Give a recording its own folder. The original is read, never moved or changed."""
    project.make_folders()
    source = project.find_media(recording, project.raw, VIDEO_TYPES)
    video = Video(project, slugify(slug or title or source.stem))
    if video.read("video") and video.meta["source"]["fingerprint"] != fingerprint(source):
        raise Problem(f"“{video.slug}” already exists and was made from a different recording.", "Pick another name with --name.")
    media = probe(source)
    if not media.width:
        raise Problem(f"{source.name} has no picture.", "Put a video file in raw/.")
    if not media.audio:
        raise Problem(f"{source.name} has no sound, so there is no speech to cut to.")
    clip = project.find_media(reference, project.references, VIDEO_TYPES) if reference else None
    if language != "en" and model.endswith(".en"):
        say(f"! The {model} speech model only knows English, so this video uses {model[:-3]}.")
        model = model[:-3]
    fps = edit_rate(media.fps)
    video.make_folders()
    frames = make_proxy(source, video.work / "preview.mp4", media, fps)
    prepare_sound(video, source)
    video.write("video", {
        "title": title or source.stem.replace("-", " ").replace("_", " ").strip().capitalize(),
        "source": {"path": project.relative(source), "fingerprint": fingerprint(source), "bytes": source.stat().st_size, **as_saved(media)},
        "fps": str(fps), "frames": frames, "hook": hook, "reference": project.relative(clip) if clip else "",
        "language": language, "model": model, "names": names, "pacing": asdict(cutlist.Pacing()), "made": now(),
    })
    say(f"✓ {source.name}: {clock(media.duration)}, {media.summary()}")
    say(f"✓ videos/{video.slug}/ holds everything for this video. The original stays in {source.parent.name}/, untouched.")
    return video


def light_copy(video: Video) -> Path:
    """The small copy of the picture, which the player shows and the checks look at. Made again when it is not there, as after a clone or a clean-up."""
    path = video.work / "preview.mp4"
    if not path.is_file():
        with alone(video.work / "light.lock", "The light copy of the recording is being made. Waiting for it."):
            if not path.is_file():
                say("Making a light copy of the recording")
                video.check_original()
                make_proxy(video.source, path, probe(video.source), video.fps)
    return path


def light_sound(video: Video) -> None:
    """The same for the sound: what the player plays, its waveform, and the loudness the join check goes by."""
    def there() -> bool:
        return all((video.work / name).is_file() for name in ("player.wav", "peaks.bin", "level.npy"))
    if not there():
        with alone(video.work / "light.lock"):
            if not there():
                prepare_sound(video, video.source)


def make_ready(video: Video) -> None:
    """Everything the player needs besides the documents."""
    if video.ad:
        return ads.make_ready(video)
    light_copy(video)
    light_sound(video)


def prepare_sound(video: Video, source: Path) -> None:
    """Write the light copies of the sound."""
    sound = read_sound(source, PLAYER_RATE)
    save_wav(video.work / "player.wav", sound, PLAYER_RATE)
    write_atomic(video.work / "peaks.bin", peaks(sound, PLAYER_RATE).tobytes())
    level = loudness(read_sound(source, LISTEN_RATE))
    packed = io.BytesIO()
    np.save(packed, level.astype(np.float16))
    write_atomic(video.work / "level.npy", packed.getvalue())                 # last, so all of it is there once this is


def loudness_of(video: Video) -> np.ndarray:
    light_sound(video)
    return np.load(video.work / "level.npy").astype(np.float32)


def listener_for(video: Video) -> Listener:
    meta = video.meta
    folder = model_folder(video.project, meta["model"])
    if not (folder / "model.bin").is_file():
        raise Problem(f"The {meta['model']} speech model is not downloaded.", f"Run: ve.py setup --model {meta['model']}")
    language = meta["language"] if meta["language"] != "auto" else None
    return Listener(str(folder), language, meta.get("names", ""))


def hear(video: Video) -> Dict[str, Any]:
    """Transcribe with word timings."""
    video.check_original()
    transcript = transcribe(read_sound(video.source), listener_for(video), lambda line: say(f"  {line}"))
    transcript.update(model=video.meta["model"], made=now())
    before = video.read("transcript")
    video.write("transcript", transcript)
    if before:
        _keep_up(video, before["words"], transcript["words"])
    count = len(transcript["words"])
    say(f"✓ {count} words with timings" + (f"; {len(transcript['unclear'])} sounds I could not make out" if transcript["unclear"] else ""))
    return transcript


def _keep_up(video: Video, before: Sequence[Dict[str, Any]], words: Sequence[Dict[str, Any]]) -> None:
    """Heard again, words have new IDs. Spelling fixes and the storyboard follow the words they were made for."""
    from . import board
    cuts = video.read("cuts")
    if cuts and cuts["spelling"]:
        old = {word["id"]: word for word in before}
        fixes = {}
        for name, text in cuts["spelling"].items():
            twin = next((word for word in words if word["text"] == old[name]["text"] and abs(word["start"] - old[name]["start"]) < 0.5), None)
            fixes.update({twin["id"]: text} if twin else {})
        cuts["spelling"] = fixes
        video.write("cuts", cuts)
    board.follow(video)


def cut(video: Video, again: bool = False, hook: Optional[str] = None) -> Dict[str, Any]:
    """Make the first cut. Never overwrites a cut list someone has worked on unless told to."""
    existing = video.read("cuts")
    if existing and not again and (existing["version"] > 1 or existing["approved"]):
        raise Problem(f"“{video.slug}” already has a cut list with changes in it (version {existing['version']}).",
                      "Change it with ve.py trim, or start over with --again (the old one stays in history/).")
    transcript = video.need("transcript", f"Run: ve.py transcribe {video.slug}")
    meta = video.meta
    if hook is not None:
        meta["hook"] = hook
        video.write("video", meta)
    pacing = cutlist.Pacing(**meta["pacing"])
    cuts = cutlist.first_cut(transcript, loudness_of(video), meta["frames"], video.fps, meta["hook"], pacing)
    cuts["version"] = existing["version"] + 1 if existing else 1
    save_cuts(video, cuts)
    return cuts


def save_cuts(video: Video, cuts: Dict[str, Any]) -> None:
    cutlist.check(cuts["clips"], cuts["frames"])
    video.write("cuts", cuts)
    video.keep_history("cuts", cuts)


def timeline_of(video: Video, cuts: Optional[Dict[str, Any]] = None) -> cutlist.Timeline:
    return cutlist.Timeline((cuts or video.need("cuts", f"Run: ve.py rough {video.slug}"))["clips"], video.fps)


def check_joins(video: Video, listen: bool = True, listener: Optional[Listener] = None) -> Dict[str, Any]:
    """Every join in the current cut: measured at once, and heard again unless it was heard before and has not moved."""
    transcript, cuts = video.need("transcript", ""), video.need("cuts", f"Run: ve.py rough {video.slug}")
    timeline, room = timeline_of(video, cuts), Room(**transcript["room"])
    found = joins.measure(loudness_of(video), room, timeline, transcript["words"])
    joins.carry_over(found, video.read("joins", {"joins": []})["joins"])
    fresh = [join for join in found if join["heard"] is None]
    if listen and fresh:
        joins.listen_again(fresh, read_sound(video.source), room, timeline, transcript["words"], listener or listener_for(video))
    result = joins.report(found, cuts["version"])
    video.write("joins", result)
    return result


# ---------------------------------------------------------------- trims made from the command line

def breath_for(video: Video, transcript: Dict[str, Any], clips: Sequence[cutlist.Clip]) -> cutlist.Breath:
    words, rate = transcript["words"], float(video.fps)
    breath = cutlist.Breath(words, transcript["unclear"] + transcript["noises"], loudness_of(video), video.meta["frames"] / rate)
    playing = {word["id"] for word in cutlist.Timeline(clips, video.fps).words(words)}
    breath.learn([i for i, word in enumerate(words) if word["id"] in playing])
    return breath


def word_range(words: Sequence[Dict[str, Any]], text: str) -> Tuple[int, int]:
    """'w12' or 'w12-w16' (leading zeros optional) as word positions."""
    found = re.fullmatch(r"w0*(\d+)(?:\s*[-–]\s*w?0*(\d+))?", text.strip().lower())
    if not found:
        raise Problem(f"“{text}” is not a word or a range of words.", "Write it like w12 or w12-w16. See the IDs with: ve.py words <video>")
    first, last = int(found[1]) - 1, int(found[2] or found[1]) - 1
    if not 0 <= first <= last < len(words):
        raise Problem(f"“{text}” is outside this recording, which has words w1 to w{len(words)}.")
    return first, last


def trim(video: Video, cut_out: Sequence[str] = (), restore: Sequence[str] = (), flags: Sequence[str] = (), note: str = "") -> Dict[str, Any]:
    """Change the cut by naming words or flags. An approved cut needs approving again, unless the person's own note asked for this."""
    transcript, cuts = video.need("transcript", ""), video.need("cuts", f"Run: ve.py rough {video.slug}")
    words, frames, fps = transcript["words"], cuts["frames"], video.fps
    breath = breath_for(video, transcript, cuts["clips"])
    for text in cut_out:
        cuts["clips"] = cutlist.cut_words(cuts["clips"], breath, *word_range(words, text), fps, frames)
    for text in restore:
        cuts["clips"] = cutlist.restore_words(cuts["clips"], breath, *word_range(words, text), fps, frames)
    for text in flags:
        flag, state = _answer(cuts, text)
        cuts["clips"] = cutlist.answer(cuts["clips"], breath, flag, state, fps, frames)
        flag["state"] = state
    cuts["version"] += 1
    video.carry_approval(cuts, "cut", note)
    save_cuts(video, cuts)
    return cuts


def spell(video: Video, fixes: Sequence[str]) -> Dict[str, Any]:
    """Correct misheard words ('w94=and'). Only captions and the storyboard change, so an approval stands."""
    words, cuts = video.need("transcript", "")["words"], video.need("cuts", f"Run: ve.py rough {video.slug}")
    for fix in fixes:
        name, found, text = fix.partition("=")
        first, last = word_range(words, name)
        if not found or first != last:
            raise Problem(f"“{fix}” is not a spelling fix.", "Write one word at a time, like w94=and")
        cuts["spelling"][words[first]["id"]] = text.strip()
    cuts["version"] += 1
    if cuts["approved"]:
        cuts["approved"]["version"] = cuts["version"]
    save_cuts(video, cuts)
    return cuts


def _answer(cuts: Dict[str, Any], text: str) -> Tuple[Dict[str, Any], str]:
    """'f2=cut', 'f2=restore' or 'f2=leave' as a flag and the answer to it."""
    name, _, state = text.partition("=")
    flag = next((flag for flag in cuts["flags"] if flag["id"] == name), None)
    if not flag or state not in ("cut", "restore", "leave"):
        raise Problem(f"“{text}” is not an answer to a flag.", "Write f2=cut, f2=restore or f2=leave.")
    return flag, state


# ---------------------------------------------------------------- what Claude reads

def describe(video: Video) -> str:
    """The recording as text: what plays, what went and why, with word IDs."""
    transcript, cuts = video.need("transcript", ""), video.read("cuts")
    words = transcript["words"]
    if not cuts:
        return "\n".join(_line(words, a, b, " ") for a, b in _phrases(words, lambda word: True))
    timeline = timeline_of(video, cuts)
    playing = {word["id"] for word in timeline.words(words)}
    words = [{**word, "text": cuts["spelling"].get(word["id"], word["text"])} for word in words]
    reason = {}
    for item in cuts["removed"]:
        if "words" in item:
            first, last = (int(name[1:]) - 1 for name in item["words"])
            reason.update({index: item["kind"] for index in range(first, last + 1)})
    lines = [_line(words, a, b, "▶" if words[a]["id"] in playing else "✂", "" if words[a]["id"] in playing else reason.get(a, "cut by hand"))
             for a, b in _phrases(words, lambda word: word["id"] in playing)]
    for flag in cuts["flags"]:
        if flag["state"] == "open":
            lines.append(f"⚑ {flag['id']} at {clock(frame_time(flag['in'], video.fps))}: {flag['why']}")
    kept, whole = timeline.seconds, video.meta["frames"] / float(video.fps)
    lines.append(f"{clock(kept)} of {clock(whole)} kept, in {len(cuts['clips'])} clips. Version {cuts['version']}, " + ("approved." if cuts["approved"] else "not approved yet."))
    return "\n".join(lines)


def _phrases(words: Sequence[Dict[str, Any]], group) -> List[Tuple[int, int]]:
    spans, start = [], 0
    for index in range(1, len(words) + 1):
        if index == len(words) or words[index]["start"] - words[index - 1]["end"] > 0.35 or group(words[index]) != group(words[index - 1]):
            spans.append((start, index - 1))
            start = index
    return spans


def _line(words: Sequence[Dict[str, Any]], first: int, last: int, mark: str, why: str = "") -> str:
    text = " ".join(word["text"] for word in words[first:last + 1])
    return f"{mark} {clock(words[first]['start']):>7}  {words[first]['id']}–{words[last]['id']}  {text}" + (f"   ({why})" if why else "")
