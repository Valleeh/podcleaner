# PodClean v2

Removes advertising from podcast episodes. Serves a rewritten RSS feed whose enclosure
URLs point back here, and produces the ad-free audio when one is downloaded.

**Current phase: MVP.** Read `README.md` first. It is the product as a listener meets
it — the URLs, what comes back, what the audio is guaranteed to be, and what it
deliberately does not do — and **nothing in it names a module, a function or a
constant**. That is the point: it stays true across a refactor, and it is checkable
without reading the source. Where a constant needs a justification, that justification
lives next to the constant in the code, not in a document that has to be kept in step.

`docs/requirements.md` is the same promises with every number taken out, numbered, one
line per thing a black-box test can assert, each naming the test that asserts it. Write
tests against that, not against the README's prose.

`docs/contract.md` is the only document that names things: the facts a port has to match
and no listener can see — which models, which endpoints, the words sent to them, what is
written on disk, and the constants that carry a policy. The Go server was built from it
and the suite alone, without reading the Elixir it replaced.

## Where things are

    podclean/         the server, Go, one package per thing it does
                      internal/source is where episodes come from: a new kind of place is a
                      package there and a line in main, and nothing after it changes
    tests/            the suite, Python, which knows the server only over HTTP
    tools/            verify and health, which measure the deployed thing from outside,
                      and eval, which measures a change before it is deployed

The server was Python, then Elixir, and is Go since 2026-09-18; the suite did not change
across either move, which is the evidence that it really is black-box. Two consequences
worth knowing before you go looking for them: the cut is MP3 frames left out rather than
an ffmpeg re-encode, so nothing on the way of a podcast shells out (a YouTube video does:
yt-dlp and ffmpeg, both only in `internal/source/youtube`); and the store key changed with
the Elixir, so episodes produced before 2026-09-13 are not found and are simply produced
again on first play. Go inherited that key unchanged, so nothing moved on 2026-09-18.

## The one rule

Never remove real content. A missed advertisement is an annoyance. A sentence clipped
mid-word is destructive and the listener cannot recover it. When a cut edge is uncertain,
choose rather more advertisement than less (so some seconds of advertisement at the beginning of the ad and at the end is tolerable, and even good because i can better see if it was really advertisement that was clipped). This rule outranks every other goal, including
in the MVP.

## Commands

There is no `python` and no `make` on this host. Use `./run`.

    ./run verify <feed> <guid>   # THE acceptance measure: ad seconds removed, programme
                                 # frames lost, by frame walk against the publisher master
    ./run eval [case ...]        # THE measure of a prompt or model change, before deploying:
                                 # the real server and the real model, 3 runs per case, over
                                 # var/eval/cases/ (episodes whose ads are labelled). A case
                                 # passes with no programme cut and no labelled ad left in.
                                 # Each new bad episode becomes a case (--add, from the
                                 # heard.json the live server keeps; no audio, nothing heard
                                 # again); a change ships only when every case passes, not
                                 # just the newest. A few cents.
    ./run health     # is the deployed thing actually working: process, code==HEAD,
                     # public route, feed rewrite, last verdict
    ./run test       # THE suite: the routes end to end on an episode it builds itself
                     # (73 min of silence at a real one's timings), ~45 s, Docker.
                     # Imports nothing from the server; it knows it only as a process on
                     # a port. PODCLEAN_SERVER_CMD=... runs it against an implementation
                     # in any other language -- which is how the server came to be Elixir
                     # and then Go, and the suite did not change either time. The contract
                     # is the docstring of tests/integration/support.py.
    ./run build      # build the image the server runs in. The binary is compiled into
                     # it, so every .go edit -- and every regenerated cut cue,
                     # podclean/internal/mp3/cue/*.mp3, which it embeds -- needs this
                     # before a restart; ./run health tells you which of the two you are
                     # missing.
    ./run serve      # run the server, in that image, on the host's network
    ./run save       # green suite, then stage everything

