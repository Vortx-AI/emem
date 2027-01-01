#!/usr/bin/env bash
# Check emem's receipts, facts, log proofs and time anchors with standard
# tools only: curl, jq, openssl, b3sum, and bash with coreutils (printf, sed,
# tr, cut, head, tail, wc, od, base32, base64, cmp). No emem code runs here.
#
# OpenSSL has no BLAKE3 (3.0 to 3.5 alike), so every step that hashes with
# BLAKE3 uses b3sum, the BLAKE3 team's own command-line tool (Debian and
# Ubuntu package `b3sum`, or `cargo install b3sum`). The SHA-256 twin log
# (`checkpoint`, `twin-inclusion`) needs no b3sum.
#
# Usage: recipes.sh <command> <node URL> [argument]
#   receipt <url> <response.json>   a receipt's Ed25519 signature (preimage v2)
#   fact <url> <fact_cid>           a fact's content id from its bytes
#   sth <url>                       the BLAKE3 tree head's Ed25519 signature
#   inclusion <url> <leaf_index>    a BLAKE3 inclusion proof against a signed head
#   checkpoint <url>                the SHA-256 twin's C2SP checkpoint, Ed25519 line
#   twin-inclusion <url> <leaf>     the twin's tlog-proof for one entry, OpenSSL only
#   anchor <url> <leaf_index>       RFC 3161 tokens over a head of this log that
#                                   holds the leaf
#
# A PASS line is a check that can fail: it runs again on one changed byte and
# must fail then (the CONTROL line after it). An "ok" line is a comparison the
# next PASS depends on. The first FAIL stops the recipe with exit 1.
#
# The node is not trusted. Every value from it, or from a file, is matched
# against the form it must have before it is used in arithmetic, a test or a
# command, and nothing it sends is printed unless it is plain ASCII.
set -u
export LC_ALL=C
B3SUM=${B3SUM:-b3sum}
OPENSSL=${OPENSSL:-openssl}
TSA_ROOTS=${TSA_ROOTS:-$(cd "$(dirname "$0")" && pwd)/roots}
# The SHA-256 of the two roots emem pins. Without roots/ beside it, the
# script takes the roots from this machine's own list of trusted certificates
# (CA_BUNDLE names another one), and only a certificate with this hash counts.
DIGICERT_SHA256=552f7bdcf1a7af9e6ce672017f4f12abf77240c78e761ac203d1d9d20ac89988
SECTIGO_SHA256=e793c9b02fd8aa13e21c31228accb08119643b749c898964b1746d46c3d4cbd2
W=$(mktemp -d) || exit 1
trap 'rm -rf "$W"' EXIT
OK="Signature Verified Successfully"

pass() { echo "PASS $*"; }
ok() { echo "ok   $*"; }
# Every check that fails stops the recipe.
die() {
  echo "FAIL $*"
  exit 1
}
# $1 is the label; the rest is a check that must now fail.
control() {
  local label=$1
  shift
  if "$@" >/dev/null 2>&1; then die "CONTROL $label: a changed byte still passed"; else pass "CONTROL $label: a changed byte fails"; fi
}
tools() {
  local t
  for t in "$@"; do command -v "$t" >/dev/null 2>&1 || die "this recipe needs $t"; done
}

# ---- the form a value must have ------------------------------------------
# No leading zero (bash reads one as octal), and at most 18 digits (fits 64 bits).
NUM='^(0|[1-9][0-9]{0,17})$'
B32='^[a-z2-7]+$'
HASH64='^[A-Za-z0-9+/]{43}=$'
TEXT='^[ -~]*$'
# At most 80 characters of a value, with every other byte as "?".
clean() { printf '%.80s' "${1//[^ -~]/?}"; }
need() { # value pattern label
  [[ $1 =~ $2 ]] || die "$3 has a form it cannot have: $(clean "$1")"
}
# A string or a number from a JSON file, in $V.
jstr() { # file path label pattern
  V=$(jq -er "$2 | select($ASCII)" "$1" 2>/dev/null) || die "$3 is missing, or is not plain text"
  need "$V" "$4" "$3"
}
jnum() { # file path label
  V=$(jq -er "$2 | numbers" "$1" 2>/dev/null) || die "$3 is missing, or is not a number"
  need "$V" "$NUM" "$3"
}
jtest() { # file condition label
  jq -e "$2" "$1" >/dev/null 2>&1 || die "$3"
}
ASCII='(type == "string" and (explode | all(. >= 32 and . <= 126)))'
BYTE='(type == "number" and . >= 0 and . <= 255 and . == floor)'
one_document() { # file label
  jq -es 'length == 1' "$1" >/dev/null 2>&1 || die "$2: not one JSON document"
}
# A response with status 200 and a body, or the recipe stops.
fetch() { # url file label [curl arguments]
  local url=$1 out=$2 label=$3 code
  shift 3
  rm -f "$out"
  code=$(curl -sg --proto '=http,https' --max-time 120 --max-filesize 64000000 -o "$out" -w '%{http_code}' "$@" "$url") ||
    die "$label: curl could not read $url"
  [ "$code" = 200 ] || die "$label: $url answered $(clean "$code")"
  [ -s "$out" ] || die "$label: $url sent no bytes"
}
fetch_json() {
  fetch "$@"
  one_document "$2" "$3"
}

