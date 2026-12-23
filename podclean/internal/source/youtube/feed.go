package youtube

import (
	"bytes"
	"encoding/json"
	"encoding/xml"
	"fmt"
	"net/url"
	"strings"
	"text/template"
	"time"

	"podclean/internal/outside"
)

const (
	feedTimeout   = 60 * time.Second
	lookupTimeout = 2 * time.Minute
)

// A list is a channel or a playlist: which of YouTube's feeds it is, and how it looks.
type list struct{ ID, Title, Link, Picture, About string }

// Feed is the list's newest videos as an RSS document. YouTube's feed names fifteen, which
// is what this one has.
func (y *YouTube) Feed(address string) ([]byte, error) {
	l, err := y.lookup(address)
	if err != nil {
		return nil, err
	}
	raw, err := outside.Get(y.Site+"/feeds/videos.xml?playlist_id="+url.QueryEscape(l.ID), feedTimeout, nil)
	if err != nil {
		return nil, err
	}
	var atom struct {
		Entries []struct {
			ID        string    `xml:"videoId"`
			Title     string    `xml:"title"`
			Published time.Time `xml:"published"`
			Group     struct {
				About     string `xml:"description"`
				Thumbnail struct {
					URL string `xml:"url,attr"`
				} `xml:"thumbnail"`
			} `xml:"group"`
		} `xml:"entry"`
	}
	if err := xml.Unmarshal(raw, &atom); err != nil {
		return nil, fmt.Errorf("%s: YouTube's feed cannot be read: %v", address, err)
	}
	var out bytes.Buffer
	err = document.Execute(&out, map[string]any{"List": l, "Videos": atom.Entries})
	return out.Bytes(), err
}

// lookup is the list behind an address, by way of yt-dlp, which knows every form a
// channel's address comes in.
//
// A channel is read through the list YouTube keeps of its ordinary videos: UULF and then
// the channel's id without its UC. No Shorts, no live streams and nothing for paying
// members is on it -- a download of one of those fails, and the podcatcher would try it
// for ever. The address of a channel's streams tab gets the list of those (UULV).
func (y *YouTube) lookup(address string) (list, error) {
	if l, ok := y.known.Load(address); ok {
		return l.(list), nil
	}
	raw, err := run(lookupTimeout, "", y.Downloader, "-J", "--flat-playlist", "-I", "1", "--no-cache-dir", "--", address)
	if err != nil {
		return list{}, err
	}
	var said struct {
		ID, Title, Channel, Description string
		Type                            string `json:"_type"`
		ChannelID                       string `json:"channel_id"`
		Thumbnails                      []struct {
			URL           string
			Width, Height int
		}
	}
	if err := json.Unmarshal(raw, &said); err != nil {
		return list{}, fmt.Errorf("%s: yt-dlp's answer cannot be read: %v", address, err)
	}
	l := list{ID: said.ID, Title: said.Title, Link: address, About: said.Description}
	u, _ := url.Parse(address) // Reads has parsed it
	if u.Query().Get("list") == "" {
		channel, ok := strings.CutPrefix(said.ChannelID, "UC")
		if !ok || strings.HasPrefix(u.Path, "/watch") {
			return list{}, fmt.Errorf("%s is neither a channel nor a playlist", address)
		}
		l.ID, l.Title = "UULF"+channel, said.Channel
		if strings.HasSuffix(strings.TrimRight(u.Path, "/"), "/streams") {
			l.ID, l.Title = "UULV"+channel, said.Channel+" (Streams)"
		}
	}
	// The largest square one is the channel's own picture; the rest are banners. A
	// playlist has none, and takes the still of its first video.
	size := 0
	for _, t := range said.Thumbnails {
		if l.Picture == "" || t.Width == t.Height && t.Width > size {
			l.Picture = t.URL
			if t.Width == t.Height {
				size = t.Width
			}
		}
	}
	y.known.Store(address, l)
	return l, nil
}

func escape(s string) (string, error) {
	var b strings.Builder
	err := xml.EscapeText(&b, []byte(s))
	return b.String(), err
}

// document is the feed as a publisher would have written it: the enclosure is the video's
// own page, which is what the server records as the episode's address before it writes its
// own there.
var document = template.Must(template.New("feed").Funcs(template.FuncMap{
	"x":    escape,
	"date": func(t time.Time) string { return t.UTC().Format(time.RFC1123Z) },
}).Parse(`<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:podcast="https://podcastindex.org/namespace/1.0">
<channel>
<title>{{x .List.Title}}</title>
<link>{{x .List.Link}}</link>
<description>{{x .List.About}}</description>
<itunes:author>{{x .List.Title}}</itunes:author>
<itunes:image href="{{x .List.Picture}}"/>
<itunes:block>Yes</itunes:block>
{{range .Videos}}<item>
<title>{{x .Title}}</title>
<guid isPermaLink="false">{{x .ID}}</guid>
<link>https://www.youtube.com/watch?v={{x .ID}}</link>
<pubDate>{{date .Published}}</pubDate>
<description>{{x .Group.About}}</description>
<itunes:image href="{{x .Group.Thumbnail.URL}}"/>
<enclosure url="https://www.youtube.com/watch?v={{x .ID}}" length="0" type="audio/mpeg"/>
</item>
{{end}}</channel>
</rss>
`))
