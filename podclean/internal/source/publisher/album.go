package publisher

import (
	"podclean/internal/mp3"
	"podclean/internal/picture"
	"podclean/internal/timeline"
)

// An album is the chapter pictures the publisher put into the file. Cutting leaves the
// publisher's tag behind, pictures and all, so they are carried over from here.
type album []mp3.Shown

// Previews is the picture the publisher showed for most of this stretch, if it did for
// half of it. The chapters are the model's and theirs begin some seconds apart, so what
// is on screen at a chapter's first moment may be the last chapter's.
func (a album) Previews(s timeline.Span) []picture.Preview {
	var best mp3.Shown
	most := s.Seconds() / 2
	for _, shown := range a {
		if both := min(s.End, shown.End) - max(s.Start, shown.Start); both > most {
			best, most = shown, both
		}
	}
	if best.Picture.Data == nil {
		return nil
	}
	return []picture.Preview{{At: s.Start, Image: best.Picture}}
}

// Full is the preview: there is only the one size.
func (album) Full(p picture.Preview) (timeline.Picture, error) { return p.Image, nil }
