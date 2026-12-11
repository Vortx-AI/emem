//! Static site directories in front of the node.
//!
//! Read from files at request time, so a site can be replaced without a
//! release:
//!
//! - **Retired hosts** (`EMEM_RETIRED_HOSTS`, comma-separated, default
//!   `next.emem.dev`, the preview host of the website until its switch-over):
//!   every request is answered with a permanent redirect to the same path and
//!   query on `EMEM_CANONICAL_ORIGIN` (default `https://emem.dev`): 301 for
//!   GET and HEAD, 308 for other methods. Nothing is served under that name.
//! - **Every other host**: when `EMEM_SITE_DIR` and/or `EMEM_DOCS_DIR` is set,
//!   a GET or HEAD is answered from those directories before the node's own
//!   (baked) routes: first a `_redirects` table in the directory, then a file
//!   that exists. Anything else falls through to the node unchanged, so a
//!   node page the site has no file or rule for keeps working. Paths the node
//!   must keep answering (`/v1/*`, `/mcp*`, `/account*`, machine files such as
//!   `llms.txt` and `/.well-known/*`, see [`never_shadow`]) are never looked up
//!   in either directory, and neither is a request that asks for JSON,
//!   Markdown or plain text rather than HTML (see [`wants_html`]). `/docs` and
//!   `/docs/*` are looked up only in the docs directory (with the `/docs`
//!   prefix taken off, the layout an Astro build with `base: '/docs'` writes),
//!   everything else only in the site directory. With neither set, every
//!   request passes through, which is the behaviour of a node without a site.
//!
//! A `_redirects` file holds one rule per line, `<from> <to> [301|302|308]`;
//! a line starting with `#` is a comment (a target may carry a fragment,
//! `/#rom`). `<from>` is an exact path, or a prefix ending in `/*` that
//! matches anything below it, with `:splat` in `<to>` standing for the rest
//! of the path (`/verify/* /verify/?q=:splat`). The first matching line wins,
//! so exact rules go above a prefix rule. A rule whose `<from>` is a
//! never-shadow path is ignored.
//!
//! A path is resolved under the canonical root and refused if it leaves it
//! (`..`, a symlink out). On the main host a directory asked for without its
//! trailing slash is redirected to the slash form, so relative links resolve.
//!
//! Text files (html, css, js, json, svg, xml, txt) are sent compressed when
//! the request's Accept-Encoding allows it: a `.br` or `.gz` file beside the
//! requested one is served when present, else the file is gzipped in memory
//! (up to `MAX_INLINE_GZIP` bytes). Files under `/_a/`, `/_astro/` and
//! `/fonts/` have hashed names and are cached for a year as immutable;
//! everything else for 60 seconds.

use axum::body::Body;
use axum::http::{header, HeaderValue, Method, Request, StatusCode};
use axum::middleware::Next;
use axum::response::Response;
use std::path::{Path, PathBuf};

const DEFAULT_RETIRED_HOSTS: &str = "next.emem.dev";
const DEFAULT_CANONICAL_ORIGIN: &str = "https://emem.dev";

/// Largest file gzipped in memory per request; larger text files are sent
/// as they are unless a precompressed sibling exists.
const MAX_INLINE_GZIP: usize = 2 * 1024 * 1024;

const CACHE_SHORT: &str = "public, max-age=60";
const CACHE_IMMUTABLE: &str = "public, max-age=31536000, immutable";

fn env_dir(name: &str) -> Option<PathBuf> {
    std::env::var(name)
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
}

/// The retired hosts and where the site's files live. Read from the
/// environment per request.
#[derive(Clone, Debug, Default)]
pub(crate) struct Dirs {
    /// Host names that only redirect, lower case.
    pub(crate) retired_hosts: Vec<String>,
    /// Where a retired host's requests go, without a trailing slash.
    pub(crate) canonical: String,
    pub(crate) site: Option<PathBuf>,
    pub(crate) docs: Option<PathBuf>,
}

impl Dirs {
    fn from_env() -> Self {
        let hosts = std::env::var("EMEM_RETIRED_HOSTS")
            .unwrap_or_else(|_| DEFAULT_RETIRED_HOSTS.to_string());
        Dirs {
            retired_hosts: hosts
                .split(',')
                .map(|h| h.trim().trim_end_matches('.').to_ascii_lowercase())
                .filter(|h| !h.is_empty())
                .collect(),
            canonical: std::env::var("EMEM_CANONICAL_ORIGIN")
                .ok()
                .map(|s| s.trim().trim_end_matches('/').to_string())
                .filter(|s| s.starts_with("https://") || s.starts_with("http://"))
                .unwrap_or_else(|| DEFAULT_CANONICAL_ORIGIN.to_string()),
            site: env_dir("EMEM_SITE_DIR"),
            docs: env_dir("EMEM_DOCS_DIR"),
        }
    }
}

/// Paths the node answers on every host, whatever a site directory holds:
/// the API, MCP, accounts and OAuth, and the machine files agents and
/// partners read. Node HTML pages (`/verify`, `/rlvr`, `/demos`, the policy
/// pages, ...) are not listed: on a host with a site in front, the site's
/// file or `_redirects` rule answers them, and with neither the node does,
/// so a node without a site keeps every page it has.
pub(crate) fn never_shadow(path: &str) -> bool {
    const EXACT: &[&str] = &[
        "/openapi.json",
        "/openapi.action.json",
        "/spec.md",
        "/llms.txt",
        "/llms-full.txt",
        "/skills.md",
        "/agents.md",
        "/agents.txt",
        "/agent.json",
        "/emem-verify-core.js",
        "/robots.txt",
        "/indexnow.txt",
        "/health",
        "/ping",
        "/metrics",
        "/status",
        "/files",
        "/server.json",
        "/gemini-extension.json",
        "/release.png",
        "/release.svg",
        "/signin-gate.js",
        "/docs/api",
    ];
    const PREFIX: &[&str] = &[
        "/v1/",
        "/mcp",
        "/a2a/",
        "/.well-known/",
        "/account",
        "/oauth/",
        "/splats/",
        "/skills/",
        "/verdict",
        "/memories/",
        "/log/",
        "/ops/",
        "/app/",
        "/release-",
        "/docs/api/",
    ];
    if path == "/v1" || EXACT.contains(&path) {
        return true;
    }
    PREFIX.iter().any(|p| path.starts_with(p))
}

