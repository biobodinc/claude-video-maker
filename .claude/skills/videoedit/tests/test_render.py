"""The finished video, frame for frame, on a recording that numbers its own frames.

Slow for a test (about two minutes): it runs HyperFrames for real. Needs `ve.py setup` to have been run.
"""
import contextlib
import io
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

import fixture
from engine import board, doctor, hdr, media, reference, render, review, rough, scenes, sound, style, subtitles, sync
from engine.core import FORMATS, Problem, Project, Video

TOOLS = fixture.SKILL.parents[2] / ".tools"
CLIPS = [(10, 52), (80, 131), (131, 170), (200, 263)]           # the second join only looks like a cut: nothing is missing there
PLAIN = {"kind": "talk", "zoom": 1.0, "push": "none", "captions": False}


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


def approve_everything(video):
    for stage in ("cut", "board"):
        review.approve(video, stage)


def build(root, fps="30", clips=CLIPS, late=0.0):
    root = Path(root)
    os.symlink(TOOLS, root / ".tools", target_is_directory=True)
    video = fixture.make_project(root, clips, Fraction(fps), 10.0, late)
    words = rough.timeline_of(video).words(video.read("transcript")["words"])
    board.save_plan(video, {"face": [0.5, 0.4, 0.3], "beats": [{"at": words[at]["id"], "visual": dict(PLAIN)} for at in (0, 4, 9)]})
    return video


