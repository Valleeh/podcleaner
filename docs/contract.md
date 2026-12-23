# What a port must match

`README.md` is what a listener can check and `docs/requirements.md` is that as
assertions. This document is the rest: the facts a re-implementation has to match and no
listener can see — which third parties it talks to, the exact words it says to them, what
it writes on disk, and the constants that carry a policy. The suite proves almost none of
it: its stub answers whatever it is asked and looks at no file the server writes, so a
port that got every identifier, header and layout below wrong could still pass
`./run test`. It has been used for exactly that once: a port built from these documents
and the suite passed without its author reading the server it replaced.

The values are here; the reason a value is what it is lives next to it in the code, which
is the only place that cannot drift from it. Each section names its home under
`podclean/`.

## Configuration

Everything is an environment variable, read at use, no configuration file. `internal/config`.

| variable | default | what it is |
|---|---|---|
| `PODCLEANER_HOST` | `0.0.0.0` | address to listen on |
| `PODCLEANER_PORT` | `8080` | port to listen on |
| `PODCLEANER_BASE_URL` | `http://127.0.0.1:$PODCLEANER_PORT` | what it calls itself in the links it writes into a feed |
| `PODCLEANER_STORE_ROOT` | `var/episodes` under the working directory; the image sets `/var/lib/podclean`, a volume, and `./run serve` sets `$PWD/var/episodes` | one directory per episode below this |
| `PODCLEANER_LLM_BASE_URL` | `https://openrouter.ai/api/v1` | OpenAI-shaped; `/chat/completions` is appended |
| `PODCLEANER_TRANSCRIBE_BASE_URL` | `https://openrouter.ai/api/v1` | OpenAI-shaped; `/audio/transcriptions` is appended |
| `PODCLEANER_LLM_API_KEY` | empty | bearer token for **both** of the above |
| `PODCLEANER_LLM_SPEC` | `qwen/qwen3.7-flash` | which model or models classify |
| `PODCLEANER_TRANSCRIBE_MAX_BYTES` | `16777216` (16 MiB) | largest body sent to the transcriber |
| `PODCLEANER_YOUTUBE_URL` | `https://www.youtube.com` | where YouTube's feeds are read |
| `PODCLEANER_SPONSORBLOCK_URL` | `https://sponsor.ajay.app` | `/api/skipSegments/<hash prefix>` is appended |
| `PODCLEANER_YTDLP` | `yt-dlp` | the program that looks up a channel and downloads a video |
| `PODCLEANER_PARENT_PID` | unset | if set, halt when `/proc/<pid>` disappears — how `./run serve` dies with its `docker run` |

`./run serve` reads the token out of `.secret.json` under `openrouter-token` when the
environment has none.

## What it asks of other people

`internal/outside` speaks HTTP and to the two paid endpoints; what is asked of the place an
episode comes from is its source's business: `internal/source/publisher` for a podcast,
`internal/source/youtube` for a YouTube address. Nothing paid retries: a second ask is a
second bill. Only HTTP 200 is a
success; anything else is a failure carrying `<url> answered <status>: ` and the first
200 bytes of the body. From the publisher that is a 502 to the listener. From a paid
endpoint, once the audio is in hand, it is a `failed` verdict with that text in `error`,
and the listener is served the publisher's own audio with a 200.

**The publisher's audio.** First the master: `GET` the enclosure URL as a plain client (no
user-agent set) and `HEAD` it with `user-agent: AntennaPod/3.6.0`, 600 s, body not
decoded. Publishers who stitch advertising in serve the ad-free master to plain clients
and the stitched copy to podcatchers, reusing the master's frames byte for byte. The plain
copy is used when it parses as audio, is no larger than the `Content-Length` the `HEAD`
answered, and at least 0.8 of it (`publisher.leastMaster`: a smaller copy is a trailer or a
preview, not the episode without its spots). Otherwise — no length, a failed fetch, not
audio, out of that band — the episode is fetched again with `user-agent:
AntennaPod/3.6.0`, which is what was fetched before 2026-10-10. `./run verify` re-fetches
both and recognises a cut made from the master by its `source_sha256`.

**The publisher's feed.** `GET`, 120 s, *without* the podcatcher user-agent: the document
is the same for every client.

