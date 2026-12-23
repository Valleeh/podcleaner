// Package picture gives chapters the picture a podcatcher shows while they play.
//
// Where pictures come from is an Album's business: a publisher's file has at most one for
// any stretch, a video has as many as it has seconds. Where there is one it is taken;
// where there are several a model looks at them and picks. A chapter without a picture is
// an ordinary chapter, so nothing in here can fail an episode.
package picture

import (
	"encoding/json"
	"fmt"
	"log"
	"strings"

	"podclean/internal/outside"
	"podclean/internal/timeline"
)

// A Preview is a small picture of one moment, enough to judge it by.
type Preview struct {
	At    float64
	Image timeline.Picture
}

// An Album is the pictures an episode's origin has, on the origin's timeline.
type Album interface {
	// Previews is what could stand for this stretch, none, one or several.
	Previews(s timeline.Span) []Preview
	// Full is the picture worth serving for a preview that was chosen.
	Full(p Preview) (timeline.Picture, error)
}

// A Looker is a model that is shown pictures and answers in words.
type Looker interface {
	Look(model, system string, shown []outside.Part) (string, error)
}

// lookingModel is the model that reads the transcripts too: it takes pictures, at the
// price of its text, and a whole episode's previews cost it well under a cent.
const lookingModel = "qwen/qwen3.7-flash"

// Illustrate is the chapters with their pictures. Both are on the origin's timeline;
// a moment that line has cut is never shown, nor is a chapter that starts in one.
func Illustrate(chapters []timeline.Chapter, seconds float64, line timeline.Timeline, album Album, looker Looker) []timeline.Chapter {
	out := append([]timeline.Chapter(nil), chapters...)
	if album == nil {
		return out
	}
	offered := make([][]Preview, len(out))
	choice := false
	for i, c := range out {
		if line.Holds(c.At) {
			continue
		}
		end := seconds
		if i+1 < len(out) {
			end = out[i+1].At
		}
		for _, p := range album.Previews(timeline.Span{Start: c.At, End: end}) {
			if !line.Holds(p.At) {
				offered[i] = append(offered[i], p)
			}
		}
		choice = choice || len(offered[i]) > 1
	}
	picked := make([]int, len(out)) // counted from 1, and 0 is none
	if choice {
		var err error
		if picked, err = pick(out, offered, looker); err != nil {
			log.Printf("no pictures: %v", err)
			return out
		}
	}
	for i := range out {
		n := picked[i]
		if len(offered[i]) == 1 && !choice {
			n = 1
		}
		if n < 1 || n > len(offered[i]) {
			continue
		}
		full, err := album.Full(offered[i][n-1])
		if err != nil {
			log.Printf("chapter %q goes without its picture: %v", out[i].Title, err)
			continue
		}
		out[i].Picture = &full
	}
	return out
}

const prompt = `You choose the pictures for the chapters of a podcast that was made from a video.
A listener sees one picture on their phone while its chapter plays. They cannot see the
video, so the best picture is one that shows them what is being talked about: a map, a
chart, a document, a photo, a place, an object held up to the camera, a title card.
You are shown each chapter's title and, under it, numbered stills from that chapter.

For every chapter choose one number.
Prefer a still that shows the subject over one of somebody talking.
If there are only stills of people talking, choose the one with the most natural
expression: eyes open, not blurred, not caught mid-transition.
Never choose an advertisement, a product being sold, a discount code or a subscribe
banner, a black or an empty still.
If no still of a chapter is worth showing, answer 0 for it.

Answer with the JSON object only, one entry per chapter:
{"pictures": [{"chapter": int, "picture": int}]}`

// pick asks once about the whole episode, so the model sees what the other chapters have.
func pick(chapters []timeline.Chapter, offered [][]Preview, looker Looker) ([]int, error) {
	var shown []outside.Part
	for i, previews := range offered {
		if len(previews) == 0 {
			continue
		}
		shown = append(shown, outside.Text(fmt.Sprintf("Chapter %d: %s", i+1, chapters[i].Title)))
		for n, p := range previews {
			shown = append(shown, outside.Text(fmt.Sprintf("chapter %d, picture %d:", i+1, n+1)),
				outside.Image(p.Image.Type, p.Image.Data))
		}
	}
	answer, err := looker.Look(lookingModel, prompt, shown)
	if err != nil {
		return nil, err
	}
	answer = strings.TrimSuffix(strings.TrimPrefix(strings.TrimPrefix(
		strings.TrimSpace(answer), "```json"), "```"), "```")
	var reply struct {
		Pictures []struct {
			Chapter int `json:"chapter"`
			Picture int `json:"picture"`
		} `json:"pictures"`
	}
	if err := json.Unmarshal([]byte(answer), &reply); err != nil {
		return nil, fmt.Errorf("unreadable choice of pictures: %v", err)
	}
	picked := make([]int, len(chapters))
	for _, p := range reply.Pictures {
		if p.Chapter >= 1 && p.Chapter <= len(picked) {
			picked[p.Chapter-1] = p.Picture
		}
	}
	return picked, nil
}
