// c2sp-check: verify emem's SHA-256 twin log with off-the-shelf C2SP client
// libraries only: the checkpoint's signed note (golang.org/x/mod/sumdb/note,
// via transparency-dev/tessera's client.FetchCheckpoint), an inclusion proof
// built from tlog-tiles (tessera client.ProofBuilder) and checked with
// transparency-dev/merkle, an entry bundle (tessera client.GetEntryBundle),
// and a consistency proof between two checkpoints. With -pq-index, Go's
// standard crypto/mldsa (Go 1.26 and later) also checks the two ML-DSA lines,
// which must both be there. The first check that fails, or cannot run, ends
// the program with FAIL and exit 1.
//
// Run, with Go 1.27 (the modules are fetched by Go and pinned in go.sum):
//
//	go run . -url http://127.0.0.1:5128/v1/log/sha256/ -origin <checkpoint origin> \
//	  -vkey "<the ed25519 vkey from GET /v1/log/sha256>" -leaf <i> -record <record bytes> \
//	  [-pq-index http://127.0.0.1:5128/v1/log/sha256] [-old <an earlier checkpoint file>]
package main

import (
	"bytes"
	"context"
	"crypto/mldsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"runtime"
	"strings"
	"time"

	"github.com/transparency-dev/formats/log"
	"github.com/transparency-dev/merkle/proof"
	"github.com/transparency-dev/merkle/rfc6962"
	"github.com/transparency-dev/tessera/client"
	"golang.org/x/mod/sumdb/note"
)

// The ML-DSA lines a checkpoint must carry, with the type bytes of each key.
var pqLines = []struct {
	algorithm string
	params    mldsa.Parameters
	typ       []byte
	sigLen    int
}{
	// A CosignedSubtree (c2sp.org/tlog-cosignature): an 8-byte timestamp,
	// then the signature.
	{"ml-dsa-44-cosignature", mldsa.MLDSA44(), []byte{0x06}, 8 + mldsa.MLDSA44().SignatureSize()},
	{"ml-dsa-65", mldsa.MLDSA65(), append([]byte{0xff}, "emem.dev/note-signature/ml-dsa-65"...), mldsa.MLDSA65().SignatureSize()},
}

