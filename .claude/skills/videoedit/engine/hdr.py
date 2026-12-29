"""HDR footage, which phones film by default, brought to the normal range.

FFmpeg can do this by itself only when it was built with zimg, and Homebrew's, among others, is not: the picture then stays flat and grey.
Every FFmpeg can read a table of colours, so the whole conversion is worked out here and handed over as one. The same footage then looks
the same on every computer, and in the preview, the storyboard and the finished video alike.
"""
import atexit
import shutil
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np

KINDS = {"arib-std-b67": "hlg", "smpte2084": "pq"}      # what FFmpeg calls them, and what everyone else does
WHITE, PEAK = 203.0, 1000.0                             # nits: a white sheet of paper (ITU-R BT.2408), and the brightest light still told apart
KEPT = 0.5                                              # light up to half of white stays exactly as filmed; above that it bends, so highlights keep their detail
POINTS = 65                                             # steps per colour in the table; FFmpeg fills in between. Fewer would shift strong colours
SCREEN = 2.4                                            # the gamma of a normal screen (ITU-R BT.1886)
LUMA = np.array([0.2627, 0.6780, 0.0593])               # BT.2020
TO_BT709 = np.array([[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]])


def _hlg(signal: np.ndarray) -> np.ndarray:
    """Hybrid Log-Gamma (iPhones, most cameras) to nits on a 1000-nit screen: ITU-R BT.2100."""
    a, b, c = 0.17883277, 0.28466892, 0.55991073
    scene = np.where(signal <= 0.5, signal ** 2 / 3, (np.exp((signal - c) / a) + b) / 12)
    return 1000.0 * scene * np.maximum(scene @ LUMA, 1e-9)[..., None] ** 0.2


def _pq(signal: np.ndarray) -> np.ndarray:
    """PQ (HDR10, many Android phones) to nits: SMPTE ST 2084."""
    root = signal ** (1 / 78.84375)
    return 10000.0 * (np.maximum(root - 0.8359375, 0.0) / (18.8515625 - 18.6875 * root)) ** (1 / 0.1593017578125)


def _bend(light: np.ndarray) -> np.ndarray:
    """A straight line up to KEPT that goes over into a curve without a kink and reaches full white at PEAK (a Möbius curve)."""
    top = PEAK / WHITE
    a = -(KEPT ** 2) * (top - 1) / (KEPT ** 2 - 2 * KEPT + top)
    b = (KEPT ** 2 - 2 * KEPT * top + top) / (top - 1)
    return np.where(light <= KEPT, light, (b + KEPT) ** 2 / (b - a) * (light + a) / (light + b))


def to_normal(signal: np.ndarray, kind: str) -> np.ndarray:
    """Red, green and blue from 0 to 1 as they were saved, to what a normal screen shows. The brightest of the three sets the bend, so hues stay."""
    light = np.maximum({"hlg": _hlg, "pq": _pq}[kind](signal) / WHITE @ TO_BT709.T, 0.0)
    brightest = light.max(axis=-1, keepdims=True)
    return np.clip(light * _bend(brightest) / np.maximum(brightest, 1e-9), 0.0, 1.0) ** (1 / SCREEN)


@lru_cache(maxsize=None)
def table(kind: str) -> Path:
    """The conversion as a .cube file. Made when it is first needed and gone when we are done."""
    steps = np.linspace(0.0, 1.0, POINTS)
    blue, green, red = np.meshgrid(steps, steps, steps, indexing="ij")                    # red changes fastest: that is the format
    colours = to_normal(np.stack([red, green, blue], axis=-1).reshape(-1, 3), kind)
    folder = Path(tempfile.mkdtemp(prefix="videoedit-hdr-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    file = folder / f"{kind}.cube"
    file.write_text(f"LUT_3D_SIZE {POINTS}\n" + "".join("%.5f %.5f %.5f\n" % tuple(colour) for colour in colours), "ascii")
    return file


def in_a_filter(path: Path) -> str:
    """A path as FFmpeg's filters take it. They read it twice, and give : ' , ; [ ] and \\ a meaning of their own."""
    text = path.as_posix()
    for signs in ("\\':", "\\'[],;"):
        text = "".join("\\" + sign if sign in signs else sign for sign in text)
    return text
