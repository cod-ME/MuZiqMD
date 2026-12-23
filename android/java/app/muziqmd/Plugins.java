package app.muziqmd;

import android.content.Context;
import android.net.Uri;
import android.webkit.WebResourceResponse;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Enumeration;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/** Plugins on Android: a .muzplugin (a zip with plugin.json) is checked, unpacked into
 *  files/plugins/&lt;id&gt; and served to the page at /plugins/&lt;id&gt;/…, where the page's plugin host
 *  (ui/js/plugins.js) imports its JavaScript part. The same checks as the computer version
 *  (desktop/muziqmd/plugins/package.py): what's in plugin.json, and nothing outside the plugin's folder. */
final class Plugins {
    static final int API = 1;
    static final long MAX_ZIP = 64L << 20, MAX_UNPACKED = 256L << 20;
    static final int MAX_FILES = 4000;
    static final Pattern ID = Pattern.compile("^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$");
    static final Pattern VER = Pattern.compile("^\\d+(?:\\.\\d+){0,3}(?:[-+][0-9A-Za-z.-]+)?$");
    static final Pattern COLOR = Pattern.compile("^(#[0-9a-fA-F]{6}|rgba?\\([0-9.,\\s%]+\\))$");
    static final String[] COLORS = {"bg", "bg2", "surface", "surface2", "line", "text", "muted", "faint", "scrim"};
    static final Set<String> TYPES = new HashSet<>(java.util.Arrays.asList("text", "password", "toggle", "number", "choice"));

    /** The last file picked with Settings → Plugins → Add from file (copied in, ready to check). */
    static volatile JSONObject picked;

    static class PluginError extends Exception {
        PluginError(String m) { super(m); }
    }

    static File dir(Context c) { return new File(c.getFilesDir(), "plugins"); }
    static File dataDir(Context c, String id) { return new File(new File(c.getFilesDir(), "plugin-data"), id); }
    static File inbox(Context c) { File d = new File(c.getCacheDir(), "plugins-in"); d.mkdirs(); return d; }

    // ---------------- the manifest ----------------
    static String text(JSONObject m, String k, int max, boolean required) throws PluginError {
        Object v = m.opt(k);
        if (v == null || v == JSONObject.NULL || "".equals(v)) {
            if (required) throw new PluginError("plugin.json has no “" + k + "”");
            return "";
        }
        if (!(v instanceof String)) throw new PluginError("“" + k + "” in plugin.json must be text");
        String s = ((String) v).trim();
        return s.length() > max ? s.substring(0, max) : s;
    }

    static boolean safeRel(String p) {
        if (p == null || p.isEmpty() || p.startsWith("/") || p.contains("\\") || p.matches("^[A-Za-z]:.*")) return false;
        for (String part : p.split("/", -1)) if (part.isEmpty() || part.equals(".") || part.equals("..")) return false;
        return true;
    }

    static String rel(JSONObject m, String k, Set<String> files, String... exts) throws PluginError {
        String v = m.optString(k, "");
        if (v.isEmpty()) return "";
        if (!safeRel(v)) throw new PluginError("“" + k + "” in plugin.json isn't a path inside the plugin");
        boolean ok = exts.length == 0;
        for (String e : exts) if (v.toLowerCase(Locale.ROOT).endsWith(e)) ok = true;
        if (!ok) {
            StringBuilder sb = new StringBuilder();
            for (String e : exts) sb.append(sb.length() > 0 ? " or " : "").append(e);
            throw new PluginError("“" + k + "” in plugin.json should be a " + sb + " file");
        }
        if (files != null && !files.contains(v)) throw new PluginError("the plugin has no " + v + " (its “" + k + "”)");
        return v;
    }

    static int[] ver(String v) {
        java.util.regex.Matcher mm = Pattern.compile("\\d+").matcher(v == null ? "" : v.split("[-+]")[0]);
        int[] out = new int[3];
        for (int i = 0; i < 3 && mm.find(); i++) out[i] = Integer.parseInt(mm.group());
        return out;
    }

