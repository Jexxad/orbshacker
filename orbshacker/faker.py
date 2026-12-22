"""
faker.py – creating, launching and cleaning up fake game processes.

Frozen (.exe) build: copies orbshacker.exe → <Game>.exe with a small JSON
config appended; the copy runs the countdown timer.
Source mode: copies pythonw.exe → <Game>.exe and writes a .pyw next to it.

Safety rules:
  * never overwrite a file that orbshacker did not create;
  * only ever delete files/dirs that this session created.
"""

from __future__ import annotations

import itertools
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import config, timer
from .config import Settings
from .errors import OrbshackerError
from .path_utils import sanitize_relative_path


class FakeError(OrbshackerError):
    """Creating or launching a fake failed."""


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _find_source_exe() -> Path:
    if _is_frozen():
        return Path(sys.executable)
    base = Path(sys.base_prefix)
    for cand in (base / "pythonw.exe", base / "python.exe",
                 Path(sys.executable).parent / "pythonw.exe"):
        if cand.exists():
            return cand
    return Path(sys.executable)


def _native_fake() -> Path | None:
    """The tiny Rust fake (fake/), bundled in the built exe or built locally with cargo."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    for p in (base / "orbfake.exe", base / "fake" / "target" / "release" / "orbfake.exe"):
        if p.is_file():
            return p
    return None


_ids = itertools.count(1)


@dataclass
class FakeSession:
    label: str
    exe_path: Path
    minutes: int
    files: list[Path] = field(default_factory=list)
    dirs: list[Path] = field(default_factory=list)
    process: subprocess.Popen | None = None
    started: float = 0.0
    id: int = field(default_factory=lambda: next(_ids))

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    @property
    def remaining(self) -> int:
        if not self.started:
            return self.minutes * 60
        return max(0, int(self.minutes * 60 - (time.time() - self.started)))


class GameFaker:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or config.load_settings()
        native = _native_fake()
        # _baked: copies get their config appended to the exe and run on their own.
        self._baked = bool(native) or _is_frozen()
        self._source_exe = native or _find_source_exe()
        self.sessions: list[FakeSession] = []

    # ── paths ─────────────────────────────────────────────────────────────────
    def target_for(self, exe_name: str) -> Path:
        exe_name = sanitize_relative_path(exe_name)
        if not exe_name.lower().endswith(".exe"):
            exe_name += ".exe"
        return self.settings.fake_root / exe_name

    def _timer_script_for(self, exe: Path) -> Path:
        return exe.with_name(exe.stem + ".orbtimer.pyw")

    def _is_ours(self, path: Path) -> bool:
        """True if *path* is a fake created by orbshacker (safe to replace)."""
        if self._baked:
            return config.read_baked_config(path) is not None
        try:
            return (self._timer_script_for(path).exists()
                    and path.stat().st_size == self._source_exe.stat().st_size)
        except OSError:
            return False

    # ── create ────────────────────────────────────────────────────────────────
    def create(self, target: Path, label: str, limit_dir: Path,
               extra_files: list[Path] | None = None) -> FakeSession:
        """Copy the fake exe to *target*. *limit_dir* bounds directory cleanup."""
        target = Path(target)
        if target.exists() and not self._is_ours(target):
            raise FakeError(
                f"{target} already exists and wasn't made by orbshacker. "
                "Refusing to overwrite it."
            )

        # Record which directories we are about to create, deepest first.
        new_dirs: list[Path] = []
        p = target.parent
        limit = limit_dir.resolve()
        while not p.exists() and p.resolve() != limit and p != p.parent:
            new_dirs.append(p)
            p = p.parent

        s = Settings(**vars(self.settings))
        session = FakeSession(label=label, exe_path=target, minutes=s.timer_minutes,
                              dirs=new_dirs)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self._source_exe, target)
        except PermissionError as e:
            raise FakeError(f"Can't write {target} (is it still running?): {e}") from e
        except OSError as e:
            raise FakeError(f"Couldn't create {target}: {e}") from e

        session.files.append(target)
        session.files.extend(extra_files or [])

        baked = {
            "label": label,
            "minutes": s.timer_minutes,
            "auto_delete": s.auto_delete,
            "auto_close": s.auto_close,
            "files": [],
            "dirs": [str(d) for d in new_dirs],
        }
        if self._baked:
            baked["files"] = [str(f) for f in session.files]
            with open(target, "ab") as f:
                f.write(config.BAKED_MARKER + json.dumps(baked).encode("utf-8") + config.BAKED_MARKER)
        else:
            script = self._timer_script_for(target)
            session.files.append(script)
            baked["files"] = [str(f) for f in session.files]
            source = Path(timer.__file__).read_text(encoding="utf-8")
            footer = f"\n\nrun_timer(__import__('json').loads({json.dumps(json.dumps(baked))}))\n"
            script.write_text(source + footer, encoding="utf-8")

        self.sessions.append(session)
        return session

    def create_fake_game(self, exe_name: str, label: str | None = None) -> FakeSession:
        target = self.target_for(exe_name)
        return self.create(target, label or target.name, self.settings.chosen_folder)

    # ── launch / stop ─────────────────────────────────────────────────────────
    def launch(self, session: FakeSession) -> None:
        exe = session.exe_path
        if self._baked:
            args = [str(exe)]
            env = None
        else:
            args = [str(exe), str(self._timer_script_for(exe))]
            env = os.environ.copy()
            base = Path(sys.base_prefix)
            env["PYTHONHOME"] = str(base)
            env["PATH"] = os.pathsep.join(p for p in (str(base), env.get("PATH", "")) if p)
        flags = 0x00000008 if sys.platform == "win32" else 0  # DETACHED_PROCESS
        try:
            session.process = subprocess.Popen(
                args, env=env, cwd=str(exe.parent), creationflags=flags,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except OSError as e:
            raise FakeError(f"Couldn't start {exe.name}: {e}") from e
        session.started = time.time()

    def stop(self, session: FakeSession, delete: bool = True) -> list[Path]:
        """Kill the process and (optionally) remove its files. Returns leftovers."""
        proc = session.process
        if proc is not None and proc.poll() is None:
            try:
                if sys.platform == "win32":
                    # /T: a PyInstaller fake is a launcher plus a child; killing only the launcher leaves the window up.
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                                   timeout=5, creationflags=0x08000000)  # CREATE_NO_WINDOW
                else:
                    proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
        leftovers: list[Path] = []
        if delete:
            for f in session.files:
                for _ in range(10):
                    try:
                        f.unlink(missing_ok=True)
                        break
                    except OSError:
                        time.sleep(0.2)
                else:
                    leftovers.append(f)
            for d in session.dirs:
                try:
                    if d.is_dir() and not any(d.iterdir()):
                        d.rmdir()
                except OSError:
                    pass
        if session in self.sessions:
            self.sessions.remove(session)
        return leftovers

    def stop_all(self, delete: bool = True) -> list[Path]:
        leftovers: list[Path] = []
        for s in list(self.sessions):
            leftovers += self.stop(s, delete)
        return leftovers
