"""Start the MuZiqMD desktop app."""
import argparse
import os
import sys

from PySide6.QtCore import Qt, QCoreApplication, QTimer
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from .. import APP_NAME, VERSION


def _load_fonts():
    d = os.path.join(os.path.dirname(__file__), "fonts")
    for f in sorted(os.listdir(d)):
        if f.endswith(".ttf"):
            QFontDatabase.addApplicationFont(os.path.join(d, f))


def apply_look(app, ctx):
    """Style, palette, interface size and style sheet. Fusion + our own palette means a light or
    dark desktop theme (qt6ct, Kvantum, Breeze...) can't bleed into dialogs and popups."""
    from . import metrics
    from .theme import FONT, qpalette, stylesheet
    if not getattr(app, "_muz_auto", None):
        app._muz_auto = metrics.auto_scale(app)  # measured once, from the desktop's own font
        app.setStyle("Fusion")
    want = ctx.settings.get("uiScale") or "auto"
    metrics.set_scale(app._muz_auto if want == "auto" else want)
    f = QFont(getattr(ctx.pal, "font", None) or FONT)
    f.setPixelSize(metrics.px(13))
    f.setStyleHint(QFont.StyleHint.Monospace)
    app.setFont(f)
    app.setPalette(qpalette(ctx.pal))
    app.setStyleSheet(stylesheet(ctx.pal))


def update_launcher_icon(pal):
    """Linux: the app launcher / dock icon follows your accent colour too (a per-user icon)."""
    if not sys.platform.startswith("linux"):
        return
    from .theme import THEMES, logo_svg
    base = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "icons", "hicolor")
    tile = THEMES[pal.name]["bg"]
    svg = logo_svg(pal.accent, tile=tile)
    path = os.path.join(base, "scalable", "apps", "muziqmd.svg")
    try:
        if os.path.exists(path) and open(path).read() == svg:
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(svg)
        from .theme import logo_pixmap
        for size in (48, 128, 256):
            d = os.path.join(base, "%dx%d" % (size, size), "apps")
            os.makedirs(d, exist_ok=True)
            logo_pixmap(pal.accent, size, tile=tile, dpr=1.0).save(os.path.join(d, "muziqmd.png"))
        os.utime(base, None)  # tells icon caches something changed
    except OSError:
        pass


def _single_instance(name, files=()):
    """If MuZiqMD is already open, bring it forward (and hand it the files you opened) instead of
    starting a second copy."""
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(("open\n" + "\n".join(files)).encode("utf-8", "surrogateescape") if files else b"show")
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return None
    QLocalServer.removeServer(name)
    srv = QLocalServer()
    srv.listen(name)
    return srv


