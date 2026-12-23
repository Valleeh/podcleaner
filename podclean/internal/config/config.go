// Package config is the environment variables, read at use.
//
// There is no configuration file and no struct passed around: a value is read when it is
// wanted, so that a deployment changes by restarting with a different environment and by
// nothing else.
package config

import (
	"os"
	"strconv"
)

func env(name, fallback string) string {
	if v := os.Getenv(name); v != "" {
		return v
	}
	return fallback
}

func Host() string { return env("PODCLEANER_HOST", "0.0.0.0") }

func Port() string { return env("PODCLEANER_PORT", "8080") }

// BaseURL is what the server calls itself in the links it writes into a feed. It is not
// derived from the request: a podcatcher stores the link it was given and asks for it
// again days later, so the name has to be the one the operator published, not the one
// whichever proxy happened to forward the request used.
func BaseURL() string { return env("PODCLEANER_BASE_URL", "http://127.0.0.1:"+Port()) }

func StoreRoot() string { return env("PODCLEANER_STORE_ROOT", "var/episodes") }

func LLMBaseURL() string { return env("PODCLEANER_LLM_BASE_URL", "https://openrouter.ai/api/v1") }

func TranscribeBaseURL() string {
	return env("PODCLEANER_TRANSCRIBE_BASE_URL", "https://openrouter.ai/api/v1")
}

// YouTubeURL and SponsorBlockURL are the two a YouTube feed is read with, and Downloader the
// program that fetches a video: settings so that the suite can stand in for all three.
func YouTubeURL() string { return env("PODCLEANER_YOUTUBE_URL", "https://www.youtube.com") }

func SponsorBlockURL() string {
	return env("PODCLEANER_SPONSORBLOCK_URL", "https://sponsor.ajay.app")
}

func Downloader() string { return env("PODCLEANER_YTDLP", "yt-dlp") }

// APIKey is the bearer token for both endpoints above. They are one account.
func APIKey() string { return os.Getenv("PODCLEANER_LLM_API_KEY") }

// LLMSpec is which model reads the transcript. One pass of qwen3.7-flash: measured on a
// 3.8 h episode against a hand-made reference, it found what the qwen>deepseek cascade
// found for a third of the price (about $0.012 against $0.02-0.04), and the cascade's
// verifier was the reply a provider once cut off mid-JSON.
func LLMSpec() string {
	return env("PODCLEANER_LLM_SPEC", "qwen/qwen3.7-flash")
}

// TranscribeMaxBytes is the largest piece of audio put into one transcription request.
//
// 16 MiB, though the endpoint takes 25. It routes each request to one of several
// providers, and one of them refuses less than that: a 24 MiB piece of a 96 kbps episode
// (35 minutes) came back 413 "Audio exceeds the size limit" in two requests of four and
// cost Lage der Nation 505 its cut; 16 MiB went through five of five. A refused piece
// costs the whole episode, and more pieces cost nothing, since the price is per hour.
func TranscribeMaxBytes() int {
	if n, err := strconv.Atoi(os.Getenv("PODCLEANER_TRANSCRIBE_MAX_BYTES")); err == nil && n > 0 {
		return n
	}
	return 16 << 20
}

// ParentPID, when set, is a process this server dies with: `./run serve` is a `docker run`
// that would otherwise outlive the shell that started it.
func ParentPID() string { return os.Getenv("PODCLEANER_PARENT_PID") }
