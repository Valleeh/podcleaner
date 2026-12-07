"""One listener, one episode, the happy path -- against a faked outside world.

The server is the real thing, started as a real process and spoken to over HTTP.
Everything it would reach *out* to is one local stub that answers from canned data and
counts hits.  The test itself says what the outside world serves -- the feed, the audio,
the transcription API's reply, the model's reply -- and then what the listener gets.

The episode is built for the run, in :mod:`tests.integration.episode`: 73 minutes at the
timings of the real one this suite used to play, four breaks in it, silent.  The model's
reply is written here, naming each break's cues and quoting its first words, and what
that implies follows from `README.md`: a cut begins 1.5 s after the break's first word
and ends 1.5 s before its last cue does, so a break loses that span less two margins, a
short tone takes its place, and the episode loses the four of them together.  The episode declares where the breaks are;
the margin comes from the README; nothing here asks the server what it meant to do.

The only thing left real besides the server is ffmpeg, in Docker: "the file is shorter by
exactly what was removed, less a tone per cut" is a claim about audio, and a faked cutter would make it a claim
about nothing.
"""

from __future__ import annotations

import json
import re

import pytest
import requests

from tests.integration.episode import CUE_SECONDS, MARGIN_SECONDS, cuts, quote, shorter_by
from tests.integration.support import decode_seconds, ffmpeg, model_reply, podclean_server

def test_a_listener_subscribes_and_plays_one_episode(outside, tmp_path, episode, published):
    # What the reply implies: every break but a margin at each end, with a tone in its
    # place, and every chapter earlier by all of that which used to run before it.
    lost = shorter_by(episode.breaks)
    lost_before = {mark.title: shorter_by(episode.breaks, before=mark.start)
                   for mark in episode.chapters}

    wanted = published
    # Room to send the episode in one request, which is what a transcriber that will take
    # the whole thing means: the play below asks it exactly once. The episode that is too
    # big to send whole is its own test, further down, and between them the two cover both
    # ways the audio can go up.
    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(1 << 30)) as podclean:

        # Subscribe: the feed comes back with the audio link pointing here, nothing else touched.
        rss = requests.get(f"{podclean}/rss", params=wanted).text
        assert f"{podclean}/podcast?" in rss
        assert "<title>Oh Canada!</title>" in rss

        # Play: the publisher's audio minus the advertising, a tone where each break was.
        played = requests.get(f"{podclean}/podcast", params=wanted).content
        (tmp_path / "played.mp3").write_bytes(played)
        assert decode_seconds(tmp_path / "played.mp3") == pytest.approx(
            decode_seconds(episode.mp3) - lost, abs=1.0)

        # Play again: the same bytes, and nobody outside is asked anything a second time.
        hits_after_first_play = outside.counts()
        assert requests.get(f"{podclean}/podcast", params=wanted).content == played
        assert outside.counts() == hits_after_first_play
        assert hits_after_first_play["/audio/transcriptions"] == 1
        assert hits_after_first_play["/chat/completions"] == 2  # the episode is read twice

        # A podcatcher asks whether the episode is there, and how big it is, before it
        # queues the download -- so this has to answer the way the download itself would.
        # Answering it 404 leaves the episode sitting at "waiting to download" forever,
        # which is what a real one did.
        head = requests.head(f"{podclean}/podcast", params=wanted)
        assert head.status_code == 200, "a podcatcher checking the episode was told it is not there"
        assert head.headers["Content-Length"] == str(len(played))
        assert head.content == b""

        # Pressing play, and resuming a download that dropped, are both byte ranges. A
        # server that answers one with the whole file makes a phone start an 86 MB episode
        # again from zero every time the connection goes, and tells a player that wants to
        # seek that it cannot.
        part = requests.get(f"{podclean}/podcast", params=wanted, headers={"Range": "bytes=0-99"})
        assert part.status_code == 206, "a range request was answered with the whole episode"
        assert part.headers["Content-Range"] == f"bytes 0-99/{len(played)}"
        assert part.headers["Accept-Ranges"] == "bytes"
        assert part.content == played[:100]

        # The audio is not text and has no encoding; saying it does is a claim about bytes
        # that are not characters.
        assert "charset" not in head.headers["Content-Type"]

        # The two documents describe the audio that was played: every mark and every line
        # moved up by exactly the audio removed before it and back by the tones before it,
        # the advertising lines gone.
        chapters = requests.get(f"{podclean}/chapters", params=wanted).json()["chapters"]
        assert [c["title"] for c in chapters] == [m.title for m in episode.chapters]
        assert [c["startTime"] for c in chapters] == pytest.approx(
            [m.start - lost_before[m.title] for m in episode.chapters], abs=0.05)
        vtt = requests.get(f"{podclean}/transcript", params=wanted).text
        for brand in ("Northwind", "Cloudberry", "Tidewater", "Sandpiper"):
            assert brand not in vtt, f"the served transcript still reads out {brand}"
        assert "largest trading partner is Canada" in vtt


