//! The one door to the network. [`UreqTransport`] is the real one;
//! [`Recorded`] answers from recorded responses (tests, demo mode).

use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::error::{Error, Result};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Method {
    Get,
    Post,
    Delete,
}

#[derive(Debug, Clone)]
pub struct Request {
    pub method: Method,
    pub url: String,
    pub headers: Vec<(String, String)>,
    pub body: Option<Vec<u8>>,
}

impl Request {
    pub fn get(url: impl Into<String>) -> Self {
        Request { method: Method::Get, url: url.into(), headers: Vec::new(), body: None }
    }

    pub fn post_json(url: impl Into<String>, body: &impl serde::Serialize) -> Result<Self> {
        let bytes = serde_json::to_vec(body).map_err(|e| Error::decode("request", e))?;
        Ok(Request {
            method: Method::Post,
            url: url.into(),
            headers: vec![("Content-Type".into(), "application/json".into())],
            body: Some(bytes),
        })
    }

    pub fn header(mut self, name: &str, value: impl Into<String>) -> Self {
        self.headers.push((name.to_string(), value.into()));
        self
    }

    /// The URL without its query string (what [`Recorded`] matches on).
    pub fn path(&self) -> &str {
        self.url.split('?').next().unwrap_or(&self.url)
    }

    /// One query parameter (first value), percent-decoded.
    pub fn query(&self, name: &str) -> Option<String> {
        let q = self.url.split_once('?')?.1;
        q.split('&').find_map(|kv| {
            let (k, v) = kv.split_once('=').unwrap_or((kv, ""));
            (decode(k) == name).then(|| decode(v))
        })
    }
}

#[derive(Debug, Clone)]
pub struct Response {
    pub status: u16,
    pub body: Vec<u8>,
}

/// A body read as it arrives (audio streams).
pub struct Streaming {
    pub status: u16,
    /// From Content-Length, when the server says.
    pub len: Option<u64>,
    pub reader: Box<dyn std::io::Read + Send>,
}

/// Something that sends a [`Request`]. Must be usable from any thread.
pub trait Transport: Send + Sync {
    fn send(&self, req: Request) -> Result<Response>;

    /// Like `send`, but the body is read while it arrives (no size limit).
    fn open(&self, req: Request) -> Result<Streaming> {
        let r = self.send(req)?;
        let len = Some(r.body.len() as u64);
        Ok(Streaming { status: r.status, len, reader: Box::new(std::io::Cursor::new(r.body)) })
    }
}

/// Largest JSON answer read (a 10 000-song playlist is a few MB).
const MAX_BODY: u64 = 64 * 1024 * 1024;

/// HTTP(S) through ureq, TLS by rustls + ring with the Mozilla root certificates.
pub struct UreqTransport {
    agent: ureq::Agent,
}

impl UreqTransport {
    // rustls nudges towards aws-lc-rs (post-quantum key exchange); ring builds with
    // plain MSVC and the Android NDK, and a home music server is fine without PQ.
    #[allow(deprecated)]
    pub fn new(timeout: Duration) -> Self {
        use ureq::tls::{TlsConfig, TlsProvider};
        let tls = TlsConfig::builder()
            .provider(TlsProvider::Rustls)
            .unversioned_rustls_crypto_provider(Arc::new(rustls::crypto::ring::default_provider()))
            .build();
        let agent = ureq::Agent::config_builder()
            .timeout_global(Some(timeout))
            .timeout_connect(Some(Duration::from_secs(5).min(timeout)))
            // plsync's server (uvicorn) closes idle connections after 5 s, ureq keeps them
            // 15 s: reusing one in between fails with "the connection dropped".
            .max_idle_age(Duration::from_secs(4))
            // Playlists and covers load several at a time: each keeps its connection.
            .max_idle_connections_per_host(8)
            .http_status_as_error(false)
            .user_agent(format!("{}/{}", crate::CLIENT_NAME, crate::VERSION))
            .tls_config(tls)
            .build()
            .new_agent();
        UreqTransport { agent }
    }
}

impl Default for UreqTransport {
    fn default() -> Self {
        UreqTransport::new(Duration::from_secs(20))
    }
}

impl Transport for UreqTransport {
    fn send(&self, req: Request) -> Result<Response> {
        let host = host_of(&req.url);
        let net = |e: ureq::Error| net_error(host, &e);
        let mut resp = match req.method {
            Method::Get | Method::Delete => {
                let mut r =
                    if req.method == Method::Get { self.agent.get(&req.url) } else { self.agent.delete(&req.url) };
                for (k, v) in &req.headers {
                    r = r.header(k.as_str(), v.as_str());
                }
                r.call().map_err(net)?
            }
            Method::Post => {
                let mut r = self.agent.post(&req.url);
                for (k, v) in &req.headers {
                    r = r.header(k.as_str(), v.as_str());
                }
                r.send(req.body.as_deref().unwrap_or(&[])).map_err(net)?
            }
        };
        let status = resp.status().as_u16();
        let body = resp.body_mut().with_config().limit(MAX_BODY).read_to_vec().map_err(net)?;
        Ok(Response { status, body })
    }

