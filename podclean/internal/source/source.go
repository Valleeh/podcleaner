// Package source is where episodes come from, and all the rest of the server knows of it.
//
// A source answers with a feed document and, for an episode that feed named, a recording:
// MP3 audio and whatever its origin knows about it. Everything after that -- transcribing,
// finding the advertising, cutting, serving -- is the same for every source and names none
// of them. So a new kind of place to listen to is one package next to `publisher`, and one
// line in main.
package source

import (
	"podclean/internal/picture"
	"podclean/internal/store"
	"podclean/internal/timeline"
)

// A Source is one kind of place episodes come from.
type Source interface {
	// Reads says whether this feed address is one of this source's.
	Reads(feed string) bool
	// Feed is the RSS document at that address, its enclosures naming the originals. The
	// links are repointed at this server afterwards, the same way for every source.
	Feed(url string) ([]byte, error)
	// Fetch is one episode, by what its feed said about it.
	Fetch(e store.Source) (Recording, error)
	// Origin is where anybody can get this episode's audio without this server, or "" when
	// there is no such address.
	Origin(e store.Source) string
}

// A Recording is one episode as its source hands it over. Everything but the audio is a
// hint or an extra: a source leaves out what it does not know.
type Recording struct {
	Audio     []byte             // MP3
	Made      bool               // encoded here, so there is no publisher's file to leave as it was
	Language  string             // what is spoken, as two letters
	Chapters  []timeline.Chapter // the origin's own marks
	Sponsored []timeline.Span    // what others who heard it say is advertising
	Album     picture.Album      // the pictures it has for its chapters
}

// Sources are asked in order; the last one has to read everything.
type Sources []Source

// For is the source this feed belongs to.
func (all Sources) For(feed string) Source {
	for _, s := range all {
		if s.Reads(feed) {
			return s
		}
	}
	return all[len(all)-1]
}
