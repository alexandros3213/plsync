//! What goes wrong, with the sentence to show.

/// Kotlin sees `CoreException.Offline` etc., each with the sentence to show.
#[derive(Debug, thiserror::Error, uniffi::Error)]
#[uniffi(flat_error)]
pub enum CoreError {
    /// No connection: server down, wrong address, offline.
    #[error("{0}")]
    Offline(String),
    /// Wrong user name, password or app token.
    #[error("{0}")]
    SignedOut(String),
    /// The server said no, with a reason.
    #[error("{0}")]
    Server(String),
    #[error("{0}")]
    Other(String),
}

impl From<plsync_core::Error> for CoreError {
    fn from(e: plsync_core::Error) -> Self {
        use plsync_core::Error as E;
        let text = e.to_string();
        match e {
            E::Network(_) => CoreError::Offline(text),
            E::Unauthorized(_) => CoreError::SignedOut(text),
            E::Server { .. } | E::NotConfigured(_) => CoreError::Server(text),
            _ => CoreError::Other(text),
        }
    }
}

pub(crate) type R<T> = Result<T, CoreError>;

impl CoreError {
    pub(crate) fn prefixed(self, p: &str) -> Self {
        match self {
            CoreError::Offline(m) => CoreError::Offline(format!("{p}{m}")),
            CoreError::SignedOut(m) => CoreError::SignedOut(format!("{p}{m}")),
            CoreError::Server(m) => CoreError::Server(format!("{p}{m}")),
            CoreError::Other(m) => CoreError::Other(format!("{p}{m}")),
        }
    }
}
