"""Other places to play: your other MuZiqMD devices, DLNA TVs and speakers, and Chromecasts.

Each output is a "renderer": it is told what to play (a web address this device serves, or a podcast's
own address) and is then sent play / pause / seek / volume, and asked where it is. The player here keeps
the queue and moves on when a song ends, so the renderer never needs to know about your library.

    MuZiqMD device   HTTP + JSON on its link server (port 47800), with its pairing code
    DLNA / UPnP      SSDP to find it, then SOAP to AVTransport and RenderingControl
    Chromecast       mDNS to find it (_googlecast._tcp), then the Cast v2 protocol (TLS on 8009, framed
                     protobuf messages, JSON payloads) with the Default Media Receiver
"""
import json
import re
import socket
import ssl
import struct
import threading
import time
import urllib.parse
from xml.sax.saxutils import escape

from .online import NetError, request

# state names every output reports
PLAYING, PAUSED, STOPPED, LOADING = "playing", "paused", "stopped", "loading"


class OutputError(Exception):
    pass


def lan_ip_for(host):
    """This device's address as `host` would reach it (the interface on its network)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect((host, 9))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def hms(t):
    t = max(0, int(t))
    return "%d:%02d:%02d" % (t // 3600, t // 60 % 60, t % 60)


def secs(text):
    """'0:03:21' or '00:03:21.500' -> seconds."""
    try:
        parts = [float(x) for x in (text or "").split(":")]
    except ValueError:
        return 0.0
    out = 0.0
    for p in parts:
        out = out * 60 + p
    return out


class Output:
    kind = ""
    id = ""
    name = ""

    def describe(self):
        return {"id": self.id, "name": self.name, "kind": self.kind}

    def load(self, url, meta, start=0.0, play=True):
        raise NotImplementedError

    def play(self):
        raise NotImplementedError

    def pause(self):
        raise NotImplementedError

    def stop(self):
        pass

    def seek(self, t):
        raise NotImplementedError

    def set_volume(self, v):
        pass

    def status(self):
        """-> {"state", "pos", "dur", "ended"} (ended: the song played to its end since it was loaded)."""
        raise NotImplementedError

    def close(self):
        pass


# ---------------------------------------------------------------- your other MuZiqMD devices
class PeerOutput(Output):
    kind = "device"

    def __init__(self, peer, me):
        self.peer, self.me = peer, me     # me: {"id", "name", "port", "code"}
        self.id = "dev:" + (peer.get("id") or peer["host"])
        self.name = peer.get("name") or peer["host"]

    def _post(self, path, payload, timeout=8):
        url = "http://%s:%s%s" % (self.peer["host"], self.peer.get("port") or 47800, path)
        try:
            status, body = request(url, method="POST", headers={"Content-Type": "application/json"},
                                   body=json.dumps(dict(payload, code=self.peer.get("code", ""), **{"from": self.me})),
                                   timeout=timeout)
        except NetError as e:
            raise OutputError("Can’t reach %s" % self.name) from e
        if status == 403:
            raise OutputError("%s didn’t accept the pairing code. Pair again in Settings." % self.name)
        if status != 200:
            raise OutputError("%s answered HTTP %d" % (self.name, status))
        try:
            return json.loads(body)
        except ValueError:
            return {}

    def load(self, url, meta, start=0.0, play=True):
        self._post("/link/play", {"url": url, "meta": meta, "start": start, "play": play}, timeout=12)

    def play(self):
        """Play; False when it isn't playing for us any more (its own music, or it was restarted). An older
        MuZiqMD doesn't say, and counts as yes."""
        return bool(self._post("/link/cmd", {"cmd": "play"}).get("session", True))

    def pause(self):
        self._post("/link/cmd", {"cmd": "pause"})

    def stop(self):
        try:
            self._post("/link/cmd", {"cmd": "stop"}, timeout=4)
        except OutputError:
            pass

    def seek(self, t):
        self._post("/link/cmd", {"cmd": "seek", "arg": float(t)})

    def set_volume(self, v):
        self._post("/link/cmd", {"cmd": "volume", "arg": float(v)})

    def send_marks(self, url, marks):
        """The song's like and rating changed here: show it there too."""
        self._post("/link/cmd", {"cmd": "marks", "arg": dict(marks, url=url)})

    def send_wave(self, url, peaks_b64):
        """The song's waveform (1000 bytes, base64), so the other device's seek bar shows it too."""
        self._post("/link/cmd", {"cmd": "wave", "arg": {"url": url, "peaks": peaks_b64}})

    def status(self):
        o = self._post("/link/state", {}, timeout=4)
        return {"state": o.get("state") or STOPPED, "pos": float(o.get("pos") or 0), "dur": float(o.get("dur") or 0),
                "ended": bool(o.get("ended")), "gone": not o.get("session", True), "blocked": bool(o.get("blocked"))}