#: What the transcription endpoint will accept in one request, and what the server is told
#: to keep under.  The real endpoint's limit is 25 MB and this episode is about 35 at a
#: podcast's bitrate; these are small enough that it takes eight or nine pieces rather than
#: two, so a join is not a special case that happens once.
TRANSCRIBE_LIMIT = 5 << 20
CHUNK_UNDER = 4 << 20


def test_an_episode_too_big_for_one_transcription_request_is_cut_all_the_same(
        outside, tmp_path, episode, published):
    """The same episode, the same cut, when the transcriber will not take it in one go.

    The endpoint refuses a body over its limit, which is what the real one does -- an hour
    of a talk show at 192 kbps is three and a half times what it accepts.  So the server
    has to send the audio in pieces and put the answers back on one timeline.

    Everything asserted here is asserted in the same terms as the whole-episode play above:
    the length removed, and where every chapter lands.  The chapter marks are what make it
    a test of the arithmetic rather than of the plumbing -- they come from cues in the
    later pieces, so a piece put back at the wrong offset moves them, while a cut that
    merely happened would not.
    """
    outside.serves("/audio/transcriptions", "application/json", episode.transcriber(),
                   refuses_over=TRANSCRIBE_LIMIT)

    lost = shorter_by(episode.breaks)
    lost_before = {mark.title: shorter_by(episode.breaks, before=mark.start)
                   for mark in episode.chapters}

    wanted = published
    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(CHUNK_UNDER)) as podclean:
        requests.get(f"{podclean}/rss", params=wanted)
        played = requests.get(f"{podclean}/podcast", params=wanted).content
        (tmp_path / "played.mp3").write_bytes(played)
        assert decode_seconds(tmp_path / "played.mp3") == pytest.approx(
            decode_seconds(episode.mp3) - lost, abs=1.0)

        chapters = requests.get(f"{podclean}/chapters", params=wanted).json()["chapters"]
        assert [c["title"] for c in chapters] == [m.title for m in episode.chapters]
        assert [c["startTime"] for c in chapters] == pytest.approx(
            [m.start - lost_before[m.title] for m in episode.chapters], abs=0.05)

    # It really did take more than one request: otherwise the limit above was never
    # reached and this test says nothing the play above does not already say.
    assert outside.counts()["/audio/transcriptions"] > 1


def test_an_episode_hours_long_is_cut_all_the_same(outside, tmp_path, episode, published):
    """Some podcasts run four or five hours, and the listener chose to subscribe to them.

    The episode played three times over, back to back: nearly four hours, as long as the
    one this was found on. Its breaks are all in the first third, where the transcript and
    the model put them, so it loses exactly what the episode on its own loses.
    """
    (tmp_path / "episode.mp3").write_bytes(episode.mp3.read_bytes())
    (tmp_path / "parts.txt").write_text("file '/in/episode.mp3'\n" * 3)
    long = tmp_path / "long.mp3"
    ffmpeg(["-f", "concat", "-safe", "0", "-i", "/in/parts.txt", "-c", "copy", "-y"],
           reads=tmp_path / "parts.txt", writes=long)
    outside.serves("/episode.mp3", "audio/mpeg", long.read_bytes())
    outside.serves("/audio/transcriptions", "application/json", episode.transcriber())

    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(1 << 30)) as podclean:
        requests.get(f"{podclean}/rss", params=published)
        played = requests.get(f"{podclean}/podcast", params=published).content
        (tmp_path / "played.mp3").write_bytes(played)
        assert decode_seconds(tmp_path / "played.mp3") == pytest.approx(
            decode_seconds(long) - shorter_by(episode.breaks), abs=1.0)


