package youtube

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"podclean/internal/timeline"
)

const downloadTimeout = 30 * time.Minute

// A video is what yt-dlp brought back: the audio, and what it says about the rest.
type video struct {
	audio []byte // MP3

	ID       string
	Language string
	Chapters []struct {
		Start float64 `json:"start_time"`
		Title string
	}
	Formats []format
}

// A format is one of the files YouTube has for a video. A storyboard is one too: sheets
// of small stills.
type format struct {
	ID            string `json:"format_id"`
	URL           string
	Protocol      string
	VCodec        string
	Width, Height int
	Rows, Columns int
	Fragments     []struct {
		URL      string
		Duration float64
	}
}

func (y *YouTube) download(address string) (video, error) {
	dir, err := os.MkdirTemp("", "youtube")
	if err != nil {
		return video{}, err
	}
	defer os.RemoveAll(dir)

	// The best audio in the language the video was made in: yt-dlp ranks YouTube's machine
	// dubbed tracks below it by itself.
	//
	// Asked twice, because it costs nothing and YouTube refuses one now and then: a 403 for
	// a video that came whole ten times out of ten right after (2026-12-23).
	fetch := func() error {
		_, err := run(downloadTimeout, dir, y.Downloader, "-q", "--no-playlist", "--no-cache-dir",
			"--match-filters", "!is_live", "-f", "ba[ext=m4a]/ba", "--write-info-json",
			"-o", filepath.Join(dir, "audio.%(ext)s"), "--", address)
		return err
	}
	if err := fetch(); err != nil {
		log.Printf("%s: once more after: %v", address, err)
		if err := fetch(); err != nil {
			return video{}, err
		}
	}
	var v video
	var audio string
	files, _ := filepath.Glob(filepath.Join(dir, "audio.*"))
	for _, f := range files {
		if !strings.HasSuffix(f, ".info.json") {
			audio = f
			continue
		}
		info, err := os.ReadFile(f)
		if err != nil {
			return video{}, err
		}
		if err := json.Unmarshal(info, &v); err != nil {
			return video{}, fmt.Errorf("%s: yt-dlp's description cannot be read: %v", address, err)
		}
	}
	if audio == "" {
		return video{}, fmt.Errorf("%s: there is nothing to download, or not yet", address)
	}
	v.audio, err = toMP3(dir, audio)
	return v, err
}

// toMP3 encodes the one time anything here is encoded: YouTube has no MP3, and frames that
// can be left out are what the cutter works on.
//
// 44.1 kHz stereo because there is a cut cue for it. No bit reservoir, so that no frame
// needs the one before it and a cut cannot crack (see mp3/cue.go); no Xing frame and no
// tag, since the server writes its own.
func toMP3(dir, audio string) ([]byte, error) {
	out := filepath.Join(dir, "episode.mp3")
	if _, err := run(downloadTimeout, dir, "ffmpeg", "-nostdin", "-loglevel", "error", "-i", audio,
		"-map", "0:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
		"-ac", "2", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "128k", "-reservoir", "0",
		"-write_xing", "0", "-id3v2_version", "0", out); err != nil {
		return nil, err
	}
	return os.ReadFile(out)
}

func (v video) language() string {
	if len(v.Language) < 2 {
		return ""
	}
	return strings.ToLower(v.Language[:2])
}

func (v video) chapters() []timeline.Chapter {
	var out []timeline.Chapter
	for _, c := range v.Chapters {
		out = append(out, timeline.Chapter{At: c.Start, Title: c.Title})
	}
	return out
}

// run starts a program and returns what it printed, or its last word on what went wrong.
// It gets a home it can write to: this server may run as a user who has none.
func run(timeout time.Duration, dir, name string, args ...string) ([]byte, error) {
	return pipe(timeout, dir, nil, name, args...)
}

func pipe(timeout time.Duration, dir string, in []byte, name string, args ...string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, name, args...)
	if dir == "" {
		dir = os.TempDir()
	}
	cmd.Dir, cmd.Env = dir, append(os.Environ(), "HOME="+dir)
	var out, complaint bytes.Buffer
	cmd.Stdin, cmd.Stdout, cmd.Stderr = bytes.NewReader(in), &out, &complaint
	if err := cmd.Run(); err != nil {
		lines := strings.Split(strings.TrimSpace(complaint.String()), "\n")
		return nil, fmt.Errorf("%s: %v: %s", filepath.Base(name), err, lines[len(lines)-1])
	}
	return out.Bytes(), nil
}
