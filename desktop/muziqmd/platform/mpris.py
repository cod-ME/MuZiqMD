"""MPRIS2 on D-Bus (Linux), so media keys, playerctl, waybar and desktop
widgets can see and control MuZiqMD. Uses PyGObject (Gio) when it's installed;
otherwise MuZiqMD simply runs without it."""
import os

try:
    import gi  # noqa: F401
    from gi.repository import Gio, GLib
except ImportError:  # pragma: no cover
    Gio = GLib = None

from PySide6.QtCore import QObject, QTimer

XML = """
<node>
 <interface name="org.mpris.MediaPlayer2">
  <method name="Raise"/><method name="Quit"/>
  <property name="CanQuit" type="b" access="read"/><property name="CanRaise" type="b" access="read"/>
  <property name="HasTrackList" type="b" access="read"/><property name="Identity" type="s" access="read"/>
  <property name="DesktopEntry" type="s" access="read"/>
  <property name="SupportedUriSchemes" type="as" access="read"/><property name="SupportedMimeTypes" type="as" access="read"/>
 </interface>
 <interface name="org.mpris.MediaPlayer2.Player">
  <method name="Next"/><method name="Previous"/><method name="Pause"/><method name="PlayPause"/>
  <method name="Stop"/><method name="Play"/>
  <method name="Seek"><arg direction="in" name="Offset" type="x"/></method>
  <method name="SetPosition"><arg direction="in" name="TrackId" type="o"/><arg direction="in" name="Position" type="x"/></method>
  <method name="OpenUri"><arg direction="in" name="Uri" type="s"/></method>
  <signal name="Seeked"><arg name="Position" type="x"/></signal>
  <property name="PlaybackStatus" type="s" access="read"/>
  <property name="LoopStatus" type="s" access="readwrite"/>
  <property name="Rate" type="d" access="readwrite"/>
  <property name="Shuffle" type="b" access="readwrite"/>
  <property name="Metadata" type="a{sv}" access="read"/>
  <property name="Volume" type="d" access="readwrite"/>
  <property name="Position" type="x" access="read"/>
  <property name="MinimumRate" type="d" access="read"/><property name="MaximumRate" type="d" access="read"/>
  <property name="CanGoNext" type="b" access="read"/><property name="CanGoPrevious" type="b" access="read"/>
  <property name="CanPlay" type="b" access="read"/><property name="CanPause" type="b" access="read"/>
  <property name="CanSeek" type="b" access="read"/><property name="CanControl" type="b" access="read"/>
 </interface>
</node>
"""
ROOT, PLAYER = "org.mpris.MediaPlayer2", "org.mpris.MediaPlayer2.Player"
LOOP = {"off": "None", "all": "Playlist", "one": "Track"}


