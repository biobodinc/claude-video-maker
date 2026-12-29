"""What a person decides: their trims, their approvals and their notes.

Two gates protect them. Nothing is animated until they approve the rough cut and the storyboard,
and an approval always names the exact version they saw. Claude never approves for them.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional

from . import cutlist, rough
from .core import Problem, Video, clock, now

STAGES = {"cut": "rough cut", "board": "storyboard", "edit": "finished edit"}
DOC_OF = {"cut": "cuts", "board": "storyboard"}
LOCK = threading.RLock()                    # one writer at a time inside the player's server


class Conflict(Exception):
    """The file changed since the player last read it."""


# ---------------------------------------------------------------- the cut list, as saved by the player

def save_cut(video: Video, change: Dict[str, Any]) -> Dict[str, Any]:
    """Save trims made by hand. They are the person's own, so an approval they gave stays with them."""
    with LOCK:
        cuts, words = video.need("cuts", ""), video.need("transcript", "")["words"]
        if change.get("base") != cuts["version"]:
            raise Conflict()
        clips = [{"id": str(clip["id"])[:12], "in": clip["in"], "out": clip["out"]} for clip in change["clips"]]
        cutlist.check(clips, cuts["frames"])
        states = {flag["id"]: flag["state"] for flag in change.get("flags", [])}
        known = {word["id"] for word in words}
        cuts.update(clips=clips, version=cuts["version"] + 1,
                    flags=[{**flag, "state": states.get(flag["id"], flag["state"])} for flag in cuts["flags"]],
                    spelling={key: str(text)[:80] for key, text in change.get("spelling", {}).items() if key in known})
        if cuts["approved"]:
            cuts["approved"]["version"] = cuts["version"]
        rough.save_cuts(video, cuts)
        return {"cuts": cuts, "joins": rough.check_joins(video, listen=False)}


# ---------------------------------------------------------------- approvals

def approve(video: Video, stage: str, version: Optional[int] = None, via: str = "player", said: str = "", undo: bool = False) -> Dict[str, Any]:
    """Record a person's yes to one exact version."""
    if stage not in DOC_OF:
        raise Problem(f"There is nothing called “{stage}” to approve.", "Stages: cut, board")
    if via == "chat" and not said.strip():
        raise Problem("An approval given in chat has to quote what the person said.", 'Use --said "their words"')
    with LOCK:
        doc = video.need(DOC_OF[stage], f"There is no {STAGES[stage]} yet.")
        if undo:
            doc["approved"] = None
        elif version is not None and version != doc["version"]:
            raise Conflict()
        else:
            doc["approved"] = {"version": doc["version"], "at": now(), "via": via, **({"said": said.strip()} if said else {})}
        video.write(DOC_OF[stage], doc)
        return doc


def approved(video: Video, stage: str) -> bool:
    doc = video.read(DOC_OF[stage])
    return bool(doc and doc.get("approved") and doc["approved"]["version"] == doc["version"])


def must_be_approved(video: Video, *stages: str) -> None:
    for stage in stages:
        if not approved(video, stage):
            raise Problem(f"The {STAGES[stage]} of “{video.slug}” is not approved yet, so nothing gets animated.",
                          f"Ask the person to approve it in the player (ve.py open {video.slug}) or in chat.")


# ---------------------------------------------------------------- notes

def read_notes(video: Video) -> Dict[str, Any]:
    return video.read("notes") or {"version": 0, "notes": [], "sent": {}}


def add_note(video: Video, stage: str, text: str, at: float = 0.0, beat: str = "") -> Dict[str, Any]:
    text = text.strip()
    if stage not in STAGES or not text:
        raise Problem("A note needs some words.")
    with LOCK:
        doc = read_notes(video)
        highest = max((int(note["id"][1:]) for note in doc["notes"]), default=0)
        note = {"id": f"n{highest + 1}", "stage": stage, "at": round(max(0.0, float(at)), 2), "beat": beat[:12], "text": text[:2000],
                "state": "open", "made": now(), "reply": ""}
        doc["notes"].append(note)
        _save_notes(video, doc)
        return note


def change_note(video: Video, name: str, *, text: Optional[str] = None, state: Optional[str] = None, reply: Optional[str] = None, delete: bool = False) -> Dict[str, Any]:
    with LOCK:
        doc = read_notes(video)
        note = next((note for note in doc["notes"] if note["id"] == name), None)
        if not note:
            raise Problem(f"There is no note {name}.", "Notes: " + (", ".join(n["id"] for n in doc["notes"]) or "none yet"))
        if delete:
            doc["notes"].remove(note)
        if text is not None and text.strip():
            note["text"] = text.strip()[:2000]
        if state in ("open", "done"):
            note["state"] = state
        if reply is not None:
            note["reply"] = reply.strip()[:2000]
        _save_notes(video, doc)
        return note


def send_notes(video: Video, stage: str) -> Dict[str, Any]:
    """The person is done writing notes and wants them acted on."""
    with LOCK:
        doc = read_notes(video)
        doc["sent"][stage] = now()
        _save_notes(video, doc)
        return doc


def _save_notes(video: Video, doc: Dict[str, Any]) -> None:
    doc["version"] += 1
    video.write("notes", doc)


def open_notes(video: Video, stage: Optional[str] = None) -> List[Dict[str, Any]]:
    return [note for note in read_notes(video)["notes"] if note["state"] == "open" and stage in (None, note["stage"])]


def describe_notes(notes: List[Dict[str, Any]]) -> str:
    lines = [f"{note['id']} at {clock(note['at'])}{' on ' + note['beat'] if note['beat'] else ''}: {note['text']}" for note in notes]
    return "\n".join(lines) or "No open notes."


# ---------------------------------------------------------------- waiting for the person

def wait(video: Video, stage: str, every: float = 1.0, limit: Optional[float] = None) -> Dict[str, Any]:
    """Block until the person approves this stage or sends notes about it. Returns what they did."""
    started, sent_before = time.monotonic(), read_notes(video)["sent"].get(stage)
    while True:
        if stage in DOC_OF and approved(video, stage):
            doc = video.read(DOC_OF[stage])
            return {"answer": "approved", "approval": doc["approved"], "notes": open_notes(video, stage)}
        sent = read_notes(video)["sent"].get(stage)
        if sent != sent_before:
            return {"answer": "notes", "notes": open_notes(video, stage)}
        if limit is not None and time.monotonic() - started > limit:
            return {"answer": "nothing yet", "notes": open_notes(video, stage)}
        time.sleep(every)
