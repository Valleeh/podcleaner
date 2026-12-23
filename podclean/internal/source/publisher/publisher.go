// Package publisher is the ordinary podcast: an RSS feed whose enclosures are MP3 files.
package publisher

import (
	"encoding/json"
	"net/http"
	"time"

	"podclean/internal/mp3"
	"podclean/internal/outside"
	"podclean/internal/source"
	"podclean/internal/store"
	"podclean/internal/timeline"
)

// podcatcher is what the audio is asked for as, and it is not cosmetic.
//
// Publishers who stitch advertising in serve the ad-free master to a plain client and the
// stitched copy to a podcatcher. A request that does not look like a podcatcher would
// fetch audio no listener is ever served -- and `./run verify`, which fetches the master
// itself to compare against, would then be comparing a file with itself.
var podcatcher = http.Header{"User-Agent": {"AntennaPod/3.6.0"}}

const (
	feedTimeout  = 120 * time.Second
	audioTimeout = 600 * time.Second
)

// A Publisher reads any feed address there is.
type Publisher struct{}

func (Publisher) Reads(string) bool { return true }

// Feed fetches the publisher's document.
//
// Deliberately without the podcatcher user-agent: the document is the same for every
// client, and only the audio request needs to look like a podcatcher.
func (Publisher) Feed(url string) ([]byte, error) { return outside.Get(url, feedTimeout, nil) }

// Origin is the publisher's own audio, advertising and all.
func (Publisher) Origin(e store.Source) string { return e.URL }

func (Publisher) Fetch(e store.Source) (source.Recording, error) {
	audio, err := fetch(e.URL)
	if err != nil {
		return source.Recording{}, err
	}
	return source.Recording{Audio: audio, Language: e.Language, 
		Chapters: chapters(e.ChaptersURL), Album: album(mp3.Pictures(audio))}, nil
}

// leastMaster is how small a plain client's copy may be next to the podcatcher's and
// still be taken for the master. The same line plan draws at a fifth of an episode: no
// real show is that much advertising, so a copy smaller still is something else -- a
// trailer, a preview -- and would be served for good.
const leastMaster = 0.8

// fetch is the episode's audio: the publisher's master where it serves one, else the
// copy a podcatcher gets.
//
// A publisher that stitches spots in for podcatchers serves its master to a plain client,
// and the stitched copy reuses the master's frames byte for byte: one 3.8 h episode's
// master was its stitched copy without exactly its three German spots, 114.8 s. What is
// not fetched need not be found -- a spot in another language was the hardest thing
// there was to find. A plain copy is taken only when it is audio, no larger than the
// podcatcher's (by HEAD, without fetching it) and not much smaller; a publisher that
// serves everyone the same bytes passes, and nothing changes for it.
func fetch(url string) ([]byte, error) {
	if master, err := outside.Get(url, audioTimeout, nil); err == nil {
		size, stitched := float64(len(master)), float64(outside.Length(url, feedTimeout, podcatcher))
		if stitched > 0 && size <= stitched && size >= leastMaster*stitched {
			if _, err := mp3.Parse(master); err == nil {
				return master, nil
			}
		}
	}
	return outside.Get(url, audioTimeout, podcatcher)
}

// chapters is the publisher's own marks, where the feed named any: url is nil or empty
// when it did not.
//
// A courtesy and never a dependency: they are handed to the model as a starting point,
// and anything at all going wrong here is silently no hint rather than a failure. The
// episode is no worse off for it than one whose publisher wrote none.
func chapters(url *string) []timeline.Chapter {
	if url == nil || *url == "" {
		return nil
	}
	body, err := outside.Get(*url, feedTimeout, nil)
	if err != nil {
		return nil
	}
	var doc struct {
		Chapters []struct {
			StartTime float64 `json:"startTime"`
			Title     string  `json:"title"`
		} `json:"chapters"`
	}
	if err := json.Unmarshal(body, &doc); err != nil {
		return nil
	}
	marks := make([]timeline.Chapter, 0, len(doc.Chapters))
	for _, c := range doc.Chapters {
		marks = append(marks, timeline.Chapter{At: c.StartTime, Title: c.Title})
	}
	return marks
}
