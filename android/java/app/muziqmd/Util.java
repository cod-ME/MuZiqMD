package app.muziqmd;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.HashSet;
import java.util.HashMap;
import java.util.Iterator;
import java.util.Map;
import java.util.Set;

final class Util {
    static final Set<String> NET_HOSTS = new HashSet<>(Arrays.asList(
            "lrclib.net", "api.musixmatch.com", "www.azlyrics.com", "azlyrics.com", "search.azlyrics.com"));

    static byte[] readAll(InputStream in) throws Exception {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        byte[] buf = new byte[65536];
        int n;
        while ((n = in.read(buf)) > 0) b.write(buf, 0, n);
        in.close();
        return b.toByteArray();
    }

    static String readText(File f) throws Exception {
        return new String(readAll(new FileInputStream(f)), StandardCharsets.UTF_8);
    }

    static void writeAtomic(File f, byte[] data) throws Exception {
        f.getParentFile().mkdirs();
        File tmp = new File(f.getParentFile(), f.getName() + ".tmp");
        try (FileOutputStream o = new FileOutputStream(tmp)) {
            o.write(data);
            o.getFD().sync();
        }
        if (!tmp.renameTo(f)) {
            f.delete();
            if (!tmp.renameTo(f)) throw new Exception("could not save " + f.getName());
        }
    }

    static String sha1(String s) {
        try {
            java.security.MessageDigest md = java.security.MessageDigest.getInstance("SHA-1");
            md.update(s.getBytes("UTF-8"));
            StringBuilder sb = new StringBuilder();
            for (byte b : md.digest()) sb.append(String.format("%02x", b));
            return sb.substring(0, 24);
        } catch (Exception e) { return Integer.toHexString(s.hashCode()); }
    }

    static byte[] readStream(java.io.InputStream in) throws Exception {
        try {
            java.io.ByteArrayOutputStream bo = new java.io.ByteArrayOutputStream();
            byte[] buf = new byte[65536];
            int n;
            while ((n = in.read(buf)) > 0) bo.write(buf, 0, n);
            return bo.toByteArray();
        } finally { in.close(); }
    }

    static byte[] readRange(File f, long off, int len) throws Exception {
        try (RandomAccessFile r = new RandomAccessFile(f, "r")) {
            long size = r.length();
            if (len <= 0) len = (int) Math.min(size - off, 64L << 20);
            len = (int) Math.max(0, Math.min(len, size - off));
            byte[] b = new byte[len];
            r.seek(off);
            r.readFully(b);
            return b;
        }
    }

    static boolean isLan(String host) {
        try {
            InetAddress a = InetAddress.getByName(host);
            return a.isSiteLocalAddress() || a.isLoopbackAddress() || a.isLinkLocalAddress();
        } catch (Exception e) {
            return false;
        }
    }

