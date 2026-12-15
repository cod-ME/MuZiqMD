"""Sync between your devices (same protocol as the Android app).

Each device's event log is append-only and numbered, so a sync is "send what
they lack, take what I lack" — nothing to merge. The desktop app runs a small
sync server on the LAN (port 47800, protected by a 6-digit pairing code) and
answers discovery broadcasts (UDP 47801); it can also sync *to* other devices.
"""
import hmac
import json
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .online import NetError, request
from .store import read_json, write_json

DISCOVERY_PORT = 47801
DEFAULT_PORT = 47800


_IFF_UP, _IFF_LOOPBACK, _IFF_POINTOPOINT, _IFF_RUNNING = 0x1, 0x8, 0x10, 0x40


def lan_interfaces():
    """[(address, broadcast)] for every IPv4 network this computer is really on (Linux).
    Skips loopback and point-to-point links: VPN tunnels (WireGuard, tun) are point-to-point, and
    their address is not on the Wi-Fi/Ethernet network the other devices share. Empty elsewhere."""
    try:
        import fcntl
        import ipaddress
        import struct
    except ImportError:
        return []
    found = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for _, name in socket.if_nameindex():
            req = struct.pack("256s", name.encode()[:15])
            try:
                flags = struct.unpack("H", fcntl.ioctl(s.fileno(), 0x8913, req)[16:18])[0]   # SIOCGIFFLAGS
                if (flags & (_IFF_UP | _IFF_RUNNING)) != (_IFF_UP | _IFF_RUNNING):
                    continue
                if flags & (_IFF_LOOPBACK | _IFF_POINTOPOINT):
                    continue
                addr = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8915, req)[20:24])     # SIOCGIFADDR
                mask = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x891b, req)[20:24])     # SIOCGIFNETMASK
            except OSError:
                continue    # down, or no IPv4 address
            net = ipaddress.IPv4Network("%s/%s" % (addr, mask), strict=False)
            found.append((addr, str(net.broadcast_address)))
    except OSError:
        return []
    finally:
        s.close()
    return found


def local_addresses():
    nics = lan_interfaces()
    if nics:
        # Don't ask "which way would I go to 10.255.255.255?": behind a VPN the answer is the
        # tunnel, and broadcasts/scans then go into the VPN instead of onto this network.
        return sorted({a for a, _ in nics})
    addrs = set()
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("10.255.255.255", 1))
        addrs.add(probe.getsockname()[0])
        probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if not info[4][0].startswith("127."):
                addrs.add(info[4][0])
    except OSError:
        pass
    return sorted(addrs)


# ---------------- client ----------------
class Unreachable(NetError):
    """Nothing answered at the address we have for that device."""


def _call(peer, path, payload, timeout=20):
    url = "http://%s:%s%s" % (peer["host"], peer.get("port") or DEFAULT_PORT, path)
    try:
        status, body = request(url, method="POST", headers={"Content-Type": "application/json"},
                               body=json.dumps(dict(payload, code=peer.get("code", ""))), timeout=timeout)
    except NetError as e:
        raise Unreachable("Can’t reach %s:%s — %s" % (peer["host"], peer.get("port") or DEFAULT_PORT, e)) from e
    if status == 403:
        raise NetError("Pairing code rejected by " + peer["host"])
    if status == 429:
        raise NetError("Too many wrong codes — wait 5 minutes")
    if status != 200:
        raise NetError("Sync failed (HTTP %d)" % status)
    return json.loads(body)


def sync_with(peer, store, device):
    me = {"id": device.id, "name": device.name}
    have = store.have()
    remote = _call(peer, "/sync/have", {"from": me}, timeout=6)   # quick: is it there at all?
    send = []
    for dev, n in have.items():
        theirs = (remote.get("have") or {}).get(dev, 0)
        if n > theirs:
            send.extend(store.get(dev, theirs))
    res = _call(peer, "/sync/exchange", {"from": me, "have": have, "events": send}, timeout=90)
    received = store.import_events(res.get("events") or []) if res.get("events") else 0
    return {"sent": len(send), "received": received, "peer": remote.get("device") or {}}