class Mpris(QObject):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        P = ctx.player
        self.conn = None
        self.art_file = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "muziqmd-cover-%d.jpg" % os.getuid())
        self.state = {}
        node = Gio.DBusNodeInfo.new_for_xml(XML)
        self.ifaces = node.interfaces
        Gio.bus_own_name(Gio.BusType.SESSION, "org.mpris.MediaPlayer2.muziqmd", Gio.BusNameOwnerFlags.NONE,
                         self._on_bus, None, None)
        # Qt normally runs on GLib's main loop, which answers D-Bus by itself. Only when it doesn't
        # (QT_NO_GLIB) do we turn GLib's loop by hand, a few times a second.
        from PySide6.QtCore import QAbstractEventDispatcher
        disp = QAbstractEventDispatcher.instance()
        glib = disp is not None and "glib" in disp.metaObject().className().lower()
        self.pump = QTimer(self)
        self.pump.setInterval(120)
        self.pump.timeout.connect(self._iterate)
        if not glib:
            self.pump.start()
        for sig in (P.track_changed, P.state_changed, P.modes_changed, P.volume_changed):
            sig.connect(self.refresh)
        self.last_pos = 0.0
        # notices jumps in the position (to tell other apps); only needed while playing
        self.seek_watch = QTimer(self)
        self.seek_watch.setInterval(1000)
        self.seek_watch.timeout.connect(self._check_seek)
        P.state_changed.connect(self._sync_watch)
        P.seeked.connect(self._check_seek)
        self._sync_watch()
        self.refresh()

    def _sync_watch(self, *a):
        if self.ctx.player.playing:
            self.seek_watch.start()
        else:
            self.seek_watch.stop()

    def _iterate(self):
        ctx = GLib.MainContext.default()
        n = 0
        while ctx.pending() and n < 50:
            ctx.iteration(False)
            n += 1

    def _on_bus(self, conn, name):
        self.conn = conn
        for iface in self.ifaces:
            conn.register_object("/org/mpris/MediaPlayer2", iface, self._call, self._get, self._set)

    # ---- D-Bus callbacks ----
    def _call(self, conn, sender, path, iface, method, params, invocation):
        P, win = self.ctx.player, self.ctx.win
        if method == "Next":
            P.next()
        elif method == "Previous":
            P.prev()
        elif method in ("Pause", "Stop"):
            P.pause()
        elif method == "PlayPause":
            P.toggle()
        elif method == "Play":
            P.play()
        elif method == "Seek":
            P.seek(P.position + params.unpack()[0] / 1e6)
        elif method == "SetPosition":
            P.seek(params.unpack()[1] / 1e6)
        elif method == "Raise" and win:
            win.showNormal()
            win.raise_()
            win.activateWindow()
        elif method == "Quit" and win:
            win.close()
        invocation.return_value(None)

    def _status(self):
        P = self.ctx.player
        if P.current is None:
            return "Stopped"
        return "Playing" if P.playing else "Paused"

    def _props(self, iface):
        P = self.ctx.player
        if iface == ROOT:
            return {
                "CanQuit": GLib.Variant("b", True), "CanRaise": GLib.Variant("b", True),
                "HasTrackList": GLib.Variant("b", False), "Identity": GLib.Variant("s", "MuZiqMD"),
                "DesktopEntry": GLib.Variant("s", "muziqmd"),
                "SupportedUriSchemes": GLib.Variant("as", []), "SupportedMimeTypes": GLib.Variant("as", []),
            }
        has = P.current is not None
        return {
            "PlaybackStatus": GLib.Variant("s", self._status()), "LoopStatus": GLib.Variant("s", LOOP[P.repeat]),
            "Rate": GLib.Variant("d", 1.0), "Shuffle": GLib.Variant("b", bool(P.shuffle)),
            "Metadata": GLib.Variant("a{sv}", self._metadata()), "Volume": GLib.Variant("d", float(P.volume)),
            "Position": GLib.Variant("x", int(P.position * 1e6)),
            "MinimumRate": GLib.Variant("d", 1.0), "MaximumRate": GLib.Variant("d", 1.0),
            "CanGoNext": GLib.Variant("b", has), "CanGoPrevious": GLib.Variant("b", has),
            "CanPlay": GLib.Variant("b", has), "CanPause": GLib.Variant("b", has),
            "CanSeek": GLib.Variant("b", has), "CanControl": GLib.Variant("b", True),
        }

    def _metadata(self):
        s = self.ctx.player.current
        tid = "/app/muziqmd/track/" + ("%x" % (abs(hash(s.key)) % (1 << 60)) if s else "none")
        md = {"mpris:trackid": GLib.Variant("o", tid)}
        if s:
            md["xesam:title"] = GLib.Variant("s", s.title)
            md["xesam:artist"] = GLib.Variant("as", s.artists or [s.artist])
            md["xesam:album"] = GLib.Variant("s", s.album)
            md["xesam:albumArtist"] = GLib.Variant("as", [s.albumArtist])
            if s.genres:
                md["xesam:genre"] = GLib.Variant("as", s.genres)
            if s.track:
                md["xesam:trackNumber"] = GLib.Variant("i", int(s.track))
            md["mpris:length"] = GLib.Variant("x", int((self.ctx.player.duration or s.dur or 0) * 1e6))
            if self.state.get("artUrl"):
                md["mpris:artUrl"] = GLib.Variant("s", self.state["artUrl"])
        return md

    def _get(self, conn, sender, path, iface, prop):
        return self._props(iface).get(prop)

    def _set(self, conn, sender, path, iface, prop, value):
        v = value.unpack()
        P = self.ctx.player
        if prop == "Shuffle":
            P.set_shuffle(bool(v))
        elif prop == "LoopStatus":
            P.set_repeat({"None": "off", "Playlist": "all", "Track": "one"}.get(v, "off"))
        elif prop == "Volume":
            P.set_volume(max(0.0, min(1.0, float(v))))
        return True

    # ---- updates from the player ----
    def _art_url(self, s):
        if s is None:
            return None
        src = self.ctx.art.source(s)
        if not src:
            return None
        if src[0] == "file":
            return "file://" + src[1]
        if src[0] == "url":
            return src[1]
        from ..core.tags import read_picture
        from ..core.util import fs_path
        pic = read_picture(fs_path(src[1]))
        if not pic:
            return None
        name = self.art_file.replace(".jpg", "-%d.jpg" % (abs(hash(s.albumKey)) % 100000))
        d = os.path.dirname(self.art_file)
        for old in os.listdir(d):
            full = os.path.join(d, old)
            if full.startswith(self.art_file[:-4]) and full != name:
                try:
                    os.remove(full)
                except OSError:
                    pass
        with open(name, "wb") as f:
            f.write(pic[0])
        return "file://" + name

    def refresh(self):
        P = self.ctx.player
        s = P.current
        new = {"status": self._status(), "repeat": P.repeat, "shuffle": P.shuffle, "volume": round(P.volume, 3),
               "id": s.key if s else "", "title": s.title if s else "", "len": round(P.duration or 0)}
        if new["id"] != self.state.get("id"):
            try:
                new["artUrl"] = self._art_url(s)
            except OSError:
                new["artUrl"] = None
        else:
            new["artUrl"] = self.state.get("artUrl")
        old, self.state = self.state, new
        if not self.conn:
            return
        props = self._props(PLAYER)
        changed = {}
        for k, p in {"status": "PlaybackStatus", "repeat": "LoopStatus", "shuffle": "Shuffle", "volume": "Volume"}.items():
            if old.get(k) != new.get(k):
                changed[p] = props[p]
        if any(old.get(k) != new.get(k) for k in ("id", "title", "len", "artUrl")):
            changed["Metadata"] = props["Metadata"]
        if changed:
            self.conn.emit_signal(None, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties",
                                  "PropertiesChanged", GLib.Variant("(sa{sv}as)", (PLAYER, changed, [])))

    def _check_seek(self):
        """Tell listeners about jumps in position (seeks), as MPRIS asks."""
        P = self.ctx.player
        pos = P.position
        expected = self.last_pos + (1.0 if P.playing else 0.0)
        if self.conn and P.current is not None and abs(pos - expected) > 1.5:
            self.conn.emit_signal(None, "/org/mpris/MediaPlayer2", PLAYER, "Seeked", GLib.Variant("(x)", (int(pos * 1e6),)))
            self.refresh()
        self.last_pos = pos

    def theme_changed(self):
        pass


def start(ctx):
    if Gio is None or not os.environ.get("DBUS_SESSION_BUS_ADDRESS") and not os.environ.get("XDG_RUNTIME_DIR"):
        return None
    try:
        return Mpris(ctx)
    except Exception as e:  # noqa: BLE001
        print("MuZiqMD: media controls (MPRIS) unavailable:", e)
        return None