class Colours(unittest.TestCase):
    """Cameras save colour in several ways, and not all of them say which. Whatever we make from footage has to show what was filmed."""
    FILMED = np.array([(204, 89, 60), (45, 92, 97), (214, 186, 158), (240, 240, 240), (90, 160, 60)], np.uint8)
    HD, SD, FPS = (1920, 1080), (640, 480), Fraction(30)
    KINDS = {"HD": (HD, "bt709", "tv", True), "HD without a label": (HD, "bt709", "tv", False), "HD, full range": (HD, "bt709", "pc", True),
             "SD": (SD, "bt601", "tv", True), "SD without a label": (SD, "bt601", "tv", False), "HDR from an iPhone": (HD, "hlg"), "HDR10": (HD, "pq")}

    def film(self, path, size, matrix, spread="tv", label=True):
        """Half a second of five stripes."""
        width, height = size
        stripes = np.repeat(np.arange(len(self.FILMED)), width // len(self.FILMED))
        if matrix in ("hlg", "pq"):
            planes = [np.tile(plane[stripes][::step], (height // step, 1)) for plane, step in zip(self.in_hdr(matrix).T, (1, 2, 2))]
            picture, form = b"".join(plane.astype("<u2").tobytes() for plane in planes), "yuv420p10le"
            look, tags = [], (9, {"hlg": 18, "pq": 16}[matrix], 9)
        else:
            picture, form = np.tile(self.FILMED[stripes], (height, 1, 1)).tobytes(), "rgb24"
            look, tags = ["-vf", f"scale=out_color_matrix={matrix}:out_range={spread},format=yuv420p"], ({"bt709": 1, "bt601": 6}[matrix] if label else 2,) * 3    # 2 is "not said"
        labels = "h264_metadata=colour_primaries={}:transfer_characteristics={}:matrix_coefficients={}".format(*tags) + f":video_full_range_flag={int(spread == 'pc')}"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", form, "-s", f"{width}x{height}", "-r", "30", "-i", "-", *look,
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "8", "-bsf:v", labels, str(path)], input=picture * 15, check=True)

    def in_hdr(self, kind):
        """The stripes as an HDR camera saves them, with white at 203 nits: 10-bit Y, Cb and Cr."""
        to_bt2020 = np.linalg.inv(np.array([[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]]))
        luma, nits = np.array([0.2627, 0.6780, 0.0593]), 203 * (self.FILMED / 255.0) ** 2.4 @ to_bt2020.T
        if kind == "hlg":
            scene = nits / 1000 * ((nits / 1000) @ luma)[:, None] ** (1 / 1.2 - 1)
            signal = np.where(scene <= 1 / 12, np.sqrt(3 * scene), 0.17883277 * np.log(np.maximum(12 * scene - 0.28466892, 1e-9)) + 0.55991073)
        else:
            power = (nits / 10000) ** 0.1593017578125
            signal = ((0.8359375 + 18.8515625 * power) / (1 + 18.6875 * power)) ** 78.84375
        grey = signal @ luma
        return np.stack([64 + 876 * grey, 512 + 896 * (signal[:, 2] - grey) / 1.8814, 512 + 896 * (signal[:, 0] - grey) / 1.4746], axis=1).round()

    def off(self, picture):
        """How far each stripe is from what was filmed, of 255."""
        middles = (np.arange(len(self.FILMED)) + 0.5) * picture.shape[1] / len(self.FILMED)
        return np.array([np.abs(picture[:, int(x) - 1: int(x) + 2].reshape(-1, 3).mean(0) - want).max() for x, want in zip(middles, self.FILMED.astype(float))])

    def shown(self, path):
        """A frame as any player shows it: a JPEG is always BT.601 in the full range, and our own video has to say that it is BT.709."""
        coding = "in_color_matrix=bt601:in_range=pc"
        if path.suffix == ".mp4":
            says = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_range,color_space,color_transfer,color_primaries", "-of", "csv=p=0", str(path)], check=True, stdout=subprocess.PIPE).stdout.decode().strip()
            self.assertEqual(says, "tv,bt709,bt709,bt709", path.name)
            coding = "in_color_matrix=bt709:in_range=tv"
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-vf", f"scale=320:180:flags=area+accurate_rnd+full_chroma_int:{coding},format=rgb24", "-f", "rawvideo", "-"], check=True, stdout=subprocess.PIPE).stdout
        return np.frombuffer(raw, np.uint8).reshape(180, 320, 3).astype(float)

    def test_they_stay_as_filmed(self):
        with tempfile.TemporaryDirectory(prefix="videoedit-") as folder:
            clip, still, preview, roll = (Path(folder) / name for name in ("clip.mp4", "still.jpg", "preview.mp4", "roll.mp4"))
            for kind, how in self.KINDS.items():
                self.film(clip, *how)
                about = media.probe(clip)
                media.still(clip, 0.2, still, (1920, 1920), about)
                media.make_proxy(clip, preview, about, self.FPS)
                render.conform_roll(clip, about, 0.0, 10, self.FPS, how[0], roll)
                pictures = {"a still": self.shown(still), "the preview": self.shown(preview), "the render": self.shown(roll), "a reference": next(reference._frames(clip, about, 10.0))[0].astype(float)}
                allowed = [6, 6, 9, 20, 6] if about.hdr else [6] * 5                                         # HDR keeps room for highlights, so bright stripes come out a little darker
                for where, picture in pictures.items():
                    with self.subTest(footage=kind, where=where):
                        self.assertTrue((self.off(picture) <= allowed).all(), self.off(picture).round(1))

    def test_a_picture_made_from_hdr_no_longer_says_hdr(self):
        with tempfile.TemporaryDirectory(prefix="videoedit-") as folder:
            clip, picture, made = (Path(folder) / name for name in ("clip.mp4", "picture.png", "made.png"))
            self.film(clip, *self.KINDS["HDR from an iPhone"])
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(clip), "-frames:v", "1", "-pix_fmt", "rgb48be", str(picture)], check=True)
            about = media.probe(picture)
            self.assertEqual(about.hdr, "hlg")
            for how, make in {"on the board": lambda: media.still(picture, 0, made, (1920, 1920), about), "in the render": lambda: render.conform_image(picture, about, self.HD, made),
                              "around the speaker": lambda: media.surroundings(clip, 0.2, made, media.probe(clip))}.items():
                make()
                self.assertEqual(media.probe(made).hdr, "", how)

    def test_a_path_survives_ffmpegs_quoting(self):
        with tempfile.TemporaryDirectory(prefix="videoedit-") as folder:
            odd = Path(folder) / "it's [my], own; 100% \\ folder"
            odd.mkdir()
            shutil.copy(hdr.table("hlg"), odd / "a:b.cube")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=32x32:d=0.1", "-vf", f"format=gbrp,lut3d=file={hdr.in_a_filter(odd / 'a:b.cube')}", "-f", "null", "-"], check=True)


