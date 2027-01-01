# When something looks wrong

1. [Setup](#setup)
2. [The transcript](#the-transcript)
3. [The cut and its joins](#the-cut-and-its-joins)
4. [The storyboard](#the-storyboard)
5. [The render](#the-render)
6. [The player](#the-player)
7. [What it can't do](#what-it-cant-do)

A line that starts with `✗` says what failed, and the lines under it how to go on. Try that first, then look here.

## Setup

`ve.py doctor` checks everything without changing anything. `ve.py setup` can be run as often as you like; it only installs what is missing. FFmpeg and Node come from the system's own package manager, the rest goes into `.tools/` inside the project.

All tests pass on Linux, with FFmpeg 6.1 and Python 3.13 as well as FFmpeg 9.1 and Python 3.9. Nobody has run them on a Mac or on Windows yet. There, start with `ve.py smoke`, and tell the person that you may be the first to find out what is different.

| What you see | What to do |
|---|---|
| Nothing can install FFmpeg or Node | The line below names the download page. On a Mac, Homebrew makes both a single command. |
| HyperFrames needs a newer Node | Version 22.19 or later, from nodejs.org. |
| huggingface.co could not be reached | Nothing, if the line goes on to say that the model came from Google's copy. If that failed too, the network has to allow `huggingface.co`. |
| faster-whisper is there but can't open files | It breaks with PyAV 19 and later. `ve.py setup` puts in a version that works. |
| `python3` isn't found | On Windows it is `python` or `py -3`. |

## The transcript

| What you see | What to do |
|---|---|
| Many wrong words | Noise, a strong accent or a distant microphone. Get a larger model with `ve.py setup --model medium.en`, set `"model": "medium.en"` in `videos/<name>/video.json`, then `ve.py transcribe <name>` and `ve.py rough <name> --again`. |
| The wrong language | Start with `--language de` (or `auto`). Models that end in `.en` only know English; without the ending they know about a hundred languages. |
| Names are spelled wrong everywhere | Give them with `--names` when starting, or correct single words with `ve.py spell`. |
| "sounds I could not make out" | Something voice-like without words: a laugh, a cough, mumbling. It is left out of the cut and shown in the player. |

Hearing a recording again gives its words new IDs. Spelling fixes and the storyboard follow by themselves; IDs in your own notes don't.

## The cut and its joins

What the join check says, and what helps:

| Remark | What to do |
|---|---|
| cuts off the end or start of a word | Restore that word, or cut it completely. |
| only a few milliseconds between the words | It will sound rushed. Restore a word on one side, or let them drag the clip's edge in the player. |
| silence is left across the join | Usually a pause that was kept on purpose. Cut the pause if it drags. |
| the background noise changes | A fan, traffic, another room. A short sound at the join can hide it, so a picture that changes there helps. Tell them; it can't be repaired here. |
| a word did not come through clearly, or something extra is heard | Listen to it: play that join in the player. If it sounds fine to them, it is fine. |

**The cut is too tight or too loose everywhere.** Change `pacing` in `videos/<name>/video.json`, then `ve.py rough <name> --again`. Pauses up to `keep_up_to` seconds stay, those over `dead_over` go, and those in between are flagged. Starting again drops trims made since; `ve.py back <name> cut` lists the versions before it.

**The wrong take was kept.** It keeps the last complete one. If an earlier take is better, restore that one and cut the later one with `ve.py trim`.

**A line said twice on purpose was cut once.** Restore it. Repetition for effect sounds just like a retake.

## The storyboard

| What you see | What to do |
|---|---|
| The face is cut off, or type covers it | The guess at the face was wrong. Set `"face": [x, y, height]` in the plan. |
| "comes out small" | Too many words. Shorten the line. |
| "w0094 is outside this beat" | An `at` or `stress` names a word that belongs to the beat before or after. Move it, or move the beat. |
| Something is in the wrong place in one shape only | `ve.py check <name> --beat b4` says what overlaps. For cropped footage set `media_focus`. |
| Stills are from before the last trim | `ve.py board <name>` draws what changed. |
| "“shop” is an ad made from pictures" | An ad has no recording, so `rough`, `trim`, `words` and `joins` don't apply to it. It starts with `ve.py beats`. |
| "can't be read as a picture" | The file is damaged, or not what its name says. Ask for it again; a screenshot of it will do for a small one. |

## The render

It takes about three to four times the length of the video on a laptop with four cores, for both shapes together, and much less after a revision. Everything that is finished stays finished, so a render that was interrupted goes on where it stopped.

| What you see | What to do |
|---|---|
| "is not approved yet, so nothing gets animated" | That is meant to happen. Ask them. |
| A clip failed, or took too long | Every other clip is finished and kept. Put right what the reason names, usually that beat's page, and run `ve.py render` again: it only makes what is missing. |
| "came out with … frames instead of" | Render again. If it happens again at the same beat, the recording is damaged at that point. |
| A place is out of step | `ve.py render` again. If it stays, look at the time it names in the finished video, and don't hand it over as done. |
| No space left | `cache/` and `work/` in `videos/<name>/` can be deleted; they are made again. Never delete anything in `raw/`, `references/` or `B-roll/` to make room. |
| Phone footage has softer highlights than on the phone | It was filmed in HDR and is brought to the normal range, which no normal video can do without. Everything up to half brightness stays as filmed; lights and skies are pressed together above that. To avoid it, turn HDR video off in the phone's camera settings. |

## The player

- **It doesn't open.** `ve.py open` says which address it uses; it takes the next free one if 4747 is busy. Another device can't reach it: it answers only on this computer.
- **"can't play: the original recording is missing."** It was moved or renamed, or this is another computer: recordings are not in git. It has to go back to the same place in `raw/`. Every other video still opens.
- **"The cut changed while you were editing."** You and they changed it at the same moment. The player shows your version, and their own is one Undo away. Tell them before you trim something they are working on.
- **No sound.** Browsers start sound only after a click.

## What it can't do

Say so early instead of working around it:

- Clips play in the order they were recorded. A line can't be moved to the front.
- One recording per video, with one voice track. No second camera, no music, no sound effects. Only an ad made from pictures has music, and it has no voice: see [ads.md](ads.md#what-it-cant-do).
- Two people talking over each other, or music under the voice, make cuts unreliable. Expect more flags.
- Recordings above 30 frames per second are edited at half their rate, because motion graphics take twice as long otherwise.
- Automatic decisions about what is a retake follow the words. Whether a take is the better performance is up to them.
