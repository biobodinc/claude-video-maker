"""Ads from pictures and words: what is taken from the folders, how long everything lasts, who decides, and that the finished files show and play exactly that.

Quick, apart from the last class, which runs HyperFrames for real (under a minute). Needs `ve.py setup` to have been run.
"""
import contextlib
import copy
import io
import os
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import fixture
from engine import ads, board, pack, pagecheck, render, review, server, sound, sync
from engine.core import FORMATS, Problem, Project, Video
from engine.pictures import Album, together

TOOLS = Path(__file__).resolve().parents[4] / ".tools"
PLAN = {"beats": [
    {"visual": {"kind": "photo", "file": "street.jpg", "text": "Made to *last*."}},
    {"visual": {"kind": "product", "file": "tee-navy.png", "text": "Heavy cotton, 240 g."}},
    {"visual": {"kind": "price", "price": "29 €", "was": "39 €", "file": "tee-rust.png"}},
    {"visual": {"kind": "end", "text": "Order at", "address": "northfold.example"}}]}


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


def shown(path):
    """A picture, with its file closed again."""
    with Image.open(path) as image:
        image.load()
        return image


def samples(path):
    with wave.open(str(path)) as file:
        return np.frombuffer(file.readframes(file.getnframes()), "<i2").reshape(-1, file.getnchannels()).astype(np.float32).mean(axis=1) / 32768


class Shop(unittest.TestCase):
    """A shop of its own for every class, put back as it was before every test."""
    length = 6.0

    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="videoedit-"))
        os.symlink(TOOLS, cls.root / ".tools", target_is_directory=True)
        fixture.make_shop(cls.root / "raw" / "shop")
        cls.project = Project(cls.root)
        cls.video = ads.start(cls.project, ["shop"], length=cls.length)
        ads.save_plan(cls.video, PLAN)
        cls.fresh = {path: path.read_bytes() for path in cls.video.dir.glob("*.json")}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def setUp(self):
        for path in self.video.dir.glob("*.json"):
            path.unlink()
        for path, data in self.fresh.items():
            path.write_bytes(data)

    def plan(self, *visuals, **more):
        with quiet():
            return ads.save_plan(self.video, {"beats": [{"visual": visual} for visual in visuals], **more})

    def change(self, *beats, **more):
        with quiet():
            return ads.save_plan(self.video, {**({"beats": list(beats)} if beats else {}), **more}, change=True)

    def names(self):
        return [beat["id"] for beat in self.video.read("storyboard")["beats"]]

    def refused(self, action, *said):
        """It stops with a message that says all of this."""
        with self.assertRaises(Problem) as caught, quiet():
            action()
        whole = f"{caught.exception} {caught.exception.fix}"
        for part in said:
            self.assertIn(part, whole)
        return caught.exception


class Starting(Shop):
    def in_an_empty_project(self, *folders):
        root = Path(tempfile.mkdtemp(prefix="videoedit-", dir=self.root))
        for folder in folders:
            fixture.make_shop(root / "raw" / folder, music=False)
        return Project(root)

    def test_a_folder_of_pictures_is_enough(self):
        project = self.in_an_empty_project("Spring sale")
        before = {path: path.read_bytes() for path in (project.raw / "Spring sale").iterdir()}
        video = ads.start(project, [])
        self.assertEqual((video.slug, video.meta["title"], video.ad), ("spring-sale", "Spring sale", True))
        given = ads.material(video)
        self.assertEqual([path.name for path in given.pictures], ["street.jpg", "tee-navy.png", "tee-rust.png"])
        self.assertEqual((given.logo.name, given.music, given.words), ("Logo light.png", None, fixture.WORDS))
        self.assertEqual(project.new_albums(), [])                                                           # it has its ad now
        self.assertEqual({path: path.read_bytes() for path in (project.raw / "Spring sale").iterdir()}, before)

    def test_what_is_unclear_is_asked(self):
        self.refused(lambda: ads.start(self.in_an_empty_project(), []), "no new pictures")
        self.refused(lambda: ads.start(self.in_an_empty_project("one", "two"), []), "one", "two")
        self.refused(lambda: ads.start(self.project, ["shop"]), "there already")
        Video(self.project, "talk").write("video", {"title": "Talk", "source": {}})
        self.refused(lambda: ads.start(self.project, ["shop"], slug="talk"), "made from a recording")
        for length in (2, 500, "15s", True):
            self.refused(lambda: ads.start(self.project, [], slug="shop", length=length), "from 3 to 180")

    def test_a_file_it_cannot_use_is_named(self):
        project = self.in_an_empty_project("sale")
        self.assertNotIn("Not used", ads.describe(ads.start(project, [])))
        for name in ("Text for the ad.docx", "logo.pdf", "clip.mov", "IMG_2041.AAE", ".hidden"):
            (project.raw / "sale" / name).write_bytes(b"?")
        (project.raw / "talk.mp4").write_bytes(b"?")
        told = next(line for line in ads.describe(Video(project, "sale")).splitlines() if "Not used" in line)
        self.assertIn("clip.mov, logo.pdf, Text for the ad.docx.", told)                                     # and nothing about what a phone leaves behind
        self.assertIn("--text", told)
        self.refused(lambda: ads.start(project, ["sale/logo.pdf"], slug="other"), "can't use logo.pdf")
        self.assertFalse((project.videos / "other").exists())
        shutil.copy(project.raw / "sale" / "street.jpg", project.raw)
        self.assertEqual(ads.material(ads.start(project, [], slug="loose")).others, [])                      # beside loose pictures lie recordings for other videos

    def test_more_can_be_added_later(self):
        fixture.make_music(self.root / "raw" / "other.wav", 2.0)
        ads.start(self.project, ["other.wav"], slug="shop", text="Only these words.")
        given = ads.material(self.video)
        self.assertEqual((given.words, given.words_from), ("Only these words.", ""))                         # what they say now goes before a file
        self.assertEqual((given.music, len(given.songs)), (None, 2))                                         # two pieces: not ours to choose
        ads.start(self.project, [], slug="shop", music="other")
        self.assertEqual(ads.material(self.video).music.name, "other.wav")
        ads.start(self.project, [], slug="shop", music="none")
        self.assertIsNone(ads.material(self.video).music)
        self.assertEqual(len(self.video.meta["material"]), 2)

    def test_everything_else_knows_it_is_an_ad(self):
        self.assertEqual(review.gates(self.video), ("board",))
        self.assertIn("an ad from pictures and text", review.describe_progress(self.video))
        self.refused(lambda: self.video.need("transcript", ""), "ad")
        self.refused(lambda: review.wait(self.video, "cut", every=0.01, limit=0.02), "no rough cut")
        self.assertIsNone(board.follow(self.video))