def scan_lan(port=DEFAULT_PORT, self_id=None, timeout=0.45):
    """When the broadcast goes unanswered (some routers block it): knock on `port` at every address
    of this network (a /24) and see who's a MuZiqMD. Takes a second or two."""
    from concurrent.futures import ThreadPoolExecutor
    mine = set(local_addresses())
    hosts = []
    for ip in mine:
        if ip.startswith("127."):
            continue
        base = ip.rsplit(".", 1)[0] + "."
        hosts += [base + str(i) for i in range(1, 255) if base + str(i) not in mine]

    def ping(host):
        try:
            status, body = request("http://%s:%d/sync/ping" % (host, port), timeout=timeout)
            o = json.loads(body) if status == 200 else None
        except (NetError, ValueError):
            return None
        if o and o.get("app") == "muziqmd" and o.get("id") != self_id:
            o["host"], o["port"] = host, port
            return o
        return None
    found = {}
    with ThreadPoolExecutor(max_workers=64, thread_name_prefix="muziqmd-scan") as ex:
        for o in ex.map(ping, sorted(set(hosts))):
            if o:
                found[o["id"]] = o
    return list(found.values())


def find_peer(peer, self_id):
    """A paired device that moved to another address (routers hand out new ones): find where it is now,
    by its id (or its name, for devices paired before ids were kept)."""
    def match(o):
        return o.get("id") == peer["id"] if peer.get("id") else bool(peer.get("name") and o.get("name") == peer["name"])
    for o in discover(self_id):
        if match(o):
            return o
    for o in scan_lan(peer.get("port") or DEFAULT_PORT, self_id):
        if match(o):
            return o
    return None


def sync_peer(peer, store, device):
    """Sync with a paired device; if it can't be reached where it was, look for it and try again.
    Updates peer["host"] / ["port"] when it moved, and peer["id"] once known."""
    try:
        r = sync_with(peer, store, device)
    except Unreachable:
        hit = find_peer(peer, device.id)
        if hit and (hit["host"], hit.get("port") or DEFAULT_PORT) != (peer["host"], peer.get("port") or DEFAULT_PORT):
            peer["host"], peer["port"] = hit["host"], hit.get("port") or peer.get("port") or DEFAULT_PORT
            r = sync_with(peer, store, device)
            r["moved"] = True
        else:
            time.sleep(1.5)     # perhaps Wi-Fi was still waking up: one more go
            try:
                r = sync_with(peer, store, device)
            except Unreachable as e:
                raise Unreachable("Couldn’t find %s on this network. Is it on the same Wi-Fi, with MuZiqMD open?"
                                  % (peer.get("name") or peer["host"])) from e
    if (r.get("peer") or {}).get("id"):
        peer["id"] = r["peer"]["id"]
    return r


def discover(self_id, timeout=1.2):
    found = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(0.2)
    targets = {"255.255.255.255", "127.0.0.1"}
    nics = lan_interfaces()
    # Each network's own broadcast address leaves on that network's card, VPN or not;
    # 255.255.255.255 follows the default route, which a VPN points into its tunnel.
    targets.update(b for _, b in nics)
    if not nics:
        for ip in local_addresses():
            parts = ip.split(".")
            targets.add(".".join(parts[:3] + ["255"]))  # usual /24 home network
    for t in targets:
        try:
            s.sendto(b"MUZIQMD_DISCOVER", (t, DISCOVERY_PORT))
        except OSError:
            pass
    end = time.time() + timeout
    while time.time() < end:
        try:
            data, addr = s.recvfrom(1024)
        except socket.timeout:
            continue
        except OSError:
            break
        try:
            o = json.loads(data)
        except ValueError:
            continue
        if o.get("app") == "muziqmd" and o.get("id") != self_id and o.get("id") not in found:
            o["host"] = addr[0]
            found[o["id"]] = o
    s.close()
    return list(found.values())


