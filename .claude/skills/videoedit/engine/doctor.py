"""Check the tools this workflow needs, and install only the ones that are missing."""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import venv
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .core import ENGINE, Problem, Project, load_json, now, quiet_env, run, save_json, say

HYPERFRAMES, PLAYWRIGHT, WHISPER = "0.10.80", "1.63.0", "1.2.1"
# PyAV 19 dropped an argument that faster-whisper 1.2.1 still passes, so opening a media file crashes with it.
PYTHON_PACKAGES = [f"faster-whisper=={WHISPER}", "av>=11,<19"]
PICTURE_PACKAGES = ["pillow>=10.3,<13", "pillow-heif>=0.16,<2"]        # photos for ads, with the HEIC files iPhones make
NODE_NEEDS = (22, 19)
DEFAULT_MODEL = "small.en"

SYSTEM_INSTALL = {
    "ffmpeg": {"brew": ["ffmpeg"], "winget": ["Gyan.FFmpeg"], "apt-get": ["ffmpeg"], "dnf": ["ffmpeg"], "pacman": ["ffmpeg"]},
    "node": {"brew": ["node"], "winget": ["OpenJS.NodeJS.LTS"]},
}
BY_HAND = {"ffmpeg": "Get it from https://ffmpeg.org/download.html", "node": "Get the LTS version from https://nodejs.org"}


@dataclass
class Check:
    key: str
    label: str
    ok: bool
    detail: str = ""
    how: str = "already there"
    fix: str = ""