def played_seconds(outside, tmp_path, published) -> float:
    """Play the episode once, whole-file transcription, and say how long what came back is."""
    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(1 << 30)) as podclean:
        requests.get(f"{podclean}/rss", params=published)
        played = requests.get(f"{podclean}/podcast", params=published).content
    (tmp_path / "played.mp3").write_bytes(played)
    return decode_seconds(tmp_path / "played.mp3")


@pytest.mark.parametrize("early, deaf", [(False, False), (True, False), (False, True)],
                         ids=["clean-hole", "next-cue-stamped-early", "deaf-to-it-twice"])
def test_a_stretch_the_transcriber_skipped_is_asked_for_again(
        outside, tmp_path, episode, published, early, deaf):
    """A real transcriber now and then answers a stretch of speech with nothing at all.

    It happened at the jingle of nearly every break in one episode. Words nobody
    transcribed cannot be quoted, so a break inside such a hole is cut late or not at all.
    Sent the hole again on its own, the transcriber answered about it -- so the server
    asks, and the episode loses every break, the skipped one included, exactly as if
    nothing had been skipped.

    A hole is where no word is, whatever the segments claim: after a German pre-roll the
    next segment said it began seven seconds before its first word did. Those seconds
    are the hole's, and the words that come back for them belong to the break, not to
    the programme cue that claimed them.

    And it is asked of another transcriber. Whisper missed the first half minute of
    nearly every sponsor read in one episode -- spoken over a jingle -- and sent the same
    stretch again, alone or with speech before it, it missed it again.
    """
    outside.serves("/audio/transcriptions", "application/json",
                   episode.transcriber_skipping(episode.breaks[1], early=early, deaf=deaf))
    assert played_seconds(outside, tmp_path, published) == pytest.approx(
        decode_seconds(episode.mp3) - shorter_by(episode.breaks), abs=1.0)
    assert outside.counts()["/audio/transcriptions"] == 2


def test_the_publishers_master_is_cut_where_one_is_served(
        outside, tmp_path, episode, published):
    """The advertising a publisher stitches in for podcatchers is never fetched at all.

    Asked as a plain client, a publisher that stitches spots in serves its master, whose
    every frame is the stitched copy's -- measured: one 3.8 h episode's master was its
    stitched copy without exactly the three German spots, 114.8 s. Here the podcatcher's
    copy opens on twenty seconds the master does not have; the episode is cut from the
    master, so those twenty seconds are not in what is served, and every break is.
    """
    ffmpeg(["-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=44100",
            "-t", "20", "-c:a", "libmp3lame", "-b:a", "64k", "-y"],
           writes=tmp_path / "spot.mp3")
    outside.serves("/episode.mp3", "audio/mpeg",
                   (tmp_path / "spot.mp3").read_bytes() + episode.mp3.read_bytes())
    outside.serves_plain_clients("/episode.mp3", episode.mp3.read_bytes())
    outside.serves("/audio/transcriptions", "application/json", episode.transcriber())
    assert played_seconds(outside, tmp_path, published) == pytest.approx(
        decode_seconds(episode.mp3) - shorter_by(episode.breaks), abs=1.0)


