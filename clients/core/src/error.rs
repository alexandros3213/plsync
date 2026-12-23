use std::fmt;

/// Everything that can go wrong talking to Navidrome or plsync. The `Display`
/// text is meant for the user.
#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
pub enum Error {
    /// No connection (server down, wrong address, offline).
    #[error("can't reach {0}")]
    Network(String),
    /// Wrong user name, password or app token.
    #[error("not signed in: {0}")]
    Unauthorized(String),
    /// The server said no, with a sentence for the user (plsync's `detail`,
    /// Subsonic's error message).
    #[error("{message}")]
    Server { status: u16, message: String },
    /// An answer we couldn't read.
    #[error("unexpected answer: {0}")]
    Decode(String),
    /// The local cache file.
    #[error("cache: {0}")]
    Cache(String),
    /// Not set up (e.g. no plsync address).
    #[error("{0}")]
    NotConfigured(&'static str),
}

pub type Result<T> = std::result::Result<T, Error>;

impl Error {
    pub(crate) fn decode(what: &str, err: impl fmt::Display) -> Self {
        Error::Decode(format!("{what}: {err}"))
    }

    /// True when retrying later may help (network trouble, 5xx).
    pub fn is_temporary(&self) -> bool {
        matches!(self, Error::Network(_)) || matches!(self, Error::Server { status, .. } if *status >= 500)
    }
}

impl From<rusqlite::Error> for Error {
    fn from(e: rusqlite::Error) -> Self {
        Error::Cache(e.to_string())
    }
}