/// Whether a request is a page view. A client that names JSON, Markdown or
/// plain text and not HTML (an agent asking `/models` or `/privacy` for
/// Markdown) gets the node's answer; a browser (`text/html`), `*/*` or no
/// Accept header at all gets the site.
fn wants_html(req: &Request<Body>) -> bool {
    let Some(accept) = req
        .headers()
        .get(header::ACCEPT)
        .and_then(|v| v.to_str().ok())
    else {
        return true;
    };
    let a = accept.to_ascii_lowercase();
    if a.contains("text/html") || a.contains("application/xhtml") {
        return true;
    }
    !(a.contains("json") || a.contains("text/markdown") || a.contains("text/plain"))
}

/// The request's host without a port: the URI authority (HTTP/2) or the
/// Host header (HTTP/1.1).
fn request_host(req: &Request<Body>) -> Option<String> {
    let raw = req.uri().host().map(str::to_string).or_else(|| {
        req.headers()
            .get(header::HOST)
            .and_then(|v| v.to_str().ok())
            .map(str::to_string)
    })?;
    let h = raw.trim();
    // A bracketed IPv6 literal is never a retired host; keep it whole.
    let h = if h.starts_with('[') {
        h
    } else {
        h.split(':').next().unwrap_or(h)
    };
    let h = h.trim_end_matches('.');
    Some(h.to_ascii_lowercase())
}

/// Middleware: redirects the retired hosts, and serves the site and docs
/// directories on every other host; passes everything else on.
pub(crate) async fn host_gate(req: Request<Body>, next: Next) -> Response {
    gate(&Dirs::from_env(), req, next).await
}

pub(crate) async fn gate(dirs: &Dirs, req: Request<Body>, next: Next) -> Response {
    if let Some(host) = request_host(&req) {
        if dirs.retired_hosts.contains(&host) {
            return retired_host_redirect(dirs, &req);
        }
    }
    if dirs.site.is_none() && dirs.docs.is_none() {
        return next.run(req).await;
    }
    let m = req.method();
    if (m != Method::GET && m != Method::HEAD)
        || never_shadow(req.uri().path())
        || !wants_html(&req)
    {
        return next.run(req).await;
    }
    let method = req.method().clone();
    let path = req.uri().path().to_string();
    let query = req.uri().query().map(str::to_string);
    let accept = req
        .headers()
        .get(header::ACCEPT_ENCODING)
        .and_then(|v| v.to_str().ok())
        .map(Encodings::parse)
        .unwrap_or_default();
    let (root, rel) = match split_docs(&path) {
        Some(rel) => (dirs.docs.as_deref(), rel),
        None => (dirs.site.as_deref(), path.clone()),
    };
    let Some(root) = root else {
        return next.run(req).await;
    };
    if let Some((code, to)) = redirect_for(root, &path, query.as_deref()).await {
        return redirect(code, &to);
    }
    let found = if rel.is_empty() {
        // `/docs` itself: the docs index, at its slash form.
        resolve(root, "/").await.map(|_| Found::DirNoSlash)
    } else {
        resolve(root, &rel).await
    };
    match found {
        Some(Found::File(_)) => {
            drop(req);
            serve(&method, &rel, &path, accept, root).await
        }
        Some(Found::DirNoSlash) => {
            let mut to = format!("{path}/");
            if let Some(q) = query {
                to.push('?');
                to.push_str(&q);
            }
            redirect(StatusCode::MOVED_PERMANENTLY, &to)
        }
        None => next.run(req).await,
    }
}

/// A retired host's answer: the same path and query on the canonical
/// origin, 301 for GET and HEAD, 308 (method kept) for anything else.
fn retired_host_redirect(dirs: &Dirs, req: &Request<Body>) -> Response {
    let pq = req
        .uri()
        .path_and_query()
        .map(|p| p.as_str())
        .filter(|p| p.starts_with('/'))
        .unwrap_or("/");
    let code = if req.method() == Method::GET || req.method() == Method::HEAD {
        StatusCode::MOVED_PERMANENTLY
    } else {
        StatusCode::PERMANENT_REDIRECT
    };
    redirect(code, &format!("{}{pq}", dirs.canonical))
}

/// `/docs` and `/docs/...` as a path inside the docs directory.
fn split_docs(path: &str) -> Option<String> {
    if path == "/docs" {
        return Some(String::new());
    }
    path.strip_prefix("/docs/").map(|r| format!("/{r}"))
}

/// The `_redirects` rule for this exact path, if any: (status, location).
async fn redirect_for(
    root: &Path,
    path: &str,
    query: Option<&str>,
) -> Option<(StatusCode, String)> {
    if never_shadow(path) {
        return None;
    }
    let table = tokio::fs::read_to_string(root.join("_redirects"))
        .await
        .ok()?;
    for line in table.lines() {
        // Only a whole line starting with `#` is a comment: a target may carry a fragment (`/#rom`).
        let line = line.trim();
        if line.starts_with('#') {
            continue;
        }
        let mut f = line.split_whitespace();
        let (Some(from), Some(to)) = (f.next(), f.next()) else {
            continue;
        };
        let to = match from.strip_suffix('*') {
            Some(prefix) if prefix.ends_with('/') => match path.strip_prefix(prefix) {
                Some(rest) if !rest.is_empty() => to.replace(":splat", rest),
                _ => continue,
            },
            _ if from == path => to.to_string(),
            _ => continue,
        };
        let code = match f.next() {
            Some("302") => StatusCode::FOUND,
            Some("308") => StatusCode::PERMANENT_REDIRECT,
            _ => StatusCode::MOVED_PERMANENTLY,
        };
        let mut to = to;
        if let Some(q) = query.filter(|q| !q.is_empty()) {
            if !to.contains('?') && !to.contains('#') {
                to.push('?');
                to.push_str(q);
            }
        }
        return Some((code, to));
    }
    None
}

