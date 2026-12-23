"""Shared data types."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Track:
    spotify_id: str
    artists: tuple[str, ...]
    title: str
    album: str | None
    duration_ms: int
    position: int
    track_number: int | None = None
    disc_number: int | None = None
    cover_url: str | None = None    # album cover (i.scdn.co), from the track page
    preview_url: str | None = None  # Spotify's 30 s preview clip, from the embed
    # From MusicBrainz (when it knows the recording):
    year: int | None = None
    album_artist: str | None = None
    mb_recording_id: str | None = None
    mb_release_id: str | None = None
    mb_release_group_id: str | None = None
    mb_artist_ids: tuple[str, ...] = ()

    @property
    def is_discovery(self) -> bool:
        """Discovery tracks don't come from Spotify (id "dz:<deezer id>" or "mb:<mbid>")."""
        return self.spotify_id.startswith(("mb:", "dz:"))

    @property
    def is_local(self) -> bool:
        """A song you added that isn't on Spotify (id "up:<uuid>")."""
        return self.spotify_id.startswith("up:")

    @property
    def has_spotify_page(self) -> bool:
        return not self.spotify_id.startswith(("mb:", "dz:", "up:", "in:"))

    @property
    def primary_artist(self) -> str:
        return self.artists[0]

    @property
    def artist_display(self) -> str:
        return ", ".join(self.artists)

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["artists"] = list(self.artists)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "Track":
        return cls(
            spotify_id=str(data["spotify_id"]),
            artists=tuple(str(a) for a in data["artists"]),  # type: ignore[union-attr]
            title=str(data["title"]),
            album=None if data.get("album") is None else str(data["album"]),
            duration_ms=int(data["duration_ms"]),  # type: ignore[arg-type]
            position=int(data["position"]),  # type: ignore[arg-type]
            track_number=(
                None if data.get("track_number") is None else int(data["track_number"])  # type: ignore[arg-type]
            ),
            disc_number=(
                None if data.get("disc_number") is None else int(data["disc_number"])  # type: ignore[arg-type]
            ),
            cover_url=None if not data.get("cover_url") else str(data["cover_url"]),
            preview_url=None if not data.get("preview_url") else str(data["preview_url"]),
        )


@dataclass
class ScrapeResult:
    playlist_id: str
    name: str
    tracks: list[Track]
    source: str  # "embed" or "page"
    expected_total: int | None
    complete: bool
    warnings: list[str] = field(default_factory=list)
    image_url: str | None = None  # playlist cover

    def to_json(self) -> str:
        return json.dumps(
            {
                "playlist_id": self.playlist_id,
                "name": self.name,
                "source": self.source,
                "expected_total": self.expected_total,
                "complete": self.complete,
                "warnings": self.warnings,
                "image_url": self.image_url,
                "tracks": [t.to_dict() for t in self.tracks],
            },
            ensure_ascii=False,
            indent=2,
        )
