---
name: videoedit
description: Makes finished 16:9 and 9:16 videos in reviewed stages, either from a recording of someone talking (rough cut, storyboard, edit) or, with no recording at all, from photos and text, as an ad, promo, product video, sale or launch clip (storyboard, edit). Comes with a player where the person trims, leaves timestamped notes and approves. Use it whenever someone wants a talking-head video, tutorial, vlog, podcast clip, Reel, Short or TikTok cut, tightened, captioned, animated, resized or rendered again, wants pictures of a product, shop, event or place turned into an ad or video, or mentions retakes, dead air, a hook, B-roll, captions or motion graphics. Use it too for anything in raw/, references/, B-roll/ or videos/, and for follow-ups like "I approved it", "make beat 3 punchier", "change the price" or "where are we with the video", even when nobody says videoedit.
argument-hint: "[recording, or folder of photos] [opening line to keep, or text] [reference video]"
---

# videoedit

Two finished videos come out, 1920×1080 and 1080×1920. What goes in decides the way there:

| They have | Start with | They review |
|---|---|---|
| A recording of someone talking | `ve.py new`, then steps 1 to 7 below | The rough cut, the storyboard, the edit |
| Photos and text, and nobody talking: an ad, a promo, a product video | `ve.py ad`, then [references/ads.md](references/ads.md), which takes the place of steps 2 and 3 | The storyboard, the edit |

One command does the work, always from the project folder:

```bash
python3 .claude/skills/videoedit/ve.py <command>
```

It is written `ve.py` below. `ve.py --help` lists the commands. Its output is meant for you: `✓` is done, `!` needs a look, `✗` failed and the next line says how to fix it.

## Three promises

1. **The originals stay as they are.** `raw/`, `references/` and `B-roll/` are only ever read. Don't move, rename, trim or overwrite anything in them: it may be the only copy.
2. **Nothing is animated before they approved** the rough cut and the storyboard; for an ad, which has no cut, the storyboard. Only the person approves, with the buttons in the player or in their own words in chat. An approval belongs to the version they saw. `ve.py render` refuses without it; don't work around that, and never approve for them. To try something out, copy the project folder and point `VIDEOEDIT_ROOT` at the copy.
3. **Each video keeps to itself.** Its cut list, storyboard, notes and renders live in `videos/<name>/`. Don't bring notes, footage or decisions over from another video. The only shared thing is the look they chose to keep, the `codevideostyle` skill.

## Inputs

