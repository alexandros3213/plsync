//! Where a request goes: to the network, or to the demo library in memory.

use std::sync::Arc;
use std::time::Duration;

use plsync_core::demo::DemoServer;
use plsync_core::http::{Request, Response, Streaming, Transport, UreqTransport};

/// The built-in demo library's address (served from memory, no network).
pub const DEMO_SERVER: &str = "http://demo";
pub(crate) const DEMO_TOKEN: &str = "pls_demo";

/// Demo addresses are answered from memory, everything else over HTTPS/HTTP.
struct Router {
    demo: DemoServer,
    net: UreqTransport,
}

pub(crate) fn is_demo(url: &str) -> bool {
    url == DEMO_SERVER || url.starts_with("http://demo/")
}

impl Transport for Router {
    fn send(&self, req: Request) -> plsync_core::Result<Response> {
        if is_demo(&req.url) {
            self.demo.send(req)
        } else {
            self.net.send(req)
        }
    }

    fn open(&self, req: Request) -> plsync_core::Result<Streaming> {
        if is_demo(&req.url) {
            self.demo.open(req)
        } else {
            self.net.open(req)
        }
    }
}

pub(crate) fn transport() -> Arc<dyn Transport> {
    Arc::new(Router { demo: DemoServer::new(), net: UreqTransport::new(Duration::from_secs(20)) })
}