    static boolean newer(String a, String b) {
        int[] x = ver(a), y = ver(b);
        for (int i = 0; i < 3; i++) if (x[i] != y[i]) return x[i] > y[i];
        return false;
    }

    /** plugin.json checked and tidied (the same shape on every platform). */
    static JSONObject check(JSONObject m, Set<String> files) throws Exception {
        JSONObject o = new JSONObject();
        String id = text(m, "id", 64, true).toLowerCase(Locale.ROOT);
        if (!ID.matcher(id).matches()) throw new PluginError("“" + id + "” can't be a plugin id: lower-case letters, digits and . _ - only");
        o.put("id", id);
        o.put("name", text(m, "name", 60, true));
        String v = text(m, "version", 32, true);
        if (!VER.matcher(v).matches()) throw new PluginError("“" + v + "” isn't a version number (like 1.0 or 1.2.3)");
        o.put("version", v);
        Object api = m.opt("api");
        int a = api == null ? 1 : (api instanceof Integer ? (Integer) api : -1);
        if (a < 1) throw new PluginError("“api” in plugin.json must be a whole number (1)");
        if (a > API) throw new PluginError("it needs a newer MuZiqMD (plugin API " + a + "; this MuZiqMD has " + API + ")");
        o.put("api", a);
        String app = text(m, "app", 32, false);
        String need = app.replaceAll("^[>=v ]+", "");
        if (!need.isEmpty() && newer(need, BuildInfo.VERSION)) throw new PluginError("it needs MuZiqMD " + need + " or newer (this is " + BuildInfo.VERSION + ")");
        o.put("app", app);
        o.put("description", text(m, "description", 600, false));
        o.put("author", text(m, "author", 80, false));
        o.put("license", text(m, "license", 60, false));
        String home = text(m, "homepage", 300, false);
        o.put("homepage", home.startsWith("https://") || home.startsWith("http://") ? home : "");
        o.put("desktop", rel(m, "desktop", files, ".py"));
        o.put("android", rel(m, "android", files, ".js", ".mjs"));
        o.put("icon", rel(m, "icon", files, ".svg", ".png"));
        o.put("tui", m.optBoolean("tui", false));
        JSONArray uses = m.optJSONArray("uses"), u = new JSONArray();
        if (m.has("uses") && uses == null) throw new PluginError("“uses” in plugin.json must be a list");
        for (int i = 0; uses != null && i < uses.length() && i < 20; i++) u.put(uses.optString(i));
        o.put("uses", u);
        JSONArray themes = list(m, "themes"), th = new JSONArray();
        for (int i = 0; i < themes.length(); i++) th.put(theme(themes.opt(i), i, files));
        o.put("themes", th);
        JSONArray sets = list(m, "settings"), st = new JSONArray();
        for (int i = 0; i < sets.length(); i++) st.put(setting(sets.opt(i)));
        o.put("settings", st);
        if (o.getString("desktop").isEmpty() && o.getString("android").isEmpty() && th.length() == 0)
            throw new PluginError("the plugin has nothing in it: no “desktop”, “android” or “themes”");
        return o;
    }

    static JSONArray list(JSONObject m, String k) throws PluginError {
        if (!m.has(k) || m.isNull(k)) return new JSONArray();
        JSONArray a = m.optJSONArray(k);
        if (a == null) throw new PluginError("“" + k + "” in plugin.json must be a list");
        JSONArray out = new JSONArray();
        for (int i = 0; i < a.length() && i < 40; i++) out.put(a.opt(i));
        return out;
    }

