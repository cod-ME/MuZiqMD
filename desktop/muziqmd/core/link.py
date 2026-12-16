"""Being connected to your other devices, and playing music between them.

Devices you've paired say hello to each other every few seconds over the home network (the sync
server's port, with each other's pairing code). A device counts as connected while it has been heard
from lately; pairing in one direction pairs both ways, because the hello carries the sender's own code.

Playing on another device: this device keeps the queue and serves the song it is playing at a
private address (/link/stream/<token>/…, which accepts byte ranges, so the other side can seek). The
other device — a MuZiqMD (as a "guest" player), a DLNA TV or a Chromecast — plays from that address
and is told play / pause / seek; it never needs the file itself.
"""
import os
import re
import secrets
import threading
import time

from .online import NetError, request
from .sync import DEFAULT_PORT
from .outputs import mime_for

HELLO_EVERY = 10      # seconds between hellos to each paired device
FRESH = 32            # a device heard from this recently counts as connected
TOKEN_LIFE = 12 * 3600


class Link:
    def __init__(self, core):
        self.core = core
        self.connected = {}          # device id -> {"id", "name", "host", "port", "seen"}
        self.tokens = {}             # token -> {"path"| "data", "mime", "until"}
        self.lock = threading.RLock()
        self.on_change = None        # callback() when the set of connected devices changes (any thread)
        self.guest = None            # the GUI's guest player: .play(data, sender) .cmd(cmd, arg, sender) .state()
        self.remote_control = None   # callback(cmd, sender) a device we play on: skip (next / prev), or it "left"
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._last_set = frozenset()

    # ---- who we are ----
    @property
    def server(self):
        return self.core.sync_server

    def me(self, with_code=True):
        dev = self.core.device
        conf = self.server.conf if self.server else {}
        o = {"id": dev.id, "name": dev.name, "port": conf.get("port", DEFAULT_PORT)}
        if with_code and self.server and self.server.httpd is not None:
            o["code"] = conf.get("code", "")
        return o

    def peers(self):
        return self.core.settings.get("peers") or []

    # ---- presence ----
    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="muziqmd-link").start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def poke(self):
        """Say hello now (a device was just paired, or the network came back)."""
        self._wake.set()

    def _loop(self):
        time.sleep(1.5)
        while not self._stop.is_set():
            for peer in list(self.peers()):
                if self._stop.is_set():
                    return
                try:
                    self.hello(peer)
                except Exception:  # noqa: BLE001 — not there right now
                    pass
            self._changed()
            self._wake.wait(HELLO_EVERY)
            self._wake.clear()

    def hello(self, peer, timeout=3):
        url = "http://%s:%s/link/hello" % (peer["host"], peer.get("port") or DEFAULT_PORT)
        import json
        status, body = request(url, method="POST", headers={"Content-Type": "application/json"},
                               body=json.dumps({"code": peer.get("code", ""), "from": self.me()}), timeout=timeout)
        if status != 200:
            return False
        o = json.loads(body).get("device") or {}
        if o.get("id"):
            changed = peer.get("id") != o["id"] or (o.get("name") and peer.get("name") != o["name"])
            peer["id"] = o["id"]
            peer["name"] = o.get("name") or peer.get("name")
            if changed:
                self.core.settings.save()
            self._seen(o["id"], peer["name"], peer["host"], peer.get("port") or DEFAULT_PORT)
        return True

    def _seen(self, dev_id, name, host, port):
        with self.lock:
            self.connected[dev_id] = {"id": dev_id, "name": name or host, "host": host, "port": port, "seen": time.time()}

    def _changed(self):
        now = set(d["id"] for d in self.connected_devices())
        if now != self._last_set:
            self._last_set = frozenset(now)
            if self.on_change:
                try:
                    self.on_change()
                except Exception:  # noqa: BLE001
                    pass

    def connected_devices(self):
        cut = time.time() - FRESH
        with self.lock:
            return [dict(d) for d in self.connected.values() if d["seen"] >= cut]

    def is_connected(self, peer):
        return any(d["id"] == peer.get("id") for d in self.connected_devices())

    def peer_by_id(self, dev_id):
        for p in self.peers():
            if p.get("id") == dev_id:
                return p
        return None

    def status(self):
        conn = {d["id"]: d for d in self.connected_devices()}
        out = []
        for p in self.peers():
            d = conn.get(p.get("id"))
            out.append({"id": p.get("id"), "name": p.get("name") or p["host"], "host": d["host"] if d else p["host"],
                        "connected": bool(d), "last": p.get("last")})
        return out

    # ---- the server side (called from the sync server's threads) ----
    def handle(self, path, data, ip):
        sender = data.get("from") or {}
        sid = sender.get("id") or ""
        if sid and sid != self.core.device.id:
            self._seen(sid, sender.get("name"), ip, sender.get("port") or DEFAULT_PORT)
            self._pair_back(sender, ip)
            self._changed()
        if path == "/link/hello":
            return 200, {"device": self.me(with_code=False)}
        if path == "/link/state":
            st = self.guest.state(sid) if self.guest else None
            return 200, st or {"state": "stopped", "session": False}
        if path == "/link/play":
            if not self.guest:
                return 503, {"error": "this device can’t play for others right now"}
            if not data.get("url"):
                return 400, {"error": "no url"}
            self.guest.play(data, sender)
            return 200, {"ok": True}
        if path == "/link/cmd":
            cmd = data.get("cmd")
            # from a device we play on: skip, "it's playing its own music", or a like / rating given there
            if cmd in ("next", "prev", "left", "mark"):
                if self.remote_control:
                    self.remote_control(cmd, sender, data.get("arg"))
                return 200, {"ok": True}
            # for us as its speaker; the answer says whether we still are (so its Play can take us back)
            st = self.guest.state(sid) if self.guest else None
            if self.guest:
                self.guest.cmd(cmd, data.get("arg"), sender)
            return 200, {"ok": True, "session": bool(st and st.get("session"))}
        return 404, {"error": "not found"}

    def _pair_back(self, sender, ip):
        """A device that knows our code is one of ours: keep it (and its code) so we can reach it too."""
        peers = self.peers()
        port = sender.get("port") or DEFAULT_PORT
        hit = next((p for p in peers if p.get("id") == sender["id"]), None)
        if hit is None:
            hit = next((p for p in peers if not p.get("id") and p.get("host") == ip and (p.get("port") or DEFAULT_PORT) == port), None)
        changed = False
        if hit is None:
            if not sender.get("code"):
                return
            hit = {"host": ip, "port": port, "code": sender["code"], "name": sender.get("name") or ip, "id": sender["id"]}
            peers = peers + [hit]
            self.core.settings["peers"] = peers
            changed = True
        else:
            for k, v in (("id", sender["id"]), ("host", ip), ("port", port), ("name", sender.get("name")), ("code", sender.get("code"))):
                if v and hit.get(k) != v:
                    hit[k] = v
                    changed = True
        if changed:
            self.core.settings.save()

    # ---- serving songs to whoever plays them ----
    def publish(self, path=None, data=None, mime=None):
        """A private address for a file (or bytes) on this device: -> token."""
        tok = secrets.token_urlsafe(18)
        now = time.time()
        with self.lock:
            for k in [k for k, v in self.tokens.items() if v["until"] < now]:
                self.tokens.pop(k, None)
            self.tokens[tok] = {"path": path, "data": data, "mime": mime or (mime_for(path) if path else "application/octet-stream"),
                                "until": now + TOKEN_LIFE}
        return tok

    def url_for(self, tok, host_for, name="song"):
        from .outputs import lan_ip_for
        ip = lan_ip_for(host_for)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:60] or "song"
        return "http://%s:%s/link/stream/%s/%s" % (ip, self.me()["port"], tok, safe)

    def serve(self, h, head=False):
        """GET / HEAD /link/stream/<token>/<name>: the file, with byte ranges."""
        m = re.match(r"^/link/stream/([A-Za-z0-9_-]+)", h.path)
        with self.lock:
            t = self.tokens.get(m.group(1)) if m else None
        if not t or t["until"] < time.time():
            h.send_response(404)
            h.send_header("Content-Length", "0")
            h.end_headers()
            return
        data = t.get("data")
        try:
            size = len(data) if data is not None else os.path.getsize(t["path"])
        except OSError:
            h.send_response(404)
            h.send_header("Content-Length", "0")
            h.end_headers()
            return
        start, end = 0, size - 1
        rng = h.headers.get("Range")
        partial = False
        if rng:
            mm = re.match(r"bytes=(\d*)-(\d*)", rng.strip())
            if mm and (mm.group(1) or mm.group(2)):
                if mm.group(1):
                    start = int(mm.group(1))
                    end = int(mm.group(2)) if mm.group(2) else size - 1
                else:
                    start = max(0, size - int(mm.group(2)))
                end = min(end, size - 1)
                partial = True
                if start > end or start >= size:
                    h.send_response(416)
                    h.send_header("Content-Range", "bytes */%d" % size)
                    h.send_header("Content-Length", "0")
                    h.end_headers()
                    return
        h.send_response(206 if partial else 200)
        h.send_header("Content-Type", t["mime"])
        h.send_header("Accept-Ranges", "bytes")
        h.send_header("Content-Length", str(end - start + 1))
        if partial:
            h.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        # what DLNA TVs look for before they agree to play and seek
        h.send_header("transferMode.dlna.org", "Streaming")
        h.send_header("contentFeatures.dlna.org", "DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000")
        h.send_header("Access-Control-Allow-Origin", "*")
        h.end_headers()
        if head:
            return
        try:
            if data is not None:
                h.wfile.write(data[start:end + 1])
                return
            with open(t["path"], "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(65536, left))
                    if not chunk:
                        break
                    h.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    # ---- asking the device we play on to do something ----
    def tell(self, peer, cmd, timeout=4, arg=None):
        """A guest player telling the device that controls it to skip (next / prev), that it "left", or a
        like or rating given here ("mark")."""
        import json
        url = "http://%s:%s/link/cmd" % (peer["host"], peer.get("port") or DEFAULT_PORT)
        body = {"code": peer.get("code", ""), "from": self.me(), "cmd": cmd}
        if arg is not None:
            body["arg"] = arg
        try:
            request(url, method="POST", headers={"Content-Type": "application/json"},
                    body=json.dumps(body), timeout=timeout)
            return True
        except NetError:
            return False