# Hex text to raw bytes on stdout.
hexbin() { printf "$(printf '%s' "$1" | sed 's/\(..\)/\\x\1/g')"; }
hexof() { od -An -tx1 "$@" | tr -d ' \n'; }
u32le() { hexbin "$(printf '%02x%02x%02x%02x' $(($1 & 255)) $((($1 >> 8) & 255)) $((($1 >> 16) & 255)) $((($1 >> 24) & 255)))"; }
u64be() { hexbin "$(printf '%016x' "$1")"; }
# emem's base32: RFC 4648, lowercase, no padding. stdin to stdout.
b32d() {
  local n=0 s
  s=$(tr 'a-z' 'A-Z')
  while [ $(((${#s} + n) % 8)) -ne 0 ]; do n=$((n + 1)); done
  { printf '%s' "$s"; printf '%*s' "$n" '' | tr ' ' '='; } | base32 -d
}
b32e() { base32 -w0 | tr -d '=' | tr 'A-Z' 'a-z'; }
size() { wc -c <"$1" | tr -d ' '; }
# Change the first byte of a file.
flip() {
  local b
  b=$(head -c1 "$1" | od -An -tu1 | tr -d ' ')
  { hexbin "$(printf '%02x' $((b ^ 1)))"; tail -c +2 "$1"; } >"$1.x" && mv "$1.x" "$1"
}

# The PreimageV1 stream (protocol.md 7.1): "emem.preimage.v1", a zero byte,
# the domain, then tag || u32-LE length || bytes for each segment.
pre_open() { printf 'emem.preimage.v1\0'; u32le "${#1}"; printf '%s' "$1"; }
seg_file() { hexbin "$(printf '%02x' "$1")"; u32le "$(size "$2")"; cat "$2"; }
seg_text() { printf '%s' "$2" >"$W/seg"; seg_file "$1" "$W/seg"; }
# A list segment: tag || u32-LE count || (u32-LE length || bytes) per item.
seg_list() {
  local tag=$1
  shift
  hexbin "$(printf '%02x' "$tag")"
  u32le "$#"
  for item in "$@"; do u32le "$(printf '%s' "$item" | wc -c)"; printf '%s' "$item"; done
}

# A raw 32-byte Ed25519 key as an SPKI PEM, which OpenSSL reads.
ed25519_pem() {
  printf -- '-----BEGIN PUBLIC KEY-----\n%s\n-----END PUBLIC KEY-----\n' \
    "$({ hexbin 302a300506032b6570032100; cat "$1"; } | base64 -w0)"
}
# Prints OpenSSL's verdict; succeeds only on a valid signature.
ed25519_verify() { # key.bin message.bin sig.bin
  local out
  ed25519_pem "$1" >"$W/key.pem"
  out=$("$OPENSSL" pkeyutl -verify -pubin -inkey "$W/key.pem" -rawin -in "$2" -sigfile "$3" 2>&1 | head -1)
  echo "$out"
  [ "$out" = "$OK" ]
}

# A CBOR text string: its head (major type 3), then the bytes.
cbor_text() {
  local n=${#1}
  if [ "$n" -lt 24 ]; then hexbin "$(printf '%02x' $((0x60 + n)))"
  elif [ "$n" -lt 256 ]; then hexbin "78$(printf '%02x' "$n")"
  else hexbin "79$(printf '%04x' "$n")"; fi
  printf '%s' "$1"
}

# base32 text to a file of exactly `bytes` bytes, in its one canonical form.
b32file() { # text bytes file label
  need "$1" "$B32" "$4"
  printf '%s' "$1" | b32d >"$3" 2>/dev/null || die "$4 is not base32"
  [ "$(size "$3")" = "$2" ] && [ "$(b32e <"$3")" = "$1" ] || die "$4 is not $2 bytes in base32"
}
# base64 text to a file.
b64file() { # text file label
  need "$1" '^[A-Za-z0-9+/]+={0,2}$' "$3"
  printf '%s' "$1" | base64 -d >"$2" 2>/dev/null || die "$3 is not base64"
}
# A JSON array of 0..255, at a path of a file, to a file of raw bytes.
intsfile() { # file path out
  hexbin "$(jq -r "$2 | .[] | floor" "$1" | while read -r n; do printf '%02x' "$n"; done)" >"$3"
}

# The responder key /.well-known/emem.json publishes: $PUB, raw in $W/pub.bin.
published_key() {
  fetch_json "$1/.well-known/emem.json" "$W/emem.json" "the published key"
  jstr "$W/emem.json" .responder.pubkey_b32 "the published key" "$B32"
  PUB=$V
  b32file "$PUB" 32 "$W/pub.bin" "the published key"
}

# 1. A receipt (preimage_version 2) in a response that holds `.receipt`.
recipe_receipt() {
  local url=$1 r=$W/receipt.json k v n
  tools "$B3SUM"
  one_document "$2" receipt
  jq -ec '.receipt | objects' "$2" >"$r" 2>/dev/null || die "receipt: the file holds no receipt"
  jtest "$r" '.preimage_version == 2' "receipt: this recipe rebuilds preimage_version 2 only"
  for k in scope as_of edge_cids field; do
    jtest "$r" "(.$k == null) or (.$k == [])" "receipt: it carries $k; rebuild that digest with tools/verifiers/emem-verify-receipt"
  done
  jtest "$r" "(.source_versions // {}) | type == \"object\" and length <= 23 and all(to_entries[]; .key != \"\" and (.key | $ASCII) and (.value | $ASCII))" \
    "receipt: source_versions has a form it cannot have"
  for k in cells fact_cids; do
    jtest "$r" ".$k | type == \"array\" and length <= 100000 and all(.[]; . != \"\" and $ASCII)" "receipt: $k has a form it cannot have"
  done
  for k in request_id served_at primitive; do jstr "$r" ".$k" "receipt: $k" "$TEXT"; done
  published_key "$url"
  jstr "$r" .responder_pubkey_b32 "receipt: the key" "$B32"
  [ "$V" = "$PUB" ] || die "receipt: not the key /.well-known/emem.json publishes"
  ok "receipt: it names the key /.well-known/emem.json publishes"
  # 0x06 manifest_hex: blake3 of the canonical CBOR map of source_versions,
  # keys in plain byte order, as 64 lowercase hex characters.
  local -a keys vals
  mapfile -t keys < <(jq -r '(.source_versions // {}) | to_entries | sort_by(.key)[] | .key' "$r")
  mapfile -t vals < <(jq -r '(.source_versions // {}) | to_entries | sort_by(.key)[] | .value' "$r")
  n=${#keys[@]}
  {
    hexbin "$(printf '%02x' $((0xa0 + n)))"
    for ((k = 0; k < n; k++)); do cbor_text "${keys[$k]}"; cbor_text "${vals[$k]}"; done
  } >"$W/manifest.cbor"
  # 0x0b merkle_hex: blake3 of the "merkle" sub-preimage, 1:root 2:u32-LE leaf
  # index 3:path 4:rule version, or 5:"" when the receipt has no proof.
  if jq -e '.merkle_proof == null' "$r" >/dev/null; then
    { pre_open merkle; seg_text 5 ""; } >"$W/merkle.pre"
  else
    jtest "$r" ".merkle_proof | (.root | type == \"array\" and length == 32 and all(.[]; $BYTE)) and (.path | type == \"array\" and length <= 64 and all(.[]; type == \"array\" and length == 32 and all(.[]; $BYTE))) and ((.version // 0) | $BYTE)" \
      "receipt: merkle_proof has a form it cannot have"
    jnum "$r" .merkle_proof.leaf_index "receipt: the proof's leaf index"
    [ "$V" -le 4294967295 ] || die "receipt: the proof's leaf index is past 32 bits"
    u32le "$V" >"$W/li.bin"
    intsfile "$r" .merkle_proof.root "$W/root.bin"
    intsfile "$r" '[.merkle_proof.path[][]]' "$W/path.bin"
    intsfile "$r" '[.merkle_proof.version // 0]' "$W/ver.bin"
    { pre_open merkle; seg_file 1 "$W/root.bin"; seg_file 2 "$W/li.bin"; seg_file 3 "$W/path.bin"; seg_file 4 "$W/ver.bin"; } >"$W/merkle.pre"
  fi
  local -a cells cids
  mapfile -t cells < <(jq -r '.cells[]' "$r")
  mapfile -t cids < <(jq -r '.fact_cids[]' "$r")
  {
    pre_open receipt
    seg_text 1 "$(jq -r .request_id "$r")"
    seg_text 2 "$(jq -r .served_at "$r")"
    if [ "$n" -gt 0 ]; then
      seg_text 6 "$("$B3SUM" --no-names "$W/manifest.cbor" | cut -c1-64)"
    fi
    seg_text 7 "$(jq -r .primitive "$r")"
    seg_list 8 "${cells[@]}"
    seg_list 9 "${cids[@]}"
    seg_text 11 "$("$B3SUM" --no-names "$W/merkle.pre" | cut -c1-64)"
  } >"$W/receipt.pre"
  "$B3SUM" --raw "$W/receipt.pre" >"$W/digest.bin"
  echo "receipt: preimage $(size "$W/receipt.pre") bytes, blake3 $(hexof "$W/digest.bin")"
  jstr "$r" .signature_b32 "receipt: the signature" "$B32"
  b32file "$V" 64 "$W/sig.bin" "receipt: the signature"
  v=$(ed25519_verify "$W/pub.bin" "$W/digest.bin" "$W/sig.bin") || die "receipt signature: openssl: $v"
  echo "receipt: openssl: $v"
  pass "receipt signature"
  flip "$W/digest.bin"
  control "receipt signature" ed25519_verify "$W/pub.bin" "$W/digest.bin" "$W/sig.bin"
}

# 2. A fact's content id: base32(blake3(the CBOR bytes the node serves)).
fact_cid_of() { "$B3SUM" --raw "$1" | b32e; }
recipe_fact() {
  local url=$1 cid=$2 got
  tools "$B3SUM"
  need "$cid" '^[a-z2-7]{52}$' "fact: the content id"
  fetch "$url/v1/facts/$cid" "$W/fact.cbor" "fact" -H 'Accept: application/cbor'
  got=$(fact_cid_of "$W/fact.cbor")
  echo "fact: $(size "$W/fact.cbor") CBOR bytes, blake3 in base32: $got"
  [ "$got" = "$cid" ] || die "fact content id"
  pass "fact content id"
  flip "$W/fact.cbor"
  control "fact content id" test "$(fact_cid_of "$W/fact.cbor")" = "$cid"
}

# The BLAKE3 tree head in a JSON file's `.sth`: it names the published key,
# and its signature is checked. The preimage is
# PreimageV1("emem.translog.sth.v1") with 1:u64-BE size, 2:root, 3:signed_at,
# 4:key. Leaves the signed size in $SIZE and the signed root in $ROOT (hex).
signed_head() { # JSON file, label
  local f=$1 label=$2 v at
  jstr "$f" .sth.root_b32 "$label: the head's root" "$B32"
  b32file "$V" 32 "$W/sth_root.bin" "$label: the head's root"
  jstr "$f" .sth.responder_pubkey_b32 "$label: the head's key" "$B32"
  b32file "$V" 32 "$W/sth_pub.bin" "$label: the head's key"
  jstr "$f" .sth.signature_b32 "$label: the head's signature" "$B32"
  b32file "$V" 64 "$W/sth.sig" "$label: the head's signature"
  jstr "$f" .sth.signed_at "$label: the head's time" "$TEXT"
  at=$V
  jnum "$f" .sth.tree_size "$label: the head's size"
  SIZE=$V
  ROOT=$(hexof "$W/sth_root.bin")
  cmp -s "$W/pub.bin" "$W/sth_pub.bin" || die "$label: the head names another key than /.well-known/emem.json publishes"
  ok "$label: the head names the key /.well-known/emem.json publishes"
  u64be "$SIZE" >"$W/sth_size.bin"
  {
    pre_open emem.translog.sth.v1
    seg_file 1 "$W/sth_size.bin"
    seg_file 2 "$W/sth_root.bin"
    seg_text 3 "$at"
    seg_file 4 "$W/sth_pub.bin"
  } >"$W/sth.pre"
  "$B3SUM" --raw "$W/sth.pre" >"$W/sth.digest"
  v=$(ed25519_verify "$W/pub.bin" "$W/sth.digest" "$W/sth.sig") || die "$label: the head's signature: openssl: $v"
  echo "$label: tree_size $SIZE, signed_at $at, openssl: $v"
  pass "$label: the head's signature"
  flip "$W/sth.digest"
  control "$label: the head's signature" ed25519_verify "$W/pub.bin" "$W/sth.digest" "$W/sth.sig"
}

# 3. The BLAKE3 tree head's signature, by the published key.
recipe_sth() {
  tools "$B3SUM"
  published_key "$1"
  fetch_json "$1/v1/log/sth" "$W/sth.json" "sth"
  signed_head "$W/sth.json" sth
}

# A node of a tree: H(0x01 || left || right). The rule is "b3" or "sha256".
node() { # rule left right out
  { hexbin 01; cat "$2" "$3"; } >"$W/pair"
  if [ "$1" = b3 ]; then "$B3SUM" --raw "$W/pair" >"$W/node"
  else "$OPENSSL" dgst -sha256 -binary "$W/pair" >"$W/node"; fi
  mv "$W/node" "$4"
}

# RFC 9162 2.1.3.2: walk an audit path from a leaf hash to a root; the path is
# the files $W/path.0 ... Every number given here has been checked.
walk() { # rule leaf.bin index size count
  local rule=$1 fn=$3 sn=$(($4 - 1)) n=$5 i=0
  cp "$2" "$W/acc"
  while [ "$i" -lt "$n" ]; do
    [ "$sn" -eq 0 ] && { echo "path-too-long"; return; }
    if [ $((fn % 2)) -eq 1 ] || [ "$fn" -eq "$sn" ]; then
      node "$rule" "$W/path.$i" "$W/acc" "$W/acc"
      while [ $((fn % 2)) -eq 0 ] && [ "$fn" -ne 0 ]; do fn=$((fn >> 1)); sn=$((sn >> 1)); done
    else
      node "$rule" "$W/acc" "$W/path.$i" "$W/acc"
    fi
    fn=$((fn >> 1)); sn=$((sn >> 1)); i=$((i + 1))
  done
  [ "$sn" -eq 0 ] || { echo "path-too-short"; return; }
  hexof "$W/acc"
}

# RFC 9162 2.1.4.2: the two roots a consistency proof makes, "first second" in
# hex; the proof is the files $W/cons.0 ...
extend() { # first.bin first second count
  local fn=$(($2 - 1)) sn=$(($3 - 1)) n=$4 i=0
  cp "$1" "$W/fr"
  # A proof from a complete subtree starts at that subtree's root.
  if [ $(($2 & ($2 - 1))) -ne 0 ]; then
    [ "$n" -gt 0 ] || { echo "proof-too-short"; return; }
    cp "$W/cons.0" "$W/fr"
    i=1
  fi
  cp "$W/fr" "$W/sr"
  while [ $((fn % 2)) -eq 1 ]; do fn=$((fn >> 1)); sn=$((sn >> 1)); done
  while [ "$i" -lt "$n" ]; do
    [ "$sn" -eq 0 ] && { echo "proof-too-long"; return; }
    if [ $((fn % 2)) -eq 1 ] || [ "$fn" -eq "$sn" ]; then
      node b3 "$W/cons.$i" "$W/fr" "$W/fr"
      node b3 "$W/cons.$i" "$W/sr" "$W/sr"
      while [ $((fn % 2)) -eq 0 ] && [ "$fn" -ne 0 ]; do fn=$((fn >> 1)); sn=$((sn >> 1)); done
    else
      node b3 "$W/sr" "$W/cons.$i" "$W/sr"
    fi
    fn=$((fn >> 1)); sn=$((sn >> 1)); i=$((i + 1))
  done
  [ "$sn" -eq 0 ] || { echo "proof-too-short"; return; }
  echo "$(hexof "$W/fr") $(hexof "$W/sr")"
}

# The base32 hashes of a JSON array to $W/<name>.0 ..., and their count in $N.
hashes() { # file path name label
  local i
  jtest "$1" "$2 | type == \"array\" and length <= 64 and all(.[]; type == \"string\")" "$4 is not a list of at most 64 hashes"
  N=$(jq "$2 | length" "$1")
  need "$N" "$NUM" "$4"
  for ((i = 0; i < N; i++)); do
    jstr "$1" "$2[$i]" "$4" "$B32"
    b32file "$V" 32 "$W/$3.$i" "$4"
  done
}

entry_bytes() { # url leaf label -> $W/entry.cbor
  fetch_json "$1/v1/log/entries?start=$2&end=$(($2 + 1))" "$W/entries.json" "$3: the entry"
  jtest "$W/entries.json" '.entries | type == "array" and length == 1 and (.[0].entry_cbor_b32 | type == "string" and (explode | length > 0 and all((. >= 97 and . <= 122) or (. >= 50 and . <= 55))))' \
    "$3: the node did not send the one entry"
  jq -j '.entries[0].entry_cbor_b32' "$W/entries.json" | b32d >"$W/entry.cbor" 2>/dev/null || die "$3: the entry is not base32"
  [ -s "$W/entry.cbor" ] || die "$3: the entry is empty"
}

# The BLAKE3 leaf hash of the entry at `leaf`, in $W/leaf.bin.
blake3_leaf() { # url leaf label
  entry_bytes "$@"
  { hexbin 00; "$B3SUM" --raw "$W/entry.cbor"; } >"$W/leafpre"
  "$B3SUM" --raw "$W/leafpre" >"$W/leaf.bin"
}

# 4. A BLAKE3 inclusion proof, against the head it comes with: the head's key
# and signature are checked first, and the size and root are the signed ones.
recipe_inclusion() {
  local url=$1 leaf=$2 got
  tools "$B3SUM"
  need "$leaf" "$NUM" "inclusion: the leaf index"
  published_key "$url"
  fetch_json "$url/v1/log/inclusion?leaf_index=$leaf" "$W/inc.json" "inclusion"
  signed_head "$W/inc.json" inclusion
  jnum "$W/inc.json" .tree_size "inclusion: the proof's size"
  [ "$V" = "$SIZE" ] || die "inclusion: the proof is for size $V and the signed head for $SIZE"
  [ "$leaf" -lt "$SIZE" ] || die "inclusion: leaf $leaf is not below the signed size $SIZE"
  blake3_leaf "$url" "$leaf" inclusion
  jstr "$W/inc.json" .entry_hash_b32 "inclusion: the entry hash" "$B32"
  [ "$("$B3SUM" --raw "$W/entry.cbor" | b32e)" = "$V" ] || die "inclusion: the entry bytes do not hash to the entry hash"
  ok "inclusion: blake3 of the entry's $(size "$W/entry.cbor") bytes is its entry hash"
  hashes "$W/inc.json" .audit_path_b32 path "inclusion: the audit path"
  got=$(walk b3 "$W/leaf.bin" "$leaf" "$SIZE" "$N")
  echo "inclusion: leaf $leaf of $SIZE, $N hashes, root $got"
  [[ $got =~ ^[0-9a-f]{64}$ ]] && [ "$got" = "$ROOT" ] || die "blake3 inclusion (signed root $ROOT)"
  pass "blake3 inclusion"
  flip "$W/leaf.bin"
  control "blake3 inclusion" test "$(walk b3 "$W/leaf.bin" "$leaf" "$SIZE" "$N")" = "$ROOT"
}

# The twin's Ed25519 checkpoint key from the vkey /v1/log/sha256 publishes,
# <name>+<hex key id>+<base64(0x01 || key)>, with its key id checked:
# SHA-256(name || 0x0A || 0x01 || key)[:4].
twin_key() { # url label
  local id
  fetch_json "$1/v1/log/sha256" "$W/twin.json" "$2: the twin's keys"
  jtest "$W/twin.json" '[.keys[] | select(.algorithm == "ed25519")] | length == 1' "$2: the twin publishes no Ed25519 key, or several"
  jstr "$W/twin.json" '.keys[] | select(.algorithm == "ed25519") | .vkey' "$2: the vkey" '^[!-*,-~]+\+[0-9a-f]{8}\+[A-Za-z0-9+/]+={0,2}$'
  [[ $V =~ ^([!-*,-~]+)\+([0-9a-f]{8})\+([A-Za-z0-9+/]+={0,2})$ ]]
  TWIN_NAME=${BASH_REMATCH[1]}
  TWIN_ID=${BASH_REMATCH[2]}
  b64file "${BASH_REMATCH[3]}" "$W/vkey.bin" "$2: the vkey"
  [ "$(size "$W/vkey.bin")" = 33 ] && [ "$(head -c1 "$W/vkey.bin" | hexof)" = 01 ] || die "$2: the vkey is not an Ed25519 key"
  tail -c 32 "$W/vkey.bin" >"$W/twin_pub.bin"
  id=$({ printf '%s\n' "$TWIN_NAME"; cat "$W/vkey.bin"; } | "$OPENSSL" dgst -sha256 -binary | head -c4 | hexof)
  [ "$id" = "$TWIN_ID" ] || die "$2: the vkey's key id is not its name and key's"
  ok "$2: the vkey's key id matches its name and key"
}

# A checkpoint file's Ed25519 line, checked. The note text is every line
# before the blank line. Of the signature lines ("<U+2014> <name> base64(key
# id || signature)"), the one whose name and key id are the vkey's; the others
# are ignored, as signed-note requires. The size and the root are read from
# the signed text: $SIZE, and $ROOT in hex.
signed_checkpoint() { # file label
  local dash n s v found=0 origin
  [ "$(tr -d '\n -~\342\200\224' <"$1" | wc -c | tr -d ' ')" = 0 ] || die "$2: the checkpoint holds other bytes than text"
  sed '/^$/,$d' "$1" >"$W/note.txt"
  while read -r dash n s; do
    [ "$dash" = "$(printf '\342\200\224')" ] && [ "$n" = "$TWIN_NAME" ] || continue
    [[ $s =~ ^[A-Za-z0-9+/]+={0,2}$ ]] || continue
    printf '%s' "$s" | base64 -d >"$W/line.bin" 2>/dev/null || continue
    [ "$(head -c4 "$W/line.bin" | hexof)" = "$TWIN_ID" ] || continue
    [ "$(size "$W/line.bin")" = 68 ] || die "$2: the Ed25519 line is not 68 bytes"
    tail -c 64 "$W/line.bin" >"$W/cp.sig"
    found=$((found + 1))
  done < <(sed '1,/^$/d' "$1")
  [ "$found" = 1 ] || die "$2: $found lines by the published Ed25519 key, not one"
  v=$(ed25519_verify "$W/twin_pub.bin" "$W/note.txt" "$W/cp.sig") || die "$2: the ed25519 line: openssl: $v"
  origin=$(sed -n 1p "$W/note.txt")
  [ "$origin" = "$TWIN_NAME" ] || die "$2: the checkpoint's origin is $(clean "$origin"), the key's name $TWIN_NAME"
  SIZE=$(sed -n 2p "$W/note.txt")
  need "$SIZE" "$NUM" "$2: the checkpoint's size"
  ROOT=$(sed -n 3p "$W/note.txt")
  need "$ROOT" "$HASH64" "$2: the checkpoint's root"
  echo "$2: origin $TWIN_NAME, size $SIZE, root $ROOT, $(grep -c "^$(printf '\342\200\224') " "$1") signature lines, openssl: $v"
  b64file "$ROOT" "$W/twin_root.bin" "$2: the checkpoint's root"
  ROOT=$(hexof "$W/twin_root.bin")
  pass "$2: the checkpoint's ed25519 line"
  flip "$W/note.txt"
  control "$2: the checkpoint's ed25519 line" ed25519_verify "$W/twin_pub.bin" "$W/note.txt" "$W/cp.sig"
}

# 5. The SHA-256 twin's checkpoint, signed with its own published key.
recipe_checkpoint() {
  twin_key "$1" checkpoint
  fetch "$1/v1/log/sha256/checkpoint" "$W/checkpoint" "checkpoint"
  signed_checkpoint "$W/checkpoint" checkpoint
}

# 6. The twin's inclusion proof (c2sp.org/tlog-proof), with OpenSSL alone:
# entry = SHA-256(record), leaf = SHA-256(0x00 || entry).
recipe_twin_inclusion() {
  local url=$1 leaf=$2 n=0 got h
  need "$leaf" "$NUM" "twin-inclusion: the leaf index"
  twin_key "$url" twin-inclusion
  fetch "$url/v1/log/sha256/proof?leaf_index=$leaf" "$W/proof" "twin-inclusion"
  [ "$(sed -n 1p "$W/proof")" = "c2sp.org/tlog-proof@v1" ] && [ "$(sed -n 2p "$W/proof")" = "index $leaf" ] ||
    die "twin-inclusion: not a tlog-proof for index $leaf"
  sed '1,/^$/d' "$W/proof" >"$W/proof_checkpoint"
  signed_checkpoint "$W/proof_checkpoint" twin-inclusion
  [ "$leaf" -lt "$SIZE" ] || die "twin-inclusion: leaf $leaf is not below the signed size $SIZE"
  entry_bytes "$url" "$leaf" twin-inclusion
  { hexbin 00; "$OPENSSL" dgst -sha256 -binary "$W/entry.cbor"; } >"$W/leafpre"
  "$OPENSSL" dgst -sha256 -binary "$W/leafpre" >"$W/leaf.bin"
  sed -n '3,/^$/p' "$W/proof" | sed '/^$/d' >"$W/hashes"
  while read -r h; do
    [ "$n" -lt 64 ] || die "twin-inclusion: more than 64 hashes"
    need "$h" "$HASH64" "twin-inclusion: a hash"
    b64file "$h" "$W/path.$n" "twin-inclusion: a hash"
    n=$((n + 1))
  done <"$W/hashes"
  got=$(walk sha256 "$W/leaf.bin" "$leaf" "$SIZE" "$n")
  echo "twin-inclusion: record $(size "$W/entry.cbor") bytes, sha256 $("$OPENSSL" dgst -sha256 -r "$W/entry.cbor" | cut -c1-64), leaf $leaf of $SIZE, $n hashes, root $got"
  [[ $got =~ ^[0-9a-f]{64}$ ]] && [ "$got" = "$ROOT" ] || die "sha256 inclusion (signed root $ROOT)"
  pass "sha256 inclusion"
  flip "$W/leaf.bin"
  control "sha256 inclusion" test "$(walk sha256 "$W/leaf.bin" "$leaf" "$SIZE" "$n")" = "$ROOT"
}

# 7. RFC 3161 tokens over a head of this log that holds the leaf, each checked
# by OpenSSL against the root emem pins for that authority. The stamped text
# must name the published key and a size above the leaf; the leaf's audit path
# must end at its root; and a consistency proof must join that root to a head
# the published key signed.
ts_verify() { "$OPENSSL" ts -verify -data "$1" -in "$2" -CAfile "$3" 2>&1 | grep -qx 'Verification: OK'; }

# An authority's root as PEM in $W/root.pem: the file of the repository, or the
# certificate with the pinned hash in this machine's list.
root_pem() { # DER file, SHA-256, label
  local b c
  if [ -s "$1" ]; then
    "$OPENSSL" x509 -inform DER -in "$1" -out "$W/root.pem" 2>/dev/null || die "$3: the pinned root does not read"
    return
  fi
  [ -n "$2" ] || die "$3: no pinned root"
  for b in ${CA_BUNDLE:+"$CA_BUNDLE"} /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt /etc/ssl/cert.pem; do
    [ -r "$b" ] || continue
    rm -f "$W"/ca.*
    awk -v w="$W" '/^-----BEGIN CERTIFICATE-----/ { f = w "/ca." ++n } f { print > f } /^-----END CERTIFICATE-----/ { close(f); f = "" }' "$b"
    for c in "$W"/ca.*; do
      [ "$("$OPENSSL" x509 -in "$c" -outform DER 2>/dev/null | "$OPENSSL" dgst -sha256 -r | cut -c1-64)" = "$2" ] || continue
      mv "$c" "$W/root.pem"
      ok "$3: the root is the pinned one, from $b"
      return
    done
  done
  die "$3: no root with SHA-256 $2 on this machine; set CA_BUNDLE to a PEM file that holds it"
}

# The stamped text, line by line: $A_SIZE, and the root raw in $W/anchor_root.bin.
anchor_text() { # leaf label
  local -a L
  mapfile -t L <"$W/message.txt"
  need "${L[0]-}" '^emem\.anchor\.v[12]$' "$2: the text's version"
  need "${L[1]-}" '^log [a-z2-7]{52}$' "$2: the text's log line"
  need "${L[2]-}" '^size (0|[1-9][0-9]{0,17})$' "$2: the text's size line"
  need "${L[3]-}" '^root [a-z2-7]{52}$' "$2: the text's root line"
  A_SIZE=${L[2]#size }
  {
    printf '%s\n%s\n%s\n%s\n' "${L[0]}" "${L[1]}" "${L[2]}" "${L[3]}"
    if [ "${L[0]}" = emem.anchor.v2 ]; then
      need "${L[4]-}" '^sha256 [A-Za-z0-9+/]{43}=$' "$2: the text's sha256 line"
      need "${L[5]-}" '^origin [!-~]+$' "$2: the text's origin line"
      printf '%s\n%s\n' "${L[4]}" "${L[5]}"
    fi
  } >"$W/message.want"
  cmp -s "$W/message.txt" "$W/message.want" || die "$2: the stamped text has other lines than its version's"
  [ "${L[1]#log }" = "$PUB" ] || die "$2: the stamped text names log ${L[1]#log }, not the published key"
  [ "$1" -lt "$A_SIZE" ] || die "$2: the stamped size $A_SIZE does not hold leaf $1"
  b32file "${L[3]#root }" 32 "$W/anchor_root.bin" "$2: the stamped root"
  echo "$2: the text (${L[0]}, $(size "$W/message.txt") bytes) names the published key, size $A_SIZE"
}

recipe_anchor() {
  local url=$1 leaf=$2 count i tsa root hash want got
  tools "$B3SUM" awk
  need "$leaf" "$NUM" "anchor: the leaf index"
  published_key "$url"
  fetch_json "$url/v1/log/anchors?covering=$leaf" "$W/anchors.json" "anchor"
  jtest "$W/anchors.json" '.anchors | type == "array" and length > 0 and length <= 64' "anchor: no anchor covers leaf $leaf on $url"
  count=$(jq '.anchors | length' "$W/anchors.json")
  need "$count" "$NUM" "anchor: the count"
  fetch_json "$url/v1/log/sth" "$W/sth.json" "anchor: the head"
  signed_head "$W/sth.json" anchor
  blake3_leaf "$url" "$leaf" anchor
  for ((i = 0; i < count; i++)); do
    jstr "$W/anchors.json" ".anchors[$i].tsa" "anchor: the authority" '^[a-z0-9-]{1,32}$'
    tsa=$V
    jq -ej ".anchors[$i].message | strings" "$W/anchors.json" >"$W/message.txt" || die "anchor $tsa: no stamped text"
    anchor_text "$leaf" "anchor $tsa"
    want=$(hexof "$W/anchor_root.bin")
    # The leaf is in the stamped head.
    fetch_json "$url/v1/log/inclusion?leaf_index=$leaf&tree_size=$A_SIZE" "$W/inc.json" "anchor $tsa: the inclusion proof"
    hashes "$W/inc.json" .audit_path_b32 path "anchor $tsa: the audit path"
    got=$(walk b3 "$W/leaf.bin" "$leaf" "$A_SIZE" "$N")
    [[ $got =~ ^[0-9a-f]{64}$ ]] && [ "$got" = "$want" ] || die "anchor $tsa: leaf $leaf is not in the stamped head ($got, not $want)"
    ok "anchor $tsa: leaf $leaf is in the stamped head of $A_SIZE"
    # The stamped head is a prefix of the signed one.
    if [ "$A_SIZE" = "$SIZE" ]; then
      [ "$want" = "$ROOT" ] || die "anchor $tsa: the stamped root is not the signed head's"
      ok "anchor $tsa: the stamped head is the signed head"
    else
      [ "$A_SIZE" -lt "$SIZE" ] || die "anchor $tsa: the stamped size $A_SIZE is past the signed head's $SIZE"
      fetch_json "$url/v1/log/consistency?first=$A_SIZE&second=$SIZE" "$W/cons.json" "anchor $tsa: the consistency proof"
      hashes "$W/cons.json" .consistency_proof_b32 cons "anchor $tsa: the consistency proof"
      got=$(extend "$W/anchor_root.bin" "$A_SIZE" "$SIZE" "$N")
      [ "$got" = "$want $ROOT" ] || die "anchor $tsa: the stamped head is not a prefix of the signed head of $SIZE"
      ok "anchor $tsa: the stamped head is a prefix of the signed head of $SIZE"
    fi
    jstr "$W/anchors.json" ".anchors[$i].response_b64" "anchor $tsa: the token" '^[A-Za-z0-9+/]+={0,2}$'
    b64file "$V" "$W/token.tsr" "anchor $tsa: the token"
    case $tsa in
      digicert) root=$TSA_ROOTS/digicert-trusted-root-g4.der hash=$DIGICERT_SHA256 ;;
      sectigo) root=$TSA_ROOTS/usertrust-rsa-certification-authority.der hash=$SECTIGO_SHA256 ;;
      *) root=${TSA_ROOT_DER:-} hash= ;;
    esac
    root_pem "$root" "$hash" "anchor $tsa"
    ts_verify "$W/message.txt" "$W/token.tsr" "$W/root.pem" || die "anchor $tsa: openssl ts -verify"
    echo "anchor $tsa: root $("$OPENSSL" x509 -in "$W/root.pem" -noout -subject | sed 's/^subject=//')"
    "$OPENSSL" ts -reply -in "$W/token.tsr" -text 2>/dev/null | grep -E '^(Time stamp|Hash Algorithm):' | while read -r v; do echo "anchor $tsa:   $(clean "$v")"; done
    echo "anchor $tsa:   sha256 of the text: $("$OPENSSL" dgst -sha256 -r "$W/message.txt" | cut -c1-64)"
    echo "anchor $tsa: openssl ts -verify: Verification: OK"
    pass "anchor $tsa"
    flip "$W/message.txt"
    control "anchor $tsa" ts_verify "$W/message.txt" "$W/token.tsr" "$W/root.pem"
  done
}

usage() {
  sed -n '2,27p' "$0"
  exit 2
}
CMD=${1:-}
URL=${2:-}
case $CMD in
  receipt | fact | inclusion | twin-inclusion | anchor) [ $# -eq 3 ] || usage ;;
  sth | checkpoint) [ $# -eq 2 ] || usage ;;
  *) usage ;;
esac
tools curl jq "$OPENSSL" base32 base64 od cmp
need "$URL" '^https?://[][A-Za-z0-9.:_~%/-]+$' "the node URL"
case $CMD in
  receipt) recipe_receipt "$URL" "$3" ;;
  fact) recipe_fact "$URL" "$3" ;;
  sth) recipe_sth "$URL" ;;
  inclusion) recipe_inclusion "$URL" "$3" ;;
  checkpoint) recipe_checkpoint "$URL" ;;
  twin-inclusion) recipe_twin_inclusion "$URL" "$3" ;;
  anchor) recipe_anchor "$URL" "$3" ;;
esac