    static JSONObject theme(Object x, int i, Set<String> files) throws Exception {
        if (!(x instanceof JSONObject)) throw new PluginError("theme " + (i + 1) + " in plugin.json isn't an object");
        JSONObject t = (JSONObject) x, o = new JSONObject();
        String id = t.optString("id", "theme" + (i + 1));
        if (!id.matches("^[A-Za-z0-9_-]{1,40}$")) throw new PluginError("theme id “" + id + "” may only have letters, digits, _ and -");
        o.put("id", id);
        o.put("label", t.optString("label", "Theme " + (i + 1)));
        o.put("light", t.optBoolean("light", false));
        JSONObject cols = t.optJSONObject("colors"), c = new JSONObject();
        if (cols != null) for (String k : COLORS) {
            String v = cols.optString(k, "").trim();
            if (COLOR.matcher(v).matches()) c.put(k, v.toLowerCase(Locale.ROOT));
        }
        o.put("colors", c);
        String acc = t.optString("accent", "");
        o.put("accent", acc.matches("^#[0-9a-fA-F]{6}$") ? acc.toLowerCase(Locale.ROOT) : "");
        JSONObject f = t.optJSONObject("font"), fo = new JSONObject();
        if (f != null && !f.optString("family").isEmpty()) {
            fo.put("family", f.optString("family"));
            if (!f.optString("file").isEmpty()) {
                JSONObject tmp = new JSONObject().put("f", f.optString("file"));
                fo.put("file", rel(tmp, "f", files, ".ttf", ".otf", ".woff", ".woff2"));
            }
        }
        o.put("font", fo);
        o.put("qss", t.has("qss") ? rel(t, "qss", files, ".qss", ".css") : "");
        o.put("css", t.has("css") ? rel(t, "css", files, ".css") : "");
        return o;
    }

    static JSONObject setting(Object x) throws Exception {
        if (!(x instanceof JSONObject) || ((JSONObject) x).optString("key").isEmpty())
            throw new PluginError("each of the plugin's settings needs a “key”");
        JSONObject s = (JSONObject) x, o = new JSONObject();
        String type = s.optString("type", "text");
        if (!TYPES.contains(type)) throw new PluginError("setting “" + s.optString("key") + "” has a type MuZiqMD doesn't know: " + type);
        o.put("key", s.optString("key"));
        o.put("type", type);
        o.put("label", s.optString("label", s.optString("key")));
        o.put("help", s.optString("help", ""));
        JSONArray opts = new JSONArray();
        if ("choice".equals(type)) {
            JSONArray a = s.optJSONArray("options");
            for (int i = 0; a != null && i < a.length() && i < 50; i++) {
                JSONArray pair = a.optJSONArray(i);
                if (pair != null && pair.length() == 2) opts.put(new JSONArray().put(pair.optString(0)).put(pair.optString(1)));
                else opts.put(new JSONArray().put(a.optString(i)).put(a.optString(i)));
            }
            o.put("options", opts);
        }
        Object d = s.opt("default");
        if (d == null || d == JSONObject.NULL) {
            d = "toggle".equals(type) ? (Object) false : "number".equals(type) ? (Object) 0
                    : "choice".equals(type) && opts.length() > 0 ? opts.getJSONArray(0).getString(0) : "";
        }
        o.put("default", d);
        return o;
    }

    // ---------------- the file ----------------
    static final class Opened {
        ZipFile zip;
        String prefix;
        JSONObject manifest;
        Set<String> files = new HashSet<>();
    }

