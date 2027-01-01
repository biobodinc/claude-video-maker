# Planning the pictures

1. [The plan](#the-plan)
2. [Choosing a visual](#choosing-a-visual)
3. [The kinds](#the-kinds)
4. [Options every kind takes](#options-every-kind-takes)
5. [Type on screen](#type-on-screen)
6. [Footage that has to be found](#footage-that-has-to-be-found)
7. [The look](#the-look)
8. [A scene of your own](#a-scene-of-your-own)
9. [Before they see it](#before-they-see-it)

## The plan

`ve.py beats my-video` prints the suggested beats with word IDs (`--json` gives them as a plan to fill in). Write yours to a file:

```json
{
  "beats": [
    {"at": "w5",  "visual": {"kind": "title", "text": "Most people edit *backwards*", "enter": "cut"},
     "why": "The hook opens on a face and its claim, so the first frame already says what this is about."},
    {"at": "w39", "visual": {"kind": "broll", "needs": "Close-up of a camera on a tripod, about 2 seconds", "file": "camera.mp4"},
     "why": "Showing the camera makes the point quicker than saying it."},
    {"at": "w55", "visual": {"kind": "list", "title": "Do it in this order", "numbered": true, "items": [
       {"text": "Cut the dead air", "at": "w55"}, {"text": "Keep the last good take", "at": "w64"}]},
     "why": "The steps build up as they are named and stay long enough to copy down."}
  ]
}
```

- `at` is the word a beat opens on. The beat lasts until the next one opens. Inside a visual, `at` is the word something should land on; it has to be a word of that beat.
- `why` is one sentence for the person, shown under the still. Say what the picture does for the viewer.
- Next to `beats` a plan may hold `style` (only what differs, see [The look](#the-look)), `formats` (`["long", "short"]`; leave one out to make only the other) and `face`.
- `face` is where the speaker's face is: `[x, y, height]`, each as a share of the recorded picture, such as `[0.5, 0.42, 0.36]`. It is guessed from what moves. Every crop, zoom and headline is placed around it, so check it on the first still. If the speaker moves, a single visual can have its own `face`.

```bash
ve.py board my-video --plan plan.json       # the whole board; a beat that opens on the same word keeps its ID and its rendered clips
ve.py board my-video --change change.json   # only the beats named in the file, by "id" or by "at"
ve.py board my-video --drop b4              # the beat before it takes over its words
```

## Choosing a visual

- **Let the picture carry what words can't.** A number, a comparison, a thing you can point at, steps to remember. When the words are enough, `talk` is the right answer: a face holds attention, and graphics count for more when there are fewer of them.
- **Open on the face and the claim**, there from the first frame (`"enter": "cut"`). That frame is also the thumbnail, and most people decide within a second or two.
- **One idea per beat**, about 2 to 6 seconds. Start a beat where a thought starts, not in the middle of one. Two short sentences that belong together can share a beat; a long one can be split at a clause.
- **Take the pace from the reference.** `ve.py reference` prints how long its shots last and how many it has in the opening seconds. Aim for the same rhythm, not the same shots.
- **Vary.** Avoid the same kind twice in a row, come back to the face at least every ten seconds or so, and keep the full field of accent colour for the one moment that matters most.
- **Land things on the word that names them**, using `at`. A list that appears all at once is read ahead of the voice.
- **Both shapes come from one plan.** A phrase that is comfortable at 16:9 can be crowded at 9:16, so judge the tall still first.

- **A recording filmed upright** stands in the middle at 16:9, with a blurred copy of the picture around it. Both sides are free there, so headlines, labels and splits work well.

Someone who only wants the cut, without graphics, gets one `talk` beat per paragraph with `"push": "none"`, and `"style": {"motion": {"punch": 1, "push": 0}}` if they don't want any zoom either.

## The kinds

| Kind | On screen at 16:9 | On screen at 9:16 | Fields (**needed**) |
|---|---|---|---|
| `talk` | The speaker, full frame, with a slow push | The same, cropped around the face | `zoom` (1 to about 1.3), `push` (`in`, `out`, `none`), `label`, `at` |
| `title` | A headline on strips beside the speaker | The speaker glides down and the headline opens above | **`text`**, `at`, `zoom`, `over` |
| `title` with `over` | A field of colour covers the picture and the headline fills it | The same | `over`: `accent` or `ground` |
| `words` | The spoken sentence itself, filling the frame, each word lighting up as it is said | The same | `stress` (word IDs to colour), `over` |
| `list` | The speaker glides to one side; items land beside them | The speaker glides down; items land above | **`items`** `[{"text", "at"}]`, `title`, `numbered`, `side` (`right`, `left`), `zoom` |
| `stat` | A number runs up, with its label under it | The same, above the speaker | **`number`**, **`label`**, `prefix`, `suffix`, `from`, `at`, `over` |
| `compare` | Two bars, one above the other | The same, above the speaker | **`left`** and **`right`** `{"name", "text", "value", "at"}` |
| `lower` | A name strip runs in from the left edge | The same, higher up | **`name`**, `role`, `at`, `zoom` |
| `broll` | Other footage or a picture, full frame, while the voice goes on | The same | **`needs`**, `file`, `start`, `move`, `fit`, `media_focus`, `label`, `at` |
| `split` | The speaker and other footage side by side | Footage above, speaker below | **`needs`**, `file`, `start`, `side`, `move`, `fit`, `media_focus`, `at`, `zoom` |
| `custom` | Your own page over the speaker | The same | **`page`**, **`moves`**, `called`, `still`, `zoom` |

Good to know:

- `words` suits one strong sentence of up to about twelve words. Everything the speaker says in that beat is on screen, so it has to be worth reading.
- `list` holds up to about five items. Each earlier item dims when the next one lands. An item whose words are all trimmed away leaves the list by itself.
- `stat` counts to `number` in a little over a second and then holds. Write the unit in `prefix` or `suffix`: `{"number": 20, "suffix": " min"}`.
- `compare` draws the bars to scale when both sides have a `value`. Without values both bars are full width, which is right for two words and wrong for two amounts.
- `label` is a small line on a strip just above the captions. Two to four words.
- Type on strips (`title`, `lower`, `label`) runs out again just before the next beat. In the last beat it stays, because players stop on the last frame.

## Options every kind takes

| | |
|---|---|
| `"enter": "cut"` | Everything is in place from the first frame, instead of arriving. For the hook, and after a hard change of subject. |
| `"captions": true` or `false` | Captions for this beat, whatever the look says. By default they are on at 9:16, except in the kinds that already put the point in type (`title`, `words`, `list`, `stat`, `compare`). |
| `"face": [x, y, height]` | Where the face is in this beat, if the speaker moved. |

## Type on screen

- `*Stars*` stress words: they get the accent colour or a block of it. One stress per headline.
- `|` forces a line break. Otherwise lines are balanced by themselves.
- Type is set as large as its room allows, so **shorter is bigger**. Two to five words for a headline, two to four for a list item. If the board says a line "comes out small", cut words; don't look for a smaller size.
- Write what the viewer should remember, not a transcript of the sentence: for "and then a two hour edit takes about twenty minutes", `20 min`.
- Numbers as digits. No full stop after a headline.

## Footage that has to be found

`needs` is written for whoever has to film or find it: subject, framing, length, and orientation if it matters. "Hands typing on a laptop, from above, 3 seconds" can be filmed; "something about productivity" can't.

Until the file exists the board marks the beat as missing footage, and the person can approve the storyboard anyway. A render then shows the speaker in that beat and says so. Once the file is in `B-roll/` under the name in `file`, the still is redrawn and only that beat is rendered again.

- `file` is the name in `B-roll/`, or part of it when that fits only one file. Videos and pictures both work. Their own sound is not used.
- `start` is the second to start from. If too little is left, the last frame is held, and the board warns about it.
- `media_focus` is `[x, y]`, the point that has to stay in view when the picture is cropped. The middle is the default; for the tall shape this often needs setting.
- `"fit": "contain"` shows the whole picture without cropping, for screenshots and slides.
- `move`: `in`, `out`, `left`, `right` or `none`.

Look through `B-roll/` before you ask for anything: what is needed may already be there.

## The look

A new storyboard starts from the saved `codevideostyle` if there is one, otherwise from the built-in look (`ve.py style show`). Put only what differs in the plan:

```json
{"style": {
  "name": "Studio",
  "colours": {"ground": "#10131a", "ink": "#f5f3ee", "accent": "#3b6cff", "accent_ink": "#ffffff", "support": "#ffd166"},
  "motion": {"enter": 0.4, "leave": 0.25, "ease": "power3.out", "punch": 1.12, "push": 0.03},
  "captions": {"long": false, "short": true, "words": 4, "size": 1, "look": "outline", "caps": false, "highlight": true},
  "sound": {"level": -14}
}}
```

- **Colours**: `ground` is the field graphics sit on, `ink` the type on it. `accent` is for what matters, with `accent_ink` as the type on it. `support` marks the word being said and small titles. The board warns about pairs that are hard to read.
- **Fonts**: `ve.py font "Archivo Black" --weight 400` fetches any open-licensed family on fontsource.org and prints the lines to put under `"fonts": {"headline": …}` or `"text"`. Add `"caps": true` for capitals.
- **Motion**: seconds to arrive and leave; `punch` is the step closer at a cut inside a beat, which makes a jump cut look meant; `push` is the slow creep on a held shot.
- **Captions**: on or off per shape, words at a time, `size` (0.7 to 1.5 times the usual), and `look`: `outline`, `box` or `plain`.
- **Sound**: the loudness the voice is brought to, in LUFS. −14 is what YouTube plays at; `null` leaves it as recorded. A voice with very sharp peaks may end up to a decibel or two quieter, because holding the peaks down any further would be heard. It belongs to the recording, so it is not saved with the look.

If the reference is close in style, take its colours and type into account and tell the person what you took. `ve.py style card my-video` draws the whole look on one picture.

## A scene of your own

When none of the kinds shows it, write a page fragment into `videos/my-video/`, such as `path.html`, and use it:

```json
{"at": "w94", "visual": {"kind": "custom", "page": "path.html", "captions": false, "still": 2.2,
                         "moves": "A line runs from idea to finished video, and a dot lands on each step as you name it."}}
```

`moves` is the sentence the person reads on the board, and `called` the name above it, so that they can say which scene they mean. `still` is the second at which the still is taken. The speaker is on screen underneath, full frame (filmed upright and shown at 16:9: the middle 864 px). One fragment serves both shapes, so place things by `BEAT.safe`:

```html
<style>
  #panel { left: 0; bottom: 0; width: 100% }
  #track { height: 14px; background: var(--ink); transform-origin: left }
  .stop  { width: 56px; height: 56px; border-radius: 50%; background: var(--accent) }
</style>
<div class="at on-ground" id="panel"></div>
<div class="at" id="track"></div>
<script>
  const [x, y, width, height] = BEAT.safe, line = y + height - 90;
  document.querySelector("#panel").style.height = `${BEAT.height - line + 160}px`;
  Object.assign(document.querySelector("#track").style, { left: `${x}px`, top: `${line}px`, width: `${width}px` });
  wipe("#panel", 0, "bottom");
  grow("#track", 0.35, BEAT.seconds - 0.9);
  BEAT.words.filter((word) => word.text.length > 3).slice(0, 4).forEach((word, i, all) => {
    const stop = document.querySelector("#root").appendChild(document.createElement("div"));
    stop.className = "at stop";
    stop.style.cssText = `left:${x + (width - 56) * (all.length > 1 ? i / (all.length - 1) : 0)}px;top:${line - 21}px`;
    pop(stop, word.start);
  });
</script>
```

**What a fragment has**

- `BEAT`: `seconds`, `format` (`"long"` or `"short"`), `width`, `height`, `safe` (`[x, y, width, height]`, clear of what the apps draw on top) and `words` (`[{id, text, start, end}]`, in seconds from the start of the beat).
- `tl`, the one GSAP timeline of the page. Everything that moves sits on it at an absolute second.
- Movements, all with the time as their second value: `wipe(el, at, side)`, `unwipe(el, at, side)`, `rise(el, at)`, `pop(el, at)`, `grow(el, at, seconds, "scaleX" | "scaleY")`, `show(el, at)`, `dim(el, at)`, `slide(el, from, to, at, seconds)`.
- `setType("#box", "Text with a *stress*", {width, height, most: 200})` sets type as large as its box allows; `rise("#box .mask > span", at)` then brings it up line by line, and `stress("#box .em", at)` colours the stressed words.
- Classes: `at` (placed absolutely), `fill`, `head` and `text` (the two fonts), `on-ground` and `on-accent` (fields). Colours: `--ground`, `--ink`, `--accent`, `--accent-ink`, `--support`.

**What it must not do**, because each frame is drawn by itself, in any order and by several browsers at once:

- No `Date`, `Math.random`, `setTimeout`, `requestAnimationFrame` or CSS animations. Only the timeline moves things.
- No endless repeats (`repeat: -1`).
- No files or addresses of its own. Inline SVG and data URLs are fine.
- One plain `<script>` tag without attributes, or none.

**Drawing in 3D** works too, with WebGL on a canvas. Without a graphics card a frame can take a second or more, so let every frame be drawn once. The renderer asks for each one three times, twice a thousandth of a second beside it:

```js
let drawn = -1;
const draw = (at) => { const frame = Math.round(at * 60); if (frame !== drawn) { drawn = frame; paint(frame / 60); } };    // 60: the video's frame rate
const clock = { time: 0, get at() { return this.time; }, set at(value) { this.time = value; draw(value); } };
tl.fromTo(clock, { at: 0 }, { at: BEAT.seconds, duration: BEAT.seconds, ease: "none" }, 0);
draw(0);
```

`paint` has to finish before it returns, with everything in the picture a function of the time. Ask for the canvas with `preserveDrawingBuffer: true`, and make it `devicePixelRatio` smaller for the stills, which are drawn several at a time.

Use IDs that are not taken: `field`, `take`, `title`, `label`, `line`, `number` and `cap0` onwards belong to the built-in parts.

## Before they see it

```bash
ve.py check my-video                 # every beat; --beat b7 for one
```

This runs HyperFrames' own checks on the pages the stills came from: does it fit, can it be read, is it clear of the buttons TikTok, Reels and Shorts draw on top. It takes a few seconds per beat. Always run it on a scene you wrote yourself, and after changing colours or fonts.

It can't judge whether a picture is any good, so look at the stills too, the tall ones first.
