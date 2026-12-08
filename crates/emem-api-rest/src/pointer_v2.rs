//! `pointer.v2`: a file named by a Merkle root over typed units, with the
//! rows in a JSONL table committed by hash.
//!
//! The names were agreed with geo.qa on 6 Dec 2026. pointer.v1 is unchanged:
//! its rows sit in the note and its tree has no domain separation. pointer.v2
//! uses the RFC 6962 tree this responder's transparency log uses:
//!
//!   leaf = blake3(0x00 || kind u8 || u64_be offset || u64_be length
//!                 || blake3(unit bytes) || blake3(JCS(meta)) [|| salt])
//!   node = blake3(0x01 || left || right); an odd node is promoted
//!
//! Bottom-up promotion gives the RFC 6962 Merkle Tree Hash, so a row's
//! sibling list verifies with the RFC 9162 index walk (`index`, `tree_size`)
//! and no side bits. Meta is canonicalised by RFC 8785 (JCS), so a browser
//! and a Python writer hash the same meta to the same bytes.
//!
//! The table lives at `table:` (an https url) or, with `table: ·`, in the
//! note body as one fenced `jsonl` block. Either way it must hash to
//! `table_blake3:`, hold `units:` rows and fold to `root:`, or the note is
//! refused on write. A salted note publishes no table and is accepted on its
//! front matter alone: without the salt nobody, this responder included,
//! can recompute a leaf.

use axum::http::StatusCode;
use serde_json::{json, Map, Value as JsonValue};

use crate::{ApiError, AppState, ErrorBody, ErrorCode};

pub(crate) type Hash = [u8; 32];

pub(crate) const KIND: &str = "pointer.v2";
const MAX_TABLE_BYTES: u64 = 64 << 20;
const MAX_ROWS: usize = 1 << 20;
/// Cache of verified remote tables, keyed by `table_blake3`.
const TABLE_TREE: &str = "emem.pointer_v2_tables";

const FILE_KINDS: &[&str] = &["raster", "array", "model", "pointcloud", "tiles", "bytes"];
const RIGHTS: &[&str] = &["open", "attribution_required", "display_only", "no_store"];
pub(crate) const PROVENANCE: &[&str] = &[
    "direct_sensor",
    "deterministic_index",
    "estimator",
    "attested_execution",
    "learned_representation",
    "model_output",
    "human_curated",
    "unclassified",
    "synthetic",
];

pub(crate) const SCHEME: &str = "leaf = blake3(0x00 || kind u8 || u64_be offset || u64_be length || blake3(unit) || blake3(JCS(meta)) [|| salt]); node = blake3(0x01 || left || right); RFC 6962 tree, an odd node promoted; kind 1 header, 2 chunk, 3 gap, 4 index, 5 metadata";
pub(crate) const VERIFY: &str = "RFC 9162 section 2.1.3.2: fn = index, sn = tree_size - 1, r = leaf; for each p in path_b32: if fn is odd or fn == sn { r = blake3(0x01 || p || r); while fn is even and fn != 0 { fn >>= 1; sn >>= 1 } } else { r = blake3(0x01 || r || p) }; fn >>= 1; sn >>= 1. Accept if sn == 0 at the end and r == root_b32, the `root:` of the author-signed note";

/// The unit kinds a row may carry. 6 (subtree) is reserved and refused.
pub(crate) fn unit_kind(name: &str) -> Option<u8> {
    Some(match name {
        "header" => 1,
        "chunk" => 2,
        "gap" => 3,
        "index" => 4,
        "metadata" => 5,
        _ => return None,
    })
}

pub(crate) fn leaf_v2(kind: u8, offset: u64, length: u64, unit: &Hash, meta: &JsonValue) -> Hash {
    let mut h = blake3::Hasher::new();
    h.update(&[0x00, kind]);
    h.update(&offset.to_be_bytes());
    h.update(&length.to_be_bytes());
    h.update(unit);
    h.update(blake3::hash(jcs(meta).as_bytes()).as_bytes());
    *h.finalize().as_bytes()
}

fn node(l: &Hash, r: &Hash) -> Hash {
    let mut h = blake3::Hasher::new();
    h.update(&[0x01]);
    h.update(l);
    h.update(r);
    *h.finalize().as_bytes()
}

