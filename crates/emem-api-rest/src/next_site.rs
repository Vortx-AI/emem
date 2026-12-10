//! A static preview site on a second host name.
//!
//! When a request's host is the preview host (`EMEM_NEXT_SITE_HOST`, default
//! `next.emem.dev`), this layer answers it from files in `EMEM_NEXT_SITE_DIR`
//! and never passes it on to the node's routes. So no API, account or MCP
//! route can be reached under that name. When the directory is not set, the
//! preview host answers 404 to everything. Requests for any other host pass
//! through unchanged.
//!
//! Files are read at request time, so the site can be replaced without a
//! release. Only GET and HEAD are served. A path is resolved under the
//! canonical root and refused if it leaves it (`..`, a symlink out).
//!
//! Text files (html, css, js, json, svg, xml, txt) are sent compressed when
//! the request's Accept-Encoding allows it: a `.br` or `.gz` file beside the
//! requested one is served when present, else the file is gzipped in memory
//! (up to `MAX_INLINE_GZIP` bytes). Files under `/_a/` and `/fonts/` have
//! hashed names and are cached for a year as immutable; everything else for
//! 60 seconds.

use axum::body::Body;
use axum::http::{header, HeaderValue, Method, Request, StatusCode};
use axum::middleware::Next;
use axum::response::Response;
use std::path::{Path, PathBuf};

const DEFAULT_HOST: &str = "next.emem.dev";

/// Largest file gzipped in memory per request; larger text files are sent
/// as they are unless a precompressed sibling exists.
const MAX_INLINE_GZIP: usize = 2 * 1024 * 1024;

const CACHE_SHORT: &str = "public, max-age=60";
const CACHE_IMMUTABLE: &str = "public, max-age=31536000, immutable";

/// The preview host name, lower case.
fn site_host() -> String {
    std::env::var("EMEM_NEXT_SITE_HOST")
        .ok()
        .map(|s| s.trim().to_ascii_lowercase())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| DEFAULT_HOST.to_string())
}

fn site_dir() -> Option<PathBuf> {
    std::env::var("EMEM_NEXT_SITE_DIR")
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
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
    // A bracketed IPv6 literal is never the preview host; keep it whole.
    let h = if h.starts_with('[') {
        h
    } else {
        h.split(':').next().unwrap_or(h)
    };
    let h = h.trim_end_matches('.');
    Some(h.to_ascii_lowercase())
}

