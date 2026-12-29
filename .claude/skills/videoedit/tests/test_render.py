"""The finished video, frame for frame, on a recording that numbers its own frames.

Slow for a test (about a minute): it runs HyperFrames for real. Needs `ve.py setup` to have been run.
"""
import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import fixture
from engine import board, render, review, rough, sync
from engine.core import FORMATS, Problem, Video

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
            return [beat["id"] for beat in result["beats"] if beat["fresh"]]

        self.assertEqual(again(), [])                                                                        # nothing changed: nothing rendered
        cuts = self.video.read("cuts")
        clips = [dict(clip) for clip in cuts["clips"]]
        clips[-1]["out"] -= 9                                                                                # a trim at the very end
        with quiet():
            review.save_cut(self.video, {"base": cuts["version"], "clips": clips})
        self.assertEqual(again(), ["b3"])
        clips[0]["in"] += 6                                                                                  # and one at the start: every later beat moves, none of them changes
        with quiet():
            review.save_cut(self.video, {"base": cuts["version"] + 1, "clips": clips})
        self.assertEqual(again(), ["b1"])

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