fn up(level: &[Hash]) -> Vec<Hash> {
    level
        .chunks(2)
        .map(|p| {
            if p.len() == 2 {
                node(&p[0], &p[1])
            } else {
                p[0]
            }
        })
        .collect()
}

pub(crate) fn root(leaves: &[Hash]) -> Option<Hash> {
    let mut level = leaves.to_vec();
    if level.is_empty() {
        return None;
    }
    while level.len() > 1 {
        level = up(&level);
    }
    Some(level[0])
}

/// RFC 6962 sibling list from `leaves[index]` to the root, bottom up.
pub(crate) fn audit_path(leaves: &[Hash], index: usize) -> Option<Vec<Hash>> {
    if index >= leaves.len() {
        return None;
    }
    let (mut level, mut i, mut path) = (leaves.to_vec(), index, Vec::new());
    while level.len() > 1 {
        if i % 2 == 1 {
            path.push(level[i - 1]);
        } else if i + 1 < level.len() {
            path.push(level[i + 1]);
        }
        level = up(&level);
        i /= 2;
    }
    Some(path)
}

/// The RFC 9162 inclusion walk, as [`VERIFY`] states it.
pub(crate) fn verify_inclusion(
    leaf: &Hash,
    index: usize,
    tree_size: usize,
    path: &[Hash],
    root: &Hash,
) -> bool {
    if index >= tree_size {
        return false;
    }
    let (mut f, mut s, mut r) = (index, tree_size - 1, *leaf);
    for p in path {
        if s == 0 {
            return false;
        }
        if f % 2 == 1 || f == s {
            r = node(p, &r);
            while f % 2 == 0 && f != 0 {
                f >>= 1;
                s >>= 1;
            }
        } else {
            r = node(&r, p);
        }
        f >>= 1;
        s >>= 1;
    }
    s == 0 && &r == root
}

/// RFC 8785 canonical JSON. Keys sort by UTF-16 code units and numbers print
/// as ECMAScript does, so `751160.0` is written `751160`.
pub(crate) fn jcs(v: &JsonValue) -> String {
    let mut out = String::new();
    jcs_into(v, &mut out);
    out
}

fn jcs_into(v: &JsonValue, out: &mut String) {
    match v {
        JsonValue::Null | JsonValue::Bool(_) | JsonValue::String(_) => {
            out.push_str(&serde_json::to_string(v).unwrap_or_default())
        }
        JsonValue::Number(n) => {
            if n.is_i64() || n.is_u64() {
                out.push_str(&n.to_string());
            } else {
                out.push_str(&es_number(n.as_f64().unwrap_or(0.0)));
            }
        }
        JsonValue::Array(a) => {
            out.push('[');
            for (i, x) in a.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                jcs_into(x, out);
            }
            out.push(']');
        }
        JsonValue::Object(m) => {
            let mut keys: Vec<&String> = m.keys().collect();
            keys.sort_by_key(|k| k.encode_utf16().collect::<Vec<u16>>());
            out.push('{');
            for (i, k) in keys.into_iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                out.push_str(&serde_json::to_string(k).unwrap_or_default());
                out.push(':');
                jcs_into(&m[k], out);
            }
            out.push('}');
        }
    }
}

/// ECMAScript Number::toString for a finite double (JSON has no others).
fn es_number(f: f64) -> String {
    if f == 0.0 || !f.is_finite() {
        return "0".into();
    }
    let sign = if f < 0.0 { "-" } else { "" };
    // Rust's `{:e}` gives the shortest digits that round-trip: d.ddde<E>.
    let sci = format!("{:e}", f.abs());
    let (mant, exp) = sci.split_once('e').unwrap_or((sci.as_str(), "0"));
    let digits: String = mant.chars().filter(|c| *c != '.').collect();
    let k = digits.len() as i64;
    let n = exp.parse::<i64>().unwrap_or(0) + 1;
    let body = if k <= n && n <= 21 {
        format!("{digits}{}", "0".repeat((n - k) as usize))
    } else if 0 < n && n <= 21 {
        format!("{}.{}", &digits[..n as usize], &digits[n as usize..])
    } else if -6 < n && n <= 0 {
        format!("0.{}{digits}", "0".repeat((-n) as usize))
    } else {
        let e = n - 1;
        let es = if e >= 0 {
            format!("+{e}")
        } else {
            e.to_string()
        };
        if k == 1 {
            format!("{digits}e{es}")
        } else {
            format!("{}.{}e{es}", &digits[..1], &digits[1..])
        }
    };
    format!("{sign}{body}")
}

