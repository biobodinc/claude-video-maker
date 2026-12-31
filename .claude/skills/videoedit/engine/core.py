"""Shared plumbing: where things live, how they are saved, how tools are called.

Nothing here needs a third-party package, so it also runs before setup is done.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, BinaryIO, Dict, Iterator, List, Optional, Sequence, Tuple

ENGINE = Path(__file__).resolve().parent
SKILL = ENGINE.parent

RAW, REFERENCES, BROLL, VIDEOS = "raw", "references", "B-roll", "videos"
TEST_CLIP = "test-clip.mp4"
VIDEO_TYPES = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts", ".m2ts", ".mpg", ".mpeg", ".wmv", ".flv", ".3gp"}
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp"}
PICTURE_TYPES = IMAGE_TYPES | {".heic", ".heif", ".tif", ".tiff", ".svg"}      # what an ad can show, read by pictures.py
MUSIC_TYPES = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aif", ".aiff"}
TEXT_TYPES = {".txt", ".md"}
AUDIO_RATE = 48000

FORMATS: Dict[str, Dict[str, Any]] = {
    "long": {"width": 1920, "height": 1080, "label": "Long 16:9"},
    "short": {"width": 1080, "height": 1920, "label": "Short 9:16"},
}


class Problem(Exception):
    """Something went wrong that a person can act on. `fix` says how."""

    def __init__(self, message: str, fix: str = "") -> None:
        super().__init__(message)
        self.fix = fix


# ---------------------------------------------------------------- places

class Project:
    """The folder that holds raw/, references/, B-roll/ and videos/."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.raw = self.root / RAW
        self.references = self.root / REFERENCES
        self.broll = self.root / BROLL
        self.videos = self.root / VIDEOS
        self.tools = self.root / ".tools"

    @classmethod
    def find(cls) -> "Project":
        """Use the folder this skill sits in; a globally installed skill uses the current folder."""
        override = os.environ.get("VIDEOEDIT_ROOT")
        if override:
            return cls(Path(override))
        home, here = Path.home().resolve(), SKILL.parents[2]
        if here != home:
            return cls(here)
        cwd = Path.cwd().resolve()
        for folder in (cwd, *cwd.parents):
            if (folder / RAW).is_dir() and (folder / BROLL).is_dir():
                return cls(folder)
        return cls(cwd)

    def make_folders(self) -> List[str]:
        made = []
        for folder in (self.raw, self.references, self.broll, self.videos):
            if not folder.is_dir():
                folder.mkdir(parents=True)
                made.append(folder.name)
        return made

    def relative(self, path: Path) -> str:
        """Project-relative with forward slashes, so saved files work on any computer."""
        path = Path(path).resolve()
        try:
            return path.relative_to(self.root).as_posix()
        except ValueError:
            return str(path)

    def absolute(self, saved: str) -> Path:
        path = Path(saved)
        return path if path.is_absolute() else self.root / path

    def new_recordings(self) -> List[Path]:
        """Recordings that no video was made from yet. The clip that came with the project is only for the smoke test."""
        made = [load_json(path) or {} for path in self.videos.glob("*/video.json")]
        used, folders = {one.get("source", {}).get("path") for one in made}, {self.absolute(place) for one in made for place in one.get("material", [])} - {self.raw}
        return [path for path in sorted(self.raw.rglob("*")) if path.suffix.lower() in VIDEO_TYPES and path.name != TEST_CLIP and self.relative(path) not in used
                and not folders.intersection(path.parents)]                    # a phone saves a short film beside some photos, and those belong to the ad

    def new_albums(self) -> List[Tuple[Path, int]]:
        """Folders of pictures in raw/ that no ad was made from yet, with how many each holds. Loose pictures count as raw/ itself."""
        used = {file for path in self.videos.glob("*/video.json") for place in (load_json(path) or {}).get("material", []) for file in self.files_in(self.absolute(place))}
        found: Dict[Path, int] = {}
        for path in sorted(self.raw.rglob("*")):
            if path.suffix.lower() in PICTURE_TYPES and path.is_file() and not path.name.startswith(".") and path not in used:
                place = self.raw / path.relative_to(self.raw).parts[0] if path.parent != self.raw else self.raw
                found[place] = found.get(place, 0) + 1
        return list(found.items())

    def files_in(self, place: Path) -> List[Path]:
        """What an ad gets when it is given this place: a file, or everything in a folder. Of raw/ itself only the loose files, since its folders belong to others."""
        if place.is_file():
            return [place]
        return [path for path in (place.glob("*") if place == self.raw else place.rglob("*")) if path.is_file() and not path.name.startswith(".")]

    def find_media(self, wanted: str, folder: Path, kinds: set) -> Path:
        """Find a file the way a person names it: a path, a file name, or part of one."""
        direct = Path(wanted).expanduser()
        for candidate in (direct, self.root / wanted, folder / wanted):
            if candidate.is_file():
                return candidate.resolve()
        files = [f for f in sorted(folder.rglob("*")) if f.is_file() and f.suffix.lower() in kinds]
        key = wanted.lower()
        hits = [f for f in files if key in f.name.lower()]
        if len(hits) == 1:
            return hits[0].resolve()
        listing = ", ".join(f.name for f in (hits or files)[:8]) or "nothing yet"
        reason = "matches more than one file" if hits else "is not there"
        raise Problem(f"“{wanted}” {reason} in {folder.name}/.", f"{folder.name}/ holds: {listing}")


