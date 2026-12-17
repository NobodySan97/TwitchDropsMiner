# Twitch Drops Miner (NobodySan97 Fork)

<p align="left">
  <a href="https://github.com/NobodySan97/TwitchDropsMiner/releases">
    <img src="https://img.shields.io/github/downloads/NobodySan97/TwitchDropsMiner/total?logo=github&style=for-the-badge&color=2ea44f" alt="Total Downloads" />
  </a>
  <a href="https://github.com/NobodySan97/TwitchDropsMiner/releases">
    <img src="https://img.shields.io/github/v/release/NobodySan97/TwitchDropsMiner?include_prereleases&logo=github&style=for-the-badge&color=007ec6" alt="Latest Release" />
  </a>
  <a href="https://opensource.org/licenses/MIT">
    <img src="https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge" alt="License: MIT" />
  </a>
</p>

> [!NOTE]
> **This repository is an enhanced fork of [DevilXD/TwitchDropsMiner](https://github.com/DevilXD/TwitchDropsMiner).**  
> All core architecture, design, and original credit belongs to **[DevilXD](https://github.com/DevilXD)**.
>
> **Special attribution:** the HLS playlist HEAD mining solution (stream-less mining, no browser/video decoding) was researched and introduced by **[DevilXD](https://github.com/DevilXD)** (commits `f693b0c` & `378697a`).

This application AFK-mines timed Twitch drops without switching channels manually, claiming drops manually, or downloading stream video/audio.

### Fork highlights

- **Built-in auto-updater**: checks on startup and periodically (every hour), with in-app progress and restart.
- **Stream-less HLS mining**: lightweight HEAD requests to stream segments (~low overhead, no video decoding).
- **Reliable drop handling**: campaign/inventory discovery, live progress sync, and automatic claiming.
- **Stability fixes**: resilient HLS/watchdog behavior, 401 re-auth/session recovery, safer GUI/timer handling, and automatic `log.txt` rotation.
- **UI/UX**: refined light/dark themes and full 21-language coverage.

#### Update channels

The auto-updater follows the `dev-build` pre-release by default. Dev builds are identified by `.dev` in their version; a stable build (version without `.dev`, e.g. `16.0.0.<sha>`) follows the latest stable release instead. You can override this from **Settings → General → Update channel** (`Auto`, `Dev`, `Stable`); changes take effect after a restart. For testing, `TDM_UPDATE_CHANNEL=dev` or `TDM_UPDATE_CHANNEL=stable` takes precedence over the saved setting.

### Platform test status

| Feature | Windows | Linux (Ubuntu) |
|---|:---:|:---:|
| Login / OAuth | ✅ Working | ✅ Working |
| Session restore (`cookies.jar`) | ✅ Working | ✅ Working |
| Campaign discovery / inventory | ✅ Working | ✅ Working |
| Drop mining (HLS HEAD) | ✅ Working | ✅ Working |
| Progress sync / auto-claim | ✅ Working | ✅ Working |
| Auto-updater | ✅ Working | ✅ Working |
| Notifications / tray icon | ✅ Working | ✅ Working |
| Light / Dark theme | ✅ Working | ✅ Working |

> Tested/supported on Windows and Linux (Ubuntu). macOS build is available, but macOS CI packaging may be delayed by GitHub runner availability.

### How it works

Every few seconds, the app pretends to watch a stream by sending lightweight HEAD requests to playlist segments. This is enough to advance drops without downloading stream video/audio. A websocket connection keeps channel status (ONLINE/OFFLINE/viewers) up to date.

### Usage

- Download and unzip [the latest release](https://github.com/NobodySan97/TwitchDropsMiner/releases) (recommended: keep it in its own folder).
- Run it and log in with the in-app Twitch login.
- After login, the app fetches available campaigns/games. Add the games you want to the Priority List (Settings tab), then press `Reload`.
- To mine beyond your priority list, configure Priority Mode for the remaining games.
- Link your Twitch account on the [campaigns page](https://www.twitch.tv/drops/campaigns) to enable eligible games.

### Pictures

![Main](https://user-images.githubusercontent.com/4180725/164298155-c0880ad7-6423-4419-8d73-f3c053730a1b.png)
![Inventory](https://user-images.githubusercontent.com/4180725/164298315-81cae0d2-24a4-4822-a056-154fd763c284.png)
![Settings](https://user-images.githubusercontent.com/4180725/164298391-b13ad40d-3881-436c-8d4c-34e2bbe33a78.png)

### Notes

> [!WARNING]  
> Watching the same Twitch account in a browser/another client while the miner is running can cause false progress or stuck mining.

> [!CAUTION]  
> Persistent cookies are stored in `cookies.jar` (session/authorization data). Keep it safe.

> [!IMPORTANT]  
> A Twitch “New Login” email after connecting is normal. The miner identifies itself as Chrome during login.

> [!NOTE]  
> The remaining-time timer is an approximation: Twitch reports progress intermittently, and the app reconciles it when updates arrive.

> [!NOTE]  
> Running from source requires Python 3.10 or higher.

### Notes about the Windows build

- The Windows release is packaged with PyInstaller (`.exe`). Some AV engines may flag PyInstaller executables as false positives; if you don't trust the binary, run from source.
- Temporary runtime files use `%TEMP%`; persistent files are stored next to the executable.
- Autostart uses the current-user registry key (`HKCU`). If you move the app folder, toggle Autostart off/on.

### Notes about the Linux build

- Linux builds are provided as **AppImage** and **PyInstaller** (both portable).
- **AppImage is recommended** (if unsure). Functionality is the same.
- Choose the right arch: `x86_64` for Intel/AMD 64-bit, `aarch64` for ARM64.
- Requires a modern distro with `glibc >= 2.35` and a working display server.
- The Linux build is larger due to GTK/tray dependencies.

### Notes about the macOS build

- macOS is packaged as a `.app` bundle (PyInstaller) inside a ZIP.
- Unsigned app: macOS Gatekeeper may block first launch (“damaged / can’t be opened”).
  - Fix: in Terminal, run `xattr -cr "Twitch Drops Miner (by NobodySan97).app"` (or type `xattr -cr ` and drag the app into Terminal), then press Enter.
- Persistent files (`cookies.jar`, `settings.json`, `lock.file`, `cache/`) are stored inside: `Twitch Drops Miner (by NobodySan97).app/Contents/MacOS` (Right-click app → Show Package Contents).

### Support & issues

- Fork issues/build/updater issues: [NobodySan97/TwitchDropsMiner issues](https://github.com/NobodySan97/TwitchDropsMiner/issues)
- General troubleshooting: [upstream troubleshooting](https://github.com/DevilXD/TwitchDropsMiner/wiki/Troubleshooting)
- Original upstream: [DevilXD/TwitchDropsMiner](https://github.com/DevilXD/TwitchDropsMiner)
- Advanced/source setup: [upstream wiki](https://github.com/DevilXD/TwitchDropsMiner/wiki/Setting-up-the-environment,-building-and-running)

If you find the original application useful, consider supporting the original creator **DevilXD**:

<div align="center">

[![Buy me a coffee](https://i.imgur.com/cL95gzE.png)](https://www.buymeacoffee.com/DevilXD)
[![Support me on Patreon](https://i.imgur.com/Mdkb9jq.png)](https://www.patreon.com/bePatron?u=26937862)

</div>

### Project goals

Twitch Drops Miner (TDM) has been designed with a few simple goals in mind:

- Twitch Drops oriented.
- Easy to use (GUI, ready-to-run).
- Reliable as a background helper during normal PC use.
- Minimal attention required.
- Service-friendly (minimal Twitch interactions).

TDM is not intended for:

- Mining channel points / non-Twitch sites.
- Fully unattended/server-hosted 24/7 operation.
- Multiple accounts or campaigns not linked to the account.

This means features like headless/console-only mode, auto-restart on fatal errors, Docker/remote deployment, multi-account support, mining unlinked campaigns, or extra notification systems are unlikely to be added. For context: [#161](https://github.com/DevilXD/TwitchDropsMiner/issues/161), [#105](https://github.com/DevilXD/TwitchDropsMiner/issues/105), [#84](https://github.com/DevilXD/TwitchDropsMiner/issues/84)

### Credits

<!---
Note: The translations credits are sorted alphabetically, based on their English language name.
When adding a new entry, please ensure to insert it in the correct place.
Non-translations related credits should be added at the bottom instead.
--->

- @guihkx - For the CI script, CI maintenance, and everything related to Linux builds.
- @kWAYTV - For the implementation of the dark mode theme.
- @Bamboozul - For the entirety of the Arabic (العربية) translation.
- @Suz1e - For the entirety of the Chinese (简体中文) translation and revisions.
- @wwj010 - For the Chinese (简体中文) translation corrections and revisions.
- @zhangminghao1989 - For the Chinese (简体中文) translation corrections and revisions.
- @Ricky103403 - For the entirety of the Traditional Chinese (繁體中文) translation.
- @LusTerCsI - For the Traditional Chinese (繁體中文) translation corrections and revisions.
- @nwvh - For the entirety of the Czech (Čeština) translation.
- @Kjerne - For the entirety of the Danish (Dansk) translation.
- @roobini-gamer - For the entirety of the French (Français) translation.
- @Calvineries - For the French (Français) translation revisions.
- @ThisIsCyreX - For the entirety of the German (Deutsch) translation.
- @Eriza-Z - For the entirety of the Indonesian translation.
- @casungo - For the entirety of the Italian (Italiano) translation.
- @ShimadaNanaki - For the entirety of the Japanese (日本語) translation.
- @Patriot99 - For the Polish (Polski) translation and revisions (co-authored with @DevilXD).
- @zarigata - For the entirety of the Portuguese (Português) translation.
- @Sergo1217 - For the entirety of the Russian (Русский) translation.
- @kilroy98, @flamesv, and @4leri - For the Russian (Русский) translation corrections and revisions.
- @Shofuu - For the entirety of the Spanish (Español) translation and revisions.
- @Forero-0 = For the Spanish (Español) translation revisions.
- @alikdb - For the entirety of the Turkish (Türkçe) translation.
- @DogancanYr - For the Turkish (Türkçe) translation revisions.
- @Nollasko - For the entirety of the Ukrainian (Українська) translation and revisions.
- @kilroy98 - For the Ukrainian (Українська) translation corrections and revisions.
- @casungo - For README, icon and Python 3.13+ fixes.
- @dumbasPL - For macOS building instructions.
- @crocchetto - For the macOS port.

> [!NOTE]
> For a full list of changes, see the [Commits](https://github.com/NobodySan97/TwitchDropsMiner/commits/master) page.

### Disclaimer

This project comes with no guarantee or warranty. You are responsible for whatever happens from using this project. This is a personal project made for fun, with no affiliation to Twitch, provided as-is. No one is responsible for any damage or issues caused by it.

Twitch trademarks, logos, and related assets are the property of Twitch Interactive, Inc. or its affiliates. Any use in this repository is for identification or informational purposes only and does not imply endorsement or affiliation.

<!-- Working GIF: ![Working](https://user-images.githubusercontent.com/4180725/164298825-18fb5dca-9b48-4c3e-88ad-0cf0e11f0913.gif) -->
