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

STAGES = {"cut": "rough cut", "board": "storyboard", "edit": "finished video"}
DOC_OF = {"cut": "cuts", "board": "storyboard", "edit": "render"}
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
        raise Problem(f"There is nothing called “{stage}” to approve.", "Stages: " + ", ".join(DOC_OF))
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


def add_note(video: Video, stage: str, text: str, at: float = 0.0, beat: str = "", into: float = 0.0) -> Dict[str, Any]:
    """`into` is how far into its beat a note sits, so it stays on the same moment when earlier beats change length."""
    text = text.strip()
    if stage not in STAGES or not text:
        raise Problem("A note needs some words.")
    with LOCK:
        doc = read_notes(video)
        highest = max((int(note["id"][1:]) for note in doc["notes"]), default=0)
        note = {"id": f"n{highest + 1}", "stage": stage, "at": round(max(0.0, float(at)), 2), "beat": beat[:12], "into": round(max(0.0, float(into)), 2), "text": text[:2000],
                "state": "open", "made": now(exact=True), "reply": ""}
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
            note.update(text=text.strip()[:2000], changed=now(exact=True), reply="")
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


def take_in(video: Video, mine: Dict[str, Any]) -> List[str]:
    """Bring in what the person decided on the hosted review page. Returns what changed, in words."""
    with LOCK:
        base, before = mine.get("base") or {}, video.read("page", {})
        again, told = before.get("pack") == mine["pack"], []
        for stage, name in DOC_OF.items():
            doc, seen = video.read(name), base.get(stage)
            if doc and seen is not None and doc["version"] not in (seen, before.get(stage) if again else None):
                raise Problem(f"The {STAGES[stage]} changed here after that page was published (version {doc['version']}, the page shows {seen}).",
                              f"Publish it again with: ve.py pack {video.slug}")
        trims, cuts = mine.get("cut"), video.read("cuts")
        if trims and any(trims[key] != cuts[key] for key in ("clips", "spelling")) or trims and [f["state"] for f in trims["flags"]] != [f["state"] for f in cuts["flags"]]:
            cuts = save_cut(video, {**trims, "base": cuts["version"]})["cuts"]
            told.append(f"their trims: {len(cuts['clips'])} clips, {clock(rough.timeline_of(video, cuts).seconds)}")
        for stage, name in DOC_OF.items():
            doc, given = video.read(name), (mine.get("approved") or {}).get(stage)
            if doc and bool(given) != approved(video, stage):
                approve(video, stage, via="page", undo=not given)
                told.append(f"the {STAGES[stage]} is approved" if given else f"the approval of the {STAGES[stage]} was taken back")
        told += _merge_notes(video, mine)
        video.write("page", {"pack": mine["pack"], **{stage: video.read(name)["version"] for stage, name in DOC_OF.items() if video.read(name)}})
        return told


def _merge_notes(video: Video, mine: Dict[str, Any]) -> List[str]:
    """Notes from the page join the ones here. A note is the same note when it was made at the same moment."""
    doc, told = read_notes(video), []
    here = {note["made"]: note for note in doc["notes"]}
    highest = max((int(note["id"][1:]) for note in doc["notes"]), default=0)
    for note in mine.get("notes") or []:
        known = here.get(note["made"])
        if known and known["text"] != note["text"]:
            known.update(text=str(note["text"])[:2000], changed=str(note.get("changed") or now(exact=True))[:40], reply="")
            told.append(f"note {known['id']} was reworded")
        elif not known and note["stage"] in STAGES and str(note["text"]).strip():
            highest += 1
            doc["notes"].append({"id": f"n{highest}", "stage": note["stage"], "at": float(note.get("at", 0)), "beat": str(note.get("beat", ""))[:12], "into": float(note.get("into", 0)),
                                 "text": str(note["text"])[:2000], "state": "open", "made": str(note["made"])[:40], "reply": ""})
            told.append(f"a new note, n{highest}")
    there = {note["made"] for note in mine.get("notes") or []}
    dropped = [note for note in doc["notes"] if note["made"] in (mine.get("had") or []) and note["made"] not in there and note["state"] == "open"]
    doc["notes"] = [note for note in doc["notes"] if note not in dropped]
    told += [f"note {note['id']} was deleted" for note in dropped]
    for stage, moment in (mine.get("sent") or {}).items():
        if stage in STAGES and str(moment) > doc["sent"].get(stage, ""):
            doc["sent"][stage] = str(moment)[:40]
            told.append(f"they sent their notes on the {STAGES[stage]}")
    _save_notes(video, doc)
    return told


