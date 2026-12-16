package app.muziqmd;

import android.content.Context;
import android.net.wifi.WifiManager;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.File;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.NetworkInterface;
import java.net.InterfaceAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.HashMap;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** The phone on your home network (the same protocol as the desktop app's sync server and link.py):
 *  - a small server on port 47800 for syncing, for your devices' hellos, for playing songs other devices
 *    send (this phone as their speaker), and for serving this phone's songs to whatever plays them;
 *  - discovery answers on UDP 47801;
 *  - a hello to each paired device every few seconds: a device heard from lately counts as connected.
 *  Pairing in one direction pairs both ways: the hello carries the sender's own code. */
final class Link {
    static final String TAG = "MuZiqMD";
    static final int PORT = 47800, DISCOVERY = 47801;
    static final long HELLO_EVERY = 10_000, FRESH = 32_000, TOKEN_LIFE = 12 * 3600_000L;
    static Link the;

    final Context ctx;
    final SecureRandom rng = new SecureRandom();
    final Map<String, JSONObject> connected = new LinkedHashMap<>();     // id -> {id, name, host, port, seen}
    final Map<String, Object[]> tokens = new HashMap<>();               // token -> {File | byte[], mime, until}
    final Map<String, long[]> failures = new HashMap<>();
    final ExecutorService pool = Executors.newFixedThreadPool(6);
    ServerSocket server;
    DatagramSocket disc;
    volatile boolean running;
    String error;
    final Object wake = new Object();

    Link(Context c) { ctx = c; the = this; }

    // ---------------------------------------------------------------- settings
    android.content.SharedPreferences prefs() { return MuzApp.app.ui(); }

    String code() {
        String c = prefs().getString("linkCode", "");
        if (!c.matches("\\d{6}")) {
            c = String.format(Locale.ROOT, "%06d", rng.nextInt(1_000_000));
            prefs().edit().putString("linkCode", c).apply();
        }
        return c;
    }

    int port() { return prefs().getInt("linkPort", PORT); }
    boolean enabled() { return prefs().getBoolean("linkOn", true); }

    JSONObject me(boolean withCode) {
        JSONObject o = new JSONObject();
        try {
            o.put("id", MuzApp.app.deviceId);
            o.put("name", MuzApp.app.deviceName);
            o.put("port", port());
            if (withCode && running) o.put("code", code());
        } catch (Exception ignored) { }
        return o;
    }

    JSONObject serverStatus() throws Exception {
        JSONObject o = new JSONObject();
        o.put("enabled", enabled());
        o.put("running", running);
        o.put("port", port());
        o.put("code", code());
        JSONArray a = new JSONArray();
        for (String ip : addresses()) a.put(ip);
        o.put("addresses", a);
        o.put("error", error == null ? JSONObject.NULL : error);
        return o;
    }

    JSONObject configure(JSONObject o) throws Exception {
        android.content.SharedPreferences.Editor e = prefs().edit();
        if (o.optBoolean("regenerate", false)) e.putString("linkCode", String.format(Locale.ROOT, "%06d", rng.nextInt(1_000_000)));
        if (o.has("enabled")) e.putBoolean("linkOn", o.getBoolean("enabled"));
        if (o.has("port")) { int p = o.getInt("port"); if (p >= 1024 && p <= 65535) e.putInt("linkPort", p); }
        e.commit();
        restart();
        return serverStatus();
    }

    static List<String> addresses() {
        List<String> out = new ArrayList<>();
        try {
            Enumeration<NetworkInterface> ifs = NetworkInterface.getNetworkInterfaces();
            while (ifs != null && ifs.hasMoreElements()) {
                NetworkInterface ni = ifs.nextElement();
                if (!ni.isUp() || ni.isLoopback()) continue;
                for (InterfaceAddress ia : ni.getInterfaceAddresses()) {
                    InetAddress a = ia.getAddress();
                    if (a instanceof Inet4Address && a.isSiteLocalAddress()) out.add(a.getHostAddress());
                }
            }
        } catch (Exception ignored) { }
        return out;
    }

    /** This phone's address as `host` would reach it. */
    static String ipFor(String host) {
        try {
            DatagramSocket s = new DatagramSocket();
            s.connect(InetAddress.getByName(host), 9);
            String ip = s.getLocalAddress().getHostAddress();
            s.close();
            if (ip != null && !ip.startsWith("0.")) return ip;
        } catch (Exception ignored) { }
        List<String> a = addresses();
        return a.isEmpty() ? "127.0.0.1" : a.get(0);
    }

    // ---------------------------------------------------------------- the devices you've paired
    File linksFile() { return new File(MuzApp.app.cfg, "links.json"); }

    /** Paired devices: the ones the app's Settings pairs with (settings.json) and the ones that paired
     *  with this phone (links.json, kept here so the page's own settings are never overwritten). */
    synchronized List<JSONObject> peers() {
        Map<String, JSONObject> out = new LinkedHashMap<>();
        try {
            File s = new File(MuzApp.app.cfg, "settings.json");
            if (s.isFile()) {
                JSONArray a = new JSONObject(Util.readText(s)).optJSONArray("peers");
                for (int i = 0; a != null && i < a.length(); i++) {
                    JSONObject p = a.getJSONObject(i);
                    out.put(p.optString("id", p.optString("host") + ":" + p.optInt("port", PORT)), p);
                }
            }
        } catch (Exception ignored) { }
        for (JSONObject p : links()) {
            String k = p.optString("id");
            JSONObject have = out.get(k);
            if (have == null) out.put(k, p);
            else { // the newer address and code win
                try { have.put("host", p.optString("host")); have.put("port", p.optInt("port", PORT)); if (p.has("code")) have.put("code", p.getString("code")); } catch (Exception ignored) { }
            }
        }
        return new ArrayList<>(out.values());
    }

    synchronized List<JSONObject> links() {
        List<JSONObject> out = new ArrayList<>();
        try {
            if (linksFile().isFile()) {
                JSONArray a = new JSONArray(Util.readText(linksFile()));
                for (int i = 0; i < a.length(); i++) out.add(a.getJSONObject(i));
            }
        } catch (Exception ignored) { }
        return out;
    }

    synchronized void saveLink(JSONObject sender, String ip) {
        try {
            List<JSONObject> list = links();
            JSONObject hit = null;
            for (JSONObject p : list) if (p.optString("id").equals(sender.optString("id"))) hit = p;
            boolean changed = false;
            if (hit == null) {
                boolean known = false;
                for (JSONObject p : peers()) if (p.optString("id").equals(sender.optString("id"))) known = true;
                if (!sender.has("code") && !known) return;
                hit = new JSONObject();
                hit.put("id", sender.getString("id"));
                list.add(hit);
                changed = true;
            }
            String[][] kv = {{"host", ip}, {"name", sender.optString("name")}, {"code", sender.optString("code")}};
            for (String[] x : kv) if (!x[1].isEmpty() && !x[1].equals(hit.optString(x[0]))) { hit.put(x[0], x[1]); changed = true; }
            int port = sender.optInt("port", PORT);
            if (hit.optInt("port", -1) != port) { hit.put("port", port); changed = true; }
            if (changed) {
                JSONArray a = new JSONArray();
                for (JSONObject p : list) a.put(p);
                Util.writeAtomic(linksFile(), a.toString().getBytes(StandardCharsets.UTF_8));
            }
        } catch (Exception e) {
            Log.w(TAG, "couldn't keep the device", e);
        }
    }

    JSONObject peerById(String id) {
        for (JSONObject p : peers()) if (p.optString("id").equals(id)) return p;
        return null;
    }

    void seen(String id, String name, String host, int port) {
        synchronized (connected) {
            try {
                JSONObject o = new JSONObject();
                o.put("id", id); o.put("name", name == null || name.isEmpty() ? host : name);
                o.put("host", host); o.put("port", port); o.put("seen", System.currentTimeMillis());
                connected.put(id, o);
            } catch (Exception ignored) { }
        }
    }

    List<JSONObject> connectedDevices() {
        List<JSONObject> out = new ArrayList<>();
        long cut = System.currentTimeMillis() - FRESH;
        synchronized (connected) { for (JSONObject o : connected.values()) if (o.optLong("seen") >= cut) out.add(o); }
        return out;
    }

    JSONObject status() throws Exception {
        JSONObject o = new JSONObject();
        o.put("me", me(true));
        Map<String, JSONObject> conn = new HashMap<>();
        for (JSONObject d : connectedDevices()) conn.put(d.optString("id"), d);
        JSONArray a = new JSONArray();
        for (JSONObject p : peers()) {
            JSONObject d = conn.get(p.optString("id"));
            JSONObject x = new JSONObject();
            x.put("id", p.optString("id"));
            x.put("name", p.optString("name", p.optString("host")));
            x.put("host", d != null ? d.optString("host") : p.optString("host"));
            x.put("port", d != null ? d.optInt("port") : p.optInt("port", PORT));
            x.put("code", p.optString("code"));
            x.put("connected", d != null);
            a.put(x);
        }
        o.put("devices", a);
        PlayerCore pc = MuzApp.app.player;
        o.put("output", pc.out == null ? JSONObject.NULL : pc.out.describe());
        o.put("guest", pc.guest == null ? JSONObject.NULL : pc.guest);
        return o;
    }

    // ---------------------------------------------------------------- start / stop
    void start() {
        Thread t = new Thread(new Runnable() { @Override public void run() { restart(); helloLoop(); } }, "muziqmd-link");
        t.setDaemon(true);
        t.start();
    }

    synchronized void restart() {
        stopServer();
        error = null;
        if (!enabled()) return;
        try {
            ServerSocket s = new ServerSocket();
            s.setReuseAddress(true);
            s.bind(new InetSocketAddress(port()));
            server = s;
            running = true;
            Thread t = new Thread(new Runnable() { @Override public void run() { accept(s); } }, "muziqmd-link-server");
            t.setDaemon(true);
            t.start();
        } catch (Exception e) {
            error = "Port " + port() + " is busy (" + e.getMessage() + ")";
            Log.w(TAG, error);
        }
        try {
            DatagramSocket d = new DatagramSocket(null);
            d.setReuseAddress(true);
            d.bind(new InetSocketAddress(DISCOVERY));
            disc = d;
            Thread t = new Thread(new Runnable() { @Override public void run() { answerDiscovery(d); } }, "muziqmd-discovery");
            t.setDaemon(true);
            t.start();
        } catch (Exception e) {
            Log.w(TAG, "discovery port busy", e);
        }
    }

    void stopServer() {
        running = false;
        try { if (server != null) server.close(); } catch (Exception ignored) { }
        try { if (disc != null) disc.close(); } catch (Exception ignored) { }
        server = null;
        disc = null;
    }

    void poke() { synchronized (wake) { wake.notifyAll(); } }

    void helloLoop() {
        try { Thread.sleep(1500); } catch (InterruptedException ignored) { }
        while (true) {
            for (JSONObject p : peers()) {
                try { hello(p); } catch (Exception ignored) { }
            }
            synchronized (wake) { try { wake.wait(HELLO_EVERY); } catch (InterruptedException e) { return; } }
        }
    }

    boolean hello(JSONObject peer) throws Exception {
        JSONObject body = new JSONObject();
        body.put("code", peer.optString("code"));
        body.put("from", me(true));
        Map<String, String> h = new HashMap<>();
        h.put("Content-Type", "application/json");
        Object[] r = Outputs.http("http://" + peer.optString("host") + ":" + peer.optInt("port", PORT) + "/link/hello", "POST", body.toString(), h, 3000);
        if ((Integer) r[0] != 200) return false;
        JSONObject d = new JSONObject((String) r[1]).optJSONObject("device");
        if (d == null || d.optString("id").isEmpty()) return false;
        seen(d.getString("id"), d.optString("name"), peer.optString("host"), peer.optInt("port", PORT));
        if (!d.getString("id").equals(peer.optString("id")) || !d.optString("name").equals(peer.optString("name"))) {
            JSONObject s = new JSONObject();
            s.put("id", d.getString("id")); s.put("name", d.optString("name")); s.put("port", peer.optInt("port", PORT));
            if (!peer.optString("code").isEmpty()) s.put("code", peer.optString("code"));
            saveLink(s, peer.optString("host"));
        }
        return true;
    }

    /** The phone as a speaker: tell the device that controls it to skip (next / prev), or that we "left". */
    void tell(final JSONObject from, final String cmd) { tell(from, cmd, null); }

    void tell(final JSONObject from, final String cmd, final JSONObject arg) {
        pool.execute(new Runnable() { @Override public void run() {
            try {
                JSONObject peer = peerById(from.optString("id"));
                if (peer == null) return;
                JSONObject body = new JSONObject();
                body.put("code", peer.optString("code"));
                body.put("from", me(true));
                body.put("cmd", cmd);
                if (arg != null) body.put("arg", arg);
                Map<String, String> h = new HashMap<>();
                h.put("Content-Type", "application/json");
                Outputs.http("http://" + peer.optString("host") + ":" + peer.optInt("port", PORT) + "/link/cmd", "POST", body.toString(), h, 4000);
            } catch (Exception e) {
                Log.w(TAG, "couldn't reach the device playing here", e);
            }
        } });
    }

    // ---------------------------------------------------------------- serving songs
    String publish(File f, byte[] data, String mime) {
        byte[] b = new byte[18];
        rng.nextBytes(b);
        String tok = android.util.Base64.encodeToString(b, android.util.Base64.URL_SAFE | android.util.Base64.NO_WRAP | android.util.Base64.NO_PADDING);
        long now = System.currentTimeMillis();
        synchronized (tokens) {
            Iterator<Map.Entry<String, Object[]>> it = tokens.entrySet().iterator();
            while (it.hasNext()) if ((Long) it.next().getValue()[2] < now) it.remove();
            tokens.put(tok, new Object[]{f != null ? f : data, mime, now + TOKEN_LIFE});
        }
        return tok;
    }

    String urlFor(String tok, String forHost, String name) {
        String safe = name.replaceAll("[^A-Za-z0-9._-]+", "_");
        if (safe.length() > 60) safe = safe.substring(0, 60);
        return "http://" + ipFor(forHost) + ":" + port() + "/link/stream/" + tok + "/" + (safe.isEmpty() ? "song" : safe);
    }

    // ---------------------------------------------------------------- the server
    void accept(ServerSocket s) {
        while (running && s == server) {
            try {
                final Socket c = s.accept();
                pool.execute(new Runnable() { @Override public void run() { serve(c); } });
            } catch (Exception e) {
                if (running && s == server) Log.w(TAG, "link server stopped", e);
                return;
            }
        }
    }

    void answerDiscovery(DatagramSocket d) {
        byte[] buf = new byte[512];
        while (running && d == disc) {
            try {
                DatagramPacket p = new DatagramPacket(buf, buf.length);
                d.receive(p);
                String msg = new String(p.getData(), 0, p.getLength(), StandardCharsets.UTF_8).trim();
                if (!"MUZIQMD_DISCOVER".equals(msg) || !running) continue;
                JSONObject o = new JSONObject();
                o.put("app", "muziqmd"); o.put("id", MuzApp.app.deviceId); o.put("name", MuzApp.app.deviceName); o.put("port", port());
                byte[] r = o.toString().getBytes(StandardCharsets.UTF_8);
                d.send(new DatagramPacket(r, r.length, p.getAddress(), p.getPort()));
            } catch (Exception e) {
                if (!running || d != disc) return;
            }
        }
    }

    static String readLine(InputStream in) throws Exception {
        StringBuilder sb = new StringBuilder();
        int c;
        while ((c = in.read()) != -1) {
            if (c == '\n') break;
            if (c != '\r') sb.append((char) c);
            if (sb.length() > 8192) throw new Exception("line too long");
        }
        if (c == -1 && sb.length() == 0) return null;
        return sb.toString();
    }

    void serve(Socket c) {
        try {
            c.setSoTimeout(20000);
            InputStream in = new BufferedInputStream(c.getInputStream());
            OutputStream out = c.getOutputStream();
            String line = readLine(in);
            if (line == null) return;
            String[] rl = line.split(" ");
            if (rl.length < 2) return;
            String method = rl[0], path = rl[1];
            Map<String, String> hdr = new HashMap<>();
            String h;
            while ((h = readLine(in)) != null && !h.isEmpty()) {
                int i = h.indexOf(':');
                if (i > 0) hdr.put(h.substring(0, i).trim().toLowerCase(Locale.ROOT), h.substring(i + 1).trim());
            }
            String ip = c.getInetAddress().getHostAddress();
            if (("GET".equals(method) || "HEAD".equals(method)) && path.startsWith("/link/stream/")) {
                stream(out, path, hdr.get("range"), "HEAD".equals(method));
                return;
            }
            if ("GET".equals(method) && "/sync/ping".equals(path)) {
                JSONObject o = new JSONObject();
                o.put("app", "muziqmd"); o.put("id", MuzApp.app.deviceId); o.put("name", MuzApp.app.deviceName);
                reply(out, 200, o.toString());
                return;
            }
            if (!"POST".equals(method)) { reply(out, 404, "{\"error\":\"not found\"}"); return; }
            long[] f = failures.get(ip);
            if (f != null && f[0] >= 8 && System.currentTimeMillis() - f[1] < 300_000) { reply(out, 429, "{\"error\":\"too many wrong codes, wait 5 minutes\"}"); return; }
            int n = 0;
            try { n = Integer.parseInt(hdr.containsKey("content-length") ? hdr.get("content-length") : "0"); } catch (Exception ignored) { }
            if (n > (128 << 20)) { reply(out, 413, "{\"error\":\"too large\"}"); return; }
            byte[] body = new byte[n];
            int got = 0;
            while (got < n) { int r = in.read(body, got, n - got); if (r < 0) break; got += r; }
            JSONObject data;
            try { data = new JSONObject(n == 0 ? "{}" : new String(body, 0, got, StandardCharsets.UTF_8)); } catch (Exception e) { reply(out, 400, "{\"error\":\"bad json\"}"); return; }
            if (!java.security.MessageDigest.isEqual(data.optString("code").getBytes(StandardCharsets.UTF_8), code().getBytes(StandardCharsets.UTF_8))) {
                failures.put(ip, new long[]{f == null ? 1 : f[0] + 1, System.currentTimeMillis()});
                reply(out, 403, "{\"error\":\"wrong pairing code\"}");
                return;
            }
            failures.remove(ip);
            Object[] res = handle(path, data, ip);
            reply(out, (Integer) res[0], res[1].toString());
        } catch (Exception e) {
            Log.w(TAG, "link request failed", e);
        } finally {
            try { c.close(); } catch (Exception ignored) { }
        }
    }

    Object[] handle(String path, JSONObject data, String ip) throws Exception {
        JSONObject sender = data.optJSONObject("from");
        if (sender == null) sender = new JSONObject();
        String sid = sender.optString("id");
        if (!sid.isEmpty() && !sid.equals(MuzApp.app.deviceId)) {
            seen(sid, sender.optString("name"), ip, sender.optInt("port", PORT));
            saveLink(sender, ip);
        }
        JSONObject meDev = new JSONObject();
        meDev.put("id", MuzApp.app.deviceId);
        meDev.put("name", MuzApp.app.deviceName);
        switch (path) {
            case "/sync/have": {
                JSONObject o = new JSONObject();
                o.put("device", meDev);
                o.put("have", MuzApp.app.events.have());
                return new Object[]{200, o};
            }
            case "/sync/exchange": {
                JSONArray evs = data.optJSONArray("events");
                int imported = evs == null ? 0 : MuzApp.app.events.importEvents(evs);
                JSONObject theirs = data.optJSONObject("have");
                JSONObject have = MuzApp.app.events.have();
                JSONArray out = new JSONArray();
                Iterator<String> it = have.keys();
                while (it.hasNext()) {
                    String dev = it.next();
                    int t = theirs == null ? 0 : theirs.optInt(dev, 0);
                    if (have.getInt(dev) > t) {
                        JSONArray a = new JSONArray(MuzApp.app.events.get(dev, t));
                        for (int i = 0; i < a.length(); i++) out.put(a.get(i));
                    }
                }
                if (imported > 0) MuzApp.app.player.notifyEvents();
                JSONObject o = new JSONObject();
                o.put("device", meDev); o.put("imported", imported); o.put("events", out);
                return new Object[]{200, o};
            }
            case "/link/hello": {
                JSONObject o = new JSONObject();
                o.put("device", meDev);
                return new Object[]{200, o};
            }
            case "/link/state": return new Object[]{200, MuzApp.app.player.guestState(sid)};
            case "/link/play": {
                if (data.optString("url").isEmpty()) return new Object[]{400, "{\"error\":\"no url\"}"};
                MuzApp.app.player.guestPlay(data, sender);
                return new Object[]{200, "{\"ok\":true}"};
            }
            case "/link/cmd": {
                String cmd = data.optString("cmd");
                // from a device we play on: skip, or it's playing its own music now ("left")
                if ("next".equals(cmd) || "prev".equals(cmd) || "left".equals(cmd) || "mark".equals(cmd)) {
                    MuzApp.app.player.remoteRequest(cmd, sid, data.opt("arg"));
                    return new Object[]{200, "{\"ok\":true}"};
                }
                // for us as its speaker; the answer says whether we still are (so its Play can take us back)
                JSONObject g = MuzApp.app.player.guest;
                boolean session = g != null && g.optString("id").equals(sid);
                MuzApp.app.player.guestCmd(cmd, data.opt("arg"), sid);
                return new Object[]{200, "{\"ok\":true,\"session\":" + session + "}"};
            }
            default: return new Object[]{404, "{\"error\":\"not found\"}"};
        }
    }

    static void reply(OutputStream out, int status, String json) throws Exception {
        byte[] b = json.getBytes(StandardCharsets.UTF_8);
        String head = "HTTP/1.1 " + status + " " + (status == 200 ? "OK" : "Error") + "\r\nContent-Type: application/json\r\nContent-Length: "
                + b.length + "\r\nConnection: close\r\n\r\n";
        out.write(head.getBytes(StandardCharsets.US_ASCII));
        out.write(b);
        out.flush();
    }

    void stream(OutputStream out, String path, String range, boolean head) throws Exception {
        Matcher m = Pattern.compile("^/link/stream/([A-Za-z0-9_-]+)").matcher(path);
        Object[] t = null;
        if (m.find()) synchronized (tokens) { t = tokens.get(m.group(1)); }
        if (t == null || (Long) t[2] < System.currentTimeMillis()) {
            out.write("HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".getBytes(StandardCharsets.US_ASCII));
            return;
        }
        byte[] data = t[0] instanceof byte[] ? (byte[]) t[0] : null;
        File file = t[0] instanceof File ? (File) t[0] : null;
        long size = data != null ? data.length : file.length();
        long start = 0, end = size - 1;
        boolean partial = false;
        if (range != null) {
            Matcher r = Pattern.compile("bytes=(\\d*)-(\\d*)").matcher(range.trim());
            if (r.find() && (!r.group(1).isEmpty() || !r.group(2).isEmpty())) {
                if (!r.group(1).isEmpty()) { start = Long.parseLong(r.group(1)); if (!r.group(2).isEmpty()) end = Long.parseLong(r.group(2)); }
                else start = Math.max(0, size - Long.parseLong(r.group(2)));
                end = Math.min(end, size - 1);
                partial = true;
                if (start > end || start >= size) {
                    out.write(("HTTP/1.1 416 Range Not Satisfiable\r\nContent-Range: bytes */" + size + "\r\nContent-Length: 0\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                    return;
                }
            }
        }
        StringBuilder hd = new StringBuilder(partial ? "HTTP/1.1 206 Partial Content\r\n" : "HTTP/1.1 200 OK\r\n");
        hd.append("Content-Type: ").append((String) t[1]).append("\r\nAccept-Ranges: bytes\r\nContent-Length: ").append(end - start + 1).append("\r\n");
        if (partial) hd.append("Content-Range: bytes ").append(start).append('-').append(end).append('/').append(size).append("\r\n");
        hd.append("transferMode.dlna.org: Streaming\r\ncontentFeatures.dlna.org: DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000\r\n");
        hd.append("Access-Control-Allow-Origin: *\r\nConnection: close\r\n\r\n");
        out.write(hd.toString().getBytes(StandardCharsets.US_ASCII));
        if (head) { out.flush(); return; }
        if (data != null) { out.write(data, (int) start, (int) (end - start + 1)); out.flush(); return; }
        RandomAccessFile raf = new RandomAccessFile(file, "r");
        try {
            raf.seek(start);
            byte[] buf = new byte[65536];
            long left = end - start + 1;
            while (left > 0) {
                int r = raf.read(buf, 0, (int) Math.min(buf.length, left));
                if (r < 0) break;
                out.write(buf, 0, r);
                left -= r;
            }
            out.flush();
        } finally {
            raf.close();
        }
    }

    // ---------------------------------------------------------------- finding TVs (needs the multicast lock)
    List<Outputs.Output> findOutputs(int ms) {
        WifiManager.MulticastLock lock = null;
        try {
            WifiManager wm = (WifiManager) ctx.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wm != null) { lock = wm.createMulticastLock("muziqmd-find"); lock.setReferenceCounted(false); lock.acquire(); }
        } catch (Exception ignored) { }
        try {
            return Outputs.findAll(ms);
        } finally {
            if (lock != null) try { lock.release(); } catch (Exception ignored) { }
        }
    }
}
