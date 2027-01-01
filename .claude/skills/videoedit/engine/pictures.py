"""Pictures for ads: what is in a file, and a copy of it that a page can show.

The original is only ever opened for reading. A camera notes which way up a photo goes instead of turning it, phones save
HEIC and wide colour, a cut-out comes with empty space around it, and a logo may be a drawing. All of that is dealt with
here, once, so everything after this works with upright pictures in ordinary screen colours.
"""
from __future__ import annotations

import html
import io
import math
import re
import shutil
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np

from .core import Problem, Video, digest, fingerprint, load_json, save_json
from .doctor import ask_browser

MADE = 2                                   # raise when pictures are read or prepared in another way: all of them are then made again
LARGEST = 200_000_000                      # pixels; anything far above that is broken rather than large
NEAR = 14                                  # colour levels an edge may stray from its middle one and still count as one plain colour
PLAIN = 0.92                               # share of each edge that has to be that colour
EDGE = 0.03                                # how wide an edge is, as a share of the shorter side
FAINT = 5                                  # colour levels from which something is product or shadow rather than the plain colour around it
CLEAN = 0.97                               # share of a product that is still there when it has to differ twice as much: less, and its outline melts into that colour
ROOM = 0.045                               # plain colour that stays around a product, as a share of its longer side; more than an edge
DRAWN = 2000                               # pixels a drawing (SVG) is turned into
CELLS = 24                                 # pictures on one sheet
MAP = 64                                   # squares along the longer side of a product's map
COVERED = 0.35                             # the largest share of a product that another one may stand in front of
SOFT = 1.8                                 # shown this much larger than it is, a picture starts to look soft


@dataclass(frozen=True)
class Facts:
    """What a page has to know about a picture."""
    width: int
    height: int
    clear: bool = False                    # cut out, with nothing around it
    ground: str = ""                       # the one colour all around it, as on a product photo
    light: float = 0.5                     # how light it is along its outline, from 0 to 1
    part: Sequence[int] = ()               # where the product stands in its file, when the file has more plain colour around it than it needs
    shape: Sequence[str] = ()              # a product as a small map, when its outline is clear enough to put it in front of something else

    @property
    def words(self) -> str:
        return "cut out" if self.clear else f"on plain {self.ground}" if self.ground else "photo"


def by_name(path: Path) -> List[Any]:
    """Sorts IMG_2 before IMG_10."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", path.as_posix())]


class Album:
    """The pictures of one ad. Each is looked at once, and what was found is kept in work/pictures.json."""

    def __init__(self, video: Video) -> None:
        self.video, self.kept, self.lock = video, video.work / "pictures.json", threading.Lock()
        saved = load_json(self.kept, {}) or {}
        self.known: Dict[str, Any] = saved.get("pictures", {}) if saved.get("made") == MADE else {}
        self.prints: Dict[Tuple[str, int, int], str] = {}

    def print(self, path: Path) -> str:
        """A picture's fingerprint, read once while the file stays the same."""
        stat = path.stat()
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        if key not in self.prints:
            self.prints[key] = fingerprint(path)
        return self.prints[key]

    def facts(self, path: Path) -> Facts:
        name = self.print(path)
        if "shape" not in self.known.get(name, {}):           # not looked at yet, or before there were maps
            found = _examine(self._readable(path), path.name)
            with self.lock:
                self.known[name] = asdict(found)
                save_json(self.kept, {"made": MADE, "pictures": self.known})
        return Facts(**self.known[name])

    def look_at(self, paths: Sequence[Path]) -> Dict[Path, Any]:
        """The facts of many pictures, several at a time. One that cannot be read comes back as the Problem it has."""
        def one(path: Path) -> Any:
            try:
                return self.facts(path)
            except Problem as problem:
                return problem
        with ThreadPoolExecutor(4) as pool:
            return dict(zip(paths, pool.map(one, paths)))

    def ready(self, path: Path, width: int, out: Path, free: bool = False) -> None:
        """Write a copy this many pixels wide. A product on one plain colour melts into exactly that colour at its very edge,
        so no seam shows where the page carries on with it, or with `free` it is cut out."""
        facts = self.facts(path)
        size = (width, max(1, round(facts.height * width / facts.width)))
        image, _ = _upright(self._readable(path), path.name, 0 if facts.part else min(size))
        image = _colours(image.crop(facts.part) if facts.part else image)
        image = image.resize(size, _pillow().Resampling.LANCZOS, reducing_gap=3.0) if image.size != size else image
        if facts.ground:
            image = _cut_out(image, facts.ground) if free else _melted(image, facts.ground)
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.suffix == ".png":
            image.save(out, compress_level=3)
        else:
            image.convert("RGB").save(out, quality=95, subsampling=0)

    def _readable(self, path: Path) -> Path:
        """The file itself. A drawing is turned into a picture first, by the browser."""
        if path.suffix.lower() != ".svg":
            return path
        drawn = self.video.work / "pictures" / f"{digest(MADE, self.print(path))}.png"
        if not drawn.is_file():
            drawn.parent.mkdir(parents=True, exist_ok=True)
            page = drawn.with_suffix(".html")
            page.write_text(f'<!doctype html><meta charset="utf-8"><title>drawing</title><style>body{{margin:0}}img{{display:block;width:{DRAWN}px;height:{DRAWN}px;object-fit:contain}}</style>'
                            f'<img src="{html.escape(path.resolve().as_uri())}" alt="">', encoding="utf-8")
            try:
                ask_browser(self.video.project, {"task": "shot", "url": page.as_uri(), "out": str(drawn), "width": DRAWN, "height": DRAWN, "clear": True,
                                                 "steps": [{"until": "document.images[0].naturalWidth > 0", "timeout": 5000}]})
            except Problem:
                raise _unreadable(path.name) from None
            finally:
                page.unlink()
        return drawn


