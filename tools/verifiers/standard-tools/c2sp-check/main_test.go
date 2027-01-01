package main

import (
	"bytes"
	"crypto/mldsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/transparency-dev/formats/log"
)

const origin = "node.test/v1/log/sha256"

type key struct {
	Algorithm string `json:"algorithm"`
	Vkey      string `json:"vkey"`
}

// A checkpoint with the two ML-DSA lines, and the index that lists their keys.
func fixture(t *testing.T) (cp *log.Checkpoint, raw []byte, keys []key) {
	t.Helper()
	root := sha256.Sum256([]byte("root"))
	cp = &log.Checkpoint{Origin: origin, Size: 5, Hash: root[:]}
	text := fmt.Sprintf("%s\n5\n%s\n", origin, base64.StdEncoding.EncodeToString(root[:]))
	out := text + "\n"
	for i, l := range pqLines {
		sk, err := mldsa.NewPrivateKey(l.params, bytes.Repeat([]byte{byte(i + 1)}, 32))
		if err != nil {
			t.Fatal(err)
		}
		kb := append(append([]byte{}, l.typ...), sk.PublicKey().Bytes()...)
		h := sha256.Sum256(append([]byte(origin+"\n"), kb...))
		msg := []byte(text)
		var ts []byte
		if l.algorithm == "ml-dsa-44-cosignature" {
			ts = binary.BigEndian.AppendUint64(nil, 1_796_000_000)
			msg = append([]byte("subtree/v1\n\x00"), byte(len(origin)))
			msg = append(append(msg, origin...), ts...)
			msg = append(append(msg, byte(len(origin))), origin...)
			msg = binary.BigEndian.AppendUint64(msg, 0)
			msg = binary.BigEndian.AppendUint64(msg, cp.Size)
			msg = append(msg, cp.Hash...)
		}
		sig, err := sk.Sign(nil, msg, &mldsa.Options{})
		if err != nil {
			t.Fatal(err)
		}
		line := append(append(append([]byte{}, h[:4]...), ts...), sig...)
		out += fmt.Sprintf("\u2014 %s %s\n", origin, base64.StdEncoding.EncodeToString(line))
		vkey := fmt.Sprintf("%s+%x+%s", origin, h[:4], base64.StdEncoding.EncodeToString(kb))
		keys = append(keys, key{l.algorithm, vkey})
	}
	return cp, []byte(out), keys
}

func serve(t *testing.T, status int, body string) string {
	t.Helper()
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(status)
		_, _ = w.Write([]byte(body))
	}))
	t.Cleanup(s.Close)
	return s.URL
}

func index(keys []key) string {
	b, _ := json.Marshal(map[string]any{"keys": keys})
	return string(b)
}

func TestBothLinesAreChecked(t *testing.T) {
	cp, raw, keys := fixture(t)
	var out strings.Builder
	if err := checkPQ(serve(t, 200, index(keys)), raw, cp, &out); err != nil {
		t.Fatal(err)
	}
	for _, l := range pqLines {
		if !strings.Contains(out.String(), "PASS "+l.algorithm+" line") || !strings.Contains(out.String(), "PASS CONTROL "+l.algorithm) {
			t.Errorf("%s was not checked:\n%s", l.algorithm, out.String())
		}
	}
}

// What leaves a line unchecked is an error, never a pass.
func TestNothingCheckedIsAnError(t *testing.T) {
	cp, raw, keys := fixture(t)
	good := index(keys)
	swap := func(i int, f func(string) string) string {
		k := append([]key{}, keys...)
		k[i].Vkey = f(k[i].Vkey)
		return index(k)
	}
	lines := strings.SplitAfter(string(raw), "\n")
	for name, c := range map[string]struct {
		status int
		body   string
		raw    []byte
	}{
		"no keys":             {200, `{"keys": []}`, raw},
		"no key list":         {200, `{}`, raw},
		"an error as JSON":    {503, `{"code": "sha256_twin_unavailable"}`, raw},
		"a status, good keys": {503, good, raw},
		"not JSON":            {200, "oops", raw},
		"nothing":             {200, "", raw},
		"one key only":        {200, index(keys[:1]), raw},
		"the other key only":  {200, index(keys[1:]), raw},
		"a key twice":         {200, index(append(keys, keys[0])), raw},
		"a vkey in two parts": {200, swap(0, func(string) string { return "name+id" }), raw},
		"a vkey of no base64": {200, swap(1, func(string) string { return origin + "+00000000+!" }), raw},
		"another key id":      {200, swap(1, func(v string) string { return strings.Replace(v, "+", "+0", 1) }), raw},
		"another name":        {200, swap(0, func(v string) string { return "x" + v }), raw},
		"no ML-DSA-44 line":   {200, good, []byte(strings.Join(append(append([]string{}, lines[:4]...), lines[5:]...), ""))},
		"no ML-DSA-65 line":   {200, good, []byte(strings.Join(lines[:5], ""))},
		"a line twice":        {200, good, append(append([]byte{}, raw...), lines[4]...)},
		"a changed size":      {200, good, bytes.Replace(raw, []byte("\n5\n"), []byte("\n6\n"), 1)},
		"no signature lines":  {200, good, []byte("text\n")},
	} {
		var out strings.Builder
		if err := checkPQ(serve(t, c.status, c.body), c.raw, cp, &out); err == nil {
			t.Errorf("%s: passed\n%s", name, out.String())
		}
	}
	// A line of a few bytes: the signature is not there to slice.
	short := strings.Split(lines[4], " ")
	b, _ := base64.StdEncoding.DecodeString(strings.TrimSpace(short[2]))
	cut := strings.Replace(string(raw), strings.TrimSpace(short[2]), base64.StdEncoding.EncodeToString(b[:8]), 1)
	if err := checkPQ(serve(t, 200, good), []byte(cut), cp, &strings.Builder{}); err == nil {
		t.Error("a short line passed")
	}
}
