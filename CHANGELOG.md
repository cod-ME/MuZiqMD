# What's new in MuZiqMD

## 3.0.1
- Computers: Install and Update in Browse plugins did nothing; they now install from the catalogue. The same mistake also stopped plugins' own buttons in Settings → Plugins (Open and the plugin's tools) and plugins' entries in a song's menu from working when clicked.
- Android: Browse plugins fits the screen again. Upright it was cut off on the right, and sideways it flashed and was gone once the list of plugins came in (a plugin with a long description made the window wider than the screen). Long descriptions now wrap, showing four lines at most.
- Browse plugins no longer shows "Update all (0)" when nothing needs updating.

## 3.0.0
- Plugins: add to MuZiqMD or change it, on computers and on Android. A plugin can bring a streaming service to search and play from, a look with its own colours, font and icons, pages of its own, actions in songs' menus, a way to sync playlists, and anything else: it can reach every part of the app. Settings → Plugins adds one from a .muzplugin file or from the plugin catalogue (with Install and Update), turns plugins on and off, and shows their settings. Before a plugin is installed, MuZiqMD shows what it says it does and uses, and warns that plugins can do anything MuZiqMD can: install only plugins you trust.
- A plugin that goes wrong says so in Settings → Plugins (What went wrong has the details) and MuZiqMD carries on; one that was starting when MuZiqMD closed unexpectedly is turned off the next time. On computers, safe mode starts no plugins.
- Hello, a test plugin, shows each kind of thing a plugin can add: a page, a song-menu action, settings, a look (Hello Mint) and three test tones to play. The plugin guide (docs/plugins.md) is for people writing plugins: Python on computers, JavaScript on Android, looks in a few lines of JSON.
- Update by itself (Settings → About, off unless you turn it on): new versions download in the background. On a computer the new version goes in when you close MuZiqMD (or at once with Restart now); on Android it's installed when nothing is playing and MuZiqMD is out of sight, and Android asks you once the first time. Plugins from the catalogue update too. Not when F-Droid brings the updates.
- Songs from plugins get lyrics from the lyrics websites, like your own songs.
- Fixed: after changing the look, playing or pausing could log errors from parts of the window that had been rebuilt (the full-screen lyrics' play button, the player bar's like button).

## 2.8.0
- Updates: when MuZiqMD starts and there's a newer version, it says so and offers to update (Update downloads and installs it; Not now asks again next time). Otherwise it says nothing. Turn it off in Settings → About. On Android it doesn't ask when F-Droid installed MuZiqMD: F-Droid brings the updates.
- Android: the song's cover is now the background of both home-screen widgets, softened and darkened a little so the title and the buttons stay easy to read.
- Playing on another device: likes and ratings stay with the song on the device it comes from. The device that's playing shows that device's like and rating, and liking or rating the song there saves it on the device the music comes from (before, it was lost). A change on the device the music comes from shows on the other at once.
- Lowering the music when someone talks follows your microphone: plug in or unplug a headset, or pick another microphone in your system's sound settings, and MuZiqMD carries on with the new one by itself. Before, it kept listening to the old one until you turned the setting off and on. Desktop and Android.
- Android: the controls on Now playing always stay on the screen. A long title takes two lines at most (in smaller letters; the whole title is in Details), the artist and the album one line each, and on smaller screens or with a bigger display size the cover makes room.

## 2.7.1
- Android: fixed MuZiqMD crashing when another device started or resumed music on the phone while MuZiqMD wasn't on screen. Android (since version 12) doesn't let an app start playing by itself from the background. The phone now stays ready the whole time it plays for another device, paused included; if Android still says no, the music waits on the phone with "Tap play to start" in its notification, and the other device tells you to open MuZiqMD there. Music that pauses for a phone call is also kept ready to carry on afterwards.
- Playing on another device: whoever acted last is in charge, so the two devices no longer lose track of each other. Pick your own music on the device that's playing, and the device the music came from stops too ("… is playing its own music") and keeps its place; press Play there to take the other device back, from where it was. Before, it couldn't until the app on the other device was closed and opened again.
- The device that's playing for another gets its own music back (paused) when the other one goes away (closed, asleep, off the network) and the song has finished, and on Android when you swipe away its notification.
- The waveform: the device playing for another now shows the song's waveform in its seek bar (sent by the device the song comes from), and the device the music comes from no longer runs ahead while the other one is still loading the song.