# ---------------------------------------------------------------- reading

def _pillow() -> Any:
    try:
        import pillow_heif
        from PIL import Image
    except ImportError:
        raise Problem("Pictures can't be read yet, because Pillow is not installed.", "Run: ve.py setup") from None
    pillow_heif.register_heif_opener()
    Image.MAX_IMAGE_PIXELS = LARGEST
    return Image


def _unreadable(name: str) -> Problem:
    return Problem(f"{name} can't be read as a picture.", "Save it again as a JPEG or PNG. It may be damaged, or not be what its name says.")


def _upright(path: Path, name: str, least: int = 0) -> Tuple[Any, Tuple[int, int]]:
    """The picture the way a person sees it, without the empty space around a cut-out, and its full size.
    With `least`, a large JPEG is read at a smaller size that is still at least that many pixels on its shorter side."""
    Image = _pillow()
    from PIL import ImageOps
    try:
        with path.open("rb") as file:
            image = Image.open(file)
            full = image.size
            if least and image.format in ("JPEG", "MPO"):
                image.draft("RGB", (least, least))
            lying = image.getexif().get(0x0112, 1) in (5, 6, 7, 8)
            image = ImageOps.exif_transpose(image)
            image.load()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise _unreadable(name) from None
    full = full[::-1] if lying else full
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        profile = image.info.get("icc_profile")
        image = image.convert("RGBA")
        alpha = image.getchannel("A")
        box = alpha.point(lambda value: 255 if value > 8 else 0).getbbox()
        if not box:
            raise Problem(f"{name} is empty: every part of it is see-through.", "Use another picture.")
        if alpha.getextrema()[0] >= 250:                      # it could be see-through, but nothing in it is
            image = image.convert("RGB")
        elif box != (0, 0, *image.size):
            image = image.crop(box)
        image.info["icc_profile"] = profile
        full = image.size
    return image, full


def _colours(image: Any) -> Any:
    """From the wide colours of a phone, or the ones of a printer, to those every screen shows."""
    from PIL import ImageCms
    Image, profile = _pillow(), image.info.get("icc_profile")
    if image.mode.startswith(("I", "F")):                     # 16 bits of grey
        image = Image.fromarray((np.asarray(image, np.float32) / 257).clip(0, 255).astype(np.uint8))
    clear = image.getchannel("A") if image.mode == "RGBA" else None
    plain = image.convert("RGB") if image.mode in ("RGBA", "P", "1", "LA", "PA") else image
    if profile and plain.mode in ("RGB", "L", "CMYK"):
        try:
            source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
            if "srgb" not in ImageCms.getProfileDescription(source).lower():
                plain = ImageCms.profileToProfile(plain, source, ImageCms.createProfile("sRGB"), renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC, outputMode="RGB",
                                                  flags=ImageCms.Flags.BLACKPOINTCOMPENSATION)
        except (ImageCms.PyCMSError, OSError, ValueError):    # a damaged profile: the plain values are the best guess there is
            pass
    plain = plain.convert("RGB")
    if clear is not None:
        plain.putalpha(clear)
    return plain


