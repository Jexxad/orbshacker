<div align="center">
<img src="https://capsule-render.vercel.app/api?type=waving&color=0:0a0a0a,60:0d1f0d,100:1a4a1a&height=200&section=header&text=orbshacker&fontSize=70&fontColor=4ade80&fontAlignY=55&animation=fadeIn" width="100%"/>

<br/>

[![Python](https://img.shields.io/badge/Python-3.10+-3572A5?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![Platform](https://img.shields.io/badge/Platform-Windows%20Only-555555?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/DanielPires2000/orbshacker)
[![Discord](https://img.shields.io/badge/Discord-Game%20Spoofer-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discord.com)
[![License](https://img.shields.io/badge/License-GPL%20v3-c0392b?style=for-the-badge&logo=opensourceinitiative&logoColor=white)](./LICENSE)
[![Version](https://img.shields.io/github/v/release/DanielPires2000/orbshacker?style=for-the-badge&logo=semanticrelease&color=4ade80&logoColor=white)](https://github.com/DanielPires2000/orbshacker/releases)

<br/>

*Because who has time to install 500GB of games just for some orbs.*

<br/>

[Get Started](#installation) &nbsp;·&nbsp; [How it works](#how-it-works) &nbsp;·&nbsp; [Steam Mode](#steam-quest-mode) &nbsp;·&nbsp; [Usage](#usage) &nbsp;·&nbsp; [Structure](#project-structure) &nbsp;·&nbsp; [Legal](#legal-notice)

</div>

<br/>

<div align="center">
<img width="340" alt="image" src="https://github.com/user-attachments/assets/1db237b0-2f57-428f-a004-d707f98a416e" style="border-radius: 16px"/>
</div>

## What is this

orbshacker is a Windows tool that creates fake game processes for Discord Orb quests without installing the actual games. It reads Discord's own public API to get the exact process names Discord expects, copies a base executable, renames it, and launches it in the background. Discord scans your process list, sees what it's looking for, and marks the quest as active.

No client modification. No code injection. No suspicious network traffic. Just a process name sitting in your task list, which is all Discord ever checks.

> **Educational purposes only.** This tool is provided to study how Discord's game detection system works and to explore process manipulation techniques. Use at your own risk and in compliance with all applicable terms of service.

<br/>

## 🚨 Steam Quest Mode

Some games use a more advanced detection method. Discord doesn't just check the process name it also verifies that Steam has registered the game as downloading. Standard spoofing doesn't work for those. Steam Quest Mode does.

### How it works

You search for the game by name directly inside the tool. The tool fetches the game's metadata from the SteamCMD public API install directory, executable path, depot info and retrieves your Steam ID automatically from the Windows registry. It generates a fake `appmanifest_<appid>.acf` file in your `steamapps/` folder, the exact file Steam creates when a download is in progress, with realistic values (`StateFlags 1026`, `LastOwner`, `StagedDepots`, etc.). The fake executable goes directly into `steamapps/common/<game>/`. Discord scans the folder, finds the manifest, sees the process running, and validates the quest. Cleans up after itself when you're done.

**Supported:**
`Any game requiring a Steam manifest` &nbsp; `Fully automatic, no manual AppID lookup` &nbsp; `Uses your real Steam ID` &nbsp; `Searches demos and full games separately` &nbsp; `Auto-cleanup on exit`

> **Tip:** If a quest targets a demo, search for `"Toxic Commando Demo"` instead of `"Toxic Commando"`. They have different AppIDs and the wrong one won't trigger the quest.

<br/>

## Features

**Automatic Game Detection** pulls the latest detectable game list from Discord's official API. Smart search lets you find games by name or abbreviation PUBG, LoL, CSGO. Auto-launch handles everything in the background.

**Self-Executing Timer & Embedded Config** builds faked game processes (renamed copies of the spoofer executable) that directly run the countdown timer when double-clicked by the user, with custom durations and auto-delete settings embedded directly inside the binary. No console windows are allocated for the faked processes.

**Automatic Self-Destruction (`AUTO_DELETE`)** cleans up all faked executables, parent folders, and generated Steam manifests in the background once the countdown timer finishes.

**Multi-Game Support** lets you run multiple fake processes simultaneously. Start one, start another; each shows up in the Running list and Discord sees all of them.

**Backup Database** falls back to a GitHub archive if Discord's API is unavailable, so the tool keeps working even when the primary source is down.

**Manual Mode** supports custom executable names if you need to spoof something not in the database.

**Desktop app.** A small dark window: search, pick, Start. A sidebar shows every running fake with its countdown and a stop button that kills it and removes its files.

<br/>

## Why this method works

Discord's game detection reads your Windows process list. It sees `TslGame.exe` and assumes you're playing PUBG. There is no technical mechanism in place to verify whether that process is the actual game or a renamed executable. The name is all it checks.

To detect this method, Discord would need kernel-level anti-cheat software comparable to Valorant's Vanguard deep system access, raised privacy concerns, a broken promise of being a lightweight chat app. That is not happening for cosmetic orb quests.

**What this is not:** This tool does not inject code into Discord's console, modify client files, or send fake API requests. Those methods leave traces. Discord can detect when their JavaScript has been tampered with. Our approach leaves Discord's client completely untouched. The tool uses Discord's own public API to fetch the game list. No client modification. No integrity violations.

<br/>

## Requirements

Windows only. Python 3.10+ if running from source. Internet connection for database fetching. Discord must be running the spoofer only works when Discord is active and scanning processes.

<br/>

## Installation

```bash
git clone https://github.com/DanielPires2000/orbshacker.git
cd orbshacker
pip install -r requirements.txt
```

<br/>

## Usage

Download `orbshacker.exe` from Releases and run it, or from source:

```bash
python orbshacker.py
```

**Library** searches Discord's list of detectable games. Pick a game, optionally pick a different process name, press Start.

**Favorites** holds games you starred in Library. **Start all** runs them together; **Play in order** runs them one after another, each for the timer length. **Import**/**Export** move the list as JSON.

**Steam** is for quests that also check for a Steam download. Search the store, pick the exact app (demos have their own App ID), check the executable, press Start.

**Manual** fakes any process name you type, including subfolders (`Binaries/Win64/Game.exe`).

**Settings** sets the output folder, timer length and cleanup behaviour.

Ctrl+1 to Ctrl+4 switch tabs. In Library, type, press Enter or Down to jump into the results, Enter again to start.

<br/>

## How it works

The tool connects to Discord's official API (`/api/v9/applications/detectable`) to get the live game list. It extracts the exact process name Discord expects for each game. It copies the spoofer executable (or base Python interpreter in source mode) to the configured folder (defaults to `Desktop/Win64/`), renames it to match the game's executable name, and bakes the active configuration directly inside it.

When the faked game executable runs, it acts as a standalone countdown timer with its settings embedded. When the countdown completes, it automatically triggers a background self-destruction script (if `AUTO_DELETE` is enabled) to delete the faked files and empty parent directories.

Steam Quest Mode adds a layer: it generates a fake `appmanifest_<appid>.acf` in `steamapps/` and places the executable in `steamapps/common/<game>/`, satisfying Discord's additional manifest check for games like Marathon or Toxic Commando.

<br/>

## Project Structure

```
orbshacker/
├── orbshacker.py          Entry point (GUI, or the timer when run as a fake)
├── orbshacker/
│   ├── gui.py             Desktop interface (tkinter)
│   ├── config.py          Settings (JSON, validated) and constants
│   ├── faker.py           Creating, launching and cleaning up fakes
│   ├── timer.py           What a fake process runs: countdown + self-cleanup
│   ├── discord_db.py      Discord detectable-games database and search
│   ├── steam.py           Steam registry, store search, appmanifest
│   ├── net.py             HTTPS JSON fetch with size limits
│   ├── path_utils.py      Windows path sanitising
│   └── errors.py          Exceptions
├── assets/                App icon
├── tools/make_icon.py     Regenerates the icon
├── tests/                 pytest
└── build.py               Local PyInstaller build
```

<br/>

## Configuration

Settings are edited in the app and stored as JSON in `%APPDATA%\orbshacker\settings.json`. The file is data only: values are type-checked and clamped, and nothing is ever imported or executed from it.

<br/>

## Updates

There is no auto-updater. The app never downloads or replaces executables. Pushing a `vX.Y.Z` tag builds `orbshacker.exe` on GitHub Actions and attaches it, with a SHA-256 checksum, to a release. Update by downloading a new release yourself.

To build locally: `pip install -r requirements.txt pyinstaller` then `python build.py`.

<br/>

## Legal Notice

**Educational purposes only. No commercial use.**

This tool is provided strictly for educational and research purposes to study how Discord's game detection system works and to explore process manipulation techniques. Commercial use, distribution, or sale is strictly prohibited.

Users are solely responsible for compliance with all applicable laws, Discord's Terms of Service, and any other relevant agreements. The developers do not condone misuse and are not responsible for any consequences resulting from use of this software. No warranties or guarantees are provided. Use at your own risk.

Misuse of this tool may violate Discord's Terms of Service.

<br/>

## License

GPL v3. Attribution required. Modified versions must also be GPL v3. Source code must be provided with any distribution. Commercial use is strictly prohibited. See [LICENSE](./LICENSE) for full terms.

<br/>

<div align="center">

made with questionable life choices by **Strykey**

<br/>

[![GitHub stars](https://img.shields.io/github/stars/DanielPires2000/orbshacker?style=for-the-badge&color=4ade80&labelColor=1a1a1a)](https://github.com/DanielPires2000/orbshacker/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/DanielPires2000/orbshacker?style=for-the-badge&color=4ade80&labelColor=1a1a1a)](https://github.com/DanielPires2000/orbshacker/network)

<br/>

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:4ade80,40:0d1f0d,100:0a0a0a&height=120&section=footer" width="100%"/>

</div>
