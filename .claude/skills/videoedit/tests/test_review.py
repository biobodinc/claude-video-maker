"""What a person decides, and what happens to it: approvals, notes, the hosted page, hearing a recording again, and keeping a look."""
import contextlib
import copy
import io
import shutil
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

import fixture
from engine import board, pack, review, rough, style
from engine.core import Problem
from engine.media import Media

CLIPS = [(10, 52), (80, 131), (131, 170), (200, 263)]
PLAIN = {"kind": "talk", "zoom": 1.0, "push": "none"}
LOOK = style.fill({"name": "Studio: dark", "colours": {"accent": "#3b6cff", "accent_ink": "#ffffff"}, "motion": {"enter": 0.3}, "captions": {"words": 2, "look": "box"}, "sound": {"level": None}})


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


class Decisions(unittest.TestCase):
    """One small project, put back as it was before every test."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp(prefix="videoedit-")
        with quiet():
            cls.video = fixture.make_project(cls.folder, CLIPS, seconds=10.0)
        cls.words = cls.video.read("transcript")["words"]
        playing = rough.timeline_of(cls.video).words(cls.words)
        cls.ids = [word["id"] for word in playing]
        board.save_plan(cls.video, {"face": [0.5, 0.4, 0.3], "beats": [
            {"at": cls.ids[0], "visual": dict(PLAIN)},
            {"at": cls.ids[4], "visual": {"kind": "words", "stress": [cls.ids[6]]}},
            {"at": cls.ids[9], "visual": {"kind": "list", "items": [{"text": "One", "at": cls.ids[9]}, {"text": "Two", "at": cls.ids[11]}]}}]})
        cls.fresh = {path: path.read_bytes() for path in cls.video.dir.glob("*.json")}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    def setUp(self):
        for path in self.video.dir.glob("*.json"):
            path.unlink()
        for path, data in self.fresh.items():
            path.write_bytes(data)

    # ------------------------------------------------------------ approvals

    def test_nothing_is_animated_before_both_approvals(self):
        for stage in ("cut", "board"):
            with self.assertRaises(Problem):
                review.must_be_approved(self.video, "cut", "board")
            review.approve(self.video, stage)
        review.must_be_approved(self.video, "cut", "board")

    def test_an_approval_names_what_was_seen(self):
        with self.assertRaises(review.Conflict):
            review.approve(self.video, "cut", version=7)
        with self.assertRaises(Problem):
            review.approve(self.video, "cut", via="chat")                    # a yes from the chat has to be quoted
        self.assertFalse(review.approved(self.video, "cut"))

    def test_their_trims_keep_their_yes_and_mine_do_not(self):
        review.approve(self.video, "cut")
        cuts = self.video.read("cuts")
        cuts["clips"][0]["out"] -= 6
        review.save_cut(self.video, {**cuts, "base": cuts["version"]})
        self.assertTrue(review.approved(self.video, "cut"))
        with quiet():
            rough.trim(self.video, cut_out=[self.ids[5]])
        self.assertFalse(review.approved(self.video, "cut"))

    def test_a_save_over_someone_elses_change_is_refused(self):
        with self.assertRaises(review.Conflict):
            review.save_cut(self.video, {**self.video.read("cuts"), "base": 0})

    def test_a_change_keeps_a_yes_only_for_a_note_that_exists(self):
        for stage in ("cut", "board"):
            review.approve(self.video, stage)
        with self.assertRaises(Problem):
            rough.trim(self.video, cut_out=[self.ids[5]], note="n1")
        with self.assertRaises(Problem):
            board.save_plan(self.video, {"beats": [{"id": "b1", "visual": {"kind": "talk", "zoom": 1.1}}]}, change=True, note="n1")
        self.assertEqual((self.video.read("cuts")["version"], self.video.read("storyboard")["version"]), (1, 1))
        note = review.add_note(self.video, "cut", "Drop that word")["id"]
        rough.trim(self.video, cut_out=[self.ids[5]], note=note)
        board.save_plan(self.video, {"beats": [{"id": "b1", "visual": {"kind": "talk", "zoom": 1.1}}]}, change=True, note=note)
        self.assertTrue(review.approved(self.video, "cut") and review.approved(self.video, "board"))

    # ------------------------------------------------------------ earlier versions

    def test_an_earlier_version_comes_back_as_a_new_one(self):
        first, board_before = self.video.read("cuts"), self.video.read("storyboard")
        with quiet():
            rough.save_cuts(self.video, first)
            rough.trim(self.video, cut_out=[self.ids[5]])
            rough.spell(self.video, [f"{self.ids[2]}=Fixed"])
            review.approve(self.video, "cut")
            back = review.go_back(self.video, "cut", 1)
            self.assertEqual((back["version"], back["clips"], back["spelling"], back["approved"]), (4, first["clips"], {self.ids[2]: "Fixed"}, None))
            board.save_plan(self.video, {}, change=True, drop=["b2"])
            self.assertEqual(review.go_back(self.video, "board", 1)["beats"], board_before["beats"])
        self.assertEqual([doc["version"] for doc in review.earlier(self.video, "cut")], [1, 2, 3, 4])
        with self.assertRaises(Problem):
            review.go_back(self.video, "cut", 9)

    # ------------------------------------------------------------ notes

    def test_waiting_ends_with_notes_first_then_the_yes(self):
        wait = lambda: review.wait(self.video, "board", every=0.01, limit=0.02)
        self.assertEqual(wait()["answer"], "nothing yet")
        note = review.add_note(self.video, "board", "Hold this longer", 2.0)
        self.assertEqual(wait()["answer"], "nothing yet")                    # written, but not sent
        review.send_notes(self.video, "board")
        review.approve(self.video, "board")
        self.assertEqual([one["id"] for one in wait()["notes"]], [note["id"]])
        review.change_note(self.video, note["id"], reply="It ends with the clip. Want a still after it?")
        self.assertEqual(wait()["answer"], "approved")                       # answered, so it is their turn
        review.change_note(self.video, note["id"], text="Yes, hold a still")
        self.assertEqual(wait()["answer"], "approved")
        review.send_notes(self.video, "board")
        self.assertEqual(wait()["answer"], "notes")
        review.change_note(self.video, note["id"], state="done")
        self.assertEqual(wait()["answer"], "approved")

    # ------------------------------------------------------------ the hosted page

    def page(self):
        """What the page keeps, as player/js/backend.js writes it."""
        docs = {stage: self.video.read(name) for stage, name in review.DOC_OF.items()}
        return {"pack": "p1", "base": {stage: doc and doc["version"] for stage, doc in docs.items()}, "had": [note["made"] for note in review.read_notes(self.video)["notes"]],
                "cut": None, "approved": {}, "withdrawn": {}, "notes": copy.deepcopy(review.read_notes(self.video)["notes"]), "sent": {}}

    def test_decisions_on_the_page_come_in_once(self):
        mine = self.page()
        cuts = copy.deepcopy(self.video.read("cuts"))
        cuts["clips"][0]["out"] -= 6
        mine["cut"] = {"version": 2, **{key: cuts[key] for key in ("clips", "flags", "spelling")}}
        mine["approved"] = {"cut": {"version": 2, "at": "2030-01-01T10:00:00.500Z"}}
        mine["notes"] = [{"id": "n1", "stage": "board", "at": 1.0, "beat": "b1", "into": 0.0, "text": "Bigger", "state": "open", "made": "2030-01-01T09:00:00.000Z", "reply": ""}]
        mine["sent"] = {"board": "2030-01-01T10:01:00.000Z"}
        self.assertEqual(len(review.take_in(self.video, mine)), 4)
        self.assertEqual(self.video.read("cuts")["clips"], cuts["clips"])
        self.assertTrue(review.approved(self.video, "cut"))
        self.assertEqual([note["text"] for note in review.handed_over(self.video, "board")], ["Bigger"])
        self.assertEqual(review.take_in(self.video, mine), [])

    def test_a_yes_taken_back_before_it_was_read_is_taken_back(self):
        mine = self.page()
        mine["approved"] = {"cut": {"version": 1, "at": "2030-01-01T10:00:00.500Z"}}
        review.take_in(self.video, mine)
        self.assertTrue(review.approved(self.video, "cut"))
        mine.update(approved={}, withdrawn={"cut": "2030-01-01T10:00:00.900Z"})
        self.assertEqual(len(review.take_in(self.video, mine)), 1)
        self.assertFalse(review.approved(self.video, "cut"))

    def test_decisions_about_an_older_version_do_not_count(self):
        mine = self.page()
        with quiet():
            rough.trim(self.video, cut_out=[self.ids[5]])
        before = self.video.read("cuts")
        mine["cut"] = {"version": 2, "clips": before["clips"][:1], "flags": [], "spelling": {}}
        mine["approved"] = {"cut": {"version": 2, "at": "2030-01-01T10:00:00.500Z"}, "board": {"version": 1, "at": "2030-01-01T10:00:00.500Z"}}
        told = review.take_in(self.video, mine)
        self.assertEqual(sum(line.startswith("!") for line in told), 2, told)
        self.assertEqual(self.video.read("cuts"), before)
        self.assertTrue(review.approved(self.video, "board"))               # the storyboard had not changed
        self.assertFalse(review.approved(self.video, "cut"))

    def test_a_note_deleted_on_the_page_is_deleted_here(self):
        kept, gone = (review.add_note(self.video, "edit", text) for text in ("Keep", "Drop"))
        mine = self.page()
        late = review.add_note(self.video, "edit", "Written here since")
        mine["notes"] = [note for note in mine["notes"] if note["id"] != gone["id"]]
        review.take_in(self.video, mine)
        self.assertEqual([note["id"] for note in review.read_notes(self.video)["notes"]], [kept["id"], late["id"]])

    def test_decisions_are_found_in_whatever_they_come_wrapped_in(self):
        for text in ('{"pack": "p1", "notes": []}', '{"exists": true}\n<data-1>\n{"pack": "p1"}\n</data-1>', '{"exists": true, "data": {"pack": "p1"}}', 'My decisions, for ve.py receive:\n{"pack": "p1"}'):
            self.assertEqual(pack.read_decisions(text)["pack"], "p1")
        with self.assertRaises(Problem):
            pack.read_decisions('{"exists": false}')

    def test_a_finished_video_is_shown_at_full_size_while_every_pixel_gets_its_share(self):
        look = Media(30, 1080, 1920, Fraction(60), False, "", "h264", "aac")
        self.assertEqual([pack._full_size(int(pack.FILE_LIMIT * 8 * 0.94 / seconds), look) for seconds in (30, 90)], [True, False])

    # ------------------------------------------------------------ hearing it again

    def test_beats_and_spelling_follow_their_words(self):
        cuts = self.video.read("cuts")
        cuts["spelling"] = {self.ids[1]: "Fixed", self.ids[7]: "Too"}
        self.video.write("cuts", cuts)
        names = {word["id"]: word["text"] for word in self.words}
        meant = lambda plan, words: [[words[beat["anchor"]["word"]], [words[name] for name in beat["visual"].get("stress", [])], [words[item["at"]] for item in beat["visual"].get("items", [])]] for beat in plan["beats"]]
        before = meant(self.video.read("storyboard"), names)
        # The second hearing finds a word before all others, so every ID moves up by one, and times differ a little.
        again = [{"text": "Um", "start": 0.0, "end": 0.05, "sure": 0.4}, *({**word, "start": word["start"] + 0.03, "end": word["end"] + 0.03} for word in self.words)]
        again = [{**word, "id": f"w{index + 1:04d}"} for index, word in enumerate(again)]
        self.video.write("transcript", {**self.video.read("transcript"), "words": again})
        rough._keep_up(self.video, self.words, again)
        now = {word["id"]: word["text"] for word in again}
        self.assertEqual(meant(self.video.read("storyboard"), now), before)
        self.assertEqual({now[name]: text for name, text in self.video.read("cuts")["spelling"].items()}, {names[self.ids[1]]: "Fixed", names[self.ids[7]]: "Too"})


class KeptLook(unittest.TestCase):
    """The codevideostyle skill holds the look they said yes to, and every new video starts from it."""

    def setUp(self):
        folder = tempfile.mkdtemp(prefix="videoedit-")
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        elsewhere = mock.patch.object(style, "SAVED", Path(folder) / "codevideostyle")
        elsewhere.start()
        self.addCleanup(elsewhere.stop)

    def fonts(self):
        return {path.name for path in (style.SAVED / "fonts").iterdir()}

    def test_new_videos_start_from_it_and_others_keep_theirs(self):
        with quiet():
            video = fixture.make_project(style.SAVED.parent, CLIPS, seconds=10.0)
        plan = {"face": [0.5, 0.4, 0.3], "beats": [{"at": video.read("transcript")["words"][0]["id"], "visual": dict(PLAIN)}]}
        board.save_plan(video, plan)
        style.keep(LOOK, video.slug)
        board.save_plan(video, {"beats": []}, change=True)
        self.assertEqual(video.read("storyboard")["style"], style.DEFAULT)
        (video.dir / "storyboard.json").unlink()
        board.save_plan(video, plan)
        self.assertEqual({part: video.read("storyboard")["style"][part] for part in style.KEPT}, {part: LOOK[part] for part in style.KEPT})

    def test_only_what_they_were_asked_about_is_saved(self):
        style.keep(LOOK, "first")
        self.assertEqual(set(style.load_json(style.SAVED / "style.json")), {"name", *style.KEPT})
        self.assertEqual(style.starting_style()["sound"], style.DEFAULT["sound"])           # how loud one voice was set is not part of a look

    def test_the_skill_is_whole(self):
        style.keep(LOOK, "first")
        front = (style.SAVED / "SKILL.md").read_text("utf-8").split("---\n")[1].strip().splitlines()
        self.assertEqual([line.split(": ")[0] for line in front], ["name", "description"])
        self.assertTrue(all(line.count(": ") == 1 for line in front), front)                 # a second one would break the header, and the skill would not load
        self.assertEqual(self.fonts(), {file for font in LOOK["fonts"].values() for file in font["files"]} | {"OFL.txt"})

    def test_saving_again_replaces_it(self):
        own = style.SAVED / "fonts" / "their-own-latin-400-normal.woff2"
        style.keep(LOOK, "first")
        own.write_bytes(b"a font they put there")
        (own.parent / "their-own-LICENSE.txt").write_text("its terms", "utf-8")
        theirs = {"family": "Their Own", "weight": 400, "caps": False, "files": [own.name]}
        style.keep({**LOOK, "fonts": {"headline": theirs, "text": theirs}}, "second")
        style.keep(style.starting_style(), "third", "Paper")                                # the font is only in the folder that is written anew
        self.assertEqual(self.fonts(), {own.name, "their-own-LICENSE.txt"})
        self.assertEqual((own.read_bytes(), style.starting_style()["name"]), (b"a font they put there", "Paper"))


if __name__ == "__main__":
    unittest.main()
