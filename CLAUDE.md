# Claude video maker

Recordings go in `raw/`, and so do folders with photos and text for an ad. Finished videos come out in `videos/<name>/out/`. For anything about a video or an ad, use the `videoedit` skill.

## Always

- `raw/`, `references/` and `B-roll/` hold originals. Read them, never change, move or delete anything there.
- Only the person approves a rough cut or a storyboard. Don't record an approval they didn't give, and don't render around a missing one. To try something, copy the project folder and set `VIDEOEDIT_ROOT` to the copy.
- Keep each video's footage, notes and decisions in its own folder.
- Check whether the repository is public before committing a video's folder, and ask: it holds the full transcript, or an ad's text and prices.

## Changing the engine

The code is in `.claude/skills/videoedit/`: `engine/` (Python), `player/` (plain JavaScript, no build step), `scenes/` (what the rendered pages share). A video from a recording and an ad from pictures take the same way through storyboard, player and render; what only ads have is in `engine/ads.py`, `adscenes.py` and `pictures.py`. The rules for cutting exist twice, in `engine/cutlist.py` for Claude and in `player/js/cuts.js` for the player; `test_parity.py` holds them to the same results, so change both.

Run the tests after a change. They work in temporary folders and never touch `videos/`:

```bash
cd .claude/skills/videoedit/tests
for test in takes parity review ads render; do ../../../../.tools/venv/bin/python -B test_$test.py; done
```

`test_render.py` and `test_ads.py` take about two minutes each; the others take seconds.
