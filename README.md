# Claude video maker

Record yourself talking, mistakes and all. Claude cuts the recording, plans the pictures and builds two finished videos: 1920×1080 for YouTube and 1080×1920 for Shorts, Reels and TikTok. Or give it a few photos and some text, and it makes an ad from them, with nobody talking. You look at every stage on the way, and nothing is animated until you have said yes.

## Put it on your desktop

```bash
cd ~/Desktop
git clone https://github.com/biobodinc/claude-video-maker
cd claude-video-maker
python3 .claude/skills/videoedit/ve.py setup
```

Setup looks for FFmpeg, HyperFrames, faster-whisper and Playwright and installs only what is missing. The first time takes a few minutes and up to 2 GB of disk space. You need Python 3.9 or newer. On Windows, write `py -3` instead of `python3`.

To see that everything works, run `python3 .claude/skills/videoedit/ve.py smoke`. It times the words of a test clip, trims a copy, renders a short title and captures a frame. Do this before your first video if you are on a Mac or on Windows: so far it has only been tested on Linux.

## Make a video

1. Put your recording in `raw/`. If there is a video whose pace and style you like, put it in `references/`. Extra shots and pictures go in `B-roll/`.
2. Open Claude Code in this folder and type:

   ```
   /video-edit my-recording.mp4 "The line I open with" the-one-i-like.mp4
   ```

   Only the recording is needed. You can also just say it: *cut my new recording, keep the bit where I say …*

3. Look at each stage in the player that opens in your browser:

   | Stage | Claude | You |
   |---|---|---|
   | **Rough cut** | Writes down every word with its timing. Keeps your opening line and the last complete take of each line. Takes out false starts and dead air, leaves deliberate pauses, and marks the cuts it isn't sure about. | Trim, put words back, approve. |
   | **Storyboard** | Splits the cut into beats. For each one: the line you say, a still of the picture, what will move, and which footage is missing. Your trims carry over. | Leave notes, approve. |
   | **Edit** | Builds each beat as a clip of its own in both shapes, joins them, and checks picture and sound at every cut. | Leave notes at any moment. Only the beats you comment on are made again. |

The finished videos and their subtitles are in `videos/<name>/out/`.

## Make an ad from photos and text

1. Make a folder in `raw/`, such as `raw/spring-sale/`, and put in your photos, your logo and a text file with what the ad should say. Music is optional.
2. In Claude Code, type:

   ```
   /video-edit an ad from spring-sale, 15 seconds
   ```

   You can also drop the photos into the chat and write the text there.

3. There is no recording, so there is no rough cut. You get the **storyboard**, with a still of every scene in both shapes, and when you approve it the finished **ad** in 16:9 and 9:16. Notes and changes work as above.

It only says what you wrote: anything on screen that is not from your text is pointed out to you. Your photos are shown as they are, without filters or made-up pictures. It has no voice, only your music or silence, and it doesn't make square videos.

## Keys in the player

| Key | Does |
|---|---|
| Space | Play or stop |
| ← → | One frame back or on, with Shift one second (in the storyboard: one beat) |
| ↑ ↓ | Previous or next cut or beat |
| S | Split the clip here |
| Delete, R | Cut what you picked, or put it back |
| I, O | Start or end the clip here |
| Ctrl Z, Ctrl Shift Z | Undo, redo (⌘ on a Mac) |
| N | Write a note at this moment |

Drag the edge of a clip on the waveform to move a cut. Everything saves as you go.

## What is in here

```
raw/  references/  B-roll/     your footage, only ever read
videos/<name>/                 one folder per video or ad: cut list, storyboard, notes, finished files
.claude/skills/videoedit/      the workflow Claude follows, with the player and the renderer
.claude/skills/codevideostyle/ the look new videos start from
.claude/commands/              the /video-edit command
```

`videos/demo` and `videos/speech-tips` are examples. Their recordings in `raw/` show a drawn presenter with a computer voice. Delete all four when you don't need them.

## Your files stay yours

- Your originals are never changed. Every trim is a list of cut points in a separate file, and photos are cropped in a copy.
- Transcribing, cutting and rendering happen on your computer.
- Recordings, photos, references and B-roll are kept out of git. **The text about each video is not**: `videos/<name>/` holds the full transcript, including what was cut, or the text of an ad. If this repository is public, make it private before you push your own videos (on GitHub: Settings → General → Change visibility), or don't push them.

## Keep your look

When you like how a video turned out, Claude offers to save its fonts, colours, motion and captions as `codevideostyle`. From then on every new video here starts from them.

## Made with

[HyperFrames](https://github.com/heygen-com/hyperframes), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [FFmpeg](https://ffmpeg.org), [Playwright](https://playwright.dev), [Pillow](https://python-pillow.github.io) and [GSAP](https://gsap.com). The typefaces Big Shoulders, Schibsted Grotesk and Barlow are under the SIL Open Font License. `raw/test-clip.mp4` is the public-domain sample from [auto-editor](https://github.com/WyattBlue/auto-editor).
