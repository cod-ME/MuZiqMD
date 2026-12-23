<p align="center">
  <img src="docs/images/logo.png" width="96" alt="MuZiqMD logo: a willow tree with music notes">
</p>

<h1 align="center">MuZiqMD</h1>

<p align="center">
  A music player for the music you own — on Linux, Windows and Android — with your listening history kept in sync between your devices.
</p>

<p align="center">
  <a href="LICENSE"><img alt="Licence: GPL-3.0" src="https://img.shields.io/badge/licence-GPL--3.0-blue"></a>
  <img alt="Platforms: Linux, Windows, Android" src="https://img.shields.io/badge/platforms-Linux%20%7C%20Windows%20%7C%20Android-informational">
  <a href="https://github.com/cod-ME/MuZiqMD/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/cod-ME/MuZiqMD"></a>
</p>

<p align="center">
  <img src="docs/images/desktop-now.png" width="68%" alt="MuZiqMD on the desktop: Now playing with synced lyrics">
  &nbsp;
  <img src="docs/images/phone-now.png" width="23%" alt="MuZiqMD on Android: Now playing">
</p>

MuZiqMD plays the files on your own disk: no account, no streaming, no ads. Point it at your music folders and it
sorts everything by artist, album, genre, mood and year, finds missing covers and lyrics, and keeps track of what you
listen to. Your phone and your computers share that history over your home network — and one device can play its music
on another, or on your TV.

**MuZiqMD is free and open source software**, released under the [GNU General Public License v3.0](LICENSE).
Author: **CodME**.

---

## Download

