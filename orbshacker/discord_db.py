"""
discord_db.py – Discord detectable-games database.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from typing import TypedDict

from . import config
from .errors import DatabaseLoadError, NetworkError
from .net import fetch_json, fetch_text
from .path_utils import sanitize_relative_path


class ExecutableEntry(TypedDict, total=False):
    os: str
    name: str


class GameRecord(TypedDict, total=False):
    id: str
    name: str
    aliases: list[str]
    executables: list[ExecutableEntry]


def _clean_games(raw: object) -> list[GameRecord]:
    """Keep only well-formed records so later code can trust the shape."""
    if not isinstance(raw, list):
        raise DatabaseLoadError("Games database has an unexpected format.")
    games: list[GameRecord] = []
    for g in raw:
        if not isinstance(g, dict) or not isinstance(g.get("name"), str):
            continue
        aliases = [a for a in g.get("aliases") or [] if isinstance(a, str)]
        exes = [
            {"os": e.get("os", ""), "name": e.get("name", "")}
            for e in g.get("executables") or []
            if isinstance(e, dict) and isinstance(e.get("name"), str) and isinstance(e.get("os", ""), str)
        ]
        games.append({"id": str(g.get("id", "")), "name": g["name"], "aliases": aliases, "executables": exes})
    return games


def parse_trending(html: str) -> list[tuple[str, str]]:
    """(application id, name) pairs from the trending page's schema.org ItemList, in rank order."""
    found: list[tuple[int, str, str]] = []
    stack: list = []
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
        try:
            stack.append(json.loads(block))
        except ValueError:
            continue
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            if node.get("@type") == "ItemList":
                for el in node.get("itemListElement") or []:
                    item = el.get("item") if isinstance(el, dict) else None
                    if isinstance(item, dict) and isinstance(item.get("name"), str):
                        pos = el.get("position") if isinstance(el.get("position"), int) else len(found) + 1
                        found.append((pos, str(item.get("identifier", "")), item["name"]))
            else:
                stack.extend(node.values())
    return [(gid, name) for _, gid, name in sorted(found)]


def fetch_trending() -> list[tuple[str, str]]:
    return parse_trending(fetch_text(config.TRENDING_URL, headers=config.DISCORD_HEADERS))


def _norm(name: str) -> str:
    return re.sub(r"[\u2122\u00ae\u00a9]", "", name).strip().casefold()


def parse_steam_top(charts: object, items: object) -> list[str]:
    """Game names in Steam most-played rank order."""
    ranks = (charts or {}).get("response", {}).get("ranks") if isinstance(charts, dict) else None
    store = (items or {}).get("response", {}).get("store_items") if isinstance(items, dict) else None
    names = {x.get("appid"): x.get("name") for x in store or [] if isinstance(x, dict)}
    order = sorted((r for r in ranks or [] if isinstance(r, dict)), key=lambda r: r.get("rank", 0))
    return [names[r["appid"]] for r in order if isinstance(names.get(r.get("appid")), str)]


def fetch_steam_top() -> list[str]:
    charts = fetch_json(config.STEAM_CHARTS_URL)
    ids = [r.get("appid") for r in charts.get("response", {}).get("ranks", []) if isinstance(r.get("appid"), int)]
    q = json.dumps({"ids": [{"appid": i} for i in ids], "context": {"language": "english", "country_code": "US"}})
    items = fetch_json(config.STEAM_ITEMS_URL + "?input_json=" + urllib.parse.quote(q))
    return parse_steam_top(charts, items)


class DiscordGamesDB:
    """Loads and searches the Discord-detectable games database."""

    def __init__(self, games: list[GameRecord] | None = None, source: str | None = None):
        self.games: list[GameRecord] = games or []
        self.source = source

    @classmethod
    def load(cls) -> "DiscordGamesDB":
        errors = []
        for url, source, kwargs in (
            (config.DISCORD_API_URL, "Discord API", {"headers": config.DISCORD_HEADERS}),
            (config.GITHUB_BACKUP_URL, "GitHub backup", {"timeout": config.REQUEST_TIMEOUT_LONG}),
        ):
            try:
                return cls(_clean_games(fetch_json(url, **kwargs)), source)
            except (NetworkError, DatabaseLoadError) as e:
                errors.append(str(e))
        raise DatabaseLoadError("Could not load the games database. " + " | ".join(errors))

    def by_id(self, game_id: str) -> GameRecord | None:
        if not hasattr(self, "_ids"):
            self._ids = {g.get("id"): g for g in self.games}
        return self._ids.get(game_id)

    def by_name(self, name: str) -> GameRecord | None:
        """Exact name or alias match, ignoring case and ™/® marks."""
        if not hasattr(self, "_names"):
            self._names = {}
            for g in self.games:
                for n in [g["name"], *g.get("aliases", [])]:
                    self._names.setdefault(_norm(n), g)
        return self._names.get(_norm(name))

    def search_games(self, query: str, limit: int = config.MAX_SEARCH_RESULTS) -> list[GameRecord]:
        q = query.strip().lower()
        if not q:
            return []
        exact: dict[str, GameRecord] = {}
        starts: dict[str, GameRecord] = {}
        partial: dict[str, GameRecord] = {}
        for game in self.games:
            gid = game.get("id", "") or game.get("name", "")
            name = game.get("name", "").lower()
            aliases = [a.lower() for a in game.get("aliases", [])]
            if q == name or q in aliases:
                exact.setdefault(gid, game)
            elif name.startswith(q):
                starts.setdefault(gid, game)
            elif q in name or any(q in a for a in aliases):
                partial.setdefault(gid, game)
        merged = list(exact.values())
        merged += [g for k, g in starts.items() if k not in exact]
        merged += [g for k, g in partial.items() if k not in exact and k not in starts]
        return merged[:limit]

    _SKIP_EXE_PATTERNS = [
        "_be.exe", "_eac.exe", "launcher", "unins",
        "crash", "report", "update", "setup", "install",
    ]

    def _filter_win32_exes(self, game: GameRecord, skip_patterns: bool = True) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for exe in game.get("executables", []):
            if exe.get("os") != "win32":
                continue
            name = exe.get("name", "").lstrip(">")
            name = sanitize_relative_path(name)
            if not name or name == "unnamed" or name in seen:
                continue
            if skip_patterns and any(p in name.lower() for p in self._SKIP_EXE_PATTERNS):
                continue
            seen.add(name)
            result.append(name)
        return result

    def get_win32_executable(self, game: GameRecord) -> str | None:
        candidates = self._filter_win32_exes(game, skip_patterns=True)
        return candidates[0] if candidates else None

    def get_all_executables(self, game: GameRecord) -> list[str]:
        """All win32 executables, with the preferred one first."""
        preferred = self.get_win32_executable(game)
        rest = self._filter_win32_exes(game, skip_patterns=False)
        if preferred:
            rest = [preferred] + [e for e in rest if e != preferred]
        return rest
