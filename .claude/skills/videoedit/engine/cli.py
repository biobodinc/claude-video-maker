"""The command line: thin wrappers that call the engine and print what happened."""
from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Dict, List

from .core import Problem, Project, Video, clock, frame_time, say


# ---------------------------------------------------------------- setup

def cmd_setup(project: Project, args: argparse.Namespace) -> int:
    from .doctor import Doctor, print_checks
    made = project.make_folders()
    if made:
        say("✓ Made folders: " + ", ".join(made))
    doctor = Doctor(project, args.model)
    return 0 if print_checks(doctor.install_missing(), doctor.trouble) else 1


def cmd_doctor(project: Project, args: argparse.Namespace) -> int:
    from .doctor import Doctor, print_checks
    return 0 if print_checks(Doctor(project, args.model).check_all(), []) else 1


# ---------------------------------------------------------------- rough cut

def cmd_new(project: Project, args: argparse.Namespace) -> None:
    from . import rough
    video = rough.start(project, args.recording, args.name, args.title, args.hook, args.reference, args.language, args.model, args.names)
    say(f"Next: ve.py rough {video.slug}")


def cmd_transcribe(project: Project, args: argparse.Namespace) -> None:
    from . import rough
    rough.hear(Video.open(project, args.video))


def cmd_rough(project: Project, args: argparse.Namespace) -> None:
    """Transcribe if needed, cut, and check every join."""
    from . import rough
    video = Video.open(project, args.video)
    if not video.read("transcript"):
        rough.hear(video)
    cuts = rough.cut(video, args.again, args.hook)
    say(rough.describe(video))
    hook = cuts["hook"]
    if hook:
        say(f"Hook: “{hook['text']}”" + ("" if hook["asked"] else " (the first line; name another with --hook)"))
        if hook["note"]:
            say(f"! {hook['note']}")
    print_joins(rough.check_joins(video))


def cmd_words(project: Project, args: argparse.Namespace) -> None:
    from . import rough
    say(rough.describe(Video.open(project, args.video)))


def cmd_trim(project: Project, args: argparse.Namespace) -> None:
    from . import rough
    video = Video.open(project, args.video)
    if not (args.cut or args.restore or args.flag):
        raise Problem("Nothing to change.", "Use --cut w12-w16, --restore w3-w5 or --flag f2=cut.")
    rough.trim(video, args.cut, args.restore, args.flag, args.for_note)
    say(rough.describe(video))
    print_joins(rough.check_joins(video, listen=not args.quick))


def cmd_spell(project: Project, args: argparse.Namespace) -> None:
    from . import rough
    video = Video.open(project, args.video)
    rough.spell(video, args.fix)
    say(f"✓ Corrected {len(args.fix)} word{'s' if len(args.fix) != 1 else ''}. The cut itself did not change.")


def cmd_joins(project: Project, args: argparse.Namespace) -> int:
    from . import rough
    result = rough.check_joins(Video.open(project, args.video), listen=not args.quick)
    print_joins(result)
    return 1 if result["to_check"] else 0


def print_joins(result: Dict[str, Any]) -> None:
    how = "measured" if result["unheard"] else "measured and heard again"
    say(f"{'!' if result['to_check'] else '✓'} Joins {how}: {result['clean']} of {len(result['joins'])} clean")
    for join in result["joins"]:
        if not join["ok"]:
            say(f"  {join['id']} at {clock(join['at'])} ({join['left']}→{join['right']}): " + "; ".join(join["notes"]))


# ---------------------------------------------------------------- reviewing

def cmd_open(project: Project, args: argparse.Namespace) -> None:
    from . import server
    server.serve(project, Video.open(project, args.video) if args.video else None, args.port, not args.no_browser)


def cmd_wait(project: Project, args: argparse.Namespace) -> int:
    from . import review
    video = Video.open(project, args.video)
    result = review.wait(video, args.stage, limit=args.minutes * 60 if args.minutes else None)
    if result["answer"] == "approved":
        say(f"✓ They approved version {result['approval']['version']} of the {review.STAGES[args.stage]}.")
    elif result["answer"] == "notes":
        say(f"They sent notes on the {review.STAGES[args.stage]}:")
    else:
        say(f"Nothing yet on the {review.STAGES[args.stage]}. Still waiting for them.")
    if result["notes"]:
        say(review.describe_notes(result["notes"]))
    return 0 if result["answer"] != "nothing yet" else 3


def cmd_approve(project: Project, args: argparse.Namespace) -> None:
    from . import review
    video = Video.open(project, args.video)
    doc = review.approve(video, args.stage, via="chat", said=args.said)
    say(f"✓ Recorded: version {doc['version']} of the {review.STAGES[args.stage]} is approved (“{args.said}”).")