def _examine(path: Path, name: str) -> Facts:
    image, (width, height) = _upright(path, name, 480)
    image.thumbnail((480, 480), _pillow().Resampling.LANCZOS)
    image = _colours(image)
    pixels = np.asarray(image, np.int16)
    if image.mode == "RGBA":
        return Facts(width, height, clear=True, light=_outline(image), shape=_map(pixels, pixels[..., 3] > 128))
    ground = _plain_edge(pixels)
    part = _product(pixels, ground, width, height) if ground else ()
    left, top, right, bottom = (round(edge * pixels.shape[1] / width) for edge in part or (0, 0, width, height))
    shape = _map(pixels[top:bottom, left:right], _apart(pixels, ground)[top:bottom, left:right]) if ground else []
    if part:
        width, height = part[2] - part[0], part[3] - part[1]
    return Facts(width, height, ground=ground, light=round(float(_light(pixels).mean()), 3), part=part, shape=shape)


def _light(pixels: np.ndarray) -> np.ndarray:
    """Relative luminance, the measure contrast is reckoned in."""
    share = pixels[..., :3].astype(np.float32) / 255
    linear = np.where(share <= 0.03928, share / 12.92, ((share + 0.055) / 1.055) ** 2.4)
    return linear @ np.array([0.2126, 0.7152, 0.0722], np.float32)


def _outline(image: Any) -> float:
    """How light a cut-out is along its edge, where it has to stand out from what is behind it."""
    from PIL import ImageFilter
    pixels = np.asarray(image)
    solid = image.getchannel("A").point(lambda value: 255 if value > 128 else 0)
    inner = solid.filter(ImageFilter.MinFilter(13))
    rim = (np.asarray(solid) > 0) & (np.asarray(inner) == 0)
    return round(float(_light(pixels)[rim].mean()), 3) if rim.any() else 0.5


def _plain_edge(pixels: np.ndarray) -> str:
    """The colour all around a product photo, or nothing when the edges show something."""
    band = max(2, round(EDGE * min(pixels.shape[:2])))
    sides = [side.reshape(-1, 3) for side in (pixels[:band], pixels[-band:], pixels[:, :band], pixels[:, -band:])]
    middle = np.median(np.concatenate(sides), axis=0)
    if min(float((np.abs(side - middle).max(axis=1) <= NEAR).mean()) for side in sides) < PLAIN:
        return ""
    return "#{:02x}{:02x}{:02x}".format(*(int(round(value)) for value in middle))


def _rgb(colour: str) -> np.ndarray:
    return np.array([int(colour[at:at + 2], 16) for at in (1, 3, 5)], np.float32)


def _product(pixels: np.ndarray, ground: str, width: int, height: int) -> Tuple[int, ...]:
    """Where the product stands on its plain colour, with a little of it around, in pixels of the full picture. A shop's photos often leave
    so much around a product that it comes out small. Nothing when there is no such room, or when the colour isn't plain all the way."""
    seen = np.abs(pixels - _rgb(ground)).max(axis=2) > FAINT
    rows, columns = np.flatnonzero(seen.sum(axis=1) > 1), np.flatnonzero(seen.sum(axis=0) > 1)          # one pixel alone is dust
    if not len(rows) or not len(columns):
        return ()
    scale, room = width / pixels.shape[1], ROOM * max(np.ptp(rows), np.ptp(columns)) + 1
    left, top, right, bottom = (max(0, int((columns[0] - room) * scale)), max(0, int((rows[0] - room) * scale)),
                                min(width, int((columns[-1] + 1 + room) * scale)), min(height, int((rows[-1] + 1 + room) * scale)))
    return (left, top, right, bottom) if (right - left) * (bottom - top) < 0.94 * width * height else ()


def _around(pixels: np.ndarray, ground: str, near: int = FAINT) -> np.ndarray:
    """Where the plain colour around a product is: everything like it that is joined to the picture's edge. What is like it inside the product stays product."""
    like = np.abs(pixels[..., :3] - _rgb(ground)).max(axis=2) <= near
    found = np.zeros_like(like)
    found[0], found[-1], found[:, 0], found[:, -1] = like[0], like[-1], like[:, 0], like[:, -1]
    grown = True
    while grown:
        before = found.sum()
        for field, seen in ((like, found), (like.T, found.T)):                      # along the rows, then along the columns: a stretch that is reached anywhere is reached all over
            starts = field.copy()
            starts[:, 1:] &= ~field[:, :-1]
            stretch = np.cumsum(starts).reshape(field.shape)
            reached = np.zeros(int(stretch[-1, -1]) + 1, bool)
            reached[stretch[seen]] = True
            seen |= field & reached[stretch]
        grown = found.sum() > before
    return found


