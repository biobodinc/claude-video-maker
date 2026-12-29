"""Reading footage: what a file contains, a light copy for the player, and its sound.

The original is only ever opened for reading. Time is always "seconds from the start of the
file", and picture frame n is the one showing at n / fps, however the camera timed its frames.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import numpy as np

from . import hdr
from .core import AUDIO_RATE, IMAGE_TYPES, Problem, ffmpeg, run, tool

LISTEN_RATE = 16000
PLAYER_RATE = 24000
PEAK_STEP = 0.01
USUAL_RATES = [Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30),
               Fraction(50), Fraction(60000, 1001), Fraction(60)]


@dataclass
class Media:
    duration: float
    width: int
    height: int
    fps: Fraction
    variable: bool
    hdr: str                               # "hlg" or "pq" when it is, else ""
    video: str
    audio: str

    def summary(self) -> str:
        rate = f"{float(self.fps):.3f}".rstrip("0").rstrip(".")
        notes = [f"{self.width}×{self.height}", f"{rate} fps" + (" (uneven)" if self.variable else "")]
        return ", ".join(notes + (["HDR"] if self.hdr else []) + ([] if self.audio else ["no sound"]))


def _fraction(text: Optional[str]) -> Fraction:
    try:
        return Fraction(text or "0")
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


def probe(path: Path) -> Media:
    """Read a file's streams, with width and height as the viewer sees them (phone rotation applied)."""
    raw = json.loads(run([tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", path], what=f"Reading {path.name}"))
    streams = raw.get("streams", [])
    picture = next((s for s in streams if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), {})
    sound = next((s for s in streams if s["codec_type"] == "audio"), {})
    if not picture and not sound:
        raise Problem(f"{path.name} has no picture or sound in it.")
    width, height = int(picture.get("width", 0)), int(picture.get("height", 0))
    turn = next((int(d["rotation"]) for d in picture.get("side_data_list", []) if "rotation" in d), 0)
    if abs(turn) % 180 == 90:
        width, height = height, width
    average, nominal = _fraction(picture.get("avg_frame_rate")), _fraction(picture.get("r_frame_rate"))
    average = average or nominal
    variable = bool(average and nominal) and abs(float(average / nominal) - 1) > 0.005
    lengths = [raw.get("format", {}).get("duration"), picture.get("duration"), sound.get("duration")]
    duration = next((float(value) for value in lengths if value not in (None, "N/A")), 0.0)
    return Media(duration, width, height, average, variable, hdr.KINDS.get(picture.get("color_transfer"), ""),
                 picture.get("codec_name", ""), sound.get("codec_name", ""))


def edit_rate(rate: Fraction) -> Fraction:
    """The edit's frame rate: the camera's own, halved above 30 because motion graphics double in cost."""
    if not rate:
        return Fraction(30)
    nearest = min(USUAL_RATES, key=lambda usual: abs(float(usual) - float(rate)))
    if abs(float(nearest) / float(rate) - 1) > 0.02:
        return Fraction(30)
    return nearest / 2 if nearest > 31 else nearest


def tagged_colour(path: Path, media: Media) -> str:
    """Which YUV matrix a file was saved with. HDR is BT.2020. Untagged HD is BT.709 and untagged SD is BT.601, as every player assumes."""
    said = run([tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_space", "-of", "csv=p=0", path]).decode().strip().strip(",")
    known = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601", "bt2020nc": "bt2020", "bt2020c": "bt2020"}
    return known.get(said) or ("bt2020" if media.hdr else "bt709" if min(media.width, media.height) >= 720 else "bt601")


# What footage is turned into: the conversion, then the format it is handed on in. A JPEG is read as BT.601 in the full range, whatever it
# was made from. The others say what they are on their frames: FFmpeg 9 ignores part of that as an output option, and a PNG that still
# says HDR after the conversion is shown wrong, or refused.
SRGB = "setparams=color_primaries=bt709:color_trc=iec61966-2-1"
SHOWN_AS = {
    "video": (":out_color_matrix=bt709:out_range=tv", ["format=yuv420p", "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"]),
    "jpeg": (":out_color_matrix=bt601:out_range=pc", ["format=yuvj420p"]),
    "rgb": ("", ["format=rgb24", SRGB]),
}


def normal_range(media: Media) -> List[str]:
    """HDR footage looks grey and flat until it is brought to the normal range. Nothing for any other footage."""
    return ["format=gbrp16le", f"lut3d=file={hdr.in_a_filter(hdr.table(media.hdr))}:interp=tetrahedral", SRGB] if media.hdr else []


def resized(path: Path, media: Media, size: str, into: str = "video", method: str = "bicubic") -> List[str]:
    """Footage at another size, in the colours that were filmed. Cameras use several kinds of YUV; taking one for another shifts every colour.

    Size and colour change in one step with exact rounding, so no more is lost than has to be. `size` is what FFmpeg's scale takes.
    """
    convert, form = SHOWN_AS[into]
    exact, said = f"flags={method}+accurate_rnd+full_chroma_int", tagged_colour(path, media)
    if media.hdr:
        return [f"scale={size}:{exact}:in_color_matrix={said}", *normal_range(media), f"scale=iw:ih:{exact}{convert}", *form, "setsar=1"]
    return [f"scale={size}:{exact}:in_color_matrix={said}{convert}", *form, "setsar=1"]


def within(width: int, height: int) -> str:
    """The largest size of the same shape that fits, for `resized`."""
    return f"w={width}:h={height}:force_original_aspect_ratio=decrease:force_divisible_by=2"


def moving(path: Path, media: Media) -> bool:
    """Footage, as opposed to a still picture. An animated GIF counts as footage."""
    return path.suffix.lower() not in IMAGE_TYPES or (path.suffix.lower() == ".gif" and media.duration > 0.2)


def steady(fps: Fraction) -> str:
    """Even frame timing measured from zero, so frame n is always the picture at n / fps."""
    return f"fps=fps={fps}:start_time=0:round=near"


def make_proxy(source: Path, out: Path, media: Media, fps: Fraction, box: int = 960) -> int:
    """A small copy that seeks instantly. Returns its frame count."""
    chain = [steady(fps), *resized(source, media, within(box, box))]
    key_every, unfinished = max(1, round(float(fps) / 2)), out.with_name(f"{out.stem}.part{out.suffix}")
    ffmpeg("-y", "-i", source, "-map", "0:v:0", "-an", "-sn", "-dn", "-vf", ",".join(chain), "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "24", "-g", key_every, "-keyint_min", key_every, "-sc_threshold", "0", "-bf", "0", "-movflags", "+faststart",
           "-map_metadata", "-1", unfinished, what="Making the preview copy")
    os.replace(unfinished, out)                                               # so half a copy is never taken for a whole one
    return count_frames(out)


def count_frames(path: Path) -> int:
    found = run([tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets",
                 "-of", "csv=p=0", path])
    return int(found.decode().strip().rstrip(",") or 0)


def sound_command(source: Path, rate: int, channels: int, kind: str) -> List[str]:
    """Decode sound onto the same clock as the picture: late starts and dropouts become silence."""
    return [tool("ffmpeg"), "-hide_banner", "-v", "error", "-nostdin", "-i", str(source), "-map", "0:a:0", "-vn",
            "-af", "aresample=async=1000:first_pts=0", "-ac", str(channels), "-ar", str(rate), "-f", kind, "-"]


def read_sound(source: Path, rate: int = LISTEN_RATE, channels: int = 1) -> np.ndarray:
    pcm = np.frombuffer(run(sound_command(source, rate, channels, "f32le"), what="Reading the sound"), np.float32)
    return pcm.reshape(-1, channels) if channels > 1 else pcm


def stream_sound(source: Path, rate: int = AUDIO_RATE, channels: int = 2, block: float = 20.0) -> Iterator[np.ndarray]:
    """Decode in blocks, so an hour of footage never sits in memory at once."""
    size = int(block * rate) * channels * 4
    with subprocess.Popen(sound_command(source, rate, channels, "f32le"), stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        while True:
            data = process.stdout.read(size)
            if not data:
                break
            yield np.frombuffer(data, np.float32).reshape(-1, channels)
        error = process.stderr.read().decode("utf-8", "replace").strip()
    if process.returncode:
        raise Problem("Reading the sound failed.", error[-400:])


def loudness_level(path: Path) -> Optional[float]:
    """How loud a file is, as streaming sites measure it (LUFS). None for silence."""
    done = subprocess.run([tool("ffmpeg"), "-hide_banner", "-nostdin", "-i", str(path), "-af", "ebur128", "-f", "null", "-"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    found = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", done.stderr.decode("utf-8", "replace"))
    return float(found[-1]) if found and float(found[-1]) > -60 else None


def wav_header(samples: int, rate: int, channels: int) -> bytes:
    data = samples * channels * 2
    return b"".join([b"RIFF", (36 + data).to_bytes(4, "little"), b"WAVEfmt ", (16).to_bytes(4, "little"), (1).to_bytes(2, "little"),
                     channels.to_bytes(2, "little"), rate.to_bytes(4, "little"), (rate * channels * 2).to_bytes(4, "little"),
                     (channels * 2).to_bytes(2, "little"), (16).to_bytes(2, "little"), b"data", data.to_bytes(4, "little")])


def save_wav(path: Path, sound: np.ndarray, rate: int) -> None:
    """16-bit WAV with a plain 44-byte header, which the player reads by byte position."""
    channels = 1 if sound.ndim == 1 else sound.shape[1]
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(sound, -1.0, 1.0) * 32767).astype("<i2")
    with path.open("wb") as out:
        out.write(wav_header(len(sound), rate, channels))
        out.write(pcm.tobytes())


def peaks(sound: np.ndarray, rate: int) -> np.ndarray:
    """Loudest sample in every 10 ms as one byte, for drawing the waveform."""
    hop = int(rate * PEAK_STEP)
    count = len(sound) // hop
    top = np.abs(sound[: count * hop]).reshape(count, hop).max(axis=1) if count else np.zeros(0, np.float32)
    return np.clip(np.round(top * 255), 0, 255).astype(np.uint8)


def still(source: Path, seconds: float, out: Path, box: Tuple[int, int], media: Media) -> Path:
    """One frame of footage as a JPEG, or a picture as a PNG. `box` is the most width and height it may have."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if not moving(source, media):
        ffmpeg("-y", "-i", source, "-vf", ",".join([*normal_range(media), f"scale={within(*box)}"]), "-frames:v", "1", out, what="Reading a picture")
        return out
    return _grab(source, seconds, resized(source, media, within(*box), "jpeg"), out)


def surroundings(source: Path, seconds: float, out: Path, media: Media) -> Path:
    """A blurred, darker copy of one frame, to go around an upright recording in a wide picture. The page enlarges it."""
    out.parent.mkdir(parents=True, exist_ok=True)
    wide = resized(source, media, "w=480:h=270:force_original_aspect_ratio=increase", "rgb")
    return _grab(source, seconds, [*wide, "crop=480:270", "gblur=sigma=45", "colorchannelmixer=rr=0.5:gg=0.5:bb=0.5"], out)


def _grab(source: Path, seconds: float, chain: List[str], out: Path) -> Path:
    ffmpeg("-y", "-ss", f"{max(0.0, seconds):.6f}", "-i", source, "-vf", ",".join(chain), "-frames:v", "1", "-q:v", "3", out, what="Grabbing a frame")
    if not out.is_file():
        raise Problem(f"No frame at {seconds:.2f} s in {source.name}.")
    return out


def as_saved(media: Media) -> Dict[str, Any]:
    return {"duration": round(media.duration, 3), "width": media.width, "height": media.height, "fps": str(media.fps),
            "uneven_frames": media.variable, "hdr": media.hdr, "video": media.video, "audio": media.audio}


def from_saved(data: Dict[str, Any]) -> Media:
    return Media(data["duration"], data["width"], data["height"], Fraction(data["fps"]), data["uneven_frames"], data["hdr"] or "", data["video"], data["audio"])