def main(argv=None):
    argv = argv if argv is not None else sys.argv
    ap = argparse.ArgumentParser(prog="muziqmd", description="MuZiqMD music player")
    ap.add_argument("--config", help="config folder (default: ~/.config/muziqmd or %%APPDATA%%\\MuZiqMD)")
    ap.add_argument("--data", help="folder for downloaded podcast episodes")
    ap.add_argument("--no-sync-server", action="store_true", help="don't let other devices sync with this computer")
    ap.add_argument("--safe-mode", action="store_true",
                    help="start without the last song, automatic volume, media keys, visualiser, sync or scanning")
    ap.add_argument("--version", action="version", version="MuZiqMD " + VERSION)
    ap.add_argument("--after-update", metavar="PID", help=argparse.SUPPRESS)   # started by an update
    args, rest = ap.parse_known_args(argv[1:])
    from ..core import update as _update
    if args.after_update:
        _update.wait_for_old(args.after_update)
    # first of all: a log, and crash reports (see core/crashlog.py)
    from ..core import crashlog
    from ..core.store import config_dir
    try:
        crashlog.start(config_dir(args.config))
    except Exception as e:  # noqa: BLE001 — never let the crash log stop the app
        print("MuZiqMD: no crash log:", e)
    # songs, videos or folders to play ("Open with MuZiqMD"); anything else is for Qt
    files = [a for a in rest if not a.startswith("-") and (a.startswith("file://") or os.path.exists(a))]
    qt_args = [a for a in rest if a not in files]

    if os.name == "nt":
        try:  # own taskbar icon instead of Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CodME.MuZiqMD")
        except Exception:  # noqa: BLE001
            pass
    # High-DPI screens: follow the monitor's exact scale (1.25, 1.5, 1.75...) instead of rounding it,
    # so text and icons are sharp and the right size on HiDPI / fractional-scaling desktops.
    from PySide6.QtGui import QGuiApplication
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    try:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:  # noqa: BLE001
        pass
    QCoreApplication.setOrganizationName("MuZiqMD")
    QCoreApplication.setApplicationName(APP_NAME)
    QCoreApplication.setApplicationVersion(VERSION)
    crashlog.install_qt_messages()
    app = QApplication([argv[0]] + qt_args)
    app.setDesktopFileName("muziqmd")
    _load_fonts()

    from ..audio.engine import AudioEngine
    from ..audio.player import Player
    from ..core.app import Core
    from .art import ArtCache
    from .ctx import Ctx
    from .mainwindow import MainWindow
    from .theme import Palette, app_icon

    _update.tidy_after_update()
    core = Core(args.config, args.data, sync_server=not args.no_sync_server)
    server = _single_instance("muziqmd-" + core.device.id, files)
    if server is None:
        print("MuZiqMD is already running.")
        return 0
    try:
        crashlog.claim()
    except Exception as e:  # noqa: BLE001
        print("MuZiqMD: no crash reports:", e)
    safe = crashlog.safe_mode() or args.safe_mode
    core.load()
    from ..core import online
    online.HIDDEN = online.hidden_moods(core.settings)
    engine = AudioEngine()
    player = Player(engine, core.library, core.state, core.settings, core.cfg)
    ctx = Ctx(core, engine, player)
    ctx.platform_hooks = None
    ctx.safe_mode = safe
    if safe:
        # after crashing at start-up twice: this session, none of what runs at start-up
        core.settings.for_this_session(autoDuck=False, duckVoice=False, visualizer=False, waveformSeek=False)
        crashlog.log("safe mode: last song, automatic volume, media keys, visualiser, sync, scan and plugins are off")
    # plugins start before the window is made, so their looks, pages and icons are in it from the start
    # (none in safe mode; one that took MuZiqMD down while starting is turned off: see plugins/manager.py)
    from ..plugins.gui import GuiHost
    from ..plugins.manager import PluginManager
    host = GuiHost(ctx)
    ctx.plugins = PluginManager(core, VERSION, "desktop", host=host, player=player)
    host.attach(ctx.plugins)
    if os.environ.get("MUZIQMD_NO_PLUGINS") != "1":
        ctx.plugins.load_all(safe=safe)
    host.sync_look()
    ctx.pal = Palette(core.settings)
    apply_look(app, ctx)
    app.setWindowIcon(app_icon(ctx.pal))
    ctx.art = ArtCache(core.library, core.cfg)
    _connect_link(ctx)
    win = MainWindow(ctx)

    def on_conn():
        c = server.nextPendingConnection()
        if not c:
            return
        buf = []

        def got():
            buf.append(bytes(c.readAll()))

        def done():
            msg = b"".join(buf).decode("utf-8", "surrogateescape")
            if msg.startswith("open\n"):
                ctx.open_paths([x for x in msg[5:].split("\n") if x])
            else:
                win.showNormal()
                win.raise_()
                win.activateWindow()
        c.readyRead.connect(got)
        c.disconnected.connect(done)
    server.newConnection.connect(on_conn)
    win.show()
    update_launcher_icon(ctx.pal)
    QTimer.singleShot(0, lambda: ctx.plugins.emit("ready"))
    if ctx.plugins.notice:
        QTimer.singleShot(2500, lambda: ctx.toast(ctx.plugins.notice, 12000, "Plugins",
                                                  lambda: win.go("settings/plugins")))
    if not safe:
        player.restore()
        core.start_sync_server()
        if sys.platform.startswith("linux"):
            from ..platform import mpris
            ctx.platform_hooks = mpris.start(ctx)
        elif os.name == "nt":
            from ..platform import winmedia
            ctx.platform_hooks = winmedia.start(ctx)

    # how long the app has been up, for a crash report; and start-up is over after half a minute
    QTimer.singleShot(crashlog.STARTUP_SECS * 1000, lambda: crashlog.heartbeat(past_startup=True))
    beat = QTimer()
    beat.setTimerType(Qt.TimerType.VeryCoarseTimer)
    beat.timeout.connect(crashlog.heartbeat)
    beat.start(60000)
    if crashlog.last_report() or safe:
        from .dialogs import crash_notice
        QTimer.singleShot(1800, lambda: crash_notice(ctx, crashlog.last_report(), safe))
    elif os.environ.get("MUZIQMD_NO_UPDATE_CHECK") != "1":
        # a newer MuZiqMD? (says nothing if not; Settings → About turns it off). Newer plugins too.
        from .dialogs import check_at_start
        QTimer.singleShot(4000, lambda: check_at_start(ctx))

    def startup():
        if safe:
            return
        if core.settings.get("roots") and core.settings.get("scanOnStart", True):
            ctx.rescan()
        elif core.settings.get("roots"):
            ctx.start_autofetch()
        elif not core.library.songs:
            win.go("settings/library")
            ctx.toast("Welcome! Add the folder where your music lives to get started.", 6000)
        QTimer.singleShot(8000, lambda: win.sync_now(False))
    QTimer.singleShot(400, startup)
    if files:
        QTimer.singleShot(600, lambda: ctx.open_paths(files))

    # Quit cleanly (saving the queue and settings) when the session ends or on Ctrl+C.
    import signal
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda *a: QTimer.singleShot(0, lambda: (win.close(), app.quit())))
        except (ValueError, OSError, AttributeError):
            pass
    wake = QTimer()
    wake.timeout.connect(lambda: None)  # lets Python notice signals while Qt runs
    wake.start(500)
    code = app.exec()
    try:
        ctx.plugins.unload_all()        # their quit event and teardown
    except Exception:  # noqa: BLE001
        pass
    try:
        ctx.duck.shutdown()
        if ctx.analysis_job:
            ctx.analysis_job.set()
        player._persist_now()
        core.settings.save()
    except Exception:  # noqa: BLE001
        pass
    engine.shutdown()
    if ctx.platform_hooks and hasattr(ctx.platform_hooks, "close"):
        ctx.platform_hooks.close()
    # Everything the app started stops with it: downloads (their part files removed), analysis,
    # fetching art and lyrics, the sync server. A job stuck on the network gets two seconds.
    finished = core.close(wait=2.0)
    if getattr(ctx, "pending_update", None) and not _update.restart_with:
        # an automatic update, downloaded while MuZiqMD ran: in place now, used from the next start
        try:
            _update.install(ctx.pending_update, restart=False)
        except Exception as e:  # noqa: BLE001
            crashlog.log("automatic update not installed: %s" % e)
    crashlog.clean_exit()
    if _update.restart_with:
        # an update was put in place: the new version starts once this one has let go of its name
        try:
            server.close()
        except Exception:  # noqa: BLE001
            pass
        _update.restart_if_updated()
    if not finished:
        for st in (sys.stdout, sys.stderr):
            try:
                st.flush()
            except Exception:  # noqa: BLE001
                pass
        os._exit(code)
    return code


