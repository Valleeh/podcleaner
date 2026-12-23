package youtube

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"

	"podclean/internal/outside"
	"podclean/internal/timeline"
)

// sponsored is the stretches SponsorBlock's users marked as paid advertising.
//
// A hint for the model and never a cut of its own: anybody can mark anything. It is asked
// for by the first four characters of the id's hash, which some dozens of videos share, so
// SponsorBlock is not told which one is being listened to. Nothing marked, or no answer,
// is no hint.
func (y *YouTube) sponsored(id string) []timeline.Span {
	sum := sha256.Sum256([]byte(id))
	body, err := outside.Get(y.SponsorBlock+"/api/skipSegments/"+hex.EncodeToString(sum[:])[:4]+
		"?category=sponsor", feedTimeout, nil)
	if err != nil {
		return nil
	}
	var videos []struct {
		VideoID  string
		Segments []struct {
			Category string
			Segment  [2]float64
		}
	}
	if json.Unmarshal(body, &videos) != nil {
		return nil
	}
	var out []timeline.Span
	for _, v := range videos {
		for _, s := range v.Segments {
			if v.VideoID == id && s.Category == "sponsor" {
				out = append(out, timeline.Span{Start: s.Segment[0], End: s.Segment[1]})
			}
		}
	}
	return timeline.Merge(out)
}
