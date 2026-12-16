package app.muziqmd;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.MulticastSocket;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

/** Other places to play: your other MuZiqMD devices, DLNA TVs and speakers, and Chromecasts (the same
 *  protocols as the desktop app's outputs.py). The phone keeps the queue; an output is told what to play
 *  (an address this phone serves) and then play / pause / seek, and asked where it is.
 *  Everything here blocks: call it from a worker thread. */
final class Outputs {
    static final String PLAYING = "playing", PAUSED = "paused", STOPPED = "stopped", LOADING = "loading";

    static final class OutputException extends Exception {
        OutputException(String m) { super(m); }
        OutputException(String m, Throwable t) { super(m, t); }
    }

    static final class Status {
        String state = STOPPED;
        double pos, dur;
        boolean ended, gone, blocked;
    }

    abstract static class Output {
        String id, name, kind, host;
        abstract void load(String url, JSONObject meta, double start, boolean play) throws Exception;
        abstract void play() throws Exception;
        abstract void pause() throws Exception;
        void stop() { }
        abstract void seek(double t) throws Exception;
        void setVolume(double v) throws Exception { }
        abstract Status status() throws Exception;
        void close() { }
        JSONObject describe() {
            JSONObject o = new JSONObject();
            try { o.put("id", id); o.put("name", name); o.put("kind", kind); } catch (Exception ignored) { }
            return o;
        }
    }

    // ------------------------------------------------------------ helpers
    static String hms(double t) {
        int s = (int) Math.max(0, t);
        return String.format(java.util.Locale.ROOT, "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60);
    }

    static double secs(String text) {
        if (text == null) return 0;
        double out = 0;
        for (String p : text.trim().split(":")) {
            try { out = out * 60 + Double.parseDouble(p); } catch (Exception e) { return 0; }
        }
        return out;
    }

    static String esc(String s) {
        if (s == null) return "";
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;");
    }

    static String unesc(String s) {
        return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", "\"").replace("&apos;", "'").replace("&amp;", "&");
    }

    static String xmlText(String xml, String tag) {
        Matcher m = Pattern.compile("<(?:\\w+:)?" + tag + "(?:\\s[^>]*)?>(.*?)</(?:\\w+:)?" + tag + ">", Pattern.DOTALL).matcher(xml);
        return m.find() ? m.group(1).trim() : "";
    }