class Planning(Shop):
    def test_every_mistake_is_named_at_once(self):
        before = {path: path.read_bytes() for path in self.video.dir.glob("*.json")}
        self.refused(lambda: self.plan({"kind": "talk"}, {"kind": "photo"}, {"kind": "title", "text": "Hi", "field": "blue-ish"}, {"kind": "photos", "files": ["street.jpg"]}, {"kind": "price"}, length=20),
                     "“talk” is not something an ad can show", "a photo needs a “file”", "“blue-ish” is not a colour", "two to six pictures", "a price needs “price”")
        self.refused(lambda: self.plan({"kind": "title", "text": "Hi"}, length="soon"), "from 3 to 180")
        self.refused(lambda: self.plan({"kind": "title", "text": "Hi"}, music={"file": "tune.wav", "start": -2}), "“music”")
        self.refused(lambda: self.change({"id": "b9", "visual": {"field": "accent"}}), "no beat b9")
        self.refused(lambda: self.change({"visual": {"kind": "title", "text": "New"}}), "after")
        self.assertEqual({path: path.read_bytes() for path in self.video.dir.glob("*.json")}, before)        # a plan with a mistake changes nothing

    def test_it_lasts_exactly_as_long_as_asked(self):
        for length in (6, 12.5, 15, 29.97, 60):
            plan = self.change(length=length)
            self.assertEqual(plan["frames"], round(length * 30))
            self.assertEqual(sum(beat["frames"] for beat in plan["beats"]), plan["frames"])
            self.assertEqual(self.video.meta["length"], length)
        plan = self.change({"id": "b2", "seconds": 3.0}, length=10)
        self.assertEqual((plan["frames"], plan["beats"][1]["frames"]), (300, 90))
        plan = self.change({"id": "b2", "seconds": None}, length=0)
        self.assertNotIn("seconds", plan["beats"][1])
        self.assertEqual([beat["frames"] for beat in plan["beats"]], [round(end * 30) - round(start * 30) for start, end in self.edges(plan)])      # now the words decide
        self.refused(lambda: self.change(length=3, beats=[{"id": "b1", "seconds": 2.5}]), "too short for this many beats")
        self.refused(lambda: self.plan({"kind": "title", "text": "One"}, length=9, beats=[{"visual": {"kind": "title", "text": "One"}, "seconds": 4}]), "4 s instead of 9 s")

    @staticmethod
    def edges(plan):
        at = 0.0
        for beat in plan["beats"]:
            yield at, at + ads.natural(beat["visual"])
            at += ads.natural(beat["visual"])

    def test_beats_keep_their_names(self):
        photo, product, price, end = (beat["visual"] for beat in PLAN["beats"])
        self.assertEqual(self.names(), ["b1", "b2", "b3", "b4"])
        self.plan(product, photo, price, end)
        self.assertEqual(self.names(), ["b2", "b1", "b3", "b4"])                                             # a whole new plan in another order: clips and notes stay with what they show
        self.plan(product, photo, {**price, "price": "25 €"}, {"kind": "title", "text": "Until Sunday"}, end)
        self.assertEqual(self.names(), ["b2", "b1", "b3", "b5", "b4"])
        with quiet():
            ads.save_plan(self.video, {}, change=True, drop=["b5"])
        self.change({"after": "b1", "visual": {"kind": "title", "text": "Printed in small runs"}})
        self.assertEqual(self.names(), ["b2", "b1", "b6", "b3", "b4"])                                       # b5 is never given to something else
        self.change({"id": "b6", "after": ""})
        self.assertEqual(self.names(), ["b6", "b2", "b1", "b3", "b4"])

    def test_a_change_touches_only_what_it_names(self):
        before = copy.deepcopy(self.video.read("storyboard")["beats"])
        after = self.change({"id": "b3", "visual": {"field": "support", "was": None}})["beats"]
        self.assertEqual([old for old, new in zip(before, after) if old["visual"] != new["visual"]], [before[2]])
        self.assertEqual(after[2]["visual"], {"kind": "price", "price": "29 €", "file": "raw/shop/tee-rust.png", "field": "support"})
        after = self.change({"id": "b3", "visual": {"kind": "title", "text": "Now 29 €"}})["beats"]
        self.assertEqual(after[2]["visual"], {"kind": "title", "text": "Now 29 €"})                          # with a kind it is a new visual

    def test_pictures_are_written_down_exactly(self):
        plan = self.plan({"kind": "photo", "file": "street"}, {"kind": "end"})
        self.assertEqual(plan["beats"][0]["visual"]["file"], "raw/shop/street.jpg")
        self.assertEqual(plan["beats"][1]["visual"]["logo"], "raw/shop/Logo light.png")
        self.refused(lambda: self.plan({"kind": "photo", "file": "tee"}), "tee-navy.png", "tee-rust.png")

    def test_only_their_words(self):
        foreign = lambda *lines: ads.not_theirs(fixture.WORDS, {"kind": "list", "items": list(lines)})
        self.assertEqual(foreign("MADE TO *LAST*", "€29", "29€ until sunday", "Heavy cotton", "Was €39"), [])
        self.assertEqual(foreign("$29", "Free shipping", "Printed in Portugal", "28 €"), ["$29", "Free shipping", "Printed in Portugal", "28 €"])
        easel = ads.Easel(self.video)
        self.assertEqual([line for place in easel.placed for line in easel.advice(easel.beat(place), easel.visual(place["id"]))], [])
        advice = lambda: (lambda easel: easel.advice(easel.beat(easel.placed[1]), easel.visual("b2")))(ads.Easel(self.video))
        self.change({"id": "b2", "visual": {"text": "Organic cotton"}})
        self.assertEqual(advice()[0], "Not from your text: “Organic cotton”. Check that it is true and wanted.")
        self.change({"id": "b2", "visual": {"text": "Is it organic?"}})
        self.assertEqual(advice()[0], "Not from your text: “Is it organic?” Check that it is true and wanted.")
        (self.video.dir / "own.html").write_text('<style>p { color: red }</style><p class="at">Heavy <b>cotton</b></p><p>Best of 2026</p><script>const hidden = "<p>Free</p>";</script>', "utf-8")
        self.change({"id": "b2", "visual": {"kind": "custom", "page": "own.html", "moves": "It turns.", "says": ["Handmade"]}})
        self.assertIn("“Best of 2026”", advice()[0])                                                         # a page of its own is read as well
        self.assertIn("“Handmade”", advice()[0])
        self.assertNotIn("Free", advice()[0])

    def test_too_much_for_the_time_is_said(self):
        self.change({"id": "b2", "seconds": ads.SHORTEST}, length=0)
        easel = ads.Easel(self.video)
        self.assertIn(f"A lot to read in {ads.SHORTEST:.1f} s", easel.advice(easel.beat(easel.placed[1]), easel.visual("b2"))[0])
        self.change({"id": "b2", "seconds": None}, length=3.5)
        self.assertTrue(any("It moves fast" in line for line in ads.Easel(self.video).remarks()))

    def test_music_is_theirs_to_choose(self):
        music, about = lambda: self.video.read("storyboard")["music"], lambda: [line for line in ads.Easel(self.video).remarks() if "music" in line]
        self.assertEqual(music(), {"file": "raw/shop/tune.wav", "start": 0.0})
        self.change(music={"file": "tune", "start": 1.5})
        self.assertEqual(music(), {"file": "raw/shop/tune.wav", "start": 1.5})
        self.change(music=False)
        self.assertEqual((music(), about()), (False, []))                                                    # silence on purpose: nothing to say about it
        self.video.write("storyboard", {**self.video.read("storyboard"), "music": None})                     # made before there was any
        self.assertIn("There is music now (tune.wav)", about()[0])


    def test_scenes_follow_the_beats_of_the_music(self):
        """Once its speed is known. At 120 beats a minute and 30 frames a second there is one every 15 frames."""
        tees, music = ["tee-navy.png", "tee-rust.png"], {"file": "tune.wav", "start": 0, "bpm": 120}
        shown = [{"kind": "title", "text": "Made to *last*."}, *({"kind": "photos", "files": tees, "how": how, "enter": "cut"} for how in ("pair", "cuts")),
                 {"kind": "photos", "files": tees, "how": "grid"}, {"kind": "price", "price": "29 €", "text": "Until *Sunday*", "enter": "cut"}]

        def pages(**more):
            with quiet():
                ads.save_plan(self.video, {"beats": [{"visual": visual, "seconds": 2} for visual in shown], "length": None, **more})
            easel = ads.Easel(self.video)
            return [easel.sketch(place, "long")[0].html for place in easel.placed], easel
        found, easel = pages(music=music)
        colour = 'stress("#title .em", 0.3)'                                                                 # it takes 0.4 s and is halfway on the beat
        for page, move in zip(found, (colour, 'hit("#pair1", 0.498, 0.5)', 'turns(".turn", [0.0, 0.998])', '"top", 0.498, 0.45)', colour)):
            self.assertTrue(move in page, move)
        self.assertEqual([line for line in easel.remarks() if "beats of the music" in line], [])
        names = self.names()
        self.change({"id": names[1], "seconds": 1.8})
        self.assertIn(f"{', '.join(names[2:])}: start between two beats of the music. One beat lasts 0.500000 s", " ".join(ads.Easel(self.video).remarks()))
        found, easel = pages(music=True)                                                                     # nobody said how fast it is
        self.assertFalse('hit("' in found[1] or colour in found[0])
        self.refused(lambda: self.change(music={**music, "bpm": 1200}), "bpm")

    def test_a_pair_is_two_products(self):
        self.refused(lambda: self.plan({"kind": "photos", "files": ["tee-navy.png", "tee-rust.png", "street.jpg"], "how": "pair"}), "a pair is two pictures")
        self.refused(lambda: self.plan({"kind": "photos", "files": ["tee-navy.png", "tee-rust.png"], "how": "stack"}), "“how” is cuts, grid or pair")
        self.plan({"kind": "photos", "files": ["tee-navy.png", "street.jpg"], "how": "pair"})
        easel = ads.Easel(self.video)
        scene, _ = easel.sketch(easel.placed[0], "long")
        self.assertIn('id="cell1"', scene.html)
        self.assertIn("street.jpg is a photo, not a product on a plain colour, so the two stand side by side.", scene.advice)