class Framing(unittest.TestCase):
    """The whole head stays in the picture, whichever way the phone was held."""
    def heads(self, width, height, face, name, visual):
        """Top and bottom of the head at every step of the framing, with the height of the frame as 1."""
        take, look = scenes.Footage("take.mp4", width, height, (0.5, 0.36), face), scenes.LOOKS[name]
        beat = scenes.Beat("b1", 120, Fraction(30), [{"id": "w1", "text": "Hello", "start": 0.4, "end": 0.8}], [2.0])
        for span in scenes.build(beat, visual, style.DEFAULT, name, take, take).takes:
            (_, y, _, _), (_, top, _, high), (_, origin) = span["box"], span["picture"], span["origin"]
            for zoom in span["zoom"]:
                yield [(y + origin + (top + high * (0.36 + side * face / 2) - origin) * zoom) / look.height for side in (-1, 1)]

    def test_the_whole_head_is_in_the_picture(self):
        for held, size, face in (("upright", (1080, 1920), 0.28), ("upright, 4K", (2160, 3840), 0.28), ("square", (1080, 1080), 0.45), ("sideways", (1920, 1080), 0.45)):
            for visual in ({"kind": "talk"}, {"kind": "split", "needs": "a camera", "at": "w1"}, {"kind": "title", "text": "Hello"}):
                for top, bottom in self.heads(*size, face, "long", visual):
                    with self.subTest(phone=held, visual=visual["kind"]):
                        self.assertTrue(-0.01 <= top < bottom <= 1.01, (round(top, 2), round(bottom, 2)))

    def test_footage_is_prepared_no_larger_than_it_is_shown(self):
        take = scenes.Footage("take.mp4", 2160, 3840)
        self.assertLess(render._shown_size(take, scenes.LOOKS["long"], scenes.home(take, scenes.LOOKS["long"]))[0], 1100)


class Leaving(unittest.TestCase):
    """Type on strips leaves with its beat, but not with the video."""
    def leaves_at(self, visual, **place):
        take = scenes.Footage("take.mp4", 1920, 1080)
        beat = scenes.Beat("b1", 120, Fraction(30), [{"id": "w1", "text": "Hello", "start": 0.4, "end": 0.8}], [], **place)
        found = re.search(r'unwipe\("[^"]+", ([\d.]+)', scenes.build(beat, visual, style.DEFAULT, "long", take, take).html)
        return float(found[1]) if found else None

    def test_it_is_gone_by_the_last_frame_and_stays_when_the_video_ends(self):
        for visual in ({"kind": "title", "text": "Hello", "at": "w1"}, {"kind": "lower", "name": "Sam", "at": "w1"}):
            with self.subTest(visual=visual["kind"]):
                self.assertAlmostEqual(self.leaves_at(visual) + style.DEFAULT["motion"]["leave"], 119 / 30, places=2)
                self.assertIsNone(self.leaves_at(visual, last=True))


