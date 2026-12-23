"""``plugin.json``: what a plugin is, what it may touch, and its settings."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

API_VERSION = 1            # the host API version this plsync provides
API_VERSIONS = (1,)        # plugin.json "api_version" values it can load
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
HOST_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
MUSIC_ACCESS = ("none", "read", "write")
SETTING_TYPES = ("bool", "int", "float", "text", "choice")


class ManifestError(ValueError):
    """plugin.json is missing or wrong; ``problems`` lists every issue."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class SettingSpec:
    key: str
    type: str
    label: str
    default: Any
    help: str = ""
    min: float | None = None
    max: float | None = None
    choices: tuple[str, ...] = ()
    labels: tuple[str, ...] = ()

    def coerce(self, value: Any) -> Any:
        """The value in this setting's type; ValueError when it doesn't fit."""
        if self.type == "bool":
            if isinstance(value, bool):
                return value
            if isinstance(value, str) and value.lower() in ("true", "false", "1", "0", "on", "off"):
                return value.lower() in ("true", "1", "on")
            raise ValueError(f"{self.label}: expected on or off")
        if self.type in ("int", "float"):
            try:
                num = int(value) if self.type == "int" else float(value)
            except (TypeError, ValueError):
                raise ValueError(f"{self.label}: expected a number") from None
            if self.type == "int" and isinstance(value, float) and not value.is_integer():
                raise ValueError(f"{self.label}: expected a whole number")
            if self.min is not None and num < self.min:
                raise ValueError(f"{self.label}: at least {self.min:g}")
            if self.max is not None and num > self.max:
                raise ValueError(f"{self.label}: at most {self.max:g}")
            return num
        if self.type == "choice":
            if str(value) not in self.choices:
                raise ValueError(f"{self.label}: one of {', '.join(self.choices)}")
            return str(value)
        text = "" if value is None else str(value)
        if len(text) > 2000:
            raise ValueError(f"{self.label}: at most 2000 characters")
        return text

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"key": self.key, "type": self.type, "label": self.label,
                               "default": self.default, "help": self.help}
        if self.min is not None:
            out["min"] = self.min
        if self.max is not None:
            out["max"] = self.max
        if self.choices:
            out["choices"] = list(self.choices)
            out["labels"] = list(self.labels or self.choices)
        return out


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    version: str
    api_version: int
    folder: Path
    author: str = ""
    description: str = ""
    homepage: str = ""
    network: tuple[str, ...] = ()
    music: str = "none"
    settings: tuple[SettingSpec, ...] = field(default=())

    def setting(self, key: str) -> SettingSpec | None:
        return next((s for s in self.settings if s.key == key), None)

    def defaults(self) -> dict[str, Any]:
        return {s.key: s.default for s in self.settings}

    def allows_host(self, host: str) -> bool:
        host = host.lower().rstrip(".")
        return any(host == h or host.endswith("." + h) for h in self.network)

    def permissions(self) -> dict[str, Any]:
        return {"network": list(self.network), "music": self.music}


def _text(raw: dict[str, Any], key: str, problems: list[str], *, required: bool = False, limit: int = 200) -> str:
    value = raw.get(key, "")
    if not isinstance(value, str):
        problems.append(f'"{key}" must be text')
        return ""
    value = value.strip()
    if required and not value:
        problems.append(f'"{key}" is missing')
    if len(value) > limit:
        problems.append(f'"{key}" is longer than {limit} characters')
    return value[:limit]