class Doctor:
    """Runs the checks, does the installs, and remembers what went wrong on the way."""

    def __init__(self, project: Project, model: str = DEFAULT_MODEL) -> None:
        self.project, self.model, self.trouble = project, model, []  # type: Project, str, List[str]
        self.tools = project.tools

    # ------------------------------------------------------------ checks

    def ffmpeg(self) -> Check:
        try:
            first = run(["ffmpeg", "-version"]).decode().splitlines()[0]
            run(["ffprobe", "-version"])
            encoders = run(["ffmpeg", "-hide_banner", "-encoders"]).decode()
        except Problem as problem:
            return Check("ffmpeg", "FFmpeg", False, str(problem), fix=BY_HAND["ffmpeg"])
        version = (re.search(r"version (\S+)", first) or [first, first])[1].split("-")[0]
        lacking = [name for name in ("libx264", " aac ") if name not in encoders]
        if lacking:
            return Check("ffmpeg", "FFmpeg", False, f"{version} was built without {', '.join(lacking)}", fix=BY_HAND["ffmpeg"])
        return Check("ffmpeg", "FFmpeg", True, version)

    def node(self) -> Check:
        try:
            version = run(["node", "--version"]).decode().strip().lstrip("v")
        except Problem as problem:
            return Check("node", "Node.js", False, str(problem), fix=BY_HAND["node"])
        ok = tuple(int(part) for part in version.split(".")[:2]) >= NODE_NEEDS
        return Check("node", "Node.js", ok, version, fix="" if ok else f"HyperFrames needs Node {NODE_NEEDS[0]}.{NODE_NEEDS[1]} or newer. {BY_HAND['node']}")

    def hyperframes(self) -> Check:
        folder = hyperframes_folder(self.project)
        if not folder:
            return Check("hyperframes", "HyperFrames", False, "not installed")
        try:
            version = run(["node", folder / "bin" / "hyperframes.mjs", "--version"], timeout=90).decode().strip()
        except Problem as problem:
            return Check("hyperframes", "HyperFrames", False, f"{problem} {problem.fix}")
        return Check("hyperframes", "HyperFrames", True, version)

    def whisper(self) -> Check:
        python = venv_python(self.project)
        if not python.is_file():
            return Check("whisper", "faster-whisper", False, "not installed")
        probe = "import json, av, faster_whisper as f; print(json.dumps([f.__version__, av.__version__]))"
        try:
            version, av = json.loads(run([python, "-c", probe], timeout=90))
        except Problem as problem:
            return Check("whisper", "faster-whisper", False, f"does not start: {problem.fix.splitlines()[-1] if problem.fix else problem}")
        if int(av.split(".")[0]) >= 19:
            return Check("whisper", "faster-whisper", False, f"{version} with PyAV {av}, which it cannot open files with")
        return Check("whisper", "faster-whisper", True, version)

    def speech_model(self) -> Check:
        folder = model_folder(self.project, self.model)
        ok = (folder / "model.bin").is_file() and (folder / "config.json").is_file()
        size = f", {(folder / 'model.bin').stat().st_size >> 20} MB" if ok else ""
        return Check("model", "Speech model", ok, f"{self.model}{size}" if ok else f"{self.model} not downloaded")

    def pictures(self) -> Check:
        python = venv_python(self.project)
        if not python.is_file():
            return Check("pictures", "Pillow", False, "not installed")
        try:
            version, heif = json.loads(run([python, "-c", "import json, PIL, pillow_heif as h; print(json.dumps([PIL.__version__, h.__version__]))"], timeout=90))
        except Problem as problem:
            words = problem.fix.splitlines()[-1] if problem.fix else str(problem)
            return Check("pictures", "Pillow", False, "not installed" if "No module named" in words else f"does not start: {words}")
        return Check("pictures", "Pillow", True, f"{version}, HEIC {heif}")

    def playwright(self) -> Check:
        try:
            found = ask_browser(self.project, {"task": "check"})
        except Problem as problem:
            words = problem.fix.splitlines()[0] if problem.fix else str(problem)
            return Check("playwright", "Playwright", False, "not installed" if "Cannot find module" in words else words[:160])
        self._remember_browser(found)
        return Check("playwright", "Playwright", True, f"{found['version']}, Chromium {found['browser']}")

    def _remember_browser(self, found: Dict[str, str]) -> None:
        if found.get("shell") and sys.platform.startswith("linux"):
            save_json(self.tools / "browser.json", {"hyperframes_browser": found["shell"]})

    # ------------------------------------------------------------ installs

    def install_system(self, name: str) -> None:
        for manager, packages in SYSTEM_INSTALL[name].items():
            if not shutil.which(manager):
                continue
            command = {"brew": ["brew", "install"], "winget": ["winget", "install", "-e", "--accept-source-agreements", "--accept-package-agreements", "--id"],
                       "apt-get": ["apt-get", "install", "-y"], "dnf": ["dnf", "install", "-y"], "pacman": ["pacman", "-S", "--noconfirm"]}[manager]
            if manager in ("apt-get", "dnf", "pacman") and hasattr(os, "geteuid") and os.geteuid() != 0:
                command = ["sudo", "-n", *command]
            run([*command, *packages], what=f"{manager} install {packages[0]}")
            return
        raise Problem(f"Nothing here can install {name}.", BY_HAND[name])

    def install_node_packages(self, packages: List[str]) -> None:
        self.tools.mkdir(parents=True, exist_ok=True)
        if not (self.tools / "package.json").is_file():
            save_json(self.tools / "package.json", {"name": "videoedit-tools", "private": True})
        npm = "npm.cmd" if os.name == "nt" else "npm"
        run([npm, "install", "--prefix", self.tools, "--no-fund", "--no-audit", "--save-exact", *packages], what="npm install")

    def install_browser(self) -> None:
        cli = self.tools / "node_modules" / "playwright" / "cli.js"
        run(["node", cli, "install", "chromium"], what="Playwright's browser download")

    def install_python_packages(self, packages: List[str]) -> None:
        if sys.version_info < (3, 9):
            raise Problem(f"Python {platform.python_version()} is too old for this.", "Install Python 3.9 or newer from https://www.python.org")
        if not venv_python(self.project).is_file():
            venv.EnvBuilder(with_pip=True, clear=True).create(str(self.tools / "venv"))
        run([venv_python(self.project), "-m", "pip", "install", "-q", "--disable-pip-version-check", *packages], what="pip install")

    def install_model(self) -> None:
        """Hugging Face first; Google's copy of the same weights when that is blocked."""
        python, target = venv_python(self.project), model_folder(self.project, self.model)
        fetch = ("import sys; from faster_whisper import download_model; "
                 "download_model(sys.argv[1], output_dir=sys.argv[2])")
        env_note = "huggingface.co could not be reached"
        try:
            run([python, "-c", fetch, self.model, target], what="Speech model download", timeout=1800)
            return
        except Problem as problem:
            shutil.rmtree(target, ignore_errors=True)
            env_note = f"{env_note} ({_last_reason(problem.fix)})"
        from .mirror import WEIGHTS
        if self.model not in WEIGHTS:
            raise Problem(f"The {self.model} speech model could not be downloaded: {env_note}.", "Allow huggingface.co on this network, or use small.en.")
        run([python, "-m", "pip", "install", "-q", "--disable-pip-version-check", "h5py"], what="pip install h5py")
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; from engine.mirror import fetch; "
                "fetch(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]), lambda line: print('  ' + line, flush=True))")
        run([python, "-c", code, ENGINE.parent, self.model, target, self.tools / "download"], what="Speech model download (second source)", timeout=3600)
        self.trouble.append(f"{env_note}, so the {self.model} speech model came from Google's copy of the same weights, checked against its published checksum")

    # ------------------------------------------------------------ the two commands

    def check_all(self) -> List[Check]:
        with ThreadPoolExecutor(4) as pool:
            return list(pool.map(lambda check: check(), [self.ffmpeg, self.node, self.hyperframes, self.whisper, self.speech_model, self.pictures, self.playwright]))

    def install_missing(self) -> List[Check]:
        before = {check.key: check for check in self.check_all()}
        for name in ("ffmpeg", "node"):
            if not before[name].ok:
                self._try(name, lambda name=name: self.install_system(name))

        def node_side() -> None:
            packages = [pin for key, pin in (("hyperframes", f"hyperframes@{HYPERFRAMES}"), ("playwright", f"playwright@{PLAYWRIGHT}")) if not before[key].ok]
            if packages and self._try("npm packages", lambda: self.install_node_packages(packages)) and not before["playwright"].ok:
                self._try("playwright browser", self.install_browser)

        def python_side() -> None:
            if not before["pictures"].ok:
                self._try("Pillow", lambda: self.install_python_packages(PICTURE_PACKAGES))
            if not before["whisper"].ok and not self._try("faster-whisper", lambda: self.install_python_packages(PYTHON_PACKAGES)):
                return
            if not before["model"].ok:
                self._try("speech model", self.install_model)

        with ThreadPoolExecutor(2) as pool:
            for job in (pool.submit(node_side), pool.submit(python_side)):
                job.result()
        after = self.check_all()
        for check in after:
            if check.ok and not before[check.key].ok:
                check.how = "installed now"
        save_json(self.tools / "setup.json", {"at": now(), "system": platform.platform(), "checks": [asdict(c) for c in after], "trouble": self.trouble})
        return after

    def _try(self, name: str, install: Callable[[], None]) -> bool:
        say(f"… installing {name}")
        try:
            install()
            return True
        except Problem as problem:
            self.trouble.append(f"{name}: {problem} {problem.fix}".strip())
            return False


