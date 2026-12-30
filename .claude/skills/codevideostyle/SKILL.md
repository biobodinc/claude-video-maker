---
name: codevideostyle
description: The saved look for videos made in this project, with its fonts, colours, motion and captions. Use it whenever a video, title, caption, thumbnail or other on-screen graphic is made or restyled here, even if nobody mentions a style. The videoedit skill picks it up by itself for every new storyboard.
---

# codevideostyle: Desk

Saved 2026-12-30 from `videos/demo`.

| | |
|---|---|
| Headlines | Big Shoulders Display, weight 900, capitals |
| Text and captions | Schibsted Grotesk, weight 700 |
| Colours | ground `#171715`, ink `#f4f2ea`, accent `#ff5631`, accent ink `#1c0a05`, support `#ffce3a` |
| Motion | Things enter in 0.5 s and leave in 0.28 s, with `power3.out`. A cut inside a shot punches in 1.14×, and held shots creep in by 4%. |
| Captions | On the 9:16 video: up to 4 words at a time, outlined, with the word being said in the support colour. |

## Using it

- **A new video with videoedit**: nothing to do. New storyboards start from `style.json` next to this file.
- **A video that already has a storyboard**: `python3 .claude/skills/videoedit/ve.py style use <video>`. Its storyboard then needs approving again, because every still changes.
- **Any other graphic**: read `style.json` for the exact values and take the font files from `fonts/`. Their licence goes wherever they go.

## Changing it

Restyle a video through its storyboard plan (`"style": {…}`), look at the stills, and when the person likes it save again with
`python3 .claude/skills/videoedit/ve.py style save <video> --said "their words"`. Videos that are already made keep their own copy of the style they were made with.
