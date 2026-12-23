# MuZiqMD user guide

Everything MuZiqMD does, in one place. For downloads and a quick overview, see the [README](../README.md).

## Everything it does

- **Home:** the app opens on Now playing. On Android the back button steps back to your section, then to Now playing, then leaves the app (menus, dialogs and full-screen views close first).
- **Layout:** the sidebar, the page and the lyrics panel can be resized by dragging their borders, and hidden or shown again with the small buttons or tabs at their edge.
  - Drag a border past 85% of the window (you can change this in Settings → Look) and that section fills it; the others shrink and hide when they run out of room.
  - The player keeps its size and is always there when the app opens (hiding it, Ctrl+J, lasts until you show it or restart). On the desktop its maximise button (Ctrl+M) fills the window with a big visualiser above the controls; then the line between them can be dragged, and dragging the top back down to the normal height puts everything back. On Android, drag the player up and it grows into Now playing.
  - Lyrics sit beside the page (desktop, and tablets), stepping aside on Now playing and in narrow windows; full-screen lyrics are one click away.
  - The layout also adapts by itself: small windows hide the sidebar, and landscape phones get an icon rail.
  - Back and forward buttons. The order of the sidebar sections, and of Android's bottom tabs, can be changed (right-click or hold one).
  - The desktop app scales with your screen's DPI and has its own size setting (Ctrl + and Ctrl −). Every window and dialog follows the theme. The font is Fira Code.
- **Library:** add a folder (the + on Folders, or drag it onto the window), and everything inside it — subfolders included — is scanned.
  - The sound of video files (mkv, mp4, avi, webm…) can be played too, with their embedded cover (or a frame from the video) as artwork.
  - Files with chapters (videos, audiobooks, podcasts: mkv, mp4/m4b, mp3) show the current chapter, marks on the seek bar and a chapter list.
  - Opening songs or folders with MuZiqMD from your file manager plays them.
  - Rate songs with half stars, right in the song lists (add the Rating column).
  - Browse by album, artist, genre, mood, year, decade, composer or format, or filter with a query, e.g.
    `artist:radiohead year:1995-2000 -genre:live plays:>5 added:<30d is:fav mood:calm|happy`.
  - Sort and group by any field, choose your columns, and save filters as smart playlists.
- **Folders:** a tree of your music folders sits in the sidebar, under your playlists.
- **Edit info:** change every field of a song or a whole album, including mood and the cover.
  - Edits are stored by MuZiqMD and synced to your other devices; the music files aren't modified.
- **Moods:** read from the tags when present, otherwise looked up online (MusicBrainz, or Last.fm with your own key). There are 33 built in; remove the ones you don't want and add your own.
- **Album art and lyrics:** missing ones are downloaded automatically (iTunes and Deezer for art, LRCLIB for lyrics).
  - Lyrics sources are tried in this order: embedded tags, an `.lrc` file next to the song, LRCLIB, Musixmatch (with your API key), then AZLyrics.
  - On the desktop you can change that order (drag a source, or use its arrows, in Settings → Online), switch sources off, and add your own with **+**: a folder of `.lrc` / `.txt` files (matched by "Artist - Title", "Title" or "Artist/Title"), or a website whose address has `{artist}` and `{title}` in it (plain text, JSON or a web page).
  - Pick a source for one song from its right-click menu (Lyrics from); it's tried first for that song from then on.
  - Time-synced lyrics scroll by themselves with the current line a quarter of the way down, and can fill the whole window (F11 for the whole screen).
