"""The chapter pictures a podcatcher shows, which it reads out of the MP3."""

from __future__ import annotations

import pytest
import requests

from tests.integration import id3
from tests.integration.support import podclean_server


def test_a_cut_episode_keeps_the_publishers_chapter_pictures(outside, tmp_path, episode, published):
    """The publisher's file has a picture for its first and last chapter and none between.

    Its marks are not the model's: they are some seconds off, as they are in life. Each
    chapter served carries what the publisher showed for most of it, and nothing where the
    publisher showed nothing.
    """
    first, second, third = (m.start for m in episode.chapters)
    theirs = [id3.Chapter(0, second - 5, "one", b"\xff\xd8 the first \0\xff picture"),
              id3.Chapter(second - 5, third + 4, "two"),
              id3.Chapter(third + 4, episode.seconds, "three", b"\xff\xd8 the last picture")]
    outside.serves("/episode.mp3", "audio/mpeg", id3.tagged(episode.mp3.read_bytes(), theirs))

    with podclean_server(outside, tmp_path) as podclean:
        requests.get(f"{podclean}/rss", params=published)
        played = requests.get(f"{podclean}/podcast", params=published).content
        listed = requests.get(f"{podclean}/chapters", params=published).json()["chapters"]

    inside = id3.chapters(played)
    assert [c.title for c in inside] == [c["title"] for c in listed]
    assert [c.start for c in inside] == pytest.approx([c["startTime"] for c in listed], abs=0.01)
    assert [c.picture for c in inside] == [theirs[0].picture, None, theirs[2].picture]