def _last_reason(text: str) -> str:
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return (lines[-1] if lines else "no answer")[:140]


# ---------------------------------------------------------------- finding what was installed

def venv_python(project: Project) -> Path:
    folder = project.tools / "venv"
    return folder / "Scripts" / "python.exe" if os.name == "nt" else folder / "bin" / "python"


def model_folder(project: Project, name: str) -> Path:
    return project.tools / "models" / f"faster-whisper-{name}"


def hyperframes_folder(project: Project) -> Optional[Path]:
    """The project's own copy first, then one the person already had."""
    places = [project.tools / "node_modules" / "hyperframes"]
    shim = shutil.which("hyperframes")
    if shim:
        real = Path(shim).resolve()
        places += [real.parents[1], real.parent / "node_modules" / "hyperframes"]
    return next((place for place in places if (place / "bin" / "hyperframes.mjs").is_file()), None)


def hyperframes_command(project: Project) -> Tuple[List[str], Dict[str, str]]:
    """How to start HyperFrames, and the environment to start it in."""
    folder = hyperframes_folder(project)
    if not folder:
        raise Problem("HyperFrames is not installed.", "Run: ve.py setup")
    env = quiet_env()
    browser = (load_json(project.tools / "browser.json", {}) or {}).get("hyperframes_browser")
    if browser and Path(browser).is_file():
        env.setdefault("HYPERFRAMES_BROWSER_PATH", browser)
    # HyperFrames hides most variables from its browser. A cloud machine chooses a far quicker way to draw 3D with these, for the same picture.
    chosen = sorted(name for name in env if name.startswith(("CHROMIUM_", "SWIFTSHADER_")))
    if chosen:
        env.setdefault("HYPERFRAMES_CHROME_ENV_PASSTHROUGH", ",".join(chosen))
    return ["node", str(folder / "bin" / "hyperframes.mjs")], env


def ask_browser(project: Project, request: Dict) -> Dict:
    """Run one Playwright job (see browser.cjs)."""
    body = json.dumps({**request, "tools": str(project.tools)}).encode("utf-8")
    reply = run(["node", ENGINE / "browser.cjs"], stdin=body, what="Playwright", timeout=300)
    return json.loads(reply)


def print_checks(checks: List[Check], trouble: List[str]) -> bool:
    for check in checks:
        mark = "✓" if check.ok else "✗"
        say(f"{mark} {check.label:<15} {check.detail}" + (f"  ({check.how})" if check.ok else ""))
        if not check.ok and check.fix:
            say(f"  {check.fix}")
    for line in trouble:
        say(f"! {line}")
    return all(check.ok for check in checks)
