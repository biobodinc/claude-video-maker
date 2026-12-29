"""The player's local server: files with byte ranges, and a small JSON API over review.py.

It listens on this computer only, and refuses requests that come from other web pages.
"""
from __future__ import annotations

import json
import mimetypes
import re
import threading
import time
import traceback
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import unquote, urlparse

from . import board, render, review, rough
from .core import SKILL, Problem, Project, Video, load_json, say

HOST, PORT = "127.0.0.1", 4747
PLAYER = SKILL / "player"
SHARED = {"work", "cache", "out"}              # the only folders of a video the player may read
FORGOTTEN = 120                                # seconds after which a render that says nothing has stopped
LARGEST_BODY = 8 << 20
TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".json": "application/json", ".woff2": "font/woff2",
         ".mp4": "video/mp4", ".wav": "audio/wav", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}


class Jobs:
    """Slow work the player asks for, one at a time, so two heavy jobs never fight over the machine."""

    def __init__(self) -> None:
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.states: Dict[Tuple[str, str], Dict[str, str]] = {}
        self.lock = threading.Lock()

    def start(self, slug: str, name: str, work: Callable[[], None]) -> None:
        with self.lock:
            state = self.states.setdefault((slug, name), {})
            if state.get("state") == "waiting":
                return                                         # already queued, and it will read the newest files
            state.update(state="waiting", problem="")

        def do() -> None:
            state["state"] = "running"
            try:
                work()
                state["state"] = "waiting" if state["state"] == "waiting" else "done"
            except Problem as problem:
                state.update(state="failed", problem=f"{problem} {problem.fix}".strip())
            except Exception as error:                         # keep serving, and show what broke
                traceback.print_exc()
                state.update(state="failed", problem=str(error))

        self.pool.submit(do)

    def of(self, slug: str) -> Dict[str, Dict[str, str]]:
        return {name: dict(state) for (owner, name), state in list(self.states.items()) if owner == slug}


