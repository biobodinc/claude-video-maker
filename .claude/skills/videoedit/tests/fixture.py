"""A small recording in which every frame and every moment of sound can be recognised, and a project around it. And a small shop, to make ads for.

Each frame carries its own number as a pattern of blocks, so a finished video can be read back frame by frame
and compared with what the cut asked for, without trusting any of the code under test.
"""
import contextlib
import io
import subprocess
import sys
import wave
from fractions import Fraction
from pathlib import Path
from unittest import mock

import numpy as np

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL))
from engine import board, cutlist, rough, scenes, style  # noqa: E402
from engine.core import Project, Video  # noqa: E402

WIDTH, HEIGHT, CELL, SIDE = 1280, 720, 72, 4                    # a 4 x 4 grid of blocks in the middle, inside the tall crop too
BITS = SIDE * SIDE - 2                                          # two blocks are fixed: one white, one black
RATE = 48000
style.SAVED = SKILL / "tests" / "nothing-saved"                # tests start from the built-in look, whatever look the person has saved


def pattern(number):
    """The blocks for one frame number. Neighbouring numbers differ in one block (Gray code)."""
    code = number ^ (number >> 1)
    blocks = [1, 0] + [(code >> bit) & 1 for bit in range(BITS)]
    return np.array(blocks, bool).reshape(SIDE, SIDE)


def number(blocks):
    """The frame number in a grid of brightness values, or None when it is not a pattern."""
    bright = blocks > (blocks[0, 0] + blocks[0, 1]) / 2
    if blocks[0, 0] - blocks[0, 1] < 60:
        return None
    code, value = sum(int(on) << bit for bit, on in enumerate(bright.ravel()[2:])), 0
    while code:
        value, code = value ^ code, code >> 1
    return value


def rustle(seconds, seed):
    """A sound that never repeats, so any moment of it can be found again."""
    count, rng = round(seconds * RATE), np.random.default_rng(seed)
    noise = rng.normal(0, 1, count + 64).astype(np.float32)
    soft = np.convolve(noise, np.ones(12) / 12, "valid")[:count]
    swell = np.interp(np.arange(count) / RATE, np.arange(0, seconds + 1, 0.11), rng.uniform(0.02, 0.5, int(seconds / 0.11) + 12)[: len(np.arange(0, seconds + 1, 0.11))])
    return (np.clip(soft * swell, -0.95, 0.95) * 32767).astype("<i2")


def make_recording(path, fps=Fraction(30), seconds=12.0, late=0.0, seed=3):
    """Numbered frames with a rustling sound. `late` starts the sound that many seconds after the picture."""
    frames, sound = round(seconds * fps), rustle(seconds, seed)
    wav = Path(path).with_suffix(".sound.raw")
    wav.write_bytes(sound[round(late * RATE):].tobytes())
    command = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(fps), "-i", "-",
               *(["-itsoffset", str(late)] if late else []), "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", str(wav),
               "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", str(path)]
    feed = subprocess.Popen(command, stdin=subprocess.PIPE)
    ground = np.tile(np.linspace(70, 150, WIDTH, dtype=np.float32), (HEIGHT, 1)).astype(np.uint8)
    top, left = (HEIGHT - SIDE * CELL) // 2, (WIDTH - SIDE * CELL) // 2
    for index in range(frames):
        ground[top: top + SIDE * CELL, left: left + SIDE * CELL] = np.kron(pattern(index), np.ones((CELL, CELL), bool)) * 215 + 20
        feed.stdin.write(ground.tobytes())
    feed.stdin.close()
    if feed.wait():
        raise RuntimeError("The test recording could not be made.")
    wav.unlink()
    return frames