**The publisher's chapter marks**, where the feed named any: `GET`, default headers,
expecting `{"chapters": [{"startTime": <seconds>, "title": <string>}]}`. Anything else,
or any failure, is silently no hint — a courtesy, never a dependency.

**YouTube**, for a feed address on `youtube.com`, `www.` or `m.youtube.com`:

* `yt-dlp -J --flat-playlist -I 1 <address>`, once per address and server life: the channel's
  id, name and square picture. A channel is then read as the playlist `UULF` + its id without
  `UC` (YouTube's own list of its ordinary videos), its `/streams` tab as `UULV` + the same, an
  address with `list=` as that playlist.
* `GET $PODCLEANER_YOUTUBE_URL/feeds/videos.xml?playlist_id=<it>` on every refresh: fifteen
  videos, original titles (yt-dlp's come back translated). An RSS document is written from it,
  enclosure the watch page, guid the video id, and goes through the same link rewriting as a
  publisher's. Asked up to five times, 0.3 s apart; then `yt-dlp -J --flat-playlist -I 1:15` with
  `youtubetab:approximate_date` on `/playlist?list=<it>` lists them, and what the feed said
  earlier about a video goes before what yt-dlp says.
* `yt-dlp -f "ba[ext=m4a]/ba" --write-info-json <watch page>` on first play, a second time if it
  fails: YouTube answers one in some dozen with a 403. Then `ffmpeg` to MP3, 44.1 kHz stereo,
  128 kbps, no bit reservoir, no Xing frame, no tag. The language is the audio track's own.
* `GET $PODCLEANER_SPONSORBLOCK_URL/api/skipSegments/<first 4 hex characters of
  sha256(video id)>?category=sponsor`: what viewers marked, handed to the model as a hint under
  `Viewers marked these stretches as paid advertising.` Any failure is no hint.
* The storyboard sheets a chapter's stills are on, and one frame per chosen picture, by
  `ffmpeg -ss` on the video's address (at most 720 lines).

**Chapter pictures.** `internal/picture`. A publisher's file has them in its ID3 tag (`CHAP`
with an `APIC` inside; v2.3 or 2.4): the one shown for more than half of a chapter is
carried over when the episode is cut. For a video, up to six stills from each chapter, none
from a removed stretch, go to `qwen/qwen3.7-flash` in one `POST
$PODCLEANER_LLM_BASE_URL/chat/completions` for the whole episode, shaped as below but with a
list of `text` and `image_url` (data URI) parts as the user message; it answers
`{"pictures": [{"chapter": int, "picture": int}]}`, both counted from 1, 0 for none. Any
failure is an episode without pictures.

**Transcription.** `POST $PODCLEANER_TRANSCRIBE_BASE_URL/audio/transcriptions`, bearer
auth, 900 s, `multipart/form-data`:

| field | value |
|---|---|
| `file` | the audio, filename `episode.mp3`, content type `audio/mpeg` |
| `model` | `openai/whisper-large-v3-turbo` for the episode's pieces, `x-ai/grok-stt-1.0` for its holes |
| `response_format` | `verbose_json` |
| `timestamp_granularities[]` | `segment` **and** `word`, sent twice |
| `language` | the first two letters of the feed channel's `<language>`, lowercased; absent when the feed names none |

Both granularities are required. The reply must carry top-level `segments` (each with
`start`, `end`, `text`) and `words` (each with `start`, `end`, `word`); a reply with only
segments is rejected. Segments become the numbered cues the model answers about; the
words are what a cut's start is placed on.

**Classification.** `POST $PODCLEANER_LLM_BASE_URL/chat/completions`, bearer auth, 900 s,
JSON body: `model`, `messages`, `temperature: 0`, `response_format: {"type":
"json_object"}`, `reasoning: {"max_tokens": 4000}`. Nothing else is sent — no `max_tokens`
on the answer; the reply's `usage` block is
not read or logged, so what an episode's transcription and its model calls each cost is
not on record. `messages` is the system prompt and one user message of up to three parts,
separated by blank lines and each absent with its separator when empty: the publisher's
chapter marks under the line `The publisher's own chapter marks for this episode, as a
starting point. They may be wrong and they do not say where the advertising is:` as one
`m:ss title` per mark; the screening models' findings under their header (below); and the
whole rendered transcript — nothing chunks it, and the model's context window is the only
limit past the episode-length cap. Read back `choices[0].message.content`, strip a ``` or
```json fence if the model wrapped one round it, parse as JSON, and require a `segments`
list. Anything else is an unreadable reply: the same question is asked once more, and a
second unreadable reply is not a decision about the audio either — `verdict.json` is written with `state: failed` and the error, nothing
else is, and the next play asks again.

## The cascade

`internal/classify`. `$PODCLEANER_LLM_SPEC` is `cascade:screen[+screen]>verifier`, or a
bare model id for one pass. Every screening model reads the transcript, with the
publisher's marks; their segments are then listed to the verifier as
`cues <a>-<b> (<category>): <reason>` under

    A first pass reported these; verify each and add any it missed:

and only the verifier's answer is used. The verifier reads the episode twice (`classify.readings`) and the segments of both readings are placed; the chapters are the first reading's, and an unreadable reading is asked once more and then dropped. A screen that fails or answers rubbish is dropped
silently — it can only ever have added candidates.

## The prompt

`internal/classify/prompt.go`. It is the only place the boundary rules are stated, and
the model's obedience to them is what the one rule rests on, so a port carries it over
word for word. For a port that cannot, what it must contain:

* the transcript's format, `[cue] m:ss text`, one line per cue, and that it may be German;
* the answer schema below, and "answer with the JSON object only";
* that the model names the show and its regular hosts first, in the answer, and the
  voices of every segment, because `self_promo` is decided by them: asked only whether a
  plug is "theirs", the model reads it from the speaker's side, and another show's host
  trailing their own show is filed as `self_promo` and left in. The names it gets right;
  the comparison is the server's (below);
* the six categories — `sponsor_read`, `host_endorsement`, `cross_promo`, `self_promo`,
  `credits`, `clip` — each defined, because only the first three are ever cut. `self_promo` has
  to name anything the same people make, another podcast they publish included, or the
  model files the hosts' own second show under `cross_promo` and it is cut; and it has
  to stop there -- only what these hosts say is theirs, and a regional spot the publisher
  inserted, in another language and with no announcer, is `sponsor_read`, or the model
  files it under `self_promo` at 0.6 and it is left in; and a trailer for any other show,
  on the same network too, is `cross_promo`, or the network's pre-roll trailers stay in.
  `clip` is a clip the hosts play in order to talk about it -- a campaign ad above all.
  Told only that such clips are programme, the model still reports them, as `cross_promo`,
  with a reason that says they are programme, and they are cut; a category of their own
  that is never cut takes the report harmlessly;
* the German words a break announces itself with — `Werbung`, `Anzeige`, `präsentiert
  von`, `und jetzt zurück zur Sendung` — next to the English ones, because the episodes
  this is measured on are German;
* **cue numbers, never timestamps**;
* boundaries tight, from the break's first cue to its last, never the host's lead-in and
  never on into the programme after it; that the cut ends where `end_cue` ends; and that
  a break can be one cue, or part of one;
* `first_words` copied **exactly**, three to six words, taken from within
  `start_cue`..`end_cue` because the quote is searched only in the words of the cues the
  segment names, and the break's own words even where a cue holds the end of the host's
  sentence too. This is a mechanical check and has to be stated as one — a count, the
  consequence, and a worked example of a one-word quote thrown away. Stated as a
  preference it is ignored and most of the model's correct answers are wasted;
* **where advertising hides**, and that it very often follows the hosts' goodbye: a
  model that stops reading at the sign-off reports no post-roll;
* stacked ads are separate segments; hand-off and return phrases belong to the break;
* confidence is an honest estimate that the run is promotional *and* its boundaries
  right;
* 4 to 20 chapters over the editorial content, titled in the episode's language, under
  60 characters, never inside a run reported as promotional.

How well a prompt does this is measured by `./run eval`, over episodes whose advertising
is labelled, several runs each. Rules that were tried and made it worse are recorded next
to the prompt so that nobody adds them back.

The answer, one JSON object:

    {"show": string, "hosts": [string],
     "segments": [{"start_cue": int, "end_cue": int, "category": string,
                   "confidence": number 0-1, "voices": [string], "reason": string,
                   "first_words": string, "last_words": string}],
     "chapters": [{"cue": int, "title": string}]}

`internal/classify`, `settleWhosePlug`: a `self_promo` segment none of whose `voices` is
one of the `hosts` is filed as `cross_promo`, and so cut. A name is its words of three
letters or more, lowercased, and two names are the same person when they share one --
"Murphy" is "Mike Murphy". A segment naming no voices, or a reply naming no hosts, keeps
the model's category: what cannot be told stays in. Both lists are read leniently, a
single string as one name and anything else as nobody, so a malformed one never costs the
reading. `show` is read by the model and by nothing else.

## Sending an episode up in pieces

`internal/mp3`, `File.Pieces`. A full episode is several times the transcriber's limit.
It is split on whole MP3 frame boundaries into pieces of at most
`PODCLEANER_TRANSCRIBE_MAX_BYTES`, each transcribed on its own; the cues that come back
are shifted by the piece's start time and **renumbered continuously from 1 across all
pieces**. The renumbering is load-bearing: a break is placed by looking its cues up by
number. No overlap is added between pieces: a garbled word at a boundary can only make a
quote unfindable, which leaves an ad in. 16 MiB against the endpoint's 25: one of the
providers the endpoint routes to refuses a 24 MiB piece (413), and a refused piece costs
the whole episode. A piece is its frames concatenated and nothing else: the bytes a splice
leaves between two frames stay behind, because sent along they stop the transcriber at
the splice.

Then every **hole** is sent up once more, to the hole model: a stretch of at least the constant below,
including before the first word and after the last, with no word of any duration in it —
what a segment claims to span does not count. It goes as the frames starting inside it,
split the same way. Its cues and words are shifted by its own start and the whole
transcript is put in time order before it is numbered. What the earlier replies said
inside a hole the later reply filled gives way to it: their zero-length words there, both
ends included, are dropped (they are the lost words parked at its far end, and would
otherwise be there twice), and a cue of theirs that starts inside the hole starts at the
hole's end instead. A hole whose request fails or comes back empty stays a hole and is
not an error.

## Cues, and how a break is placed on them

`internal/transcript`, `internal/plan`.

* One cue per transcription segment, numbered from 1, with the segment's own start and
  end. Each word is attached to the last cue that had started by the word's own start.
* **The last cue, and only the last cue, is extended to where its words end** when that is
  later than the segment's own end, capped at the length of the audio; it is never
  shortened. A transcription reply does not agree with itself: its segments stop while
  the words timed inside them keep going. At the end of the file that is a post-roll the
  last segment stopped short of, and a cut ending at the segment's stated end would leave
  most of it in. In the middle it is the aligner having dropped a stretch of speech and
  parked the words after it at the far end of the hole — programme, unmentioned by any
  cue — so every other cue ends exactly where the transcriber said. A word with no
  duration is never followed, and if the length of the audio is unknown the last cue
  does not grow: a missing bound must not resolve towards cutting.
* The model sees `[<number>] <m:ss> <text>` per line, minutes unpadded, seconds to two
  digits.
* A segment is considered only if its category is one of the three that are cut and its
  confidence is at least the threshold below.
* Both cue numbers must exist and be in order. An invented number refuses the segment
  outright rather than narrowing it: the cut runs to the end of the last cue named, and a
  number clamped to the last cue there is would run it to the end of the episode.
* **The start is placed on the quoted first words**, matched against the words of the
  named cues: compared as bare letters and digits, case folded, everything else stripped,
  Unicode-aware so that umlauts are letters. A transcript word with no letter or digit in
  it is dropped from the sequence first, so a quote matches across standalone
  punctuation. The quote's letters and the words' letters are compared run together,
  starting and ending on a word boundary, so "80,000" in the quote matches the words
  `80` `,000`. At most six tokens of the quote are used, from the front. Found, the first
  matched word's start is the break's start; found more than once, the last place it is
  found is used, which removes the least. A place whose first word has no duration is not
  a place, and is passed over. Not found, the first token is dropped and it is tried
  again, down to three tokens — every retry moving the start later, never earlier. Fewer
  than three tokens is refused.
* A quote found at several places starts at the last of them, except that the whole quote
  found at the opening of the first named cue starts there.
* **The end is where the break's quoted last words end**: the last place they are found
  in the last named cue (at least 6 letters), otherwise among all the named cues (at least
  12 letters, worn down from the end, every retry moving the end earlier); and never later
  than the end the cue holding that word gives itself. Last words found nowhere refuse the
  segment.
* A break whose end is not after its start — a first word stamped past the last cue's
  end — is refused; so is one shorter than two margins.
* A cut runs from the start plus one margin to the end less one margin. Cuts are then
  sorted, overlapping ones merged, and the whole plan judged.

## The constants that carry a policy

| value | where | what it decides |
|---|---|---|
| 1.5 s | `plan.margin` | kept inside each edge of a break |
| 6 / 3 | `plan.maxTokens` / `plan.minTokens` | how much of a quote is matched on, and how short it may wear down to |
| 0.5 | `plan.minConfidence` | below this the model's segment is ignored |
| 600 s | `plan.longestBreak` | a single cut longer than this refuses the whole plan |
| 10 s | `episode.shortestHole` | a stretch with no words at least this long is transcribed again |
| 0.2 | `plan.mostOfAnEpisode` | cuts totalling more than this share of the episode refuse the whole plan |
| 3 s | `mp3.minimumSeconds` | fewer seconds of parsable frames and the publisher's reply is not audio |
| `sponsor_read`, `host_endorsement`, `cross_promo` | `plan.cuttable` | the only categories ever cut |

A plan's outcome is one of four states, written into `verdict.json`: `cut` (at least one
candidate was placed; a refused sibling is recorded in `error`), `clean` (nothing the
model proposed was a cuttable category at or above the confidence threshold — `proposed`
may still be non-empty), `refused` (every such candidate was refused, or the plan as a
whole was not believable), `failed` (a stage did not finish). Only `failed` is retried on the next play.