fn b32(h: &[u8]) -> String {
    data_encoding::BASE32_NOPAD.encode(h).to_ascii_lowercase()
}

fn unb32(s: &str) -> Option<Hash> {
    if s.len() != 52
        || !s
            .bytes()
            .all(|b| b.is_ascii_lowercase() || (b'2'..=b'7').contains(&b))
    {
        return None;
    }
    let v = data_encoding::BASE32_NOPAD
        .decode(s.to_ascii_uppercase().as_bytes())
        .ok()?;
    <Hash>::try_from(v.as_slice()).ok()
}

/// Front matter as ordered `key: value` pairs, or None when the text does not
/// open with a `---` block.
fn front_matter(text: &str) -> Option<Vec<(String, String)>> {
    let mut lines = text.lines();
    if lines.next()?.trim() != "---" {
        return None;
    }
    let mut out = Vec::new();
    for l in lines {
        if l.trim() == "---" {
            return Some(out);
        }
        if let Some((k, v)) = l.split_once(':') {
            out.push((k.trim().to_string(), v.trim().to_string()));
        }
    }
    None
}

/// True when the note names itself `emem: pointer.v2`.
pub(crate) fn is_v2(bytes: &[u8]) -> bool {
    let Ok(text) = std::str::from_utf8(bytes) else {
        return false;
    };
    front_matter(text).is_some_and(|f| f.iter().any(|(k, v)| k == "emem" && v == KIND))
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) enum V2Error {
    /// The front matter is missing a field or carries a value outside its set.
    Front(String),
    /// A table row does not parse.
    Table(String),
    /// The table bytes do not hash to `table_blake3:`.
    TableMismatch { stated: String, computed: String },
    /// The rows do not fold to `root:`.
    RootMismatch { stated: String, computed: String },
    /// The table could not be fetched.
    Fetch(String),
}

#[derive(Debug, Clone)]
pub(crate) struct Front {
    pub units: usize,
    pub root: Hash,
    pub table: Option<String>,
    pub table_blake3: Hash,
    pub salted: bool,
    pub provenance_class: Option<String>,
    pub metadata_unit: Option<usize>,
    pub fields: Map<String, JsonValue>,
}

pub(crate) fn parse_front(text: &str) -> Result<Front, V2Error> {
    let bad = |m: String| V2Error::Front(m);
    let pairs = front_matter(text).ok_or_else(|| bad("no front matter block".into()))?;
    let mut fields = Map::new();
    for (k, v) in &pairs {
        if fields.insert(k.clone(), json!(v)).is_some() {
            return Err(bad(format!("`{k}:` appears twice")));
        }
    }
    let get = |k: &str| fields.get(k).and_then(|v| v.as_str()).map(str::to_string);
    let need = |k: &str| get(k).ok_or_else(|| bad(format!("missing `{k}:`")));
    if need("emem")? != KIND {
        return Err(bad("`emem:` is not pointer.v2".into()));
    }
    need("source")?;
    let num = |k: &str| -> Result<u64, V2Error> {
        let v = need(k)?;
        if v.is_empty() || !v.bytes().all(|b| b.is_ascii_digit()) {
            return Err(bad(format!("`{k}:` is not a whole number")));
        }
        v.parse()
            .map_err(|_| bad(format!("`{k}:` is out of range")))
    };
    num("bytes")?;
    let hash = |k: &str| -> Result<Hash, V2Error> {
        unb32(&need(k)?).ok_or_else(|| bad(format!("`{k}:` is not 52 base32 characters")))
    };
    let salted = match get("salted").as_deref() {
        None | Some("false") => false,
        Some("true") => true,
        Some(o) => return Err(bad(format!("`salted:` is {o:?}, not true or false"))),
    };
    let whole = need("blake3")?;
    if salted {
        if whole != "sealed" {
            return Err(bad(
                "a salted note writes `blake3: sealed`: the whole-file hash names the archive file"
                    .into(),
            ));
        }
        hash("sealed_metadata_blake3")?;
    } else if unb32(&whole).is_none() {
        return Err(bad("`blake3:` is not 52 base32 characters".into()));
    }
    let kind = need("kind")?;
    if !FILE_KINDS.contains(&kind.as_str()) {
        return Err(bad(format!(
            "`kind:` {kind:?} is not one of {FILE_KINDS:?}"
        )));
    }
    if need("leaf")? != "v2" {
        return Err(bad("`leaf:` must be v2".into()));
    }
    let units = num("units")? as usize;
    if units == 0 || units > MAX_ROWS {
        return Err(bad(format!("`units:` must be 1 to {MAX_ROWS}")));
    }
    let root = hash("root")?;
    let table_blake3 = hash("table_blake3")?;
    let table = match need("table")?.as_str() {
        "·" => None,
        u if u.starts_with("https://") && !u.contains(char::is_whitespace) => Some(u.to_string()),
        _ => return Err(bad("`table:` is an https url or ·".into())),
    };
    if salted && table.is_some() {
        return Err(bad(
            "a salted note writes `table: ·`: offsets and lengths fingerprint the file".into(),
        ));
    }
    let provenance_class = get("provenance_class");
    if let Some(p) = &provenance_class {
        if !PROVENANCE.contains(&p.as_str()) {
            return Err(bad(format!(
                "`provenance_class:` {p:?} is not one of {PROVENANCE:?}"
            )));
        }
    }
    if let Some(r) = get("rights") {
        if !RIGHTS.contains(&r.as_str()) {
            return Err(bad(format!("`rights:` {r:?} is not one of {RIGHTS:?}")));
        }
    }
    let metadata_unit = match get("metadata_unit") {
        None => None,
        Some(_) => Some(num("metadata_unit")? as usize),
    };
    if metadata_unit.is_some_and(|m| m >= units) {
        return Err(bad("`metadata_unit:` is past the last unit".into()));
    }
    Ok(Front {
        units,
        root,
        table,
        table_blake3,
        salted,
        provenance_class,
        metadata_unit,
        fields,
    })
}

