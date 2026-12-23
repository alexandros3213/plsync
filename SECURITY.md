# Security

## The model

- plsync is **single-user**: one access token (`WEB_AUTH_TOKEN`) opens everything.
  Use a long random token and keep plsync on your home network or a VPN such as
  Tailscale. Don't expose port 8080 to the internet.
- Sign-in: the token as a Bearer header, Basic auth (any user name), or the login page,
  which sets an HttpOnly, SameSite=Strict cookie for 90 days (Secure over HTTPS).
  Wrong tokens are slowed down and limited per address. "Sign out on every device"
  revokes all cookies.
- Logins for other services (Soulseek, Navidrome, ListenBrainz, Last.fm, AcoustID, your
  own slskd, notifications) are stored encrypted (Fernet) with `secrets/master.key`
  and are never sent back to the browser.
- Without a login only these answer: `/health`, the login page, the phone-app files
  (manifest, icons, service worker, offline page) and the styles and fonts.
- **Plugins are trusted code.** They run inside the worker with no sandbox; their
  permissions are enforced by the plugin API helpers only. Install only plugins you trust.
- Uploaded files are checked as audio before use; paths are kept inside the music and
  staging folders.

## Supported versions

Only the latest release gets security fixes. Update before reporting.

## Reporting a problem

Please report security problems privately, using the repository's
"Report a vulnerability" button (GitHub Security Advisories), not in a public issue.
Include what you found, how to reproduce it and the version (`/api/version`).
This is a hobby project maintained in spare time: there is no bug bounty, and plsync
comes without warranty (see [DISCLAIMER.md](DISCLAIMER.md)).
