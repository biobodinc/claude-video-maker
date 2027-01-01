"""A copy of the review page that opens anywhere, for when the person cannot reach the player on this computer.

The player is the same. Its files and the video's state go into one folder that Claude publishes as a private page.
What the person decides there is one small document, which comes back through review.take_in.
"""
from __future__ import annotations

import base64
import html
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Sequence

from . import board, review, rough
from .core import SKILL, Problem, Video, clock, digest, ffmpeg, now, save_json, say
from .media import PLAYER_RATE, Media, count_frames, probe, wav_header

PLAYER = SKILL / "player"
FILE_LIMIT, CALL_LIMIT, CALL_FILES = 28 << 20, 60 << 20, 250      # a little under what a page may hold: 32 MiB a file, 64 MiB and 256 files a call
STILLS_LIMIT = 14 << 20                                           # all storyboard stills together; they travel inside pack.json
LEAST_BITRATE = 160_000                                           # below this a talking head stops being judgeable
CRISP = 0.05                                                      # bits for every pixel; with fewer, a lighter copy looks better at a smaller size
SOUND_CHUNKS = 58                                                 # ten-second chunks in one part; playback.js reads the sound in the same chunks
CAPABILITIES = {"db": {}, "ui": {"claims": "all"}}


def build(video: Video) -> Path:
    """Write the page's folder. Returns it."""
    if video.ad:
        video.need("storyboard", f"Make the storyboard first: ve.py beats {video.slug}")
    else:
        video.need("cuts", f"Make the rough cut first: ve.py rough {video.slug}")
    rough.make_ready(video)
    if video.read("storyboard") and board.drawn(video).get("from") != board.wanted(video):
        board.draw(video)
    state, folder = review.overview(video), video.work / "page"
    if folder.exists():
        shutil.rmtree(folder)
    for name in ("app.css", "js", "fonts"):
        (shutil.copytree if (PLAYER / name).is_dir() else _copy)(PLAYER / name, folder / "app" / name)
    title = html.escape(f"{state['video']['title']} review")
    (folder / "index.html").write_text((PLAYER / "index.html").read_text("utf-8").replace("<title>Video desk</title>", f"<title>{title}</title>"), "utf-8")

    media = folder / "media"
    if not video.ad:
        _light(video.work / "preview.mp4", media / "work/preview.mp4", state["video"]["frames"] / state["video"]["rate"])
    for made in ((state["render"] or {}).get("files") or {}).values():
        _light(video.out / made["file"], media / "out" / made["file"], state["render"]["frames"] / state["video"]["rate"])
    page = video.read("page", {})
    save_json(folder / "pack.json", {
        "hosted": True, "made": now(exact=True), "base": {stage: (video.read(name) or {}).get("version") for stage, name in review.DOC_OF.items()}, "taken": page.get("taken"),
        "state": state, "peaks": base64.b64encode((video.work / "peaks.bin").read_bytes()).decode(),
        "sound": {"parts": _sound(video.work / "player.wav", media / "work"), "chunks": SOUND_CHUNKS},
        "stills": _stills(video, [still for beat in (state["drawn"].get("beats") or {}).values() for still in beat["stills"].values()]),
    })
    return folder


def _copy(source: Path, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, out)


def _stills(video: Video, names: Sequence[str]) -> Dict[str, str]:
    """The storyboard's stills as data addresses. Each redraw changes most of them, and this way that is one file to send, not dozens."""
    folder = video.work / "board"
    size = sum((folder / name).stat().st_size for name in names)
    smaller = ["-vf", "scale=iw/2:-2", "-q:v", 5] if size > STILLS_LIMIT else None

    def read(name: str) -> bytes:
        return ffmpeg("-i", folder / name, *smaller, "-f", "mjpeg", "-", what="Making a still smaller") if smaller else (folder / name).read_bytes()

    with ThreadPoolExecutor(4) as pool:
        return {name: "data:image/jpeg;base64," + base64.b64encode(data).decode() for name, data in zip(names, pool.map(read, names))}


def _light(source: Path, out: Path, seconds: float) -> None:
    """The file itself when it is small enough, else a copy of the same length that is. A finished video gives up as little as it can: it gets judged here."""
    if source.stat().st_size <= FILE_LIMIT:
        return _copy(source, out)
    finished, room = source.parent.name == "out", int(FILE_LIMIT * 8 * 0.94 / seconds)
    sound = 0 if not finished else 192_000 if room > 3_000_000 else 96_000
    bitrate = room - sound
    if bitrate < LEAST_BITRATE:
        raise Problem(f"{source.name} is {clock(seconds)} long, too long for a hosted page.", "Use the player on the computer instead: ve.py open")
    out.parent.mkdir(parents=True, exist_ok=True)
    say(f"Making a lighter copy of {source.name} for the page")
    # One pass with a hard ceiling keeps frame times exactly as they are, which the cut and the notes depend on.
    ffmpeg("-y", "-i", source, *(() if finished and _full_size(bitrate, probe(source)) else ("-vf", "scale=w=1280:h=1280:force_original_aspect_ratio=decrease:force_divisible_by=2")), "-c:v", "libx264", "-preset", "medium", "-b:v", bitrate, "-maxrate", int(bitrate * 1.4), "-bufsize", bitrate * 4,
           "-g", 60, "-bf", "0", *(("-c:a", "aac", "-b:a", sound) if sound else ("-an",)), "-fps_mode", "passthrough", "-movflags", "+faststart", "-map_metadata", "-1", out, what="Making a lighter copy")
    if count_frames(out) != count_frames(source) or out.stat().st_size > 32 << 20:
        raise Problem(f"The lighter copy of {source.name} came out wrong.", "Use the player on the computer instead: ve.py open")