fn redirect(code: StatusCode, to: &str) -> Response {
    let mut r = respond(
        code,
        "text/plain; charset=utf-8",
        Vec::new(),
        &csp(None, false),
        true,
        CACHE_SHORT,
    );
    if let Ok(v) = HeaderValue::from_str(to) {
        r.headers_mut().insert(header::LOCATION, v);
    }
    r
}

fn content_type(path: &Path) -> &'static str {
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.to_ascii_lowercase())
        .unwrap_or_default();
    match ext.as_str() {
        "html" | "htm" => "text/html; charset=utf-8",
        "css" => "text/css; charset=utf-8",
        "js" | "mjs" => "text/javascript; charset=utf-8",
        "json" => "application/json",
        "svg" => "image/svg+xml",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "webp" => "image/webp",
        "woff2" => "font/woff2",
        "ico" => "image/x-icon",
        "txt" => "text/plain; charset=utf-8",
        "wasm" => "application/wasm",
        "xml" => "application/xml; charset=utf-8",
        _ => "application/octet-stream",
    }
}

/// Whether a content type is text worth compressing.
fn compressible(ctype: &str) -> bool {
    ctype.starts_with("text/")
        || ctype.starts_with("application/json")
        || ctype.starts_with("application/xml")
        || ctype.starts_with("image/svg+xml")
}

/// Hashed asset paths, safe to cache for a year.
fn immutable_path(url_path: &str) -> bool {
    url_path.starts_with("/_a/")
        || url_path.starts_with("/_astro/")
        || url_path.starts_with("/fonts/")
}

/// The encodings a request accepts, from its Accept-Encoding header.
#[derive(Clone, Copy, Default, Debug, PartialEq)]
struct Encodings {
    br: bool,
    gzip: bool,
}

impl Encodings {
    /// `br` and `gzip` are accepted when listed (or covered by `*`) with a
    /// q-value above zero; an explicit entry overrides `*`.
    fn parse(v: &str) -> Self {
        let (mut br, mut gzip, mut star) = (None, None, None);
        for item in v.split(',') {
            let mut parts = item.split(';');
            let name = parts.next().unwrap_or("").trim().to_ascii_lowercase();
            let mut q = 1.0f32;
            for p in parts {
                if let Some(val) = p.trim().strip_prefix("q=") {
                    q = val.trim().parse().unwrap_or(0.0);
                }
            }
            let ok = q > 0.0;
            match name.as_str() {
                "br" => br = Some(ok),
                "gzip" | "x-gzip" => gzip = Some(ok),
                "*" => star = Some(ok),
                _ => {}
            }
        }
        let star = star.unwrap_or(false);
        Encodings {
            br: br.unwrap_or(star),
            gzip: gzip.unwrap_or(star),
        }
    }
}

/// A precompressed sibling (`<file>.br` / `<file>.gz`) inside the root.
async fn sibling(root: &Path, file: &Path, ext: &str) -> Option<Vec<u8>> {
    let mut name = file.file_name()?.to_os_string();
    name.push(ext);
    let full = tokio::fs::canonicalize(file.with_file_name(name))
        .await
        .ok()?;
    if !full.starts_with(root) || !tokio::fs::metadata(&full).await.ok()?.is_file() {
        return None;
    }
    tokio::fs::read(&full).await.ok()
}

/// gzip in memory, through tower-http's encoder (the gzip the node's other
/// routes already use), so no new dependency is needed.
async fn gzip(bytes: Vec<u8>) -> Option<Vec<u8>> {
    use tower::ServiceExt;
    let body = axum::body::Bytes::from(bytes);
    let inner = tower::service_fn(move |_req: Request<Body>| {
        let b = body.clone();
        async move { Ok::<_, std::convert::Infallible>(Response::new(Body::from(b))) }
    });
    let always = |_: StatusCode,
                  _: axum::http::Version,
                  _: &axum::http::HeaderMap,
                  _: &axum::http::Extensions| true;
    let svc = tower_http::compression::Compression::new(inner).compress_when(always);
    let req = Request::builder()
        .header(header::ACCEPT_ENCODING, "gzip")
        .body(Body::empty())
        .ok()?;
    let res = svc.oneshot(req).await.ok()?;
    if res.headers().get(header::CONTENT_ENCODING)? != "gzip" {
        return None;
    }
    let out = axum::body::to_bytes(Body::new(res.into_body()), usize::MAX)
        .await
        .ok()?;
    Some(out.to_vec())
}

/// The body to send and its Content-Encoding, if any.
async fn encode(
    root: &Path,
    file: &Path,
    bytes: Vec<u8>,
    accept: Encodings,
) -> (Vec<u8>, Option<&'static str>) {
    if accept.br {
        if let Some(b) = sibling(root, file, ".br").await {
            return (b, Some("br"));
        }
    }
    if accept.gzip {
        if let Some(b) = sibling(root, file, ".gz").await {
            return (b, Some("gzip"));
        }
        if bytes.len() <= MAX_INLINE_GZIP {
            if let Some(z) = gzip(bytes.clone()).await {
                if z.len() < bytes.len() {
                    return (z, Some("gzip"));
                }
            }
        }
    }
    (bytes, None)
}

/// The CSP for one response. Scripts and styles come from the site itself;
/// an inline `<script>` or `<style>` block in an HTML page is allowed by its
/// sha256 hash, computed from the bytes being served. Style attributes are
/// allowed (they cannot run code). Reads go to the site and to emem.dev.
/// `wasm` adds `'wasm-unsafe-eval'`, which the docs' static search index
/// (Pagefind, WebAssembly) needs; it allows compiling wasm, not `eval`.
fn csp(html: Option<&str>, wasm: bool) -> String {
    let mut scripts = String::new();
    let mut styles = String::new();
    if let Some(page) = html {
        crate::extract_inline_blocks(page, "script", |open_tag, body| {
            if !crate::has_src_attr(open_tag) && !body.trim().is_empty() {
                scripts.push_str(&format!(" 'sha256-{}'", crate::sha256_b64(body)));
            }
        });
        crate::extract_inline_blocks(page, "style", |_open_tag, body| {
            if !body.trim().is_empty() {
                styles.push_str(&format!(" 'sha256-{}'", crate::sha256_b64(body)));
            }
        });
    }
    let wasm = if wasm { " 'wasm-unsafe-eval'" } else { "" };
    format!(
        "default-src 'none'; script-src 'self'{wasm}{scripts}; style-src 'self'{styles}; \
         style-src-attr 'unsafe-inline'; img-src 'self' data:; font-src 'self'; \
         connect-src 'self' https://emem.dev; manifest-src 'self'; base-uri 'none'; \
         form-action 'none'; frame-ancestors 'none'; object-src 'none'"
    )
}