def _save_notes(video: Video, doc: Dict[str, Any]) -> None:
    doc["version"] += 1
    video.write("notes", doc)


def open_notes(video: Video, stage: Optional[str] = None) -> List[Dict[str, Any]]:
    return [note for note in read_notes(video)["notes"] if note["state"] == "open" and stage in (None, note["stage"])]


def handed_over(video: Video, stage: str) -> List[Dict[str, Any]]:
    """Notes they have sent that nobody has acted on or answered yet."""
    sent = read_notes(video)["sent"].get(stage, "")
    return [note for note in open_notes(video, stage) if not note["reply"] and (note.get("changed") or note["made"]) <= sent]


def describe_notes(notes: List[Dict[str, Any]]) -> str:
    lines = [f"{note['id']} at {clock(note['at'])}{' on ' + note['beat'] if note['beat'] else ''}: {note['text']}" for note in notes]
    return "\n".join(lines) or "No open notes."


# ---------------------------------------------------------------- waiting for the person

def wait(video: Video, stage: str, every: float = 1.0, limit: Optional[float] = None) -> Dict[str, Any]:
    """Block until the person approves this stage or sends notes about it. Returns what they did.

    Notes come first: someone who approves and sends a note in the same breath wants both read.
    """
    started = time.monotonic()
    while True:
        notes = handed_over(video, stage)
        if notes:
            return {"answer": "notes", "notes": notes}
        if approved(video, stage):
            return {"answer": "approved", "approval": video.read(DOC_OF[stage])["approved"], "notes": open_notes(video, stage)}
        if limit is not None and time.monotonic() - started > limit:
            return {"answer": "nothing yet", "notes": open_notes(video, stage)}
        time.sleep(every)


# ---------------------------------------------------------------- where a video stands

def describe_progress(video: Video) -> str:
    """Each stage in a line, and the one thing that comes next."""
    from . import board, render
    slug, cuts, plan, made = video.slug, video.read("cuts"), video.read("storyboard"), video.read("render")
    lines, following = [f"{slug}: {video.meta['title']} ({clock(video.meta['source']['duration'])} recorded)"], ""
    notes = {stage: len(open_notes(video, stage)) for stage in STAGES}

    def stage(name: str, text: str, step: str) -> None:
        nonlocal following
        if name in notes and notes[name]:
            text += f", {notes[name]} open note{'s' if notes[name] != 1 else ''}"
            step = f"act on the notes: ve.py notes {slug}"
        lines.append(f"  {STAGES[name].capitalize():<16}{text}")
        following = following or step

    if not cuts:
        stage("cut", "not made yet", f"ve.py rough {slug}")
    else:
        length = rough.timeline_of(video, cuts).seconds
        joins = video.read("joins") or {}
        stage("cut", f"version {cuts['version']}, {clock(length)}, " + ("approved" if approved(video, "cut") else "waiting for their approval") + (f", {joins['to_check']} joins to check" if joins.get("to_check") else ""),
              "" if approved(video, "cut") else f"they approve the rough cut in the player: ve.py open {slug}")
    if not plan:
        stage("board", "not made yet", f"plan the storyboard: ve.py beats {slug}" if cuts else "")
    else:
        gone = sum(bool(board.missing(video, beat["visual"])) for beat in plan["beats"])
        stage("board", f"version {plan['version']}, {len(plan['beats'])} beats, " + ("approved" if approved(video, "board") else "waiting for their approval") + (f", {gone} with missing footage" if gone else ""),
              "" if approved(video, "board") else f"they approve the storyboard in the player: ve.py open {slug}")
    if not made:
        stage("edit", "not made yet", f"ve.py render {slug}")
    else:
        waiting = render.changes(video)
        old, beats = waiting["differs"], ", ".join(waiting["beats"])
        wrong = sum(report["wrong"] for report in made["sync"].values())
        stage("edit", f"version {made['version']}, " + (f"older than the cut or storyboard ({beats + ' to render again' if beats else 'only joining again'})" if old else "up to date") + (f", {wrong} places out of step" if wrong else ", in step at every cut") + (", approved" if approved(video, "edit") else ""),
              f"ve.py render {slug}" if old else "" if approved(video, "edit") else f"they watch it in the player: ve.py open {slug}")
    lines.append(f"  Next: {following}" if following else "  Finished.")
    return "\n".join(lines)
