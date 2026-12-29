"""Take selection, written as marked-up scripts.

  [words]   must be cut          {words}   must stay, with a flag
  |0.9|     a pause in seconds   a “?” right after “]” means: cut, but flagged as unsure
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.takes import decide  # noqa: E402


def parse(script):
    """Turn a marked-up script into timed words, and the set of words each mark covers."""
    words, marks, clock, mode, opened = [], {}, 0.5, "", 0
    for piece in re.findall(r"\|\s*[\d.]+\s*\||\]\?|[\[\]{}]|[^\s\[\]{}|]+", script):
        if piece[0] == "|":
            clock += float(piece.strip("| ")) - 0.02
        elif piece in "[{":
            mode, opened = piece, len(words)
        elif piece in ("]", "]?", "}"):
            for index in range(opened, len(words)):
                marks[index] = {"]": "cut", "]?": "unsure", "}": "flag"}[piece]
            mode = ""
        else:
            length = 0.08 + 0.055 * len(piece)
            words.append({"text": piece, "start": round(clock, 3), "end": round(clock + length, 3), "sure": 0.95})
            clock += length + 0.02
    return words, marks


class Takes(unittest.TestCase):
    def check(self, script, hook=""):
        words, marks = parse(script)
        decision = decide(words, hook)
        flagged = {i for d in decision.doubts for i in range(d.first, d.last + 1)}
        got = {i: ("cut" if decision.cut[i].sure else "unsure") if i in decision.cut else "flag" for i in range(len(words)) if i in decision.cut or i in flagged}
        show = lambda state: " ".join(f"{word['text']}<{state[i]}>" if i in state else word["text"] for i, word in enumerate(words))
        self.assertEqual(show(marks), show(got), "\n" + "\n".join(v.why for v in {id(v): v for v in decision.cut.values()}.values()))
        return decision

    # -- false starts
    def test_false_start(self):
        self.check("[Most people edit] |.9| Most people edit their videos backwards. |.6| They start with the effects.")

    def test_false_start_mid_word(self):
        self.check("[Second, keep the la...] |.55| Second, keep the last good take of every line.")

    def test_two_false_starts_then_the_line(self):
        self.check("[So the] |.6| [So the thing about] |.8| So the thing about editing is that it takes time.")

    def test_one_word_false_start(self):
        self.check("[I] |.4| I have an object that weighs fifteen kilograms.")

    def test_started_then_said_differently(self):
        self.check("[The first thing you should]? |.8| The first thing to know is where the story starts.")

    def test_picked_up_mid_sentence(self):
        self.check("They start with the effects [and never fix] |.5| and never fix the story.")

    def test_comma_line_retaken_in_parts(self):
        self.check("[If you want to edit faster,] |.6| [cut first,] |1.4| If you want to edit faster, |.6| cut first, |.5| then plan.")

    # -- takes
    def test_same_words_twice(self):
        self.check("[Third, plan your pictures before you animate anything.] |2.2| Third, plan your pictures before you animate anything.")

    def test_three_takes_keep_the_last(self):
        self.check("[You need a better order.] |1| [You need a better order.] |1.2| You need a better order. |.6| First, cut the dead air.")

    def test_reworded_take_after_an_aside(self):
        self.check("[They start with the effects and then they never fix the story.] |1.1| [Sorry, let me do that again.] |1.3| They start with the effects, and never fix the story.")

    def test_aside_makes_a_loose_match_enough(self):
        self.check("[A long edit takes most of a day.] |.8| [Scratch that.] |.8| A long edit takes a whole day.")

    def test_retry_never_finished(self):
        self.check("Third, plan your pictures before you animate. |1.5| [Third, plan your] |1.2| Do it in that order.")

    def test_whole_passage_recorded_again(self):
        self.check("[Most people edit backwards.] |.5| [They start with the effects.] |.5| [Then they run out of time.] |2| "
                   "Most people edit backwards. |.5| They start with the effects. |.5| Then they run out of time.")

    def test_misheard_word_is_still_the_same_line(self):
        words, _ = parse("Third, playing your pictures before you animate anything. |2| Third, plan your pictures before you animate anything.")
        words[1]["sure"] = 0.55
        self.assertEqual(sorted(decide(words).cut), list(range(8)))

    def test_a_take_given_up_halfway_through_a_passage(self):
        self.check("[Write down three ideas.] |.5| [One short sentence for it.]? |.9| [No, that's too long.] |1| Write down three ideas. |.3| One line each.")

    def test_started_over_from_an_earlier_line(self):
        self.check("[Hi, I am Sam.] |.5| [Today we bake bread.]? |.5| [You need flour and time.]? |1| [Sorry, let me start over.] |1.2| Hi, I am Sam. |.5| Bread is easy.")

    def test_two_takes_in_other_words_are_flagged(self):
        self.check("{Your audience never knows what you forgot to say.} |1.3| Your audience has no idea what you left out.")

    # -- talking to the camera, not to the audience
    def test_a_question_to_the_camera_and_its_answer(self):
        self.check("[Okay, is it recording?] |.2| [Yes.] |1.6| Never learn a speech by heart.")

    def test_sign_off(self):
        self.check("Three ideas, three rehearsals, and you are ready. |1.5| [I think that was it.]? |.4| [Cut.]?")

    def test_sign_off_does_not_take_the_line_before(self):
        self.check("Now add the filter. |.4| Perfect. |1.2| [Okay, cut.]?")

    def test_sign_off_with_a_misheard_word(self):
        words, _ = parse("Three ideas, three rehearsals, and you are ready. |1.5| I think that was it, pet.")
        words[-1]["sure"] = 0.6
        self.assertEqual(sorted(decide(words).cut), list(range(8, 14)))

    def test_that_was_it_could_be_for_the_audience(self):
        self.check("Now you can bake bread at home. |1.2| {And that's it.}")

    def test_a_real_ending_stays(self):
        self.check("Now you can bake bread at home. |1.2| I think that's it for today. |.6| See you next week.")

    # -- things that must survive
    def test_a_verdict_for_the_audience_stays(self):
        self.check("You could write a whole essay. |.6| No, that's too long. |.6| Write one sentence.")

    def test_an_answer_to_a_question_stays(self):
        self.check("Is your video too long? |.4| Yes. |.6| [Then start] |.8| Then start with the ending.")

    def test_same_two_words_in_a_list_stay_without_a_flag(self):
        self.check("You can use it on a phone. |1.1| You can also print it out.")

    def test_parallel_lines_stay(self):
        self.check("You don't need a better camera. |.45| You don't need better software. |1.1| You need a better order.")

    def test_same_opening_in_a_list_stays(self):
        self.check("You can use it for email. |.4| You can use it for notes. |.4| You can use it for video.")

    def test_not_this_not_that_stays(self):
        self.check("It's not about the camera, |.6| it's not about the lens, |.6| it's about the light.")

    def test_left_and_right_stay(self):
        self.check("Turn the left knob up. |.5| Turn the right knob up.")

    def test_numbered_steps_stay(self):
        self.check("First, cut the dead air. |.7| Second, keep the last good take. |.7| Third, plan your pictures.")

    def test_callback_later_is_flagged_not_cut(self):
        self.check("{Order beats effort every time.} |.6| Think about cooking dinner. |.5| You chop before you fry anything. |.5| "
                   "Nobody plates the food first. |.6| Order beats effort every time.")

    def test_said_again_for_emphasis(self):
        self.check("{You need a better order.} |.6| Let me say that again. |.6| You need a better order.")

    def test_short_line_doubled(self):
        self.check("{Stop scrolling.} |.4| Stop scrolling. |.6| This one matters.")

    def test_advice_to_try_again_stays(self):
        self.check("If the export fails, |.6| try it again. |.7| It usually works.")

    def test_wait_until_you_see_this_stays(self):
        self.check("Wait until you see this. |.6| It changes everything.")

    def test_deliberate_pause_inside_a_line_stays(self):
        self.check("Do it in that order, |1.2| and a two hour edit takes twenty minutes.")

    def test_and_then_is_not_a_false_start(self):
        self.check("And then, |.6| we go to the store. |.5| And then we buy some milk.")

    # -- small stuff
    def test_stutters(self):
        self.check("[and then] and then we [the] the video goes up.")

    def test_doubles_on_purpose(self):
        self.check("It gets better and better and better, and it is very very fast, again and again and again.")

    def test_fillers_beside_pauses(self):
        self.check("[Um,] |.3| so today we cut a video.")

    def test_muttering_between_takes(self):
        self.check("[Plan the pictures first.] |1| [Okay.]? |.8| Plan the pictures first.")

    def test_unfinished_scrap_is_flagged(self):
        self.check("Cut the dead air first. |.8| {And the weird} |1.6| Now plan your pictures.")

    # -- the hook
    def test_named_hook_is_protected_and_last_take_wins(self):
        decision = self.check("[Stop editing backwards.] |1.2| Stop editing backwards. |.8| Most people start with effects.", hook="stop editing backwards")
        self.assertEqual(decision.hook, (3, 5))

    def test_hook_survives_even_if_a_rule_would_cut_it(self):
        decision = self.check("This is the only edit you need. |1.4| This is the only edit. |.7| Here is how it works.", hook="this is the only edit you need")
        self.assertEqual(decision.hook, (0, 6))

    def test_missing_hook_is_reported(self):
        words, _ = parse("Cut the dead air first. |.8| Then plan your pictures.")
        self.assertIn("could not find", decide(words, "bananas are yellow fruit").hook_note)

    def test_default_hook_is_the_first_kept_line(self):
        decision = self.check("[Most people edit] |.9| Most people edit their videos backwards.")
        self.assertEqual(decision.hook, (3, 8))


if __name__ == "__main__":
    unittest.main()