def _setting(raw: Any, index: int, problems: list[str]) -> SettingSpec | None:
    where = f"settings[{index}]"
    if not isinstance(raw, dict):
        problems.append(f"{where} must be an object")
        return None
    key, kind = raw.get("key"), raw.get("type")
    if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", key):
        problems.append(f"{where}: \"key\" must be lower-case letters, digits or _")
        return None
    if kind not in SETTING_TYPES:
        problems.append(f"{where} ({key}): \"type\" must be one of {', '.join(SETTING_TYPES)}")
        return None
    choices = tuple(str(c) for c in raw.get("choices") or ())
    labels = tuple(str(c) for c in raw.get("labels") or ())
    if kind == "choice" and not choices:
        problems.append(f"{where} ({key}): a choice needs \"choices\"")
        return None
    if labels and len(labels) != len(choices):
        problems.append(f"{where} ({key}): \"labels\" must match \"choices\"")
        return None
    nums = {}
    for bound in ("min", "max"):
        v = raw.get(bound)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
            problems.append(f"{where} ({key}): \"{bound}\" must be a number")
            return None
        nums[bound] = v
    spec = SettingSpec(key=key, type=kind, label=str(raw.get("label") or key)[:120], default=None,
                       help=str(raw.get("help") or "")[:600], min=nums["min"], max=nums["max"],
                       choices=choices, labels=labels)
    default = raw.get("default", {"bool": False, "int": 0, "float": 0.0, "text": "",
                                  "choice": choices[0] if choices else ""}[kind])
    try:
        default = spec.coerce(default)
    except ValueError as exc:
        problems.append(f"{where} ({key}): the default doesn't fit ({exc})")
        return None
    return SettingSpec(**{**spec.__dict__, "default": default})


def load_manifest(folder: Path) -> Manifest:
    """Read and check ``folder/plugin.json``. Raises ManifestError listing
    every problem, so the Plugins page can show them all at once."""
    path = folder / "plugin.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ManifestError(["plugin.json is missing"]) from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManifestError([f"plugin.json can't be read: {exc}"]) from None
    if not isinstance(raw, dict):
        raise ManifestError(["plugin.json must be a JSON object"])
    problems: list[str] = []
    pid = raw.get("id")
    if not isinstance(pid, str) or not ID_RE.match(pid):
        problems.append('"id" must be 1-40 lower-case letters, digits, - or _')
    elif pid != folder.name:
        problems.append(f'"id" ({pid}) must be the folder name ({folder.name})')
    name = _text(raw, "name", problems, required=True, limit=80)
    version = _text(raw, "version", problems, required=True, limit=40)
    api = raw.get("api_version")
    if api not in API_VERSIONS:
        problems.append(f'"api_version" {api!r} is not supported (this plsync provides {API_VERSION})')
    perms = raw.get("permissions") or {}
    if not isinstance(perms, dict):
        problems.append('"permissions" must be an object')
        perms = {}
    network = perms.get("network") or []
    if not isinstance(network, list) or not all(isinstance(h, str) and HOST_RE.match(h.lower()) for h in network):
        problems.append('"permissions.network" must be a list of host names, e.g. ["lrclib.net"]')
        network = []
    music = perms.get("music", "none")
    if music not in MUSIC_ACCESS:
        problems.append(f'"permissions.music" must be one of {", ".join(MUSIC_ACCESS)}')
        music = "none"
    settings: list[SettingSpec] = []
    raw_settings = raw.get("settings") or []
    if not isinstance(raw_settings, list):
        problems.append('"settings" must be a list')
        raw_settings = []
    for i, item in enumerate(raw_settings):
        spec = _setting(item, i, problems)
        if spec is not None:
            if any(s.key == spec.key for s in settings):
                problems.append(f'settings: "{spec.key}" appears twice')
            settings.append(spec)
    if not (folder / "plugin.py").is_file():
        problems.append("plugin.py is missing")
    if problems:
        raise ManifestError(problems)
    return Manifest(id=pid, name=name, version=version, api_version=int(api), folder=folder,
                    author=_text(raw, "author", problems, limit=120),
                    description=_text(raw, "description", problems, limit=600),
                    homepage=_text(raw, "homepage", problems, limit=300),
                    network=tuple(h.lower() for h in network), music=music, settings=tuple(settings))
