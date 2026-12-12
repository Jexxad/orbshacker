"""
orbshacker – configuration.

User settings live in a JSON file under %APPDATA%\\orbshacker\\settings.json.
Settings are data only: nothing from disk is ever imported or executed, and
every value is type-checked and clamped before use.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import _version as _build_version
from .path_utils import sanitize_relative_path

VERSION = str(getattr(_build_version, "VERSION", "0.0.0"))
DEVELOPER = "Strykey / Daniel Pires / Pannenkoekisus"

# ── Network endpoints ─────────────────────────────────────────────────────────
DISCORD_API_URL = "https://discord.com/api/v9/applications/detectable"
GITHUB_BACKUP_URL = (
    "https://gist.githubusercontent.com/Cynosphere/"
    "c1e77f77f0e565ddaac2822977961e76/raw/gameslist.json"
)
TRENDING_URL = "https://discord.com/trending-games/"
STEAMCMD_API_URL = "https://api.steamcmd.net/v1/info"
STEAM_STORE_SEARCH_URL = "https://store.steampowered.com/api/storesearch"
# Steam's own most-played list (what steamdb.info/charts shows; SteamDB itself blocks scripts).
STEAM_CHARTS_URL = "https://api.steampowered.com/ISteamChartsService/GetMostPlayedGames/v1/"
STEAM_ITEMS_URL = "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/"

REQUEST_TIMEOUT = 10
REQUEST_TIMEOUT_LONG = 20
MAX_RESPONSE_BYTES = 32 * 1024 * 1024  # hard cap on any downloaded JSON

DISCORD_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://discord.com/",
    "Origin": "https://discord.com",
}

FAKE_EXE_DIR = "Win64"
MAX_SEARCH_RESULTS = 200

# Marker that wraps the JSON config appended to faked copies of the frozen exe.
BAKED_MARKER = b"__ORBSHACKER_BAKED_CONFIG__"

TIMER_MIN, TIMER_MAX = 1, 240


def settings_path() -> Path:
    base = os.environ.get("APPDATA")
    root = Path(base) if base else Path.home() / ".config"
    return root / "orbshacker" / "settings.json"


def _default_folder() -> Path:
    return Path.home() / "Desktop"


@dataclass
class Settings:
    chosen_folder: Path = field(default_factory=_default_folder)
    auto_delete: bool = True
    auto_close: bool = True
    timer_minutes: int = 15
    stop_on_exit: bool = False
    favorites: list = field(default_factory=list)  # [{"name": str, "exe": str}]

    @classmethod
    def from_dict(cls, raw: object) -> "Settings":
        s = cls()
        if not isinstance(raw, dict):
            return s
        folder = raw.get("chosen_folder", raw.get("CHOSEN_FOLDER"))
        if isinstance(folder, str) and folder.strip() and folder.strip() != "Desktop":
            p = Path(folder.strip()).expanduser()
            if p.is_absolute():
                s.chosen_folder = p
        auto = raw.get("auto_delete", raw.get("AUTO_DELETE"))
        if isinstance(auto, bool):
            s.auto_delete = auto
        close = raw.get("auto_close")
        if isinstance(close, bool):
            s.auto_close = close
        minutes = raw.get("timer_minutes", raw.get("TIMER_MINUTES"))
        if isinstance(minutes, int) and not isinstance(minutes, bool):
            s.timer_minutes = max(TIMER_MIN, min(TIMER_MAX, minutes))
        stop = raw.get("stop_on_exit")
        if isinstance(stop, bool):
            s.stop_on_exit = stop
        favs = raw.get("favorites")
        if isinstance(favs, list):
            s.favorites = [
                {"name": f["name"][:200], "exe": sanitize_relative_path(f["exe"])}
                for f in favs[:500]
                if isinstance(f, dict) and isinstance(f.get("name"), str) and isinstance(f.get("exe"), str)
            ]
        return s

    def to_dict(self) -> dict:
        d = asdict(self)
        d["chosen_folder"] = str(self.chosen_folder)
        return d

    @property
    def fake_root(self) -> Path:
        return self.chosen_folder / sanitize_relative_path(FAKE_EXE_DIR)


def load_settings(path: Path | None = None) -> Settings:
    path = path or settings_path()
    try:
        if path.is_file() and path.stat().st_size < 64 * 1024:
            return Settings.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return Settings()


def save_settings(settings: Settings, path: Path | None = None) -> None:
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings.to_dict(), indent=2), encoding="utf-8")
    os.replace(tmp, path)


def read_baked_config(exe_path: Path | None = None) -> dict | None:
    """Return the JSON config appended to a faked exe, or None.

    Only meaningful for the frozen build: a faked copy is the orbshacker exe
    with ``MARKER + json + MARKER`` appended to the end.
    """
    if exe_path is None:
        if not getattr(sys, "frozen", False):
            return None
        exe_path = Path(sys.executable)
    try:
        with open(exe_path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            n = min(size, 65536)
            f.seek(size - n)
            tail = f.read(n)
    except OSError:
        return None
    if not tail.endswith(BAKED_MARKER):
        return None
    parts = tail.split(BAKED_MARKER)
    if len(parts) < 3:
        return None
    try:
        data = json.loads(parts[-2].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None