fn respond(
    status: StatusCode,
    ctype: &str,
    body: Vec<u8>,
    csp_value: &str,
    head: bool,
    cache: &'static str,
) -> Response {
    let len = body.len();
    let mut r = Response::new(if head {
        Body::empty()
    } else {
        Body::from(body)
    });
    *r.status_mut() = status;
    let h = r.headers_mut();
    if let Ok(v) = HeaderValue::from_str(ctype) {
        h.insert(header::CONTENT_TYPE, v);
    }
    h.insert(header::CONTENT_LENGTH, HeaderValue::from(len));
    h.insert(header::CACHE_CONTROL, HeaderValue::from_static(cache));
    h.insert(
        "x-content-type-options",
        HeaderValue::from_static("nosniff"),
    );
    h.insert(
        "referrer-policy",
        HeaderValue::from_static("strict-origin-when-cross-origin"),
    );
    h.insert(
        "strict-transport-security",
        HeaderValue::from_static("max-age=31536000"),
    );
    if let Ok(v) = HeaderValue::from_str(csp_value) {
        h.insert("content-security-policy", v);
    }
    r
}

/// The 404 answer when a file vanished between lookup and read: the
/// directory's own `404.html` when it has one, else a short page.
async fn not_found(root: Option<&Path>, head: bool, wasm: bool) -> Response {
    if let Some(root) = root {
        if let Ok(bytes) = tokio::fs::read(root.join("404.html")).await {
            let page = String::from_utf8_lossy(&bytes).into_owned();
            return respond(
                StatusCode::NOT_FOUND,
                "text/html; charset=utf-8",
                bytes,
                &csp(Some(&page), wasm),
                head,
                CACHE_SHORT,
            );
        }
    }
    respond(
        StatusCode::NOT_FOUND,
        "text/html; charset=utf-8",
        b"<!doctype html><meta charset=utf-8><title>Not found</title><h1>Not found</h1><p><a href=\"/\">Home</a></p>\n".to_vec(),
        &csp(None, false),
        head,
        CACHE_SHORT,
    )
}

/// What a URL path resolves to under a root.
#[derive(Debug, PartialEq)]
enum Found {
    File(PathBuf),
    /// A directory with an `index.html`, asked for without the trailing slash.
    DirNoSlash,
}

/// Resolve a URL path to a file under `root`, or None. The path is
/// percent-decoded, `/` and a trailing `/` map to `index.html`, and the
/// result must canonicalize to a regular file inside the canonical root.
async fn resolve(root: &Path, url_path: &str) -> Option<Found> {
    let decoded = percent_decode(url_path)?;
    if decoded.contains('\0') || decoded.contains('\\') {
        return None;
    }
    let mut rel = PathBuf::new();
    for seg in decoded.split('/') {
        match seg {
            "" | "." => {}
            ".." => return None,
            s => rel.push(s),
        }
    }
    if decoded.ends_with('/') || rel.as_os_str().is_empty() {
        rel.push("index.html");
    }
    let root = tokio::fs::canonicalize(root).await.ok()?;
    let mut full = tokio::fs::canonicalize(root.join(&rel)).await.ok()?;
    let mut dir_no_slash = false;
    if tokio::fs::metadata(&full).await.ok()?.is_dir() {
        full = tokio::fs::canonicalize(full.join("index.html"))
            .await
            .ok()?;
        dir_no_slash = true;
    }
    if !full.starts_with(&root) || !tokio::fs::metadata(&full).await.ok()?.is_file() {
        return None;
    }
    Some(if dir_no_slash {
        Found::DirNoSlash
    } else {
        Found::File(full)
    })
}

fn percent_decode(s: &str) -> Option<String> {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' {
            let hex = s.get(i + 1..i + 3)?;
            out.push(u8::from_str_radix(hex, 16).ok()?);
            i += 3;
        } else {
            out.push(b[i]);
            i += 1;
        }
    }
    String::from_utf8(out).ok()
}

