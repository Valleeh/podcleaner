package youtube

import (
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"time"

	"podclean/internal/outside"
	"podclean/internal/picture"
	"podclean/internal/timeline"
)

const pictureTimeout = 2 * time.Minute

// stills is how many moments of a chapter are offered to choose from.
const stills = 6

// tallest is the video a chosen picture is taken from: enough for a phone, and some 100 kB
// a picture, which is what the publishers who have them serve.
const tallest = 720

// An album is a video's stills: the storyboard, which is what the player shows above its
// scroll bar, to choose from, and a frame of the video itself for what was chosen. So
// nothing but a few sheets and one frame a chapter is ever fetched of the video.
type album struct {
	video  string
	board  format
	step   float64 // seconds from one still to the next
	sheets map[int][]timeline.Picture
}

func (v video) album() picture.Album {
	a := album{sheets: map[int][]timeline.Picture{}}
	best := 0
	for _, f := range v.Formats {
		switch {
		case len(f.Fragments) > 0 && f.Rows*f.Columns > 0 && f.Width > a.board.Width:
			a.board = f
		case f.Protocol == "https" && f.VCodec != "" && f.VCodec != "none" &&
			f.Height > best && f.Height <= tallest:
			a.video, best = f.URL, f.Height
		}
	}
	if a.video == "" || a.board.Fragments == nil {
		return nil
	}
	a.step = a.board.Fragments[0].Duration / float64(a.board.Rows*a.board.Columns)
	if a.step <= 0 {
		return nil
	}
	return a
}

// Previews is stills from all over the stretch, none from its very edges, where one
// picture is on its way to the next.
func (a album) Previews(s timeline.Span) []picture.Preview {
	n := min(stills, max(1, int(s.Seconds()/a.step)))
	var out []picture.Preview
	for i := 0; i < n; i++ {
		at := s.Start + s.Seconds()*(float64(i)+0.5)/float64(n)
		still := int(at / a.step)
		per := a.board.Rows * a.board.Columns
		if sheet := a.sheet(still / per); still%per < len(sheet) {
			out = append(out, picture.Preview{At: float64(still) * a.step, Image: sheet[still%per]})
		}
	}
	return out
}

// sheet is one of the storyboard's sheets cut into its stills, fetched once. One that
// cannot be had is a sheet with nothing on it.
func (a album) sheet(n int) []timeline.Picture {
	if n >= len(a.board.Fragments) {
		return nil
	}
	cut, ok := a.sheets[n]
	if !ok {
		cut = a.fetch(n)
		a.sheets[n] = cut
	}
	return cut
}

func (a album) fetch(n int) []timeline.Picture {
	raw, err := outside.Get(a.board.Fragments[n].URL, pictureTimeout, nil)
	if err != nil {
		return nil
	}
	dir, err := os.MkdirTemp("", "stills")
	if err != nil {
		return nil
	}
	defer os.RemoveAll(dir)
	// Through a pipe, so that what it is gets read off the bytes: YouTube serves WebP
	// under a name ending in .jpg.
	if _, err := pipe(pictureTimeout, dir, raw, "ffmpeg", "-loglevel", "error", "-i", "pipe:0",
		"-vf", fmt.Sprintf("untile=%dx%d", a.board.Columns, a.board.Rows), "-q:v", "4",
		filepath.Join(dir, "%03d.jpg")); err != nil {
		return nil
	}
	var out []timeline.Picture
	files, _ := filepath.Glob(filepath.Join(dir, "*.jpg")) // in order of name
	for _, f := range files {
		data, err := os.ReadFile(f)
		if err != nil {
			return nil
		}
		out = append(out, timeline.Picture{Type: "image/jpeg", Data: data})
	}
	return out
}

// Full is the frame of the video the still was made from.
func (a album) Full(p picture.Preview) (timeline.Picture, error) {
	data, err := run(pictureTimeout, "", "ffmpeg", "-nostdin", "-loglevel", "error",
		"-ss", strconv.FormatFloat(p.At, 'f', 3, 64), "-i", a.video,
		"-frames:v", "1", "-q:v", "4", "-f", "mjpeg", "pipe:1")
	if err == nil && len(data) == 0 {
		err = fmt.Errorf("the video has no frame at %.1f s", p.At)
	}
	return timeline.Picture{Type: "image/jpeg", Data: data}, err
}