## 2.7.0
- Lower the music when someone talks to you: this never worked before, on any device (the microphone only counted while another app was recording). MuZiqMD now listens for voices while music plays, measures how loud they are, and turns the music down until they stop. Nothing is recorded. On Android it's new too: it explains what the microphone is for and that it uses more battery before it starts. Works best with headphones; with speakers, a voice has to be louder than the music.
- A threshold slider for automatic volume: set how loud a voice (and on the desktop, another app) has to be before the music goes down. The slider shows the level live, so you can set it while someone talks.
- Android: Next and Previous in the app work on every phone. They now go through the same path as the notification's and the widget's buttons, and on a phone playing for another device they skip on that device instead of pausing.
- Android: a tap on the top edge of the player bar's buttons no longer moves through the song.
- Windows: the download no longer looks like a virus to Windows Defender. MuZiqMD.exe is now one program (no launcher starting another program), and the zip no longer holds a compressed download cache that had got in by mistake, which also makes it about half the size.
- Windows: updates no longer run a helper script: MuZiqMD puts the new version in place itself, then opens again.
- Android: installed from F-Droid, MuZiqMD is updated by F-Droid (About says so).

## 2.6.1
- Windows: fixed MuZiqMD closing by itself a minute or two after it starts when automatic volume is on. The crash reports showed the cause: the Windows sound objects that automatic volume uses to listen to other apps could be cleaned up by another part of the app (while it scanned your library or drew a waveform), which Windows doesn't allow. They're now always let go of by automatic volume itself.
- Linux: finding your other devices works with a VPN on (Mullvad, WireGuard and others, when the VPN allows local network sharing). The search now goes out on your Wi-Fi or Ethernet network instead of into the VPN tunnel.

## 2.6.0
- Your devices: paired devices on the same network now stay connected, shown by a green button with the device's name on the player bar (Now playing on Android). Sync now sits right next to it. Pairing from either device pairs both, and the phone accepts connections too, so phones and computers can pair with each other in any direction.
- Play on another device: pick one of your connected devices from the player bar's Play on button and the music plays there, from this device's library, without the other device needing the files. This device stays the remote: play, pause, seek, skip and volume; the other device's own Next and Previous buttons skip too.
- Play on a TV or speaker: the same button finds DLNA TVs and speakers and Chromecasts on your network and plays there.
- Android: a Previous button on the player bar.
- Android: page changes are smoother. The pages behind the bottom tabs are prepared while the phone is idle, pages you've visited stay ready (styles and layout included), and the app does much less work on each tap.
- Windows: fixes for the app crashing at start-up. It starts correctly however it's launched, and the Windows audio code behind automatic volume is safer. If MuZiqMD still crashes twice while starting, it opens in safe mode (automatic volume, the visualiser, sync and scanning off) so you can get in.
- Crash reports: when MuZiqMD crashes, a report is saved: on the desktop with what every part of the app was doing, on Android including crashes in native code and "not responding". Settings → About → Crash reports shows them, ready to copy into a bug report, and the app tells you after a crash.
- About shows the project's GitHub page next to the author, and Check for updates. It finds the newest release, downloads it into your Downloads folder and installs it: on Windows over the folder MuZiqMD runs from, on Linux for per-user installs (install.sh), and on Android through the system installer once you allow MuZiqMD to install apps. Otherwise it tells you where the download is, to install it yourself.