def _apart(pixels: np.ndarray, ground: str) -> np.ndarray:
    """Which pixels are the product, when it stands clearly apart from the plain colour around it. None are when it doesn't: there is no line to
    cut along in a soft shadow, nor when the product runs out of the picture."""
    solid, sure = (~_around(pixels, ground, near) for near in (FAINT, 2 * FAINT))
    rim = np.concatenate([solid[0], solid[-1], solid[:, 0], solid[:, -1]])
    return solid if sure.sum() >= CLEAN * solid.sum() and rim.mean() < 0.02 else np.zeros_like(solid)


def _map(pixels: np.ndarray, solid: np.ndarray) -> List[str]:
    """A small map of a product. Each square is a space where there is nothing, or 0 to 9 for how much there is to see: a print or a label
    stands out from folds and shadows. Nothing for something too thin to have a shape."""
    from PIL import ImageFilter
    Image, change = _pillow(), np.zeros(solid.shape, np.float32)
    change[:, 1:] = np.abs(np.diff(pixels[..., :3], axis=1)).max(axis=2)
    change[1:] = np.maximum(change[1:], np.abs(np.diff(pixels[..., :3], axis=0)).max(axis=2))
    change[np.asarray(Image.fromarray(solid.astype(np.uint8) * 255).filter(ImageFilter.MinFilter(9))) == 0] = 0          # its outline is not something to see on it
    size = tuple(max(1, round(side * MAP / max(solid.shape))) for side in solid.shape[::-1])
    there, busy = (np.asarray(Image.fromarray(layer.astype(np.float32)).resize(size, Image.Resampling.BOX)) for layer in (solid, change))
    level = np.minimum(9, busy * 10 / max(6.0, float(busy.max()))).astype(int)
    return ["".join(str(much) if share > 0.5 else " " for share, much in zip(*row)) for row in zip(there, level)] if (there > 0.5).any() else []