def _connect_link(ctx):
    """Your other devices: being one's speaker, being asked to skip, the set of connected devices."""
    core, player = ctx.core, ctx.player
    link = core.link
    player.link = link

    def art_for(spec):
        s = spec.get("song")
        src = ctx.art.source(s) if s is not None else None
        if not src:
            return None
        kind, val = src
        if kind == "url":
            return val
        from ..core import tags
        from ..core.util import fs_path
        if kind == "embedded":
            pic = tags.read_picture(fs_path(val))
            return (pic[0], pic[1] if len(pic) > 1 and pic[1] else "image/jpeg") if pic else None
        try:
            with open(fs_path(val), "rb") as f:
                data = f.read(12 << 20)
        except OSError:
            return None
        return data, ("image/png" if data[:4] == b"\x89PNG" else "image/jpeg")
    player.art_for = art_for

    class Guest:
        """This computer as another device's speaker (calls come from the sync server's threads)."""
        def play(self, data, sender):
            ctx.in_gui(lambda: player.guest_play(data, sender))

        def cmd(self, cmd, arg, sender):
            ctx.in_gui(lambda: player.guest_cmd(cmd, arg, sender))

        def state(self, sender_id):
            return player.guest_state(sender_id)
    link.guest = Guest()
    link.remote_control = lambda cmd, sender, arg=None: ctx.in_gui(lambda: player.remote_request(cmd, sender, arg))
    link.on_change = lambda: ctx.in_gui(lambda: ctx.bridge.links_changed.emit())