/// The bytes of the note's one fenced `jsonl` block, each line ending `\n`.
pub(crate) fn inline_table(text: &str) -> Option<Vec<u8>> {
    let mut lines = text.lines().skip_while(|l| l.trim_end() != "```jsonl");
    lines.next()?;
    let mut out = Vec::new();
    for l in lines {
        if l.trim_end() == "```" {
            return Some(out);
        }
        out.extend_from_slice(l.as_bytes());
        out.push(b'\n');
    }
    None
}

#[derive(Debug, Clone)]
pub(crate) struct Row {
    pub kind: u8,
    pub value: JsonValue,
    pub leaf: Hash,
}

pub(crate) fn parse_table(bytes: &[u8]) -> Result<Vec<Row>, V2Error> {
    let text = std::str::from_utf8(bytes).map_err(|_| V2Error::Table("not UTF-8".into()))?;
    let mut rows = Vec::new();
    for (n, line) in text.lines().enumerate() {
        let bad = |m: &str| V2Error::Table(format!("line {n}: {m}"));
        if rows.len() >= MAX_ROWS {
            return Err(bad("more rows than one tree takes"));
        }
        let v: JsonValue = serde_json::from_str(line).map_err(|e| bad(&e.to_string()))?;
        let o = v.as_object().ok_or_else(|| bad("not an object"))?;
        for k in o.keys() {
            if !["i", "kind", "offset", "length", "blake3", "meta"].contains(&k.as_str()) {
                return Err(bad(&format!("unknown key {k:?}")));
            }
        }
        if o.get("i").and_then(|x| x.as_u64()) != Some(n as u64) {
            return Err(bad("`i` is not the line number"));
        }
        let kind = o
            .get("kind")
            .and_then(|x| x.as_str())
            .and_then(unit_kind)
            .ok_or_else(|| bad("`kind` is not header, chunk, gap, index or metadata"))?;
        let u = |k: &str| {
            o.get(k)
                .and_then(|x| x.as_u64())
                .ok_or_else(|| bad(&format!("`{k}` is not a whole number")))
        };
        let (offset, length) = (u("offset")?, u("length")?);
        let h = o
            .get("blake3")
            .and_then(|x| x.as_str())
            .and_then(unb32)
            .ok_or_else(|| bad("`blake3` is not 52 base32 characters"))?;
        let meta = o.get("meta").cloned().unwrap_or_else(|| json!({}));
        if !meta.is_object() {
            return Err(bad("`meta` is not an object"));
        }
        rows.push(Row {
            kind,
            leaf: leaf_v2(kind, offset, length, &h, &meta),
            value: v,
        });
    }
    if rows.is_empty() {
        return Err(V2Error::Table("no rows".into()));
    }
    Ok(rows)
}