def read_numbers(path, width, height):
    """The frame number shown in every frame of a finished video where the recording fills the screen, unzoomed."""
    scale = max(width / WIDTH, height / HEIGHT)
    cell = CELL * scale
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={width // 4}:{height // 4}:flags=area,format=gray", "-f", "rawvideo", "-"], check=True, stdout=subprocess.PIPE).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, height // 4, width // 4).astype(np.float32)
    centres = [(np.arange(SIDE) - SIDE / 2 + 0.5) * cell + middle for middle in (height / 2, width / 2)]
    reach = max(2, int(cell / 4 * 0.2))
    found = []
    for frame in frames:
        grid = np.array([[frame[int(y / 4) - reach: int(y / 4) + reach, int(x / 4) - reach: int(x / 4) + reach].mean() for x in centres[1]] for y in centres[0]])
        found.append(number(grid))
    return found


def make_project(root, clips, fps=Fraction(30), seconds=12.0, late=0.0, say=None, slug="test"):
    """A project with one video, already heard and cut, without needing the speech model. `clips` are (first, last) frames of the edit."""
    root = Path(root)
    for name in ("raw", "references", "B-roll"):
        (root / name).mkdir(parents=True, exist_ok=True)
    make_recording(root / "raw" / f"{slug}.mp4", fps, seconds, late)
    video: Video = rough.start(Project(root), f"{slug}.mp4", slug)
    gap = 0.4
    words = [{"id": f"w{i + 1:04d}", "text": f"word{i + 1}" + ("." if i % 6 == 5 else ""), "start": round(0.1 + i * gap, 3), "end": round(0.1 + i * gap + 0.3, 3), "sure": 0.9}
             for i in range(int((seconds - 0.2) / gap))]
    if say:
        words = say
    video.write("transcript", {"language": "en", "words": words, "sounds": [[0.0, seconds]], "unclear": [], "noises": [], "room": {"floor": -60.0, "speech": -20.0, "on": -40.0}, "model": "none", "made": ""})
    cuts = {"version": 1, "fps": str(video.fps), "frames": video.meta["frames"], "made": "", "clips": [{"id": f"c{i + 1}", "in": a, "out": b} for i, (a, b) in enumerate(clips)],
            "hook": {"words": [words[0]["id"], words[2]["id"]], "text": "", "note": "", "asked": ""}, "removed": [], "pauses": [], "flags": [], "spelling": {}, "approved": None}
    cutlist.check(cuts["clips"], cuts["frames"])
    rough.save_cuts(video, cuts)
    return video


WORDS = "Made to last.\nHeavy cotton, 240 g.\nPrinted in small runs.\nWas 39 €, now 29 € until Sunday.\nOrder at northfold.example"


def stills(video):
    """Every still of the storyboard, brought up to date, as (beat, shape) -> its pixels."""
    from PIL import Image
    found = {}
    with contextlib.redirect_stdout(io.StringIO()):
        beats = board.draw(video)["beats"]
    for name, entry in beats.items():
        for shape, still in entry["stills"].items():
            with Image.open(video.work / "board" / still) as picture:
                found[name, shape] = np.asarray(picture.convert("RGB"), int)
    return found


def cut_off(video):
    """Where type, or the colour behind it, is partly hidden by the mask it comes up in, and how much of it. Every still is drawn a second time
    with nothing masked, to compare. A difference has to show twice: what is cut off is cut off every time, but in about 150 runs one
    difference turned up that never came back."""
    def differing():
        masked, found = stills(video), {}
        with mock.patch.object(scenes, "SMALL_LETTERS", scenes.SMALL_LETTERS + ".mask{overflow:visible!important}"):
            free = stills(video)
        for where, picture in masked.items():
            gap = np.abs(picture - free[where]).max(axis=2)
            if gap.max() > 30:                                                            # below that it is an edge on half a pixel
                rows = np.flatnonzero((gap > 30).any(axis=1))
                found[where] = f"{' '.join(where)}: {(gap > 30).sum()} pixels in rows {rows[0]} to {rows[-1]}, by up to {gap.max()}"
        return found
    first = differing()
    again = differing() if first else {}
    return [f"{seen}; again: {again[where]}" for where, seen in first.items() if where in again]


def holds(picture):
    """Whether the first block of the built-in look's accent colour, from the top, goes all the way round the type on it: above, and below."""
    accent = picture[:, :, 0] - picture[:, :, 2] > 90                                     # also where its edge covers only half a pixel
    rows = np.flatnonzero(accent.any(axis=1))
    block = accent[rows[0]:rows[np.argmax(np.diff(rows, append=rows[-1] + 2) > 1)] + 1]
    block = block[:, np.flatnonzero(block.any(axis=0))[2:-2]]
    return bool(block[:3].any(axis=0).all()), bool(block[-3:].any(axis=0).all())


def make_shop(folder, seconds=6.0, music=True):
    """What someone with a shop might put in raw/: a photo, two products (one on white, one cut out), a logo, their words and some music. All of it made up."""
    from PIL import Image, ImageDraw
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    across, down = np.meshgrid(np.linspace(0, 1, 1600), np.linspace(0, 1, 1067))
    grain = np.random.default_rng(7).integers(0, 40, (1067, 1600))
    Image.fromarray(np.stack([across * 160 + grain, down * 120 + 40 + grain, (1 - across) * 150 + grain], axis=2).astype(np.uint8)).save(folder / "street.jpg", quality=92)

    def tee(colour, ground, name):
        picture = Image.new("RGBA", (1100, 1100), ground)
        ImageDraw.Draw(picture).polygon([(330, 150), (770, 150), (1010, 330), (900, 480), (800, 420), (800, 960), (300, 960), (300, 420), (200, 480), (90, 330)], fill=colour)
        (picture if not ground[3] else picture.convert("RGB")).save(folder / name)
    tee("#23304e", (255, 255, 255, 255), "tee-navy.png")
    tee("#c8502f", (0, 0, 0, 0), "tee-rust.png")
    logo = Image.new("RGBA", (900, 300), (0, 0, 0, 0))
    ImageDraw.Draw(logo).rectangle((40, 60, 860, 240), fill="#f4f2ea")
    logo.save(folder / "Logo light.png")
    (folder / "words.txt").write_text(WORDS, "utf-8")
    if music:
        make_music(folder / "tune.wav", seconds)


def make_music(path, seconds=6.0, seed=11):
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", ""))
        file.writeframes(rustle(seconds, seed).tobytes())
