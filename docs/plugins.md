# Writing MuZiqMD plugins

Plugins add to MuZiqMD or change it: a streaming service to search and play from, a look with its own
colours, font and icons, a page of its own, a way to sync playlists with somewhere else, a video player,
whatever you can think of. This guide is for people writing one. (To use plugins: **Settings → Plugins**.)

- [What a plugin is](#what-a-plugin-is)
- [Start from the Hello plugin](#start-from-the-hello-plugin)
- [plugin.json](#pluginjson)
- [A look, with no code](#a-look-with-no-code)
- [The computer part (Python)](#the-computer-part-python)
- [The Android part (JavaScript)](#the-android-part-javascript)
- [The API](#the-api)
- [Sources: songs from somewhere else](#sources-songs-from-somewhere-else)
- [When something goes wrong](#when-something-goes-wrong)
- [Publishing: the catalogue](#publishing-the-catalogue)
- [Ideas, and how they map onto the API](#ideas-and-how-they-map-onto-the-api)

## What a plugin is

A plugin is a `.muzplugin` file: a zip with `plugin.json` at the top (or inside one folder). It can have
a part for computers (Linux and Windows) written in **Python**, a part for **Android** written in
**JavaScript**, looks described in `plugin.json` that work on both, and any files it needs (pictures,
fonts, sounds, style sheets, more code).

```
hello.muzplugin
├── plugin.json          what it is (below)
├── icon.svg             its icon in Settings → Plugins (optional; .svg or .png)
├── desktop/main.py      the computer part: setup(app)
├── android/main.js      the Android part: export function setup(app)
└── assets/…             anything else it uses
```

**Plugins have full access.** A plugin runs inside MuZiqMD with everything MuZiqMD can do: your files,
your music and history, the internet, every part of the window. There's no sandbox, on purpose — that's
what lets a plugin change anything. So before installing one, MuZiqMD shows its name, author, what it
says it does and uses (`uses` in plugin.json), and warns: *install only plugins you trust*. Write
`uses` honestly; people decide on it.

MuZiqMD does guard against plugins that go wrong (see [When something goes wrong](#when-something-goes-wrong)):
an error in a plugin is caught and shown in Settings → Plugins, and a plugin that crashes MuZiqMD while
starting is turned off the next time.

## Start from the Hello plugin

`examples/plugins/hello/` in MuZiqMD's repository (and `src/hello/` in the catalogue repository) is a
test plugin that uses every kind of thing a plugin can add: a page, a song menu action, a button in
Settings → Plugins, settings, a look and a source with three test tones it plays from its own files.

1. Copy the folder and change `id`, `name`, `author` and `description` in `plugin.json`.
2. Pack it: `python3 tools/plugins/pack.py my-plugin -o .` (it checks plugin.json the way MuZiqMD will).
3. In MuZiqMD: **Settings → Plugins → Add from file**, pick the `.muzplugin`.

While you work on the computer part you don't have to pack it each time: put the folder (named as its
`id`) in MuZiqMD's plugins folder (**Settings → Plugins → Open plugins folder**) and restart MuZiqMD, or
turn the plugin off and on. Start MuZiqMD from a terminal to see what your plugin prints (`app.log`).

## plugin.json

```json
{
  "id": "com.example.radio",
  "name": "Radio",
  "version": "1.2.0",
  "api": 1,
  "app": "3.0.0",
  "description": "Internet radio stations to search and play.",
  "author": "Your Name",
  "license": "GPL-3.0-or-later",
  "homepage": "https://github.com/you/muziqmd-radio",
  "icon": "icon.svg",
  "desktop": "desktop/main.py",
  "android": "android/main.js",
  "tui": false,
  "uses": ["network", "playback", "interface"],
  "settings": [
    {"key": "country", "type": "choice", "label": "Stations from", "default": "all",
     "options": [["all", "Everywhere"], ["gb", "The UK"], ["us", "The US"]]},
    {"key": "token", "type": "password", "label": "API key", "help": "From your account page."}
  ],
  "themes": []
}
```

| Key | | What |
|---|---|---|
| `id` | required | Unique and lasting: lower-case letters, digits and `. _ -` (a reversed domain works well). It names the plugin's folder and its settings; changing it makes a different plugin. |
| `name` | required | What people see (60 characters at most). |
| `version` | required | `1.0`, `1.2.3`, `2.0.0-beta`… A newer number is an update. |
| `api` | | The plugin API it was written for. This MuZiqMD has **1** (the default). |
| `app` | | The oldest MuZiqMD it works with, e.g. `"3.0.0"`. Older MuZiqMDs refuse to install it, and the catalogue says what it needs. |
| `description`, `author`, `license`, `homepage` | | Shown before it's installed and in Settings → Plugins. |
| `icon` | | An `.svg` or `.png` in the plugin. |
| `desktop` | | The Python file that's the computer part. |
| `android` | | The JavaScript module that's the Android part. |
| `tui` | | `true`: also start the computer part in the terminal player (`muziqmd-tui`), which has no windows (pages and looks do nothing there). |
| `uses` | | What it says it uses, shown before it's installed: `network`, `files`, `microphone`, `playback`, `library`, `interface`, `notifications` (anything else is shown as written). |
| `settings` | | Its settings: MuZiqMD draws them (Settings → Plugins → the plugin → Settings) and keeps them. Each has `key`, `type` (`text`, `password`, `toggle`, `number`, `choice`), `label`, and optionally `help`, `default`, and `options` (`[[value, label], …]`) for a choice. |
| `themes` | | Looks (below). |

A plugin must have at least one of `desktop`, `android` and `themes`. Paths are inside the plugin, with
`/` between folders. A plugin with only a `desktop` part can be installed on Android (and the other way
round) but does nothing there; Settings → Plugins says so.

## A look, with no code

A theme in `plugin.json` adds a look to **Settings → Look**, on both platforms:

```json
"themes": [
  {"id": "mint", "label": "Hello Mint", "light": false, "accent": "#3fe0b0",
   "colors": {"bg": "#0f1a18", "bg2": "#12201d", "surface": "#182a26", "surface2": "#1f3631",
              "line": "#284540", "text": "#e6f6f1", "muted": "#9ec4ba", "faint": "#6b9389"},
   "font": {"family": "Atkinson Hyperlegible", "file": "fonts/AtkinsonHyperlegible.ttf"},
   "qss": "style.qss",
   "css": "style.css"}
]
```

- `colors`: `bg` (pages), `bg2` (sidebar and player), `surface` and `surface2` (cards, buttons), `line`,
  `text`, `muted` and `faint` (quieter text). Colours left out come from Dark (or Light with
  `"light": true`). `#rrggbb` or `rgb()/rgba()`.
- `accent`: chosen as the accent colour when someone picks the look (they can change it after).
- `font`: a font family, and the font file it's in (`.ttf`, `.otf`, `.woff`, `.woff2`).
- `qss` (computers): more Qt style sheet, a file in the plugin. `{{accent}}`, `{{bg}}`, `{{text}}`… are
  filled in with the look's colours. The app's own style sheet is in `desktop/muziqmd/gui/theme.py`.
- `css` (Android): more CSS, a file in the plugin. The app's CSS variables (`--bg`, `--accent`…) are in
  `ui/css/app.css`.

If the plugin is turned off, MuZiqMD goes back to Dark until it's on again.

## The computer part (Python)

```python
def setup(app):
    app.toast("Hello from %s %s" % (app.name, app.version))
    app.on("track", lambda song: song and app.log("now:", song.title))


def teardown(app):          # optional: when it's turned off, removed, updated, or MuZiqMD closes
    app.log("bye")
```

- `setup(app)` runs once when the plugin starts: when MuZiqMD starts (before its window is made, so
  looks and pages are there from the start) or when the plugin is turned on. Use `app.on("ready", fn)`
  for anything that needs the window.
- The plugin's folder is a Python package of its own: `from . import helpers` imports
  `desktop/helpers.py`. Libraries you bring along go in `desktop/lib/` (it's on the import path). The
  Python is MuZiqMD's: on Windows it's the one bundled with MuZiqMD, so bring pure-Python libraries.
- Everything the plugin added through `app` goes away by itself when it stops. Things it did otherwise
  (a widget it put into the window, a thread it started) are its own to undo in `teardown` or
  `app.on_unload(fn)`.
- Qt widgets can only be touched on the window's thread. `setup`, events, actions and pages run there;
  sources' `search` and `resolve` and `app.run_bg` jobs don't (use `app.in_gui(fn)` from them).

## The Android part (JavaScript)

```js
export function setup(app) {
  app.toast(`Hello from ${app.name} ${app.version}`);
  app.on('track', song => song && app.log('now:', song.title));
}

export function teardown(app) { app.log('bye'); }     // optional
```

The Android app's screens are a web page; a plugin's `android` entry is an ES module loaded into it
(`import` works between the plugin's own files: they're served at `app.dir`, e.g.
`/plugins/com.example.radio/`). `setup` may be `async`. The same API as the computer, in camelCase
(`addPage`, `makeSong`…). Differences:

- `app.fetch` goes through the phone (so any site works, no CORS) and returns text (`.text`, `.json()`).
- A page's `build(app, el, page)` fills `el` (or returns an element); `page.onClose(fn)` runs `fn` when
  you leave it.
- The phone plays its queue by itself, screen off too, so a source's `resolve` runs when songs are put in
  the queue (the playing one and the next few at once, the rest soon after) rather than just before each
  plays. Addresses that expire within minutes won't last a long queue.
- `app.ui` is MuZiqMD's own interface helpers (`h()` to make elements, `icon()`, `dialog()`, `menu()`,
  `toast()`), `app.ctx` its state, `app.backend` its calls to the phone's side.
- Errors also go to the page's console; Settings → Plugins → *What went wrong* shows them on the phone.

## The API

Names are given for Python; JavaScript uses the same names in camelCase.

**About the plugin and MuZiqMD**

| | |
|---|---|
| `app.id`, `app.name`, `app.version`, `app.manifest` | the plugin (its checked plugin.json) |
| `app.muziqmd` | MuZiqMD's version |
| `app.api` | the plugin API (1) |
| `app.platform` | `"desktop"`, `"tui"` (terminal player) or `"android"` |
| `app.dir`, `app.path("assets", "x.png")` | the plugin's folder, a file in it |
| `app.data_dir`, `app.data_path("cache.db")` | its own data folder (kept when it's updated; removed with it). Not on Android: use `storage`. |

**Talking to people**

| | |
|---|---|
| `app.toast(text)` | a short message (the status line in the terminal player) |
| `app.log(*parts)` | to the terminal (Android: the page's console) |

**Settings and storage**

| | |
|---|---|
| `app.settings.get(key, default=None)` | one of its settings (from plugin.json: shown in Settings → Plugins) |
| `app.settings.set(key, value)`, `app.settings.all()` | |
| `app.settings.on_change(fn)` | `fn(key, value)` when one changes; returns a function that stops it |
| `app.storage.get(key, default)`, `.set(key, value)`, `.delete(key)`, `.all()` | a small JSON store of its own, kept between runs (values must be JSON) |

**Events**: `app.on(event, fn)` returns a function that stops it.

| Event | `fn` gets | When |
|---|---|---|
| `ready` | | MuZiqMD's window is up (at once if it already is) |
| `track` | `song` (or `None`) | a song started; may come again for the same song |
| `playing` | `True` / `False` | playing or paused |
| `position` | `seconds, length` | about once a second while playing |
| `listened` | `song, seconds, to_the_end` | a listen finished (Android: worked out when the next song starts) |
| `library` | | songs were added, removed or changed |
| `like` | `song_key, on` | a song was liked or unliked |
| `rating` | `song_key, stars` | a song was rated (0–5, halves allowed) |
| `queue` | | what's coming up changed |
| `quit` | | MuZiqMD is closing (or the plugin is being turned off) |

**Playing** — `app.player`

| | |
|---|---|
| `current()`, `playing()`, `position()`, `duration()`, `queue()` | what's playing, and what's next |
| `play()`, `pause()`, `toggle()`, `next()`, `prev()`, `seek(seconds)`, `set_volume(0..1)` | |
| `play_songs(songs, index=0, shuffle=False, label="")` | play a list (songs from the library, or tracks / songs from your source) |
| `play_next(songs)`, `add_to_queue(songs)` | |

**Your music** — `app.library`

| | |
|---|---|
| `songs()` | the library's songs; `everything()` adds podcast episodes and audiobooks |
| `find(key)`, `search(text)` | `search` takes the song list's filter language (`artist:Bjork year:>1995`); async on Android |
| `stats(song)` | `{plays, skips, secs, first, last, fav, rating}` |
| `like(song, on=True)`, `rate(song, stars)` | (synced to your other devices like any like or rating) |
| `playlists()`, `playlist_songs(playlist)` | (`playlist_songs`: computers) |
| `history()` | every listen (computers) |

A song has `key`, `title`, `artist`, `album`, `albumArtist`, `genre`, `year`, `dur` (seconds), `track`,
`p` (its file, or address), `remote` (not a file in the library), and more (`core/library.py`).

**What it adds** (all removed when the plugin stops)

| | |
|---|---|
| `app.add_page(id, title, build, icon="plugin", sidebar=True)` | a page in the sidebar (and under More on phones). Computers: `build(app)` returns a QWidget. Android: `build(app, el, page)` fills `el`. `sidebar=False`: only through `app.open_page(id)`. |
| `app.add_action(id, title, run, where="song", icon="plugin", when=None)` | `where="song"`: in songs' menus, `run(songs)`; `when(songs)` → show it or not. `where="tools"`: a button by the plugin in Settings → Plugins, `run()`. JavaScript: `addAction(id, title, run, {where, icon, when})`. |
| `app.add_source(id=…, name=…, search=…, browse=None, resolve=None, icon="cloud")` | songs from somewhere else (next section) |
| `app.make_song(track, source=None)` | a song MuZiqMD can play, list, like and rate, from a track |
| `app.add_theme(theme)` | a look, as in plugin.json (looks in plugin.json are added for you) |
| `app.add_style(text)` | more style sheet for every look (Qt style sheet / CSS); returns a function that removes it |
| `app.add_icon(name, svg)` | add an icon, or **replace one of MuZiqMD's** (an icon pack): the inside of a 24×24 SVG drawn with strokes in `currentColor`, a whole `<svg>`, or an `.svg` file in the plugin. The names are in `desktop/muziqmd/gui/icons.py` and `ui/js/ui.js`. |

**The internet, threads and timers**

| | |
|---|---|
| `app.fetch(url, method="GET", headers=None, body=None, json_body=None, timeout=20)` | an HTTP request → `status`, `ok`, `text`, `json()` (and `content`, bytes, on computers). Python: blocks, so use it in `search`, `resolve` or `run_bg`. JavaScript: `await app.fetch(url, {method, headers, body, json, timeout})`. |
| `app.run_bg(fn, done=None, error=None)` | run `fn()` away from the window; `done(result)` comes back on it (computers) |
| `app.in_gui(fn)` | run `fn` on the window's thread (computers) |
| `app.later(seconds, fn, repeat=False)` | a timer; returns a function that stops it |
| `app.on_unload(fn)` | when the plugin stops |

**Full access**

| | |
|---|---|
| `app.ctx`, `app.window`, `app.core` (computers) | MuZiqMD itself: the window (`gui/mainwindow.py`), the player, the library, settings… |
| `app.ctx`, `app.ui`, `app.backend` (Android) | the page's state, its interface helpers, its calls to the phone |

Anything reached this way is MuZiqMD's inside, not the plugin API: it can change between versions.
The API above won't change within an API version.

## Sources: songs from somewhere else

A source is a streaming service, a server, a radio directory… anywhere songs come from. It gets a page
of its own with a search box; its songs play, queue, like and rate like your own, and count in Listening.

```python
def setup(app):
    def search(text):
        r = app.fetch("https://api.example.com/search?q=" + urllib.parse.quote(text))
        return [{"id": t["id"], "title": t["name"], "artist": t["artist"], "album": t["album"],
                 "duration": t["length"], "image": t["cover"]} for t in r.json()["tracks"]]

    def resolve(track):              # just before it plays: where the music is now
        r = app.fetch("https://api.example.com/stream/%s?key=%s" % (track["id"], app.settings.get("token")))
        return r.json()["url"]

    app.add_source(id="main", name="Example Music", search=search, resolve=resolve)
```

A **track** is a dict: `id` (required, unique in the source), `title`, `artist`, `album`, `album_artist`,
`duration` (seconds), `image` (a picture's address, or a file in the plugin), `year`, `genre`, `track`,
and `url` (where it plays from, if it never changes: then `resolve` isn't needed). Anything else you put
in it is kept and handed back to `resolve`.

`resolve(track)` returns an `http(s)` address, or a file (a path inside the plugin, like
`"assets/tone.ogg"`, works too). On computers it runs just before the song plays, away from the window;
an error there skips the song and is shown. `browse()` (optional) gives what the page shows before you
search. JavaScript: the functions may be `async`.

Songs from sources have keys like `plugin|<plugin>|<source>|<track id>`: likes, ratings and plays stay
with them. MuZiqMD remembers what's in the queue between runs only for your own files.

## When something goes wrong

- An error in `setup`, an event handler, an action, a page or a source is caught. The plugin's row in
  Settings → Plugins says what went wrong, and *What went wrong* shows the full traceback, to copy.
- A plugin whose `setup` fails isn't running; everything it had added is taken away again.
- If MuZiqMD closes while a plugin is starting (a crash, a hang you had to end), that plugin is turned
  off the next time, and MuZiqMD says so.
- **Safe mode** (after MuZiqMD crashes twice while starting, or `muziqmd --safe-mode`) starts no plugins.
  `MUZIQMD_NO_PLUGINS=1` does the same for one run.
- Turning a plugin off or removing it takes away what it added through `app`. Removing it also deletes
  its settings and its data folder.

## Publishing: the catalogue

**Settings → Plugins → Browse plugins** reads a catalogue: an `index.json` on the web. MuZiqMD's own is
the repository [cod-ME/MuZiqMD-plugins](https://github.com/cod-ME/MuZiqMD-plugins); its README says how
to add a plugin to it. Anyone can keep another and point MuZiqMD at it (**Catalogue address** in
Settings → Plugins).

```json
{"catalogue": 1, "name": "MuZiqMD plugins",
 "plugins": [{"id": "app.muziqmd.hello", "name": "Hello", "version": "1.0.0", "description": "…",
              "author": "CodME", "app": "3.0.0", "platforms": ["desktop", "android"],
              "url": "plugins/hello-1.0.0.muzplugin", "sha256": "c1747eaf…", "size": 28926,
              "homepage": "https://…"}]}
```

`url` is the plugin file's address, absolute or next to `index.json`. A file is installed only if its
SHA-256 matches `sha256`. `tools/plugins/make_index.py` writes `index.json` from a folder of
`.muzplugin` files; `tools/plugins/pack.py` packs the same folder into the same file every time, so the
checksum only changes when the plugin does.

Plugins installed from a catalogue are offered its newer versions (Browse plugins → *Update*), and
update by themselves if automatic updates are on (Settings → About).

## Ideas, and how they map onto the API

- **A streaming service** (YouTube, Deezer, SoundCloud, a Jellyfin or Subsonic server…): a source with
  `search`, `browse` and `resolve`; the account's key or token in a `password` setting; `app.fetch` for
  the service's API. Respect the service's terms.
- **Last.fm scrobbling**: `app.on("track", …)` for *now playing*, `app.on("listened", …)` to scrobble;
  the session key in `app.storage`.
- **Looks**: a theme in plugin.json; a font file; `app.add_style` for shapes and spacing; `app.add_icon`
  to replace MuZiqMD's icons with your own set.
- **A different layout**: full access (`app.window` on computers: the sidebar, pages, player bar and
  splitters are in `gui/mainwindow.py`; `app.add_style` with CSS on Android).
- **Syncing playlists** with a service or a folder of `.m3u` files: `app.library.playlists()` and
  `playlist_songs()`, a `tools` action (*Sync now*) or `app.later(…, repeat=True)`, `app.fetch`, and
  `app.ctx.state.save_playlist(…)` / `ctx.state.savePlaylist(…)` to write playlists (full access).
- **Video playback**: MuZiqMD's player plays sound. A video plugin brings its own player view: a page
  with a `QVideoWidget` (computers) or a `<video>` element (Android) for the video files in your library
  (`song.video`), following `track`, `playing` and `position`.
