"""The player and the command line must make the same cut, and place the same beats, from the same request.

Thousands of random edits and storyboards run through both; every clip and every beat must match.
"""
import json
import random
import subprocess
import sys
import unittest
from fractions import Fraction
from pathlib import Path

import numpy as np

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL))
from engine import ads, board, cutlist  # noqa: E402

FPS, FRAMES = Fraction(30000, 1001), 1800

SCRIPT = """
import { readFileSync } from "node:fs";
const [cuts, beats] = await Promise.all([import(process.argv[1]), import(process.argv[2])]);
const { words, sounds, cases, frames, fps } = JSON.parse(readFileSync(0, "utf8"));
const middle = (a, b) => (Math.max(0, Math.floor(a / 0.01)) + 0.5) * 0.01;     // same answer as a flat level array
console.log(JSON.stringify(cases.map(({ clips, op, a, b, bridge, plan, flag, state }) => {
  if (op === "ad") return beats.laidOut(plan);
  if (op === "beats") return beats.resolve(plan, words, new cuts.Timeline(clips, fps), { w0001: "Fixed" });
  if (op === "without") return cuts.without(clips, a, b);
  if (op === "including") return cuts.including(clips, a, b, bridge);
  const breath = new cuts.Breath(words, sounds, frames / fps, middle).learn((w) => cuts.wordPlays(clips, w, fps));
  if (op === "cut") return cuts.cutWords(clips, breath, a, b, fps, frames);
  if (op === "restore") return cuts.restoreWords(clips, breath, a, b, fps, frames);
  if (op === "answer") return cuts.answer(clips, breath, flag, state, fps, frames);
  return new cuts.Timeline(clips, fps).words(words, { w0001: "Fixed" }).map((w) => [w.id, w.text, +w.start.toFixed(2), +w.end.toFixed(2), w.clip]);
})));
"""


def random_words(rng):
    words, clock = [], 0.4
    while clock < float(FRAMES / FPS) - 1.5:
        length = rng.uniform(0.08, 0.6)
        text = rng.choice(["so", "The", "cut", "I", "story", "faster"]) + rng.choice(["", "", "", ".", ",", "?", "..."])
        words.append({"id": f"w{len(words) + 1:04d}", "text": text, "start": round(clock, 3), "end": round(clock + length, 3)})
        clock += length + rng.choice([0, 0.02, 0.05, 0.3, 0.8, 2.5])
    return words


def random_clips(rng):
    marks = sorted(rng.sample(range(FRAMES), rng.randrange(2, 24, 2)))
    return [{"id": f"c{i + 1}", "in": a, "out": b} for i, (a, b) in enumerate(zip(marks[::2], marks[1::2]))]