    fn open(&self, req: Request) -> Result<Streaming> {
        let host = host_of(&req.url).to_string();
        let mut r = self.agent.get(&req.url);
        for (k, v) in &req.headers {
            r = r.header(k.as_str(), v.as_str());
        }
        // Long songs over slow links: no overall time limit, only per read.
        let resp = r
            .config()
            .timeout_global(None)
            .timeout_per_read(Some(Duration::from_secs(30)))
            .build()
            .call()
            .map_err(|e| net_error(&host, &e))?;
        let status = resp.status().as_u16();
        let len = resp.headers().get("content-length").and_then(|v| v.to_str().ok()).and_then(|v| v.parse().ok());
        let reader = resp.into_body().into_reader();
        Ok(Streaming { status, len, reader: Box::new(reader) })
    }
}

/// Answers from recorded responses, matched on method + URL path (+ an
/// optional query parameter such as Subsonic's `id`). Unknown requests get
/// a network error. Every request is remembered for tests to look at.
type Routes = HashMap<String, (u16, Vec<u8>)>;

#[derive(Default, Clone)]
pub struct Recorded {
    routes: Arc<Mutex<Routes>>,
    seen: Arc<Mutex<Vec<Request>>>,
}

impl Recorded {
    pub fn new() -> Self {
        Self::default()
    }

    fn key(method: Method, path_suffix: &str, id: Option<&str>) -> String {
        format!("{method:?} {path_suffix} {}", id.unwrap_or(""))
    }

    /// Answer requests whose path ends with `path_suffix` (e.g. `/rest/getPlaylists`).
    pub fn on(&self, method: Method, path_suffix: &str, status: u16, body: impl Into<Vec<u8>>) -> &Self {
        self.routes.lock().unwrap().insert(Self::key(method, path_suffix, None), (status, body.into()));
        self
    }

    /// Like [`Recorded::on`], only for requests with `?id=<id>`.
    pub fn on_id(&self, method: Method, path_suffix: &str, id: &str, status: u16, body: impl Into<Vec<u8>>) -> &Self {
        self.routes.lock().unwrap().insert(Self::key(method, path_suffix, Some(id)), (status, body.into()));
        self
    }

    pub fn requests(&self) -> Vec<Request> {
        self.seen.lock().unwrap().clone()
    }
}

impl Transport for Recorded {
    fn send(&self, req: Request) -> Result<Response> {
        self.seen.lock().unwrap().push(req.clone());
        let routes = self.routes.lock().unwrap();
        let path = req.path();
        let id = req.query("id").or_else(|| req.query("playlistId"));
        let hit = routes
            .iter()
            .filter(|(k, _)| {
                let mut parts = k.splitn(3, ' ');
                let (m, suffix, want_id) = (parts.next().unwrap(), parts.next().unwrap(), parts.next().unwrap_or(""));
                m == format!("{:?}", req.method)
                    && path.ends_with(suffix)
                    && (want_id.is_empty() || id.as_deref() == Some(want_id))
            })
            // an id-specific answer wins over a general one
            .max_by_key(|(k, _)| !k.ends_with(' '));
        match hit {
            Some((_, (status, body))) => Ok(Response { status: *status, body: body.clone() }),
            None => Err(Error::Network(format!("no recorded answer for {:?} {}", req.method, path))),
        }
    }
}

// -- URL helpers ----------------------------------------------------------------------------

/// `a=1&b=x%20y` from pairs (RFC 3986 unreserved characters stay as they are).
pub fn encode_query<K: AsRef<str>, V: AsRef<str>>(pairs: &[(K, V)]) -> String {
    pairs.iter().map(|(k, v)| format!("{}={}", encode(k.as_ref()), encode(v.as_ref()))).collect::<Vec<_>>().join("&")
}

pub fn encode(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'.' | b'_' | b'~' => out.push(b as char),
            _ => out.push_str(&format!("%{b:02X}")),
        }
    }
    out
}