# ---------------------------------------------------------------- DLNA / UPnP renderers
SSDP_ADDR = ("239.255.255.250", 1900)
AVT = "urn:schemas-upnp-org:service:AVTransport:1"
RC = "urn:schemas-upnp-org:service:RenderingControl:1"


def _xml_text(xml, tag):
    m = re.search(r"<(?:\w+:)?%s(?:\s[^>]*)?>(.*?)</(?:\w+:)?%s>" % (tag, tag), xml, re.S)
    return m.group(1).strip() if m else ""


def _unxml(s):
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def ssdp_search(timeout=2.5, st=AVT):
    """Locations of the UPnP devices on this network that can play media (one per device)."""
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\nST: %s\r\n\r\n" % st).encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    s.settimeout(0.3)
    found = {}
    try:
        for _ in range(2):
            s.sendto(msg, SSDP_ADDR)
        end = time.time() + timeout
        while time.time() < end:
            try:
                data, addr = s.recvfrom(4096)
            except socket.timeout:
                continue
            text = data.decode("utf-8", "replace")
            loc = re.search(r"^location:\s*(\S+)", text, re.I | re.M)
            usn = re.search(r"^usn:\s*(\S+)", text, re.I | re.M)
            if loc:
                key = (usn.group(1).split("::")[0] if usn else loc.group(1))
                found.setdefault(key, loc.group(1))
    except OSError:
        pass
    finally:
        s.close()
    return list(found.values())


def dlna_describe(location):
    """Read a renderer's description: its name and where to send AVTransport / RenderingControl."""
    status, xml = request(location, timeout=4)
    if status != 200:
        return None
    name = _unxml(_xml_text(xml, "friendlyName")) or urllib.parse.urlsplit(location).hostname
    udn = _xml_text(xml, "UDN") or location
    base = _xml_text(xml, "URLBase") or location
    ctl = {}
    for svc in re.findall(r"<(?:\w+:)?service>(.*?)</(?:\w+:)?service>", xml, re.S):
        stype = _xml_text(svc, "serviceType")
        url = urllib.parse.urljoin(base, _xml_text(svc, "controlURL"))
        if "AVTransport" in stype:
            ctl["avt"], ctl["avt_type"] = url, stype
        elif "RenderingControl" in stype:
            ctl["rc"], ctl["rc_type"] = url, stype
    if "avt" not in ctl:
        return None
    return {"name": name, "udn": udn, "location": location, **ctl}


def didl(url, meta, mime):
    title = escape(meta.get("title") or "")
    artist = escape(meta.get("artist") or "")
    album = escape(meta.get("album") or "")
    art = ("<upnp:albumArtURI>%s</upnp:albumArtURI>" % escape(meta["art"])) if meta.get("art") else ""
    dur = ' duration="%s.000"' % hms(meta["dur"]) if meta.get("dur") else ""
    return ('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
            '<item id="1" parentID="0" restricted="1"><dc:title>%s</dc:title><dc:creator>%s</dc:creator>'
            '<upnp:artist>%s</upnp:artist><upnp:album>%s</upnp:album>%s<upnp:class>object.item.audioItem.musicTrack</upnp:class>'
            '<res protocolInfo="http-get:*:%s:*"%s>%s</res></item></DIDL-Lite>') % (
        title, artist, artist, album, art, mime, dur, escape(url))


