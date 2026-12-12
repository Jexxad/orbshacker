<div align="center">
<img src="assets/orbshacker.png" width="96"/>

# orbshacker

Finish Discord Orb quests without installing the game. Windows only.
</div>

## How it works

Discord detects games by their process name. orbshacker runs a tiny countdown window (~11 MB RAM) named after the game's process, such as `TslGame.exe`, so Discord counts you as playing.

## Features

- **Library**: search all 25k+ games Discord can detect, by name or alias.
  - With the search box empty, it shows a chart. Click the label to switch between **Trending on Discord** and **Most played on Steam**.
- **Multiselect**: Shift+click or Shift+↑/↓ to select several games, then start or favorite them all at once.
- **Favorites**:
  - **Start all** runs every favorite at once.
  - **Play in order** runs them one after another.
  - Drag rows to reorder them, or press **Shuffle**.
  - **Import / Export** saves and loads the list as JSON.
- **Steam**: for quests that also check Steam. Writes a temporary appmanifest and removes it afterwards.
- **Manual**: fake any process name, including subfolders (`Binaries/Win64/Game.exe`).
- **Running panel**: a live countdown for every fake. ✕ stops one, **Stop all** stops them all.
- **Settings**:
  - Output folder and timer length (15 min by default).
  - Auto-Close, to end each fake when its timer runs out.
  - Delete fakes when they close.
  - Stop all fakes when the app closes.

## Safety

- It never overwrites or deletes a file it didn't create.
- No auto-updater, and it never downloads executables.
- Settings are plain JSON in `%APPDATA%\orbshacker\settings.json`. Every value is checked when loaded.
- It only connects over HTTPS, to Discord's public game list and Steam's public store and chart APIs.

## Run

Download `orbshacker.exe` from [Releases](../../releases). Each release has a `.sha256` file you can check the download against.

From source (Python 3.10+):

```bash
pip install -r requirements.txt
python orbshacker.py
```

## Build

```bash
pip install -r requirements.txt pyinstaller
python build.py        # → dist/orbshacker.exe
```

Building the small Rust fake needs Rust and MSVC. Without them, each fake is a full copy of the app (~50 MB RAM). Pushing a `vX.Y.Z` tag builds the exe with GitHub Actions and publishes a release.

## Legal

Using this breaks Discord's Terms of Service and can get your account banned. For educational use only. GPL-3.0, see [LICENSE](LICENSE).

## Credits

Original project by **Strykey**, **Daniel Pires** and **Pannenkoekisus**.