## The cut itself

`internal/mp3`. Nothing is re-encoded and nothing is shelled out to. (A video was encoded
once, by its source, before it got here.)

* The file is walked as MPEG 1/2/2.5 Layer III frames, each `{offset, length, seconds}`.
  A sync word is only trusted when the frame it predicts is followed by another parsable
  header, or by the end of the file.
* A leading ID3v2 tag is skipped by its syncsafe size, plus 10 more bytes when the footer
  flag is set. A first frame containing `Xing` or `Info` is dropped: its counts would
  describe the file before the cut.
* A frame is removed when **its start** lies in a cut, half open at the end. So a cut
  lands on a frame edge — 26 ms at 44.1 kHz — and everything served is the publisher's
  own bytes but the cue and the chapter tag. A replay is byte-identical by construction.
* **The cue** (`cue.go`, `cue/make.sh`): once per cut, before the first frame whose start
  lies at or after the cut's start (after the last frame for a cut that starts later), a
  run of embedded frames: a double beep at 880 Hz, two 0.12 s beeps 0.06 s apart, at
  -26 dBFS peak with 20 ms ramps -- about -29 LUFS, some 12 LU under the episodes it
  marks -- encoded at 32 kbps with libmp3lame, no bit reservoir, no ID3, no Xing. One
  file per (MPEG version, sample rate, mono or not) — 44.1/48/32 kHz stereo and 44.1 kHz
  mono, MPEG 1 — chosen by the format most of the episode's frames are in (not the
  first frame's: a spot stitched in at the front may be encoded differently); none
  matching, the cut has no cue and the log says so. Each cue frame's bitrate index is
  rewritten to the one most of those frames say and its padding bit cleared, so a
  constant-bitrate episode stays one; a cue is never written below its own 32 kbps. The
  bytes that adds are **0xFF, never zero**: the publisher's frame after the cue reads up
  to 511 bytes back into them through the bit reservoir, and zeros decode as the loudest
  Huffman values (cracks up to 20 dB over full scale after most cues on 96 kbps
  episodes), where 0xFF decodes as silence and cannot pass for a header (bitrate index
  15). Its length is its frames': 13 at 44.1 kHz, 0.3396 s.