# ---------------- server ----------------
class SyncServer:
    """LAN sync server + discovery responder. on_synced(imported, peer_name) runs on a server thread."""

    def __init__(self, cfg, store, device, on_synced=None):
        self.cfg, self.store, self.device = cfg, store, device
        self.on_synced = on_synced or (lambda n, name: None)
        self.path = cfg + "/sync.json"
        self.conf = read_json(self.path, {}) or {}
        if not str(self.conf.get("code", "")).isdigit() or len(str(self.conf.get("code"))) != 6:
            self.conf["code"] = "%06d" % secrets.randbelow(1000000)
        self.conf.setdefault("port", DEFAULT_PORT)
        self.conf.setdefault("enabled", True)
        write_json(self.path, self.conf)
        self.httpd = None
        self.error = None
        self.link = None          # core.link.Link: connected devices and playing between them
        self.failures = {}
        self._disc = None

    def status(self):
        return {"enabled": self.conf.get("enabled", True), "running": self.httpd is not None, "port": self.conf["port"],
                "code": self.conf["code"], "addresses": local_addresses(), "error": self.error}

    def configure(self, enabled=None, port=None, regenerate=False):
        if regenerate:
            self.conf["code"] = "%06d" % secrets.randbelow(1000000)
        if enabled is not None:
            self.conf["enabled"] = bool(enabled)
        if port and 1024 <= int(port) <= 65535:
            self.conf["port"] = int(port)
        write_json(self.path, self.conf)
        self.restart()
        return self.status()

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None

    def restart(self):
        self.stop()
        self.error = None
        if not self.conf.get("enabled", True):
            return
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def reply(self, status, obj):
                body = json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/sync/ping":
                    return self.reply(200, {"app": "muziqmd", "id": server.device.id, "name": server.device.name})
                if self.path.startswith("/link/stream/") and server.link:
                    return server.link.serve(self)
                self.reply(404, {"error": "not found"})

            def do_HEAD(self):
                if self.path.startswith("/link/stream/") and server.link:
                    return server.link.serve(self, head=True)
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self):
                ip = self.client_address[0]
                fails = server.failures.get(ip, (0, 0))
                if fails[0] >= 8 and time.time() - fails[1] < 300:
                    return self.reply(429, {"error": "too many wrong codes, wait 5 minutes"})
                n = int(self.headers.get("Content-Length") or 0)
                if n > 128 << 20:
                    return self.reply(413, {"error": "too large"})
                try:
                    data = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    return self.reply(400, {"error": "bad json"})
                if not hmac.compare_digest(str(data.get("code", "")), server.conf["code"]):
                    server.failures[ip] = (fails[0] + 1, time.time())
                    return self.reply(403, {"error": "wrong pairing code"})
                server.failures.pop(ip, None)
                me = {"id": server.device.id, "name": server.device.name}
                if self.path.startswith("/link/") and server.link:
                    status, obj = server.link.handle(self.path, data, ip)
                    return self.reply(status, obj)
                if self.path == "/sync/have":
                    return self.reply(200, {"device": me, "have": server.store.have()})
                if self.path == "/sync/exchange":
                    imported = server.store.import_events(data.get("events") or [])
                    theirs = data.get("have") or {}
                    out = []
                    for dev, count in server.store.have().items():
                        t = int(theirs.get(dev, 0) or 0)
                        if count > t:
                            out.extend(server.store.get(dev, t))
                    server.on_synced(imported, (data.get("from") or {}).get("name"))
                    return self.reply(200, {"device": me, "imported": imported, "events": out})
                self.reply(404, {"error": "not found"})

        try:
            httpd = ThreadingHTTPServer(("0.0.0.0", self.conf["port"]), Handler)
        except OSError as e:
            self.error = "Port %d is busy (%s)" % (self.conf["port"], e.strerror)
            return
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True, name="sync-server").start()
        self.httpd = httpd
        if self._disc is None:
            self._start_discovery()

    def _start_discovery(self):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", DISCOVERY_PORT))
        except OSError:
            return  # another MuZiqMD on this computer already answers
        self._disc = sock

        def run():
            while True:
                try:
                    data, addr = sock.recvfrom(256)
                except OSError:
                    return
                if data.strip() == b"MUZIQMD_DISCOVER" and self.httpd is not None:
                    reply = json.dumps({"app": "muziqmd", "id": self.device.id, "name": self.device.name,
                                        "port": self.conf["port"]}).encode()
                    try:
                        sock.sendto(reply, addr)
                    except OSError:
                        pass
        threading.Thread(target=run, daemon=True, name="sync-discovery").start()