/// Check the table bytes against the front matter: hash, row count, root,
/// and the kind of the metadata unit.
pub(crate) fn check_table(front: &Front, table: &[u8]) -> Result<Vec<Row>, V2Error> {
    let computed = *blake3::hash(table).as_bytes();
    if computed != front.table_blake3 {
        return Err(V2Error::TableMismatch {
            stated: b32(&front.table_blake3),
            computed: b32(&computed),
        });
    }
    let rows = parse_table(table)?;
    if rows.len() != front.units {
        return Err(V2Error::Table(format!(
            "`units:` is {} and the table has {} rows",
            front.units,
            rows.len()
        )));
    }
    if let Some(m) = front.metadata_unit {
        if rows[m].kind != 5 {
            return Err(V2Error::Table(format!(
                "row {m} (`metadata_unit:`) is not kind metadata"
            )));
        }
    }
    let leaves: Vec<Hash> = rows.iter().map(|r| r.leaf).collect();
    let r = root(&leaves).unwrap_or([0; 32]);
    if r != front.root {
        return Err(V2Error::RootMismatch {
            stated: b32(&front.root),
            computed: b32(&r),
        });
    }
    Ok(rows)
}

async fn fetch_table(url: &str) -> Result<Vec<u8>, V2Error> {
    let (u, host) = crate::range_hash::admit_url(url).map_err(V2Error::Fetch)?;
    let (mut resp, _, _, _) = crate::range_hash::fetch_following(&u, &host, &[])
        .await
        .map_err(|r| V2Error::Fetch(format!("{host}: fetch refused ({})", r.status())))?;
    if !resp.status().is_success() {
        return Err(V2Error::Fetch(format!("{host} answered {}", resp.status())));
    }
    let mut out = Vec::new();
    while let Some(c) = resp
        .chunk()
        .await
        .map_err(|e| V2Error::Fetch(e.to_string()))?
    {
        out.extend_from_slice(&c);
        if out.len() as u64 > MAX_TABLE_BYTES {
            return Err(V2Error::Fetch(format!(
                "the table is over {MAX_TABLE_BYTES} bytes"
            )));
        }
    }
    Ok(out)
}

/// The table bytes for a note: inline, from the cache, or fetched.
async fn table_bytes(s: &AppState, text: &str, front: &Front) -> Result<Vec<u8>, V2Error> {
    let Some(url) = &front.table else {
        return inline_table(text).ok_or_else(|| {
            V2Error::Table("`table: ·` and no fenced jsonl block in the note".into())
        });
    };
    let key = b32(&front.table_blake3);
    let cache = crate::memory_db(s)
        .ok()
        .and_then(|db| db.open_tree(TABLE_TREE).ok());
    if let Some(b) = cache
        .as_ref()
        .and_then(|t| t.get(key.as_bytes()).ok().flatten())
        .filter(|b| blake3::hash(b).as_bytes() == &front.table_blake3)
    {
        return Ok(b.to_vec());
    }
    let b = fetch_table(url).await?;
    if blake3::hash(&b).as_bytes() == &front.table_blake3 {
        if let Some(t) = cache {
            let _ = t.insert(key.as_bytes(), b.as_slice());
        }
    }
    Ok(b)
}

pub(crate) fn error(e: V2Error) -> ApiError {
    let (status, wire, message, extra) = match e {
        V2Error::Front(m) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            "pointer_v2_front_matter",
            m,
            json!({}),
        ),
        V2Error::Table(m) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            "pointer_v2_table",
            m,
            json!({}),
        ),
        V2Error::Fetch(m) => (
            StatusCode::BAD_GATEWAY,
            "table_unreachable",
            format!("the table at `table:` was not read: {m}"),
            json!({}),
        ),
        V2Error::TableMismatch { stated, computed } => (
            StatusCode::CONFLICT,
            "table_mismatch",
            "the table's BLAKE3 is not the note's `table_blake3:`".into(),
            json!({ "stated_table_blake3": stated, "computed_table_blake3": computed }),
        ),
        V2Error::RootMismatch { stated, computed } => (
            StatusCode::CONFLICT,
            "root_mismatch",
            "the note's stated root does not match the tree over its table".into(),
            json!({ "stated_root_b32": stated, "computed_root_b32": computed }),
        ),
    };
    let mut details = json!({ "code": wire, "kind": KIND });
    if let (Some(d), Some(x)) = (details.as_object_mut(), extra.as_object()) {
        d.extend(x.clone());
    }
    ApiError(
        status,
        ErrorBody {
            code: ErrorCode::InvalidArgument,
            message,
            details: Some(details),
        },
    )
}