An unknown command exits 2 rather than printing the usage banner and succeeding.
GitHub Actions runs `./run test` on every pull request and on master
(`.github/workflows/test.yml`): same command, a venv built to sit where `./run` looks for
it, and two images — the server's, via `./run build`, and an ffmpeg for the suite alone,
built from Debian 12 because that is the ffmpeg this host runs. The pin is about the
ruler, not about memory: the suite encodes the episode it plays and decodes what came
back, and another ffmpeg can lay those frames out differently, so CI would be measuring a
file this host would never have made. Every test
runs there and nothing skips. `./run verify` and `./run eval` stay host-only: they are
the two things that need commercial episodes.
`./run whisper`, `./run labels`, `./run ads` and `./run record` no longer exist: local
whisper.cpp transcription was deleted (one paid API request now), and the hand-labelled
ad-scoring suite was deleted because `./run verify` measures the same thing exactly,
against the publisher's own master, with no labels to maintain. Labels came back with
`./run eval` on 2026-10-14: Megaphone has no clean master, and a change tuned on the
latest episode alone (the one-pass switch, tuned on SOLVED) cut 3 min of Hacks On Tap.
`./run mutate` and `mutations.tsv` went on 2026-09-12, at the owner's call: the gate
checked that the tests could fail, but nobody could read it, and an unreadable gate is
one nobody will keep honest. Do not rebuild it.

## Host limits

4 GB RAM; Caddy, Vikunja and Portainer hold the rest.
There is no `ffmpeg`, `ffprobe` or `python` on `PATH`; ffmpeg runs only inside the
`podclean-ffmpeg:ci` Docker image (on this host a second tag of the legacy
`whisper-cpp:local`, which is the Debian 12 ffmpeg CI builds). The **suite** runs
it, to build the episode it plays and to measure what came back; `PODCLEAN_TEST_FFMPEG_IMAGE`
points it elsewhere. The server's own image has an ffmpeg for YouTube videos alone: it cuts by leaving whole MP3 frames out, in
process, and puts in the tone that marks each cut from frames it embeds. Those were
made once with the same image by `podclean/internal/mp3/cue/make.sh`, run by hand. One heavy job at a time; three background jobs were already killed here for
memory.

## Never commit

`var/` (the served episodes under `var/episodes/`, 823 MB of commercial audio under
`var/fixtures/`, and old measurement output) and `.secret.json`.
The OpenRouter token lives in `.secret.json` under `openrouter-token`.

## How to work here

- Simplicity wins! Use Abstractions, one layer should be responsible for one thing. The business logic should be decoupled from the low-level logic as much as possible. Build useful classes, types, functions that nicely work together. I think the pipeline pattern makes sense here.
- Do not build for cases that have not happened.
- Commit at every green test run. Small commits on a branch are cheap.
- Delegate broad searches to a subagent so its hits never enter the main context.
- Change files with Edit, not with shell scripts that pipe whole files through the context.
- Batch independent tool calls into one response.
- Clean up after every step: delete what the step made unnecessary, then commit.

## How a change is made

1. **No unit tests while the MVP phase lasts.** The internals are going to be
   refactored, and a test naming an internal function has to be rewritten when
   they move -- so it pins the shape of today's code rather than what a listener gets.
   Everything is proven through the four routes in `tests/integration/`, against local
   servers standing in for the origin and the two paid endpoints. A test only if it would
   have caught this bug.
2. Work test-driven. so on every change. first check if this change touches an existent Test. If not create a Test that verifies the correct behavior. It should first run red. then change the implementation, then it should run green. At MVP phase i expect only integration tests to be created or changed. focus on simple meaningful tests not many complex
3. **`./run test` green**, then commit and PR.

**When you catch yourself** adding a test that pins a literal value in both directions,
or writing a paragraph of document where a line of `docs/requirements.md` would do: stop.
That is the failure mode this project has had three times. A requirement earns its number
by being one thing a black-box test can assert, with no number in its text.

`gh` is authenticated on this host (as `Valleeh`) and pushing over SSH works.

## Agent skills

### Issue tracker

GitHub Issues on `Valleeh/podcleaner`, via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `CONTEXT.md` and `docs/adr/` at the repo root, created as needed. See `docs/agents/domain.md`.
