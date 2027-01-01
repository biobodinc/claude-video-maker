# Ads from pictures and text

An ad starts from a folder of pictures and a few words. Nobody talks in it, so there is no rough cut: the person approves the storyboard, and then the finished ad. Showing it, waiting, notes and keeping a look work as in [SKILL.md](../SKILL.md); this page is about what is different.

1. [What they give you](#what-they-give-you)
2. [Start](#start)
3. [The plan](#the-plan)
4. [What makes an ad work](#what-makes-an-ad-work)
5. [The kinds](#the-kinds)
6. [Options](#options)
7. [Only their words](#only-their-words)
8. [Length and music](#length-and-music)
9. [The look](#the-look)
10. [A scene of your own](#a-scene-of-your-own)
11. [Before they see it](#before-they-see-it)
12. [Changes](#changes)
13. [What it can't do](#what-it-cant-do)

## What they give you

| | Where | When it is missing |
|---|---|---|
| Pictures | A folder in `raw/`, such as `raw/spring-sale/` | Nothing to make an ad from: ask for them, and stop. Two or three are enough. |
| Words | A text file beside the pictures, or their message | Ask what the ad should say: what it is, why someone would want it, where to get it. |
| Logo | The picture with “logo” in its name, or the one they name | The closing card shows the name in type. |
| Music | A sound file beside the pictures | The ad is silent. Say so, and ask once whether they have a piece they may use. |
| Length | Their message | Take 15 seconds and say that you did. |

Pictures can be JPEG, PNG, WebP, HEIC, AVIF, TIFF, GIF, BMP or SVG. `ve.py ad` names every file it can't use. Words in a Word, RTF or PDF file: read them yourself and give them with `--text`, unchanged. A logo that only comes as a PDF or a design file: ask for a PNG or SVG. If they send pictures in the chat, save each one to `raw/<name>/` as it came. From then on that folder is theirs, like everything in `raw/`.

If there is a recording of someone talking as well, make the video from the recording and use the pictures as B-roll.

## Start

```bash
ve.py ad --length 15                                     # the one folder of pictures in raw/ that has no ad yet
ve.py ad spring-sale --title "Northfold" --length 15     # a certain folder, with its title
ve.py ad spring-sale --text "Their words, exactly as they wrote them."
ve.py ad more-photos tune.mp3 --name spring-sale         # add something later
```

It prints their words, every picture with its size and how it was made (`photo`, `cut out`, `on plain #ffffff`), the logo and the music, and puts all pictures on one sheet, `work/pictures-1.jpg`. **Look at that sheet before you plan.** A name like IMG_2041 says nothing, and what is in the pictures decides what the ad can be. `ve.py beats spring-sale` prints the same again; with `--json` it gives a first plan to fill in.

## The plan

```json
{
  "beats": [
    {"visual": {"kind": "photo", "file": "street.jpg", "text": "Tees that *outlast the trend*."},
     "why": "Opens on someone wearing one, with the promise on top."},
    {"visual": {"kind": "product", "file": "tee-navy.jpg", "text": "Heavy cotton, 240 g", "note": "Printed in small runs."},
     "why": "The reason to believe it, beside the shirt itself."},
    {"visual": {"kind": "photos", "files": ["tee-navy.jpg", "tee-rust.png", "tee-cream.png"], "text": "Navy, rust and cream."},
     "why": "All three colours in two seconds."},
    {"visual": {"kind": "price", "file": "tee-rust.png", "price": "€29", "was": "€39", "note": "Until Sunday."},
     "why": "The offer, beside the shirt it is for."},
    {"visual": {"kind": "end", "text": "Order at", "address": "northfold.example"},
     "why": "Where to go, long enough to type it."}
  ]
}
```

- Beats play in the order they are written. `file` is the name of one of their pictures, or part of it when that fits only one.
- `*Stars*` mark the phrase that gets the accent colour.
- `why` is one sentence for the person, shown under the still.
- Next to `beats` a plan may hold `length`, `music`, `style` (only what differs) and `formats` (`["long", "short"]`; leave one out to make only the other).

```bash
ve.py board spring-sale --plan plan.json       # the whole ad; a beat that still shows the same thing keeps its ID and its clips
ve.py board spring-sale --change change.json   # only the beats named by "id"; a new beat says where it goes: "after": "b3", or "" for the start
ve.py board spring-sale --drop b4
```

## What makes an ad work

- **The first frame decides.** It is the thumbnail, and most people scroll on within a second. Open on the best picture and the promise; the first beat always starts with its words in place.
- **What it is, why they would want it, the offer, where to get it.** One of these per beat, in about that order.
- **Few words, large.** Three to seven on a beat. About 2 or 3 beats for 6 seconds, 5 to 7 for 15, 9 to 12 for 30.
- **It has to work without sound.** Most ads are watched on mute.
- **Vary.** Avoid the same kind twice in a row, or the same picture twice in the same crop. Keep the full field of accent colour for one moment.
- **Leave the closing card up**, 2.5 seconds or more, with one thing to do and one address.
- **Follow the reference** if there is one: `ve.py reference spring-sale "file.mp4"` gives its pace and its colours. Take the rhythm, not the content, and never another brand's look.

## The kinds

| Kind | On screen | Fields (**needed**) |
|---|---|---|
| `photo` | One picture over the whole frame, with a line on strips of colour so it can be read on any photo. A product on a plain colour, or one that is cut out, stands whole on its colour. | **`file`**, `text`, `note`, `at` (`top`, `bottom`), `on`, `move` |
| `product` | Type beside the picture at 16:9, above it at 9:16 | **`file`**, **`text`**, `note`, `tag` (a price, or a word like “New”), `side` (`left`, `right`), `field` |
| `photos` | Two to six pictures, one after another over the whole frame, or together with `"how": "grid"`. Two products can overlap with `"how": "pair"`, which shows both larger. | **`files`**, `text`, `note`, `how`, `on` (cuts), `field` (grid, pair) |
| `title` | Only type, as large as it goes | **`text`**, `note`, `field` |
| `list` | One to six short points, one after another | **`items`**, `text` (a heading), `note`, `file`, `side`, `field` |
| `price` | The price as large as it goes, the old one struck out | **`price`**, `was`, `text`, `note`, `file`, `side`, `field` |
| `end` | The closing card: logo or name, what to do, where. It stays until the last frame. | `text`, `address`, `note`, `logo` (another picture, or `false`), `name`, `file`, `field` |
| `custom` | [A page of your own](#a-scene-of-your-own) | **`page`**, **`moves`**, `called`, `file` or `files`, `still` |

## Options

- `field` is the colour the type stands on, `on` the colour of the strips and `behind` the colour a cut-out stands on: `ground`, `ink`, `accent`, `support`, or one like `#0b5d3b`. An ink that can be read on it is chosen for you.
- `focus` is `[x, y]`, the point that has to stay in view when a photo is cropped. The default is a little above the middle, where heads are. The tall shape shows only a strip of a wide photo, so this often needs setting there.
- `fit` is `fill` (cropped to fill its room) or `whole`. Photos fill; cut-outs and products on a plain colour are shown whole. When the point is something on the product, such as a print or a label, `"fit": "fill"` brings it close.
- In a `pair` the second product stands in front of the first, as large as both can be without covering what is printed on it. A product on a plain colour is cut out for this. When its outline is too faint for that, the two stand side by side and the board says so.
- Empty space around a product is trimmed, so it doesn't come out small in a photo with a wide margin. The sheet shows what is left, and `focus` counts on that.
- `move` is `in`, `out`, `left`, `right`, `pan` or `none`. Left out, wide photos pan and the others take turns moving in and out.
- `enter: "cut"` has everything in place from the first frame.
- `seconds` next to `visual` fixes how long a beat lasts; `null` lets go of it again.
- `needs` instead of `file` says which picture still has to be made, in words a photographer could work from: `"needs": "Someone wearing the navy tee outside"`. The board shows that beat as “Picture needed”. They can approve the storyboard like that, but nothing is rendered until the picture is there.

## Only their words

An ad makes promises in the person's name. Use their words: shorten a sentence, take one part of it, set it in capitals, but don't add a claim, number, price, deadline, review or offer they didn't give you, and don't convert or round one. The board compares everything on screen with what they wrote and points out the rest, to you and to them: `Not from your text: “Why these”. Check that it is true and wanted.` If a beat needs words they didn't give, leave the remark there and ask about it in your message.

In a page of your own, list words that its script writes under `"says"`, so they are checked as well.

## Length and music

With a length, the ad lasts exactly that long and the time is shared out by how much there is to read and to see. Without one (`"length": null`) every beat gets the time it needs. When the board says that it moves fast, or that a beat has a lot to read, take words or beats away.

The only sound file beside the pictures is used from its beginning. It is brought to −14 LUFS, as YouTube plays it, and fades out at the end; its speed and pitch stay as they are. `music` in a plan is `true` for the piece that is there, `false` for silence, or a certain piece from a certain second: `{"file": "tune.mp3", "start": 12.5}`. The fade takes 1.2 seconds; `"fade": 0.3` makes it shorter, and `"fade": 0` keeps the ending of a piece that was cut to length already.

- Start where the piece gets going, not on its quiet intro. If too little is left after `start`, the board says when the music would stop.
- Ask whether they may use the piece in an ad. A song they can stream usually isn't cleared for that, and a library that is free for creators often wants a licence for a company's own ads. Tell them which credit it asks for.

### Cuts on the beat

Say how fast the music is, start it on one of its beats, and make every scene a whole number of beats long. At 122 beats a minute, four of them last 4 × 60 / 122 = 1.967213 s:

```json
{"length": null, "music": {"file": "tune.wav", "start": 0, "bpm": 122},
 "beats": [{"id": "b1", "seconds": 1.967213}, {"id": "b2", "seconds": 1.967213, "visual": {"enter": "cut"}}]}
```

- `"enter": "cut"` has the whole picture there on the beat. A scene that sweeps in starts on it and arrives later.
- Inside a scene, the second product of a pair joins on the next beat, and the pictures of a grid, or those that take turns, come on beats. After a hard cut, a headline's stressed words take their colour on the next beat too.
- The board says which scenes start between two beats.
- `bpm` is theirs to know or yours to find: on the page of the piece, or by measuring the distance between its drum hits. Check it at the end of the ad too, where a small error has added up.

## The look

A new ad starts from the saved `codevideostyle`, or from the built-in look. A shop has colours and type of its own, so put those in the plan's `style`, where they count for this ad only; the format is in [visuals.md](visuals.md#the-look). Take them from the logo, the website or what the person tells you, and say what you took. The board warns when a pair of colours is hard to read.

Headlines are set in capitals, so a name with a spelling of its own, like “SunsetTees”, loses it on the closing card. Use their logo there, or turn the capitals off: `"style": {"fonts": {"headline": {"caps": false}}}`. Every kind is drawn for both. Without capitals the type also sits better next to a product whose own print is in small letters.

If they want to keep a brand's look for later ads, offer to save it as in step 7 of SKILL.md, and say that it replaces the look their other videos start from.

## A scene of your own

When no kind shows it, write a page fragment into `videos/spring-sale/`, as in [visuals.md](visuals.md#a-scene-of-your-own); the same rules hold. Nobody is on screen underneath, so the page starts with its own field of colour. Pictures are numbered in the order the plan names them; a cut-out works best, because a product on white brings its white along.

```json
{"visual": {"kind": "custom", "page": "turn.html", "called": "The swing", "file": "tee-cream.png", "moves": "The shirt swings into place and settles."}}
```

```html
<div class="fill on-accent"></div>
<div class="fill" id="shirt"><img src="assets/1" alt="" style="position:absolute;inset:18%;width:64%;height:64%;object-fit:contain"></div>
<script>
  tl.fromTo("#shirt", { rotation: -14 }, { rotation: 0, duration: BEAT.seconds * 0.8, ease: "elastic.out(1, 0.4)" }, 0);
</script>
```

- `BEAT` has `seconds`, `format`, `width`, `height`, `safe` and `pictures` (`[{src, width, height, clear, ground}]`).
- Next to the movements in visuals.md there are `come(".mask > span", at)` (lines of type, there from the first frame when `at` is 0), `strips("#line", at)`, `land(el, at)`, `slam(el, at)`, `hit(el, at, seconds)`, `unveil(el, [x, y, width, height], side, at)` and `turns(".picture", [0, 0.5, 1])`. `headline("#box", text, {width, height, most})` breaks a line where it reads best, and `fit("#row", {width, height, most})` sizes one line.
- Have something on screen from the very first frame, or the cut before it flashes empty.

## Before they see it

Look at every still in `videos/spring-sale/work/board/`, the tall ones first.

- Would you stop at the first one? Does it say what this is?
- Is the part of the photo that matters in view in both shapes? Any head or product cut off?
- Can every line be read at arm's length on a phone, in the time it has?
- Is every price, date, name and address exactly as they wrote it?
- `ve.py check spring-sale` lets HyperFrames measure what an app would cover, what doesn't fit and what is hard to read.

Then read the remarks the board prints. Fix what you can; tell them about the rest, such as a photo that is too small to be sharp.

## Changes

A change needs a new approval unless a note of theirs asked for it (`--for-note`), as for any video. What is rendered again:

| Change | Rendered |
|---|---|
| A beat's words, picture or colours | That beat. More words also get it more time, and in an ad of a fixed length the others give some up, so those too |
| A beat added or dropped | In an ad of a fixed length all of them, because the time is shared out again. Otherwise only the new one |
| Another order | The beat that now opens the ad and the one that used to, and any that end up a frame longer or shorter |
| A picture replaced under the same name in `raw/` | Every beat that shows it. The storyboard's stills are drawn again as well: show them |
| Music, its start, loudness | Nothing. The files are only joined again. With another `bpm`, the scenes that follow the beat |
| Colours, fonts, motion | Everything |

## What it can't do

Say so when it matters, and don't promise it:

- Only 16:9 and 9:16. Square and 4:5 aren't possible yet.
- No voice-over, recorded or generated.
- Only still pictures. A moving clip can't be part of an ad.
- It doesn't generate pictures. It cuts a product out of a plain colour, but not out of a real scene.
- It doesn't hear how fast a piece of music is. With the `bpm` it can cut on the beat.