    /** -> {status, body} */
    static Object[] http(String url, String method, String body, Map<String, String> headers, int timeout) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection(java.net.Proxy.NO_PROXY);
        c.setConnectTimeout(Math.min(timeout, 5000));
        c.setReadTimeout(timeout);
        c.setRequestMethod(method);
        c.setRequestProperty("User-Agent", "MuZiqMD/" + BuildInfo.VERSION + " (Android)");
        if (headers != null) for (Map.Entry<String, String> e : headers.entrySet()) c.setRequestProperty(e.getKey(), e.getValue());
        try {
            if (body != null) {
                byte[] b = body.getBytes(StandardCharsets.UTF_8);
                c.setDoOutput(true);
                c.setFixedLengthStreamingMode(b.length);
                OutputStream o = c.getOutputStream();
                o.write(b);
                o.close();
            }
            int code = c.getResponseCode();
            java.io.InputStream in = code >= 400 ? c.getErrorStream() : c.getInputStream();
            String text = in == null ? "" : new String(Util.readAll(in), StandardCharsets.UTF_8);
            return new Object[]{code, text};
        } finally {
            c.disconnect();
        }
    }

    // ------------------------------------------------------------ your other MuZiqMD devices
    static final class Peer extends Output {
        final JSONObject peer, me;

        Peer(JSONObject peer, JSONObject me) {
            this.peer = peer;
            this.me = me;
            kind = "device";
            id = "dev:" + peer.optString("id", peer.optString("host"));
            name = peer.optString("name", peer.optString("host"));
            host = peer.optString("host");
        }

        JSONObject post(String path, JSONObject payload, int timeout) throws Exception {
            payload.put("code", peer.optString("code"));
            payload.put("from", me);
            Object[] r;
            try {
                Map<String, String> h = new HashMap<>();
                h.put("Content-Type", "application/json");
                r = http("http://" + host + ":" + peer.optInt("port", 47800) + path, "POST", payload.toString(), h, timeout);
            } catch (Exception e) {
                throw new OutputException("Can’t reach " + name, e);
            }
            int code = (Integer) r[0];
            if (code == 403) throw new OutputException(name + " didn’t accept the pairing code. Pair again in Settings.");
            if (code != 200) throw new OutputException(name + " answered HTTP " + code);
            try { return new JSONObject((String) r[1]); } catch (Exception e) { return new JSONObject(); }
        }

        @Override void load(String url, JSONObject meta, double start, boolean play) throws Exception {
            JSONObject o = new JSONObject();
            o.put("url", url); o.put("meta", meta); o.put("start", start); o.put("play", play);
            post("/link/play", o, 12000);
        }
        JSONObject cmd(String c) throws Exception { JSONObject o = new JSONObject(); o.put("cmd", c); return o; }
        @Override void play() throws Exception { post("/link/cmd", cmd("play"), 8000); }
        /** Play, and say whether it's still playing for us (false: its own music, or it was restarted; an
         *  older MuZiqMD doesn't say, and counts as yes). */
        boolean playInSession() throws Exception { return post("/link/cmd", cmd("play"), 8000).optBoolean("session", true); }
        /** The song's like and rating changed here ({url, key, fav, rating}): show it there too. */
        void sendMarks(JSONObject m) throws Exception {
            JSONObject o = cmd("marks");
            o.put("arg", m);
            post("/link/cmd", o, 8000);
        }
        /** The song's waveform (1000 bytes, base64), so the other device's seek bar shows it too. */
        void sendWave(String url, String peaks) throws Exception {
            JSONObject o = cmd("wave");
            JSONObject a = new JSONObject();
            a.put("url", url); a.put("peaks", peaks);
            o.put("arg", a);
            post("/link/cmd", o, 8000);
        }
        @Override void pause() throws Exception { post("/link/cmd", cmd("pause"), 8000); }
        @Override void stop() { try { post("/link/cmd", cmd("stop"), 4000); } catch (Exception ignored) { } }
        @Override void seek(double t) throws Exception { JSONObject o = cmd("seek"); o.put("arg", t); post("/link/cmd", o, 8000); }
        @Override void setVolume(double v) throws Exception { JSONObject o = cmd("volume"); o.put("arg", v); post("/link/cmd", o, 8000); }
        @Override Status status() throws Exception {
            JSONObject o = post("/link/state", new JSONObject(), 4000);
            Status s = new Status();
            s.state = o.optString("state", STOPPED);
            s.pos = o.optDouble("pos", 0);
            s.dur = o.optDouble("dur", 0);
            s.ended = o.optBoolean("ended", false);
            s.gone = !o.optBoolean("session", true);
            s.blocked = o.optBoolean("blocked", false);
            return s;
        }
    }

    // ------------------------------------------------------------ DLNA / UPnP
    static final class Dlna extends Output {
        String avt, avtType, rc, rcType;
        String loaded;
        boolean seenPlaying;

        Dlna() { kind = "dlna"; }

        String soap(boolean transport, String action, String[][] args, int timeout) throws Exception {
            String url = transport ? avt : rc, type = transport ? avtType : rcType;
            if (url == null) return "";
            StringBuilder b = new StringBuilder();
            for (String[] kv : args) b.append('<').append(kv[0]).append('>').append(esc(kv[1])).append("</").append(kv[0]).append('>');
            String env = "<?xml version=\"1.0\" encoding=\"utf-8\"?><s:Envelope xmlns:s=\"http://schemas.xmlsoap.org/soap/envelope/\" "
                    + "s:encodingStyle=\"http://schemas.xmlsoap.org/soap/encoding/\"><s:Body><u:" + action + " xmlns:u=\"" + type + "\">"
                    + b + "</u:" + action + "></s:Body></s:Envelope>";
            Map<String, String> h = new HashMap<>();
            h.put("Content-Type", "text/xml; charset=\"utf-8\"");
            h.put("SOAPACTION", "\"" + type + "#" + action + "\"");
            Object[] r;
            try { r = http(url, "POST", env, h, timeout); } catch (Exception e) { throw new OutputException("Can’t reach " + name, e); }
            if ((Integer) r[0] != 200) {
                String err = xmlText((String) r[1], "errorDescription");
                throw new OutputException(name + ": " + action + " failed (" + (err.isEmpty() ? "HTTP " + r[0] : err) + ")");
            }
            return (String) r[1];
        }

        static String didl(String url, JSONObject meta, String mime) {
            String art = meta.optString("art", "");
            double dur = meta.optDouble("dur", 0);
            return "<DIDL-Lite xmlns=\"urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/\" xmlns:dc=\"http://purl.org/dc/elements/1.1/\" "
                    + "xmlns:upnp=\"urn:schemas-upnp-org:metadata-1-0/upnp/\"><item id=\"1\" parentID=\"0\" restricted=\"1\">"
                    + "<dc:title>" + esc(meta.optString("title")) + "</dc:title><dc:creator>" + esc(meta.optString("artist")) + "</dc:creator>"
                    + "<upnp:artist>" + esc(meta.optString("artist")) + "</upnp:artist><upnp:album>" + esc(meta.optString("album")) + "</upnp:album>"
                    + (art.isEmpty() ? "" : "<upnp:albumArtURI>" + esc(art) + "</upnp:albumArtURI>")
                    + "<upnp:class>object.item.audioItem.musicTrack</upnp:class><res protocolInfo=\"http-get:*:" + mime + ":*\""
                    + (dur > 0 ? " duration=\"" + hms(dur) + ".000\"" : "") + ">" + esc(url) + "</res></item></DIDL-Lite>";
        }

        static final String[][] I0 = {{"InstanceID", "0"}};

        @Override void load(String url, JSONObject meta, double start, boolean play) throws Exception {
            try { soap(true, "Stop", I0, 4000); } catch (Exception ignored) { }
            soap(true, "SetAVTransportURI", new String[][]{{"InstanceID", "0"}, {"CurrentURI", url},
                    {"CurrentURIMetaData", didl(url, meta, meta.optString("mime", "audio/mpeg"))}}, 12000);
            loaded = url;
            seenPlaying = false;
            if (play) play();
            if (start > 1) {
                for (int i = 0; i < 10; i++) {
                    String st = status().state;
                    if (PLAYING.equals(st) || PAUSED.equals(st)) break;
                    Thread.sleep(400);
                }
                try { seek(start); } catch (Exception ignored) { }
            }
        }
        @Override void play() throws Exception { soap(true, "Play", new String[][]{{"InstanceID", "0"}, {"Speed", "1"}}, 8000); }
        @Override void pause() throws Exception { soap(true, "Pause", I0, 8000); }
        @Override void stop() { try { soap(true, "Stop", I0, 4000); } catch (Exception ignored) { } loaded = null; }
        @Override void seek(double t) throws Exception {
            soap(true, "Seek", new String[][]{{"InstanceID", "0"}, {"Unit", "REL_TIME"}, {"Target", hms(t)}}, 8000);
        }
        @Override void setVolume(double v) throws Exception {
            soap(false, "SetVolume", new String[][]{{"InstanceID", "0"}, {"Channel", "Master"}, {"DesiredVolume", String.valueOf(Math.round(v * 100))}}, 8000);
        }
        @Override Status status() throws Exception {
            String st = xmlText(soap(true, "GetTransportInfo", I0, 4000), "CurrentTransportState").toUpperCase(java.util.Locale.ROOT);
            String pos = soap(true, "GetPositionInfo", I0, 4000);
            Status s = new Status();
            s.pos = secs(xmlText(pos, "RelTime"));
            s.dur = secs(xmlText(pos, "TrackDuration"));
            s.state = "PLAYING".equals(st) ? PLAYING : st.startsWith("PAUSED") ? PAUSED : "TRANSITIONING".equals(st) ? LOADING : STOPPED;
            if (PLAYING.equals(s.state)) seenPlaying = true;
            else if (STOPPED.equals(s.state) && seenPlaying && loaded != null) { s.ended = true; seenPlaying = false; }
            return s;
        }

        static Dlna describe(String location) {
            try {
                Object[] r = http(location, "GET", null, null, 4000);
                if ((Integer) r[0] != 200) return null;
                String xml = (String) r[1];
                Dlna d = new Dlna();
                URL loc = new URL(location);
                d.host = loc.getHost();
                d.name = unesc(xmlText(xml, "friendlyName"));
                if (d.name.isEmpty()) d.name = d.host;
                String udn = xmlText(xml, "UDN");
                d.id = "dlna:" + (udn.isEmpty() ? location : udn);
                String base = xmlText(xml, "URLBase");
                URL b = base.isEmpty() ? loc : new URL(base);
                Matcher m = Pattern.compile("<(?:\\w+:)?service>(.*?)</(?:\\w+:)?service>", Pattern.DOTALL).matcher(xml);
                while (m.find()) {
                    String svc = m.group(1), type = xmlText(svc, "serviceType");
                    String ctl = new URL(b, xmlText(svc, "controlURL")).toString();
                    if (type.contains("AVTransport")) { d.avt = ctl; d.avtType = type; }
                    else if (type.contains("RenderingControl")) { d.rc = ctl; d.rcType = type; }
                }
                return d.avt == null ? null : d;
            } catch (Exception e) {
                return null;
            }
        }
    }

    static List<Output> findDlna(int ms) {
        Set<String> locs = new java.util.LinkedHashSet<>();
        Map<String, String> byUsn = new HashMap<>();
        MulticastSocket s = null;
        try {
            s = new MulticastSocket();
            s.setTimeToLive(2);
            s.setSoTimeout(300);
            byte[] msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
                    + "ST: urn:schemas-upnp-org:service:AVTransport:1\r\n\r\n").getBytes(StandardCharsets.US_ASCII);
            InetAddress grp = InetAddress.getByName("239.255.255.250");
            for (int i = 0; i < 2; i++) s.send(new DatagramPacket(msg, msg.length, grp, 1900));
            long end = System.currentTimeMillis() + ms;
            byte[] buf = new byte[4096];
            while (System.currentTimeMillis() < end) {
                DatagramPacket p = new DatagramPacket(buf, buf.length);
                try { s.receive(p); } catch (SocketTimeoutException e) { continue; }
                String text = new String(p.getData(), 0, p.getLength(), StandardCharsets.UTF_8);
                Matcher loc = Pattern.compile("(?im)^location:\\s*(\\S+)").matcher(text);
                Matcher usn = Pattern.compile("(?im)^usn:\\s*(\\S+)").matcher(text);
                if (loc.find()) {
                    String key = usn.find() ? usn.group(1).split("::")[0] : loc.group(1);
                    if (!byUsn.containsKey(key)) { byUsn.put(key, loc.group(1)); locs.add(loc.group(1)); }
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (s != null) s.close();
        }
        List<Output> out = new ArrayList<>();
        for (String l : locs) { Dlna d = Dlna.describe(l); if (d != null) out.add(d); }
        return out;
    }

    // ------------------------------------------------------------ Chromecast
    static final String MEDIA_APP = "CC1AD845";
    static final String NS_CONN = "urn:x-cast:com.google.cast.tp.connection", NS_HEART = "urn:x-cast:com.google.cast.tp.heartbeat",
            NS_RECV = "urn:x-cast:com.google.cast.receiver", NS_MEDIA = "urn:x-cast:com.google.cast.media";

    static byte[] varint(long n) {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        while (true) {
            int b = (int) (n & 0x7F);
            n >>>= 7;
            if (n != 0) o.write(b | 0x80); else { o.write(b); return o.toByteArray(); }
        }
    }

    static void field(ByteArrayOutputStream o, int f, String s) {
        byte[] b = s.getBytes(StandardCharsets.UTF_8);
        o.write(f << 3 | 2);
        byte[] l = varint(b.length);
        o.write(l, 0, l.length);
        o.write(b, 0, b.length);
    }

    /** A CastMessage (protobuf) with a JSON payload, its 4-byte length in front. */
    static byte[] castEncode(String src, String dst, String ns, String payload) {
        ByteArrayOutputStream body = new ByteArrayOutputStream();
        body.write(1 << 3); body.write(0);
        field(body, 2, src);
        field(body, 3, dst);
        field(body, 4, ns);
        body.write(5 << 3); body.write(0);
        field(body, 6, payload);
        byte[] b = body.toByteArray();
        byte[] out = new byte[b.length + 4];
        out[0] = (byte) (b.length >>> 24); out[1] = (byte) (b.length >>> 16); out[2] = (byte) (b.length >>> 8); out[3] = (byte) b.length;
        System.arraycopy(b, 0, out, 4, b.length);
        return out;
    }

    /** -> {source, destination, namespace, payload} */
    static String[] castDecode(byte[] body) {
        String[] f = {"", "", "", "", "", "", "", ""};
        int i = 0;
        while (i < body.length) {
            int key = body[i++] & 0xFF, fld = key >> 3, wt = key & 7;
            long v = 0; int sh = 0;
            while (true) { int b = body[i++] & 0xFF; v |= (long) (b & 0x7F) << sh; sh += 7; if ((b & 0x80) == 0) break; }
            if (wt == 2) {
                if (fld < f.length) f[fld] = new String(body, i, (int) v, StandardCharsets.UTF_8);
                i += (int) v;
            } else if (wt != 0) break;
        }
        return new String[]{f[2], f[3], f[4], f[6]};
    }

    static final class Cast extends Output {
        final int port;
        SSLSocket sock;
        OutputStream os;
        volatile boolean alive;
        final Object wlock = new Object();
        int req = 0;
        String transport;
        Long session;
        volatile JSONObject media = new JSONObject();
        final Map<Integer, Object[]> waiters = new HashMap<>();     // requestId -> {lock, reply}
        boolean seenPlaying;

        Cast(String id, String name, String host, int port) {
            kind = "cast";
            this.id = "cast:" + id;
            this.name = name;
            this.host = host;
            this.port = port;
        }

        synchronized void connect() throws Exception {
            if (sock != null && alive) return;
            try {
                SSLContext ctx = SSLContext.getInstance("TLS");
                ctx.init(null, new TrustManager[]{new X509TrustManager() {   // Cast devices use their own certificates
                    @Override public void checkClientTrusted(X509Certificate[] c, String a) { }
                    @Override public void checkServerTrusted(X509Certificate[] c, String a) { }
                    @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
                }}, null);
                Socket raw = new Socket();
                raw.connect(new InetSocketAddress(host, port), 6000);
                sock = (SSLSocket) ctx.getSocketFactory().createSocket(raw, host, port, true);
                sock.startHandshake();
                os = sock.getOutputStream();
            } catch (Exception e) {
                throw new OutputException("Can’t reach " + name, e);
            }
            alive = true;
            send("receiver-0", NS_CONN, "{\"type\":\"CONNECT\"}");
            final SSLSocket s = sock;
            Thread r = new Thread(new Runnable() { @Override public void run() { reader(s); } }, "muziqmd-cast");
            r.setDaemon(true);
            r.start();
            Thread hb = new Thread(new Runnable() { @Override public void run() {
                while (alive && sock == s) {
                    try { Thread.sleep(5000); send("receiver-0", NS_HEART, "{\"type\":\"PING\"}"); } catch (Exception e) { return; }
                }
            } }, "muziqmd-cast-ping");
            hb.setDaemon(true);
            hb.start();
        }

        void send(String dst, String ns, String payload) throws Exception {
            byte[] b = castEncode("sender-0", dst, ns, payload);
            synchronized (wlock) {
                try { os.write(b); os.flush(); } catch (Exception e) { alive = false; throw new OutputException("Lost the connection to " + name, e); }
            }
        }

        JSONObject request(String dst, String ns, JSONObject payload, int timeout) throws Exception {
            int rid;
            Object[] w = new Object[]{new Object(), null};
            synchronized (waiters) { rid = ++req; waiters.put(rid, w); }
            payload.put("requestId", rid);
            send(dst, ns, payload.toString());
            synchronized (w[0]) {
                long end = System.currentTimeMillis() + timeout;
                while (w[1] == null && System.currentTimeMillis() < end) w[0].wait(Math.max(1, end - System.currentTimeMillis()));
            }
            synchronized (waiters) { waiters.remove(rid); }
            if (w[1] == null) throw new OutputException(name + " didn’t answer");
            return (JSONObject) w[1];
        }

        void reader(SSLSocket s) {
            try {
                DataInputStream in = new DataInputStream(s.getInputStream());
                while (alive && s == sock) {
                    int n = in.readInt();
                    if (n < 0 || n > (1 << 20)) break;
                    byte[] body = new byte[n];
                    in.readFully(body);
                    String[] m = castDecode(body);
                    JSONObject msg;
                    try { msg = new JSONObject(m[3]); } catch (Exception e) { continue; }
                    String type = msg.optString("type");
                    if (NS_HEART.equals(m[2]) && "PING".equals(type)) { send(m[0], NS_HEART, "{\"type\":\"PONG\"}"); continue; }
                    if (NS_CONN.equals(m[2]) && "CLOSE".equals(type)) { if (m[0].equals(transport)) { transport = null; session = null; } continue; }
                    if ("MEDIA_STATUS".equals(type)) {
                        JSONArray st = msg.optJSONArray("status");
                        if (st != null && st.length() > 0) {
                            JSONObject o = st.getJSONObject(0);
                            if (o.has("mediaSessionId")) session = o.getLong("mediaSessionId");
                            media = o;
                            if ("PLAYING".equals(o.optString("playerState"))) seenPlaying = true;
                        } else media = new JSONObject();
                    }
                    int rid = msg.optInt("requestId", 0);
                    Object[] w;
                    synchronized (waiters) { w = waiters.get(rid); }
                    if (rid != 0 && w != null) synchronized (w[0]) { w[1] = msg; w[0].notifyAll(); }
                }
            } catch (Exception ignored) { }
            alive = false;
        }

        static JSONObject mediaApp(JSONObject st) {
            JSONArray apps = st == null ? null : st.optJSONObject("status") == null ? null : st.optJSONObject("status").optJSONArray("applications");
            if (apps == null) return null;
            for (int i = 0; i < apps.length(); i++) {
                JSONObject a = apps.optJSONObject(i);
                if (a != null && MEDIA_APP.equals(a.optString("appId")) && a.has("transportId")) return a;
            }
            return null;
        }

        JSONObject obj(String type) throws Exception { JSONObject o = new JSONObject(); o.put("type", type); return o; }

        void launch() throws Exception {
            JSONObject app = mediaApp(request("receiver-0", NS_RECV, obj("GET_STATUS"), 8000));
            if (app == null) {
                JSONObject l = obj("LAUNCH");
                l.put("appId", MEDIA_APP);
                app = mediaApp(request("receiver-0", NS_RECV, l, 20000));
                for (int i = 0; i < 20 && app == null; i++) {
                    Thread.sleep(500);
                    app = mediaApp(request("receiver-0", NS_RECV, obj("GET_STATUS"), 8000));
                }
            }
            if (app == null) throw new OutputException(name + " couldn’t start its media player");
            String t = app.getString("transportId");
            if (!t.equals(transport)) { transport = t; send(transport, NS_CONN, "{\"type\":\"CONNECT\"}"); }
        }

        @Override void load(String url, JSONObject meta, double start, boolean play) throws Exception {
            connect();
            launch();
            JSONObject md = new JSONObject();
            md.put("metadataType", 3);
            md.put("title", meta.optString("title"));
            md.put("artist", meta.optString("artist"));
            md.put("albumName", meta.optString("album"));
            if (meta.has("art")) { JSONArray im = new JSONArray(); JSONObject a = new JSONObject(); a.put("url", meta.getString("art")); im.put(a); md.put("images", im); }
            JSONObject media = new JSONObject();
            media.put("contentId", url);
            media.put("contentType", meta.optString("mime", "audio/mpeg"));
            media.put("streamType", "BUFFERED");
            media.put("metadata", md);
            if (meta.optDouble("dur", 0) > 0) media.put("duration", meta.optDouble("dur", 0));
            JSONObject l = obj("LOAD");
            l.put("media", media);
            l.put("autoplay", play);
            l.put("currentTime", start);
            seenPlaying = false;
            JSONObject r = request(transport, NS_MEDIA, l, 25000);
            String t = r.optString("type");
            if (t.startsWith("LOAD_") || "INVALID_REQUEST".equals(t)) throw new OutputException(name + " couldn’t play this song (" + t + ")");
        }

        JSONObject mediaCmd(JSONObject p, int timeout) throws Exception {
            connect();
            if (transport == null) launch();
            if (session == null) request(transport, NS_MEDIA, obj("GET_STATUS"), 6000);
            if (session == null) throw new OutputException("Nothing is loaded on " + name);
            p.put("mediaSessionId", session);
            return request(transport, NS_MEDIA, p, timeout);
        }

        @Override void play() throws Exception { mediaCmd(obj("PLAY"), 8000); }
        @Override void pause() throws Exception { mediaCmd(obj("PAUSE"), 8000); }
        @Override void stop() { try { if (alive && session != null) mediaCmd(obj("STOP"), 3000); } catch (Exception ignored) { } }
        @Override void seek(double t) throws Exception { JSONObject o = obj("SEEK"); o.put("currentTime", t); mediaCmd(o, 8000); }
        @Override void setVolume(double v) throws Exception {
            connect();
            JSONObject o = obj("SET_VOLUME"), vol = new JSONObject();
            vol.put("level", Math.max(0, Math.min(1, v)));
            o.put("volume", vol);
            request("receiver-0", NS_RECV, o, 8000);
        }
        @Override Status status() throws Exception {
            connect();
            if (transport != null) { try { request(transport, NS_MEDIA, obj("GET_STATUS"), 4000); } catch (Exception ignored) { } }
            JSONObject m = media;
            String ps = m.optString("playerState", "IDLE");
            Status s = new Status();
            s.state = "PLAYING".equals(ps) ? PLAYING : "PAUSED".equals(ps) ? PAUSED : "BUFFERING".equals(ps) ? LOADING : STOPPED;
            s.ended = "IDLE".equals(ps) && "FINISHED".equals(m.optString("idleReason")) && seenPlaying;
            if (s.ended) seenPlaying = false;
            s.pos = m.optDouble("currentTime", 0);
            JSONObject md = m.optJSONObject("media");
            s.dur = md == null ? 0 : md.optDouble("duration", 0);
            return s;
        }
        @Override void close() {
            alive = false;
            try { if (sock != null) sock.close(); } catch (Exception ignored) { }
            sock = null;
        }
    }

    // mDNS: who answers for _googlecast._tcp.local
    static byte[] dnsName(String name) {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        for (String p : name.split("\\.")) { byte[] b = p.getBytes(StandardCharsets.UTF_8); o.write(b.length); o.write(b, 0, b.length); }
        o.write(0);
        return o.toByteArray();
    }

    static int u16(byte[] d, int i) { return ((d[i] & 0xFF) << 8) | (d[i + 1] & 0xFF); }

    /** -> {name, next index} */
    static Object[] readName(byte[] d, int i) {
        StringBuilder sb = new StringBuilder();
        int end = -1;
        for (int guard = 0; guard < 64; guard++) {
            int n = d[i] & 0xFF;
            if (n == 0) { i++; break; }
            if ((n & 0xC0) == 0xC0) { if (end < 0) end = i + 2; i = u16(d, i) & 0x3FFF; continue; }
            if (sb.length() > 0) sb.append('.');
            sb.append(new String(d, i + 1, n, StandardCharsets.UTF_8));
            i += 1 + n;
        }
        return new Object[]{sb.toString(), end >= 0 ? end : i};
    }

    /** One mDNS answer packet -> rows {name, type, value} (PTR name, SRV {target, port}, A address, TXT map). */
    static List<Object[]> parseDns(byte[] d, int len) {
        List<Object[]> out = new ArrayList<>();
        int qd = u16(d, 4), an = u16(d, 6), ns = u16(d, 8), ar = u16(d, 10), i = 12;
        for (int k = 0; k < qd; k++) { i = (Integer) readName(d, i)[1]; i += 4; }
        for (int k = 0; k < an + ns + ar && i < len; k++) {
            Object[] nm = readName(d, i);
            i = (Integer) nm[1];
            int type = u16(d, i), rdlen = u16(d, i + 8);
            i += 10;
            Object val = null;
            if (type == 12) val = readName(d, i)[0];
            else if (type == 33) val = new Object[]{readName(d, i + 6)[0], u16(d, i + 4)};
            else if (type == 1 && rdlen == 4) val = (d[i] & 0xFF) + "." + (d[i + 1] & 0xFF) + "." + (d[i + 2] & 0xFF) + "." + (d[i + 3] & 0xFF);
            else if (type == 16) {
                Map<String, String> t = new HashMap<>();
                int j = i;
                while (j < i + rdlen) {
                    int n = d[j] & 0xFF;
                    String kv = new String(d, j + 1, n, StandardCharsets.UTF_8);
                    int eq = kv.indexOf('=');
                    if (eq > 0) t.put(kv.substring(0, eq), kv.substring(eq + 1));
                    j += 1 + n;
                }
                val = t;
            }
            out.add(new Object[]{nm[0], type, val});
            i += rdlen;
        }
        return out;
    }

    @SuppressWarnings("unchecked")
    static List<Output> findCasts(int ms) {
        String svc = "_googlecast._tcp.local";
        Set<String> inst = new HashSet<>();
        Map<String, Object[]> srv = new HashMap<>();
        Map<String, Map<String, String>> txt = new HashMap<>();
        Map<String, String> addr = new HashMap<>();
        MulticastSocket s = null;
        try {
            s = new MulticastSocket();
            s.setTimeToLive(255);
            s.setSoTimeout(300);
            ByteArrayOutputStream q = new ByteArrayOutputStream();
            q.write(new byte[]{0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0}, 0, 12);
            byte[] n = dnsName(svc);
            q.write(n, 0, n.length);
            q.write(new byte[]{0, 12, 0, 1}, 0, 4);
            byte[] msg = q.toByteArray();
            InetAddress grp = InetAddress.getByName("224.0.0.251");
            for (int k = 0; k < 2; k++) s.send(new DatagramPacket(msg, msg.length, grp, 5353));
            long end = System.currentTimeMillis() + ms;
            byte[] buf = new byte[9000];
            while (System.currentTimeMillis() < end) {
                DatagramPacket p = new DatagramPacket(buf, buf.length);
                try { s.receive(p); } catch (SocketTimeoutException e) { continue; }
                String from = p.getAddress().getHostAddress();
                try {
                    for (Object[] r : parseDns(p.getData(), p.getLength())) {
                        String name = (String) r[0];
                        int type = (Integer) r[1];
                        if (type == 12 && svc.equalsIgnoreCase(name) && r[2] != null) inst.add((String) r[2]);
                        else if (type == 33 && r[2] != null) srv.put(name, new Object[]{r[2], from});
                        else if (type == 16 && r[2] != null) txt.put(name, (Map<String, String>) r[2]);
                        else if (type == 1 && r[2] != null) addr.put(name, (String) r[2]);
                    }
                } catch (Exception ignored) { }
            }
        } catch (Exception ignored) {
        } finally {
            if (s != null) s.close();
        }
        List<Output> out = new ArrayList<>();
        Set<String> names = new HashSet<>(inst);
        names.addAll(srv.keySet());
        for (String name : names) {
            Object[] sv = srv.get(name);
            if (sv == null) continue;
            Object[] tp = (Object[]) sv[0];
            Map<String, String> t = txt.containsKey(name) ? txt.get(name) : new HashMap<String, String>();
            String host = addr.containsKey((String) tp[0]) ? addr.get((String) tp[0]) : (String) sv[1];
            String fn = t.containsKey("fn") ? t.get("fn") : name.split("\\.")[0];
            out.add(new Cast(t.containsKey("id") ? t.get("id") : name, fn, host, (Integer) tp[1]));
        }
        return out;
    }

    /** TVs and speakers on this network (DLNA and Chromecast, looked for at the same time). */
    static List<Output> findAll(final int ms) {
        final List<Output> casts = new ArrayList<>(), dlna = new ArrayList<>();
        Thread a = new Thread(new Runnable() { @Override public void run() { casts.addAll(findCasts(ms)); } });
        Thread b = new Thread(new Runnable() { @Override public void run() { dlna.addAll(findDlna(ms)); } });
        a.start(); b.start();
        try { a.join(ms + 6000); b.join(ms + 6000); } catch (InterruptedException ignored) { }
        List<Output> out = new ArrayList<>();
        synchronized (casts) { out.addAll(casts); }
        synchronized (dlna) { out.addAll(dlna); }
        return out;
    }

    static final Map<String, String> MIME = new LinkedHashMap<>();
    static {
        String[] m = {"mp3", "audio/mpeg", "m4a", "audio/mp4", "mp4", "audio/mp4", "aac", "audio/aac", "flac", "audio/flac", "ogg", "audio/ogg",
                "oga", "audio/ogg", "opus", "audio/ogg", "wav", "audio/wav", "wma", "audio/x-ms-wma", "aiff", "audio/aiff", "aif", "audio/aiff",
                "mka", "audio/x-matroska", "webm", "audio/webm", "ape", "audio/x-ape", "wv", "audio/x-wavpack", "mkv", "video/x-matroska", "m4v", "video/mp4"};
        for (int i = 0; i < m.length; i += 2) MIME.put(m[i], m[i + 1]);
    }

    static String mimeFor(String path) {
        int q = path.indexOf('?');
        String p = q >= 0 ? path.substring(0, q) : path;
        int dot = p.lastIndexOf('.');
        String ext = dot >= 0 ? p.substring(dot + 1).toLowerCase(java.util.Locale.ROOT) : "";
        return MIME.containsKey(ext) ? MIME.get(ext) : "audio/mpeg";
    }
}
