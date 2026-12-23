"""A YouTube channel as a podcast.

YouTube itself is played by the outside stub -- its feed, its stills, the video a picture
is taken from, and SponsorBlock -- and by a stand-in for the one program the server starts
to talk to it, ``yt-dlp``: a script that answers the way the real one was seen to on
2026-12-23.  ffmpeg is the server's own and real, since what it makes is what is played.
"""

from __future__ import annotations

import hashlib
import json

import pytest
import requests

from tests.integration import id3
from tests.integration.episode import shorter_by
from tests.integration.support import decode_seconds, ffmpeg, model_reply, podclean_server

VIDEO = "test-video1"
CHANNEL = "UCduox_XKINCmbRsZwgMeLEA"
FEED = "https://www.youtube.com/@TorstenHeinrich"

ATOM = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
 <title>Videos</title>
 <author><name>Torsten Heinrich</name></author>
 <entry>
  <yt:videoId>{VIDEO}</yt:videoId>
  <title>Sammeln &amp; Sparen</title>
  <published>2026-12-09T15:30:15+00:00</published>
  <media:group>
   <media:thumbnail url="https://i2.ytimg.com/vi/{VIDEO}/hqdefault.jpg" width="480" height="360"/>
   <media:description>Sieben &lt;Regeln&gt;</media:description>
  </media:group>
 </entry>
</feed>"""

#: Answers the two ways it is called, from files next to it.  The first download is refused,
#: as YouTube refuses one now and then; the second goes through.
YT_DLP = """#!/bin/sh
here=$(dirname "$0")
out=
while [ $# -gt 0 ]; do
  case "$1" in -J) cat "$here/channel.json"; exit;; -o) out=$2;; esac
  shift
done
if [ ! -e "$here/refused" ]; then
  touch "$here/refused"
  echo "ERROR: unable to download video data: HTTP Error 403: Forbidden" >&2
  exit 1
fi
cp "$here/audio.mp3" "${out%.*}.mp3"
cp "$here/info.json" "${out%.*}.info.json"
"""

SHEETS, PER_SHEET = 5, 9


@pytest.fixture
def youtube(outside, tmp_path, episode):
    """A channel with one video, whose audio is the suite's episode."""
    pictures = tmp_path / "pictures"
    pictures.mkdir()
    # Red for the first half and blue for the second, one frame a second, small.
    half = episode.seconds / 2
    ffmpeg(["-f", "lavfi", "-i", f"color=red:s=64x36:r=1:d={half}",
            "-f", "lavfi", "-i", f"color=blue:s=64x36:r=1:d={half}",
            "-filter_complex", "[0][1]concat=n=2", "-c:v", "libx264", "-g", "30",
            "-movflags", "+faststart", "-y"], writes=pictures / "video.mp4")
    ffmpeg(["-f", "lavfi", "-i", "testsrc=s=960x540:r=1:d=1", "-frames:v", "1", "-y"],
           writes=pictures / "sheet.png")
    outside.serves("/video.mp4", "video/mp4", (pictures / "video.mp4").read_bytes())
    outside.serves("/sheet.jpg", "image/webp", (pictures / "sheet.png").read_bytes())
    outside.serves("/feeds/videos.xml", "text/xml", ATOM)
    prefix = hashlib.sha256(VIDEO.encode()).hexdigest()[:4]
    ad = episode.breaks[0]
    outside.serves(f"/api/skipSegments/{prefix}", "application/json", json.dumps([
        {"videoID": "somebody-else", "segments": [{"category": "sponsor", "segment": [1, 2]}]},
        {"videoID": VIDEO, "segments": [
            {"category": "sponsor", "segment": [ad.start, ad.last_end]}]}]))
    outside.serves("/audio/transcriptions", "application/json", episode.transcript)

    store = tmp_path / "episodes"      # the one directory a containerised server can see
    store.mkdir()
    (store / "yt-dlp").write_text(YT_DLP)
    (store / "yt-dlp").chmod(0o755)
    (store / "audio.mp3").write_bytes(episode.mp3.read_bytes())
    (store / "channel.json").write_text(json.dumps({
        "id": "@TorstenHeinrich", "channel": "Torsten Heinrich", "channel_id": CHANNEL,
        "title": "Torsten Heinrich", "description": "Panama & mehr",
        "thumbnails": [{"id": "0", "width": 1060, "height": 175, "url": "https://yt3/banner"},
                       {"id": "7", "width": 900, "height": 900, "url": "https://yt3/avatar"}],
        "entries": [{"id": VIDEO, "title": "Collecting & Saving", "timestamp": 1796774400,
                     "thumbnails": [{"url": "https://yt3/still"}]}]}))
    each = episode.seconds / SHEETS
    (store / "info.json").write_text(json.dumps({
        "id": VIDEO, "language": "de-DE", "chapters": None, "formats": [
            {"format_id": "sb0", "protocol": "mhtml", "vcodec": "none", "width": 320,
             "height": 180, "rows": 3, "columns": 3, "fragments": [
                 {"url": f"{outside.url}/sheet.jpg?{n}", "duration": each}
                 for n in range(SHEETS)]},
            {"format_id": "136", "protocol": "https", "vcodec": "avc1.4D401F",
             "height": 36, "url": f"{outside.url}/video.mp4"}]}))
    # The audio is encoded anew, so the transcriber that knows the episode by its bytes does
    # not know this one: it goes up in one request and gets the one answer.
    return {"PODCLEANER_TRANSCRIBE_MAX_BYTES": str(1 << 30),
            "PODCLEANER_YTDLP": str(store / "yt-dlp"), "PODCLEANER_YOUTUBE_URL": outside.url,
            "PODCLEANER_SPONSORBLOCK_URL": outside.url}