class Desk:
    """Everything the player can read or do, for every video in the project."""

    def __init__(self, project: Project) -> None:
        self.project, self.jobs, self.listeners = project, Jobs(), {}
        self.drawn_for: Dict[str, Any] = {}               # what the last drawing job of each video was started for

    def videos(self) -> Any:
        found = []
        for path in sorted(self.project.videos.glob("*/video.json"), key=lambda p: -p.stat().st_mtime):
            video = Video(self.project, path.parent.name)
            meta = video.meta
            found.append({"slug": video.slug, "title": meta["title"], "duration": meta["source"]["duration"],
                          "approved": {stage: review.approved(video, stage) for stage in review.DOC_OF}})
        return found

    def stamp(self, video: Video) -> Any:
        """Cheap to ask often: when each file last changed, and what is running."""
        self.freshen(video)
        paths = {**{name: video.doc(name) for name in Video.DOCS}, "drawn": video.work / "board.json"}
        progress = load_json(video.work / "progress.json")
        return {"files": {name: path.stat().st_mtime_ns for name, path in paths.items() if path.is_file()}, "jobs": self.jobs.of(video.slug),
                "progress": progress if progress and time.time() - progress["at"] < FORGOTTEN else None}

    def freshen(self, video: Video) -> None:
        """Draw the stills again whenever the cut, the storyboard or its footage is newer than they are."""
        wanted = board.wanted(video)
        if wanted and board.drawn(video).get("from") != wanted and self.drawn_for.get(video.slug) != wanted:
            self.drawn_for[video.slug] = wanted           # asked once: a drawing that fails is not tried again until something changes
            self.jobs.start(video.slug, "board", lambda: board.draw(video))

    def state(self, video: Video) -> Any:
        meta = video.meta
        return {
            "video": {"slug": video.slug, "title": meta["title"], "rate": float(video.fps), "frames": meta["frames"], "source": Path(meta["source"]["path"]).name,
                      "width": meta["source"]["width"], "height": meta["source"]["height"], "reference": Path(meta["reference"]).name},
            "transcript": video.read("transcript"), "cuts": video.read("cuts"), "joins": video.read("joins"),
            "board": video.read("storyboard"), "drawn": board.drawn(video), "notes": review.read_notes(video), "render": video.read("render"),
            "changes": render.changes(video) if video.read("render") else None, "reference_pace": (load_json(video.work / "reference.json") or {}).get("pace"), **self.stamp(video),
        }

    def listen(self, video: Video) -> None:
        def work() -> None:
            key = (video.meta["model"], video.meta["language"], video.meta["names"])
            if key not in self.listeners:
                self.listeners = {key: rough.listener_for(video)}
            rough.check_joins(video, listener=self.listeners[key])
        self.jobs.start(video.slug, "listen", work)

    # ------------------------------------------------------------ requests that change something

    def change(self, method: str, video: Video, parts: Tuple[str, ...], body: Dict[str, Any]) -> Any:
        action = (method, *parts[:1])
        if action == ("PUT", "cuts"):
            saved = review.save_cut(video, body)
            self.freshen(video)
            return saved
        if action == ("POST", "listen"):
            self.listen(video)
            return self.stamp(video)
        if action == ("POST", "render"):
            review.must_be_approved(video, "cut", "board")
            self.jobs.start(video.slug, "render", lambda: render.render(video))
            return self.stamp(video)
        if action == ("POST", "approve"):
            return review.approve(video, body["stage"], body.get("version"), undo=bool(body.get("undo")))
        if action == ("POST", "notes"):
            return review.add_note(video, body["stage"], body["text"], body.get("at", 0), body.get("beat", ""), body.get("into", 0))
        if action == ("PATCH", "notes"):
            return review.change_note(video, parts[1], text=body.get("text"), state=body.get("state"))
        if action == ("DELETE", "notes"):
            return review.change_note(video, parts[1], delete=True)
        if action == ("POST", "send"):
            return review.send_notes(video, body["stage"])
        raise LookupError("/".join(parts))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    desk: Desk
    server_version, sys_version = "videoedit", ""

    # ------------------------------------------------------------ routing

    def do_GET(self) -> None:
        self._answer(self._get)

    def do_HEAD(self) -> None:
        self._answer(self._get)

    def do_PUT(self) -> None:
        self._answer(self._change)

    do_POST = do_PATCH = do_DELETE = do_PUT

    def _answer(self, work: Callable[[Tuple[str, ...]], None]) -> None:
        if not self._from_here():
            return self._error(403, "This player only answers its own page.")
        parts = tuple(unquote(part) for part in urlparse(self.path).path.strip("/").split("/") if part)
        try:
            work(parts)
        except review.Conflict:
            self._error(409, "This changed somewhere else a moment ago.")
        except Problem as problem:
            self._error(400, f"{problem} {problem.fix}".strip())
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            self._error(400, f"That request does not make sense: {error}")
        except LookupError as error:
            self._error(404, f"There is no {error} here.")
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True                       # the browser stopped reading; normal while seeking

    def _get(self, parts: Tuple[str, ...]) -> None:
        if parts[:1] == ("app",):
            return self._file(PLAYER, "/".join(parts[1:]))
        if parts[:1] == ("api",):
            if parts[1:] == ("hello",):
                return self._json({"app": "videoedit", "project": str(self.desk.project.root)})
            if parts[1:] == ("videos",):
                return self._json(self.desk.videos())
            video = Video.open(self.desk.project, parts[1])
            return self._json({"state": self.desk.state, "stamp": self.desk.stamp}[parts[2]](video))
        if parts[:1] == ("media",) and len(parts) >= 4 and parts[2] in SHARED:
            return self._file(Video.open(self.desk.project, parts[1]).dir / parts[2], "/".join(parts[3:]))
        if parts == ("pack.json",):                       # the page asks for this first, to find out whether it is a hosted copy
            return self._json({})
        if not parts or (len(parts) == 1 and "." not in parts[0]):       # a video's page; anything with a dot is a file we do not have
            return self._file(PLAYER, "index.html")
        raise LookupError(self.path)

    def _change(self, parts: Tuple[str, ...]) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        if length > LARGEST_BODY:
            raise ValueError("it is too large")
        body = json.loads(self.rfile.read(length) or b"{}")
        if parts[:1] != ("api",) or len(parts) < 3:
            raise LookupError(self.path)
        self._json(self.desk.change(self.command, Video.open(self.desk.project, parts[1]), parts[2:], body))

    def _from_here(self) -> bool:
        """Another site in the same browser must not be able to read footage or approve anything."""
        port = self.server.server_address[1]
        homes = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in homes and (origin is None or origin.removeprefix("http://") in homes)

    # ------------------------------------------------------------ replies

    def _json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._head(status, "application/json", len(body), {"Cache-Control": "no-store"})
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status: int, text: str) -> None:
        self.close_connection = True                           # part of the request may still be unread
        self._json({"error": text}, status)

    def _file(self, folder: Path, name: str) -> None:
        path = (folder / name).resolve()
        if not path.is_relative_to(folder.resolve()) or not path.is_file():
            raise LookupError(name)
        size, kind = path.stat().st_size, TYPES.get(path.suffix) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        start, end, wanted = 0, size - 1, re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-cache"}
        if wanted and (wanted[1] or wanted[2]):
            start = int(wanted[1]) if wanted[1] else max(0, size - int(wanted[2]))
            end = min(end, int(wanted[2])) if wanted[1] and wanted[2] else end
            headers["Content-Range"] = f"bytes {start}-{end}/{size}" if start <= end else f"bytes */{size}"
            if start > end:
                return self._head(416, kind, 0, headers)
        self._head(206 if wanted else 200, kind, end - start + 1, headers)
        if self.command == "HEAD":
            return
        with path.open("rb") as source:
            source.seek(start)
            left = end - start + 1
            while left > 0:
                block = source.read(min(1 << 18, left))
                if not block:
                    break
                self.wfile.write(block)
                left -= len(block)

    def _head(self, status: int, kind: str, length: int, extra: Dict[str, str]) -> None:
        self.send_response(status)
        text = kind.startswith("text/") or kind == "application/json"
        self.send_header("Content-Type", kind + ("; charset=utf-8" if text else ""))
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for name, value in extra.items():
            self.send_header(name, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()

    def log_message(self, *args: Any) -> None:
        """Quiet: a line per byte range helps nobody."""


def running(project: Project, port: int = PORT) -> bool:
    """Is this project's player already up on this port?"""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/hello", timeout=1) as reply:
            return json.load(reply).get("project") == str(project.root)
    except (OSError, ValueError):
        return False


def start(project: Project, port: int = PORT) -> Tuple[ThreadingHTTPServer, int]:
    """Bind the first free port from `port` up."""
    handler = type("ProjectHandler", (Handler,), {"desk": Desk(project)})
    for attempt in range(port, port + 20):
        try:
            server = ThreadingHTTPServer((HOST, attempt), handler)
            server.daemon_threads = True
            return server, attempt
        except OSError:
            continue
    raise Problem(f"Ports {port} to {port + 19} are all busy.", "Pick another with --port.")


def serve(project: Project, video: Optional[Video], port: int, open_browser: bool) -> None:
    import webbrowser
    for one in [video] if video else [Video(project, path.parent.name) for path in project.videos.glob("*/video.json")]:
        rough.make_ready(one)
    page = f"/{video.slug}" if video else "/"
    if running(project, port):
        say(f"The player is already open: http://{HOST}:{port}{page}")
        if open_browser:
            webbrowser.open(f"http://{HOST}:{port}{page}")
        return
    server, port = start(project, port)
    address = f"http://{HOST}:{port}{page}"
    say(f"Player: {address}   (Ctrl+C stops it; everything is saved as you go)")
    if open_browser:
        threading.Timer(0.3, webbrowser.open, [address]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        say("Player closed.")
    finally:
        server.server_close()
