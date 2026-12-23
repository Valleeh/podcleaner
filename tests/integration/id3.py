"""The chapter marks and pictures inside an MP3, written and read by the suite itself.

A podcatcher reads both from the file's own ID3 tag, so that is where the tests look, with
a reader that shares no code with the server's writer.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Optional, Sequence


@dataclass(frozen=True)
class Chapter:
    start: float
    end: float
    title: str
    picture: Optional[bytes] = None


def _unsyncsafe(b: bytes) -> int:
    return b[0] << 21 | b[1] << 14 | b[2] << 7 | b[3]


def _syncsafe(n: int) -> bytes:
    return bytes((n >> 21 & 127, n >> 14 & 127, n >> 7 & 127, n & 127))


def _frames(body: bytes):
    at = 0
    while at + 10 <= len(body) and body[at] != 0:
        size = _unsyncsafe(body[at + 4:at + 8])
        yield body[at:at + 4], body[at + 10:at + 10 + size]
        at += 10 + size


def chapters(mp3: bytes) -> list[Chapter]:
    """Every chapter of an ID3v2.4 tag, in order of time; none when there is no tag."""
    if mp3[:4] != b"ID3\x04":
        return []
    found = []
    for name, body in _frames(mp3[10:10 + _unsyncsafe(mp3[6:10])]):
        if name != b"CHAP":
            continue
        times = body.index(0) + 1
        start, end = struct.unpack(">II", body[times:times + 8])
        inner = dict(_frames(body[times + 16:]))
        picture = inner.get(b"APIC")
        if picture is not None:
            _, mime, rest = picture[:1], *picture[1:].split(b"\0", 1)
            assert mime == b"image/jpeg"
            picture = rest[1:].split(b"\0", 1)[1]      # past the type and the description
        found.append(Chapter(start / 1000, end / 1000, inner[b"TIT2"][1:].decode(), picture))
    return sorted(found, key=lambda c: c.start)


def tagged(mp3: bytes, marks: Sequence[Chapter]) -> bytes:
    """``mp3`` behind a tag as Auphonic writes it, which is what the Lage serves: ID3v2.3,
    plain sizes, UTF-16 text, and the chapters in no particular order."""
    def frame(name: bytes, body: bytes) -> bytes:
        return name + struct.pack(">I", len(body)) + b"\0\0" + body

    def text(s: str) -> bytes:
        return b"\x01" + ("﻿" + s + "\0").encode("utf-16-le")

    out = frame(b"TIT2", text("the episode"))
    for i, m in reversed(list(enumerate(marks))):
        inner = frame(b"TIT2", text(m.title))
        if m.picture is not None:
            inner += frame(b"APIC", b"\x01image/jpeg\0\0"
                           + "﻿Chapter Image\0".encode("utf-16-le") + m.picture)
        out += frame(b"CHAP", b"chp%d\0" % i + struct.pack(
            ">IIII", int(m.start * 1000), int(m.end * 1000), 0xFFFFFFFF, 0xFFFFFFFF) + inner)
    return b"ID3\x03\0\0" + _syncsafe(len(out)) + out + mp3