// checkPQ verifies the two ML-DSA lines of a checkpoint with Go's standard
// crypto/mldsa: the type 0x06 cosignature and the type 0xff ML-DSA-65 line
// over the note text. Both must be there. Anything that keeps a line from
// being checked is an error.
func checkPQ(indexURL string, raw []byte, cp *log.Checkpoint, out io.Writer) error {
	resp, err := http.Get(indexURL)
	if err != nil {
		return fmt.Errorf("index: %v", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("index: the node answered %s", resp.Status)
	}
	var idx struct {
		Keys []struct {
			Algorithm string `json:"algorithm"`
			Vkey      string `json:"vkey"`
		} `json:"keys"`
	}
	if err := json.NewDecoder(io.LimitReader(resp.Body, 1<<20)).Decode(&idx); err != nil {
		return fmt.Errorf("index: %v", err)
	}
	split := bytes.LastIndex(raw, []byte("\n\n"))
	if split < 0 {
		return errors.New("the checkpoint has no signature lines")
	}
	text, sigs := raw[:split+1], raw[split+2:]
	if len(cp.Origin) > 255 {
		return errors.New("the origin is longer than a cosignature can name")
	}
	for _, want := range pqLines {
		var vkeys []string
		for _, k := range idx.Keys {
			if k.Algorithm == want.algorithm {
				vkeys = append(vkeys, k.Vkey)
			}
		}
		if len(vkeys) != 1 {
			return fmt.Errorf("the index lists %d %s keys, not one", len(vkeys), want.algorithm)
		}
		parts := strings.SplitN(vkeys[0], "+", 3)
		if len(parts) != 3 {
			return fmt.Errorf("%s vkey is not name+id+key", want.algorithm)
		}
		if parts[0] != cp.Origin {
			return fmt.Errorf("%s vkey is named %q, the checkpoint's origin is %q", want.algorithm, parts[0], cp.Origin)
		}
		kb, err := base64.StdEncoding.DecodeString(parts[2])
		if err != nil || !bytes.HasPrefix(kb, want.typ) {
			return fmt.Errorf("%s vkey has another type", want.algorithm)
		}
		pk, err := mldsa.NewPublicKey(want.params, kb[len(want.typ):])
		if err != nil {
			return fmt.Errorf("%s key: %v", want.algorithm, err)
		}
		h := sha256.Sum256(append([]byte(parts[0]+"\n"), kb...))
		if parts[1] != hex.EncodeToString(h[:4]) {
			return fmt.Errorf("%s vkey's key id is not its name and key's", want.algorithm)
		}
		var found [][]byte
		for _, line := range strings.Split(strings.TrimSpace(string(sigs)), "\n") {
			f := strings.SplitN(line, " ", 3)
			if len(f) != 3 || f[0] != "\u2014" || f[1] != parts[0] {
				continue
			}
			sb, err := base64.StdEncoding.DecodeString(f[2])
			if err != nil || len(sb) < 4 || !bytes.Equal(sb[:4], h[:4]) {
				continue
			}
			found = append(found, sb[4:])
		}
		if len(found) != 1 {
			return fmt.Errorf("%d %s lines in the checkpoint, not one", len(found), want.algorithm)
		}
		msg, sig := text, found[0]
		if len(sig) != want.sigLen {
			return fmt.Errorf("%s line: %d bytes, not %d", want.algorithm, len(sig), want.sigLen)
		}
		if want.algorithm == "ml-dsa-44-cosignature" {
			ts := binary.BigEndian.Uint64(sig[:8])
			sig = sig[8:]
			var m []byte
			m = append(m, "subtree/v1\n\x00"...)
			m = append(m, byte(len(parts[0])))
			m = append(m, parts[0]...)
			m = binary.BigEndian.AppendUint64(m, ts)
			m = append(m, byte(len(cp.Origin)))
			m = append(m, cp.Origin...)
			m = binary.BigEndian.AppendUint64(m, 0)
			m = binary.BigEndian.AppendUint64(m, cp.Size)
			m = append(m, cp.Hash...)
			msg = m
			fmt.Fprintf(out, "ml-dsa-44 cosignature: timestamp %d (%s)\n", ts, time.Unix(int64(ts), 0).UTC().Format(time.RFC3339))
		}
		if err := mldsa.Verify(pk, msg, sig, nil); err != nil {
			return fmt.Errorf("%s line: %v", want.algorithm, err)
		}
		fmt.Fprintf(out, "PASS %s line verified by Go %s crypto/mldsa (%d-byte signature)\n", want.algorithm, runtime.Version(), len(sig))
		bad := append([]byte{}, msg...)
		bad[len(bad)-1] ^= 1
		if mldsa.Verify(pk, bad, sig, nil) == nil {
			return fmt.Errorf("CONTROL %s: a changed byte still verified", want.algorithm)
		}
		fmt.Fprintf(out, "PASS CONTROL %s: a changed byte fails\n", want.algorithm)
	}
	return nil
}

func fail(format string, a ...any) {
	fmt.Printf("FAIL "+format+"\n", a...)
	os.Exit(1)
}

func main() {
	base := flag.String("url", "", "the log prefix, e.g. http://127.0.0.1:5128/v1/log/sha256/")
	vkey := flag.String("vkey", "", "the log's Ed25519 vkey")
	origin := flag.String("origin", "", "the checkpoint origin")
	leaf := flag.Uint64("leaf", 0, "the entry index to prove")
	record := flag.String("record", "", "a file holding the record bytes at -leaf (from /v1/log/entries)")
	old := flag.String("old", "", "an earlier checkpoint file, to prove consistency from")
	pqIndex := flag.String("pq-index", "", "the /v1/log/sha256 index URL: also check the ML-DSA lines with Go's crypto/mldsa")
	flag.Parse()
	ctx := context.Background()

	u, err := url.Parse(*base)
	if err != nil {
		fail("url: %v", err)
	}
	f, err := client.NewHTTPFetcher(u, http.DefaultClient)
	if err != nil {
		fail("fetcher: %v", err)
	}
	v, err := note.NewVerifier(*vkey)
	if err != nil {
		fail("vkey: %v", err)
	}
	cp, raw, n, err := client.FetchCheckpoint(ctx, f.ReadCheckpoint, v, *origin)
	if err != nil {
		fail("checkpoint: %v", err)
	}
	fmt.Printf("checkpoint: origin %s, size %d, root %s, %d signature lines, verified by %d known key(s): %s\n",
		cp.Origin, cp.Size, base64.StdEncoding.EncodeToString(cp.Hash), len(n.Sigs)+len(n.UnverifiedSigs), len(n.Sigs), n.Sigs[0].Name)
	fmt.Println("PASS checkpoint signature (note.Open with the Ed25519 vkey)")

	if *leaf >= cp.Size {
		fail("leaf %d is not below the checkpoint's size %d", *leaf, cp.Size)
	}
	pb, err := client.NewProofBuilder(ctx, cp.Size, f.ReadTile)
	if err != nil {
		fail("proof builder: %v", err)
	}
	ip, err := pb.InclusionProof(ctx, *leaf)
	if err != nil {
		fail("inclusion proof from tiles: %v", err)
	}
	rec, err := os.ReadFile(*record)
	if err != nil {
		fail("record: %v", err)
	}
	entry := sha256.Sum256(rec)
	leafHash := rfc6962.DefaultHasher.HashLeaf(entry[:])
	if err := proof.VerifyInclusion(rfc6962.DefaultHasher, *leaf, cp.Size, leafHash, ip, cp.Hash); err != nil {
		fail("inclusion: %v", err)
	}
	fmt.Printf("PASS inclusion of entry %d (record %d bytes, entry sha256 %x) in size %d, %d hashes read from tiles\n",
		*leaf, len(rec), entry[:], cp.Size, len(ip))
	bad := append([]byte{}, leafHash...)
	bad[0] ^= 1
	if proof.VerifyInclusion(rfc6962.DefaultHasher, *leaf, cp.Size, bad, ip, cp.Hash) == nil {
		fail("CONTROL: a changed leaf still verified")
	}
	fmt.Println("PASS CONTROL inclusion: a changed byte fails")

	bundle, err := client.GetEntryBundle(ctx, f.ReadEntryBundle, *leaf/256, cp.Size)
	if err != nil {
		fail("entry bundle: %v", err)
	}
	if *leaf%256 >= uint64(len(bundle.Entries)) {
		fail("entry bundle %d holds %d entries, not entry %d", *leaf/256, len(bundle.Entries), *leaf)
	}
	got := bundle.Entries[*leaf%256]
	if !bytes.Equal(got, entry[:]) {
		fail("entry bundle holds %x, not the record's sha256", got)
	}
	fmt.Printf("PASS entry bundle %d holds %d entries; entry %d is the record's sha256\n", *leaf/256, len(bundle.Entries), *leaf)

	if *pqIndex != "" {
		if err := checkPQ(*pqIndex, raw, cp, os.Stdout); err != nil {
			fail("%v", err)
		}
	}

	if *old != "" {
		ob, err := os.ReadFile(*old)
		if err != nil {
			fail("old checkpoint: %v", err)
		}
		ocp, _, _, err := log.ParseCheckpoint(ob, *origin, v)
		if err != nil {
			fail("old checkpoint: %v", err)
		}
		cproof, err := pb.ConsistencyProof(ctx, ocp.Size, cp.Size)
		if err != nil {
			fail("consistency proof from tiles: %v", err)
		}
		if err := proof.VerifyConsistency(rfc6962.DefaultHasher, ocp.Size, cp.Size, cproof, ocp.Hash, cp.Hash); err != nil {
			fail("consistency: %v", err)
		}
		fmt.Printf("PASS consistency from size %d to %d, %d hashes read from tiles\n", ocp.Size, cp.Size, len(cproof))
	}
}
