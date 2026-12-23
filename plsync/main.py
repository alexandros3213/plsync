"""Worker entrypoint: wire components, start the scheduler and the web app."""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import uvicorn
from apscheduler.schedulers.background import BackgroundScheduler

from plsync.common.logging_setup import configure_logging
from plsync.config import Settings, load_settings
from plsync import backup as backups
from plsync.credentials import CredentialChecker
from plsync.notify import Notifier
from plsync.discovery.engine import Clients, Discovery
from plsync.discovery.sources import Deezer, LastFm, ListenBrainz, NavidromeSignals
from plsync.ingest.spotify import SpotifyScraper
from plsync.library.navidrome_files import NavidromeFiles
from plsync.library.navidrome_source import NavidromeLibrary
from plsync.metadata.musicbrainz import MusicBrainz
from plsync.resolve.pacing import SearchLimiter
from plsync.resolve.slskd_client import Resolver, SlskdApi
from plsync.resolve.slskd_config import SlskdConfigClient
from plsync.settings_store import SettingsStore
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncBusy, SyncManager
from plsync.sync.navidrome import trigger_scan
from plsync.tagging.artwork import CoverCache
from plsync.vault import Vault, VaultError, load_key
from plsync.web.app import create_app

log = logging.getLogger("plsync")


# v4.1: slskd is your own, in its own container. plsync uses it through its
# API key only; the Soulseek login is set in slskd itself, never sent by plsync.
NOT_SET_UP = ("slskd is not set up: enter its address and API key under Settings > Credentials > slskd "
              "(or SLSKD_URL and SLSKD_API_KEY in .env)")


def _slskd_ready(base: Settings) -> tuple[bool, str]:
    """Before downloads: is slskd reachable and logged in to Soulseek?
    (False, reason) when not; the downloads then wait for the next sync."""
    if not base.slskd.api_key:
        return False, NOT_SET_UP
    client = SlskdConfigClient(base.slskd)
    try:
        try:
            state = client.server_state()
        except Exception as exc:  # noqa: BLE001
            return False, f"slskd is not reachable at {base.slskd.base_url} ({exc})"
        if state.get("isLoggedIn"):
            return True, ""
        if base.slskd.web_user and base.slskd.web_password:
            # With slskd's web login plsync can get it back: wait for a state
            # change to finish, and if slskd is stuck (e.g. "Disconnecting" for
            # hours), disconnect and reconnect it.
            try:
                result = client.recover()
                if result.ok:
                    return True, ""
                state = {"state": result.state}
            except Exception as exc:  # noqa: BLE001
                log.warning("could not get slskd back to Soulseek: %s", exc)
            return False, ("slskd is not logged in to Soulseek and did not come back after a reconnect "
                           f"(state: {state.get('state') or 'unknown'}). Restart slskd "
                           "(docker compose restart slskd, in its folder) and check its Soulseek login")
        return False, ("slskd is not logged in to Soulseek: check the Soulseek login in slskd's own "
                       f"settings (state: {state.get('state') or 'disconnected'}). With slskd's web login "
                       "under Settings > Credentials > slskd, plsync reconnects it by itself")
    finally:
        client.close()