class DlnaOutput(Output):
    kind = "dlna"

    def __init__(self, desc):
        self.d = desc
        self.id = "dlna:" + desc["udn"]
        self.name = desc["name"]
        self.loaded = None
        self.seen_playing = False
        self.last_pos = 0.0

    def _soap(self, which, action, args, timeout=8):
        url, stype = (self.d["avt"], self.d["avt_type"]) if which == "avt" else (self.d.get("rc"), self.d.get("rc_type", RC))
        if not url:
            return ""
        body = "".join("<%s>%s</%s>" % (k, escape(str(v)), k) for k, v in args)
        env = ('<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
               's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><u:%s xmlns:u="%s">%s</u:%s></s:Body></s:Envelope>'
               % (action, stype, body, action))
        try:
            status, text = request(url, method="POST", body=env, timeout=timeout, headers={
                "Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": '"%s#%s"' % (stype, action)})
        except NetError as e:
            raise OutputError("Can’t reach %s" % self.name) from e
        if status != 200:
            err = _xml_text(text, "errorDescription") or ("HTTP %d" % status)
            raise OutputError("%s: %s failed (%s)" % (self.name, action, err))
        return text

    def load(self, url, meta, start=0.0, play=True):
        mime = meta.get("mime") or "audio/mpeg"
        try:
            self._soap("avt", "Stop", [("InstanceID", 0)], timeout=4)
        except OutputError:
            pass
        self._soap("avt", "SetAVTransportURI", [("InstanceID", 0), ("CurrentURI", url), ("CurrentURIMetaData", didl(url, meta, mime))], timeout=12)
        self.loaded, self.seen_playing, self.last_pos = url, False, 0.0
        if play:
            self.play()
        if start > 1:
            # some renderers only seek once they're playing
            for _ in range(10):
                if self.status()["state"] in (PLAYING, PAUSED):
                    break
                time.sleep(0.4)
            try:
                self.seek(start)
            except OutputError:
                pass

    def play(self):
        self._soap("avt", "Play", [("InstanceID", 0), ("Speed", 1)])

    def pause(self):
        self._soap("avt", "Pause", [("InstanceID", 0)])

    def stop(self):
        try:
            self._soap("avt", "Stop", [("InstanceID", 0)], timeout=4)
        except OutputError:
            pass
        self.loaded = None

    def seek(self, t):
        self._soap("avt", "Seek", [("InstanceID", 0), ("Unit", "REL_TIME"), ("Target", hms(t))])

    def set_volume(self, v):
        self._soap("rc", "SetVolume", [("InstanceID", 0), ("Channel", "Master"), ("DesiredVolume", int(round(v * 100)))])

    def status(self):
        info = self._soap("avt", "GetTransportInfo", [("InstanceID", 0)], timeout=4)
        st = _xml_text(info, "CurrentTransportState").upper()
        pos = self._soap("avt", "GetPositionInfo", [("InstanceID", 0)], timeout=4)
        t, d = secs(_xml_text(pos, "RelTime")), secs(_xml_text(pos, "TrackDuration"))
        state = {"PLAYING": PLAYING, "PAUSED_PLAYBACK": PAUSED, "PAUSED_RECORDING": PAUSED,
                 "TRANSITIONING": LOADING}.get(st, STOPPED)
        ended = False
        if state == PLAYING:
            self.seen_playing = True
            self.last_pos = t
        elif state == STOPPED and self.seen_playing and self.loaded:
            # stopped by itself after playing: the song ended (or someone pressed stop on the TV)
            ended = True
            self.seen_playing = False
        return {"state": state, "pos": t, "dur": d, "ended": ended}


def find_dlna(timeout=2.5):
    out = []
    for loc in ssdp_search(timeout):
        try:
            d = dlna_describe(loc)
        except (NetError, OSError):
            d = None
        if d:
            out.append(DlnaOutput(d))
    return out


# ---------------------------------------------------------------- Chromecast
MDNS_ADDR = ("224.0.0.251", 5353)
CAST_SERVICE = "_googlecast._tcp.local"
MEDIA_APP = "CC1AD845"          # Google's Default Media Receiver
NS_CONN = "urn:x-cast:com.google.cast.tp.connection"
NS_HEART = "urn:x-cast:com.google.cast.tp.heartbeat"
NS_RECV = "urn:x-cast:com.google.cast.receiver"
NS_MEDIA = "urn:x-cast:com.google.cast.media"


def _dns_name(name):
    out = b""
    for part in name.rstrip(".").split("."):
        b = part.encode("utf-8")
        out += bytes([len(b)]) + b
    return out + b"\0"


def _read_name(data, i):
    labels, jumped, end = [], False, i
    for _ in range(64):
        n = data[i]
        if n == 0:
            i += 1
            break
        if n & 0xC0 == 0xC0:
            ptr = struct.unpack(">H", data[i:i + 2])[0] & 0x3FFF
            if not jumped:
                end = i + 2
            jumped = True
            i = ptr
            continue
        labels.append(data[i + 1:i + 1 + n].decode("utf-8", "replace"))
        i += 1 + n
    return ".".join(labels), (end if jumped else i)