    static Opened open(File f) throws Exception {
        if (f.length() > MAX_ZIP) throw new PluginError("the file is too big for a plugin (over " + (MAX_ZIP >> 20) + " MB)");
        ZipFile z;
        try { z = new ZipFile(f); } catch (Exception e) { throw new PluginError("it isn't a MuZiqMD plugin (not a .muzplugin file)"); }
        Opened o = new Opened();
        o.zip = z;
        long size = 0;
        int n = 0;
        Set<String> all = new HashSet<>();
        Enumeration<? extends ZipEntry> en = z.entries();
        while (en.hasMoreElements()) {
            ZipEntry e = en.nextElement();
            if (e.isDirectory()) continue;
            if (++n > MAX_FILES) { z.close(); throw new PluginError("the plugin has too many files"); }
            if (!safeRel(e.getName())) { z.close(); throw new PluginError("the plugin has a file outside itself: " + e.getName()); }
            size += Math.max(0, e.getSize());
            all.add(e.getName());
        }
        if (size > MAX_UNPACKED) { z.close(); throw new PluginError("the plugin is too big unpacked"); }
        String prefix = "";
        if (!all.contains("plugin.json")) {
            Set<String> tops = new HashSet<>();
            for (String s : all) tops.add(s.split("/")[0]);
            if (tops.size() == 1 && all.contains(tops.iterator().next() + "/plugin.json")) prefix = tops.iterator().next() + "/";
            else { z.close(); throw new PluginError("it isn't a MuZiqMD plugin: no plugin.json in it"); }
        }
        o.prefix = prefix;
        for (String s : all) if (s.startsWith(prefix)) o.files.add(s.substring(prefix.length()));
        JSONObject raw;
        try {
            String t = new String(Util.readAll(z.getInputStream(z.getEntry(prefix + "plugin.json"))), StandardCharsets.UTF_8);
            if (t.startsWith("\uFEFF")) t = t.substring(1);
            raw = new JSONObject(t);
        } catch (Exception e) {
            z.close();
            throw new PluginError("plugin.json can't be read: " + e.getMessage());
        }
        try { o.manifest = check(raw, o.files); } catch (Exception e) { z.close(); throw e; }
        return o;
    }

    /** What a plugin file is, checked (nothing is installed). */
    static JSONObject preview(File f) throws Exception {
        Opened o = open(f);
        o.zip.close();
        return o.manifest;
    }

    /** Unpack a plugin file into files/plugins/<id>, replacing the copy there all at once. */
    static JSONObject install(Context c, File f) throws Exception {
        Opened o = open(f);
        String id = o.manifest.getString("id");
        File root = dir(c);
        root.mkdirs();
        File tmp = new File(root, ".new-" + id + "-" + System.nanoTime());
        try {
            String canonTmp = tmp.getCanonicalPath() + File.separator;
            Enumeration<? extends ZipEntry> en = o.zip.entries();
            while (en.hasMoreElements()) {
                ZipEntry e = en.nextElement();
                if (e.isDirectory() || !e.getName().startsWith(o.prefix)) continue;
                File dest = new File(tmp, e.getName().substring(o.prefix.length()));
                if (!dest.getCanonicalPath().startsWith(canonTmp)) throw new PluginError("bad path in the plugin");
                dest.getParentFile().mkdirs();
                try (InputStream in = o.zip.getInputStream(e); OutputStream out = new FileOutputStream(dest)) {
                    byte[] buf = new byte[65536];
                    int n;
                    while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                }
            }
            JSONObject meta = new JSONObject();
            meta.put("sha256", sha256(f));
            meta.put("at", System.currentTimeMillis());
            Util.writeAtomic(new File(tmp, ".installed.json"), meta.toString().getBytes(StandardCharsets.UTF_8));
            File fin = new File(root, id), old = new File(root, id + ".old");
            Util.deleteTree(old);
            if (fin.exists() && !fin.renameTo(old)) throw new PluginError("couldn't replace the plugin's old copy");
            if (!tmp.renameTo(fin)) { old.renameTo(fin); throw new PluginError("couldn't put the plugin in place"); }
            Util.deleteTree(old);
        } catch (Exception e) {
            Util.deleteTree(tmp);
            throw e;
        } finally {
            o.zip.close();
        }
        return o.manifest;
    }

    static void remove(Context c, String id, boolean keepData) throws Exception {
        if (!ID.matcher(id).matches()) throw new PluginError("bad plugin id");
        Util.deleteTree(new File(dir(c), id));
        if (!keepData) Util.deleteTree(dataDir(c, id));
    }