def test_a_master_that_is_not_the_episode_is_not_used(outside, tmp_path, episode, published):
    """What a plain client gets is trusted only when it can be the episode without its spots.

    No larger than the podcatcher's copy, and not so much smaller that a fifth of the
    episode would have been advertising -- a trailer or a preview answered to a plain
    client would otherwise be served for good. Then the podcatcher's copy is fetched,
    as it always was.
    """
    audio = episode.mp3.read_bytes()
    outside.serves_plain_clients("/episode.mp3", audio[:len(audio) // 10])
    assert played_seconds(outside, tmp_path, published) == pytest.approx(
        decode_seconds(episode.mp3) - shorter_by(episode.breaks), abs=1.0)
    assert outside.counts()["/episode.mp3"] == 2


def test_the_model_reads_the_episode_twice_and_every_break_either_finds_is_cut(
        outside, tmp_path, episode, published):
    """One reading misses what another finds.

    Three readings of one 3.7 h transcript missed one, one and two breaks -- different
    ones -- and every pair of them together missed at most one. The model reads the
    episode twice and both readings are cut, each break placed by its own quotes.
    """
    first, rest = episode.breaks[:2], episode.breaks[2:]
    readings = [model_reply([b.as_segment() for b in first]),
                model_reply([b.as_segment() for b in rest])]
    outside.serves("/chat/completions", "application/json",
                   lambda _body: json.dumps(readings.pop(0)).encode("utf-8"))
    assert played_seconds(outside, tmp_path, published) == pytest.approx(
        decode_seconds(episode.mp3) - shorter_by(episode.breaks), abs=1.0)
    assert outside.counts()["/chat/completions"] == 2


def test_a_break_named_one_cue_too_far_ends_with_its_last_words(
        outside, tmp_path, episode, published):
    """The model names the cue after the break too; the break's own last words do not move.

    Measured on a transcript with nothing wrong in it: one break named a cue too far took
    seven seconds of programme, another named fifteen too far took forty-five. The cut
    ends with the cue that holds the break's last words, and never after the last cue named.
    """
    brk = episode.breaks[0]
    outside.serves("/chat/completions", "application/json", model_reply(
        [{**brk.as_segment(), "end_cue": brk.last_cue + 1}]))
    assert played_seconds(outside, tmp_path, published) == pytest.approx(
        decode_seconds(episode.mp3) - shorter_by([brk]), abs=1.0)


def test_a_break_whose_quoted_end_opens_on_a_word_nobody_said_ends_with_its_last_words(
        outside, tmp_path, episode, published):
    """A quoted end with a wrong first word still ends the cut on the break's last words.

    Whisper, told the show is English, heard a German spot's close as German in its word
    timings and half translated in its segment text, and the model quoted the segment:
    "under Documents." where the words say "unter Documents.". Three breaks of one
    episode were refused for that one word and left in.
    """
    brk = episode.breaks[1]
    said = brk.last_words.split()
    outside.serves("/chat/completions", "application/json", model_reply(
        [{**brk.as_segment(), "last_words": " ".join(["under", *said[1:]])}]))
    assert played_seconds(outside, tmp_path, published) == pytest.approx(
        decode_seconds(episode.mp3) - shorter_by([brk]), abs=1.0)


def test_a_spot_played_twice_is_cut_from_its_first_playing(
        outside, tmp_path, episode, published):
    """Named from the cue it opens, a spot played twice is cut from its first word.

    The quote is found twice, but one of the places opens the very cue the model named
    as the start: that is where the break begins. The last spot of one episode played
    twice, and starting at the second playing left twenty seconds of it in.
    """
    brk = episode.breaks[0]
    opens = next(c for c in episode.cues if c.number == brk.first_cue + 2)
    again = next(c for c in episode.cues if c.number == brk.first_cue + 4)
    assert again.number < brk.last_cue
    first_words = " ".join(w.text for w in opens.words[:3])
    reply = json.loads(episode.transcript)
    said = {round(w.start, 3): w2.text for w, w2 in zip(again.words, opens.words[:3])}
    for word in reply["words"]:
        if word["start"] in said:
            word["word"] = f" {said[word['start']]}"
    outside.serves("/audio/transcriptions", "application/json", reply)
    outside.serves("/chat/completions", "application/json", model_reply(
        [{**brk.as_segment(), "start_cue": opens.number, "first_words": first_words}]))
    assert played_seconds(outside, tmp_path, published) == pytest.approx(
        decode_seconds(episode.mp3)
        - ((brk.last_end - MARGIN_SECONDS) - (opens.start + MARGIN_SECONDS)) + CUE_SECONDS, abs=1.0)


def test_only_audio_frames_are_sent_to_the_transcriber(outside, tmp_path, episode, published):
    """Bytes between frames stay behind.

    Where a publisher splices a spot in, a few hundred bytes of broken frame are left
    between two whole ones. Sent along, they stopped the transcriber dead: it billed and
    answered 1512 s of a 2097 s piece and nothing after the splice, ten minutes of
    programme no cue described.
    """
    audio = episode.mp3.read_bytes()
    splice = audio.index(b"\xff\xfb", len(audio) // 2)
    outside.serves("/episode.mp3", "audio/mpeg",
                   audio[:splice] + b"SPLICED-JUNK" * 30 + audio[splice:])
    sent = []
    hear = episode.transcriber()

    def transcribe(body):
        sent.append(body)
        return hear(body)

    outside.serves("/audio/transcriptions", "application/json", transcribe)
    played_seconds(outside, tmp_path, published)
    assert sent and not any(b"SPLICED-JUNK" in body for body in sent)


def test_a_quote_said_twice_in_its_break_is_cut_from_the_later_one(
        outside, tmp_path, episode, published):
    """A spot played twice back to back, named as one break, opens with the same words twice.

    The last one in the episode this was found on did: forty seconds of it, refused whole
    because its quote could be found in two places. Either place is inside what the model
    named; the later one removes less, so that is where the cut starts -- the second
    playing goes, and the first stays in rather than risk a second of anything else.
    """
    brk = episode.breaks[0]
    later = next(c for c in episode.cues if c.number == brk.first_cue + 2)
    assert later.number < brk.last_cue
    reply = json.loads(episode.transcript)
    said = {round(w.start, 3): text
            for w, text in zip(later.words, brk.first_words.split())}
    for word in reply["words"]:
        if word["start"] in said:
            word["word"] = f" {said[word['start']]}"
    outside.serves("/audio/transcriptions", "application/json", reply)
    outside.serves("/chat/completions", "application/json", model_reply([brk.as_segment()]))
    lost = (brk.last_end - MARGIN_SECONDS) - (later.start + MARGIN_SECONDS)

    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(1 << 30)) as podclean:
        requests.get(f"{podclean}/rss", params=published)
        played = requests.get(f"{podclean}/podcast", params=published).content
        (tmp_path / "played.mp3").write_bytes(played)
        assert decode_seconds(tmp_path / "played.mp3") == pytest.approx(
            decode_seconds(episode.mp3) - lost + CUE_SECONDS, abs=1.0)


def test_a_quote_parked_again_with_no_duration_is_not_cut_from(
        outside, tmp_path, episode, published):
    """The same words twice, once spoken and once parked with no length, start at the first.

    Around a stretch it dropped, the transcriber parks the lost words at its far end, all
    stamped with an end equal to their start. Those are not a place in the audio, and the
    last copy of a quote being one of them started a cut twenty seconds into its break.
    """
    brk = episode.breaks[0]
    later = next(c for c in episode.cues if c.number == brk.first_cue + 2)
    reply = json.loads(episode.transcript)
    parked = {round(w.start, 3): text for w, text in zip(later.words, brk.first_words.split())}
    for word in reply["words"]:
        if word["start"] in parked:
            word["word"], word["end"] = f" {parked[word['start']]}", word["start"]
    outside.serves("/audio/transcriptions", "application/json", reply)
    outside.serves("/chat/completions", "application/json", model_reply([brk.as_segment()]))

    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(1 << 30)) as podclean:
        requests.get(f"{podclean}/rss", params=published)
        played = requests.get(f"{podclean}/podcast", params=published).content
        (tmp_path / "played.mp3").write_bytes(played)
        assert decode_seconds(tmp_path / "played.mp3") == pytest.approx(
            decode_seconds(episode.mp3) - shorter_by([brk]), abs=1.0)


def test_a_quote_the_transcriber_split_into_two_words_is_found(
        outside, tmp_path, episode, published):
    """The words a cut is placed on are not always split where the quote is.

    "This episode is sponsored by 80,000 Hours" came back as words ending ``80`` ``,000``
    ``Hours.`` -- one word in the segment and in the model's quote, two in the timings --
    and the break was refused in every run. The letters are the same either way.
    """
    brk = episode.breaks[0]
    reply = json.loads(episode.transcript)
    at = next(i for i, w in enumerate(reply["words"]) if w["start"] == round(brk.start, 3))
    word = reply["words"][at]
    text, middle = word["word"].strip(), (word["start"] + word["end"]) / 2
    reply["words"][at:at + 1] = [
        {"word": f" {text[:len(text) // 2]}", "start": word["start"], "end": middle},
        {"word": f",{text[len(text) // 2:]}", "start": middle, "end": word["end"]}]
    outside.serves("/audio/transcriptions", "application/json", reply)
    outside.serves("/chat/completions", "application/json", model_reply([brk.as_segment()]))

    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(1 << 30)) as podclean:
        requests.get(f"{podclean}/rss", params=published)
        played = requests.get(f"{podclean}/podcast", params=published).content
        (tmp_path / "played.mp3").write_bytes(played)
        assert decode_seconds(tmp_path / "played.mp3") == pytest.approx(
            decode_seconds(episode.mp3) - shorter_by([brk]), abs=1.0)