def main() -> None:
    base = load_settings()
    log_file = base.sync.db_path.parent / "logs" / "worker.log"
    configure_logging(base.log_level, log_file=log_file)
    os.umask(0o022)  # files readable by Navidrome even if it runs as another uid

    db = StateDB(base.sync.db_path)
    reset = db.reset_in_flight()
    if reset:
        log.info("reset %d in-flight track(s) from a previous run", reset)

    key, key_source = load_key(base.master_key_file, base.sync.db_path.parent / "master.key")
    vault = Vault(db, key, key_source)
    vault.import_from_env(dict(os.environ))
    store = SettingsStore(db, base, vault)
    settings = store.effective()

    scraper = SpotifyScraper(settings.spotify)
    api = SlskdApi(settings.slskd)
    search_limiter = SearchLimiter()  # one for every search of this process (be kind to Soulseek)

    def current_slskd():  # noqa: ANN202 - your own slskd (Credentials) or the bundled one
        return api.config

    def apply_slskd() -> None:
        """Use the slskd whose address and API key are stored under
        Credentials (with its web login, if given); otherwise the one from
        .env (SLSKD_URL, SLSKD_API_KEY, SLSKD_WEB_USER, SLSKD_WEB_PASSWORD)."""
        try:
            url, key = vault.get("slskd.username"), vault.get("slskd.password")
            web_user, web_pw = vault.get("slskd_web.username"), vault.get("slskd_web.password")
        except VaultError:
            url = key = web_user = web_pw = None
        if not (web_user and web_pw):
            web_user, web_pw = base.slskd.web_user, base.slskd.web_password
        if url and key:
            if api.reconfigure(url, key, web_user, web_pw):
                log.info("using the slskd at %s (from Settings > Credentials)", url)
        elif api.reconfigure(base.slskd.base_url, base.slskd.api_key, web_user, web_pw):
            log.info("using the slskd from .env (%s)", base.slskd.base_url)
    apply_slskd()
    manager: SyncManager

    def stored_login(service: str) -> tuple[str | None, str | None]:
        if service == "navidrome":  # the effective config also covers .env logins
            nd = store.effective().navidrome
            return nd.username or None, nd.password or None
        if service == "slskd":  # stored under Credentials, else the one from .env
            cfg = current_slskd()
            return cfg.base_url or None, cfg.api_key or None
        try:
            return vault.get(f"{service}.username"), vault.get(f"{service}.password")
        except VaultError:
            return None, None

    def slskd_state() -> dict:
        client = SlskdConfigClient(current_slskd())
        try:
            return client.server_state()
        finally:
            client.close()

    notifier = Notifier(vault, db, enabled=lambda event: bool(getattr(store.effective().notify, event, True)))
    names = {"soulseek": "Soulseek", "navidrome": "Navidrome", "listenbrainz": "ListenBrainz", "lastfm": "Last.fm"}
    checker = CredentialChecker(
        db, store.effective, stored_login, slskd_state=slskd_state,
        staging_dir=lambda: store.effective().slskd.staging_dir,
        slskd_web=lambda: (current_slskd().web_user, current_slskd().web_password),
        on_broken=lambda svc, msg: notifier.event("login_failed", f"plsync: the {names.get(svc, svc)} login stopped working",
                                                  f"{msg}. Check it under Settings \u2192 Credentials."))

    def starred_songs() -> set[str]:
        """For Discover Weekly "replace": songs starred in Navidrome keep their files."""
        nd_cfg = store.effective().navidrome
        if not nd_cfg.enabled:
            raise RuntimeError("the Navidrome login is not set")
        nd = NavidromeSignals(nd_cfg)
        try:
            return nd.starred_song_keys()
        finally:
            nd.close()

    def navidrome_call(what: str):  # noqa: ANN202 - Phase 8 reads for the sync
        def call():  # noqa: ANN202
            nd_cfg = store.effective().navidrome
            if not nd_cfg.enabled:
                raise RuntimeError("the Navidrome login is not set")
            nd = NavidromeSignals(nd_cfg)
            try:
                return getattr(nd, what)()
            finally:
                nd.close()
        return call

    def slskd_ready() -> tuple[bool, str]:
        ok, reason = _slskd_ready(replace(base, slskd=current_slskd()))
        checker.record("soulseek", ok, "slskd was logged in for the last sync" if ok else reason)
        return ok, reason

    def scan() -> bool:
        cfg = manager.settings.navidrome
        ok = trigger_scan(cfg)
        if cfg.enabled:
            checker.record("navidrome", ok, "the last library scan request was accepted" if ok
                           else "the last library scan request failed (see the worker log)")
        return ok

    manager = SyncManager(
        settings, db, scraper, Resolver(api, settings.slskd, settings.match, limiter=search_limiter),
        trigger_scan=scan,
        settings_provider=store.effective,
        resolver_factory=lambda s: Resolver(api, s.slskd, s.match, limiter=search_limiter),
        owned_source_factory=lambda s: NavidromeLibrary(s.navidrome, s.sync.music_dir),
        slskd_ready=slskd_ready,
        cover_cache=CoverCache(base.sync.db_path.parent / "covers"),
        metadata_factory=lambda s: MusicBrainz(s.sources.musicbrainz_url, s.sources.user_agent),
        starred=starred_songs,
        notify=lambda event, title, message: notifier.event(event, title, message),
        acoustid_key=lambda: stored_login("acoustid")[1],
        deezer_factory=Deezer,
    )

    def accounts() -> dict[str, tuple[str, str]]:
        out = {}
        for svc in ("listenbrainz", "lastfm"):
            try:
                user, secret = vault.get(f"{svc}.username"), vault.get(f"{svc}.password")
            except VaultError:
                continue
            if user and secret:
                out[svc] = (user, secret)
        return out

    def discovery_clients(s: Settings) -> Clients:
        acc = accounts()
        lb_token = acc.get("listenbrainz", ("", ""))[1]
        return Clients(
            deezer=Deezer(),
            listenbrainz=ListenBrainz(s.sources.listenbrainz_url, s.sources.listenbrainz_labs_url,
                                      token=lb_token),
            lastfm=LastFm(acc["lastfm"][1]) if "lastfm" in acc else None,
            musicbrainz=MusicBrainz(s.sources.musicbrainz_url, s.sources.user_agent),
        )

    def sync_playlist_now(playlist_id: str) -> None:
        def run() -> None:
            try:  # waits for a running sync, then syncs just this playlist
                manager.sync(playlist_id=playlist_id, blocking=True, trigger="manual")
            except Exception:
                log.exception("sync of %s crashed", playlist_id)
        threading.Thread(target=run, name=f"sync-{playlist_id}", daemon=True).start()

    discovery = Discovery(
        db, store.effective, clients=discovery_clients,
        navidrome=lambda s: NavidromeSignals(s.navidrome), accounts=accounts,
        on_new_playlist=sync_playlist_now, on_credential=checker.record,
    )
    for url in settings.sync.initial_playlists:
        try:
            manager.add_playlist(url)
        except ValueError as exc:
            log.error("ignoring SPOTIFY_PLAYLISTS entry: %s", exc)

    def scheduled() -> None:
        try:
            if not manager.busy:
                made = discovery.maybe_run()  # a Discovery batch, when one is due
                if made:
                    log.info("created Discovery batch %s", made)
        except Exception:
            log.exception("Discovery batch failed")
        try:
            manager.sync(blocking=False, trigger="scheduled")
        except SyncBusy:
            log.info("scheduled sync skipped: a sync is already running")
        except Exception:
            log.exception("scheduled sync crashed")

    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        scheduled, "interval", id="sync",
        hours=settings.sync.interval_hours,
        next_run_time=datetime.now(UTC) + timedelta(seconds=60),  # first run shortly after boot
        max_instances=1, coalesce=True, misfire_grace_time=3600,
    )
    def nightly_backup() -> None:
        keep = store.effective().sync.backup_keep
        if keep <= 0:
            return
        try:
            made = backups.make_backup(db, backups.backup_dir(base.sync.db_path), keep)
            log.info("database backup %s", made.name)
        except Exception as exc:
            log.exception("nightly backup failed")
            notifier.event("backup_failed", "plsync: the nightly backup failed", str(exc)[:300])

    def weekly_review() -> None:
        att = db.attention(store.effective().sync.max_attempts)
        n = {k: len(v) for k, v in att.items()}
        decide, missing, lower = n.get("held", 0), n.get("failed", 0), n.get("fallback", 0)
        if decide + missing + lower:
            parts = [f"{decide} to listen to and decide" if decide else "",
                     f"{missing} not found" if missing else "", f"{lower} at lower quality" if lower else ""]
            notifier.event("weekly_review", "plsync: songs wait for you under Review",
                           ", ".join(x for x in parts if x) + ".", dedupe=False)

    scheduler.add_job(nightly_backup, "cron", hour=3, minute=30, id="backup", coalesce=True,
                      misfire_grace_time=6 * 3600)
    scheduler.add_job(weekly_review, "cron", day_of_week="sun", hour=18, minute=0, id="review-summary",
                      coalesce=True, misfire_grace_time=6 * 3600)

    def release_radar() -> None:  # new releases come out on Fridays
        if store.effective().recommendations.release_radar:
            discovery.release_radar()
    scheduler.add_job(release_radar, "cron", day_of_week="fri", hour=9, minute=0, id="release-radar",
                      coalesce=True, misfire_grace_time=24 * 3600)

    def record_uploads() -> None:  # vision 9: slskd forgets finished uploads; plsync keeps count
        from plsync.stats import poll_uploads
        if current_slskd().api_key:
            poll_uploads(api.uploads, db)
    scheduler.add_job(record_uploads, "interval", minutes=10, id="uploads", coalesce=True, max_instances=1)
    scheduler.start()
    interval = {"hours": settings.sync.interval_hours}

    def on_settings_changed() -> None:
        apply_slskd()
        hours = store.effective().sync.interval_hours
        if hours != interval["hours"]:
            interval["hours"] = hours
            scheduler.reschedule_job("sync", trigger="interval", hours=hours)
            log.info("sync interval changed to %g h", hours)

    if not current_slskd().api_key:
        log.warning(NOT_SET_UP)

    manager.ratings = navidrome_call("rated_songs")
    manager.navidrome_playlists = navidrome_call("playlists")

    def navidrome_client():  # noqa: ANN202 - vision 9: your playlists (kept songs, wrong songs)
        nd_cfg = store.effective().navidrome
        if not nd_cfg.enabled:
            raise RuntimeError("the Navidrome login is not set")
        return NavidromeSignals(nd_cfg)
    manager.navidrome_factory = navidrome_client
    manager.navidrome_files = NavidromeFiles(lambda: store.effective().navidrome)
    manager.share_rescan = api.rescan_shares

    # Plugins: folders in data/worker/plugins/ (PLSYNC_PLUGINS=off lists them but loads none).
    from plsync.plugins import PluginHost

    plugins = PluginHost(db, base.sync.db_path.parent / "plugins", base.sync.db_path.parent / "plugin-data",
                         music_dir=lambda: store.effective().sync.music_dir,
                         safe_mode=os.environ.get("PLSYNC_PLUGINS", "on").strip().lower() == "off")
    plugins.start(scheduler)

    def plugin_event(event: str, data: dict) -> None:
        if not plugins.loaded:
            return
        if event == "track_installed":
            song = plugins.song(data["song_id"])
            if song is None:
                return
            data = {"song": song}
        plugins.emit(event, data)
    manager.on_event = plugin_event

    manager.slskd_current = current_slskd  # the slskd in use, for the Credentials form
    app = create_app(manager, base.web.auth_token, scheduler, store=store, vault=vault,
                     slskd_push=None, on_settings_changed=on_settings_changed,
                     discovery=discovery, sync_playlist=sync_playlist_now,
                     checker=checker, log_file=log_file, notifier=notifier,
                     slskd_shares=api.share_counts, slskd_messages=api.unread_messages, plugins=plugins,
                     song_plays=navidrome_call("song_plays"), slskd_uploads=api.uploads)
    try:
        # timeout_graceful_shutdown: open live-update streams must not hold up the
        # clean stop below (docker stop gives the container 120 s in all).
        uvicorn.run(app, host=base.web.host, port=base.web.port, log_level="warning",
                    timeout_graceful_shutdown=5)
    finally:
        # docker stop / SIGTERM: finish the current song, write the playlist files, then exit
        scheduler.pause()
        if manager.busy:
            log.info("shutting down: letting the running sync finish its current song")
            log.info("sync stopped cleanly" if manager.drain(timeout=90) else "sync did not stop in time")
        scheduler.shutdown(wait=False)
        plugins.stop()
        scraper.close()
        api.close()
        db.close()


if __name__ == "__main__":
    main()
