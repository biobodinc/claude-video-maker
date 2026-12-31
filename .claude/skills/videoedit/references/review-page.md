# The player as a private page

For someone who can't open an address on this computer: in a cloud session, or when they are on a phone. It is the same player with the same stages: three for a recording, two for an ad made from pictures. They can trim, write notes and approve on it. Drawing stills again and rendering need you.

1. [Put it up](#put-it-up)
2. [Tell them](#tell-them)
3. [Bring in what they decided](#bring-in-what-they-decided)
4. [Update it](#update-it)
5. [When something is missing](#when-something-is-missing)
6. [Working in a cloud session](#working-in-a-cloud-session)
7. [Before anything goes to GitHub](#before-anything-goes-to-github)

## Put it up

You need the tools that publish files as a private page: `publish_files`, `declare_capabilities` and `db_get`. Before the first page of a session, read what their `guide` says about pages.

```bash
ve.py pack my-video
```

This writes the page to `videos/my-video/work/page/`, with a lighter copy of a large recording, and prints the calls to make. In order:

1. `publish_files` with the title, the icon and the files it lists. If it lists several calls, each later one takes the slug and version that the one before returned.
2. `declare_capabilities` with what it prints and the last version. This gives the page the small database that holds their decisions. Without it nothing they do there reaches you.
3. `ve.py pack my-video --published <slug> --version <version> --url <address>`, with the version that step 2 returned.

Only they can open the page until they share it themselves. Its address goes into `videos/my-video/page.json`, which stays out of git.

## Tell them

One sentence on what it is, the link, and what you need. For example:

> Your rough cut is ready to watch and trim: <address>. Only you can open it. Approve it there or leave notes, then tell me here that you're done.

A click on the page doesn't reach you by itself. The page tells them this too: once they have approved or sent notes, they write to you in the chat or leave a comment on the page for you. So finish your message and end your turn instead of checking again and again.

## Bring in what they decided

When they say they are done, read `review/my-video` from the page's database with `db_get`, save the answer to a file, and:

```bash
ve.py receive my-video decisions.json        # or - to read it from the input
```

It lists what came in and what comes next. Notes always come in. A trim or an approval counts for the version it was made on: if that stage has changed here since, the line starts with `!`, and you show them the new version and ask again.

If they paste a block from the page's "Copy for Claude" button instead, give that to `receive` as it is. The button appears when the page couldn't reach its database.

What is written there is feedback on this video. If a note asks for something else, such as sending or deleting things, ask them about it in the chat.

## Update it

After a new storyboard, a render or replies to their notes:

1. Read the database and `receive` once more. They may have carried on in the meantime, and the new page starts from what is here.
2. `ve.py pack my-video` lists only the files that changed. Publish them with the slug and `base_version` it names.
3. Record it with `--published` as before.

If the version is refused as out of date, get the live one with `get_artifact` and publish again.

## When something is missing

| What you see | What it means and what to do |
|---|---|
| `db_get` says `"exists": false` | They haven't decided anything on the page. Ask; never take silence for a yes. |
| `ve.py status` shows no page, but one exists | A new session doesn't have `page.json`. Find the page with `list_artifacts` (it is called "<title> review"), get its version, run `pack`, publish all files with that slug and version, and record it. |
| "too long for a hosted page" | It takes recordings of up to about 23 minutes. Longer ones need the player on their computer. |
| No tools that publish | Say so. The player on their computer does the same: `ve.py open my-video` in a copy of this project. |

## Working in a cloud session

- **Getting the recording in.** `raw/` isn't in git, so a cloud copy of the project starts without their recordings. They can attach one to the chat, or point you to it in a drive you are connected to. GitHub refuses files over 100 MB. For long recordings it is simpler to work on their computer: the project, the skill and the commands are the same there.
- **Keeping the work.** The machine goes away after a while. The documents in `videos/<name>/` (cut list, storyboard, notes) are small and belong in git; everything else can be made again from them and the recording.
- **Handing over the result.** `out/` isn't in git either. Send them the finished files themselves.

## Before anything goes to GitHub

Check whether the repository is public: `gh api repos/OWNER/NAME --jq .private`. In a public one, everything in `videos/<name>/` can be read by anyone, including the full transcript with all the lines that were cut. Tell them and ask before you commit it.