def test_a_channel_is_a_podcast_with_its_sponsors_cut_and_a_picture_per_chapter(
        outside, tmp_path, episode, youtube):
    asked = []

    def model(posted: bytes) -> dict:
        """Two questions come here: where the advertising is, and which picture to show."""
        question = json.loads(posted)["messages"][1]["content"]
        asked.append(question)
        if isinstance(question, str):
            return model_reply([b.as_segment() for b in episode.breaks],
                               [{"cue": m.cue, "title": m.title} for m in episode.chapters])
        return {"choices": [{"message": {"content": json.dumps({"pictures": [
            {"chapter": 1, "picture": 1}, {"chapter": 2, "picture": 0},
            {"chapter": 3, "picture": 2}]})}}]}

    outside.serves("/chat/completions", "application/json", model)
    wanted = {"feed": FEED, "guid": VIDEO}
    with podclean_server(outside, tmp_path, **youtube) as podclean:
        rss = requests.get(f"{podclean}/rss", params=wanted)
        assert rss.status_code == 200, rss.text
        assert "<title>Torsten Heinrich</title>" in rss.text
        assert "<title>Sammeln &amp; Sparen</title>" in rss.text
        assert "https://yt3/avatar" in rss.text
        assert f"{podclean}/podcast?" in rss.text
        assert "<pubDate>Wed, 09 Dec 2026 15:30:15 +0000</pubDate>" in rss.text

        played = requests.get(f"{podclean}/podcast", params=wanted)
        assert played.status_code == 200, played.text
        listed = requests.get(f"{podclean}/chapters", params=wanted).json()["chapters"]

    (tmp_path / "played.mp3").write_bytes(played.content)
    assert decode_seconds(tmp_path / "played.mp3") == pytest.approx(
        episode.seconds - shorter_by(episode.breaks), abs=1.0)

    # What viewers marked reaches the model that looks for the advertising.
    ad = episode.breaks[0]
    assert f"{int(ad.start) // 60}:{int(ad.start) % 60:02d}" in asked[0].split("[1] ")[0]

    inside = id3.chapters(played.content)
    assert [c.title for c in inside] == [c["title"] for c in listed] == [
        m.title for m in episode.chapters]
    assert inside[1].picture is None, "a picture the model refused was shown"
    for chapter, mark, colour in ((inside[0], episode.chapters[0], "red"),
                                  (inside[2], episode.chapters[2], "blue")):
        assert chapter.picture[:2] == b"\xff\xd8", "a chapter's picture is not a JPEG"
        assert _colour(tmp_path, chapter.picture) == colour


def _colour(tmp_path, jpeg: bytes) -> str:
    """Red or blue: which half of the video a picture was taken from."""
    (tmp_path / "picture.jpg").write_bytes(jpeg)
    ffmpeg(["-i", "/in/picture.jpg", "-vf", "scale=1:1", "-f", "rawvideo",
            "-pix_fmt", "rgb24", "-y"], reads=tmp_path / "picture.jpg", writes=tmp_path / "pixel")
    red, _, blue = (tmp_path / "pixel").read_bytes()
    return "red" if red > blue else "blue"


def test_a_video_without_advertising_still_carries_its_chapters(outside, tmp_path, episode, youtube):
    """Nobody else put marks into this file, so they are not only written when it is cut.
    And nothing about the pictures going wrong costs the episode."""
    answers = iter([model_reply([], [{"cue": m.cue, "title": m.title} for m in episode.chapters])] * 2)
    outside.serves("/chat/completions", "application/json", lambda _: next(answers, "no pictures today"))
    wanted = {"feed": FEED, "guid": VIDEO}
    with podclean_server(outside, tmp_path, **youtube) as podclean:
        requests.get(f"{podclean}/rss", params=wanted)
        played = requests.get(f"{podclean}/podcast", params=wanted)
    assert [(c.title, c.picture) for c in id3.chapters(played.content)] == [
        (m.title, None) for m in episode.chapters]


def test_a_crawler_starts_nothing_for_a_video_either(outside, tmp_path, youtube):
    """There is no publisher's audio to send it to, so it is told there is none yet."""
    wanted = {"feed": FEED, "guid": VIDEO}
    with podclean_server(outside, tmp_path, **youtube) as podclean:
        requests.get(f"{podclean}/rss", params=wanted)
        before = outside.counts()
        answer = requests.get(f"{podclean}/podcast", params=wanted,
                              headers={"User-Agent": "Overcast Transcription Service"})
    assert answer.status_code == 404
    assert outside.counts() == before


def test_a_channel_can_be_subscribed_to_while_youtubes_feed_fails(outside, tmp_path, youtube):
    """On 2026-12-23 it answered four requests in five with a 503, and a podcatcher that is
    refused once does not subscribe.  yt-dlp lists the videos too, under translated titles
    and with the day only, so what the feed has said about a video is not unsaid by it."""
    def listed() -> str:
        rss = requests.get(f"{podclean}/rss", params={"feed": FEED})
        assert rss.status_code == 200, rss.text
        assert VIDEO in rss.text
        return rss.text

    with podclean_server(outside, tmp_path, **youtube) as podclean:
        outside.fails("/feeds/videos.xml")
        first = listed()
        assert "<title>Collecting &amp; Saving</title>" in first
        assert "<pubDate>Wed, 09 Dec 2026 00:00:00 +0000</pubDate>" in first

        outside.serves("/feeds/videos.xml", "text/xml", ATOM)
        assert "<title>Sammeln &amp; Sparen</title>" in listed()

        outside.fails("/feeds/videos.xml")
        assert "<title>Sammeln &amp; Sparen</title>" in listed()