class Parity(unittest.TestCase):
    def test_sentences_start_with_a_capital(self):
        said = [("um,", 0.5), ("the", 1.0), ("first", 1.3), ("time.", 1.6), ("your", 3.0), ("iPhone", 3.3), ("rang.", 3.6), ("iPhone", 5.0), ("users", 5.3), ("at", 5.6), ("9 p.m.", 5.9), ("call", 6.2)]
        words = [{"id": f"w{n:04d}", "text": text, "start": start, "end": start + 0.25} for n, (text, start) in enumerate(said, 1)]
        line = " ".join(word["text"] for word in cutlist.Timeline([{"id": "c1", "in": 28, "out": 300}], Fraction(30)).words(words, {"w0009": "users"}))
        self.assertEqual(line, "The first time. Your iPhone rang. iPhone users at 9 p.m. call")

    def test_cutting_a_questioned_line_leaves_no_scraps(self):
        said = [("One", 0.5), ("line.", 0.8), ("Your", 3.7), ("audience", 4.0), ("knows.", 4.4), ("Your", 6.1), ("audience", 6.4), ("listens.", 6.8)]
        words = [{"id": f"w{n:04d}", "text": text, "start": start, "end": start + 0.28} for n, (text, start) in enumerate(said, 1)]
        clips = [{"id": "c1", "in": 6, "out": 34}, {"id": "c2", "in": 106, "out": 230}]
        breath = cutlist.Breath(words, [], np.zeros(900, np.float32), 9.0)
        left = cutlist.answer(clips, breath, {"in": 108, "out": 146, "words": ["w0003", "w0005"]}, "cut", Fraction(30), 270)
        timeline = cutlist.Timeline(left, Fraction(30))
        spoken = timeline.words(words)
        self.assertEqual({word["clip"] for word in spoken}, {clip["id"] for clip in left})          # every clip has words in it
        self.assertLess(spoken[2]["start"] - spoken[1]["end"], 0.6)                                 # and the pause around the line went too

    def test_same_cut_in_the_player_and_on_the_command_line(self):
        rng = random.Random(7)
        words = random_words(rng)
        sounds = [[words[i]["end"] + 0.4, words[i]["end"] + 0.6] for i in range(len(words) - 1) if words[i + 1]["start"] - words[i]["end"] > 2]
        level = np.zeros(int(float(FRAMES / FPS) * 100) + 5, np.float32)
        cases, expected = [], []
        for _ in range(3600):
            clips, op = random_clips(rng), rng.choice(["without", "including", "cut", "restore", "answer", "words", "beats", "ad"])
            low, high = sorted(rng.sample(range(FRAMES), 2)) if op in ("without", "including") else sorted(rng.choices(range(len(words)), k=2))
            high = min(high, low + 6) if op in ("cut", "restore", "answer") else high
            flag = rng.choice([{"words": [words[low]["id"], words[high]["id"]]}, {"in": low * 9, "out": high * 9 + 30}]) if op == "answer" else None
            state = rng.choice(["cut", "cut", "restore", "leave"])
            bridge = rng.choice([0, 6])
            breath = cutlist.Breath(words, sounds, level, float(FRAMES / FPS))
            timeline = cutlist.Timeline(clips, FPS)
            plan = [{"id": f"b{i + 1}", "anchor": {"word": word["id"]}} for i, word in enumerate(rng.sample(words, rng.randrange(1, 12)))]
            if op == "ad":
                plan = [{"id": beat["id"], "frames": rng.randrange(24, 200), "line": rng.choice(["", "Made to last."])} for beat in plan]
            playing = {w["id"] for w in timeline.words(words)}
            breath.learn([i for i, w in enumerate(words) if w["id"] in playing])
            answer = {"without": lambda: cutlist.without(clips, low, high),
                      "including": lambda: cutlist.including(clips, low, high, bridge),
                      "cut": lambda: cutlist.cut_words(clips, breath, low, high, FPS, FRAMES),
                      "restore": lambda: cutlist.restore_words(clips, breath, low, high, FPS, FRAMES),
                      "answer": lambda: cutlist.answer(clips, breath, flag, state, FPS, FRAMES),
                      "ad": lambda: ads.laid_out(plan),
                      "beats": lambda: board.resolve(plan, words, timeline, {"w0001": "Fixed"}),
                      "words": lambda: [[w["id"], w["text"], round(w["start"], 2), round(w["end"], 2), w["clip"]] for w in timeline.words(words, {"w0001": "Fixed"})]}[op]()
            cases.append({"clips": clips, "op": op, "a": low, "b": high, "bridge": bridge, "plan": plan, "flag": flag, "state": state})
            expected.append(answer)
        reply = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, (SKILL / "player/js/cuts.js").as_uri(), (SKILL / "player/js/beats.js").as_uri()], capture_output=True,
                               input=json.dumps({"words": words, "sounds": sounds, "cases": cases, "frames": FRAMES, "fps": float(FPS)}), text=True)
        self.assertEqual(reply.returncode, 0, reply.stderr)
        wrong = 0
        for case, mine, theirs in zip(cases, expected, json.loads(reply.stdout)):
            if case["op"] == "words":       # times may round the other way in the last place
                same = len(mine) == len(theirs) and all(a[:2] == b[:2] and a[4] == b[4] and abs(a[2] - b[2]) < 0.02 and abs(a[3] - b[3]) < 0.02 for a, b in zip(mine, theirs))
            elif case["op"] in ("beats", "ad"):
                same = mine == theirs
            else:
                same = [(c["id"], c["in"], c["out"]) for c in mine] == [(c["id"], c["in"], c["out"]) for c in theirs]
            if not same:
                wrong += 1
                if wrong < 3:
                    print(case, "\n  python", mine, "\n  player", theirs)
        self.assertEqual(wrong, 0, f"{wrong} of {len(cases)} differ")


if __name__ == "__main__":
    unittest.main()
