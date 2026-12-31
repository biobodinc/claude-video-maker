# Working through notes

1. [Read all of them first](#read-all-of-them-first)
2. [What to change for which note](#what-to-change-for-which-note)
3. [What keeps an approval](#what-keeps-an-approval)
4. [What is rendered again](#what-is-rendered-again)
5. [Closing a note](#closing-a-note)
6. [Going back](#going-back)

## Read all of them first

`ve.py notes my-video` lists every open note with its time and beat. Read the whole list before changing anything: two notes about one beat are one change, and three notes that say "too slow" are about the pace, not about three beats.

A note given in chat goes on the list first, so it can be worked off and answered like the others:

```bash
ve.py notes my-video --add "the title is too long" --stage board --beat b3     # or --at 12.5
```

Do exactly what a note asks and nothing next to it. If you notice something else worth changing, say so in your message and let them decide.

## What to change for which note

| They say | What to do |
|---|---|
| "Cut this", "you lost my last sentence", "that pause drags" | `ve.py trim my-video --cut w12-w16 --restore w3-w5 --for-note n3`. `ve.py words my-video` shows the IDs. |
| "Leave it in", about something flagged | `ve.py trim my-video --flag f2=restore --for-note n3` (or `cut`, or `leave` to keep it as it is now) |
| "It's spelled Priya", "wrong word in the caption" | `ve.py spell my-video --fix w94=Priya`. For a word that comes back in every video, use `--names` with `ve.py new`. |
| "Shorter title", "another picture here", "bring the number in earlier" | A file with only that beat, then `ve.py board my-video --change change.json --for-note n3` |
| "Hold it longer" | A beat lasts as long as its words. Let it open earlier (move its `at` to an earlier word), let the item land earlier inside it, or restore the pause after the line. If none of those works, tell them so. |
| "Take this one out" | `ve.py board my-video --drop b4 --for-note n3`. The beat before it takes over its words. |
| "Captions bigger", "other colours", "calmer" | The look, in the same change file: `{"style": {"captions": {"size": 1.3}}}`. It applies to every beat, so say that it did. |
| "Too quiet", "too loud" | `{"style": {"sound": {"level": -12}}}`. Nothing is rendered again; the videos are only joined again. |
| "It drags", "it's too hectic", about the whole cut | The pauses, not single words: see "too tight or too loose" in [troubleshooting.md](troubleshooting.md). |
| "I filmed the missing shot" | It goes into `B-roll/` under the name the board gives, then `ve.py board my-video`. |
| "Start with the other line" | If that line comes later in the recording, cut what is before it. Clips play in the order they were recorded; moving a line to the front isn't possible yet, so say so. |

A change file has the form of a plan with only what differs. A `visual` without a `kind` changes only the parts it names, and `null` takes a part away. With a `kind` it replaces the whole visual:

```json
{"beats": [{"id": "b6", "visual": {"number": 20}},
           {"id": "b7", "visual": {"kind": "title", "text": "Two hours of work"}}]}
```

`videos/my-video/storyboard.json` holds the visual as it is now. Read [visuals.md](visuals.md) before changing more than a word or two.

If two notes contradict each other, or you can't tell which moment one is about, answer it instead of guessing.

## What keeps an approval

| Change | The approval |
|---|---|
| Their own trims in the player | Stays: they made the change. |
| Yours, with `--for-note n3` | Stays, because note n3 asked for it. The note has to exist. |
| A corrected word (`spell`) | Stays: the cut is the same. |
| Yours, without a note | Goes. They have to see it and say yes again. |

Use `--for-note` only for what that note asks for. Slipping another improvement in with it would put something on screen that they never agreed to.

## What is rendered again

`ve.py status my-video` names the beats before you render. A clip is made again when something in its picture changed: the words or the length of its beat, its visual, the look, the footage in it.

- One beat changed: that beat, in both shapes.
- A trim: the beats whose words changed. The ones after it move, but stay as they are.
- Captions: every beat that has them. Colours, fonts or motion: all beats.
- Loudness or subtitles: none.

For an ad made from pictures, see the table in [ads.md](ads.md#changes).

The last few versions of each clip are kept, so taking a change back costs nothing. The videos are joined again and compared with the recording at every cut after each render.

After rendering, watch the changed beats yourself, with one beat on either side: a picture that works alone can repeat the one next to it.

## Closing a note

```bash
ve.py notes my-video --done n3 --reply "Shortened to four words, so it is larger now."
ve.py notes my-video --answer n4 --reply "Which of the two graphs do you mean?"
```

`--done` when the change is made. `--answer` when you need something from them; the note stays open. The reply shows under their note in the player, so write it to them: what they will see now, not which file you changed.

Then wait for that stage again, in the background: `ve.py wait my-video edit`. If a page is out, bring in what is on it and update it as in [review-page.md](review-page.md).

## Going back

Every version of the cut list and the storyboard is kept:

```bash
ve.py back my-video board               # what there is
ve.py back my-video board --to 3 --for-note n5
```

The earlier version comes back under a new number, so what came after it is still there too. In the player they can undo their own trims with Ctrl+Z (⌘Z on a Mac).
