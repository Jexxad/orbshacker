"""Tests for settings loading, baked config and the faker's safety rules."""

import ast
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from orbshacker import config, steam
from orbshacker.config import Settings, load_settings, read_baked_config, save_settings
from orbshacker.faker import FakeError, GameFaker


# ── settings ──────────────────────────────────────────────────────────────────

def test_defaults_when_missing(tmp_path):
    s = load_settings(tmp_path / "nope.json")
    assert s == Settings()


def test_roundtrip(tmp_path):
    p = tmp_path / "s.json"
    s = Settings(chosen_folder=tmp_path, auto_delete=False, auto_close=False, timer_minutes=30, stop_on_exit=True)
    save_settings(s, p)
    assert load_settings(p) == s


def test_legacy_keys_are_read(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"CHOSEN_FOLDER": str(tmp_path), "AUTO_DELETE": False, "TIMER_MINUTES": 20}))
    s = load_settings(p)
    assert s.chosen_folder == tmp_path and s.auto_delete is False and s.timer_minutes == 20


def test_wrong_types_are_ignored(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({
        "auto_delete": "__import__('os').system('calc')",
        "timer_minutes": "15; evil",
        "chosen_folder": "relative/path",
    }))
    assert load_settings(p) == Settings()


def test_favorites_are_validated(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"favorites": [
        {"name": "PUBG", "exe": "../../Win64/TslGame.exe"},
        {"name": 5, "exe": "x.exe"},
        "junk",
    ]}))
    assert load_settings(p).favorites == [{"name": "PUBG", "exe": "Win64/TslGame.exe"}]


def test_minutes_are_clamped(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"timer_minutes": 100000}))
    assert load_settings(p).timer_minutes == config.TIMER_MAX


def test_settings_file_is_never_executed(tmp_path):
    # A settings.py next to the exe used to be imported and run. Not any more.
    assert not hasattr(config, "_load_settings")


# ── baked config ──────────────────────────────────────────────────────────────

def test_read_baked_config(tmp_path):
    exe = tmp_path / "TslGame.exe"
    m = config.BAKED_MARKER
    exe.write_bytes(b"MZ..." + m + json.dumps({"minutes": 45}).encode() + m)
    assert read_baked_config(exe) == {"minutes": 45}


def test_unbaked_exe_is_not_a_fake(tmp_path):
    exe = tmp_path / "orbshacker.exe"
    exe.write_bytes(b"MZ plain exe")
    assert read_baked_config(exe) is None


# ── faker ─────────────────────────────────────────────────────────────────────

def _faker(tmp_path, frozen: bool) -> GameFaker:
    src = tmp_path / "src.exe"
    src.write_bytes(b"MZ fake interpreter")
    f = GameFaker(Settings(chosen_folder=tmp_path, timer_minutes=25))
    f._source_exe = src
    f._baked = frozen
    return f


def test_frozen_copy_gets_baked_config(tmp_path):
    f = _faker(tmp_path, frozen=True)
    s = f.create_fake_game("Bin/Game.exe", "PUBG")
    baked = read_baked_config(s.exe_path)
    assert baked["minutes"] == 25
    assert baked["label"] == "PUBG"
    assert baked["auto_close"] is True
    assert str(s.exe_path) in baked["files"]
    assert str(tmp_path / "Win64") in baked["dirs"]


def test_source_mode_writes_valid_timer_script(tmp_path):
    f = _faker(tmp_path, frozen=False)
    s = f.create_fake_game("Game.exe")
    script = s.exe_path.with_name("Game.orbtimer.pyw")
    assert script in s.files
    ast.parse(script.read_text(encoding="utf-8"))


def test_refuses_to_overwrite_foreign_file(tmp_path):
    f = _faker(tmp_path, frozen=True)
    real = tmp_path / "Win64" / "Game.exe"
    real.parent.mkdir()
    real.write_bytes(b"MZ a real game")
    with pytest.raises(FakeError):
        f.create_fake_game("Game.exe")
    assert real.read_bytes() == b"MZ a real game"


def test_can_replace_own_fake(tmp_path):
    f = _faker(tmp_path, frozen=True)
    s1 = f.create_fake_game("Game.exe")
    f.sessions.remove(s1)
    f.create_fake_game("Game.exe")  # no error


def test_stop_removes_only_created_files(tmp_path):
    f = _faker(tmp_path, frozen=True)
    keep = tmp_path / "Win64"
    keep.mkdir()
    (keep / "user_file.txt").write_text("mine")
    s = f.create_fake_game("Sub/Game.exe")
    proc = MagicMock()
    proc.poll.return_value = None
    proc.pid = 0  # never a real process
    s.process = proc
    f.stop(s)
    proc.wait.assert_called()
    assert not s.exe_path.exists()
    assert not (keep / "Sub").exists()       # created by us, now empty → removed
    assert (keep / "user_file.txt").exists()  # pre-existing → untouched
    assert f.sessions == []


# ── steam manifest ────────────────────────────────────────────────────────────

def test_manifest_written_and_replaceable(tmp_path):
    p = steam.generate_appmanifest(123, "Game", "Game", tmp_path, depot_id="124")
    assert p.exists()
    steam.generate_appmanifest(123, "Game", "Game", tmp_path)  # ours → ok


def test_manifest_refuses_real_install(tmp_path):
    p = steam.manifest_path(tmp_path, 123)
    p.parent.mkdir(parents=True)
    p.write_text('"AppState" { "buildid" "998877" }')
    with pytest.raises(steam.ManifestConflict):
        steam.generate_appmanifest(123, "Game", "Game", tmp_path)
    assert "998877" in p.read_text()


def test_manifest_strips_quotes(tmp_path):
    p = steam.generate_appmanifest(5, 'Evil"\n"name', "dir", tmp_path)
    assert '"name"\t\t"Evilname"' in p.read_text()  # can't break out of the value


def test_stop_kills_child_processes(tmp_path):
    """A PyInstaller fake is launcher + child; stop() must take down both."""
    import subprocess, sys, time
    import pytest
    if sys.platform != "win32":
        pytest.skip("Windows only")
    from orbshacker.faker import FakeSession, GameFaker
    code = ("import subprocess,sys,time;"
            "c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
            "print(c.pid,flush=True);time.sleep(60)")
    parent = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    child = int(parent.stdout.readline())
    faker = GameFaker(Settings(chosen_folder=str(tmp_path)))
    s = FakeSession(exe_path=tmp_path / "x.exe", label="x", minutes=1, files=[], dirs=[], process=parent)
    faker.sessions.append(s)
    faker.stop(s)
    time.sleep(0.5)
    out = subprocess.run(["tasklist", "/FI", f"PID eq {child}", "/NH"], capture_output=True, text=True).stdout
    assert str(child) not in out
