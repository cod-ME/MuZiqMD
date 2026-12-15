"""Windows: the keyboard's media keys (play/pause, next, previous, stop) work
while MuZiqMD is running, even when another window has focus."""
import ctypes
import ctypes.wintypes as wt

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication

WM_HOTKEY = 0x0312
KEYS = {1: 0xB3, 2: 0xB0, 3: 0xB1, 4: 0xB2}   # id -> VK_MEDIA_PLAY_PAUSE, NEXT, PREV, STOP


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx

    def nativeEventFilter(self, event_type, message):
        try:
            msg = wt.MSG.from_address(int(message))
        except (TypeError, ValueError):
            return False, 0
        if msg.message == WM_HOTKEY:
            P = self.ctx.player
            {1: P.toggle, 2: P.next, 3: P.prev, 4: P.pause}.get(msg.wParam, lambda: None)()
            return True, 0
        return False, 0


class MediaKeys:
    def __init__(self, ctx):
        self.ctx = ctx
        self.user32 = ctypes.windll.user32
        self.user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
        self.user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
        self.hwnd = int(ctx.win.winId())
        self.ok = [i for i, vk in KEYS.items() if self.user32.RegisterHotKey(self.hwnd, i, 0, vk)]
        self.filter = _Filter(ctx)
        QCoreApplication.instance().installNativeEventFilter(self.filter)

    def theme_changed(self):
        pass

    def close(self):
        for i in self.ok:
            self.user32.UnregisterHotKey(self.hwnd, i)


def start(ctx):
    try:
        return MediaKeys(ctx)
    except Exception as e:  # noqa: BLE001
        print("MuZiqMD: media keys unavailable:", e)
        return None