/// Middleware: serves the preview host, passes every other host on.
pub(crate) async fn host_gate(req: Request<Body>, next: Next) -> Response {
    if request_host(&req).as_deref() != Some(site_host().as_str()) {
        return next.run(req).await;
    }
    let method = req.method().clone();
    let path = req.uri().path().to_string();
    let accept = req
        .headers()
        .get(header::ACCEPT_ENCODING)
        .and_then(|v| v.to_str().ok())
        .map(Encodings::parse)
        .unwrap_or_default();
    drop(req);
    serve(&method, &path, accept, site_dir().as_deref()).await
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
    url_path.starts_with("/_a/") || url_path.starts_with("/fonts/")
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
fn csp(html: Option<&str>) -> String {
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
    format!(
        "default-src 'none'; script-src 'self'{scripts}; style-src 'self'{styles}; \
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
        "x-robots-tag",
        HeaderValue::from_static("noindex, nofollow"),
    );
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

/// The 404 answer: the site's own `404.html` when it has one, else a short page.
async fn not_found(root: Option<&Path>, head: bool) -> Response {
    if let Some(root) = root {
        if let Ok(bytes) = tokio::fs::read(root.join("404.html")).await {
            let page = String::from_utf8_lossy(&bytes).into_owned();
            return respond(
                StatusCode::NOT_FOUND,
                "text/html; charset=utf-8",
                bytes,
                &csp(Some(&page)),
                head,
                CACHE_SHORT,
            );
        }
    }
    respond(
        StatusCode::NOT_FOUND,
        "text/html; charset=utf-8",
        b"<!doctype html><meta charset=utf-8><title>Not found</title><h1>Not found</h1><p><a href=\"/\">Home</a></p>\n".to_vec(),
        &csp(None),
        head,
        CACHE_SHORT,
    )
}

/// Resolve a URL path to a file under `root`, or None. The path is
/// percent-decoded, `/` and a trailing `/` map to `index.html`, and the
/// result must canonicalize to a regular file inside the canonical root.
async fn resolve(root: &Path, url_path: &str) -> Option<PathBuf> {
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
    if tokio::fs::metadata(&full).await.ok()?.is_dir() {
        full = tokio::fs::canonicalize(full.join("index.html"))
            .await
            .ok()?;
    }
    if !full.starts_with(&root) || !tokio::fs::metadata(&full).await.ok()?.is_file() {
        return None;
    }
    Some(full)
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

async fn serve(method: &Method, path: &str, accept: Encodings, root: Option<&Path>) -> Response {
    let head = method == Method::HEAD;
    if method != Method::GET && !head {
        let mut r = respond(
            StatusCode::METHOD_NOT_ALLOWED,
            "text/plain; charset=utf-8",
            b"method not allowed\n".to_vec(),
            &csp(None),
            false,
            CACHE_SHORT,
        );
        r.headers_mut()
            .insert(header::ALLOW, HeaderValue::from_static("GET, HEAD"));
        return r;
    }
    let Some(root) = root else {
        return not_found(None, head).await;
    };
    let Some(file) = resolve(root, path).await else {
        return not_found(Some(root), head).await;
    };
    let Ok(bytes) = tokio::fs::read(&file).await else {
        return not_found(Some(root), head).await;
    };
    let ctype = content_type(&file);
    let policy = if ctype.starts_with("text/html") {
        csp(Some(&String::from_utf8_lossy(&bytes)))
    } else {
        csp(None)
    };
    let cache = if immutable_path(path) {
        CACHE_IMMUTABLE
    } else {
        CACHE_SHORT
    };
    if !compressible(ctype) {
        return respond(StatusCode::OK, ctype, bytes, &policy, head, cache);
    }
    let root = match tokio::fs::canonicalize(root).await {
        Ok(r) => r,
        Err(_) => return not_found(None, head).await,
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

    fn site() -> tempfile::TempDir {
        let d = tempfile::tempdir().unwrap();
        let p = d.path();
        std::fs::create_dir_all(p.join("site/img")).unwrap();
        std::fs::write(
            p.join("site/index.html"),
            "<!doctype html><script>var a=1</script><p>preview home</p>",
        )
        .unwrap();
        std::fs::write(p.join("site/style.css"), "p{}").unwrap();
        std::fs::write(p.join("site/app.js"), "1").unwrap();
        std::fs::write(p.join("site/img/a.svg"), "<svg/>").unwrap();
        std::fs::write(p.join("site/img/b.webp"), "x").unwrap();
        std::fs::write(p.join("site/f.woff2"), "x").unwrap();
        std::fs::write(p.join("secret.txt"), "outside the root").unwrap();
        #[cfg(unix)]
        std::os::unix::fs::symlink(p.join("secret.txt"), p.join("site/link.txt")).unwrap();
        d
    }

    fn app() -> Router {
        Router::new()
            .route("/v1/health", get(|| async { "node health" }))
            .route("/account/login", get(|| async { "account page" }))
            .fallback(|| async { (StatusCode::NOT_FOUND, "node 404") })
            .layer(axum::middleware::from_fn(host_gate))
    }

    async fn call_raw(
        method: &str,
        host: &str,
        path: &str,
        accept_encoding: Option<&str>,
    ) -> (StatusCode, axum::http::HeaderMap, Vec<u8>) {
        let mut req = Request::builder()
            .method(method)
            .uri(path)
            .header("host", host);
        if let Some(ae) = accept_encoding {
            req = req.header("accept-encoding", ae);
        }
        let r = app()
            .oneshot(req.body(Body::empty()).unwrap())
            .await
            .unwrap();
        let (parts, body) = r.into_parts();
        let b = axum::body::to_bytes(body, 1 << 24).await.unwrap();
        (parts.status, parts.headers, b.to_vec())
    }

    async fn call(
        method: &str,
        host: &str,
        path: &str,
    ) -> (StatusCode, axum::http::HeaderMap, String) {
        let (s, h, b) = call_raw(method, host, path, None).await;
        (s, h, String::from_utf8_lossy(&b).into_owned())
    }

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

    // One test, because the site is configured through process env.
    #[tokio::test]
    async fn the_preview_host_serves_only_its_static_files() {
        let d = site();
        std::env::remove_var("EMEM_NEXT_SITE_HOST");

        // Unset directory: the preview host gets 404 for everything.
        std::env::remove_var("EMEM_NEXT_SITE_DIR");
        let (s, h, _) = call("GET", "next.emem.dev", "/").await;
        assert_eq!(s, StatusCode::NOT_FOUND);
        assert!(h.get("x-robots-tag").is_some());
        let (s, _, b) = call("GET", "next.emem.dev", "/v1/health").await;
        assert_eq!(s, StatusCode::NOT_FOUND);
        assert!(!b.contains("node health"));

        std::env::set_var("EMEM_NEXT_SITE_DIR", d.path().join("site"));

        // Index, headers, CSP with the inline script's hash.
        for path in ["/", "/index.html"] {
            let (s, h, b) = call("GET", "next.emem.dev:443", path).await;
            assert_eq!(s, StatusCode::OK, "{path}");
            assert!(b.contains("preview home"));
            assert_eq!(h["content-type"], "text/html; charset=utf-8");
            assert_eq!(h["x-robots-tag"], "noindex, nofollow");
            assert_eq!(h["cache-control"], "public, max-age=60");
            let csp = h["content-security-policy"].to_str().unwrap();
            assert!(csp.contains(&format!("'sha256-{}'", crate::sha256_b64("var a=1"))));
            assert!(csp.contains("connect-src 'self' https://emem.dev;"));
            assert!(!csp.contains("script-src 'self' 'unsafe-inline'"));
        }
        let (s, _, b) = call("GET", "NEXT.emem.dev", "/").await;
        assert_eq!((s, b.contains("preview home")), (StatusCode::OK, true));

        // Content types.
        for (path, ct) in [
            ("/style.css", "text/css; charset=utf-8"),
            ("/app.js", "text/javascript; charset=utf-8"),
            ("/img/a.svg", "image/svg+xml"),
            ("/img/b.webp", "image/webp"),
            ("/f.woff2", "font/woff2"),
        ] {
            let (s, h, _) = call("GET", "next.emem.dev", path).await;
            assert_eq!(s, StatusCode::OK, "{path}");
            assert_eq!(h["content-type"], ct, "{path}");
        }

        // HEAD has headers and no body; other methods are refused.
        let (s, h, b) = call("HEAD", "next.emem.dev", "/").await;
        assert_eq!((s, b.as_str()), (StatusCode::OK, ""));
        assert!(h.get("content-security-policy").is_some());
        let (s, h, _) = call("POST", "next.emem.dev", "/").await;
        assert_eq!(s, StatusCode::METHOD_NOT_ALLOWED);
        assert_eq!(h["allow"], "GET, HEAD");

        // Traversal and symlinks out of the root are refused.
        for path in [
            "/../secret.txt",
            "/img/../../secret.txt",
            "/%2e%2e/secret.txt",
            "/img/%2E%2E/%2e%2e/secret.txt",
            "/..%2fsecret.txt",
            "/link.txt",
            "/missing.html",
        ] {
            let (s, h, b) = call("GET", "next.emem.dev", path).await;
            assert_eq!(s, StatusCode::NOT_FOUND, "{path}");
            assert!(!b.contains("outside the root"), "{path}");
            assert_eq!(h["x-robots-tag"], "noindex, nofollow");
        }

        // No node route is reachable on the preview host.
        for path in ["/v1/health", "/account/login", "/mcp", "/v1/facts/x"] {
            let (s, _, b) = call("GET", "next.emem.dev", path).await;
            assert_eq!(s, StatusCode::NOT_FOUND, "{path}");
            assert!(!b.contains("node health") && !b.contains("account page"));
        }
        let (s, _, _) = call("POST", "next.emem.dev", "/mcp").await;
        assert_eq!(s, StatusCode::METHOD_NOT_ALLOWED);

        // A site 404 page is used when the site has one, and read live.
        std::fs::write(d.path().join("site/404.html"), "site says missing").unwrap();
        let (s, _, b) = call("GET", "next.emem.dev", "/nope").await;
        assert_eq!(
            (s, b.as_str()),
            (StatusCode::NOT_FOUND, "site says missing")
        );

        // Every other host is unchanged.
        for host in [
            "emem.dev",
            "www.emem.dev",
            "127.0.0.1:5051",
            "example.org",
            "next.emem.dev.evil.org",
        ] {
            let (s, h, b) = call("GET", host, "/v1/health").await;
            assert_eq!((s, b.as_str()), (StatusCode::OK, "node health"), "{host}");
            assert!(h.get("x-robots-tag").is_none());
            let (s, _, b) = call("GET", host, "/").await;
            assert_eq!(
                (s, b.as_str()),
                (StatusCode::NOT_FOUND, "node 404"),
                "{host}"
            );
        }

        // Compression: in-memory gzip for text, Vary on text, never on images.
        let page = "<!doctype html><p>".to_string() + &"compress me ".repeat(400);
        std::fs::write(d.path().join("site/big.html"), &page).unwrap();
        let (s, h, b) = call_raw("GET", "next.emem.dev", "/big.html", Some("gzip, br")).await;
        assert_eq!(s, StatusCode::OK);
        assert_eq!(h["content-encoding"], "gzip");
        assert_eq!(h["vary"], "accept-encoding");
        assert_eq!(h["content-length"], b.len().to_string().as_str());
        assert!(b.len() < page.len());
        assert_eq!(gunzip(&b), page);
        let (_, h, b) = call_raw("GET", "next.emem.dev", "/big.html", None).await;
        assert!(h.get("content-encoding").is_none());
        assert_eq!(h["vary"], "accept-encoding");
        assert_eq!(b, page.as_bytes());
        let (_, h, _) = call_raw("GET", "next.emem.dev", "/big.html", Some("gzip;q=0")).await;
        assert!(h.get("content-encoding").is_none());
        let (_, h, b) = call_raw("HEAD", "next.emem.dev", "/big.html", Some("gzip")).await;
        assert_eq!(h["content-encoding"], "gzip");
        assert!(b.is_empty());
        let (_, h, _) = call_raw("GET", "next.emem.dev", "/img/b.webp", Some("gzip, br")).await;
        assert!(h.get("content-encoding").is_none() && h.get("vary").is_none());
        // The CSP hash is of the page itself, not of compressed bytes.
        let (_, h, _) = call_raw("GET", "next.emem.dev", "/", Some("gzip")).await;
        assert!(h["content-security-policy"]
            .to_str()
            .unwrap()
            .contains(&crate::sha256_b64("var a=1")));

        // Precompressed siblings win: .br when br is accepted, else .gz.
        std::fs::create_dir_all(d.path().join("site/_a")).unwrap();
        std::fs::write(d.path().join("site/_a/app.1a2b.js"), "x".repeat(3000)).unwrap();
        std::fs::write(d.path().join("site/_a/app.1a2b.js.br"), "BROTLI").unwrap();
        std::fs::write(d.path().join("site/_a/app.1a2b.js.gz"), {
            use std::io::Write;
            let mut e = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::default());
            e.write_all(b"from the gz file").unwrap();
            e.finish().unwrap()
        })
        .unwrap();
        let (_, h, b) = call_raw("GET", "next.emem.dev", "/_a/app.1a2b.js", Some("gzip, br")).await;
        assert_eq!(
            (h["content-encoding"].to_str().unwrap(), b.as_slice()),
            ("br", &b"BROTLI"[..])
        );
        assert_eq!(h["content-type"], "text/javascript; charset=utf-8");
        let (_, h, b) = call_raw("GET", "next.emem.dev", "/_a/app.1a2b.js", Some("gzip")).await;
        assert_eq!(h["content-encoding"], "gzip");
        assert_eq!(gunzip(&b), "from the gz file");
        // A sibling that is a symlink out of the root is not used.
        #[cfg(unix)]
        {
            std::fs::write(d.path().join("site/out.css"), "a{}".repeat(500)).unwrap();
            std::os::unix::fs::symlink(
                d.path().join("secret.txt"),
                d.path().join("site/out.css.br"),
            )
            .unwrap();
            let (_, h, b) = call_raw("GET", "next.emem.dev", "/out.css", Some("br")).await;
            assert!(h.get("content-encoding").is_none());
            assert!(!String::from_utf8_lossy(&b).contains("outside the root"));
        }
        // Over the in-memory cap and with no sibling: sent as it is.
        let huge = "y".repeat(MAX_INLINE_GZIP + 1);
        std::fs::write(d.path().join("site/huge.txt"), &huge).unwrap();
        let (_, h, b) = call_raw("GET", "next.emem.dev", "/huge.txt", Some("gzip")).await;
        assert!(h.get("content-encoding").is_none());
        assert_eq!(b.len(), huge.len());
        std::fs::write(d.path().join("site/sitemap.xml"), "<urlset/>").unwrap();
        let (_, h, _) = call("GET", "next.emem.dev", "/sitemap.xml").await;
        assert_eq!(h["content-type"], "application/xml; charset=utf-8");

        // Cache: hashed assets under /_a/ and /fonts/ are immutable for a year.
        std::fs::create_dir_all(d.path().join("site/fonts")).unwrap();
        std::fs::write(d.path().join("site/fonts/i.woff2"), "x").unwrap();
        for path in ["/_a/app.1a2b.js", "/fonts/i.woff2"] {
            let (s, h, _) = call("GET", "next.emem.dev", path).await;
            assert_eq!(s, StatusCode::OK, "{path}");
            assert_eq!(
                h["cache-control"], "public, max-age=31536000, immutable",
                "{path}"
            );
        }
        for path in [
            "/",
            "/style.css",
            "/img/a.svg",
            "/_a/missing.js",
            "/fonts/none.woff2",
        ] {
            let (_, h, _) = call("GET", "next.emem.dev", path).await;
            assert_eq!(h["cache-control"], "public, max-age=60", "{path}");
        }

        std::env::remove_var("EMEM_NEXT_SITE_DIR");
    }
}
