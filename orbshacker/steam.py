"""
steam.py – Steam helpers: registry lookup, store search, app info, appmanifest.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, TypedDict, cast

from . import config
from .errors import NetworkError, OrbshackerError
from .net import fetch_json
from .path_utils import sanitize_filename, sanitize_path_segment, sanitize_relative_path

try:
    import winreg as _winreg
except ImportError:  # pragma: no cover
    _winreg = None


class SteamAppInfo(TypedDict):
    name: str
    installdir: str
    executable: str
    depot_id: str | None


class SteamStoreItem(TypedDict):
    id: int
    name: str


class SteamLaunchEntry(TypedDict, total=False):
    executable: str
    config: dict[str, str]


SteamLaunchMap = dict[str, SteamLaunchEntry]


class ManifestConflict(OrbshackerError):
    """A real appmanifest for this app already exists."""


# ── Registry ──────────────────────────────────────────────────────────────────

def get_steam_path() -> Path | None:
    if sys.platform == "win32" and _winreg is not None:
        try:
            with _winreg.OpenKey(_winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                value, _ = _winreg.QueryValueEx(key, "SteamPath")
            p = Path(value)
            if p.exists():
                return p
        except OSError:
            pass
    fallback = Path("C:/Program Files (x86)/Steam")
    return fallback if fallback.exists() else None


def get_steam_user_id() -> str:
    if sys.platform != "win32" or _winreg is None:
        return "0"
    try:
        with _winreg.OpenKey(_winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as key:
            value, _ = _winreg.QueryValueEx(key, "ActiveUser")
        return str(int(value) + 76561197960265728) if int(value) else "0"
    except (OSError, ValueError, TypeError):
        return "0"


# ── API ───────────────────────────────────────────────────────────────────────

def _pick_windows_exe(launch: SteamLaunchMap) -> str | None:
    """Return the first Windows .exe found in a SteamCMD launch dict."""
    for key in sorted(launch.keys()):
        entry = launch[key]
        if not isinstance(entry, dict):
            continue
        cfg = entry.get("config", {})
        oslist = cfg.get("oslist", "windows") if isinstance(cfg, dict) else "windows"
        if "windows" in oslist or oslist == "":
            exe = entry.get("executable", "")
            if isinstance(exe, str) and exe.lower().endswith(".exe"):
                return exe.replace("\\", "/")
    return None


def _resolve_executable(appid: int, installdir: str, launch: SteamLaunchMap) -> str:
    # FC 27 launches through EA's URI, so Steam's launch data has no game EXE.
    if appid == 4080220:
        return "fc27.exe"
    executable = _pick_windows_exe(launch) or installdir.split("/")[-1] + ".exe"
    return sanitize_relative_path(executable)


def fetch_steam_app_info(appid: int) -> SteamAppInfo:
    data = fetch_json(f"{config.STEAMCMD_API_URL}/{int(appid)}")
    if not isinstance(data, dict):
        raise NetworkError("Unexpected SteamCMD response")
    app = (data.get("data") or {}).get(str(appid)) or {}
    common = app.get("common") or {}
    app_cfg = app.get("config") or {}

    raw_name = str(common.get("name") or f"App {appid}")
    name = sanitize_filename(raw_name)
    installdir = sanitize_path_segment(str(app_cfg.get("installdir") or raw_name)) or name
    launch = cast(SteamLaunchMap, app_cfg.get("launch") or {})
    executable = _resolve_executable(appid, installdir, launch)
    depots = cast(dict[str, Any], app.get("depots") or {})
    depot_id = next((k for k in depots if str(k).isdigit()), None)
    return {"name": name, "installdir": installdir, "executable": executable, "depot_id": depot_id}


def search_steam_games(query: str) -> list[SteamStoreItem]:
    data = fetch_json(config.STEAM_STORE_SEARCH_URL,
                      params={"term": query, "l": "english", "cc": "US"})
    items = data.get("items", []) if isinstance(data, dict) else []
    out: list[SteamStoreItem] = []
    for it in items:
        try:
            out.append({"id": int(it["id"]), "name": str(it["name"])})
        except (KeyError, TypeError, ValueError):
            continue
    return out


# ── appmanifest ───────────────────────────────────────────────────────────────

_ACF_TEMPLATE = '''"AppState"
{{
\t"appid"\t\t"{appid}"
\t"universe"\t\t"1"
\t"LauncherPath"\t\t"{launcher}"
\t"name"\t\t"{name}"
\t"StateFlags"\t\t"1026"
\t"installdir"\t\t"{installdir}"
\t"LastUpdated"\t\t"0"
\t"LastPlayed"\t\t"0"
\t"SizeOnDisk"\t\t"0"
\t"StagingSize"\t\t"1073741824"
\t"buildid"\t\t"0"
\t"LastOwner"\t\t"{owner}"
\t"DownloadType"\t\t"1"
\t"UpdateResult"\t\t"4"
\t"BytesToDownload"\t\t"1073741824"
\t"BytesDownloaded"\t\t"27262976"
\t"BytesToStage"\t\t"1073741824"
\t"BytesStaged"\t\t"27262976"
\t"TargetBuildID"\t\t"0"
\t"AutoUpdateBehavior"\t\t"0"
\t"AllowOtherDownloadsWhileRunning"\t\t"0"
\t"ScheduledAutoUpdate"\t\t"0"
\t"InstalledDepots"
\t{{
\t}}
\t"StagedDepots"
\t{{{staged}
\t}}
\t"UserConfig"
\t{{
\t}}
\t"MountedConfig"
\t{{
\t}}
}}
'''

_STAGED_DEPOT_TEMPLATE = '''
\t\t"{depot_id}"
\t\t{{
\t\t\t"manifest"\t\t"0"
\t\t\t"size"\t\t"1073741824"
\t\t\t"dlcappid"\t\t"0"
\t\t}}'''

_OUR_FINGERPRINT = ('"BytesDownloaded"\t\t"27262976"', '"buildid"\t\t"0"', '"SizeOnDisk"\t\t"0"')


def manifest_path(steam_path: Path, appid: int) -> Path:
    return steam_path / "steamapps" / f"appmanifest_{int(appid)}.acf"


def _is_our_manifest(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return all(f in text for f in _OUR_FINGERPRINT)


def _vdf_escape(s: str) -> str:
    s = "".join(ch for ch in s if ch >= " " and ch != '"')
    return s.replace("\\", "\\\\")


def generate_appmanifest(appid: int, name: str, installdir: str, steam_path: Path,
                         depot_id: str | None = None) -> Path:
    """Write a fake 'download in progress' appmanifest. Never replaces a real one."""
    acf_path = manifest_path(steam_path, appid)
    if acf_path.exists() and not _is_our_manifest(acf_path):
        raise ManifestConflict(
            f"{acf_path.name} already exists — this game looks installed in Steam. "
            "Leaving it alone."
        )
    depot = str(depot_id) if depot_id and str(depot_id).isdigit() else None
    content = _ACF_TEMPLATE.format(
        appid=int(appid),
        launcher=_vdf_escape(str(steam_path / "steam.exe").replace("/", "\\")),
        name=_vdf_escape(name),
        installdir=_vdf_escape(installdir),
        owner=get_steam_user_id(),
        staged=_STAGED_DEPOT_TEMPLATE.format(depot_id=depot) if depot else "",
    )
    acf_path.parent.mkdir(parents=True, exist_ok=True)
    acf_path.write_text(content, encoding="utf-8")
    return acf_path
