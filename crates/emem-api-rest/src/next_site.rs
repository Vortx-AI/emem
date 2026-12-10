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

use axum::body::Body;
use axum::http::{header, HeaderValue, Method, Request, StatusCode};
use axum::middleware::Next;
use axum::response::Response;
use std::path::{Path, PathBuf};

const DEFAULT_HOST: &str = "next.emem.dev";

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
    drop(req);
    serve(&method, &path, site_dir().as_deref()).await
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
        _ => "application/octet-stream",
    }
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
    h.insert(
        header::CACHE_CONTROL,
        HeaderValue::from_static("public, max-age=60"),
    );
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
            );
        }
    }
    respond(
        StatusCode::NOT_FOUND,
        "text/html; charset=utf-8",
        b"<!doctype html><meta charset=utf-8><title>Not found</title><h1>Not found</h1><p><a href=\"/\">Home</a></p>\n".to_vec(),
        &csp(None),
        head,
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

async fn serve(method: &Method, path: &str, root: Option<&Path>) -> Response {
    let head = method == Method::HEAD;
    if method != Method::GET && !head {
        let mut r = respond(
            StatusCode::METHOD_NOT_ALLOWED,
            "text/plain; charset=utf-8",
            b"method not allowed\n".to_vec(),
            &csp(None),
            false,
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
    respond(StatusCode::OK, ctype, bytes, &policy, head)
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

    async fn call(
        method: &str,
        host: &str,
        path: &str,
    ) -> (StatusCode, axum::http::HeaderMap, String) {
        let req = Request::builder()
            .method(method)
            .uri(path)
            .header("host", host)
            .body(Body::empty())
            .unwrap();
        let r = app().oneshot(req).await.unwrap();
        let (parts, body) = r.into_parts();
        let b = axum::body::to_bytes(body, 1 << 20).await.unwrap();
        (
            parts.status,
            parts.headers,
            String::from_utf8_lossy(&b).into_owned(),
        )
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

        std::env::remove_var("EMEM_NEXT_SITE_DIR");
    }
}