# ---------------------------------------------------------------- saving

def load_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as error:
        raise Problem(f"{path} is not valid JSON (line {error.lineno}).", "Fix that line, or restore the last copy from history/.")


def write_atomic(path: Path, data: bytes) -> None:
    """Write beside the target, then swap: a crash never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


def save_json(path: Path, data: Any) -> None:
    write_atomic(path, (json.dumps(data, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))


@contextmanager
def alone(path: Path, waiting: str = "") -> Iterator[None]:
    """Let one process at a time past; the player and the command line may want the same work done.

    The system drops the lock when a process ends, however it ends, so nothing is ever left locked.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        while not _lock(handle):
            if waiting:
                say(waiting)
                waiting = ""
            time.sleep(0.2)
        yield


def _lock(handle: BinaryIO) -> bool:
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def digest(*parts: Any, size: int = 16) -> str:
    """Short content hash used for cache keys."""
    sha = hashlib.sha256()
    for part in parts:
        blob = part if isinstance(part, bytes) else json.dumps(part, sort_keys=True, ensure_ascii=False).encode("utf-8")
        sha.update(len(blob).to_bytes(8, "big"))
        sha.update(blob)
    return sha.hexdigest()[:size]


def fingerprint(path: Path) -> str:
    """Identify a media file. Whole file when small; evenly spaced samples when it is gigabytes."""
    size, sha = path.stat().st_size, hashlib.sha256()
    sha.update(str(size).encode())
    with path.open("rb") as source:
        if size <= 64 << 20:
            for block in iter(lambda: source.read(1 << 20), b""):
                sha.update(block)
        else:
            step = (size - (1 << 20)) // 31
            for index in range(32):
                source.seek(index * step)
                sha.update(source.read(1 << 20))
    return sha.hexdigest()


# ---------------------------------------------------------------- one video