/// Serve `rel` (the path inside `root`) for the request path `url_path`.
async fn serve(
    method: &Method,
    rel: &str,
    url_path: &str,
    accept: Encodings,
    root: &Path,
) -> Response {
    let head = method == Method::HEAD;
    let wasm = split_docs(url_path).is_some();
    if method != Method::GET && !head {
        let mut r = respond(
            StatusCode::METHOD_NOT_ALLOWED,
            "text/plain; charset=utf-8",
            b"method not allowed\n".to_vec(),
            &csp(None, false),
            false,
            CACHE_SHORT,
        );
        r.headers_mut()
            .insert(header::ALLOW, HeaderValue::from_static("GET, HEAD"));
        return r;
    }
    let file = match resolve(root, rel).await {
        Some(Found::File(f)) => f,
        Some(Found::DirNoSlash) => {
            let rel = format!("{}/", rel.trim_end_matches('/'));
            match resolve(root, &rel).await {
                Some(Found::File(f)) => f,
                _ => return not_found(Some(root), head, wasm).await,
            }
        }
        None => return not_found(Some(root), head, wasm).await,
    };
    let Ok(bytes) = tokio::fs::read(&file).await else {
        return not_found(Some(root), head, wasm).await;
    };
    let ctype = content_type(&file);
    let policy = if ctype.starts_with("text/html") {
        csp(Some(&String::from_utf8_lossy(&bytes)), wasm)
    } else {
        csp(None, wasm)
    };
    let cache = if immutable_path(rel) {
        CACHE_IMMUTABLE
    } else {
        CACHE_SHORT
    };
    if !compressible(ctype) {
        return respond(StatusCode::OK, ctype, bytes, &policy, head, cache);
    }
    let root = match tokio::fs::canonicalize(root).await {
        Ok(r) => r,
        Err(_) => return not_found(None, head, wasm).await,
    };
    let (body, enc) = encode(&root, &file, bytes, accept).await;
    let mut r = respond(StatusCode::OK, ctype, body, &policy, head, cache);
    let h = r.headers_mut();
    h.insert(header::VARY, HeaderValue::from_static("accept-encoding"));
    if let Some(e) = enc {
        h.insert(header::CONTENT_ENCODING, HeaderValue::from_static(e));
    }
    r
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::routing::get;
    use axum::Router;
    use tower::ServiceExt;

    fn gunzip(b: &[u8]) -> String {
        use std::io::Read;
        let mut out = String::new();
        flate2::read::GzDecoder::new(b)
            .read_to_string(&mut out)
            .unwrap();
        out
    }

    #[test]
    fn accept_encoding_is_parsed_with_q_values() {
        let p = Encodings::parse;
        assert_eq!(
            p("gzip, deflate, br"),
            Encodings {
                br: true,
                gzip: true
            }
        );
        assert_eq!(
            p("gzip"),
            Encodings {
                br: false,
                gzip: true
            }
        );
        assert_eq!(
            p("br;q=0, gzip;q=0.5"),
            Encodings {
                br: false,
                gzip: true
            }
        );
        assert_eq!(
            p("*"),
            Encodings {
                br: true,
                gzip: true
            }
        );
        assert_eq!(
            p("*, gzip;q=0"),
            Encodings {
                br: true,
                gzip: false
            }
        );
        assert_eq!(p("identity"), Encodings::default());
        assert_eq!(p(""), Encodings::default());
    }

    fn main_app(dirs: Dirs) -> Router {
        Router::new()
            .route("/", get(|| async { "node home" }))
            .route("/v1/health", get(|| async { "node health" }))
            .route("/verify", get(|| async { "node verify" }))
            .route("/rlvr/board", get(|| async { "node board" }))
            .route("/privacy", get(|| async { "node privacy" }))
            .route("/llms.txt", get(|| async { "node llms" }))
            .route("/account/login", get(|| async { "account page" }))
            .route("/pricing", get(|| async { "node pricing" }))
            .route("/docs/*p", get(|| async { "node docs" }))
            .route("/img/node.png", get(|| async { "node image" }))
            .route(
                "/mcp",
                get(|| async { "node mcp" }).post(|| async { "node mcp post" }),
            )
            .fallback(|| async { (StatusCode::NOT_FOUND, "node 404") })
            .layer(axum::middleware::from_fn(move |req, next| {
                let d = dirs.clone();
                async move { gate(&d, req, next).await }
            }))
    }

    async fn call_full(
        dirs: &Dirs,
        method: &str,
        host: &str,
        path: &str,
        headers: &[(&str, &str)],
    ) -> (StatusCode, axum::http::HeaderMap, Vec<u8>) {
        let mut req = Request::builder()
            .method(method)
            .uri(path)
            .header("host", host);
        for (k, v) in headers {
            req = req.header(*k, *v);
        }
        let r = main_app(dirs.clone())
            .oneshot(req.body(Body::empty()).unwrap())
            .await
            .unwrap();
        let (parts, body) = r.into_parts();
        let b = axum::body::to_bytes(body, 1 << 24).await.unwrap();
        (parts.status, parts.headers, b.to_vec())
    }

    async fn main_call(
        dirs: &Dirs,
        method: &str,
        host: &str,
        path: &str,
    ) -> (StatusCode, axum::http::HeaderMap, String) {
        let (s, h, b) = call_full(dirs, method, host, path, &[]).await;
        (s, h, String::from_utf8_lossy(&b).into_owned())
    }

    fn main_dirs() -> (tempfile::TempDir, Dirs) {
        let d = tempfile::tempdir().unwrap();
        let p = d.path();
        for dir in [
            "site/pricing",
            "site/img",
            "site/_a",
            "site/fonts",
            "site/v1",
            "site/verify",
            "site/rlvr/board",
            "docs/guides/memory",
            "docs/_astro",
            "docs/pagefind",
        ] {
            std::fs::create_dir_all(p.join(dir)).unwrap();
        }
        std::fs::write(
            p.join("site/index.html"),
            "<!doctype html><script>s=1</script>site home",
        )
        .unwrap();
        std::fs::write(p.join("site/pricing/index.html"), "site pricing").unwrap();
        std::fs::write(p.join("site/verify/index.html"), "site verify").unwrap();
        std::fs::write(p.join("site/rlvr/board/index.html"), "site board").unwrap();
        std::fs::write(p.join("site/style.css"), "p{}").unwrap();
        std::fs::write(p.join("site/app.js"), "1").unwrap();
        std::fs::write(p.join("site/img/a.svg"), "<svg/>").unwrap();
        std::fs::write(p.join("site/img/a.webp"), "x").unwrap();
        std::fs::write(p.join("site/f.woff2"), "x").unwrap();
        std::fs::write(p.join("site/fonts/i.woff2"), "x").unwrap();
        std::fs::write(p.join("site/_a/s.1.css"), "p{}").unwrap();
        std::fs::write(p.join("site/v1/health"), "site shadow").unwrap();
        std::fs::write(p.join("site/llms.txt"), "site shadow").unwrap();
        std::fs::write(p.join("secret.txt"), "outside the root").unwrap();
        #[cfg(unix)]
        std::os::unix::fs::symlink(p.join("secret.txt"), p.join("site/link.txt")).unwrap();
        std::fs::write(
            p.join("site/_redirects"),
            "# old pages\n/how-it-works /#core\n/teams /products/memory/ 301\n/old /new 302\n/privacy /docs/policies/privacy/\n/v1/health /x\n/llms.txt /x\n/verify/standard-tools /docs/x/\n/verify/* /verify/?q=:splat\n",
        )
        .unwrap();
        std::fs::write(
            p.join("docs/index.html"),
            "<!doctype html><script>d=1</script>docs home",
        )
        .unwrap();
        std::fs::write(p.join("docs/guides/memory/index.html"), "docs memory").unwrap();
        std::fs::write(p.join("docs/_astro/x.1.js"), "1").unwrap();
        std::fs::write(p.join("docs/pagefind/p.wasm"), "\0asm").unwrap();
        std::fs::write(
            p.join("docs/_redirects"),
            "/docs/memory.html /docs/guides/memory/\n",
        )
        .unwrap();
        let dirs = Dirs {
            retired_hosts: vec![DEFAULT_RETIRED_HOSTS.to_string()],
            canonical: DEFAULT_CANONICAL_ORIGIN.to_string(),
            site: Some(p.join("site")),
            docs: Some(p.join("docs")),
        };
        (d, dirs)
    }

    /// next.emem.dev, the website's preview host until the switch-over,
    /// sends every path to the same path on emem.dev, with or without a site.
    #[tokio::test]
    async fn a_retired_host_redirects_every_path_to_emem_dev() {
        let (_d, with_site) = main_dirs();
        let bare = Dirs {
            retired_hosts: vec![DEFAULT_RETIRED_HOSTS.to_string()],
            canonical: DEFAULT_CANONICAL_ORIGIN.to_string(),
            ..Dirs::default()
        };
        for dirs in [&with_site, &bare] {
            for (method, host, path, code, to) in [
                ("GET", "next.emem.dev", "/", 301, "https://emem.dev/"),
                ("GET", "next.emem.dev:443", "/x", 301, "https://emem.dev/x"),
                (
                    "GET",
                    "NEXT.emem.dev.",
                    "/pricing/",
                    301,
                    "https://emem.dev/pricing/",
                ),
                (
                    "HEAD",
                    "next.emem.dev",
                    "/docs/guides/memory/",
                    301,
                    "https://emem.dev/docs/guides/memory/",
                ),
                (
                    "GET",
                    "next.emem.dev",
                    "/v1/health",
                    301,
                    "https://emem.dev/v1/health",
                ),
                (
                    "GET",
                    "next.emem.dev",
                    "/verify?q=emem:fact:abc",
                    301,
                    "https://emem.dev/verify?q=emem:fact:abc",
                ),
                ("POST", "next.emem.dev", "/mcp", 308, "https://emem.dev/mcp"),
            ] {
                let (s, h, b) = main_call(dirs, method, host, path).await;
                assert_eq!(s.as_u16(), code, "{method} {host}{path}");
                assert_eq!(h["location"], to, "{method} {host}{path}");
                assert!(h.get("x-robots-tag").is_none());
                assert!(!b.contains("node") && !b.contains("site"), "{path}: {b}");
            }
        }
        // Other hosts, and look-alikes, are not redirected.
        for host in [
            "emem.dev",
            "www.emem.dev",
            "127.0.0.1:5051",
            "next.emem.dev.evil.org",
        ] {
            let (s, _, b) = main_call(&bare, "GET", host, "/v1/health").await;
            assert_eq!((s, b.as_str()), (StatusCode::OK, "node health"), "{host}");
        }
        // The list and the target come from the environment.
        let custom = Dirs {
            retired_hosts: vec!["old.example.org".into()],
            canonical: "https://node.example.org".into(),
            ..Dirs::default()
        };
        let (s, h, _) = main_call(&custom, "GET", "old.example.org", "/a?b=1").await;
        assert_eq!(
            (s, h["location"].to_str().unwrap()),
            (
                StatusCode::MOVED_PERMANENTLY,
                "https://node.example.org/a?b=1"
            )
        );
        let (_, _, b) = main_call(&custom, "GET", "next.emem.dev", "/v1/health").await;
        assert_eq!(b, "node health");
    }

    #[tokio::test]
    async fn site_and_docs_dirs_answer_before_the_node_on_other_hosts() {
        let (_d, dirs) = main_dirs();
        // The site's files answer first, indexable, with the site CSP.
        let (s, h, b) = main_call(&dirs, "GET", "emem.dev", "/").await;
        assert_eq!(
            (s, b.as_str()),
            (
                StatusCode::OK,
                "<!doctype html><script>s=1</script>site home"
            )
        );
        assert!(h.get("x-robots-tag").is_none());
        let csp = h["content-security-policy"].to_str().unwrap();
        assert!(csp.contains(&crate::sha256_b64("s=1")));
        assert!(!csp.contains("wasm-unsafe-eval"));
        assert!(csp.contains("connect-src 'self' https://emem.dev;"));
        assert!(!csp.contains("script-src 'self' 'unsafe-inline'"));
        assert_eq!(h["content-type"], "text/html; charset=utf-8");
        let (s, _, b) = main_call(&dirs, "GET", "emem.dev", "/pricing/").await;
        assert_eq!((s, b.as_str()), (StatusCode::OK, "site pricing"));
        // A directory without its slash is redirected to it, query kept.
        let (s, h, _) = main_call(&dirs, "GET", "emem.dev", "/pricing?a=1").await;
        assert_eq!(s, StatusCode::MOVED_PERMANENTLY);
        assert_eq!(h["location"], "/pricing/?a=1");
        // A file the site lacks falls through to the node.
        let (_, _, b) = main_call(&dirs, "GET", "emem.dev", "/img/node.png").await;
        assert_eq!(b, "node image");
        let (s, _, b) = main_call(&dirs, "GET", "emem.dev", "/nowhere").await;
        assert_eq!((s, b.as_str()), (StatusCode::NOT_FOUND, "node 404"));
        // Redirect table: exact paths, codes, query carried over.
        for (path, code, to) in [
            ("/how-it-works", 301, "/#core"),
            ("/teams", 301, "/products/memory/"),
            ("/teams?x=2", 301, "/products/memory/?x=2"),
            ("/old", 302, "/new"),
            ("/privacy", 301, "/docs/policies/privacy/"),
            ("/docs/memory.html", 301, "/docs/guides/memory/"),
            // A prefix rule: the rest of the path fills :splat; an exact rule above it wins.
            ("/verify/emem:fact:abc", 301, "/verify/?q=emem:fact:abc"),
            ("/verify/standard-tools", 301, "/docs/x/"),
        ] {
            let (s, h, _) = main_call(&dirs, "GET", "emem.dev", path).await;
            assert_eq!(
                (s.as_u16(), h["location"].to_str().unwrap()),
                (code, to),
                "{path}"
            );
        }
        // Node pages the site rebuilds are the site's in a browser; the query is kept.
        let (s, h, _) = main_call(&dirs, "GET", "emem.dev", "/verify?q=emem:fact:abc").await;
        assert_eq!(
            (s, h["location"].to_str().unwrap()),
            (StatusCode::MOVED_PERMANENTLY, "/verify/?q=emem:fact:abc")
        );
        let (_, _, b) = main_call(&dirs, "GET", "emem.dev", "/verify/").await;
        assert_eq!(b, "site verify");
        let (_, _, b) = main_call(&dirs, "GET", "emem.dev", "/rlvr/board/").await;
        assert_eq!(b, "site board");
        // An agent that asks for JSON, Markdown or text gets the node's answer.
        for accept in ["application/json", "text/markdown", "text/plain"] {
            for (path, body) in [("/verify", "node verify"), ("/privacy", "node privacy")] {
                let (s, _, b) =
                    call_full(&dirs, "GET", "emem.dev", path, &[("accept", accept)]).await;
                assert_eq!(
                    (s, String::from_utf8_lossy(&b).as_ref()),
                    (StatusCode::OK, body),
                    "{path} {accept}"
                );
            }
        }
        for accept in ["text/html,application/xhtml+xml,*/*;q=0.8", "*/*"] {
            let (s, _, _) =
                call_full(&dirs, "GET", "emem.dev", "/verify", &[("accept", accept)]).await;
            assert_eq!(s, StatusCode::MOVED_PERMANENTLY, "{accept}");
        }
        // Never shadowed: neither a file nor a redirect rule can take a node path.
        for (path, body) in [
            ("/v1/health", "node health"),
            ("/llms.txt", "node llms"),
            ("/account/login", "account page"),
            ("/mcp", "node mcp"),
        ] {
            let (s, _, b) = main_call(&dirs, "GET", "emem.dev", path).await;
            assert_eq!((s, b.as_str()), (StatusCode::OK, body), "{path}");
        }
        // Only GET and HEAD look in the directories.
        let (_, _, b) = main_call(&dirs, "POST", "emem.dev", "/mcp").await;
        assert_eq!(b, "node mcp post");
        let (s, h, b) = main_call(&dirs, "HEAD", "emem.dev", "/").await;
        assert_eq!((s, b.as_str()), (StatusCode::OK, ""));
        assert!(h.get("content-security-policy").is_some());
        // Docs: served from the docs dir with /docs taken off, wasm allowed for search.
        let (s, h, b) = main_call(&dirs, "GET", "emem.dev", "/docs/").await;
        assert_eq!(s, StatusCode::OK);
        assert!(b.ends_with("docs home"));
        assert!(h["content-security-policy"]
            .to_str()
            .unwrap()
            .contains("'wasm-unsafe-eval'"));
        let (s, h, _) = main_call(&dirs, "GET", "emem.dev", "/docs").await;
        assert_eq!(
            (s, h["location"].to_str().unwrap()),
            (StatusCode::MOVED_PERMANENTLY, "/docs/")
        );
        let (s, h, _) = main_call(&dirs, "GET", "emem.dev", "/docs/guides/memory").await;
        assert_eq!(
            (s, h["location"].to_str().unwrap()),
            (StatusCode::MOVED_PERMANENTLY, "/docs/guides/memory/")
        );
        let (_, h, _) = main_call(&dirs, "GET", "emem.dev", "/docs/_astro/x.1.js").await;
        assert_eq!(h["cache-control"], "public, max-age=31536000, immutable");
        let (_, h, _) = main_call(&dirs, "GET", "emem.dev", "/docs/pagefind/p.wasm").await;
        assert_eq!(h["content-type"], "application/wasm");
        // A docs page the new build lacks falls through to the node's baked docs.
        let (_, _, b) = main_call(&dirs, "GET", "emem.dev", "/docs/protocol.html").await;
        assert_eq!(b, "node docs");
        // Content types.
        for (path, ct) in [
            ("/style.css", "text/css; charset=utf-8"),
            ("/app.js", "text/javascript; charset=utf-8"),
            ("/img/a.svg", "image/svg+xml"),
            ("/img/a.webp", "image/webp"),
            ("/f.woff2", "font/woff2"),
        ] {
            let (s, h, _) = main_call(&dirs, "GET", "emem.dev", path).await;
            assert_eq!(s, StatusCode::OK, "{path}");
            assert_eq!(h["content-type"], ct, "{path}");
        }
        // Traversal and symlinks out of the root are refused and fall through, never leak.
        for path in [
            "/../secret.txt",
            "/img/../../secret.txt",
            "/%2e%2e/secret.txt",
            "/img/%2E%2E/%2e%2e/secret.txt",
            "/..%2fsecret.txt",
            "/link.txt",
            "/docs/%2e%2e/site/index.html",
        ] {
            let (_, _, b) = main_call(&dirs, "GET", "emem.dev", path).await;
            assert!(
                !b.contains("outside the root") && !b.contains("site home"),
                "{path}"
            );
        }
        // With neither dir set, every request reaches the node.
        let none = Dirs {
            retired_hosts: vec![DEFAULT_RETIRED_HOSTS.to_string()],
            canonical: DEFAULT_CANONICAL_ORIGIN.to_string(),
            ..Dirs::default()
        };
        for path in [
            "/",
            "/pricing",
            "/how-it-works",
            "/docs/memory.html",
            "/verify",
            "/privacy",
        ] {
            let (_, h, b) = main_call(&none, "GET", "emem.dev", path).await;
            assert!(b.starts_with("node"), "{path}: {b}");
            assert!(h.get("location").is_none());
        }
    }

    #[tokio::test]
    async fn site_files_are_compressed_and_cached_by_kind() {
        let (d, dirs) = main_dirs();
        let site = d.path().join("site");
        let call = |path: &'static str, ae: Option<&'static str>| {
            let dirs = dirs.clone();
            async move {
                let h: Vec<(&str, &str)> =
                    ae.map(|a| vec![("accept-encoding", a)]).unwrap_or_default();
                call_full(&dirs, "GET", "emem.dev", path, &h).await
            }
        };
        // In-memory gzip for text, Vary on text, never on images.
        let page = "<!doctype html><p>".to_string() + &"compress me ".repeat(400);
        std::fs::write(site.join("big.html"), &page).unwrap();
        let (s, h, b) = call("/big.html", Some("gzip, br")).await;
        assert_eq!(s, StatusCode::OK);
        assert_eq!(h["content-encoding"], "gzip");
        assert_eq!(h["vary"], "accept-encoding");
        assert_eq!(h["content-length"], b.len().to_string().as_str());
        assert!(b.len() < page.len());
        assert_eq!(gunzip(&b), page);
        let (_, h, b) = call("/big.html", None).await;
        assert!(h.get("content-encoding").is_none());
        assert_eq!(h["vary"], "accept-encoding");
        assert_eq!(b, page.as_bytes());
        let (_, h, _) = call("/big.html", Some("gzip;q=0")).await;
        assert!(h.get("content-encoding").is_none());
        let (_, h, b) = call_full(
            &dirs,
            "HEAD",
            "emem.dev",
            "/big.html",
            &[("accept-encoding", "gzip")],
        )
        .await;
        assert_eq!(h["content-encoding"], "gzip");
        assert!(b.is_empty());
        let (_, h, _) = call("/img/a.webp", Some("gzip, br")).await;
        assert!(h.get("content-encoding").is_none() && h.get("vary").is_none());
        // The CSP hash is of the page itself, not of compressed bytes.
        let (_, h, _) = call("/", Some("gzip")).await;
        assert!(h["content-security-policy"]
            .to_str()
            .unwrap()
            .contains(&crate::sha256_b64("s=1")));
        // Precompressed siblings win: .br when br is accepted, else .gz.
        std::fs::write(site.join("_a/app.1a2b.js"), "x".repeat(3000)).unwrap();
        std::fs::write(site.join("_a/app.1a2b.js.br"), "BROTLI").unwrap();
        std::fs::write(site.join("_a/app.1a2b.js.gz"), {
            use std::io::Write;
            let mut e = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::default());
            e.write_all(b"from the gz file").unwrap();
            e.finish().unwrap()
        })
        .unwrap();
        let (_, h, b) = call("/_a/app.1a2b.js", Some("gzip, br")).await;
        assert_eq!(
            (h["content-encoding"].to_str().unwrap(), b.as_slice()),
            ("br", &b"BROTLI"[..])
        );
        assert_eq!(h["content-type"], "text/javascript; charset=utf-8");
        let (_, h, b) = call("/_a/app.1a2b.js", Some("gzip")).await;
        assert_eq!(h["content-encoding"], "gzip");
        assert_eq!(gunzip(&b), "from the gz file");
        // A sibling that is a symlink out of the root is not used.
        #[cfg(unix)]
        {
            std::fs::write(site.join("out.css"), "a{}".repeat(500)).unwrap();
            std::os::unix::fs::symlink(d.path().join("secret.txt"), site.join("out.css.br"))
                .unwrap();
            let (_, h, b) = call("/out.css", Some("br")).await;
            assert!(h.get("content-encoding").is_none());
            assert!(!String::from_utf8_lossy(&b).contains("outside the root"));
        }
        // Over the in-memory cap and with no sibling: sent as it is.
        let huge = "y".repeat(MAX_INLINE_GZIP + 1);
        std::fs::write(site.join("huge.txt"), &huge).unwrap();
        let (_, h, b) = call("/huge.txt", Some("gzip")).await;
        assert!(h.get("content-encoding").is_none());
        assert_eq!(b.len(), huge.len());
        std::fs::write(site.join("sitemap.xml"), "<urlset/>").unwrap();
        let (_, h, _) = call("/sitemap.xml", None).await;
        assert_eq!(h["content-type"], "application/xml; charset=utf-8");
        // Cache: hashed assets under /_a/ and /fonts/ are immutable for a year.
        for path in ["/_a/app.1a2b.js", "/_a/s.1.css", "/fonts/i.woff2"] {
            let (s, h, _) = call(path, None).await;
            assert_eq!(s, StatusCode::OK, "{path}");
            assert_eq!(
                h["cache-control"], "public, max-age=31536000, immutable",
                "{path}"
            );
        }
        for path in ["/", "/style.css", "/img/a.svg"] {
            let (_, h, _) = call(path, None).await;
            assert_eq!(h["cache-control"], "public, max-age=60", "{path}");
        }
    }

    #[test]
    fn never_shadow_covers_the_node_surfaces() {
        for p in [
            "/v1",
            "/v1/health",
            "/mcp",
            "/mcp/full",
            "/a2a/tasks",
            "/.well-known/x",
            "/account",
            "/account/login",
            "/splats/a",
            "/skills/x",
            "/llms.txt",
            "/llms-full.txt",
            "/skills.md",
            "/robots.txt",
            "/openapi.json",
            "/docs/api",
            "/release.png",
            "/emem-verify-core.js",
            "/oauth/token",
            "/spec.md",
        ] {
            assert!(never_shadow(p), "{p}");
        }
        // Node pages: the site may answer them; a node without a site still does.
        for p in [
            "/",
            "/pricing",
            "/pricing/",
            "/research/",
            "/products/memory/",
            "/docs/",
            "/img/a.webp",
            "/sitemap.xml",
            "/how-it-works",
            "/the-long-version",
            "/v1x",
            "/verify",
            "/rlvr",
            "/rlvr/board",
            "/demos/x",
            "/worlds",
            "/whitepaper-v2",
            "/channel",
            "/spec",
            "/privacy",
            "/a2a",
        ] {
            assert!(!never_shadow(p), "{p}");
        }
    }
}