class SmallLetters(unittest.TestCase):
    """A look without capitals: letters that hang below the line stay whole."""
    def test_nothing_is_cut_off(self):
        folder = tempfile.mkdtemp(prefix="videoedit-")
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        video = build(folder)
        at = [word["id"] for word in rough.timeline_of(video).words(video.read("transcript")["words"])]
        beats = [{"kind": "title", "over": "accent", "text": "Every *happy joy* by Peggy"}, {"kind": "title", "text": "Every happy *joy* by Peggy", "enter": "cut"},
                 {"kind": "compare", "left": {"name": "Every guy", "text": "2 days", "value": 1}, "right": {"name": "Peggy", "text": "20 days", "value": 10}},
                 {"kind": "list", "title": "By Peggy", "items": [{"text": "Every joy"}, {"text": "Jog by"}]}, {"kind": "lower", "name": "Peggy Quigley", "role": "Playing by day"},
                 {"kind": "stat", "number": 12, "suffix": " days", "label": "Happily by Peggy"}, {"kind": "words"}]
        with quiet():
            board.save_plan(video, {"face": [0.5, 0.4, 0.3], "style": {"fonts": {"headline": {"caps": False}}}, "beats": [{"at": at[2 * place], "visual": visual} for place, visual in enumerate(beats)]})
        self.assertEqual(fixture.cut_off(video), [])
        names = [beat["id"] for beat in video.read("storyboard")["beats"]]
        for (name, shape), picture in fixture.stills(video).items():
            with self.subTest(beat=name, shape=shape):
                if name in names[1:3]:                                                   # a highlight goes round its words, and a bar round its figure
                    self.assertEqual(fixture.holds(picture), (True, True))
                if name == names[0]:                                                     # light words on a dark highlight never touch the field around it
                    light, field = picture.min(axis=2) > 200, picture[:, :, 0] - picture[:, :, 2] > 90
                    self.assertTrue(light.any() and field.any())
                    self.assertFalse(any((light[:-by] & field[by:]).any() or (light[by:] & field[:-by]).any() for by in (1, 2, 3)))

    def page(self, text, caps):
        take, headline = scenes.Footage("take.mp4", 1920, 1080), style.DEFAULT["fonts"]["headline"]
        look = {**style.DEFAULT, "fonts": {**style.DEFAULT["fonts"], "headline": {**headline, "caps": caps}}}
        return scenes.build(scenes.Beat("b1", 120, Fraction(30), [], []), {"kind": "title", "over": "accent", "text": text}, look, "long", take, take).html

    def test_a_look_in_capitals_gets_nothing_extra(self):
        """So the clips a video already has stay valid."""
        for extra in (scenes.SMALL_LETTERS, "--tail:"):
            self.assertNotIn(extra, self.page("Every *joy*", True))
            self.assertIn(extra, self.page("Every *joy*", False))

    def test_only_what_hangs_makes_a_highlight_deeper(self):
        for text, deeper in (("Every *joy*", True), ("À la *façon*", True), ("*Łąka* w lecie", True), ("Моя *дорога*", True), ("*Über* uns", False), ("Every *method*", False)):
            with self.subTest(text):
                self.assertEqual("--tail:" in self.page(text, False), deeper)


