"""The command line: thin wrappers that call the engine and print what happened."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

from .core import Problem, Project, Video, clock, say, tree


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


def cmd_ad(project: Project, args: argparse.Namespace) -> None:
    """Start an ad from pictures and words, or add to one, and show what there is to plan with."""
    from . import ads
    video = ads.start(project, args.material, args.name, args.title, args.text, args.length, args.logo, args.music, args.reference)
    say(f"✓ videos/{video.slug}/")
    say(ads.describe(video))
    say(f"Next: plan the storyboard and draw it with ve.py board {video.slug} --plan plan.json")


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


# ---------------------------------------------------------------- storyboard

def cmd_beats(project: Project, args: argparse.Namespace) -> None:
    from . import board
    video = Video.open(project, args.video)
    say(json.dumps(board.skeleton(video), ensure_ascii=False, indent=1) if args.json else board.describe_split(video))


def cmd_reference(project: Project, args: argparse.Namespace) -> None:
    from . import reference, rough
    video = Video.open(project, args.video)
    path = reference.find(video, args.file)
    result = reference.study(video, path, None if args.no_speech or video.ad else rough.listener_for(video))
    meta = video.meta
    if meta.get("reference") != project.relative(path):
        meta["reference"] = project.relative(path)
        video.write("video", meta)
    say(reference.describe(result, f"videos/{video.slug}/work"))


def cmd_board(project: Project, args: argparse.Namespace) -> None:
    """Save a plan if one is given, then draw what changed and say what the board holds."""
    from . import board
    video = Video.open(project, args.video)
    if args.plan and args.change:
        raise Problem("Use --plan for a whole storyboard or --change for some of its beats, not both.")
    if args.plan or args.change or args.drop:
        board.save_plan(video, read_plan(args.plan or args.change) if args.plan or args.change else {}, change=not args.plan, drop=args.drop, note=args.for_note)
    say(board.describe(video, board.draw(video)))
    say(f"Stills: videos/{video.slug}/work/board/")


def cmd_check(project: Project, args: argparse.Namespace) -> int:
    from . import pagecheck
    video = Video.open(project, args.video)
    result = pagecheck.check(video, args.beat)
    say(pagecheck.describe(video, result))
    return 1 if result["wrong"] else 0


def read_plan(where: str) -> Dict[str, Any]:
    try:
        plan = json.loads(sys.stdin.read() if where == "-" else Path(where).read_text("utf-8"))
    except OSError:
        raise Problem(f"There is no file {where}.") from None
    except ValueError as error:
        raise Problem(f"The plan is not valid JSON: {error}") from None
    if not isinstance(plan, dict):
        raise Problem("A plan is an object with a list of beats.", 'Like {"beats": [{"at": "w5", "visual": {"kind": "talk"}}]}')
    return plan


# ---------------------------------------------------------------- the finished video

def cmd_render(project: Project, args: argparse.Namespace) -> int:
    from . import render
    video = Video.open(project, args.video)
    result = render.render(video)
    say(render.describe(video, result))
    return 1 if any(report["wrong"] for report in result["sync"].values()) else 0


# ---------------------------------------------------------------- the look

def cmd_font(project: Project, args: argparse.Namespace) -> None:
    from . import style
    font = style.fetch_font(args.family, args.weight)
    say(f"✓ {font['family']} {font['weight']}. In a plan's style, under \"headline\" or \"text\":")
    say(json.dumps(font, ensure_ascii=False))


def cmd_style(project: Project, args: argparse.Namespace) -> None:
    from . import board, style
    if args.action == "use":
        video = Video.open(project, args.video)
        if not (style.SAVED / "style.json").is_file():
            raise Problem("There is no saved style yet.", "Save one with: ve.py style save <video> --said \"their words\"")
        board.save_plan(video, {"style": style.starting_style()}, change=True)
        say(board.describe(video, board.draw(video)))
        return
    video = Video.open(project, args.video) if args.video or list(project.videos.glob("*/video.json")) else None
    saved = video.read("storyboard") if video else None
    look = style.fill(saved["style"]) if saved else style.starting_style()
    if args.action == "save":
        if not saved:
            raise Problem("There is no storyboard to take a style from yet.")
        if not args.said.strip():
            raise Problem("Saving a style changes how every later video starts, so it needs the person's yes.", 'Ask them, then: ve.py style save <video> --said "their words"')
        folder = style.keep(look, video.slug, args.name)                                             # type: ignore[union-attr]
        say(f"✓ Saved as the codevideostyle skill: {project.relative(folder)}/. New storyboards start from it.")
        return
    words = style.in_words(look)
    say(f"{look['name']}, " + (f"as used in “{video.slug}”" if saved and video else "the style a new storyboard starts from"))
    for name in ("headline", "text", "colours", "captions"):
        say(f"  {name.capitalize()}: {words[name]}".replace("`", ""))
    motion = look["motion"]
    say(f"  Motion: in {motion['enter']:g} s, out {motion['leave']:g} s, {motion['ease']}; punch-in {motion['punch']:g}×, creep {motion['push']:.0%}")
    if args.action == "card":
        out = (video.work if video else project.tools) / "style.png"
        say(f"  Picture: {project.relative(style.card(project, look, out))}")


# ---------------------------------------------------------------- where things stand

def cmd_status(project: Project, args: argparse.Namespace) -> None:
    from . import review
    slugs = [Video.open(project, args.video).slug] if args.video else sorted(path.parent.name for path in project.videos.glob("*/video.json"))
    for slug in slugs:
        say(review.describe_progress(Video(project, slug)))
    waiting, albums = ([], []) if args.video else (project.new_recordings(), project.new_albums())
    if waiting:
        say(f"New in raw/: {', '.join(path.relative_to(project.raw).as_posix() for path in waiting)}. Start with: ve.py new <recording>")
    for folder, count in albums:
        inside = "" if folder == project.raw else folder.relative_to(project.raw).as_posix()
        say(f"New in raw/: {count} picture{'s' if count != 1 else ''}{f' in {inside}/' if inside else ''}. Make an ad from them with: ve.py ad{f' {inside}' if inside else ''}")
    if not (slugs or waiting or albums):
        say("No videos yet. Put a recording in raw/, then: ve.py new <recording>. For an ad without one, put its pictures there, then: ve.py ad <folder>")


def cmd_smoke(project: Project, args: argparse.Namespace) -> int:
    from . import smoke
    clip = smoke.pick_clip(project, args.clip)
    say(f"Testing with {project.relative(clip)}")
    report = smoke.Smoke(project, clip).run()
    say()
    say(tree(project.root, skip=(".git", ".tools", "__pycache__"), deepest=3))
    failed = [step for step in report["steps"] if not step["ok"]]
    say()
    say("Failed:" if failed or report["setup_trouble"] else "Nothing failed.")
    for step in failed:
        say(f"  {step['step']}: {step['detail']}")
    for line in report["setup_trouble"]:
        say(f"  During setup, got round: {line}")
    say(f"The test frame: {smoke.FOLDER}/frame.png")
    return 1 if failed else 0


def cmd_tree(project: Project, args: argparse.Namespace) -> None:
    say(tree(project.root, skip=(".git", ".tools", "__pycache__"), deepest=args.depth))


# ---------------------------------------------------------------- reviewing

def cmd_open(project: Project, args: argparse.Namespace) -> None:
    from . import server
    server.serve(project, Video.open(project, args.video) if args.video else None, args.port, not args.no_browser)


def cmd_pack(project: Project, args: argparse.Namespace) -> None:
    from . import pack
    video = Video.open(project, args.video)
    if args.published:
        if not args.version:
            raise Problem("Which version did the page get?", "Add --version with the version the last publish returned.")
        pack.record(video, args.published, args.version, args.url)
        return say(f"✓ Noted. The next ve.py pack {video.slug} lists only what changed.")
    say(pack.describe(video, pack.shipment(video, pack.build(video))))


def cmd_receive(project: Project, args: argparse.Namespace) -> None:
    from . import pack, review
    video = Video.open(project, args.video)
    try:
        text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text("utf-8")
    except OSError:
        raise Problem(f"There is no file {args.file}.") from None
    told = review.take_in(video, pack.read_decisions(text))
    say("From their page:" if told else "Nothing new from their page.")
    for line in told:
        say(f"  {line}")
    say(review.describe_progress(video))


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


def cmd_back(project: Project, args: argparse.Namespace) -> None:
    """Without --to this only lists what there is."""
    from . import board, review, rough
    video = Video.open(project, args.video)
    if not args.to:
        return say(review.describe_versions(video, args.stage))
    doc = review.go_back(video, args.stage, args.to, args.for_note)
    if args.stage == "cut":
        say(rough.describe(video))
        print_joins(rough.check_joins(video))
    else:
        say(board.describe(video, board.draw(video)))
    say(f"✓ Version {args.to} of the {review.STAGES[args.stage]} is back, as version {doc['version']}.")


def cmd_notes(project: Project, args: argparse.Namespace) -> None:
    from . import board, review
    video = Video.open(project, args.video)
    if args.add:
        at = args.at or (board.start_of(video, args.beat) if args.beat else 0.0)
        note = review.add_note(video, args.stage, args.add, at, args.beat)
        say(f"✓ Added {note['id']} at {clock(note['at'])}")
    if args.done or args.answer:
        if args.answer and not args.reply:
            raise Problem("An answer needs words.", 'Use --answer n3 --reply "what you want to tell them"')
        note = review.change_note(video, args.done or args.answer, state="done" if args.done else None, reply=args.reply)
        say(f"✓ {note['id']} {'done' if args.done else 'answered, and still open'}" + (f": {note['reply']}" if note["reply"] else ""))
    if not (args.add or args.done or args.answer):
        say(review.describe_notes(review.open_notes(video)))


# ---------------------------------------------------------------- the parser

def build_parser() -> argparse.ArgumentParser:
    from .doctor import DEFAULT_MODEL
    parser = argparse.ArgumentParser(prog="ve.py", description="Rough cut, storyboard and editor for talking videos, and ads from pictures and text.")
    commands = parser.add_subparsers(dest="command", metavar="command", required=True)

    def add(name: str, run, help: str, video: bool = True) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help, description=help)
        command.set_defaults(run=run)
        if video:
            needed = name in ("wait", "approve", "receive", "back")    # another word follows, so the name cannot be left out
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

    ad = add("ad", cmd_ad, "start an ad from pictures and text, or add to one", video=False)
    ad.add_argument("material", nargs="*", help="folders or files in raw/ or B-roll/: pictures, a logo, music, a text file (not needed when there is one new set of pictures)")
    ad.add_argument("--name", default="", help="folder name for this ad")
    ad.add_argument("--title", default="", help="its title, and the name on the closing card when there is no logo")
    ad.add_argument("--text", default="", help="their words, or a text file that holds them (default: the text files beside the pictures)")
    ad.add_argument("--length", type=float, default=None, metavar="SECONDS", help="how long it should be, or 0 to let the words decide")
    ad.add_argument("--logo", default="", help="which picture is the logo (default: the one with logo in its name)")
    ad.add_argument("--music", default="", help="which sound file to use, or none (default: the only one there)")
    ad.add_argument("--reference", default="", help="a video in references/ whose pacing and look to follow")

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

    add("beats", cmd_beats, "suggest how to split the cut into beats, with word IDs").add_argument("--json", action="store_true", help="as a plan to fill in")
    study = add("reference", cmd_reference, "measure a reference video's pacing and draw a sheet of its shots")
    study.add_argument("file", nargs="?", default="", help="file name in references/ (not needed when the video already has one)")
    study.add_argument("--no-speech", action="store_true", help="skip listening to it")
    board = add("board", cmd_board, "make, change or redraw the storyboard")
    board.add_argument("--plan", default="", metavar="FILE", help="the whole storyboard as JSON, or - to read it from the input")
    board.add_argument("--change", default="", metavar="FILE", help="only the beats to change, in the same form")
    board.add_argument("--drop", action="append", default=[], metavar="b4", help="take a beat off the board")
    board.add_argument("--for-note", default="", metavar="n3", help="the note that asked for this; keeps an approved storyboard approved")
    check = add("check", cmd_check, "run HyperFrames' own checks on the storyboard's pages: layout, contrast, safe areas, errors")
    check.add_argument("--beat", action="append", default=[], metavar="b4", help="only this beat (may be repeated; default: all)")
    add("render", cmd_render, "build both videos from the approved cut and storyboard; only changed beats are rendered again")

    font = add("font", cmd_font, "get an open-licensed font by name", video=False)
    font.add_argument("family", help="as on fontsource.org, like \"Archivo Black\"")
    font.add_argument("--weight", type=int, default=700)
    look = commands.add_parser("style", help="show a style, draw it, keep it for later videos, or use the kept one")
    look.set_defaults(run=cmd_style)
    look.add_argument("action", choices=("show", "card", "save", "use"))
    look.add_argument("video", nargs="?")
    look.add_argument("--name", default="", help="what to call it when saving")
    look.add_argument("--said", default="", help="for save: the person's own words agreeing to it")

    add("status", cmd_status, "where each video stands and what comes next")
    add("smoke", cmd_smoke, "prove that every tool works, on a test clip", video=False).add_argument("clip", nargs="?", default="", help="a clip in raw/ (default: a test clip, or the smallest one)")
    add("tree", cmd_tree, "show the project's folders", video=False).add_argument("--depth", type=int, default=3)

    player = add("open", cmd_open, "open the player in the browser")
    player.add_argument("--port", type=int, default=4747)
    player.add_argument("--no-browser", action="store_true", help="only print the address")
    pack = add("pack", cmd_pack, "make a copy of the review page to publish, for when they cannot reach this computer")
    pack.add_argument("--published", default="", metavar="SLUG", help="record where it was published")
    pack.add_argument("--version", default="", help="with --published: the version it got")
    pack.add_argument("--url", default="", help="with --published: its address, to give the person again later")
    add("receive", cmd_receive, "bring in what they decided on the published page").add_argument("file", help="what db_get returned or they pasted, or - to read it from the input")
    wait = add("wait", cmd_wait, "wait until the person approves a stage or sends notes")
    wait.add_argument("stage", choices=("cut", "board", "edit"))
    wait.add_argument("--minutes", type=float, default=0, help="stop waiting after this long (default: never)")
    approve = add("approve", cmd_approve, "record an approval the person gave in chat")
    approve.add_argument("stage", choices=("cut", "board", "edit"))
    approve.add_argument("--said", required=True, help="the person's own words")
    back = add("back", cmd_back, "list the earlier versions of the cut or storyboard, or bring one back")
    back.add_argument("stage", choices=("cut", "board"))
    back.add_argument("--to", type=int, default=0, metavar="3", help="the version to bring back")
    back.add_argument("--for-note", default="", metavar="n3", help="the note that asked for this; keeps an approval")
    notes = add("notes", cmd_notes, "list open notes, add one, or answer one")
    notes.add_argument("--add", default="", metavar="TEXT")
    notes.add_argument("--stage", choices=("cut", "board", "edit"), default="edit")
    notes.add_argument("--at", type=float, default=0, metavar="SECONDS")
    notes.add_argument("--beat", default="")
    notes.add_argument("--done", default="", metavar="n3", help="the change is made")
    notes.add_argument("--answer", default="", metavar="n3", help="reply but leave the note open, when something is needed from them first")
    notes.add_argument("--reply", default="", help="what was changed or is needed, shown under the note")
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