def test_the_transcriber_is_told_the_language_the_feed_declares(
        outside, tmp_path, episode, published):
    """Left to guess, it guessed from the first thing it heard.

    An English episode that opened on a German advertisement came back with its first
    minutes translated into German, so nothing the hosts said there could be quoted. The
    feed says what language it is in; the transcriber is told.
    """
    outside.serves("/feed.xml", "application/rss+xml", f"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Solved</title><language>en-us</language>
<item><title>Failure</title><guid>{published['guid']}</guid>
<enclosure url="{outside.url}/episode.mp3" type="audio/mpeg"/></item></channel></rss>""")
    sent = []

    def transcribe(body):
        sent.append(body)
        return episode.transcript

    outside.serves("/audio/transcriptions", "application/json", transcribe)
    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(1 << 30)) as podclean:
        requests.get(f"{podclean}/rss", params=published)
        assert requests.get(f"{podclean}/podcast", params=published).status_code == 200
    assert sent and all(b'name="language"\r\n\r\nen\r\n' in body for body in sent)



def stop_segments_early(transcript, drop):
    """A transcription reply whose segments stop before its words do.

    A real one does this: the segments end while the words timed inside them keep going,
    and every one of those trailing words then belongs to the last segment that had
    started. Dropping the last ``drop`` segments and leaving every word alone is that
    artefact exactly -- nothing moves, the description of it just stops early.
    """
    reply = json.loads(transcript)
    reply["segments"] = reply["segments"][:-drop]
    return reply


def test_a_break_at_the_end_is_cut_when_the_transcriber_stops_before_its_words(
        outside, tmp_path, episode, published):
    """Advertising after the goodbye, described by a reply that stops short of it.

    The last cue of a real reply carries every word the transcriber timed after its
    segments ran out -- twenty seconds of them, in the episodes this was found on. A cut
    ends where its last cue ends, so a last cue that ended where the reply said it did
    would stop the cut short of the break's own words and leave most of a post-roll in.
    The last cue, and only the last cue, ends where its words end.
    """
    reply = stop_segments_early(episode.transcript, 2)
    outside.serves("/audio/transcriptions", "application/json", reply)

    ending = [w for cue in episode.cues[-4:] for w in cue.words]
    opens, first = quote(ending)
    segment = {"start_cue": len(reply["segments"]) - 1, "end_cue": len(reply["segments"]),
               "category": "sponsor_read", "confidence": 0.95, "reason": "a post-roll",
               "first_words": opens, "last_words": " ".join(w.text for w in ending[-4:])}
    outside.serves("/chat/completions", "application/json", model_reply([segment]))
    lost = (episode.cues[-1].end - MARGIN_SECONDS) - (first.start + MARGIN_SECONDS)

    wanted = published
    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(1 << 30)) as podclean:
        requests.get(f"{podclean}/rss", params=wanted)
        played = requests.get(f"{podclean}/podcast", params=wanted).content
        (tmp_path / "played.mp3").write_bytes(played)
        assert decode_seconds(tmp_path / "played.mp3") == pytest.approx(
            decode_seconds(episode.mp3) - lost + CUE_SECONDS, abs=1.0), (
            "the break at the end was not cut to its words: the transcriber's last "
            "segment ended before they did")


def test_a_cut_in_the_middle_ends_where_its_cue_does_and_not_where_its_words_were_parked(
        outside, tmp_path, episode, published):
    """The same artefact away from the end of the file means something else entirely.

    When a transcriber's segments stop short in the *middle*, its aligner has dropped a
    stretch of speech and parked the words that follow at the far end of the hole. The cue
    then has words stamped up to half a minute past its own end, and the audio in between
    is programme -- it is programme precisely because nothing transcribed it.

    So a cut ends where the cue's own description of itself ends, never where its parked
    words do: everything a cue said nothing about stays in.
    """
    reply = json.loads(episode.transcript)
    middle = len(reply["segments"]) // 2
    del reply["segments"][middle:middle + 2]
    outside.serves("/audio/transcriptions", "application/json", reply)

    named = [w for cue in episode.cues[middle - 2:middle + 2] for w in cue.words]
    opens, first = quote(named)
    outside.serves("/chat/completions", "application/json", model_reply([
        {"start_cue": middle - 1, "end_cue": middle, "category": "sponsor_read",
         "confidence": 0.95, "reason": "a break ending on a cue whose words are stamped late",
         "first_words": opens,
         "last_words": " ".join(w.text for w in episode.cues[middle - 1].words[-4:])}]))
    lost = (episode.cues[middle - 1].end - MARGIN_SECONDS) - (first.start + MARGIN_SECONDS)

    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(1 << 30)) as podclean:
        requests.get(f"{podclean}/rss", params=published)
        played = requests.get(f"{podclean}/podcast", params=published).content
        (tmp_path / "played.mp3").write_bytes(played)
        assert decode_seconds(tmp_path / "played.mp3") == pytest.approx(
            decode_seconds(episode.mp3) - lost + CUE_SECONDS, abs=1.0), (
            "the cut reached past the cue's own end, into audio no cue described")


@pytest.mark.parametrize("voices, cut", [(["Nora Quint"], True), (["Ann Lee"], False), ([], False)],
                         ids=["somebody else", "a host", "nobody named"])
def test_a_plug_for_somebody_elses_show_is_cut_even_when_called_the_hosts_own(
        outside, tmp_path, episode, published, voices, cut):
    """Whose plug it is turns on who speaks in it, and the model is only trusted to say who.

    Asked whether a plug was the hosts' own, the model judged from the speaker's side: Ina
    Garten trailing her own podcast, Kara Swisher her own tour, came back as the hosts' own
    and stayed in. Who speaks, and who this show's hosts are, it names reliably -- so the
    plug of somebody who is not a host is cut like any other show's trailer, the hosts' own
    plug stays, and a plug nobody is named in stays too: what cannot be told is left in.
    """
    brk = episode.breaks[0]
    segment = {**brk.as_segment(), "category": "self_promo", "voices": voices}
    outside.serves("/chat/completions", "application/json",
                   model_reply([segment], hosts=["Ann Lee", "Tom Berg"]))

    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(1 << 30)) as podclean:
        requests.get(f"{podclean}/rss", params=published)
        played = requests.get(f"{podclean}/podcast", params=published).content
        (tmp_path / "played.mp3").write_bytes(played)
        assert decode_seconds(tmp_path / "played.mp3") == pytest.approx(
            decode_seconds(episode.mp3) - (shorter_by([brk]) if cut else 0), abs=1.0)


def sounding(path) -> list:
    """Every stretch of ``path`` that is not silence, as (start, end) seconds.

    The episode this suite plays is silence, so in what it serves back anything that sounds
    is something the server put there.  A gap shorter than a tenth of a second is not a
    stretch of silence: the tone's own two beeps are one sound.
    """
    report = ffmpeg(["-i", f"/in/{path.name}", "-af", "silencedetect=noise=-60dB:d=0.1",
                     "-f", "null", "-"], reads=path)
    quiet = [float(v) for v in re.findall(r"silence_(?:start|end): (-?[\d.]+)", report)]
    edges = [0.0, *quiet, decode_seconds(path)]
    return [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a > 0.01]


def test_every_cut_is_marked_by_a_tone_heard_there_and_nowhere_else(
        outside, tmp_path, episode, published):
    """The owner listens for the cuts: every one of them is a short double beep.

    Heard where the cut is -- at the join on the served timeline, each earlier by what the
    cuts before it took out and later by the tones before it -- and nowhere else, as long as
    the tone itself.
    """
    joined = cuts(episode.breaks)
    expected, gone = [], 0.0
    for k, (start, end) in enumerate(joined):
        expected.append(start - gone + k * CUE_SECONDS)
        gone += end - start

    with podclean_server(outside, tmp_path,
                         PODCLEANER_TRANSCRIBE_MAX_BYTES=str(1 << 30)) as podclean:
        requests.get(f"{podclean}/rss", params=published)
        played = requests.get(f"{podclean}/podcast", params=published).content
        (tmp_path / "played.mp3").write_bytes(played)

    heard = sounding(tmp_path / "played.mp3")
    assert len(heard) == len(joined), f"heard {heard}, expected one tone at each of {expected}"
    for (start, end), at in zip(heard, expected):
        assert start == pytest.approx(at, abs=0.1)
        assert 0.2 < end - start <= CUE_SECONDS + 0.05
