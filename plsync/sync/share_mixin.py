"""The sync manager's side of the Soulseek share folder (vision 9 item 2).

See :mod:`plsync.sharing` for the folder itself. Refreshed at the end of every
sync and whenever a share switch changes; slskd is asked to rescan when
something changed. Mixed into :class:`plsync.sync.manager.SyncManager`.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from plsync.sharing import ShareResult, hidden_files, refresh_share
from plsync.sync.errors import ManualError
from plsync.sync.keep import STEERED_SQL

log = logging.getLogger(__name__)


class ShareMixin:
    share_rescan: Any = None  # set by main.py: asks slskd to rescan its shares
    _share_lock = threading.Lock()

    @property
    def share_dir(self: Any) -> Path:
        folder = Path(self.settings.sharing.folder)
        return folder if folder.is_absolute() else self.music_dir / folder

    def refresh_share(self: Any) -> dict[str, Any]:
        sh = self.settings.sharing
        if not sh.enabled:
            res = ShareResult(enabled=False, folder=str(self.share_dir))
            self.share_status = res.as_dict()
            return self.share_status
        with self._share_lock:
            hidden = hidden_files(self.db.share_rows(), sh.share_discover)
            try:
                res = refresh_share(self.music_dir, self.share_dir, hidden)
            except OSError as exc:
                log.warning("could not refresh the share folder: %s", exc)
                res = ShareResult(enabled=True, folder=str(self.share_dir), errors=[str(exc)])
        if (res.linked or res.unlinked) and callable(self.share_rescan):
            try:
                self.share_rescan()
            except Exception as exc:  # noqa: BLE001 - slskd rescans on its own schedule too
                log.info("slskd rescan request failed: %s", exc)
        self.share_status = res.as_dict()
        return self.share_status

    def set_playlist_share(self: Any, playlist_id: str, share: bool) -> dict[str, Any]:
        if not self.db.set_playlist_share(playlist_id, share):
            raise ManualError("There is no such playlist.")
        status = self.refresh_share() if self.settings.sharing.enabled else None
        name = (self.db.playlist(playlist_id) or {})["name"] or playlist_id
        return {"done": True, "share": share, "status": status,
                "message": (f"“{name}” is shared on Soulseek" if share else
                            f"“{name}” is hidden from Soulseek")
                + ("" if self.settings.sharing.enabled else
                   " (takes effect once the share folder is on, under Settings → Sharing)")}

    def sharing_view(self: Any) -> dict[str, Any]:
        """Per playlist: shared or hidden, and how many songs; plus the folder's state."""
        sh = self.settings.sharing
        rows = self.db.query(
            f"""SELECT p.id, p.name, p.kind, p.share, ({STEERED_SQL}) AS steered,
                       (SELECT COUNT(*) FROM playlist_tracks pt JOIN tracks t ON t.spotify_id = pt.spotify_id
                        WHERE pt.playlist_id = p.id AND t.file_path IS NOT NULL) AS songs
                FROM playlists p ORDER BY p.added_at""")
        lists = [{"id": r["id"], "name": r["name"] or r["id"], "kind": r["kind"], "share": bool(r["share"]),
                  "discover": bool(r["steered"]), "songs": r["songs"],
                  "effective": bool(r["share"]) and (sh.share_discover or not r["steered"])} for r in rows]
        return {"enabled": sh.enabled, "share_discover": sh.share_discover, "folder": str(self.share_dir),
                "status": getattr(self, "share_status", None), "playlists": lists}