def _full_size(bitrate: int, look: Media) -> bool:
    return bitrate >= CRISP * look.width * look.height * look.fps


def _sound(source: Path, folder: Path) -> List[str]:
    """The player's sound in parts, each a whole WAV of its own. A page may only hold files up to a certain size."""
    size, names = SOUND_CHUNKS * 10 * PLAYER_RATE * 2, []
    with source.open("rb") as sound:
        sound.seek(44)
        while True:
            data = sound.read(size)
            if not data:
                return names
            names.append(f"work/sound-{len(names) + 1}.wav")
            folder.mkdir(parents=True, exist_ok=True)
            (folder.parent / names[-1]).write_bytes(wav_header(len(data) // 2, PLAYER_RATE, 1) + data)


# ---------------------------------------------------------------- what to send

def shipment(video: Video, folder: Path) -> Dict[str, Any]:
    """What Claude has to publish: everything the first time, later only the files that changed."""
    page = video.read("page", {})
    files = {path.relative_to(folder).as_posix(): path for path in sorted(folder.rglob("*")) if path.is_file()}
    prints = {name: digest(path.read_bytes()) for name, path in files.items()}
    before = page.get("files") or {}
    send = [name for name in files if before.get(name) != prints[name]]
    send.sort(key=lambda name: (name.startswith("media/"), name != "index.html", name))       # the page itself goes in the first call
    calls: List[List[Dict[str, str]]] = [[]]
    room = CALL_LIMIT
    for name in send:
        size = files[name].stat().st_size
        if size > room or len(calls[-1]) == CALL_FILES:
            calls.append([])
            room = CALL_LIMIT
        calls[-1].append({"as": name, "path": str(files[name])})
        room -= size
    return {"slug": page.get("slug"), "version": page.get("version"), "title": f"{video.meta['title']} review", "calls": calls, "remove": sorted(set(before) - set(files)),
            "size": sum(path.stat().st_size for path in files.values()), "count": len(files)}


def describe(video: Video, sent: Dict[str, Any]) -> str:
    """Instructions Claude can follow as they stand."""
    lines = [f"✓ The page is ready: {sent['count']} files, {sent['size'] / 1e6:.1f} MB in all, in videos/{video.slug}/work/page/"]
    count = sum(len(call) for call in sent["calls"])
    if sent["slug"]:
        lines.append(f"Republish {sent['slug']} (base_version {sent['version']}) with publish_files: {count} changed file{'s' if count != 1 else ''}" + (f", and remove {json.dumps(sent['remove'])}" if sent["remove"] else ""))
    else:
        lines.append(f"Publish it as a new private page with publish_files: title {json.dumps(sent['title'], ensure_ascii=False)}, icon \"video\"")
    for index, call in enumerate(sent["calls"]):
        if len(sent["calls"]) > 1:
            lines.append(f"Call {index + 1} of {len(sent['calls'])}" + (", with the slug and the version the call before it returned" if index else "") + ":")
        lines.append(json.dumps(call, ensure_ascii=False))
    if not sent["slug"]:
        lines.append(f"Then declare_capabilities: {json.dumps(CAPABILITIES)}")
    lines.append(f"Then record it: ve.py pack {video.slug} --published <slug> --version <version from the last call> --url <its address>")
    return "\n".join(lines)


def record(video: Video, slug: str, version: str, url: str = "") -> None:
    """Remember where the page lives and what is on it, so the next time only changes are sent."""
    folder = video.work / "page"
    if not (folder / "pack.json").is_file():
        raise Problem("There is no page to record.", f"Make it with: ve.py pack {video.slug}")
    page = video.read("page", {})
    page.update(slug=slug, version=version, url=url or page.get("url", ""), pack=json.loads((folder / "pack.json").read_text("utf-8"))["made"],
                files={path.relative_to(folder).as_posix(): digest(path.read_bytes()) for path in sorted(folder.rglob("*")) if path.is_file()})
    video.write("page", page)


# ---------------------------------------------------------------- what comes back

def read_decisions(text: str) -> Dict[str, Any]:
    """Find the person's decisions in what the page's database, or their paste, holds."""
    def unwrap(found: Any) -> Any:
        return found.get("data", found) if isinstance(found, dict) else None

    pieces = [text, *text.splitlines(), text[text.find("{"): text.rfind("}") + 1]]
    for piece in pieces:
        if '"pack"' not in piece:
            continue
        try:
            found = unwrap(json.loads(piece))
        except ValueError:
            continue
        if isinstance(found, dict) and "pack" in found:
            return found
    raise Problem("There are no decisions from a review page in that.", "Give the data that db_get returned, or the text from the page's “Copy for Claude” button.")