class Video:
    """One video's own folder. Footage choices, cut list, storyboard and notes never leave it."""

    DOCS = ("video", "transcript", "cuts", "storyboard", "notes", "joins", "render", "page")
    SPOKEN = ("transcript", "cuts", "joins")                    # what only a recording has

    def __init__(self, project: Project, slug: str) -> None:
        self.project, self.slug = project, slug
        self.dir = project.videos / slug
        self.work, self.cache, self.out = self.dir / "work", self.dir / "cache", self.dir / "out"

    @classmethod
    def open(cls, project: Project, slug: Optional[str] = None) -> "Video":
        names = [p.parent.name for p in sorted(project.videos.glob("*/video.json"))]
        if slug is None:
            if len(names) != 1:
                raise Problem("Which video?" if names else "No videos yet.",
                              "Videos: " + ", ".join(names) if names else "Start one: ve.py new <recording in raw/>, or ve.py ad <folder of pictures in raw/>")
            slug = names[0]
        slug = slug.strip("/").split("/")[-1]
        if slug not in names:
            raise Problem(f"There is no video called “{slug}”.", "Videos: " + (", ".join(names) or "none yet"))
        video = cls(project, slug)
        video.make_folders()
        return video

    def make_folders(self) -> None:
        """Where generated files go. Git doesn't carry these folders, so after a clone they are not there."""
        for folder in (self.work, self.cache, self.out):
            folder.mkdir(parents=True, exist_ok=True)

    def doc(self, name: str) -> Path:
        if name not in self.DOCS:
            raise ValueError(name)
        return self.dir / f"{name}.json"

    def read(self, name: str, default: Any = None) -> Any:
        return load_json(self.doc(name), default)

    def need(self, name: str, hint: str) -> Any:
        data = self.read(name)
        if data is None:
            raise self.unspoken() if name in self.SPOKEN and self.ad else Problem(f"“{self.slug}” has no {name} yet.", hint)
        return data

    def unspoken(self) -> Problem:
        return Problem(f"“{self.slug}” is an ad made from pictures. Nobody talks in it, so there is no rough cut.", f"It starts with its storyboard: ve.py beats {self.slug}")

    def write(self, name: str, data: Any) -> None:
        save_json(self.doc(name), data)

    def keep_history(self, name: str, data: Any, keep: int = 60) -> None:
        """Every saved version of the cut list and storyboard stays on disk, so nothing is ever lost."""
        folder = self.dir / "history"
        save_json(folder / f"{name}-v{int(data['version']):04d}.json", data)
        for old in sorted(folder.glob(f"{name}-v*.json"))[:-keep]:
            old.unlink()

    def carry_approval(self, doc: Dict[str, Any], what: str, note: str = "") -> None:
        """An approval is for the version they saw. A change made for them drops it, unless a note of theirs asked for that change."""
        noted = [one["id"] for one in self.read("notes", {"notes": []})["notes"]]
        if note and note not in noted:
            raise Problem(f"There is no note {note}, so nothing was changed.", "Notes: " + (", ".join(noted) or "none yet") + ". One they gave in chat goes in first: ve.py notes --add \"their words\"")
        if doc["approved"] and note:
            doc["approved"] = {**doc["approved"], "version": doc["version"], "changed_for": note}
        elif doc["approved"]:
            doc["approved"] = None
            say(f"! This {what} was approved before the change, so it needs approving again.")

    @property
    def meta(self) -> Dict[str, Any]:
        return self.need("video", "Start it with: ve.py new <recording in raw/>, or ve.py ad <folder of pictures in raw/>")

    @property
    def ad(self) -> bool:
        """Made from pictures and words (ads.py) instead of from a recording."""
        return (self.read("video") or {}).get("kind") == "ad"

    @property
    def source(self) -> Path:
        if self.ad:
            raise self.unspoken()
        path = self.project.absolute(self.meta["source"]["path"])
        if not path.is_file():
            raise Problem(f"The original recording is missing: {path}", "Put it back, or point video.json at its new place.")
        return path

    @property
    def fps(self) -> Fraction:
        return Fraction(self.meta["fps"])

    def check_original(self) -> None:
        """The recording must be byte-for-byte what we started from; every cut depends on it. An ad's pictures may change: their clips are made again."""
        if not self.ad and fingerprint(self.source) != self.meta["source"]["fingerprint"]:
            raise Problem("The original recording changed since this edit began.",
                          "Restore the original file, or start a new video from the changed one.")


def slugify(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:48] or "video"


# ---------------------------------------------------------------- time