/// Refuse a pointer.v2 note whose table or root does not check. Other notes
/// pass untouched.
pub(crate) async fn check_on_write(s: &AppState, bytes: &[u8]) -> Result<(), ApiError> {
    if !is_v2(bytes) {
        return Ok(());
    }
    let text = String::from_utf8_lossy(bytes);
    let front = parse_front(&text).map_err(error)?;
    if front.salted {
        if inline_table(&text).is_some() {
            return Err(error(V2Error::Front(
                "a salted note carries no table: offsets and lengths fingerprint the file".into(),
            )));
        }
        return Ok(());
    }
    let table = table_bytes(s, &text, &front).await.map_err(error)?;
    check_table(&front, &table).map_err(error)?;
    Ok(())
}

/// `GET /v1/tree/{file_cid}` for a pointer.v2 note.
pub(crate) async fn serve(
    s: &AppState,
    file_cid: &str,
    text: &str,
    row: Option<&String>,
) -> Result<JsonValue, ApiError> {
    let front = parse_front(text).map_err(error)?;
    if front.salted {
        return Err(crate::tree::refusal(
            StatusCode::UNPROCESSABLE_ENTITY,
            "sealed_table",
            "a salted pointer.v2 note publishes no table; its rows are proved by the holder of the salt".into(),
            json!({ "file_cid": file_cid, "root_b32": b32(&front.root) }),
        ));
    }
    let table = table_bytes(s, text, &front).await.map_err(error)?;
    let rows = check_table(&front, &table).map_err(error)?;
    let leaves: Vec<Hash> = rows.iter().map(|r| r.leaf).collect();
    let mut out = json!({
        "file_cid": file_cid,
        "kind": KIND,
        "leaf_version": 2,
        "tree_size": leaves.len(),
        "root_b32": b32(&front.root),
        "table_blake3": b32(&front.table_blake3),
        "note_root_matches": true,
        "front_matter": front.fields,
        "provenance_class": front.provenance_class,
        "scheme": SCHEME,
        "verify": VERIFY,
    });
    if matches!(
        front.provenance_class.as_deref(),
        Some("model_output" | "synthetic")
    ) {
        out["caution"] = json!(
            "this file's class is model output or synthetic: its values are made, not observed"
        );
    }
    let Some(want) = row else {
        out["token"] = json!(format!("emem:tree:{file_cid}"));
        out["note"] = json!("pass ?row=<index> for one row's audit path");
        return Ok(out);
    };
    let index = want
        .parse::<usize>()
        .ok()
        .filter(|i| *i < leaves.len())
        .ok_or_else(|| {
            crate::tree::refusal(
                StatusCode::NOT_FOUND,
                "row_not_found",
                format!("no row {want:?} in this note ({} rows)", leaves.len()),
                json!({ "tree_size": leaves.len() }),
            )
        })?;
    let path = audit_path(&leaves, index).unwrap_or_default();
    if !verify_inclusion(&leaves[index], index, leaves.len(), &path, &front.root) {
        return Err(crate::tree::refusal(
            StatusCode::INTERNAL_SERVER_ERROR,
            "path_self_check_failed",
            "the computed audit path does not verify to the root".into(),
            json!({}),
        ));
    }
    out["token"] = json!(format!("emem:tree:{file_cid}#row={index}"));
    out["index"] = json!(index);
    out["row"] = rows[index].value.clone();
    out["leaf_b32"] = json!(b32(&leaves[index]));
    out["path_b32"] = json!(path.iter().map(|h| b32(h)).collect::<Vec<_>>());
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    const NOTE: &str = include_str!("testdata/pointer.v2.md");
    const TABLE: &str = include_str!("testdata/pointer.v2.table.jsonl");
    /// Fixed vector: these two values were computed once and are pinned so a
    /// change to the leaf, the meta canonical form or the tree shows here.
    const TABLE_BLAKE3: &str = "giuw5nc35pevy7l5nonusszos77b3l2q3dd2txusoseci3o2dkla";
    const ROOT: &str = "2madg57lmq3rzfhudo342yqglho5q35bkcwunwkcpprwd54ta67q";

    #[test]
    fn fixed_vector_table_and_root_are_byte_identical() {
        assert_eq!(b32(blake3::hash(TABLE.as_bytes()).as_bytes()), TABLE_BLAKE3);
        assert_eq!(inline_table(NOTE).as_deref(), Some(TABLE.as_bytes()));
        let front = parse_front(NOTE).expect("front matter");
        assert_eq!(b32(&front.table_blake3), TABLE_BLAKE3);
        let rows = check_table(&front, TABLE.as_bytes()).expect("table checks");
        let leaves: Vec<Hash> = rows.iter().map(|r| r.leaf).collect();
        assert_eq!(root(&leaves).map(|r| b32(&r)).as_deref(), Some(ROOT));
        assert_eq!(rows.len(), 7);
    }

    #[test]
    fn jcs_matches_rfc8785_numbers_and_key_order() {
        let v: JsonValue =
            serde_json::from_str(r#"{"b":[751160.0,1e21,1.5e-7,0.000001,-0.0,123.456],"a":"x","part":3,"at":"2026-12-06"}"#)
                .unwrap();
        assert_eq!(
            jcs(&v),
            r#"{"a":"x","at":"2026-12-06","b":[751160,1e+21,1.5e-7,0.000001,0,123.456],"part":3}"#
        );
    }

    /// Bottom-up promotion is the RFC 6962 tree: the root equals the log's
    /// Merkle Tree Hash and every path verifies with the log's own verifier.
    #[test]
    fn paths_verify_with_the_transparency_log_verifier() {
        for n in 1..=70usize {
            let entries: Vec<Hash> = (0..n)
                .map(|i| *blake3::hash(&i.to_be_bytes()).as_bytes())
                .collect();
            let leaves: Vec<Hash> = entries
                .iter()
                .map(emem_attest::translog::leaf_hash)
                .collect();
            let r = root(&leaves).unwrap();
            assert_eq!(
                r,
                emem_attest::translog::merkle_tree_hash(&entries),
                "n={n}"
            );
            for i in 0..n {
                let p = audit_path(&leaves, i).unwrap();
                assert!(emem_attest::translog::verify_inclusion(
                    &leaves[i], i, n, &p, &r
                ));
                assert!(verify_inclusion(&leaves[i], i, n, &p, &r), "n={n} i={i}");
                let other = *blake3::hash(b"not a row").as_bytes();
                assert!(
                    !verify_inclusion(&other, i, n, &p, &r),
                    "control n={n} i={i}"
                );
            }
        }
    }

    #[test]
    fn opaque_meta_keys_are_accepted_and_bound() {
        let rows = parse_table(TABLE.as_bytes()).unwrap();
        let with = rows.iter().find(|r| r.value["meta"].get("part").is_some());
        assert!(with.is_some(), "the vector carries a part/at meta row");
        let edited = TABLE.replacen("\"part\":1", "\"part\":2", 1);
        assert_ne!(edited, TABLE);
        let leaves = |t: &str| -> Vec<Hash> {
            parse_table(t.as_bytes())
                .unwrap()
                .iter()
                .map(|r| r.leaf)
                .collect()
        };
        assert_ne!(root(&leaves(&edited)), root(&leaves(TABLE)));
    }

    #[test]
    fn a_wrong_table_or_root_is_refused() {
        let front = parse_front(NOTE).unwrap();
        let tampered = TABLE.replacen("\"length\":2688", "\"length\":2689", 1);
        assert!(matches!(
            check_table(&front, tampered.as_bytes()),
            Err(V2Error::TableMismatch { .. })
        ));
        let mut wrong_root = front.clone();
        wrong_root.root = [7; 32];
        assert!(matches!(
            check_table(&wrong_root, TABLE.as_bytes()),
            Err(V2Error::RootMismatch { .. })
        ));
        let salted_with_url = NOTE.replacen("salted: false", "salted: true", 1);
        assert!(parse_front(&salted_with_url).is_err());
        let subtree = TABLE.replacen("\"kind\":\"gap\"", "\"kind\":\"subtree\"", 1);
        assert!(parse_table(subtree.as_bytes()).is_err());
        assert!(!is_v2(b"---\nemem: pointer.v1\n---\n"));
        assert!(is_v2(NOTE.as_bytes()));
    }
}
