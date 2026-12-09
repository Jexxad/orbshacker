#!/usr/bin/env python3
"""
build.py – build dist/orbshacker.exe with PyInstaller.

1. Takes the version from the latest v* git tag (falls back to the current
   value in orbshacker/_version.py).
2. Bakes it into orbshacker/_version.py.
3. Runs PyInstaller (one file, no console, with icon).
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def git_version() -> str | None:
    try:
        tag = subprocess.run(
            ["git", "describe", "--tags", "--abbrev=0", "--match", "v*"],
            capture_output=True, text=True, check=True, cwd=ROOT,
        ).stdout.strip()
        return tag.lstrip("v") or None
    except Exception:
        return None


def main() -> None:
    version_file = ROOT / "orbshacker" / "_version.py"
    version = git_version()
    if version:
        version_file.write_text(f'VERSION = "{version}"\n', encoding="utf-8")
    print(f"[*] version: {version_file.read_text(encoding='utf-8').strip()}")

    fake = ROOT / "fake" / "target" / "release" / "orbfake.exe"
    try:
        subprocess.run(["cargo", "build", "--release"], check=True, cwd=ROOT / "fake")
    except (OSError, subprocess.CalledProcessError):
        print("[!] Rust fake didn't build; fakes will be full copies of orbshacker.exe (~50 MB RAM each).")
    extra = ["--add-data", f"{fake};."] if fake.is_file() else []

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--noconsole",
        "--name", "orbshacker",
        "--icon", str(ROOT / "assets" / "orbshacker.ico"),
        "--add-data", f"{ROOT / 'assets' / 'orbshacker.ico'};assets",
        "--exclude-module", "pytest",
        *extra,
        str(ROOT / "orbshacker.py"),
    ]
    print("[*] " + " ".join(cmd))
    try:
        subprocess.run(cmd, check=True, cwd=ROOT)
    except subprocess.CalledProcessError as e:
        sys.exit(e.returncode)
    print(f"\n[OK] {ROOT / 'dist' / 'orbshacker.exe'}")


if __name__ == "__main__":
    main()
