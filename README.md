<div align="center">
<img src="assets/orbshacker.png" width="96"/>

# orbshacker

Complete Discord Orb quests without installing the games. Windows only.
</div>

## What it does

Discord decides you're playing a game by checking your running process names. orbshacker launches a small countdown window renamed to the game's process (for example `TslGame.exe`), so Discord counts it as playing.

## Features

- **Library**: shows Discord's trending games until you search. Search all 25k+ games Discord can detect, by name or alias. Pick the process and press Start.
- **Multiselect** in Library and Favorites: Shift+click or Shift+↑/↓, then Start or Favorite them all at once.
- **Favorites**: star games to keep them in a list.
  - **Start all** runs them all at once.
  - **Play in order** runs them one after another, each for the timer length.
  - Drag rows to reorder them, or press **Shuffle**.
  - **Import / Export** saves the list to a JSON file and loads it back.
- **Steam**: for quests that also check Steam. Writes a temporary "downloading" appmanifest and removes it afterwards.
- **Manual**: fake any process name, including subfolders (`Binaries/Win64/Game.exe`).
- **Running panel**: live countdown for every fake. ✕ stops one, **Stop all** stops everything.
- **Settings**:
  - Output folder.
  - Timer length, 15 minutes by default.
  - Auto-Close: off keeps the fake running after its timer ends.
  - Delete fakes when they close.
  - Stop fakes when the app closes.
- Shows whether Discord is running.

## Safety

- It never overwrites or deletes a file it didn't create, including real game exes and real Steam manifests.
- It doesn't auto-update, and it never downloads executables.
- Settings are plain JSON in `%APPDATA%\orbshacker\settings.json`. Every value is checked when loaded.
- Network use is HTTPS only:
  - Discord's public game list, with a public GitHub copy as backup.
  - Steam store search and SteamCMD app info.

## Run

Download `orbshacker.exe` from [Releases](../../releases) and run it. Each release includes a `.sha256` file to verify the download.

From source (Python 3.10+):

```bash
pip install -r requirements.txt
python orbshacker.py
```

## Build

```bash
pip install -r requirements.txt pyinstaller
python build.py          # → dist/orbshacker.exe
```

Pushing a `vX.Y.Z` tag builds the exe on GitHub Actions and publishes a release.

## Legal

This tool breaks Discord's Terms of Service, so your account could be banned. Educational use only.

GPL-3.0, see [LICENSE](LICENSE).

## Credits

Original project by **Strykey**, **Daniel Pires** and **Pannenkoekisus**.