* The served timeline (`internal/timeline`) moves every later moment by the cue once per
  cut before it, as well as earlier by the audio removed: the chapter marks, the
  transcript and the ID3 chapter tag are on it. `verdict.json` (`removed`,
  `removed_seconds`) and `heard.json` stay on the publisher's timeline.
* The duration of the episode is the sum of the frame durations, not anything a header
  claims. Whether a reply is audio at all is the same question: the bytes must parse as
  at least the minimum above of MP3 frames, or it is not an episode however it describes
  itself.

## What it writes on disk

`internal/store`. One directory per (feed, episode):

    $PODCLEANER_STORE_ROOT/<first 32 hex characters of sha256(trim(feed) <> 0x00 <> trim(guid))>

The NUL byte between the two is what stops a feed URL ending in an episode id from
colliding with another pair. `tools/verify.py` derives the same key independently, so a
port that changes it silently breaks the one tool that can prove the one rule.

| file | written | what it is |
|---|---|---|
| `source.json` | when a feed names the episode | `{"url": <publisher enclosure>, "feed": <feed url>, "chapters_url": <publisher's marks or null>, "language": <two letters, absent when the feed names none>}`. Its presence is what makes an episode playable: no `source.json`, 404, and nothing goes out. |
| `audio.mp3` | first play | when cut: the ID3 chapter tag (only if there are marks), then the kept frames with the cue's frames before the first kept frame at or after each cut's start (see the cue, above) — the publisher's own tag, Xing/Info frame and any bytes between frames are gone. Otherwise the publisher's bytes exactly as fetched. A video's audio always starts with the chapter tag. A chapter's `CHAP` frame holds its `TIT2` and, where it has a picture, an `APIC` of type 0 described as `Chapter Image`. |
| `chapters.json` | first play | the marks on the served timeline |
| `transcript.vtt` | first play | the transcript on the served timeline |
| `heard.json` | first play, whenever the transcript was finished, first | the transcript the models and the cutter had, on the publisher's timeline: `{"duration_seconds", "cues": [{"cue", "start", "end", "text", "words": [{"start", "end", "text"}]}]}`, `cue` numbered as the model was shown it. For reading back what the model was asked about, and for labelling an episode for `./run eval`, without paying for it to be heard again. |
| `verdict.json` | first play, always, last | what was decided |