def now(exact: bool = False) -> str:
    moment = datetime.now(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + (f".{moment.microsecond // 1000:03d}Z" if exact else "Z")


def clock(seconds: float) -> str:
    """12.34 -> 0:12.3"""
    tenths = int(round(max(0.0, seconds) * 10))
    minutes, rest = divmod(tenths, 600)
    return f"{minutes}:{rest // 10:02d}.{rest % 10}"


def frame_at(seconds: float, fps: Fraction) -> int:
    return int(round(float(seconds) * float(fps)))


def frame_time(frame: int, fps: Fraction) -> float:
    return float(frame / fps)


# ---------------------------------------------------------------- running tools

def tool(name: str) -> str:
    """Absolute path of ffmpeg, ffprobe or node."""
    local = Project.find().tools / "bin"
    found = shutil.which(name, path=str(local)) or shutil.which(name)
    if not found:
        raise Problem(f"{name} is not installed.", "Run: ve.py setup")
    return found


def quiet_env(**extra: str) -> Dict[str, str]:
    """Environment for child tools, with their usage reporting switched off."""
    return {**os.environ, "HYPERFRAMES_NO_TELEMETRY": "1", "DO_NOT_TRACK": "1", "PYTHONUTF8": "1", **extra}


def memory_size() -> int:
    """Bytes of memory in this computer, or 8 GB when it will not say."""
    try:
        if os.name == "nt":
            import ctypes
            state = (ctypes.c_uint64 * 8)()
            ctypes.cast(state, ctypes.POINTER(ctypes.c_uint32))[0] = ctypes.sizeof(state)
            return int(state[1]) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)) else 8 << 30
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return 8 << 30


def run(command: Sequence[Any], *, stdin: Optional[bytes] = None, cwd: Optional[Path] = None,
        what: str = "", timeout: Optional[float] = None, env: Optional[Dict[str, str]] = None) -> bytes:
    """Run a tool and return stdout. A failure becomes a Problem carrying the tool's own last words."""
    parts = [str(part) for part in command]
    try:
        done = subprocess.run(parts, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(cwd) if cwd else None,
                              env=env or quiet_env(), timeout=timeout)
    except FileNotFoundError:
        raise Problem(f"{parts[0]} is not installed.", "Run: ve.py setup")
    except subprocess.TimeoutExpired:
        raise Problem(f"{what or Path(parts[0]).name} took longer than {timeout:.0f} s and was stopped.")
    if done.returncode:
        words = (done.stderr or done.stdout).decode("utf-8", "replace").strip().splitlines()
        raise Problem(f"{what or Path(parts[0]).name} failed.", "\n".join(words[-6:]))
    return done.stdout


def ffmpeg(*args: Any, what: str = "FFmpeg", stdin: Optional[bytes] = None) -> bytes:
    no_keyboard = [] if stdin is not None else ["-nostdin"]
    return run([tool("ffmpeg"), "-hide_banner", "-v", "error", *no_keyboard, *args], stdin=stdin, what=what)


def tree(root: Path, skip: Sequence[str] = (), deepest: int = 3) -> str:
    """The folder as an indented list, for people. Long folders are cut short with a count."""
    lines = [f"{root.name}/"]

    def walk(folder: Path, lead: str, depth: int) -> None:
        inside = sorted((path for path in folder.iterdir() if path.name not in skip), key=lambda path: (path.is_file(), path.name.lower()))
        shown = inside if len(inside) <= 14 else inside[:12]
        for index, path in enumerate(shown):
            last = index == len(inside) - 1
            size = path.stat().st_size if path.is_file() else 0
            lines.append(f"{lead}{'└─' if last else '├─'} {path.name}" + ("/" if path.is_dir() else f"  {size / 1e6:.1f} MB" if size > 200_000 else ""))
            if path.is_dir() and depth < deepest:
                walk(path, lead + ("   " if last else "│  "), depth + 1)
        if len(shown) < len(inside):
            lines.append(f"{lead}└─ … and {len(inside) - len(shown)} more")

    walk(root, "", 1)
    return "\n".join(lines)


def merge(old: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, Any]:
    """New settings over old ones, however deep."""
    return {**old, **{key: merge(old[key], value) if isinstance(value, dict) and isinstance(old.get(key), dict) else value for key, value in new.items()}}


def changed_visual(old: Optional[Dict[str, Any]], new: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """What a beat shows after a change. A visual that says its kind is a whole new one. Without a kind only the parts it names change, and null takes a part away."""
    if not old or not new or new.get("kind"):
        return new or old or {}
    return {key: value for key, value in merge(old, new).items() if value is not None}


def say(line: str = "") -> None:
    """One write per line, so lines from parallel jobs never run together."""
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def use_utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