def parse_dns(data):
    """-> list of (name, type, rdata-decoded) for every answer / additional record."""
    qd, an, ns, ar = struct.unpack(">HHHH", data[4:12])
    i = 12
    for _ in range(qd):
        _, i = _read_name(data, i)
        i += 4
    out = []
    for _ in range(an + ns + ar):
        name, i = _read_name(data, i)
        rtype, _cls, _ttl, rdlen = struct.unpack(">HHIH", data[i:i + 10])
        i += 10
        rd = data[i:i + rdlen]
        if rtype == 12:                    # PTR
            val = _read_name(data, i)[0]
        elif rtype == 33:                  # SRV
            port = struct.unpack(">H", rd[4:6])[0]
            val = (_read_name(data, i + 6)[0], port)
        elif rtype == 1 and rdlen == 4:    # A
            val = socket.inet_ntoa(rd)
        elif rtype == 16:                  # TXT
            val, j = {}, 0
            while j < len(rd):
                n = rd[j]
                kv = rd[j + 1:j + 1 + n].decode("utf-8", "replace")
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    val[k] = v
                j += 1 + n
        else:
            val = None
        out.append((name, rtype, val))
        i += rdlen
    return out


def mdns_browse(service=CAST_SERVICE, timeout=2.5):
    """Chromecasts (and speakers / TVs with Cast built in) on this network: [{name, host, port, id}]."""
    q = struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0) + _dns_name(service) + struct.pack(">HH", 12, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
    s.settimeout(0.3)
    recs = []
    try:
        for _ in range(2):
            s.sendto(q, MDNS_ADDR)
        end = time.time() + timeout
        while time.time() < end:
            try:
                data, addr = s.recvfrom(9000)
            except socket.timeout:
                continue
            try:
                recs += [(r, addr[0]) for r in parse_dns(data)]
            except (IndexError, struct.error, UnicodeDecodeError):
                continue
    except OSError:
        pass
    finally:
        s.close()
    srv, txt, addrs, inst = {}, {}, {}, set()
    for (name, rtype, val), src in recs:
        if rtype == 12 and name.lower() == service.lower() and val:
            inst.add(val)
        elif rtype == 33 and val:
            srv[name] = (val, src)
        elif rtype == 16 and val is not None:
            txt[name] = val
        elif rtype == 1 and val:
            addrs[name] = val
    out = []
    for name in inst | set(srv):
        if name not in srv:
            continue
        (target, port), src = srv[name]
        t = txt.get(name, {})
        host = addrs.get(target) or src
        out.append({"name": t.get("fn") or name.split(".")[0], "host": host, "port": port, "id": t.get("id") or name})
    return out


def _varint(n):
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out += bytes([b | 0x80])
        else:
            return out + bytes([b])


def cast_encode(src, dst, ns, payload):
    """A CastMessage (protobuf) with a JSON payload, with its 4-byte length in front."""
    def s(field, text):
        b = text.encode("utf-8")
        return bytes([field << 3 | 2]) + _varint(len(b)) + b
    body = bytes([1 << 3]) + _varint(0) + s(2, src) + s(3, dst) + s(4, ns) + bytes([5 << 3]) + _varint(0) + \
        s(6, json.dumps(payload, separators=(",", ":")))
    return struct.pack(">I", len(body)) + body


def cast_decode(body):
    """-> (source, destination, namespace, payload text) of one CastMessage."""
    i, f = 0, {}
    while i < len(body):
        key = body[i]
        i += 1
        field, wt = key >> 3, key & 7
        if wt == 0:
            v, shift = 0, 0
            while True:
                b = body[i]
                i += 1
                v |= (b & 0x7F) << shift
                shift += 7
                if not b & 0x80:
                    break
            f[field] = v
        elif wt == 2:
            n, shift = 0, 0
            while True:
                b = body[i]
                i += 1
                n |= (b & 0x7F) << shift
                shift += 7
                if not b & 0x80:
                    break
            f[field] = body[i:i + n]
            i += n
        else:
            break
    t = lambda k: f.get(k, b"").decode("utf-8", "replace") if isinstance(f.get(k, b""), bytes) else ""  # noqa: E731
    return t(2), t(3), t(4), t(6)


class CastOutput(Output):
    kind = "cast"

    def __init__(self, info):
        self.info = info
        self.id = "cast:" + info["id"]
        self.name = info["name"]
        self.sock = None
        self.lock = threading.Lock()
        self.req = 0
        self.transport = None
        self.session = None          # media session id
        self.media = {}              # the last MEDIA_STATUS
        self.waiters = {}            # requestId -> Event
        self.replies = {}
        self.alive = False
        self.loaded = None
        self.seen_playing = False

    # -- connection --
    def _connect(self):
        if self.sock is not None and self.alive:
            return
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE       # Cast devices use their own certificates
        try:
            raw = socket.create_connection((self.info["host"], self.info.get("port") or 8009), timeout=6)
            self.sock = ctx.wrap_socket(raw)
        except (OSError, ssl.SSLError) as e:
            raise OutputError("Can’t reach %s" % self.name) from e
        self.alive = True
        self._send("sender-0", "receiver-0", NS_CONN, {"type": "CONNECT"})
        threading.Thread(target=self._reader, daemon=True, name="muziqmd-cast").start()
        threading.Thread(target=self._heartbeat, daemon=True, name="muziqmd-cast-ping").start()

    def _send(self, src, dst, ns, payload):
        data = cast_encode(src, dst, ns, payload)
        with self.lock:
            try:
                self.sock.sendall(data)
            except (OSError, AttributeError) as e:
                self.alive = False
                raise OutputError("Lost the connection to %s" % self.name) from e

    def _request(self, dst, ns, payload, timeout=8, wait=True):
        self.req += 1
        rid = self.req
        payload = dict(payload, requestId=rid)
        ev = threading.Event()
        self.waiters[rid] = ev
        self._send("sender-0", dst, ns, payload)
        if not wait:
            return None
        if not ev.wait(timeout):
            self.waiters.pop(rid, None)
            raise OutputError("%s didn’t answer" % self.name)
        self.waiters.pop(rid, None)
        return self.replies.pop(rid, {})

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise OSError("closed")
            buf += chunk
        return buf

    def _reader(self):
        sock = self.sock
        try:
            sock.settimeout(None)
            while self.alive and sock is self.sock:
                n = struct.unpack(">I", self._recv_exact(4))[0]
                if n > 1 << 20:
                    break
                src, dst, ns, text = cast_decode(self._recv_exact(n))
                try:
                    msg = json.loads(text) if text else {}
                except ValueError:
                    continue
                kind = msg.get("type")
                if ns == NS_HEART and kind == "PING":
                    self._send("sender-0", src, NS_HEART, {"type": "PONG"})
                    continue
                if ns == NS_CONN and kind == "CLOSE":
                    if src == self.transport:
                        self.transport, self.session = None, None
                    continue
                if kind == "MEDIA_STATUS" and msg.get("status"):
                    st = msg["status"][0]
                    self.session = st.get("mediaSessionId", self.session)
                    self.media = st
                    if st.get("playerState") == "PLAYING":
                        self.seen_playing = True
                elif kind == "MEDIA_STATUS":
                    self.media = {}
                rid = msg.get("requestId")
                if rid and rid in self.waiters:
                    self.replies[rid] = msg
                    self.waiters[rid].set()
        except (OSError, ssl.SSLError, struct.error):
            pass
        self.alive = False

    def _heartbeat(self):
        while self.alive:
            time.sleep(5)
            try:
                self._send("sender-0", "receiver-0", NS_HEART, {"type": "PING"})
            except OutputError:
                return

    def _launch(self):
        st = self._request("receiver-0", NS_RECV, {"type": "GET_STATUS"})
        app = self._media_app(st)
        if not app:
            st = self._request("receiver-0", NS_RECV, {"type": "LAUNCH", "appId": MEDIA_APP}, timeout=20)
            app = self._media_app(st)
            for _ in range(20):
                if app:
                    break
                time.sleep(0.5)
                app = self._media_app(self._request("receiver-0", NS_RECV, {"type": "GET_STATUS"}))
        if not app:
            raise OutputError("%s couldn’t start its media player" % self.name)
        if app["transportId"] != self.transport:
            self.transport = app["transportId"]
            self._send("sender-0", self.transport, NS_CONN, {"type": "CONNECT"})

    @staticmethod
    def _media_app(st):
        for a in ((st or {}).get("status") or {}).get("applications") or []:
            if a.get("appId") == MEDIA_APP and a.get("transportId"):
                return a
        return None

    # -- the output --
    def load(self, url, meta, start=0.0, play=True):
        self._connect()
        self._launch()
        md = {"metadataType": 3, "title": meta.get("title") or "", "artist": meta.get("artist") or "",
              "albumName": meta.get("album") or ""}
        if meta.get("art"):
            md["images"] = [{"url": meta["art"]}]
        media = {"contentId": url, "contentType": meta.get("mime") or "audio/mpeg", "streamType": "BUFFERED", "metadata": md}
        if meta.get("dur"):
            media["duration"] = float(meta["dur"])
        self.seen_playing = False
        r = self._request(self.transport, NS_MEDIA, {"type": "LOAD", "media": media, "autoplay": bool(play),
                                                    "currentTime": float(start or 0)}, timeout=25)
        if (r or {}).get("type") in ("LOAD_FAILED", "LOAD_CANCELLED", "INVALID_REQUEST"):
            raise OutputError("%s couldn’t play this song (%s)" % (self.name, r.get("type")))
        self.loaded = url

    def _media(self, payload, timeout=8):
        self._connect()
        if not self.transport:
            self._launch()
        if self.session is None:
            self._request(self.transport, NS_MEDIA, {"type": "GET_STATUS"})
        if self.session is None:
            raise OutputError("Nothing is loaded on %s" % self.name)
        return self._request(self.transport, NS_MEDIA, dict(payload, mediaSessionId=self.session), timeout=timeout)

    def play(self):
        self._media({"type": "PLAY"})

    def pause(self):
        self._media({"type": "PAUSE"})

    def stop(self):
        try:
            if self.alive and self.session is not None:
                self._media({"type": "STOP"}, timeout=3)
        except OutputError:
            pass
        self.loaded = None

    def seek(self, t):
        self._media({"type": "SEEK", "currentTime": float(t)})

    def set_volume(self, v):
        self._connect()
        self._request("receiver-0", NS_RECV, {"type": "SET_VOLUME", "volume": {"level": max(0.0, min(1.0, float(v)))}})

    def status(self):
        self._connect()
        if self.transport:
            try:
                self._request(self.transport, NS_MEDIA, {"type": "GET_STATUS"}, timeout=4)
            except OutputError:
                pass
        m = self.media or {}
        ps = m.get("playerState") or "IDLE"
        state = {"PLAYING": PLAYING, "PAUSED": PAUSED, "BUFFERING": LOADING}.get(ps, STOPPED)
        ended = ps == "IDLE" and m.get("idleReason") == "FINISHED" and self.seen_playing
        if ended:
            self.seen_playing = False
        dur = float(((m.get("media") or {}).get("duration")) or 0)
        return {"state": state, "pos": float(m.get("currentTime") or 0), "dur": dur, "ended": ended}

    def close(self):
        self.alive = False
        try:
            if self.sock:
                self.sock.close()
        except OSError:
            pass
        self.sock = None


def find_casts(timeout=2.5):
    return [CastOutput(i) for i in mdns_browse(timeout=timeout)]


def find_all(timeout=2.5):
    """DLNA renderers and Chromecasts, looked for at the same time."""
    res = {"dlna": [], "cast": []}

    def run(kind, fn):
        try:
            res[kind] = fn(timeout)
        except Exception:  # noqa: BLE001 — a broken device on the network mustn't stop the search
            res[kind] = []
    ts = [threading.Thread(target=run, args=("dlna", find_dlna), daemon=True),
          threading.Thread(target=run, args=("cast", find_casts), daemon=True)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout + 6)
    return res["cast"] + res["dlna"]


MIME = {"mp3": "audio/mpeg", "m4a": "audio/mp4", "mp4": "audio/mp4", "aac": "audio/aac", "flac": "audio/flac",
        "ogg": "audio/ogg", "oga": "audio/ogg", "opus": "audio/ogg", "wav": "audio/wav", "wma": "audio/x-ms-wma",
        "aiff": "audio/aiff", "aif": "audio/aiff", "mka": "audio/x-matroska", "webm": "audio/webm", "alac": "audio/mp4",
        "ape": "audio/x-ape", "wv": "audio/x-wavpack", "dsf": "audio/x-dsf", "mkv": "video/x-matroska", "m4v": "video/mp4"}


def mime_for(path):
    m = re.search(r"\.([A-Za-z0-9]+)$", path or "")
    return MIME.get(m.group(1).lower() if m else "", "audio/mpeg")

