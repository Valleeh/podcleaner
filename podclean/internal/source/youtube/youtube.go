// Package youtube is a YouTube channel or playlist read as a podcast.
//
// What it hands on looks like any other podcast: an RSS document and MP3 audio. Behind
// that are YouTube's own feed for what there is, yt-dlp for the audio of one video, ffmpeg
// to make it MP3 (feed.go, video.go), its stills for the chapter pictures (album.go) and
// SponsorBlock for what viewers marked as advertising (sponsorblock.go). The advertising
// YouTube itself plays around a video is not in what is downloaded; what is left to find
// is what the people in it read out.
package youtube

import (
	"net/url"
	"sync"

	"podclean/internal/source"
	"podclean/internal/store"
)

// A YouTube is the source for youtube.com addresses.
type YouTube struct {
	Site         string // where its feeds are
	SponsorBlock string
	Downloader   string // the yt-dlp to run

	// known is what yt-dlp said about each address: which list it stands for, its name and
	// its picture. A podcatcher asks for a feed all day long and none of that changes, so
	// it is asked once in a server's life, and a refresh is one small request to Site.
	known sync.Map

	// items is what is known of each video a list has named (see newest).
	items sync.Map
}

var hosts = map[string]bool{"youtube.com": true, "www.youtube.com": true, "m.youtube.com": true}

func (y *YouTube) Reads(feed string) bool {
	u, err := url.Parse(feed)
	return err == nil && (u.Scheme == "https" || u.Scheme == "http") && hosts[u.Host]
}

// Origin is nowhere: a page with a video on it is not audio.
func (y *YouTube) Origin(store.Source) string { return "" }

func (y *YouTube) Fetch(e store.Source) (source.Recording, error) {
	v, err := y.download(e.URL)
	if err != nil {
		return source.Recording{}, err
	}
	return source.Recording{
		Audio:     v.audio,
		Made:      true,
		Language:  v.language(),
		Chapters:  v.chapters(),
		Sponsored: y.sponsored(v.ID),
		Album:     v.album(),
	}, nil
}