    /** Every installed plugin: {dir, plugins: [{id, manifest | null, problem, stamp}]}. */
    static JSONObject list(Context c) throws Exception {
        JSONObject out = new JSONObject();
        File root = dir(c);
        out.put("dir", root.getAbsolutePath());
        JSONArray a = new JSONArray();
        File[] kids = root.listFiles();
        if (kids != null) {
            java.util.Arrays.sort(kids);
            for (File k : kids) {
                if (!k.isDirectory() || k.getName().startsWith(".") || k.getName().endsWith(".old")) continue;
                JSONObject p = new JSONObject();
                p.put("id", k.getName());
                File mf = new File(k, "plugin.json");
                p.put("stamp", mf.lastModified());
                try {
                    String t = new String(Util.readRange(mf, 0, 0), StandardCharsets.UTF_8);
                    if (t.startsWith("\uFEFF")) t = t.substring(1);
                    Set<String> files = new HashSet<>();
                    walk(k, "", files);
                    JSONObject m = check(new JSONObject(t), files);
                    if (!m.getString("id").equals(k.getName())) throw new PluginError("its folder doesn't match its id");
                    p.put("manifest", m);
                } catch (Exception e) {
                    p.put("manifest", JSONObject.NULL);
                    p.put("problem", e instanceof PluginError ? e.getMessage() : "its plugin.json can't be read: " + e.getMessage());
                }
                a.put(p);
            }
        }
        out.put("plugins", a);
        return out;
    }

    static void walk(File d, String pre, Set<String> out) {
        File[] kids = d.listFiles();
        if (kids == null) return;
        for (File k : kids) {
            if (k.isDirectory()) walk(k, pre + k.getName() + "/", out);
            else out.add(pre + k.getName());
        }
    }

    /** GET /plugins/<id>/<file>: a file of an installed plugin, for the page (its JavaScript, pictures…). */
    static WebResourceResponse serve(Context c, String path) throws Exception {
        String rest = path.substring("/plugins/".length());
        int slash = rest.indexOf('/');
        if (slash <= 0) throw new LocalApi.HttpError(404, "no such file");
        String id = rest.substring(0, slash), rel = Uri.decode(rest.substring(slash + 1));
        if (!ID.matcher(id).matches() || !safeRel(rel)) throw new LocalApi.HttpError(403, "bad path");
        File base = new File(dir(c), id);
        File f = new File(base, rel);
        if (!f.getCanonicalPath().startsWith(base.getCanonicalPath() + File.separator) || !f.isFile())
            throw new LocalApi.HttpError(404, "no such file");
        Map<String, String> h = new HashMap<>();
        h.put("Cache-Control", "no-cache");
        String mime = mime(rel);
        return new WebResourceResponse(mime, mime.startsWith("text/") || mime.endsWith("json") ? "utf-8" : null, 200, "OK", h,
                new FileInputStream(f));
    }

    static String mime(String p) {
        String l = p.toLowerCase(Locale.ROOT);
        if (l.endsWith(".mjs")) return "text/javascript";
        if (l.endsWith(".ttf")) return "font/ttf";
        if (l.endsWith(".otf")) return "font/otf";
        if (l.endsWith(".woff")) return "font/woff";
        if (l.endsWith(".ogg") || l.endsWith(".oga")) return "audio/ogg";
        if (l.endsWith(".mp3")) return "audio/mpeg";
        if (l.endsWith(".wav")) return "audio/wav";
        if (l.endsWith(".gif")) return "image/gif";
        return Util.mimeFor(p);
    }

    // ---------------- its own data ----------------
    static String dataGet(Context c, String id) throws Exception {
        if (!ID.matcher(id == null ? "" : id).matches()) throw new LocalApi.HttpError(400, "bad plugin id");
        File f = new File(dataDir(c, id), "storage.json");
        return f.isFile() ? new String(Util.readRange(f, 0, 0), StandardCharsets.UTF_8) : "{}";
    }

    static void dataSet(Context c, String id, String body) throws Exception {
        if (!ID.matcher(id == null ? "" : id).matches()) throw new LocalApi.HttpError(400, "bad plugin id");
        new JSONObject(body);     // only JSON goes in
        File d = dataDir(c, id);
        d.mkdirs();
        Util.writeAtomic(new File(d, "storage.json"), body.getBytes(StandardCharsets.UTF_8));
    }