Every file is written to `<name>.tmp` and renamed, so a reader sees it whole or not at
all. What was heard first, then audio, documents, and the verdict last — a verdict is the
record that the work finished. When the state is `failed`, no audio is written, so the
next play retries; `heard.json` is there too if the failure came after the transcript. A failure after the audio was in hand (transcription, classification) serves the
publisher's own bytes meanwhile, out of memory; a failed fetch, or a reply that is not
audio, is answered 502.

`verdict.json` carries `schema` (`"podclean.verdict/1"`), `state`, `error` (the refusals
joined with `; `, on a `cut` verdict too), `model_spec` (the configured spec, whether or
not a model answered), `proposed` as `[{start_cue, end_cue, category, confidence}]`,
`proposed_count`, `cues`, `duration_seconds`, `removed_seconds`, `removed` as
`[[start, end], ...]`, `chapters` as `[[at, title], ...]` on the served timeline (cues and all, unlike `removed`), and `source_sha256` over the
bytes that were fetched — what `./run verify` uses to notice that the publisher has
re-stitched the episode since, in which case it refuses to compare. Every seconds value is
rounded to three decimals.

One heavy job at a time: production is taken under a global lock, and a second play of
the same episode waits for the first rather than paying again.

## What it serves

`internal/web`. Four routes, everything else 404 `not here`. Every route answers 400 when
a parameter it needs is missing or blank.