    /** Same contract as the Linux /api/net: {status, body} or {status: 0, error}. */
    static JSONObject net(JSONObject req) throws Exception {
        JSONObject out = new JSONObject();
        String url = req.optString("url", "");
        URL u;
        try { u = new URL(url); } catch (Exception e) { out.put("status", 0); out.put("error", "bad url"); return out; }
        String host = u.getHost();
        boolean lan = "http".equals(u.getProtocol()) && isLan(host);
        if (!("https".equals(u.getProtocol()) || "http".equals(u.getProtocol())) || host == null || host.isEmpty()) {
            out.put("status", 0);
            out.put("error", "bad address");
            return out;
        }
        if (!lan && "GET".equalsIgnoreCase(req.optString("method", "GET")) && !req.has("body")) {
            // Plain GETs (feeds, lyrics, art searches) may redirect from http to https: follow by hand.
            HttpURLConnection c = null;
            try {
                Map<String, String> hs = new HashMap<>();
                JSONObject headers = req.optJSONObject("headers");
                if (headers != null) { Iterator<String> it = headers.keys(); while (it.hasNext()) { String k = it.next(); hs.put(k, headers.optString(k)); } }
                c = open(url, hs, (int) Math.min(60000, req.optLong("timeout", 15000)));
                int code = c.getResponseCode();
                InputStream in = code >= 400 ? c.getErrorStream() : c.getInputStream();
                out.put("status", code);
                out.put("body", in == null ? "" : new String(readAll(in), charset(c)));
            } catch (Exception e) {
                out.put("status", 0);
                out.put("error", e.getClass().getSimpleName() + ": " + e.getMessage());
            } finally {
                if (c != null) c.disconnect();
            }
            return out;
        }
        HttpURLConnection c = (HttpURLConnection) (lan ? u.openConnection(Proxy.NO_PROXY) : u.openConnection());
        int timeout = (int) Math.min(60000, req.optLong("timeout", 15000));
        c.setConnectTimeout(Math.min(timeout, 8000));
        c.setReadTimeout(timeout);
        c.setRequestMethod(req.optString("method", "GET"));
        c.setRequestProperty("User-Agent", "MuZiqMD/" + BuildInfo.VERSION + " (Android)");
        JSONObject headers = req.optJSONObject("headers");
        if (headers != null) {
            Iterator<String> it = headers.keys();
            while (it.hasNext()) { String k = it.next(); c.setRequestProperty(k, headers.optString(k)); }
        }
        try {
            if (req.has("body") && !req.isNull("body")) {
                byte[] body = req.getString("body").getBytes(StandardCharsets.UTF_8);
                c.setDoOutput(true);
                c.setFixedLengthStreamingMode(body.length);
                try (OutputStream o = c.getOutputStream()) { o.write(body); }
            }
            int code = c.getResponseCode();
            InputStream in = code >= 400 ? c.getErrorStream() : c.getInputStream();
            String text = in == null ? "" : new String(readAll(in), StandardCharsets.UTF_8);
            out.put("status", code);
            out.put("body", text);
        } catch (Exception e) {
            out.put("status", 0);
            out.put("error", e.getClass().getSimpleName() + ": " + e.getMessage());
        } finally {
            c.disconnect();
        }
        return out;
    }

    static java.nio.charset.Charset charset(HttpURLConnection c) {
        String ct = c.getContentType();
        if (ct != null) {
            int i = ct.toLowerCase().indexOf("charset=");
            if (i >= 0) {
                try { return java.nio.charset.Charset.forName(ct.substring(i + 8).replace("\"", "").split(";")[0].trim()); } catch (Exception ignored) { }
            }
        }
        return StandardCharsets.UTF_8;
    }

    /** GET with redirects followed across http/https (HttpURLConnection won't do that by itself). */
    static HttpURLConnection open(String url, Map<String, String> headers, int timeout) throws Exception {
        for (int hop = 0; hop < 8; hop++) {
            URL u = new URL(url);
            if (!"http".equals(u.getProtocol()) && !"https".equals(u.getProtocol())) throw new Exception("bad url");
            boolean lan = isLan(u.getHost());
            HttpURLConnection c = (HttpURLConnection) (lan ? u.openConnection(Proxy.NO_PROXY) : u.openConnection());
            c.setInstanceFollowRedirects(false);
            c.setConnectTimeout(Math.min(timeout, 10000));
            c.setReadTimeout(timeout);
            c.setRequestProperty("User-Agent", "MuZiqMD/" + BuildInfo.VERSION + " (Android)");
            if (headers != null) for (Map.Entry<String, String> e : headers.entrySet()) c.setRequestProperty(e.getKey(), e.getValue());
            int code = c.getResponseCode();
            if (code >= 300 && code < 400 && c.getHeaderField("Location") != null) {
                url = new URL(u, c.getHeaderField("Location")).toString();
                c.disconnect();
                continue;
            }
            return c;
        }
        throw new Exception("too many redirects");
    }

    static void deleteTree(File f) {
        File[] kids = f.listFiles();
        if (kids != null) for (File k : kids) deleteTree(k);
        f.delete();
    }

    static String mimeFor(String path) {
        String p = path.toLowerCase();
        if (p.endsWith(".png")) return "image/png";
        if (p.endsWith(".webp")) return "image/webp";
        if (p.endsWith(".jpg") || p.endsWith(".jpeg")) return "image/jpeg";
        if (p.endsWith(".js")) return "text/javascript";
        if (p.endsWith(".css")) return "text/css";
        if (p.endsWith(".html")) return "text/html";
        if (p.endsWith(".svg")) return "image/svg+xml";
        if (p.endsWith(".woff2")) return "font/woff2";
        if (p.endsWith(".json")) return "application/json";
        if (p.endsWith(".lrc") || p.endsWith(".txt") || p.endsWith(".md")) return "text/plain";
        return "application/octet-stream";
    }
}