class Pictures(Shop):
    def test_what_is_in_them(self):
        shop, album = self.root / "raw" / "shop", Album(self.video)
        tell = lambda name: (lambda facts: (facts.width, facts.height, facts.words))(album.facts(shop / name))
        self.assertEqual(tell("street.jpg"), (1600, 1067, "photo"))
        self.assertEqual(tell("tee-rust.png"), (921, 811, "cut out"))                                        # without the empty space around it
        width, height, words = tell("tee-navy.png")                                                          # with only a little of it
        self.assertEqual(words, "on plain #ffffff")
        self.assertTrue(980 < width < 1030 and 870 < height < 920, (width, height))

    def test_a_product_does_not_come_out_small(self):
        """A shop's photo often has a lot of plain colour around the product. It is trimmed, while the product keeps every pixel and its shadow."""
        photo = Image.new("RGB", (1600, 1600), "white")
        photo.paste("#d5d8dc", (480, 330, 1120, 1190))
        photo = photo.filter(ImageFilter.GaussianBlur(14))                                                   # a soft shadow
        photo.paste("#f1f1f3", (500, 350, 1100, 1150))                                                       # nearly as white as what is around it
        path, album = self.root / "raw" / "white-on-white.jpg", Album(self.video)
        photo.save(path, quality=92)
        before, facts = path.read_bytes(), album.facts(path)
        left, top, right, bottom = facts.part
        self.assertTrue(left < 470 and top < 320 and right > 1130 and bottom > 1200, facts.part)
        self.assertGreater(860 / facts.height, 0.85)
        album.ready(path, 500, self.root / "ready.png")
        ready, wanted = (np.asarray(image, float) for image in (shown(self.root / "ready.png"), photo.crop(facts.part).resize(shown(self.root / "ready.png").size, Image.LANCZOS)))
        self.assertLess(np.abs(ready - wanted).max(), 12)
        self.assertEqual({tuple(ready[at]) for at in ((0, 0), (0, -1), (-1, 0), (-1, -1), (0, 250), (-1, 250))}, {(255.0, 255.0, 255.0)})
        self.assertEqual(path.read_bytes(), before)

    def test_a_product_can_be_cut_out_of_its_plain_colour(self):
        """All of it, with what is white on it, and without a rim of the white around it. Not when there is no clear line to cut along."""
        photo = Image.new("RGB", (900, 900), "white")
        photo.paste("#e9eaec", (200, 150, 700, 750))
        soft, photo = (photo.filter(ImageFilter.GaussianBlur(by)) for by in (40, 2.5))                       # a photo fades into the white over a few pixels
        photo.paste("white", (350, 300, 550, 450))                                                           # printed on it, in the colour of what is around it
        floor = photo.copy()
        floor.paste("#f4f4f4", (0, 600, 900, 900))                                                           # the table it stands on
        floor.paste("#e9eaec", (200, 600, 700, 750))
        album, facts = Album(self.video), {}
        for name, picture in (("clear.jpg", photo), ("soft.jpg", soft), ("floor.jpg", floor)):
            picture.save(self.root / "raw" / name, quality=90)
            facts[name] = album.facts(self.root / "raw" / name)
            self.assertTrue(facts[name].ground, name)
        self.assertEqual([bool(one.shape) for one in facts.values()], [True, False, False])
        album.ready(self.root / "raw" / "clear.jpg", 600, self.root / "free.png", free=True)
        free, scale = np.asarray(shown(self.root / "free.png"), int), 600 / facts["clear.jpg"].width
        left, top = facts["clear.jpg"].part[:2]
        at = lambda x, y: tuple(free[round((y - top) * scale), round((x - left) * scale)])
        self.assertEqual([at(x, y)[3] for x, y in ((190, 140), (450, 142), (190, 450), (210, 160), (450, 375), (690, 740))], [0, 0, 0, 255, 255, 255])
        self.assertLess(np.abs(free[free[..., 3] > 0][:, :3] - (233, 234, 236)).sum(axis=1).max(), 70)       # the print is as white as it was
        rim = (free[..., 3] > 128) & (np.asarray(Image.fromarray((free[..., 3] > 128).astype(np.uint8)).filter(ImageFilter.MinFilter(3))) == 0)
        self.assertLess(np.abs(free[rim][:, :3] - (233, 234, 236)).sum(axis=1).mean(), 9)                    # and the outline has none of the white
        trimmed = Image.new("RGB", (900, 900), "white")
        trimmed.paste("#eeeef0", (200, 150, 700, 750))                                                       # a nearly white trim around a dark product is no fading
        trimmed.paste("#23304e", (208, 158, 692, 742))
        trimmed.filter(ImageFilter.GaussianBlur(0.8)).save(self.root / "raw" / "trimmed.jpg", quality=92)
        facts = album.facts(self.root / "raw" / "trimmed.jpg")
        album.ready(self.root / "raw" / "trimmed.jpg", facts.width, self.root / "trimmed.png", free=True)
        free, was = np.asarray(shown(self.root / "trimmed.png"), int), np.asarray(shown(self.root / "raw" / "trimmed.jpg").crop(facts.part), int)
        self.assertLess(np.abs(free[..., :3] - was)[free[..., 3] > 0].max(), 30)                             # the dark cloth is 200 away from it
        self.assertEqual(free[450 - facts.part[1], 204 - facts.part[0], 3], 255)

    def test_two_products_overlap_without_hiding_what_is_on_them(self):
        """Larger than side by side, equally large, and inside their room, whatever its shape."""
        def tee(name, printed):
            photo = Image.new("RGB", (1000, 1000), "white")
            draw = ImageDraw.Draw(photo)
            draw.polygon([(330, 150), (670, 150), (900, 330), (800, 460), (710, 400), (710, 860), (290, 860), (290, 400), (200, 460), (100, 330)], fill="#d9dbe0")
            for row in range(printed[1], printed[3], 24):                                                    # lines of small type
                for column in range(printed[0], printed[2], 24):
                    draw.rectangle((column, row, column + 11, row + 11), fill="#c21f1f")
            photo.save(self.root / "raw" / name)
            return Album(self.video).facts(self.root / "raw" / name)
        print_ = (360, 380, 640, 520)
        shirts = [tee("one.png", print_), tee("two.png", print_)]
        full = tee("full.png", (300, 200, 700, 850))
        for room in ((1048, 762), (1080, 1008), (700, 1200)):
            with self.subTest(room=room):
                boxes = together(shirts, *room)
                body = []
                for (x, y, wide, high), facts in zip(boxes, shirts):
                    scale, (left, top, _, _) = wide / facts.width, facts.part
                    self.assertAlmostEqual(high / wide, facts.height / facts.width, delta=0.03)
                    body.append([x + (100 - left) * scale, y + (150 - top) * scale, x + (900 - left) * scale, y + (860 - top) * scale, scale])
                self.assertAlmostEqual(body[0][4], body[1][4], places=3)
                self.assertTrue(all(-9 < one[0] and -9 < one[1] and one[2] < room[0] + 9 and one[3] < room[1] + 9 for one in body), body)
                self.assertGreater(body[0][2] - body[0][0], 1.2 * room[0] / 2)                               # side by side each would have half the room
                scale, first, second = body[0][4], body[0], body[1]
                corners = [(first[0] + (x - 100) * scale, first[1] + (y - 150) * scale) for x in (print_[0], print_[2]) for y in (print_[1], print_[3])]
                front = Image.new("1", room)
                ImageDraw.Draw(front).polygon([(second[0] + (x - 100) * scale, second[1] + (y - 150) * scale) for x, y in
                                               [(330, 150), (670, 150), (900, 330), (800, 460), (710, 400), (710, 860), (290, 860), (290, 400), (200, 460), (100, 330)]], fill=1)
                (left, top), (right, bottom) = corners[0], corners[-1]
                self.assertFalse(np.asarray(front)[round(top):round(bottom), round(left):round(right)].any())
        one, two = together([full, full], 1048, 762)                                                         # there is something to see all over it: not a corner of that is covered
        scale = one[2] / full.width
        self.assertGreater(two[0] + (200 - full.part[0]) * scale, one[0] + (700 - full.part[0]) * scale)

    def test_what_is_not_empty_stays(self):
        """Nothing is trimmed when the product fills its photo, or when the colour around it changes on the way to it."""
        tight, fading = Image.new("RGB", (800, 800), "white"), Image.new("RGB", (800, 800), "#dddddd")
        tight.paste("#335577", (30, 30, 770, 770))
        for step in range(4, 340):
            fading.paste((221 - step // 12,) * 3, (step, step, 800 - step, 800 - step))
        album = Album(self.video)
        for name, picture in (("tight.png", tight), ("fading.png", fading)):
            with self.subTest(picture=name):
                picture.save(self.root / "raw" / name)
                facts = album.facts(self.root / "raw" / name)
                self.assertTrue(facts.ground)
                self.assertGreater(facts.width * facts.height, 0.8 * 800 * 800)

    def test_a_photo_taken_sideways_is_shown_upright(self):
        photo, exif = shown(self.root / "raw" / "shop" / "street.jpg"), Image.Exif()
        exif[274] = 6                                                                                        # what a phone writes when it is held upright
        side, album = self.root / "raw" / "side.jpg", Album(self.video)
        photo.save(side, exif=exif)
        before = side.read_bytes()
        self.assertEqual((album.facts(side).width, album.facts(side).height), (1067, 1600))
        album.ready(side, 400, self.root / "ready.jpg")
        self.assertLess(np.abs(np.asarray(shown(self.root / "ready.jpg"), float) - np.asarray(photo.rotate(-90, expand=True).resize((400, 600), Image.LANCZOS), float)).mean(), 4)
        self.assertEqual(side.read_bytes(), before)

    def test_other_kinds_of_file(self):
        photo = shown(self.root / "raw" / "shop" / "street.jpg")
        photo.convert("CMYK").save(self.root / "raw" / "print.jpg")
        (self.root / "raw" / "broken.jpg").write_bytes((self.root / "raw" / "shop" / "street.jpg").read_bytes()[:3000])
        album = Album(self.video)
        found = album.look_at([self.root / "raw" / name for name in ("print.jpg", "broken.jpg")])
        self.assertEqual([type(one).__name__ for one in found.values()], ["Facts", "Problem"])               # one bad file does not stop the others
        self.assertIn("broken.jpg", str(list(found.values())[1]))
        album.ready(self.root / "raw" / "print.jpg", 400, self.root / "print-ready.jpg")
        self.assertEqual(shown(self.root / "print-ready.jpg").mode, "RGB")


class Drawing(Shop):
    """Stills of every kind of scene, drawn by the browser."""
    length = 60.0
    EVERY = [
        {"kind": "photo", "file": "street.jpg", "text": "Made to *last*."}, {"kind": "photo", "file": "street.jpg", "text": "Made to last.", "note": "Heavy cotton, 240 g.", "at": "top", "move": "left"},
        {"kind": "photo", "file": "tee-navy.png"}, {"kind": "product", "file": "tee-navy.png", "text": "Heavy cotton, *240 g*.", "note": "Printed in small runs.", "tag": "29 €"},
        {"kind": "product", "file": "tee-rust.png", "text": "Heavy cotton", "side": "left", "field": "support"}, {"kind": "photos", "files": ["tee-navy.png", "tee-rust.png", "street.jpg"], "text": "Printed in small runs."},
        {"kind": "photos", "files": ["tee-navy.png", "tee-rust.png"]}, {"kind": "photos", "files": ["tee-navy.png", "tee-rust.png"], "how": "pair", "text": "Made to *last*."},
        {"kind": "title", "text": "Until *Sunday*.", "field": "accent"}, {"kind": "title", "text": "Heavy cotton. Printed in small runs. Made to last."},
        {"kind": "list", "text": "Made to last", "items": ["Heavy cotton, 240 g", "Printed in small runs", "Made to last"], "file": "tee-rust.png"}, {"kind": "list", "items": ["Heavy cotton", "Small runs"], "field": "#0b5d3b"},
        {"kind": "price", "price": "29 €", "was": "39 €", "text": "Until Sunday", "note": "Order at northfold.example"}, {"kind": "price", "price": "29 €", "file": "tee-navy.png"},
        {"kind": "end", "text": "Order at", "address": "northfold.example", "file": "tee-navy.png"}, {"kind": "end", "logo": False, "name": "Northfold", "address": "northfold.example/heavy-cotton-tees"},
        {"kind": "end", "logo": False, "name": "Northfold", "address": "northfold.example", "note": "Printed in small runs.", "file": "tee-rust.png"},
        {"kind": "custom", "page": "spin.html", "files": ["tee-rust.png"], "moves": "The tee turns once."}, {"kind": "photo", "needs": "Someone wearing the navy tee outside", "text": "Made to last."}]

    def test_every_scene_in_both_shapes(self):
        (self.video.dir / "spin.html").write_text('<div class="fill" id="spin"><img src="assets/1" alt="" style="position:absolute;inset:20%;width:60%;height:60%;object-fit:contain"></div>'
                                                  '<script>tl.fromTo("#spin", { rotation: -8 }, { rotation: 8, duration: BEAT.seconds, ease: "none" }, 0);</script>', "utf-8")
        self.plan(*self.EVERY)
        with quiet():
            drawn = board.draw(self.video)
        self.assertEqual([entry["missing"] for entry in drawn["beats"].values() if entry["missing"]], ["Someone wearing the navy tee outside"])
        self.assertIn("street.jpg is only 1600×1067, so it looks soft at 9:16", drawn["beats"][self.names()[0]]["advice"][0])
        for (name, entry), visual in zip(drawn["beats"].items(), self.EVERY):
            with self.subTest(beat=name, kind=visual["kind"]):
                seen = [line for line in entry["advice"] if line.startswith(tuple(look["label"] for look in FORMATS.values()))]
                self.assertEqual([line for line in seen if "/heavy-cotton-tees” comes out small" not in line], [])       # nothing cut off, overlapping or too small, but for the one long address
                self.assertEqual(len(seen), "/" in visual.get("address", ""))
                self.assertTrue(all(entry["moves"].values()))
                for shape, still in entry["stills"].items():
                    picture = np.asarray(shown(self.video.work / "board" / still).convert("L"), float)
                    self.assertAlmostEqual(picture.shape[1] / picture.shape[0], FORMATS[shape]["width"] / FORMATS[shape]["height"], places=2)
                    self.assertGreater(picture.std(), 8)
        with mock.patch.object(board, "ask_browser", side_effect=AssertionError("drawn again")), quiet():
            self.assertEqual(board.draw(self.video)["beats"], drawn["beats"])                                # nothing changed, so nothing is drawn
            checked = pagecheck.check(self.video)
        self.assertEqual(checked["pages"], 2 * len(self.EVERY))
        self.assertEqual([(found["beat"], found["format"], found["code"], found["what"]) for found in checked["findings"]], [])       # nor does anything sit under an app's buttons


    def test_a_price_stands_inside_its_box(self):
        """In any currency: a dollar sign and a comma reach over and under the figures."""
        prices = ["$25", "€29", "29,90 €", "2 for $40"]
        self.plan(*({"kind": "price", "price": price} for price in prices), *({"kind": "product", "file": "tee-navy.png", "text": "Heavy cotton", "tag": price} for price in prices))
        with quiet():
            drawn = board.draw(self.video)["beats"]
        for name, price in zip(drawn, prices * 2):
            for shape, still in drawn[name]["stills"].items():
                with self.subTest(beat=name, price=price, shape=shape):
                    picture = np.asarray(shown(self.video.work / "board" / still).convert("RGB"), int)
                    away = np.abs(picture - (255, 86, 49)).sum(axis=2)                                       # from the accent of the built-in look, which fills the box
                    rows, columns = np.flatnonzero((away < 60).any(axis=1)), np.flatnonzero((away < 60).any(axis=0))
                    inside = away[rows[0] + 2:rows[-1] - 1, columns[0] + 2:columns[-1] - 1]                   # without its edges, which are softened
                    figures = np.flatnonzero((inside > 200).any(axis=1))
                    over, under = figures[0] / len(inside), 1 - (figures[-1] + 1) / len(inside)
                    self.assertGreater(min(over, under), 0.01)
                    if "," not in price:                                                                     # that hangs below, and the figures still stand in the middle
                        self.assertLess(abs(over - under), 0.04 + 2 / len(inside))

    def test_a_highlight_holds_its_words(self):
        """The colour behind a stressed word goes all the way round it, also where a dollar sign or a comma reaches past the other letters."""
        self.plan({"kind": "title", "text": "Only *$25,* today"}, {"kind": "photo", "file": "tee-navy.png", "text": "Only *$25,* today", "field": "ground"},
                  {"kind": "list", "text": "Only *$25,* today", "items": ["Heavy cotton"]}, {"kind": "end", "text": "Only *$25,* today", "address": "northfold.example"})
        for where, picture in fixture.stills(self.video).items():
            with self.subTest(where):
                self.assertEqual(fixture.holds(picture), (True, True))

    def test_small_letters_are_whole(self):
        """In a look without capitals, nothing is cut off the letters that hang below the line, and a highlight goes round them too."""
        said = "Every *happy joy* by Peggy"
        self.plan({"kind": "title", "text": said}, {"kind": "photo", "file": "tee-navy.png", "text": said, "field": "ground"}, {"kind": "end", "text": said, "address": "northfold.example"},
                  {"kind": "list", "text": said, "items": ["Every happy joy by Peggy", "Jog by"]}, {"kind": "price", "price": "29 €", "text": said, "field": "accent"},
                  {"kind": "product", "file": "tee-navy.png", "text": "Every happy joy by Peggy"}, style={"fonts": {"headline": {"caps": False}}})
        self.assertEqual(fixture.cut_off(self.video), [])
        for (name, shape), picture in fixture.stills(self.video).items():
            if name in self.names()[:4]:
                with self.subTest(beat=name, shape=shape):
                    self.assertEqual(fixture.holds(picture), (True, True))

    def test_products_stand_above_the_apps_own_text(self):
        """Tall: TikTok, Reels and Shorts write over the lowest part of the screen. A product stands above that, alone or next to others."""
        both = ["tee-navy.png", "tee-rust.png"]
        self.plan({"kind": "photos", "files": both, "text": "Made to last"}, {"kind": "photos", "files": [*both, both[0]], "text": "Made to last"}, {"kind": "photos", "files": both},
                  {"kind": "product", "file": both[0], "text": "Heavy cotton"}, {"kind": "price", "price": "29 €", "file": both[1]}, {"kind": "photo", "file": both[0]},
                  {"kind": "photos", "files": both, "how": "pair", "text": "Made to last"}, {"kind": "end", "logo": False, "name": "Northfold", "address": "northfold.example", "file": both[1]})
        for (name, shape), picture in fixture.stills(self.video).items():
            if shape == "short":
                with self.subTest(beat=name):
                    cloth = np.minimum(*(np.abs(picture - colour).sum(axis=2) for colour in ((35, 48, 78), (200, 80, 47)))) < 24
                    self.assertGreater(cloth.mean(), 0.05)
                    self.assertLess(np.flatnonzero(cloth.any(axis=1))[-1] / len(picture), 1600 / 1920)


class Deciding(Shop):
    def test_nothing_is_animated_before_the_storyboard_is_approved(self):
        self.refused(lambda: render.render(self.video), "storyboard", "not approved")
        self.refused(lambda: review.approve(self.video, "cut"))
        review.approve(self.video, "board")
        review.must_be_approved(self.video, *review.gates(self.video))
        self.change({"id": "b1", "visual": {"text": "Made to last"}})
        self.refused(lambda: render.render(self.video), "not approved")                                      # what they saw is not what this is
        review.approve(self.video, "board")
        note = review.add_note(self.video, "board", "Shorter, please", 0.0, "b1")["id"]
        ads.save_plan(self.video, {"beats": [{"id": "b1", "visual": {"text": "Made to"}}]}, change=True, note=note)
        review.must_be_approved(self.video, "board")                                                         # they asked for this one

    def test_a_missing_picture_is_named_and_stops_the_render(self):
        self.change({"id": "b1", "visual": {"kind": "photo", "needs": "Someone wearing the navy tee outside"}}, {"id": "b2", "visual": {"file": "tee-green.png"}})
        easel = ads.Easel(self.video)
        self.assertEqual([easel.missing(easel.visual(name)) for name in easel.beats], ["Someone wearing the navy tee outside", "tee-green.png", "", ""])
        review.approve(self.video, "board")
        self.refused(lambda: render.render(self.video), "Someone wearing the navy tee outside", "tee-green.png")

    def test_the_player_gets_what_it_needs(self):
        with quiet():
            board.draw(self.video)
        shown = review.overview(self.video)
        self.assertEqual((shown["video"]["kind"], shown["video"]["frames"]), ("ad", 180))
        self.assertTrue(shown["video"]["sound"])
        self.assertFalse(shown.get("cuts") or shown.get("transcript"))
        desk = server.Desk(self.project)
        self.assertEqual([(one["slug"], one["duration"]) for one in desk.videos() if one["slug"] == "shop"], [("shop", 6.0)])
        with quiet():
            page = pack.build(self.video)
        text = (self.video.work / "page" / "pack.json").read_text("utf-8")
        self.assertIn("Made to *last*", text)
        self.assertNotIn(str(self.root), text)                                                               # nothing about this computer
        self.assertTrue(page)


class Hearing(Shop):
    length = 5.0

    def programme(self, **more):
        if more:
            self.change(**more)
        easel, out = ads.Easel(self.video), self.video.work / "heard.wav"
        report = sound.programme(self.video, easel.timeline, out, None, easel.board["music"])
        heard = samples(out)
        self.assertEqual(len(heard), round(easel.timeline.frames * 48000 / easel.timeline.fps))              # to the sample as long as the picture
        return heard, report

    def test_music_starts_where_asked_and_eases_out(self):
        """It eases in as well where it is cut into. Its own beginning is left as it was made."""
        tune = samples(self.root / "raw" / "shop" / "tune.wav")
        for start in (0.0, 0.8):
            heard, _ = self.programme(music={"file": "tune.wav", "start": start})
            first = round(start * 48000)
            middle = slice(48000, 3 * 48000)
            np.testing.assert_allclose(heard[middle] * 2 ** 0.5, tune[first + middle.start: first + middle.stop], atol=2e-3)     # one channel on two speakers
            level = lambda part: float(np.sqrt(np.mean(part ** 2)))
            if first:
                self.assertLess(level(heard[:240]), 0.4 * level(tune[first: first + 240]) + 1e-4)
            else:
                np.testing.assert_allclose(heard[:2400] * 2 ** 0.5, tune[:2400], atol=2e-3)
            self.assertLess(level(heard[-960:]), 0.1 * level(heard[middle]))
            self.assertGreater(level(heard[-int(1.4 * 48000): -int(1.2 * 48000)]), 0)
        heard, _ = self.programme(music={"file": "tune.wav", "start": 0, "fade": 0})                         # its own ending is left alone as well
        whole = len(heard)
        np.testing.assert_allclose(heard[-4800:] * 2 ** 0.5, tune[whole - 4800: whole], atol=2e-3)
        self.refused(lambda: self.change(music={"file": "tune.wav", "fade": 60}), "fade")

    def test_music_that_is_too_short_leaves_silence_and_is_named(self):
        heard, _ = self.programme(music={"file": "tune.wav", "start": 3.0})                                  # 3 s left for an ad of 5
        self.assertGreater(np.abs(heard[48000: 2 * 48000]).max(), 0.01)
        self.assertEqual(np.abs(heard[round(3.05 * 48000):]).max(), 0)
        self.assertTrue(any("The music ends at 0:03.0 and the ad at 0:05.0" in line for line in ads.Easel(self.video).remarks()))

    def test_without_music_there_is_silence(self):
        heard, report = self.programme(music=False)
        self.assertEqual((np.abs(heard).max(), report["was"]), (0, None))


class Finished(Shop):
    length = 4.0
    frames = 120

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with quiet():
            ads.save_plan(cls.video, {"beats": [
                {"visual": {"kind": "photo", "file": "street.jpg", "text": "Made to *last*."}}, {"visual": {"kind": "product", "file": "tee-navy.png", "text": "Heavy cotton"}},
                {"visual": {"kind": "photos", "files": ["tee-navy.png", "tee-rust.png"]}}, {"visual": {"kind": "end", "text": "Order at", "address": "northfold.example"}}]})
            review.approve(cls.video, "board")
            cls.first = render.render(cls.video)
        cls.fresh = {path: path.read_bytes() for path in cls.video.dir.glob("*.json")}

    def path(self, name):
        return self.video.out / self.video.read("render")["files"][name]["file"]

    def again(self):
        with quiet():
            review.approve(self.video, "board")
            result = render.render(self.video)
        self.assertEqual([report["wrong"] for report in result["sync"].values()], [0, 0])
        fresh = [beat["id"] for beat in result["beats"] if beat["fresh"]] if result["rendered"] else []
        self.assertEqual(len(fresh), result["rendered"])
        return fresh

    def test_1_both_files_are_whole_and_every_cut_shows_something_at_once(self):
        self.assertEqual([(report["wrong"], report["seen"], report["heard"]) for report in self.first["sync"].values()], [(0, 5, 5)] * 2)
        edges, photos = [beat["from"] for beat in self.first["beats"]], self.first["beats"][:2]
        for name, look in FORMATS.items():
            size = (look["width"] // 8, look["height"] // 8)
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.path(name)), "-vf", f"scale={size[0]}:{size[1]}:flags=area,format=gray", "-f", "rawvideo", "-"], check=True, stdout=subprocess.PIPE).stdout
            frames = np.frombuffer(raw, np.uint8).reshape(-1, size[1], size[0]).astype(np.float32)
            self.assertEqual(len(frames), self.frames, name)
            self.assertGreater(min(frames[edge].std() for edge in edges), 6, name)                           # the first frame after every cut already shows something
            moved = np.abs(np.diff(frames, axis=0)).max(axis=(1, 2))
            self.assertGreater(min(moved[beat["from"]: beat["to"] - 1].min() for beat in photos), 0, name)   # and a photo never stands still like a slide
        self.assertEqual({name: (one["width"], one["height"]) for name, one in self.first["files"].items()}, {"long": (1920, 1080), "short": (1080, 1920)})

    def test_2_a_slip_is_caught(self):
        easel, clips = render.plan(self.video)
        clips = [clip for clip in clips if clip.format == "long"]
        good, bad = self.path("long"), self.root / "slipped.mp4"

        def report(*command):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(good), *command, str(bad)], check=True)
            return sync.check(self.video, easel, clips, bad, {})

        copied, redo = ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k"], ["-c:v", "libx264", "-crf", "12", "-c:a", "copy", "-r", "30", "-frames:v", str(self.frames)]
        self.assertEqual(report(*copied)["wrong"], 0)
        late = report("-af", "adelay=45:all=1,apad", "-t", "4", *copied)                                     # the music 45 ms late
        self.assertTrue(late["wrong"] and all(abs(seam["sound_ms"] - 45) < 2 for seam in late["seams"] if seam["sound_ms"] is not None), late["seams"])
        early = report("-vf", "select='not(eq(n,0))',setpts=N/(30*TB),tpad=stop_mode=clone:stop=1", *redo)   # the picture one frame early
        self.assertGreaterEqual(early["wrong"], 3, early["seams"])
        cut = self.first["beats"][1]["from"]                                                                 # one frame of the old beat left standing after a cut
        held = report("-filter_complex", f"[0:v]split[a][b];[a]trim=end_frame={cut},tpad=stop_mode=clone:stop=1[x];[b]trim=start_frame={cut + 1},setpts=PTS-STARTPTS[y];[x][y]concat=n=2:v=1,setpts=N/(30*TB)[v]", "-map", "[v]", "-map", "0:a", *redo)
        self.assertEqual([seam["frame"] for seam in held["seams"] if not seam["ok"]], [cut], held["seams"])

    def test_3_a_change_renders_only_what_it_touches(self):
        review.approve(self.video, "edit", 1)
        self.assertEqual(self.again(), [])
        self.assertEqual((self.video.read("render")["version"], bool(self.video.read("render")["approved"])), (1, True))         # nothing changed: still the one they approved
        self.change(music={"file": "tune.wav", "start": 2.0})
        self.assertEqual((self.again(), self.video.read("render")["version"], self.video.read("render")["approved"]), ([], 2, None))
        self.change({"id": "b2", "visual": {"field": "accent"}})
        self.assertEqual(self.again(), ["b2"])
        rust = self.root / "raw" / "shop" / "tee-rust.png"
        shutil.copyfile(self.root / "raw" / "shop" / "Logo light.png", rust)                                 # they replaced one picture under the same name
        self.assertEqual(self.again(), [self.names()[2]])

    def test_4_a_silent_ad_has_a_silent_track(self):
        self.change(music=False)
        self.assertEqual(self.again(), [])
        for name in FORMATS:
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.path(name)), "-map", "0:a", "-f", "f32le", "-"], check=True, stdout=subprocess.PIPE).stdout
            self.assertLess(np.abs(np.frombuffer(raw, np.float32)).max(), 1e-4)

    def test_5_a_page_may_draw_in_3d(self):
        """WebGL reaches the video, and every frame shows its own moment."""
        (self.video.dir / "solid.html").write_text('''<canvas id="solid" width="64" height="64" style="position:absolute;inset:0;width:100%;height:100%"></canvas>
<script>
  const gl = document.querySelector("#solid").getContext("webgl2", { preserveDrawingBuffer: true }), draw = (at) => { gl.clearColor(at / BEAT.seconds, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT); };
  const clock = { time: 0, get at() { return this.time; }, set at(value) { this.time = value; draw(value); } };
  tl.fromTo(clock, { at: 0 }, { at: BEAT.seconds, duration: BEAT.seconds, ease: "none" }, 0);
  draw(0);
</script>''', "utf-8")
        self.change({"id": "b2", "visual": {"kind": "custom", "page": "solid.html", "called": "All red", "moves": "It fills with red."}})
        self.assertIn("b2", self.again())
        beat = self.video.read("render")["beats"][1]
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.path("short")), "-vf", f"trim=start_frame={beat['from']}:end_frame={beat['to']},setpts=PTS-STARTPTS,scale=8:8:flags=area,format=rgb24", "-f", "rawvideo", "-"], check=True, stdout=subprocess.PIPE).stdout
        red = np.frombuffer(raw, np.uint8).reshape(-1, 64, 3)[:, :, 0].mean(axis=1)
        self.assertEqual(len(red), beat["to"] - beat["from"])
        self.assertEqual((beat["called"], "called" in self.first["beats"][1]), ("All red", False))            # what the person knows the scene by
        self.assertLess(np.abs(red - np.linspace(0, 255, len(red), endpoint=False)).max(), 12)

    def test_only_a_page_that_draws_in_3d_is_photographed(self):
        self.assertEqual(render._capturing("<script>canvas.getContext('webgl2', {})</script>"), {"PRODUCER_FORCE_SCREENSHOT": "true"})
        self.assertEqual(render._capturing("<p>Heavy cotton</p><script>canvas.getContext('2d')</script>"), {})


if __name__ == "__main__":
    unittest.main()