- **Playback:**
  - Gapless by default; MP3 encoder delay and padding are trimmed exactly.
  - Optional crossfade of 1–12 s, never used between consecutive tracks of one album.
  - 10-band equalizer with presets.
  - Sleep timer: after a set time (with a fade-out), at the end of the song, or at the end of the queue.
  - The seek bar shows the whole song's waveform. It scrubs while you drag it, every notch of the mouse wheel counts, and the seek buttons beside previous/next keep going (faster and faster) while you hold them.
  - Arrow keys: over the player they seek (←/→) and change the volume (↑/↓); elsewhere they move around the page.
  - Automatic volume (optional): the music gets quieter while other apps make sound. Sound-effects apps and loopbacks that carry MuZiqMD's own music don't count; the line on the slider below sets how loud another app has to be (the bar shows the loudest one right now).
  - Someone talking to you (optional, desktop and Android): MuZiqMD listens to the microphone while music plays, measures how loud voices are around you and turns the music down until they stop. Nothing is recorded. Set the line on its slider just under where the bar gets to when someone talks to you normally; the white mark is the loudest moment. It works best with headphones: with speakers the microphone hears the music too, so a voice has to be louder than it. On Android, Android shows the microphone dot while it listens, it uses more battery, and it only listens while music plays.
  - Sound always goes to the system's default output, and follows it when that changes (headphones plugged in, a Bluetooth speaker connected), carrying on mid-song.
  - Up next: the button beside Lyrics on the player opens the coming songs (Ctrl+U on the desktop): play one, reorder, take songs out.
  - A visualiser (optional): a strip on top of the player, a bigger one on Now playing, and full screen (double-click it).
- **Shuffle:**
  - True shuffle plays every song once, in an order from the system's cryptographic random generator.
  - Shuffle styles are sliders and rules for how often artists, albums, genres, moods and decades come back, whether they're spread apart or kept together, and minimum gaps between the same artist or album.
  - Styles can also favour or avoid favourites, ratings, play counts, recently played songs, new additions and songs you skip, and can leave songs out entirely.
  - Other options: smooth tempo changes and whole-album shuffle.
- **SmartDJ:** endless stations of similar music from your own library, based on genre, mood, related artists (Deezer), songs you play together, era and tempo.
  - "Match by" stations pick songs with the same tempo, a similar melody (key and harmony), or similar lyrics.
  - "Analyse songs" (on the SmartDJ page, or Settings → Library) works out every song's BPM, key and melody. The results sync, so a song analysed on one device doesn't need it again on another.
  - Related artists you don't have yet are buttons: click one to look them up (the web, YouTube, Bandcamp, Last.fm, Deezer) or search your library.