| Input | Where | When it is missing |
|---|---|---|
| Recording | A video file in `raw/` | Exactly one recording there without a folder in `videos/`: take it. Several: ask which one. None: ask them to put it in `raw/`, and stop. |
| Or photos and text | A folder of pictures in `raw/`, with a text file, a logo or music beside them; or in their message | See [references/ads.md](references/ads.md#what-they-give-you). |
| Hook | Their words | The first complete line is protected. Tell them which line that is. |
| Reference | A video in `references/` | Work without one, and say so. |
| B-roll | Clips and pictures in `B-roll/` | The storyboard says what to film. |
| Names and jargon | Their message, earlier videos | Leave it out. |

Ask only for what you cannot find or decide. Everything except the recording or the pictures has a default.

## 1. See where things stand

`ve.py status` lists each video and what comes next, and says what is new in `raw/`. Continue there instead of starting over.

On a computer that has not run this before, `ve.py setup` checks for FFmpeg, HyperFrames, faster-whisper and Playwright, and for Pillow, which reads the pictures for ads. It installs only what is missing and makes the folders. `ve.py smoke` then proves the first four on a test clip. Tell them about anything that failed.

## 2. Rough cut

```bash
ve.py new "my recording.mp4" --name short-name --title "Its title" --hook "The opening line" --names "HyperFrames, Priya"
ve.py rough short-name
```

This writes down every word with its timing, then keeps the hook and the last complete take of each line. It cuts false starts, earlier takes, asides and dead air, and keeps pauses that sound deliberate. Every join is measured and listened to again. The recording is printed with word IDs: `▶` plays, `✂` was cut and why, `⚑` is uncertain.

The code goes by sound; you can follow the meaning. Read the `▶` lines from top to bottom as a viewer would hear them:

- **It doesn't add up**: a line is there twice, also in other words, a thought stops halfway, a remark was meant for the camera (“That should be fine. Moving on.”), or a sentence leans on one that was cut. Fix it with `ve.py trim short-name --cut w12-w16 --restore w3-w5`.
- **It isn't meant for the viewer**: "no, that's too long", a word to someone in the room, "that was it" at the end. The code knows the usual phrases, not every one. Cut the rest the same way.
- **Misheard words**, mostly names and numbers: `ve.py spell short-name --fix w94=and`. Captions use the correction and the timing stays.
- **Flags, and joins marked "to check"** are the person's to decide. Leave them open and ask about each in your message, with its time and what is said there.

Then [show it](#showing-it) and carry on with the storyboard while they review.

## 3. Storyboard, while they review

1. With a reference: `ve.py reference short-name "file.mp4"`, then look at the sheet of its shots that it draws. Follow its pace, framing and kind of type. Don't copy its content.
2. `ve.py beats short-name` splits the cut into beats and gives the word IDs.
3. Read [references/visuals.md](references/visuals.md) and write a plan: for each beat its opening word, what to show and why.
4. `ve.py board short-name --plan plan.json` draws a still of every beat in both shapes and says in words what will move and which footage is missing.
5. Look at every still in `videos/short-name/work/board/` before they do. Is the point on screen? Is the face free? Is anything cut off or too small? Change single beats with `--change`, until you would approve it yourself.

Beats hang on their opening words, so trims carry over. After a trim the player redraws the stills by itself, and `ve.py board short-name` does it for you and lists what changed. If a trim left a beat too short or without its point, change that beat and tell them.

## 4. Wait for approval

Run `ve.py wait short-name cut` and `ve.py wait short-name board` in the background; for an ad only the second. Each one ends when they approve that stage or send notes about it. An approval given in chat is recorded with their words:

```bash
ve.py approve short-name cut --said "cut looks good, go ahead"
```

If it isn't clear whether they meant the cut, the storyboard or both, ask. If something changed after they looked, show them the new version first. Notes are handled as in step 6, and then you wait again.

## 5. Build

```bash
ve.py render short-name
```

Each beat becomes a HyperFrames clip of its own in both shapes. Clips are stored under the beat's ID and a fingerprint of everything in them, so a beat is only rendered again when something in it changes. FFmpeg joins them, lays the voice (in an ad, the music) under the whole, and the result is checked at every cut: picture to the frame, sound to the millisecond. Run it in the background, since a render can take minutes.

Look at a few frames of `videos/short-name/out/` yourself. Then show the Edit tab, and give them the two files, and for a recording the subtitles (`.srt`). If it reports a place out of step, say so and fix it before calling the video done.

## 6. Revise

`ve.py notes short-name` lists their notes with the time and beat each was made at. For each note, change only what it is about:

```bash
ve.py board short-name --change change.json --for-note n3     # or: ve.py trim … --for-note n3
ve.py render short-name
ve.py notes short-name --done n3 --reply "The number now stays up for two seconds."
```

`--for-note` keeps the approval, because the change is what they asked for. Without it, a change to something approved needs a new approval. Read [references/revisions.md](references/revisions.md) before the first round.

## 7. Offer to keep the look

Once they like a finished video, offer this once, in your own words: *"Want me to save these fonts, colours, motion and captions as `codevideostyle`, so every new video here starts from them?"* `ve.py style card short-name` draws the look to show them. Only after their yes:

```bash
ve.py style save short-name --name "Studio" --said "yes, save it"
```

## Showing it

**They are at this computer** (a terminal, the desktop app or an editor on the same machine). Run `ve.py open short-name` in the background and give them the address it prints. It answers only on this computer, saves as they go, and is one player for all stages. It opens on the one that is waiting for them. Leave it running.

**They can't reach this computer.** That is the case in a cloud session (`CLAUDE_CODE_REMOTE` is `true`) or when they are on a phone. Give them the same player as a private page instead, as in [references/review-page.md](references/review-page.md). `ve.py wait` doesn't see that page, so end your turn with what you need from them.

## Talking to them

Lead with what they can look at, then what you need. For a rough cut, something like:

> The rough cut is ready: 0:27 out of 0:57. http://127.0.0.1:4747/short-name
> It opens on "Most people edit their videos backwards" and keeps your last full take of every line.
> One thing I wasn't sure about: at 0:41 and 0:45 you say the same thing in different words. Both are in. Which one do you want, or both?
> Approve it in the player or tell me here. I'm drawing the storyboard meanwhile.

Talk about lines, beats and times. Word IDs, commands and file formats are for you. Report what didn't work as plainly as what did: missing footage, a join you couldn't clean up, a check you skipped.

## Where everything is

```
raw/  references/  B-roll/      theirs, never changed
videos/<name>/
  cuts.json        the cut list, on its own          (not in an ad)
  transcript.json  every word with its timing        (not in an ad)
  storyboard.json  the beats and the look
  notes.json       their notes and your replies
  out/             the finished videos and subtitles
  work/  cache/  history/       stills, clips, earlier versions; ve.py makes them again
```

## Read when you need it

- [references/ads.md](references/ads.md): everything that is different for an ad made from photos and text. Before starting one.
- [references/visuals.md](references/visuals.md): the plan, every kind of visual, type, footage, the look, scenes of your own. Before writing or changing a storyboard.
- [references/revisions.md](references/revisions.md): what to change for which note, and what gets rendered again. Before the first round of notes.
- [references/review-page.md](references/review-page.md): the player as a private page. When they can't reach this computer.
- [references/troubleshooting.md](references/troubleshooting.md): known failures and limits. When a command fails or a result looks wrong.