| | |
|---|---|
| `GET /rss?feed=` | 200 `application/rss+xml`; 502 with the publisher's failure text |
| `GET /podcast?feed=&guid=` | 200 `audio/mpeg`, **no charset**; 206 with `content-range` for a range; 404 for an episode no feed has named; 502 if the publisher failed. A `user-agent` containing `Overcast Transcription Service` (`web.transcriptionCrawlers`) never starts the pipeline: the produced audio if there is one, otherwise 302 to the publisher's enclosure as the feed named it |
| `GET /chapters?feed=&guid=` | 200 `application/json+chapters`; 404 until the document exists |
| `GET /transcript?feed=&guid=` | 200 `text/vtt`; 404 likewise |

`HEAD` is answered as the `GET` would be, without a body — a podcatcher asks it before it
queues a download, and a 404 leaves the episode stuck at "waiting to download" forever.
The audio reply carries `accept-ranges: bytes`; the feed and the two documents ignore a
range and are always whole. One range is understood, in all three forms (`a-b`, `a-`,
`-n`); several ranges, an unparsable one, or one starting past the end are answered with
the whole file. Every request is logged as `from=<address> agent=<user-agent> <METHOD>
<URI> status=<n> bytes=<written> range=<the Range header as sent>`.

Two error bodies are worth keeping recognisable because they answer the question a
reader has: `unknown episode: no feed fetched by this server has named it`, and `not
produced yet: written when the episode is first played`.