- **Podcasts and audiobooks:**
  - Search and subscribe to podcasts (subscriptions sync); stream or download episodes. A downloaded episode shows a tick and isn't downloaded again; a download in progress shows its progress and stops with a tap.
  - Choose where episodes are downloaded (Settings → Playback on the desktop, Settings → Playback → Podcasts on Android). They stay out of your songs even inside a music folder.
  - Closing the app stops every download and background job (on Android: swiping it away; music you're playing carries on from the notification).
  - Audiobooks have their own section: each folder of chapters is a book, with a "Continue" row.
  - Change the speed, and (optionally) pick up where you left off on any device.
- **Listening stats**, kept apart for music, podcasts and audiobooks:
  - Music: most played songs, artists, albums, genres, moods and decades, and how much you've saved compared with a streaming subscription.
  - Podcasts: shows, hosts and episodes, time listened and episodes finished.
  - Audiobooks: books, authors, genres and chapters.
  - For each: time in hours and minutes, your most active hour and weekday, a heatmap, month by month and streaks, for the last 7 days up to all time, or any two days you pick.
  - How you compare with an average listener (IFPI, Edison Research, Spotify skip data, the Audio Publishers Association — each figure says where it's from), and what your listening says about you: night owl, album listener, explorer and so on, with the numbers behind each.
- **Light on your computer and battery:** nothing runs while nothing plays: no CPU at all when idle or paused. While playing, animations and timers run only while you can see them. On Android the visualiser lets go of the audio when you leave the app, and with the screen off the player wakes once a second and the widget isn't redrawn.
- **Themes:** Dark, Pitch black (AMOLED) and Light, each with six accent colours or your own custom colour. The willow-and-notes logo follows the accent.
- **Sync:**
  - Play history, favourites, ratings, playlists, edits, moods, shuffle styles, podcast subscriptions and progress, and song analysis are shared over your home network.
  - Every device (phones too) runs a small server on your local network. Pair two devices once with the 6-digit code one of them shows in Settings → Sync; pairing either way pairs both.
  - If a device got a new address from the router, it's found again on the network and the new address is remembered.
  - Each device keeps an append-only log, so syncs never conflict.
  - Sync automatically (when the app opens, then every 15 minutes), or only when you press **Sync now**.
- **Your devices, connected:** while paired devices are on the same network with MuZiqMD open, they say hello to each other every few seconds and show as connected — a green button with the device's name on the player bar (on the phone, on Now playing). **Sync now** sits next to it.
- **Play on another device:** the **Play on** button on the player bar (cast icon) lists this device, your connected devices, and TVs and speakers.
  - Pick one of your devices and the music plays there, streamed from this device: the other device doesn't need the files. This device keeps the queue and stays the remote — play, pause, seek, skip, volume; the other device shows "Playing for …" with the song's waveform, and its own Next and Previous skip your queue. Choose this device again to bring the music back.
  - Whoever acted last is in charge. Pick your own music on the device that's playing, and it stops playing for the other one, which pauses too ("… is playing its own music") and keeps its place. Press Play on the device the music came from and it takes the other device back, from where it was; when it lets go, the other device gets its own music back, paused. If the device the music comes from goes away (closed, asleep, off the network), the other one finishes the song and then gets its own music back. On a phone, swiping away MuZiqMD's notification also stops it playing for another device.
  - Android doesn't let an app start playing by itself while it isn't on screen. A phone that's playing for another device stays ready (paused too), but if Android still says no, the music waits on the phone with "Tap play to start" in its notification, and the other device tells you so.
  - **TVs and speakers:** DLNA (UPnP) renderers and Chromecasts (and TVs and speakers with Chromecast built in) on your network are found and can play your music, with the title, artist and cover on screen. Some TVs only play some formats (MP3, AAC and FLAC are the safest).
  - While playing elsewhere, the phone keeps going with the screen off and moves on to the next song by itself.
- **Updates:** each time MuZiqMD starts it asks GitHub whether there's a newer version, and only if there is, says so and offers to update (**Update** downloads and installs it as below; **Not now** asks again next time). Turn it off in Settings → About. Installed from F-Droid, it doesn't ask: F-Droid brings the updates. Settings → About → **Check for updates** looks for the newest release on GitHub. It downloads it into your Downloads folder and installs it: on Windows over the folder MuZiqMD runs from (MuZiqMD closes and starts again), on Linux for per-user installs (it runs the new `install.sh`), on Android through the system installer (allow MuZiqMD to install apps when Android asks). For other installs — a package manager, the PKGBUILD — it tells you where the download is.
  - **Update by itself** (Settings → About; off unless you turn it on): new versions download in the background instead of asking. On a computer the new version is put in place when you close MuZiqMD and used from the next start (or right away with **Restart now** on the message that says it's ready). On Android it's installed when nothing is playing and MuZiqMD is out of sight; the first time, Android asks you once (a notification to tap), and after that it happens by itself. Where MuZiqMD can't replace itself (a package manager installed it, or F-Droid brings its updates), it asks or says nothing as before. Plugins from the catalogue update too.
- **Plugins:** they add to MuZiqMD or change it — a streaming service, a look, a page, a way to sync playlists, a video player — on computers and on Android. Settings → **Plugins**:
  - **Add from file** installs a `.muzplugin`; **Browse plugins** shows the [plugin catalogue](https://github.com/cod-ME/MuZiqMD-plugins) (or another one: its address is at the bottom of the page), with *Install* and *Update*. A plugin from the catalogue is installed only if the file matches the catalogue's checksum.
  - Before a plugin is installed, MuZiqMD shows its name, version, author, what it says it does and uses, and asks. A plugin can do anything MuZiqMD can (your files, your music, the internet), so install only plugins you trust.
  - Each plugin has a switch to turn it on and off, its settings, any buttons it adds, and **Remove** (which also removes its settings and data). Its pages and sources appear in the sidebar (on phones, under More), its actions in songs' menus, its looks in Settings → Look.
  - A plugin that goes wrong says so in its row (**What went wrong** has the details, to send to its author); MuZiqMD carries on. One that was starting when MuZiqMD closed unexpectedly is turned off the next time. On the desktop, safe mode starts no plugins.
  - Plugins for the terminal player say so; it starts those too.
  - The **Hello** plugin (in the catalogue, and `examples/plugins/hello`) is a test: a page, a song-menu action, settings, a look (Hello Mint) and three test tones to play. Writing your own: [plugins.md](plugins.md).
- **Crash reports:** if MuZiqMD crashes, a report is saved with what the app was doing (on Android, native crashes and "not responding" too). Settings → About → Crash reports shows them, ready to copy into a bug report. On the desktop, if it crashes twice while starting, it opens in safe mode.

## Terminal: MuZiqMD-TUI (`muziqmd-tui`)

Run `muziqmd-tui` with no arguments for MuZiqMD-TUI, a full-screen terminal player in the style of ncmpcpp: queue, browse, search, a three-column library, playlists, synced lyrics, a tag editor, a visualiser and SmartDJ. Screen 0 lists every keyboard shortcut (`?` shows them over any screen).

The CLI uses the same library, history and audio engine as the desktop app, and the two can run at the same time. It also has plain commands:

```
muziqmd-tui scan --add ~/Music
muziqmd-tui ls genre:jazz year:1950-1965 --sort year
muziqmd-tui ls --group mood
muziqmd-tui play -s mood:calm --style "Balanced mix"     # space pause · n/p · ←/→ seek · q quit
muziqmd-tui play --dj artist:"nina simone"
muziqmd-tui stats --range 90d --kind podcasts       # music (default), podcasts or books
muziqmd-tui stats --from 2026-06-01 --to 2026-08-31  # your own time frame
muziqmd-tui lyrics paper satellites
muziqmd-tui edit album:"blue train" --set mood=Smooth --yes
muziqmd-tui podcasts search history
muziqmd-tui sync --peer 192.168.1.20 --code 123456
muziqmd-tui analyse --lyrics          # BPM, key and lyrics index for SmartDJ
```

## Where things are kept

| | Linux | Windows | Android |
|---|---|---|---|
| Settings, history, playlists, lyrics/art cache | `~/.config/muziqmd` | `%APPDATA%\MuZiqMD` | app storage |
| Downloaded podcast episodes | `~/.local/share/muziqmd` | `%LOCALAPPDATA%\MuZiqMD` | app's external files folder |
| Crash reports and the log | `~/.config/muziqmd/logs`, `…/crash` | `%APPDATA%\MuZiqMD\logs`, `…\crash` | app storage (Settings → About → Crash reports) |
| Updates you download | your Downloads folder | your Downloads folder | Download |
| Plugins, and what they keep | `~/.local/share/muziqmd/plugins`, `…/plugin-data` | `%LOCALAPPDATA%\MuZiqMD\plugins`, `…\plugin-data` | app storage |
| Automatic updates (until they're installed) | your Downloads folder | your Downloads folder | app storage |

## Network ports

| Port | What for |
|---|---|
| TCP 47800 | sync, your devices saying hello, and streaming to the device or TV you play on (local network only; pairing code needed, except for the per-song addresses given to a TV) |
| UDP 47801 | finding your devices on the network |
| UDP 1900, 5353 (outgoing) | finding DLNA TVs (SSDP) and Chromecasts (mDNS) |
