#!/usr/bin/env python3
"""videoedit: one command for the whole workflow.  python3 .claude/skills/videoedit/ve.py --help"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True

if sys.version_info < (3, 9):
    sys.exit("videoedit needs Python 3.9 or newer: https://www.python.org/downloads/")

from engine.core import Project, use_utf8_output  # noqa: E402

SETUP_COMMANDS = {"setup", "doctor"}


def enter_venv() -> None:
    """Everything except setup runs inside .tools/venv, where faster-whisper and numpy live."""
    from engine.doctor import venv_python

    python = venv_python(Project.find())
    inside = Path(sys.prefix).resolve() == python.parents[1].resolve()
    wants_setup = len(sys.argv) < 2 or sys.argv[1] in SETUP_COMMANDS or sys.argv[1].startswith("-")
    if inside or wants_setup:
        return
    if not python.is_file():
        sys.exit("✗ Setup has not been run yet.\n  Run: python3 .claude/skills/videoedit/ve.py setup")
    command = [str(python), "-X", "utf8", str(Path(__file__).resolve()), *sys.argv[1:]]
    if os.name == "nt":  # exec on Windows detaches from the terminal, so wait for the child instead
        sys.exit(subprocess.call(command))
    os.execv(command[0], command)


if __name__ == "__main__":
    use_utf8_output()
    enter_venv()
    from engine.cli import main

    sys.exit(main(sys.argv[1:]))