class Level(unittest.TestCase):
    """The voice comes out as loud as asked, even where its peaks have to be held back."""
    def level(self, sharpness):
        """Loudness after one pass; then the gain on top of the plain difference, the loudness reached, and the highest peak."""
        rate, dice = 48000, np.random.default_rng(3)
        voice = dice.normal(0, 0.03, (8 * rate, 2)) * (0.6 + 0.4 * np.sin(np.arange(8 * rate) / rate * 9))[:, None]
        for start in range(0, len(voice) - 480, rate // 9):
            voice[start:start + 480] *= sharpness                                                            # a hard consonant every 110 ms
        with tempfile.TemporaryDirectory() as folder:
            plain, out = Path(folder) / "plain.wav", Path(folder) / "out.wav"
            sound._write_wav(plain, iter([voice.astype(np.float32)]))
            was = media.loudness_level(plain)
            sound._write_wav(out, sound._levelled(plain, 10 ** ((-14 - was) / 20)))
            once = media.loudness_level(out)
            gain, now = sound._to_level(plain, out, was, -14.0)
            self.assertAlmostEqual(media.loudness_level(out), now, places=1)
            return once, gain - (-14 - was), now, np.abs(np.fromfile(out, "<i2", offset=44).astype(int)).max() / 32768

    def test_what_the_peaks_cost_is_made_up_for(self):
        once, extra, now, peak = self.level(3.2)
        self.assertLess(once, -14.4)
        self.assertGreater(extra, 0)
        self.assertAlmostEqual(now, -14, delta=0.3)
        self.assertLessEqual(peak, sound.PEAK + 0.01)

    def test_a_harsh_voice_is_not_squashed_to_get_there(self):
        once, extra, now, peak = self.level(6)
        self.assertAlmostEqual(extra, sound.MOST_PUSH, places=5)
        self.assertTrue(once < now < -14.3, (once, now))
        self.assertLessEqual(peak, sound.PEAK + 0.01)


class Subtitles(unittest.TestCase):
    """The .srt file: whole sentences on one or two lines."""
    def read(self, text, word=0.25):
        """Texts of the subtitles for this speech. `/` is a pause of a second."""
        words, at = [], 0.5
        for one in text.split():
            if one == "/":
                at += 1.0
                continue
            words.append({"text": one, "start": round(at, 3), "end": round(at + word, 3)})
            at += word + 0.05
        found = [block.split("\n", 2)[1:] for block in subtitles.srt(words, at + 2).strip().split("\n\n")]
        times = [[sum(float(part) * unit for part, unit in zip(moment.replace(",", ".").split(":"), (3600, 60, 1))) for moment in line.split(" --> ")] for line, _ in found]
        shown = [lines for _, lines in found]
        self.assertEqual(" ".join(shown).split(), [one["text"] for one in words])                             # every word, in order
        self.assertTrue(all(len(line) <= 42 for lines in shown for line in lines.split("\n")) and all(lines.count("\n") < 2 for lines in shown), shown)
        self.assertTrue(all(begin < end for begin, end in times) and all(a[1] <= b[0] + 1e-6 for a, b in zip(times, times[1:])), times)
        return shown

    def test_a_sentence_at_a_time(self):
        self.assertEqual(self.read("First, cut the dead air. Second, keep the last good take of every line."),
                         ["First, cut the dead air.", "Second, keep the last good take\nof every line."])

    def test_lines_break_between_phrases(self):
        self.assertEqual(self.read("Your hands will want to move it, and you have to say no."), ["Your hands will want to move it,\nand you have to say no."])
        self.assertEqual(self.read("Keep a damp cloth under your new cutting board."), ["Keep a damp cloth\nunder your new cutting board."])

    def test_a_pause_keeps_what_comes_after_it(self):
        self.assertEqual(self.read("Do it in that order, / and it takes 20 minutes."), ["Do it in that order,", "and it takes 20 minutes."])

    def test_nothing_flashes_by(self):
        self.assertEqual(self.read("Put the phone down. Seriously. Put the phone down again."), ["Put the phone down. Seriously.", "Put the phone down again."])

    def test_a_long_sentence_is_parted(self):
        shown = self.read("I keep a sticky note on my stove with a number on it, because the dial only tells you how fast the energy goes in and never how hot the pan really is.")
        self.assertEqual(shown, ["I keep a sticky note\non my stove with a number on it,", "because the dial only tells you\nhow fast the energy goes in", "and never how hot the pan really is."])
        self.read("word " * 80, 0.1)

    def test_a_moment_just_before_the_full_minute(self):
        self.assertEqual(subtitles._stamp(59.9996), "00:01:00,000")


class SideBySide(unittest.TestCase):
    """Rendering several clips at once, with HyperFrames standing by."""
    def render(self, *broken):
        """What was printed, the problem raised, the clips kept and how long each was given, when the clips named in `broken` fail."""
        given, out, clips = {}, io.StringIO(), [render.Clip(f"b{number}", "short", frames, "<html>", (), "key") for number, frames in ((1, 20), (2, 400), (3, 60))]

        def hyperframes(command, what, timeout, **_):
            folder = Path(command[command.index("-o") + 1]).parent
            given[folder.name] = timeout
            if folder.name.split("-")[0] in broken:
                raise Problem(f"{what} failed.", "its own last words")
            (folder / "clip.mp4").write_bytes(b"a clip")

        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(out), \
                mock.patch.object(render, "run", hyperframes), mock.patch.object(render, "_exactly"), mock.patch.object(render.style, "put_assets", lambda project, folder, look: folder.mkdir(parents=True)):
            video = SimpleNamespace(work=Path(folder) / "work", cache=Path(folder) / "cache", project=Project(Path(folder)), fps=Fraction(30))
            video.work.mkdir()
            with mock.patch.object(render, "hyperframes_command", lambda project: ([], {})):
                try:
                    problem = render.render_clips(video, SimpleNamespace(board={"style": {}}), clips, render.Progress(video, len(clips)))
                except Problem as raised:
                    problem = raised
            return out.getvalue(), problem, sorted(path.name for path in video.cache.iterdir()), given

    def test_every_clip_is_kept_and_a_long_one_gets_longer(self):
        _, problem, kept, given = self.render()
        self.assertIsNone(problem)
        self.assertEqual(kept, ["b1-short-key.mp4", "b2-short-key.mp4", "b3-short-key.mp4"])
        self.assertEqual(given["b1-short"], 1800)
        self.assertGreater(given["b2-short"], given["b3-short"])

    def test_a_clip_that_fails_leaves_the_others_be(self):
        _, problem, kept, _ = self.render("b2")                                    # the longest, so the first to start
        self.assertEqual(kept, ["b1-short-key.mp4", "b3-short-key.mp4"])
        self.assertIn("rendering b2", str(problem))
        self.assertIn("its own last words", problem.fix)

    def test_every_failure_is_told(self):
        said, problem, kept, _ = self.render("b1", "b3")
        self.assertEqual(kept, ["b2-short-key.mp4"])
        self.assertEqual(said.count("its own last words"), 2)
        self.assertTrue(str(problem).startswith("2 of 3 clips"), problem)


@unittest.skipUnless((TOOLS / "node_modules" / "hyperframes").is_dir(), "HyperFrames is not installed")
class Browser(unittest.TestCase):
    def passed_on(self, **variables):
        with mock.patch.dict(os.environ, variables):
            for name in [name for name in os.environ if name.startswith(("CHROMIUM_", "SWIFTSHADER_", "HYPERFRAMES_CHROME")) and name not in variables]:
                del os.environ[name]
            return doctor.hyperframes_command(Project(TOOLS.parent))[1].get("HYPERFRAMES_CHROME_ENV_PASSTHROUGH")

    def test_the_computers_way_of_drawing_3d_reaches_hyperframes(self):
        self.assertEqual(self.passed_on(CHROMIUM_WEBGL_RENDERER="quick", SWIFTSHADER_THREADS="0", SOME_TOKEN="x"), "CHROMIUM_WEBGL_RENDERER,SWIFTSHADER_THREADS")
        self.assertIsNone(self.passed_on())


@unittest.skipUnless((TOOLS / "node_modules" / "hyperframes").is_dir(), "HyperFrames is not installed")
class Finished(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp(prefix="videoedit-")
        cls.video = build(cls.folder)
        with quiet():
            approve_everything(cls.video)
            cls.first = render.render(cls.video)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    def path(self, name):
        return self.video.out / self.video.read("render")["files"][name]["file"]

    def check_every_frame(self):
        timeline = rough.timeline_of(self.video)
        wanted = [timeline.to_source(frame) for frame in range(timeline.frames)]
        for name in ("long", "short"):
            shown = fixture.read_numbers(self.path(name), FORMATS[name]["width"], FORMATS[name]["height"])
            self.assertEqual(shown, wanted, name)

    def test_1_every_frame_is_the_one_the_cut_asked_for(self):
        self.check_every_frame()
        self.assertEqual([report["wrong"] for report in self.first["sync"].values()], [0, 0])
        self.assertTrue(all(beat["fresh"] for beat in self.first["beats"]))

    def test_2_nothing_is_rendered_without_approval(self):
        cuts = self.video.read("cuts")
        self.video.write("cuts", {**cuts, "approved": None})
        with self.assertRaises(Problem):
            render.render(self.video)
        self.video.write("cuts", cuts)

    def test_3_a_slip_is_caught(self):
        easel, clips = render.plan(self.video)
        clips = [clip for clip in clips if clip.format == "long"]
        good, bad = self.path("long"), Path(self.folder) / "slipped.mp4"

        def report(*command):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(good), *command, str(bad)], check=True)
            return sync.check(self.video, easel, clips, bad, {})

        frames = rough.timeline_of(self.video).frames
        copy = ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k"]
        self.assertEqual(report(*copy)["wrong"], 0)
        late = report("-af", "adelay=45:all=1,apad", "-t", f"{frames / 30:.4f}", *copy)                      # the sound 45 ms late
        self.assertEqual(late["wrong"], len(late["seams"]))
        self.assertTrue(all(abs(seam["sound_ms"] - 45) < 2 for seam in late["seams"]), late["seams"])
        redo = ["-c:v", "libx264", "-crf", "12", "-c:a", "copy", "-r", "30", "-frames:v", str(frames)]
        early = report("-vf", "select='not(eq(n,0))',setpts=N/(30*TB),tpad=stop_mode=clone:stop=1", *redo)    # the whole picture one frame early
        self.assertEqual({seam["picture"] for seam in early["seams"] if seam["kind"] == "cut"}, {1}, early["seams"])
        cut = 42                                                                                             # one frame of the old shot left standing after the cut
        held = report("-filter_complex", f"[0:v]split[a][b];[a]trim=end_frame={cut},tpad=stop_mode=clone:stop=1[x];[b]trim=start_frame={cut + 1},setpts=PTS-STARTPTS[y];[x][y]concat=n=2:v=1,setpts=N/(30*TB)[v]", "-map", "[v]", "-map", "0:a", *redo)
        self.assertEqual([seam["frame"] for seam in held["seams"] if not seam["ok"]], [cut], held["seams"])

    def test_4_a_change_renders_only_what_it_touches(self):
        def again():
            with quiet():
                approve_everything(self.video)
                result = render.render(self.video)
            self.assertEqual([report["wrong"] for report in result["sync"].values()], [0, 0])
            self.check_every_frame()
            return result

        def rendered():
            result = again()
            self.assertEqual(result["rendered"], sum(beat["fresh"] for beat in result["beats"]))
            self.assertIsNone(result["approved"])                                                            # a new video: they haven't seen it
            return [beat["id"] for beat in result["beats"] if beat["fresh"]]

        review.approve(self.video, "edit", 1)
        same = again()                                                                                       # nothing changed: nothing rendered, and it is still the video they approved
        self.assertEqual((same["rendered"], same["version"], same["approved"]["version"]), (0, 1, 1))
        self.assertEqual(same["beats"], self.first["beats"])
        cuts = self.video.read("cuts")
        clips = [dict(clip) for clip in cuts["clips"]]
        clips[-1]["out"] -= 9                                                                                # a trim at the very end
        with quiet():
            review.save_cut(self.video, {"base": cuts["version"], "clips": clips})
        self.assertEqual(rendered(), ["b3"])
        self.assertEqual(self.video.read("render")["version"], 2)
        clips[0]["in"] += 6                                                                                  # and one at the start: every later beat moves, none of them changes
        with quiet():
            review.save_cut(self.video, {"base": cuts["version"] + 1, "clips": clips})
        self.assertEqual(rendered(), ["b1"])

    def test_5_what_git_does_not_carry_is_made_again(self):
        def forget():
            for folder in (self.video.work, self.video.cache, self.video.out):
                shutil.rmtree(folder)
            return Video.open(self.video.project, self.video.slug)

        with quiet():
            video = forget()
            self.assertTrue(video.work.is_dir() and video.cache.is_dir() and video.out.is_dir())
            self.assertEqual(len(board.find_face(video)), 3)                                                 # a first storyboard right after a clone
            result = render.render(forget())                                                                 # a render right after one
        self.assertEqual([report["wrong"] for report in result["sync"].values()], [0, 0])
        self.check_every_frame()


if __name__ == "__main__":
    unittest.main()