Get the newest version from the [Releases page](https://github.com/cod-ME/MuZiqMD/releases/latest).

| Your system | Download | Install |
|---|---|---|
| **Windows 10 / 11** (64-bit) | `MuZiqMD-<version>-windows-x64.zip` | Unzip anywhere and run `MuZiqMD.exe`. Python and Qt are included. Windows may say the publisher is unknown the first time: "More info", "Run anyway". |
| **Linux** (any distribution) | `MuZiqMD-<version>-linux.tar.gz` | Unpack and run `./install.sh` — installs for your user, no root needed. |
| **Arch Linux** | `MuZiqMD-<version>-linux.tar.gz` + `PKGBUILD` | Put both in one folder and run `makepkg -si`. |
| **Android 7+** | `MuZiqMD-<version>.apk` | Open it on your phone and allow installing from this source. (On its way to F-Droid too: the APK there is this same file, signed by the same key, so you can switch between them.) |

Already have it? MuZiqMD tells you when it starts if there's a new version (Settings → About turns that off), and
**Settings → About → Check for updates** downloads the new version into your Downloads folder and installs it for you
(Windows, per-user Linux installs and Android). Or turn on **Update by itself** (Settings → About; off unless you turn
it on): new versions download in the background and go in when MuZiqMD closes (computers) or when nothing is playing
and it's out of sight (Android, which asks you once). Installed from F-Droid, F-Droid brings the updates.

<details>
<summary>Linux: what it needs</summary>

Python 3.10 or newer with PySide6, PyAV, numpy and mutagen. On Arch:

```sh
sudo pacman -S --needed pyside6 python-av python-numpy python-mutagen python-gobject
```

On Debian / Ubuntu:

```sh
sudo apt install python3-pyside6.qtwidgets python3-pyside6.qtmultimedia python3-pyside6.qtsvg python3-av python3-numpy python3-mutagen
```

`python-gobject` is optional: it lets media keys, `playerctl` and status bars such as waybar control MuZiqMD. If the
packages are missing, `install.sh` offers to set up a private Python environment instead.
</details>

---

## Features

### 🎵 Your library, organised

<img src="docs/images/desktop-browse.png" width="100%" alt="Browsing albums">

- Add a folder (or drag it onto the window) and everything inside it is found, subfolders included.
- Browse by **album, artist, genre, mood, year, decade, composer or format**, or type a filter like
  `artist:radiohead year:1995-2000 plays:>5 mood:calm|happy` — and save it as a smart playlist.
- **Edit any song or album** — title, artist, cover, mood — without touching your files; edits sync to your other devices.
- Missing **album art, lyrics and moods** are looked up online (iTunes, Deezer, LRCLIB, MusicBrainz).
- Plays the sound of video files too, shows chapters in audiobooks and long mixes, and rates songs with half stars.

### ▶️ Playback that sounds right

- **Gapless** playback, with exact MP3 encoder-delay trimming. Optional **crossfade** that never splits an album.
- **10-band equaliser** with presets, **sleep timer** with a fade-out, a **waveform seek bar**, and a **visualiser**.
- **True shuffle** that plays every song once — or **shuffle styles** that spread artists and albums apart, favour your
  favourites or avoid what you skip.
- **Automatic volume** (optional): the music gets quieter while other apps make sound and, if you turn it on, when
  someone talks to you (it listens to the microphone while music plays; nothing is recorded). A slider sets how loud
  a voice has to be, with the level shown live.

### 🎤 Lyrics

<img src="docs/images/desktop-lyrics.png" width="100%" alt="Full-screen synced lyrics">

Time-synced lyrics scroll with the song, beside the page or full screen. They come from the song's tags, an `.lrc`
file next to it, LRCLIB, Musixmatch or AZLyrics — and on the desktop you can reorder the sources or add your own.

### 📊 Listening stats

<img src="docs/images/desktop-stats.png" width="100%" alt="Listening stats">

Your most played songs, artists, albums, genres and moods; when you listen (hour by hour, day by day); streaks; how
much you've saved compared with a streaming subscription; how you compare with the average listener, and what your
listening says about you. Music, podcasts and audiobooks each get their own.

### 📻 SmartDJ, podcasts and audiobooks

<img src="docs/images/desktop-smartdj.png" width="49%" alt="SmartDJ stations"> <img src="docs/images/desktop-podcasts.png" width="49%" alt="Podcasts">

- **SmartDJ** makes endless stations from your own library: by genre, mood, related artists, era, or by matching a
  song's tempo, melody or lyrics.
- **Podcasts**: search, subscribe, stream or download episodes; finished ones get a tick.
- **Audiobooks**: each folder of chapters is a book, and you carry on where you stopped — on any device.

### 📱🖥️ Your devices, together

<img src="docs/images/desktop-devices.png" width="100%" alt="The player bar playing on a TV, with the Play on menu and a connected phone">

- **Sync**: plays, favourites, ratings, playlists, edits, moods, podcast subscriptions and progress are shared between
  your phone and computers over your home network. Pair once with a 6-digit code.
- **Connected**: while your devices are on the same Wi-Fi, a green button on the player shows which ones are there,
  with **Sync now** right beside it.
- **Play on another device**: control the music from one device while it plays on another — your phone as the remote,
  your computer's speakers as the sound. The other device doesn't need the files.
- **Play on your TV**: send the music to a **Chromecast** or a **DLNA** TV or speaker from the player bar.

### 🤖 The Android app

<p>
  <img src="docs/images/phone-now.png" width="30%" alt="Now playing on Android">
  <img src="docs/images/phone-albums.png" width="30%" alt="Albums on Android">
  <img src="docs/images/phone-playon.png" width="30%" alt="Play on: this phone, your devices, TVs and speakers">
</p>

A native player that keeps going with the screen off, with lock-screen and notification controls, two home-screen
widgets, and the same library, stats, lyrics, SmartDJ and podcasts as the desktop.

### 🧩 Plugins

Plugins add to MuZiqMD or change it: streaming services to search and play from, looks with their own colours, fonts
and icons, pages of their own, ways to sync playlists, a video player… **Settings → Plugins** adds one from a
`.muzplugin` file or from the [plugin catalogue](https://github.com/cod-ME/MuZiqMD-plugins), turns it on and off and
shows its settings. A plugin can do anything MuZiqMD can, so before one is installed MuZiqMD shows what it says it does
and uses, and asks: install only plugins you trust.

Writing one: computers in Python, Android in JavaScript, looks in a few lines of JSON. The
**[plugin guide](docs/plugins.md)** has it all, and `examples/plugins/hello` is a test plugin to start from.

### ⌨️ Also in the box

- **MuZiqMD-TUI** (`muziqmd-tui`): a full-screen terminal player in the style of ncmpcpp, plus plain commands
  (`muziqmd-tui ls genre:jazz`, `muziqmd-tui stats --range 90d`, `muziqmd-tui sync …`).
- **Themes**: Dark, Pitch black (AMOLED) and Light, with six accent colours or your own.
- **Light on your battery**: nothing runs while nothing plays.
- **Crash reports**: if something goes wrong, Settings → About → Crash reports has the details to attach to a bug report.

The full tour of every feature is in the **[user guide](docs/user-guide.md)**. What changed in each version:
[CHANGELOG.md](CHANGELOG.md) and the [release notes](docs/release-notes).

---

## Where your data lives

Nothing leaves your devices except the look-ups for covers, lyrics and moods (which you can switch off) and syncs
between your own devices.

| | Linux | Windows | Android |
|---|---|---|---|
| Settings, history, playlists, caches | `~/.config/muziqmd` | `%APPDATA%\MuZiqMD` | the app's storage |
| Downloaded podcast episodes | `~/.local/share/muziqmd` | `%LOCALAPPDATA%\MuZiqMD` | the app's files folder (or a folder you choose) |
| Plugins and their data | `~/.local/share/muziqmd/plugins`, `…/plugin-data` | `%LOCALAPPDATA%\MuZiqMD\plugins`, `…\plugin-data` | the app's files folder |

---

## Building from source

```sh
git clone https://github.com/cod-ME/MuZiqMD.git
cd MuZiqMD
./build.sh                      # everything it can, into dist/
./build.sh linux android        # or just some parts: linux, windows, android, source
```

Each part needs a few tools. `./build.sh` checks first: with no arguments it skips a part whose tools are missing
and tells you what to install; a part you name must build.

| Part | Needs | On Arch |
|---|---|---|
| `linux` | Python with PySide6 | `sudo pacman -S --needed pyside6` |
| `windows` (made on Linux) | zig, and Python's pip, pefile and zstandard | `sudo pacman -S --needed zig python-pip python-pefile python-zstandard` |
| `android` | JDK 21 and Python's cryptography; the Android SDK's build-tools 34.0.0 and platform 34 (or git and curl to fetch stand-ins) | `sudo pacman -S --needed jdk21-openjdk python-cryptography git curl` |
| `source` | zip | `sudo pacman -S --needed zip` |

The Windows build downloads a portable Python and the Windows versions of Qt and the other libraries, and
cross-compiles `MuZiqMD.exe` (Python under MuZiqMD's name) with zig. The package is plain files: one program, no
archives inside it.

The Android build uses the SDK's build-tools 34.0.0 and platform 34 when it finds them (`$ANDROID_HOME`, or install
them with F-Droid's `sdkmanager`: `pip install sdkmanager`, then
`ANDROID_HOME=~/android-sdk sdkmanager "build-tools;34.0.0" "platforms;android-34"`). Without them it downloads
`android.jar` and builds the older `dx` from source; that APK works the same. It signs the APK with
`android/muziqmd-release.p12`, or makes a new key there if there isn't one (an APK signed with another key won't
install over one signed with yours). For a release, `tools/android/release.sh` builds the APK exactly as F-Droid
will, so F-Droid can publish yours: see [packaging/fdroid/README.md](packaging/fdroid/README.md).

Run the desktop app without installing: `cd desktop && python3 -m muziqmd`

<details>
<summary>How the code is laid out</summary>

| Folder | What's in it |
|---|---|
| `desktop/muziqmd/core` | library, tags, history, stats, shuffle, SmartDJ, lyrics, podcasts, sync, devices and outputs (shared by the desktop app and the terminal player) |
| `desktop/muziqmd/audio` | the decoding / mixing engine and the player queue |
| `desktop/muziqmd/gui` | the desktop interface (PySide6) |
| `android/` | the Android app: native player, widgets, local server for sync and devices |
| `ui/` | the Android app's interface (HTML, CSS, JavaScript) |
| `packaging/`, `tools/` | Linux and F-Droid packaging, the Windows and Android builders |
| `fastlane/` | the Android app's store page (description, screenshots, what's new) for F-Droid |
| `desktop/tests`, `test/` | tests and a generator for a sample music library |
| `docs/` | user guide, release notes, images |
</details>

Tests: `cd desktop && python3 tests/player_test.py /tmp/muz-work /path/to/music` (see `desktop/tests` for the
others; `test/make_library.py` makes a small sample library).

---

## Contributing

Bug reports and ideas are welcome in [Issues](https://github.com/cod-ME/MuZiqMD/issues) — for a crash, attach the
report from Settings → About → Crash reports. Pull requests are welcome too; see [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

MuZiqMD is free software: you can redistribute it and/or modify it under the terms of the
**GNU General Public License as published by the Free Software Foundation, version 3 or (at your option) any later
version**. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; see [LICENSE](LICENSE).

MuZiqMD uses and includes other open source software — Qt (PySide6), FFmpeg (PyAV), numpy, mutagen, pulsectl, the Fira
Code font and the CPython runtime on Windows. Their licences are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