## The formats it writes

**`chapters.json`** — the podcast namespace's own format, `{"version": "1.2.0",
"chapters": [{"startTime": <seconds, float>, "title": <string>}]}`. Seconds, not
milliseconds.

**`transcript.vtt`** — `WEBVTT`, then one block per cue with text, numbered from 1 on the
served timeline, `HH:MM:SS.mmm --> HH:MM:SS.mmm`.

**In the audio itself** — an ID3v2.4 tag ahead of the frames, holding one `CTOC` (element
id `toc`, top-level and ordered, listing every chapter id) and one `CHAP` per mark
(element id `ch1`, `ch2`, …, start and end in milliseconds as 32-bit big-endian, both
byte offsets `0xFFFFFFFF`, one embedded `TIT2` with a UTF-8 encoding byte). All frame
sizes syncsafe. The last chapter ends at the cut episode's own duration. Written only for
an episode that was actually cut and has at least one mark — with none there is no tag at
all; every other episode keeps whatever the publisher's own file carried. It exists
because Overcast displays chapter marks from the file and ignores the feed's link, and
Apple Podcasts reads the file first.

**Both timelines** are the same arithmetic in one place (`internal/timeline`), so the two
cannot disagree: every time is moved earlier by exactly the audio removed before it, and
later by the cue each of those cuts left in its place. A
transcript line that overlaps a cut at all is dropped whole rather than trimmed, and a
chapter mark whose moment was removed — inside a cut, which is the break less its
margins, not merely inside the break the model reported — is dropped rather than moved to
the join.

## Rewriting a feed

`internal/feed`. The document is **never parsed and re-serialised** — that is what makes
"nothing else changed" true byte for byte, CDATA, entities and whitespace included. The
only edits are made by regex, inside `<item>` elements:

* the `url` attribute of `<enclosure>` becomes `<base>/podcast?feed=…&amp;guid=…`;
* where the feed declares `https://podcastindex.org/namespace/1.0` under any prefix, the
  first chapters element and the first transcript element of that prefix in the item are
  repointed the same way, url and type, or one is inserted immediately before `</item>`
  if the publisher had none, typed `application/json+chapters` and `text/vtt`; any further
  ones are left as the publisher wrote them. No namespace declared, no document links;
* the query is URL-encoded and its separator written `&amp;`, because it is going into XML;
* the guid is the raw text between its tags, CDATA markers stripped and trimmed, entities
  left as written.

An item with no guid, no enclosure, or a guid that another item in the same feed also
carries is left exactly as the publisher wrote it. A feed in which no item at all can be
bound is answered 502.

## The tools outside the server

`tools/verify.py` is the acceptance measure and the only thing that can prove the one
rule. It fetches the publisher's enclosure twice — with the podcatcher user-agent, which
is the stitched file this server cut, and with a plain client's, which is the ad-free
master — walks the two frame by frame to recover the inserted breaks exactly, and checks
the intervals `verdict.json` says were removed against them. The served file itself is not
fetched: what is proven is the plan. It refuses to answer when `source_sha256` says the
publisher has re-stitched since, and when the two fetches are the same bytes there is
nothing to measure and it says so.

`tools/health.py` knows the `./run serve` deployment: it checks that its `docker run` is
running, that the image's `org.podclean.source` label equals a sha256 over
`podclean/**/*.go`, the embedded cue `podclean/**/*.mp3` and `go.mod` — a port in another language has to change that filter or
the check proves nothing — and that a container of that image is up; that the server
answers locally; that the public address, read from that process's environment, answers;
that a feed named on the command line still comes back rewritten (without one the check
is skipped and counted as passed); and that the newest `verdict.json` has a state other
than `failed`. It pins three things no other document states: `/podcast` with no query
answers exactly 400 (how it tells "alive and validating" from "dead"); the public address
answers 400 or 401 (401 being the basic auth in front of it); and `/rss?feed=` answers 200
with `/podcast?` somewhere in the body.

So three programs share these names, and renaming one silently breaks a tool rather than
the server: the store directory, `verdict.json`'s `state`, `removed`, `removed_seconds`
and `source_sha256` (bare lowercase hex, no `sha256:` prefix), `source.json`'s `url`, and
the podcatcher user-agent, which `tools/verify.py` re-fetches with and must equal the
server's.
