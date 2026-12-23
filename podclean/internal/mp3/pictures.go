package mp3

import (
	"bytes"
	"encoding/binary"

	"podclean/internal/timeline"
)

// A Shown is one chapter picture in a publisher's file, and the stretch it is shown for.
type Shown struct {
	timeline.Span
	Picture timeline.Picture
}

// Pictures is the chapter pictures in a file's own tag, ID3v2.3 or 2.4.
//
// The Lage der Nation puts them here and nowhere else: neither its feed nor its chapter
// document mentions them. A tag written in a way this does not read -- unsynchronised,
// compressed -- is a file without pictures.
func Pictures(data []byte) []Shown {
	if len(data) < 10 || !bytes.HasPrefix(data, []byte("ID3")) || data[5] != 0 {
		return nil
	}
	version := data[3]
	var shown []Shown
	for _, f := range tagFrames(data[10:skipID3(data)], version) {
		id, rest, ok := bytes.Cut(f.body, []byte{0})
		if f.id != "CHAP" || !ok || len(id) == 0 || len(rest) < 16 {
			continue
		}
		s := timeline.Span{
			Start: float64(binary.BigEndian.Uint32(rest)) / 1000,
			End:   float64(binary.BigEndian.Uint32(rest[4:])) / 1000}
		for _, inner := range tagFrames(rest[16:], version) {
			if p, ok := attached(inner); ok {
				shown = append(shown, Shown{Span: s, Picture: p})
				break
			}
		}
	}
	return shown
}

type tagFrame struct {
	id   string
	body []byte
}

// tagFrames walks a run of ID3 frames up to its padding, or to the first that cannot be.
func tagFrames(b []byte, version byte) []tagFrame {
	var out []tagFrame
	for len(b) >= 10 && b[0] != 0 {
		var size int
		switch version {
		case 3:
			size = int(binary.BigEndian.Uint32(b[4:]))
		case 4:
			size = syncsafe(b[4:8])
		default:
			return nil
		}
		if size > len(b)-10 {
			return out
		}
		if b[9] == 0 { // no compression, encryption or anything else to undo
			out = append(out, tagFrame{string(b[:4]), b[10 : 10+size]})
		}
		b = b[10+size:]
	}
	return out
}

// attached is an APIC frame's picture: encoding, type, what it is of, description, data.
func attached(f tagFrame) (timeline.Picture, bool) {
	if f.id != "APIC" || len(f.body) < 2 {
		return timeline.Picture{}, false
	}
	mime, rest, ok := bytes.Cut(f.body[1:], []byte{0})
	if !ok || len(rest) < 2 || !bytes.HasPrefix(mime, []byte("image/")) {
		return timeline.Picture{}, false
	}
	rest = rest[1:]
	if encoding := f.body[0]; encoding == 1 || encoding == 2 { // UTF-16: ends on a zero pair
		for len(rest) >= 2 && (rest[0] != 0 || rest[1] != 0) {
			rest = rest[2:]
		}
		if len(rest) < 2 {
			return timeline.Picture{}, false
		}
		rest = rest[2:]
	} else if _, rest, ok = bytes.Cut(rest, []byte{0}); !ok {
		return timeline.Picture{}, false
	}
	return timeline.Picture{Type: string(mime), Data: rest}, len(rest) > 0
}