## 2.5.0
- Podcasts and audiobooks move on to the next unplayed episode by themselves with the phone locked or the app in the background, and "next" skips episodes you've already finished.
- Android: the side panel stays open while songs are being analysed.
- Android: pages open much faster, and the pages you go back and forth between come back instantly where you left them.
- Android: the waveform seek bar is ready straight away when you come back to the app after the song changed.
- Android: the thin progress line above the player bar can be dragged to seek; it grows while you hold it and shows the time.
- Settings show one part at a time (Library, Look, Playback, Shuffle, Online, Sync, Money saved, About) instead of one long page.
- Desktop: automatic volume no longer turns the music down when nothing else is playing. It ignores sound-effects apps and loopbacks that carry MuZiqMD's own music, and clicks and pops; the microphone is now off unless you turn it on.
- Uses less memory: covers are kept by size rather than number, pages you haven't visited lately are let go, and memory is handed back while the window is hidden. Android shows small copies of covers in lists and grids.
- Playlists sync more reliably: a song in a playlist is found on your other devices even when its tags or file name differ a little there.
- Listening: total time in minutes as well as hours, a custom time frame (pick any two days), how you compare with an average listener (with the studies it comes from), and what your listening says about you.
- The desktop app shows up as "MuZiqMD" in task managers and process lists instead of python3 / Python.
- A change log, here in About.
- Finished podcast episodes and audiobook chapters have a tick.
- Pick a lyrics source for a song from its right-click menu; MuZiqMD remembers it for that song.
- Desktop: the button that maximises the visualiser (everything but the player bar) is back.

## 2.4.0
- Android: lyrics on Now playing no longer run into the visualiser.
- Android: starting a podcast from the widget and then opening the app shows what's playing.
- Desktop: lyrics sources can be put in order, switched off, and you can add your own (a folder or a web address) with the + button.
- Much lighter on every system: the desktop app uses almost no CPU when idle or paused and about a third of what it did while playing; the terminal player and the Android app likewise. Android buttons respond at once and the battery lasts longer.

## 2.3.0
- The player bar opens at its normal size, and sound follows the system's default output when it changes.
- Lyrics and Up next tabs no longer get squeezed; the bar has an Up next button.
- Android: a home-screen widget with a seek bar.
- SmartDJ can analyse your songs (tempo, key, melody), and the results sync between devices.
- Artists that aren't in your library can be looked up.
- Podcast subscriptions and progress sync; downloads go to a folder you choose and aren't downloaded twice.
- Listening stats are split into music, podcasts and audiobooks, each with its own top lists.
- Background work stops when you close the app; sync explains when a device can't be reached.

## 2.2.0
- Now playing is the home screen on Android; drag the player bar up to open it.
- Sections can be minimised to a small tab and filled to the whole window.
- Half-star ratings, deletable moods, editable bottom tabs, a "+" for folders, a visualiser strip on the player bar, chapters, hold-to-seek, a waveform seek bar, video covers and more.
- The terminal player is called MuZiqMD-TUI and has a keyboard shortcuts screen.

## 2.1.0
- Resizable sections, a landscape layout, interface scaling and more themes; a rearrangeable sidebar.
- The terminal player (ncmpcpp style), audio from video files, automatic volume, a visualiser, audiobooks with resume, BPM scanning, mouse-wheel seeking and seek buttons.
- SmartDJ stations by tempo, melody and lyrics; drag folders in to add them.

## 2.0.0
- Renamed MuZiqMD, with the willow logo; a native Qt app for Linux and Windows and a native Android app.
- Themes, folders, editing song details, lyrics, SmartDJ, a home-screen widget, cover and lyrics downloads, sleep timer, crossfade, equaliser, shuffle styles, moods, podcasts and a command line.

## 1.0 ("Riffle")
- The first version: a local music player that sorts your songs by artist, album, year and genre, with true shuffle, play statistics, money saved, lyrics, a recursive folder scan, a Linux app, an Android app and sync between them.
