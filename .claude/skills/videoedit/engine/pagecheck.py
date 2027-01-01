"""HyperFrames' own checks on the storyboard's pages: does it all fit, can it be read, does an app draw over it.

They look at the moment everything has arrived and once more before the beat ends. Halfway through a sweep
something is always half covered, and that is not a mistake.
"""
from __future__ import annotations

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Sequence

from . import board
from .core import FORMATS, Problem, Video, clock, memory_size
from .doctor import hyperframes_command

PARTS = ("lint", "runtime", "layout", "motion", "contrast")
MEANT = {"canvas_covered", "composition_file_too_large"}     # a field of colour over everything is the design, and nobody edits these pages by hand
AGAIN = 0.8                                # seconds after everything has arrived, to look a second time
PATIENCE = 1200                            # seconds for one page: a hand-written 3D scene takes over a minute alone, and four at once share the processor


def check(video: Video, names: Sequence[str] = ()) -> Dict[str, Any]:
    """Check the page of every beat, or of the ones named, in every format."""
    drawing, easel = board.draw(video), board.easel_of(video)
    there = [place["id"] for place in easel.placed]
    unknown = [name for name in names if name not in there]
    if unknown:
        raise Problem(f"There is no beat {', '.join(unknown)} in the current cut.", "Beats: " + ", ".join(there))
    pages = [(name, look) for name in there if not names or name in names for look in easel.board["formats"]]

    def one(page: Any) -> List[Dict[str, Any]]:
        name, look = page
        entry = drawing["beats"][name]
        first, length = entry["settled"][look], entry["frames"] / float(video.fps)
        # A page written by hand can move at any time, so it is looked at from start to end.
        when = [] if easel.beats[name]["visual"]["kind"] == "custom" else ["--at", f"{first:.3f},{max(first, min(first + AGAIN, length - 0.5)):.3f}"]
        return [{"beat": name, "format": look, **found} for found in _ask(video, name, look, when)]

    with ThreadPoolExecutor(max(1, min(os.cpu_count() or 2, 6, int(memory_size() / 2 ** 31)))) as pool:
        found = [finding for findings in pool.map(one, pages) for finding in findings]
    return {"pages": len(pages), "beats": len({name for name, _ in pages}), "findings": found, "wrong": sum(finding["severity"] == "error" for finding in found)}


def _ask(video: Video, name: str, look: str, when: Sequence[str]) -> List[Dict[str, Any]]:
    command, env = hyperframes_command(video.project)
    page = board.page_file(video, name, look)
    try:
        done = subprocess.run([*command, "check", str(page), "--json", "--no-cache", "--no-craft", *when], stdin=subprocess.DEVNULL, capture_output=True, timeout=PATIENCE,
                              env={**env, "HYPERFRAMES_HISTORY_ROOT": str(video.work / "build" / "history")})
    except subprocess.TimeoutExpired:
        raise Problem(f"HyperFrames was still checking {name} ({FORMATS[look]['label']}) after {PATIENCE // 60} minutes.",
                      f"Check it alone, while nothing else is running: ve.py check {video.slug} --beat {name}") from None
    try:                                                      # it leaves with 1 when it has found something, and still says what
        answer = json.loads(done.stdout)
    except ValueError:
        raise Problem(f"HyperFrames could not check {name} ({FORMATS[look]['label']}).", "\n".join(done.stderr.decode("utf-8", "replace").strip().splitlines()[-6:])) from None
    seen, findings = set(), []
    for part in PARTS:
        for finding in answer.get(part, {}).get("findings", []):
            key = (finding["code"], finding.get("text") or finding.get("selector"))
            if finding["severity"] in ("error", "warning") and finding["code"] not in MEANT and key not in seen:
                seen.add(key)
                findings.append({"severity": finding["severity"], "code": finding["code"], "message": " ".join(finding["message"].split()), "at": finding.get("time"),
                                 "what": finding.get("text") or finding.get("selector") or ""})
    return findings


def describe(video: Video, result: Dict[str, Any]) -> str:
    beats = f"{result['beats']} beat{'s' if result['beats'] != 1 else ''}"
    if not result["findings"]:
        return f"✓ HyperFrames checked {beats}, {result['pages']} pages: everything fits, reads well and stays clear of what the apps draw on top."
    lines = [f"! HyperFrames checked {beats}, {result['pages']} pages, and has {len(result['findings'])} remark{'s' if len(result['findings']) != 1 else ''}:"]
    for finding in result["findings"]:
        moment = f" at {clock(finding['at'])}" if isinstance(finding["at"], (int, float)) else ""
        lines.append(f"  {'✗' if finding['severity'] == 'error' else '!'} {finding['beat']} {FORMATS[finding['format']]['label']}{moment}, {finding['code']}: {finding['message'][:260]}" + (f" [{finding['what'][:80]}]" if finding["what"] else ""))
    return "\n".join(lines)