    // ---------------- the catalogue ----------------
    /** Download a catalogue's plugin file, checked against its SHA-256: {file}. */
    static JSONObject download(Context c, String url, String want) throws Exception {
        if (want == null || want.isEmpty()) throw new PluginError("the catalogue doesn't list a checksum for this plugin, so it won't be installed");
        if (!url.startsWith("https://") && !url.startsWith("http://")) throw new PluginError("bad address");
        File out = new File(inbox(c), "dl-" + System.nanoTime() + ".muzplugin");
        HttpURLConnection h = null;
        try {
            String at = url;
            for (int hop = 0; ; hop++) {
                h = (HttpURLConnection) new URL(at).openConnection();
                h.setInstanceFollowRedirects(false);
                h.setConnectTimeout(15000);
                h.setReadTimeout(60000);
                h.setRequestProperty("User-Agent", "MuZiqMD/" + BuildInfo.VERSION + " (Android)");
                int code = h.getResponseCode();
                if (code >= 300 && code < 400 && h.getHeaderField("Location") != null && hop < 5) {
                    at = new URL(new URL(at), h.getHeaderField("Location")).toString();
                    h.disconnect();
                    continue;
                }
                if (code != 200) throw new PluginError("downloading the plugin failed (" + code + ")");
                break;
            }
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            long n = 0;
            try (InputStream in = h.getInputStream(); OutputStream o = new FileOutputStream(out)) {
                byte[] buf = new byte[65536];
                int k;
                while ((k = in.read(buf)) > 0) {
                    n += k;
                    if (n > MAX_ZIP) throw new PluginError("the plugin is too big");
                    md.update(buf, 0, k);
                    o.write(buf, 0, k);
                }
            }
            if (!hex(md.digest()).equalsIgnoreCase(want)) throw new PluginError("the downloaded plugin doesn't match the catalogue (its checksum is different), so it wasn't installed");
        } catch (Exception e) {
            out.delete();
            throw e;
        } finally {
            if (h != null) h.disconnect();
        }
        return new JSONObject().put("file", out.getName());
    }

    /** A file in the inbox (picked or downloaded), by name. */
    static File inboxFile(Context c, String name) throws Exception {
        if (name == null || !name.matches("^[A-Za-z0-9._-]{1,80}$")) throw new LocalApi.HttpError(400, "bad file");
        File f = new File(inbox(c), name);
        if (!f.isFile()) throw new PluginError("the plugin file is gone; pick it again");
        return f;
    }

    static String sha256(File f) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        try (InputStream in = new FileInputStream(f)) {
            byte[] buf = new byte[65536];
            int n;
            while ((n = in.read(buf)) > 0) md.update(buf, 0, n);
        }
        return hex(md.digest());
    }

    static String hex(byte[] b) {
        StringBuilder sb = new StringBuilder();
        for (byte x : b) sb.append(String.format(Locale.ROOT, "%02x", x));
        return sb.toString();
    }

    /** Copy what the document picker gave into the inbox (Settings → Plugins → Add from file). */
    static void takePicked(Context c, Uri uri) {
        JSONObject o = new JSONObject();
        try {
            String name = "picked-" + System.nanoTime() + ".muzplugin";
            File dest = new File(inbox(c), name);
            long n = 0;
            try (InputStream in = c.getContentResolver().openInputStream(uri); OutputStream out = new FileOutputStream(dest)) {
                if (in == null) throw new PluginError("couldn't open that file");
                byte[] buf = new byte[65536];
                int k;
                while ((k = in.read(buf)) > 0) {
                    n += k;
                    if (n > MAX_ZIP) throw new PluginError("the file is too big for a plugin");
                    out.write(buf, 0, k);
                }
            }
            o.put("file", name);
        } catch (Exception e) {
            try { o.put("error", e instanceof PluginError ? e.getMessage() : String.valueOf(e.getMessage())); } catch (Exception ignored) { }
        }
        picked = o;
    }

    static void tidyInbox(Context c) {
        File[] old = inbox(c).listFiles();
        long cut = System.currentTimeMillis() - 24 * 3600 * 1000L;
        if (old != null) for (File f : old) if (f.lastModified() < cut) f.delete();
    }
}
