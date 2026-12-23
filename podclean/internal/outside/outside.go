// Package outside is everything this server says to somebody else, and nothing else.
//
// Get and Length ask whoever a source reads from; a Client asks the two that are paid, a
// transcriber and a model. Nothing here retries --
// a second ask is a second bill, and every one of these calls is either free to lose or
// expensive to repeat. Only HTTP 200 is a success; anything else becomes the text of a
// 502, so a listener is told the publisher failed rather than handed something that is
// not the episode.
package outside

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"mime/multipart"
	"net/http"
	"net/textproto"
	"strings"
	"time"
)

// paidTimeout is generous: a transcription of a whole piece is one answer.
const paidTimeout = 900 * time.Second

// A Client talks to the two that are paid.
type Client struct {
	TranscribeBaseURL string
	LLMBaseURL        string
	APIKey            string
}

// send makes one request and returns the body of a 200, or an error naming the url.
//
// The client does not negotiate content encoding. The bytes fetched are hashed and
// recorded, and `./run verify` re-fetches them later to notice that the publisher has
// re-stitched the episode. A transport that transparently gzipped and ungzipped a
// download would hand back bytes nobody ever sent.
func send(req *http.Request, timeout time.Duration) ([]byte, error) {
	client := &http.Client{
		Timeout:   timeout,
		Transport: &http.Transport{DisableCompression: true},
	}
	url := req.URL.String()
	resp, err := client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("%s: %v", url, err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, fmt.Errorf("%s: %v", url, err)
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("%s answered %d: %s",
			url, resp.StatusCode, first200(body))
	}
	return body, nil
}

// Get fetches a document or a file from somebody who is not paid for it.
func Get(url string, timeout time.Duration, header http.Header) ([]byte, error) {
	req, err := http.NewRequest(http.MethodGet, url, nil)
	if err != nil {
		return nil, fmt.Errorf("cannot ask for %s: %v", url, err)
	}
	for name, values := range header {
		req.Header[name] = values
	}
	return send(req, timeout)
}

// Length is how many bytes Get would fetch, asked with HEAD, or 0 when the answer does
// not say.
func Length(url string, timeout time.Duration, header http.Header) int64 {
	req, err := http.NewRequest(http.MethodHead, url, nil)
	if err != nil {
		return 0
	}
	for name, values := range header {
		req.Header[name] = values
	}
	client := &http.Client{Timeout: timeout, Transport: &http.Transport{DisableCompression: true}}
	resp, err := client.Do(req)
	if err != nil {
		return 0
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusOK || resp.ContentLength < 0 {
		return 0
	}
	return resp.ContentLength
}

// Transcribe sends one piece of audio up and returns the reply's body.
//
// Both timestamp granularities are asked for, and both are needed: the segments become
// the numbered cues the model answers about, and the words are what a cut is placed on.
//
// language, when the feed named one, is sent too. Left to guess, the transcriber guesses
// from the first thing it hears: an English episode opening on a German advertisement
// came back with its first minutes translated into German.
func (c *Client) Transcribe(audio []byte, model, language string) ([]byte, error) {
	var body bytes.Buffer
	form := multipart.NewWriter(&body)

	head := textproto.MIMEHeader{}
	head.Set("Content-Disposition", `form-data; name="file"; filename="episode.mp3"`)
	head.Set("Content-Type", "audio/mpeg")
	part, err := form.CreatePart(head)
	if err != nil {
		return nil, fmt.Errorf("cannot build the transcription request: %v", err)
	}
	if _, err := part.Write(audio); err != nil {
		return nil, fmt.Errorf("cannot build the transcription request: %v", err)
	}
	fields := [][2]string{
		{"model", model},
		{"response_format", "verbose_json"},
		{"timestamp_granularities[]", "segment"},
		{"timestamp_granularities[]", "word"},
	}
	if language != "" {
		fields = append(fields, [2]string{"language", language})
	}
	for _, field := range fields {
		if err := form.WriteField(field[0], field[1]); err != nil {
			return nil, fmt.Errorf("cannot build the transcription request: %v", err)
		}
	}
	form.Close()

	return c.post(c.TranscribeBaseURL+"/audio/transcriptions", form.FormDataContentType(), body.Bytes())
}

// Complete asks one model one question and returns what it said.
func (c *Client) Complete(model, system, user string) (string, error) {
	return c.ask(model, system, user)
}

// A Part is one piece of a question that is not only words.
type Part map[string]any

func Text(s string) Part { return Part{"type": "text", "text": s} }

func Image(mime string, data []byte) Part {
	return Part{"type": "image_url", "image_url": map[string]string{
		"url": "data:" + mime + ";base64," + base64.StdEncoding.EncodeToString(data)}}
}

// Look asks one model about pictures and returns what it said.
func (c *Client) Look(model, system string, shown []Part) (string, error) {
	return c.ask(model, system, shown)
}

// ask sends one question; user is a string or a list of Parts.
func (c *Client) ask(model, system string, user any) (string, error) {
	request, err := json.Marshal(map[string]any{
		"model": model,
		"messages": []map[string]any{
			{"role": "system", "content": system},
			{"role": "user", "content": user},
		},
		// Zero temperature and a JSON object asked for by name: this is a reading task
		// with one right answer, not a writing one, and the answer is parsed.
		"temperature":     0,
		"response_format": map[string]string{"type": "json_object"},
		// A ceiling on the model's thinking, not on its answer. Measured three times each on
		// one 3.7 h transcript: capped at 4000 tokens, qwen3.7-flash found as much as
		// uncapped (9-16k tokens of reasoning) for a third of the price, $0.004 against
		// $0.012-0.014, in half the time.
		"reasoning": map[string]int{"max_tokens": 4000},
	})
	if err != nil {
		return "", fmt.Errorf("cannot build the request to %s: %v", model, err)
	}
	body, err := c.post(c.LLMBaseURL+"/chat/completions", "application/json", request)
	if err != nil {
		return "", err
	}
	var reply struct {
		Choices []struct {
			Message struct {
				Content string `json:"content"`
			} `json:"message"`
		} `json:"choices"`
	}
	if err := json.Unmarshal(body, &reply); err != nil || len(reply.Choices) == 0 {
		return "", fmt.Errorf("%s answered something that is not a completion: %s",
			model, first200(body))
	}
	return reply.Choices[0].Message.Content, nil
}

func (c *Client) post(url, contentType string, body []byte) ([]byte, error) {
	req, err := http.NewRequest(http.MethodPost, url, bytes.NewReader(body))
	if err != nil {
		return nil, fmt.Errorf("cannot ask %s: %v", url, err)
	}
	req.Header.Set("Content-Type", contentType)
	if c.APIKey != "" {
		req.Header.Set("Authorization", "Bearer "+c.APIKey)
	}
	return send(req, paidTimeout)
}

// first200 is as much of somebody else's failure as is worth repeating.
func first200(body []byte) string {
	text := strings.TrimSpace(string(body))
	if len(text) > 200 {
		return text[:200]
	}
	return text
}