def together(shown: Sequence[Facts], width: float, height: float) -> List[Tuple[float, float, float, float]]:
    """Where two products go in a room when the second stands in front of the first: equally large, as large as they can be, and in the middle.
    Nothing there is to see on the first is covered. Returns the boxes of their pictures, inside the room."""
    maps, scales, corners = [], [], []
    for facts in shown:
        squares = np.array([list(row) for row in facts.shape])
        rows, columns = np.flatnonzero((squares != " ").any(axis=1)), np.flatnonzero((squares != " ").any(axis=0))
        size = (np.ptp(rows) + 1, np.ptp(columns) + 1)
        scale = 48 / math.sqrt(size[0] * size[1])                                   # both cover the same number of squares now
        across, down = (first[0] + (np.arange(round(full * scale)) / scale).astype(int).clip(0, full - 1) for first, full in ((columns, size[1]), (rows, size[0])))
        maps.append(np.pad(squares[np.ix_(down, across)], 2, constant_values=" "))   # with a little air around
        scales.append(scale)
        corners.append((columns[0] * scale, rows[0] * scale))
    back, front = (one != " " for one in maps)
    seen = np.lib.stride_tricks.sliding_window_view(np.pad(np.isin(maps[0], list("3456789")), 2), (5, 5)).any(axis=(2, 3))
    (high, wide), (high2, wide2) = back.shape, front.shape
    best = (0.0, 0.0, 0, 0)
    for right in range(wide // 3, wide - 1):
        for below in range(-high // 2, high // 2 + 1):
            top, bottom, end = max(0, below), min(high, below + high2), min(wide, right + wide2)
            over = front[top - below: bottom - below, : end - right]
            hidden = (back[top:bottom, right:end] & over).sum() / back.sum()
            if hidden > COVERED or (seen[top:bottom, right:end] & over).any():
                continue
            size = min(width / (max(wide, right + wide2) - 4), height / (max(high, below + high2) - min(0, below) - 4))
            lift = abs(high - below - high2) / high
            best = max(best, (size * (1 - hidden / 4 - lift / 8), size, right, below))
    _, size, right, below = best
    spots = [(0, max(0, -below)), (right, max(0, below))]
    left, above = (width - size * (max(wide, right + wide2) - 4)) / 2, (height - size * (max(high, below + high2) - min(0, below) - 4)) / 2
    return [(left + size * (x - corner[0]), above + size * (y - corner[1]), size * scale * len(facts.shape[0]), size * scale * len(facts.shape))
            for (x, y), corner, scale, facts in zip(spots, corners, scales, shown)]


def _cut_out(image: Any, ground: str) -> Any:
    """The product alone. Its outline is evened out, because a JPEG frays it, and drawn in a little. A light product also fades into the colour around it
    over a few pixels. In front of something else those would show as a rim, so they take the colour just inside. A light trim on a darker product stays."""
    from PIL import ImageFilter
    pixels = np.asarray(image.convert("RGB"), np.int16)
    reach, solid = max(1.2, 0.004 * min(image.size)), ~_around(pixels, ground)
    soft, softer = (np.asarray(_pillow().fromarray(solid.astype(np.uint8) * 255).filter(ImageFilter.GaussianBlur(by)), np.float32) / 255 for by in (reach, 2 * reach))
    carried = _outwards(pixels, softer > 0.95, math.ceil(5 * reach))
    here, inside = (np.abs(colours - _rgb(ground)).max(axis=2) for colours in (pixels, carried))
    pixels = np.where(((here < inside) & (inside <= 8 * FAINT))[..., None], carried, pixels)
    alpha = np.clip((soft - 0.6) * 2.5 * reach + 0.5, 0, 1) * 255                     # about one pixel from nothing to all
    return _pillow().fromarray(np.dstack([pixels, alpha]).round().astype(np.uint8), "RGBA")


def _outwards(pixels: np.ndarray, known: np.ndarray, steps: int) -> np.ndarray:
    """The colours of the known pixels carried into the ones around them, a pixel at a time."""
    def around(values: np.ndarray) -> np.ndarray:
        wide = np.pad(values, [(1, 1), (1, 1)] + [(0, 0)] * (values.ndim - 2))
        rows = wide[:-2] + wide[1:-1] + wide[2:]
        return rows[:, :-2] + rows[:, 1:-1] + rows[:, 2:]
    known = known.astype(np.float32)
    colours = pixels * known[..., None]
    for _ in range(steps):
        count = around(known)
        fresh = (known == 0) & (count > 0)
        colours[fresh] = around(colours)[fresh] / count[fresh][:, None]
        known[fresh] = 1
    return np.where(known[..., None] > 0, colours, pixels)


def _melted(image: Any, ground: str) -> Any:
    """The outermost pixels turn into the colour around the product, over a few percent of the picture."""
    colour = _rgb(ground)
    pixels = np.asarray(image.convert("RGB"), np.float32)
    high, wide = pixels.shape[:2]
    reach = max(2.0, EDGE * min(high, wide))
    along = lambda size: np.clip(np.minimum(np.arange(size), size - 1 - np.arange(size)) / reach, 0, 1)
    keep = np.minimum(along(high)[:, None], along(wide)[None, :])[..., None].astype(np.float32)
    return _pillow().fromarray((pixels * keep + colour * (1 - keep)).round().astype(np.uint8))


# ---------------------------------------------------------------- a sheet to look at

def sheets(album: Album, paths: Sequence[Path]) -> List[Path]:
    """All of an ad's pictures with their names, up to two dozen on each sheet."""
    work, made = album.video.work, []
    for old in work.glob("pictures-*.jpg"):
        old.unlink()
    folder = Path(tempfile.mkdtemp(prefix="sheet-", dir=work))
    try:
        for number in range(math.ceil(len(paths) / CELLS)):
            some = paths[number * CELLS: (number + 1) * CELLS]
            with ThreadPoolExecutor(4) as pool:
                list(pool.map(lambda item: album.ready(item[1], min(520, album.facts(item[1]).width), folder / f"{number}-{item[0]}.png"), enumerate(some)))
            columns = min(6, max(3, math.ceil(math.sqrt(len(some) * 1.4))))
            cells = "".join(f'<figure><div><img src="{number}-{index}.png" alt=""></div><figcaption><b>{html.escape(path.name)}</b><br>{album.facts(path).width}×{album.facts(path).height}, {album.facts(path).words}</figcaption></figure>'
                            for index, path in enumerate(some))
            page = folder / f"{number}.html"
            page.write_text(f'<!doctype html><meta charset="utf-8"><title>Pictures</title><style>body{{margin:16px;background:#171715;color:#b9b6aa;font:600 16px/1.35 system-ui,sans-serif;display:grid;gap:16px;grid-template-columns:repeat({columns},1fr)}}'
                            "figure{margin:0;min-width:0}div{height:330px;background:repeating-conic-gradient(#8d8b84 0 25%,#7d7b75 0 50%) 0 0/28px 28px}img{width:100%;height:100%;object-fit:contain;display:block}"
                            "figcaption{padding:6px 0;overflow-wrap:anywhere}b{color:#fff}</style>" + cells, encoding="utf-8")
            made.append(work / f"pictures-{number + 1}.jpg")
            ask_browser(album.video.project, {"task": "shot", "url": page.as_uri(), "out": str(made[-1]), "width": 1600, "height": 200, "fullPage": True})
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return made
