"""What you share on Soulseek (vision 9 item 2).

plsync keeps a **share folder** of hard links: a mirror of the music folder
minus the songs you hide. slskd shares that folder instead of the music
folder, so your real files never move and Navidrome never notices.

* ``<music>/.plsync-share`` by default. It has to be on the same mount as the
  music folder (Linux refuses hard links across mounts, even on one disk);
  Navidrome and plsync skip dot-folders, and a ``.ndignore`` makes sure.
* Hard links take no extra space. A file plsync replaces (an upgrade) gets a
  fresh link on the next refresh, so the old copy's space is freed then.
* What is hidden: every song in a playlist whose "Share on Soulseek" switch
  is off (hidden wins over a playlist that shares it: privacy first), and,
  when "Share Discover playlists" is off, songs that are *only* in Discover,
  sister-mix or weekly playlists (a kept song, or one in your own playlists,
  is shared through those).
* Everything else in the music folder is shared, also files plsync knows
  nothing about, just as when slskd shared the whole folder.

slskd's ``SHARED_PATH`` must point at the share folder (see docs/slskd).
"""

from __future__ import annotations

import errno
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

SHARE_DIRNAME = ".plsync-share"
SHARE_EXTS = {".flac", ".mp3", ".m4a", ".mp4", ".ogg", ".oga", ".opus", ".wav", ".aiff", ".aif", ".wma",
              ".alac", ".ape", ".wv", ".aac"}
STEERED_KINDS = ("discovery", "sister", "weekly")
NDIGNORE = "# plsync's Soulseek share folder (hard links): not part of your library\n*\n"
# plsync only manages (and deletes links in) a folder it made: one with this
# file, or one that was empty. A folder with other files in it is refused.
OWNER_MARK = ".plsync-share-folder"
OWNER_TEXT = "This folder is managed by plsync: hard links of your music that slskd shares.\n"


@dataclass
class ShareResult:
    enabled: bool
    shared: int = 0
    hidden: int = 0
    linked: int = 0
    unlinked: int = 0
    errors: list[str] = field(default_factory=list)
    folder: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "shared": self.shared, "hidden": self.hidden, "linked": self.linked,
                "unlinked": self.unlinked, "errors": self.errors[:20], "folder": self.folder}


def hidden_files(rows: list[Any], share_discover: bool) -> set[str]:
    """Pure: the music paths to keep off Soulseek. ``rows``: one per song and
    playlist (db.share_rows())."""
    by_song: dict[str, dict[str, Any]] = {}
    for r in rows:
        s = by_song.setdefault(r["file_path"], {"off": False, "normal": False})
        if not r["share"]:
            s["off"] = True
        steered = r["kind"] in STEERED_KINDS or bool(r["rotation"])
        if not steered:
            s["normal"] = True
    return {path for path, s in by_song.items() if s["off"] or (not share_discover and not s["normal"])}


def walk_audio(root: Path, skip: Path | None = None) -> dict[str, os.stat_result]:
    """Audio files under ``root`` (posix paths relative to it); dot-names and
    ``skip`` are left out."""
    out: dict[str, os.stat_result] = {}
    stack = [root]
    skip_resolved = skip.resolve() if skip is not None and skip.exists() else None
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if e.name.startswith("."):
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            p = Path(e.path)
                            if skip_resolved is None or p.resolve() != skip_resolved:
                                stack.append(p)
                        elif e.is_file(follow_symlinks=False) and Path(e.name).suffix.lower() in SHARE_EXTS:
                            # os.stat, not e.stat(): on Windows DirEntry.stat() has no inode
                            out[Path(e.path).relative_to(root).as_posix()] = os.stat(e.path, follow_symlinks=False)
                    except OSError:
                        continue
        except OSError as exc:
            log.debug("cannot list %s: %s", d, exc)
    return out


def refresh_share(music_dir: Path, share_dir: Path, hidden: set[str]) -> ShareResult:
    """Make ``share_dir`` a hard-link mirror of ``music_dir`` minus ``hidden``."""
    res = ShareResult(enabled=True, folder=str(share_dir))
    try:
        if share_dir.resolve() == music_dir.resolve() or music_dir.resolve().is_relative_to(share_dir.resolve()):
            res.errors.append("the share folder can't be the music folder or contain it")
            return res
    except OSError as exc:
        res.errors.append(f"bad share folder: {exc}")
        return res
    problem = claim_share_dir(share_dir)
    if problem:
        res.errors.append(problem)
        return res

    source = walk_audio(music_dir, skip=share_dir)
    want = {rel: st for rel, st in source.items() if rel not in hidden}
    res.shared, res.hidden = len(want), len(source) - len(want)
    have = walk_audio(share_dir)

    for rel, st in have.items():
        src = want.get(rel)
        if src is not None and (st.st_ino, st.st_dev) == (src.st_ino, src.st_dev):
            continue  # already the right link
        try:
            (share_dir / rel).unlink()
            res.unlinked += 1
        except OSError as exc:
            res.errors.append(f"could not remove {rel}: {exc}")
    for rel, src in want.items():
        dst = share_dir / rel
        if rel in have and dst.exists():
            try:
                st = dst.stat()
                if (st.st_ino, st.st_dev) == (src.st_ino, src.st_dev):
                    continue
            except OSError:
                pass
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.link(music_dir / rel, dst)
            res.linked += 1
        except FileExistsError:
            continue
        except OSError as exc:
            if exc.errno in (errno.EXDEV, errno.EPERM, errno.ENOTSUP if hasattr(errno, "ENOTSUP") else -1):
                res.errors.append("hard links don't work here: the share folder must be inside the music "
                                  f"folder's mount ({exc.strerror})")
                break
            res.errors.append(f"could not link {rel}: {exc}")
    _prune_empty(share_dir)
    log.info("share folder: %d shared, %d hidden, %d linked, %d removed%s", res.shared, res.hidden,
             res.linked, res.unlinked, f", {len(res.errors)} problem(s)" if res.errors else "")
    return res


def claim_share_dir(share_dir: Path) -> str | None:
    """Make sure plsync owns ``share_dir`` (creating it if needed). Returns a
    problem when the folder already holds files plsync didn't put there."""
    mark = share_dir / OWNER_MARK
    try:
        if not mark.exists():
            share_dir.mkdir(parents=True, exist_ok=True)
            legacy = share_dir / ".ndignore"
            ours = legacy.exists() and legacy.read_text(encoding="utf-8", errors="replace") == NDIGNORE
            others = [e.name for e in os.scandir(share_dir) if e.name != ".ndignore" or not ours]
            if others:
                return (f"the share folder {share_dir} already has other files in it ({', '.join(sorted(others)[:3])}"
                        f"{'…' if len(others) > 3 else ''}); plsync only manages a new or empty folder")
            mark.write_text(OWNER_TEXT, encoding="utf-8")
        ndignore = share_dir / ".ndignore"
        if not ndignore.exists():
            ndignore.write_text(NDIGNORE, encoding="utf-8")
    except OSError as exc:
        return f"bad share folder: {exc}"
    return None


def _prune_empty(root: Path) -> None:
    # bottom-up; os.walk lists a folder before its children are removed, so look again
    for d, _dirs, _files in os.walk(root, topdown=False):
        if Path(d) == root:
            continue
        try:
            if not any(os.scandir(d)):
                os.rmdir(d)
        except OSError:
            pass