pub fn decode(s: &str) -> String {
    let bytes = s.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    let hex = |b: u8| (b as char).to_digit(16).map(|d| d as u8);
    while i < bytes.len() {
        match bytes[i] {
            b'%' if i + 2 < bytes.len() => match (hex(bytes[i + 1]), hex(bytes[i + 2])) {
                (Some(h), Some(l)) => {
                    out.push(h << 4 | l);
                    i += 3;
                    continue;
                }
                _ => out.push(b'%'),
            },
            b'+' => out.push(b' '),
            b => out.push(b),
        }
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// The server's address without trailing slashes; `http://` when no scheme is given.
/// Forgiving about what phone keyboards do: spaces, capitals, and a scheme typed as
/// `http:`, `http:/` or `http//` instead of `http://`.
pub fn normalize_base(url: &str) -> String {
    let url: String = url.chars().filter(|c| !c.is_whitespace()).collect();
    let url = url.trim_end_matches('/');
    for scheme in ["https", "http"] {
        let Some(head) = url.get(..scheme.len()).filter(|h| h.eq_ignore_ascii_case(scheme)) else { continue };
        let rest = &url[head.len()..];
        // "http:4533" is a host called "http" with a port, not a scheme.
        let port_only = rest.strip_prefix(':').is_some_and(|p| !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit()));
        if rest.starts_with([':', '/']) && !port_only {
            let host = rest.strip_prefix(':').unwrap_or(rest).trim_start_matches('/');
            return format!("{scheme}://{host}");
        }
    }
    format!("http://{url}")
}

fn host_of(url: &str) -> &str {
    let rest = url.split_once("://").map(|(_, r)| r).unwrap_or(url);
    rest.split(['/', '?']).next().unwrap_or(rest)
}

/// A failed connection in words a listener can act on, with the host it was
/// for. The players show this text as it is.
fn net_error(host: &str, e: &ureq::Error) -> Error {
    use std::io::ErrorKind;
    let why = match e {
        ureq::Error::Timeout(_) => "no answer in time".to_string(),
        ureq::Error::HostNotFound => "no such address, check the spelling".to_string(),
        ureq::Error::Io(io) => match io.kind() {
            ErrorKind::ConnectionRefused => {
                "nothing answers there, is the server running and the port right?".to_string()
            }
            ErrorKind::TimedOut => "no answer in time".to_string(),
            ErrorKind::ConnectionReset | ErrorKind::ConnectionAborted | ErrorKind::UnexpectedEof => {
                "the connection dropped".to_string()
            }
            _ => io.to_string(),
        },
        ureq::Error::Tls(_) | ureq::Error::Rustls(_) | ureq::Error::Pem(_) => {
            "the secure (https) connection failed".to_string()
        }
        ureq::Error::ConnectionFailed => "couldn't connect".to_string(),
        ureq::Error::Http(_) | ureq::Error::BadUri(_) => {
            "that address doesn't look right, write it like http://192.168.1.10:4533".to_string()
        }
        other => other.to_string(),
    };
    Error::Network(format!("{host}: {why}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn refused_connection_says_what_to_check() {
        // A port that was free a moment ago: nothing listens there.
        let port = std::net::TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        let err = UreqTransport::new(Duration::from_secs(5))
            .send(Request::get(format!("http://127.0.0.1:{port}/rest/ping")))
            .unwrap_err();
        let text = err.to_string();
        assert!(text.starts_with(&format!("can't reach 127.0.0.1:{port}: ")), "{text}");
        assert!(text.contains("is the server running"), "{text}");
        assert!(err.is_temporary());
    }

    #[test]
    fn query_roundtrip() {
        let q = encode_query(&[("name", "Road trip · 2026"), ("id", "a/b&c")]);
        let req = Request::get(format!("http://x/rest/p?{q}"));
        assert_eq!(req.query("name").as_deref(), Some("Road trip · 2026"));
        assert_eq!(req.query("id").as_deref(), Some("a/b&c"));
        assert_eq!(req.path(), "http://x/rest/p");
        assert_eq!(decode("100%"), "100%");
    }

    #[test]
    fn base_urls() {
        assert_eq!(normalize_base("nas:4533/"), "http://nas:4533");
        assert_eq!(normalize_base(" https://music.example.org// "), "https://music.example.org");
        // What a phone keyboard makes of it (seen on a real phone, 2026-12-20).
        assert_eq!(normalize_base("http:192.168.1.10:4533"), "http://192.168.1.10:4533");
        assert_eq!(normalize_base("http:/nas:4533"), "http://nas:4533");
        assert_eq!(normalize_base("http//nas:4533/"), "http://nas:4533");
        assert_eq!(normalize_base("Https://Music.example.org"), "https://Music.example.org");
        assert_eq!(normalize_base("http://192.168.1. 10:4533 "), "http://192.168.1.10:4533");
        assert_eq!(normalize_base("https:music.example.org/navidrome"), "https://music.example.org/navidrome");
        // Hosts that only start like a scheme stay hosts.
        assert_eq!(normalize_base("httpbin.local:8080"), "http://httpbin.local:8080");
        assert_eq!(normalize_base("http:4533"), "http://http:4533");
        assert_eq!(host_of("https://music.example.org:443/rest/ping?u=x"), "music.example.org:443");
    }
}