def cmd_notes(project: Project, args: argparse.Namespace) -> None:
    from . import review
    video = Video.open(project, args.video)
    if args.add:
        note = review.add_note(video, args.stage, args.add, args.at, args.beat)
        say(f"✓ Added {note['id']}")
    if args.done:
        note = review.change_note(video, args.done, state="done", reply=args.reply)
        say(f"✓ {note['id']} done" + (f": {note['reply']}" if note["reply"] else ""))
    if not (args.add or args.done):
        say(review.describe_notes(review.open_notes(video)))


# ---------------------------------------------------------------- the parser

def build_parser() -> argparse.ArgumentParser:
    from .doctor import DEFAULT_MODEL
    parser = argparse.ArgumentParser(prog="ve.py", description="Rough cut, storyboard and editor for talking videos.")
    commands = parser.add_subparsers(dest="command", metavar="command", required=True)

    def add(name: str, run, help: str, video: bool = True) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help, description=help)
        command.set_defaults(run=run)
        if video:
            needed = name in ("wait", "approve")               # another word follows, so the name cannot be left out
            command.add_argument("video", nargs=None if needed else "?", help="the video's folder name in videos/" + ("" if needed else " (not needed when there is only one)"))
        return command

    for name, run, help in (("setup", cmd_setup, "check the tools, install what is missing, make the folders"),
                            ("doctor", cmd_doctor, "check the tools without changing anything")):
        add(name, run, help, video=False).add_argument("--model", default=DEFAULT_MODEL, help="speech model (default: %(default)s)")

    new = add("new", cmd_new, "start a video from a recording in raw/", video=False)
    new.add_argument("recording", help="file name in raw/, part of one, or a path")
    new.add_argument("--name", default="", help="folder name for this video")
    new.add_argument("--title", default="")
    new.add_argument("--hook", default="", help="the opening line to protect, as it was said")
    new.add_argument("--reference", default="", help="a video in references/ whose pacing and look to follow")
    new.add_argument("--language", default="en", help="language code, or auto (default: %(default)s)")
    new.add_argument("--model", default=DEFAULT_MODEL, help="speech model (default: %(default)s)")
    new.add_argument("--names", default="", help="names and jargon to spell right, separated by commas")

    add("transcribe", cmd_transcribe, "write down every word with its timing")
    rough = add("rough", cmd_rough, "make the rough cut and check every join")
    rough.add_argument("--again", action="store_true", help="start the cut over, even if it was changed (the old one stays in history/)")
    rough.add_argument("--hook", default=None, help="the opening line to protect")
    add("words", cmd_words, "show the transcript with word IDs, what was cut and why")
    trim = add("trim", cmd_trim, "change the cut by word IDs or flags")
    trim.add_argument("--cut", action="append", default=[], metavar="w12-w16")
    trim.add_argument("--restore", action="append", default=[], metavar="w3-w5")
    trim.add_argument("--flag", action="append", default=[], metavar="f2=cut|restore|leave")
    trim.add_argument("--for-note", default="", metavar="n3", help="the note that asked for this; keeps an approved cut approved")
    trim.add_argument("--quick", action="store_true", help="measure the joins without listening to them again")
    add("spell", cmd_spell, "correct misheard words for the captions").add_argument("--fix", action="append", required=True, metavar="w94=and")
    joins = add("joins", cmd_joins, "check every join in the current cut")
    joins.add_argument("--quick", action="store_true", help="measure only, without listening again")

    player = add("open", cmd_open, "open the player in the browser")
    player.add_argument("--port", type=int, default=4747)
    player.add_argument("--no-browser", action="store_true", help="only print the address")
    wait = add("wait", cmd_wait, "wait until the person approves a stage or sends notes")
    wait.add_argument("stage", choices=("cut", "board", "edit"))
    wait.add_argument("--minutes", type=float, default=0, help="stop waiting after this long (default: never)")
    approve = add("approve", cmd_approve, "record an approval the person gave in chat")
    approve.add_argument("stage", choices=("cut", "board"))
    approve.add_argument("--said", required=True, help="the person's own words")
    notes = add("notes", cmd_notes, "list open notes, add one, or answer one")
    notes.add_argument("--add", default="", metavar="TEXT")
    notes.add_argument("--stage", choices=("cut", "board", "edit"), default="edit")
    notes.add_argument("--at", type=float, default=0, metavar="SECONDS")
    notes.add_argument("--beat", default="")
    notes.add_argument("--done", default="", metavar="n3")
    notes.add_argument("--reply", default="", help="what was changed, shown under the note")
    return parser


def main(argv: List[str]) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.run(Project.find(), args) or 0
    except Problem as problem:
        sys.stdout.flush()
        print(f"✗ {problem}", file=sys.stderr)
        for line in problem.fix.splitlines():
            print(f"  {line}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:                       # the reader (head, less) closed early
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
