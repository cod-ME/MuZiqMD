package app.muziqmd;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.Settings;
import android.util.Base64;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.InputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Enumeration;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Serves the UI and the same /api routes as the Linux app, inside the WebView
 * (GET via request interception, POST via the JavaScript bridge).
 */
final class LocalApi {
    // music, plus videos (their sound is played, like AIMP does)
    static final Pattern AUDIO = Pattern.compile(".*\\.(mp3|flac|ogg|oga|opus|m4a|m4b|mp4|aac|alac|wav|aif|aiff|aifc|ape|wv|wma|mka|webm|amr|ac3|3gp|mkv|m4v|mov|avi|wmv|flv|ts|mpg|mpeg|ogv)$", Pattern.CASE_INSENSITIVE);
    static final Pattern IMAGE = Pattern.compile(".*\\.(jpe?g|png|webp)$", Pattern.CASE_INSENSITIVE);
    static final Pattern SIDE = Pattern.compile(".*\\.(lrc|txt)$", Pattern.CASE_INSENSITIVE);
    static final Pattern STORE = Pattern.compile("^((settings|library|state)\\.json|lyrics/[0-9a-f]{16}\\.json|cache/[a-z0-9_.-]{1,80}\\.json)$");
    static final Pattern DOWNLOAD = Pattern.compile("^(art/u?[0-9a-f]{15,16}\\.jpg|podcasts/[0-9a-f]{16}/[0-9a-f]{16}\\.(mp3|m4a|aac|ogg|opus|wav))$");
    static final Pattern CACHE = Pattern.compile("^art/u?[0-9a-f]{15,16}\\.jpg$");
    static final Pattern DL_DELETE = Pattern.compile("^podcasts/[0-9a-f]{16}(/[0-9a-f]{16}\\.\\w{2,4})?$");

    final Activity act;
    final MuzApp app;
    long settingsMtime = -1;
    List<String> roots = new ArrayList<>();

    LocalApi(Activity a) {
        act = a;
        app = MuzApp.app;
    }

    static class HttpError extends Exception {
        final int code;
        HttpError(int code, String msg) { super(msg); this.code = code; }
    }

    // ---------------- GET ----------------
    WebResourceResponse handle(WebResourceRequest req) {
        Uri u = req.getUrl();
        String p = u.getPath() == null ? "/" : u.getPath();
        try {
            if (p.startsWith("/ui/")) return asset("ui/" + p.substring(4));
            if (p.startsWith("/plugins/")) return Plugins.serve(act, p);     // an installed plugin's files
            switch (p) {
                case "/api/plugins": return json(Plugins.list(act).toString());
                case "/api/plugins/picked": {
                    JSONObject pk = Plugins.picked;
                    return json(pk == null ? "{\"waiting\":true}" : pk.toString());
                }
                case "/api/plugins/data": return json(Plugins.dataGet(act, u.getQueryParameter("id")));
                case "/api/info": return json(info().toString());
                case "/api/ls": return json(ls(u.getQueryParameter("path")).toString());
                case "/api/scan": return json(scan(u.getQueryParameter("root")).toString());
                case "/api/read": return read(u);
                case "/api/thumb": return thumb(u);
                case "/api/crash/list": return json(Crash.list().toString());
                case "/api/crash/read": return respond(200, "text/plain", Crash.read(u.getQueryParameter("name")).getBytes(StandardCharsets.UTF_8));
                case "/api/store": return json(storeGet(u.getQueryParameter("name")));
                case "/api/events/have": return json(app.events.have().toString());
                case "/api/events/get": return json(app.events.get(u.getQueryParameter("dev"), intParam(u, "after")));
                case "/api/events/all": return json(app.events.all());
                case "/api/sync/discover": return json(discover().toString());
                case "/api/sync/server": return json(Link.the.serverStatus().toString());
                case "/api/link/status": return json(Link.the.status().toString());
                case "/api/update/check": {
                    try { return json(Updater.check().toString()); } catch (Exception e) { throw new HttpError(502, e.getMessage()); }
                }
                case "/api/update/progress": return json(Updater.progress().toString());
                case "/api/out/find": {
                    JSONArray a = new JSONArray();
                    for (Outputs.Output o : Link.the.findOutputs(2500)) { found.put(o.id, o); a.put(o.describe()); }
                    return json(a.toString());
                }
                case "/api/sync/scan": {
                    String port = u.getQueryParameter("port");
                    return json(scanLan(port == null ? 47800 : Integer.parseInt(port)).toString());
                }
                case "/api/cache": {
                    String name = u.getQueryParameter("name");
                    if (name == null || !CACHE.matcher(name).matches()) throw new HttpError(400, "bad name");
                    File f = new File(app.cfg, name);
                    if (!f.isFile()) throw new FileNotFoundException(name);
                    return respond(200, "image/jpeg", Util.readRange(f, 0, 0));
                }
                case "/api/cache/list": {
                    String d = u.getQueryParameter("dir");
                    if (!"art".equals(d) && !"lyrics".equals(d)) throw new HttpError(400, "bad dir");
                    JSONArray a = new JSONArray();
                    String[] names = new File(app.cfg, d).list();
                    if (names != null) for (String n : names) a.put(d + "/" + n);
                    return json(a.toString());
                }
                case "/api/downloads": {
                    JSONArray a = new JSONArray();
                    Set<String> names = new HashSet<>();
                    for (File root : Downloads.roots(app)) {
                        File[] feeds = new File(root, "podcasts").listFiles();
                        if (feeds != null) for (File fd : feeds) {
                            File[] eps = fd.listFiles();
                            if (eps != null) for (File ep : eps) {
                                if (ep.getName().endsWith(".part") || ep.getName().startsWith(".")) continue;
                                String name = "podcasts/" + fd.getName() + "/" + ep.getName();
                                if (!names.add(name)) continue;
                                JSONObject o = new JSONObject();
                                o.put("name", name);
                                o.put("path", ep.getAbsolutePath());
                                a.put(o);
                            }
                        }
                    }
                    return json(a.toString());
                }
                case "/api/downloads/progress": return json(Downloads.progress().toString());
                case "/api/proxy": return proxy(u.getQueryParameter("url"), req.getRequestHeaders());
                case "/api/meta": return json(meta(u.getQueryParameter("path")).toString());
                case "/api/waveform": {
                    String path = u.getQueryParameter("path");
                    // a song another device plays through this phone: the waveform it sent
                    String sent = MuzApp.app.player.guestWaveFor(path);
                    if (sent != null) return json("{\"peaks\":" + JSONObject.quote(sent) + "}");
                    if (path == null || !allowed(path) || !new File(path).isFile()) throw new HttpError(404, "no file");
                    byte[] w = Media.waveform(act.getFilesDir(), path);
                    if (w == null) throw new HttpError(404, "no audio");
                    return json("{\"peaks\":" + JSONObject.quote(Base64.encodeToString(w, Base64.NO_WRAP)) + "}");
                }
                case "/api/vart": {
                    String path = u.getQueryParameter("path");
                    if (path == null || !allowed(path) || !new File(path).isFile()) throw new HttpError(404, "no file");
                    byte[] pic = Media.videoPicture(act.getFilesDir(), path);
                    if (pic == null) throw new HttpError(404, "no picture");
                    return respond(200, pic.length > 3 && pic[0] == (byte) 0x89 ? "image/png" : "image/jpeg", pic);
                }
            }
            throw new HttpError(404, "no such route");
        } catch (HttpError e) {
            return error(e.code, e.getMessage());
        } catch (FileNotFoundException e) {
            return error(404, "not found");
        } catch (SecurityException e) {
            return error(403, "no permission");
        } catch (Exception e) {
            return error(500, e.toString());
        }
    }

    /** Title, artist, album and length of a file the tag reader doesn't know (videos, odd formats). */
    JSONObject meta(String path) throws Exception {
        JSONObject o = new JSONObject();
        android.media.MediaMetadataRetriever r = new android.media.MediaMetadataRetriever();
        try {
            r.setDataSource(path);
            String d = r.extractMetadata(android.media.MediaMetadataRetriever.METADATA_KEY_DURATION);
            if (d != null) o.put("duration", Long.parseLong(d) / 1000.0);
            String[][] keys = {{"title", "" + android.media.MediaMetadataRetriever.METADATA_KEY_TITLE},
                    {"artist", "" + android.media.MediaMetadataRetriever.METADATA_KEY_ARTIST},
                    {"album", "" + android.media.MediaMetadataRetriever.METADATA_KEY_ALBUM},
                    {"albumArtist", "" + android.media.MediaMetadataRetriever.METADATA_KEY_ALBUMARTIST},
                    {"genre", "" + android.media.MediaMetadataRetriever.METADATA_KEY_GENRE},
                    {"year", "" + android.media.MediaMetadataRetriever.METADATA_KEY_YEAR}};
            for (String[] k : keys) {
                String v = r.extractMetadata(Integer.parseInt(k[1]));
                if (v != null && v.trim().length() > 0) o.put(k[0], v.trim());
            }
            String vid = r.extractMetadata(android.media.MediaMetadataRetriever.METADATA_KEY_HAS_VIDEO);
            if ("yes".equals(vid)) o.put("video", true);
            o.put("codec", path.replaceAll(".*\\.", "").toUpperCase());
        } finally {
            try { r.release(); } catch (Exception ignored) { }
        }
        return o;
    }

    // ---------------- POST (from the bridge) ----------------
    /** TVs and speakers found by the last search, by id. */
    final java.util.Map<String, Outputs.Output> found = new java.util.concurrent.ConcurrentHashMap<>();

    String post(String url, String body) throws Exception {
        Uri u = Uri.parse(url);
        String p = u.getPath();
        switch (p == null ? "" : p) {
            case "/api/store": {
                String name = u.getQueryParameter("name");
                if (name == null || !STORE.matcher(name).matches()) throw new HttpError(400, "bad store name");
                Util.writeAtomic(new File(app.cfg, name), body.getBytes(StandardCharsets.UTF_8));
                if (name.equals("settings.json")) settingsMtime = -1;
                return "{\"ok\":true}";
            }
            case "/api/events/append": return app.events.append(new JSONObject(body)).toString();
            case "/api/events/import": return "{\"imported\":" + app.events.importEvents(new JSONArray(body)) + "}";
            case "/api/net": return Util.net(new JSONObject(body)).toString();
            // ---- plugins (ui/js/plugins.js) ----
            case "/api/plugins/pick": {
                Plugins.picked = null;
                act.runOnUiThread(new Runnable() { @Override public void run() { ((MainActivity) act).pickPlugin(); } });
                return "{\"ok\":true}";
            }
            case "/api/plugins/preview": {
                try { return Plugins.preview(Plugins.inboxFile(act, new JSONObject(body).optString("file"))).toString(); }
                catch (Plugins.PluginError e) { throw new HttpError(422, e.getMessage()); }
            }
            case "/api/plugins/install": {
                try { return Plugins.install(act, Plugins.inboxFile(act, new JSONObject(body).optString("file"))).toString(); }
                catch (Plugins.PluginError e) { throw new HttpError(422, e.getMessage()); }
            }
            case "/api/plugins/remove": {
                JSONObject o = new JSONObject(body);
                Plugins.remove(act, o.optString("id"), o.optBoolean("keepData", false));
                return "{\"ok\":true}";
            }
            case "/api/plugins/download": {
                JSONObject o = new JSONObject(body);
                try { return Plugins.download(act, o.optString("url"), o.optString("sha256")).toString(); }
                catch (Plugins.PluginError e) { throw new HttpError(422, e.getMessage()); }
            }
            case "/api/plugins/data": Plugins.dataSet(act, u.getQueryParameter("id"), body); return "{\"ok\":true}";
            case "/api/device": {
                String name = new JSONObject(body).optString("name", "").trim();
                if (name.length() > 0) {
                    app.deviceName = name.length() > 60 ? name.substring(0, 60) : name;
                    app.saveDevice();
                    JSONObject ev = new JSONObject();
                    ev.put("type", "device");
                    ev.put("name", app.deviceName);
                    ev.put("ts", System.currentTimeMillis());
                    app.events.append(ev);
                }
                return info().toString();
            }
            case "/api/allfiles": {
                if (Build.VERSION.SDK_INT >= 30) {
                    act.runOnUiThread(new Runnable() {
                        @Override public void run() {
                            try {
                                act.startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:" + act.getPackageName())));
                            } catch (Exception e) {
                                act.startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
                            }
                        }
                    });
                }
                return "{\"ok\":true}";
            }
            case "/api/mpris": return "{\"ok\":true}";
            case "/api/download": {
                JSONObject o = new JSONObject(body);
                return download(o.optString("url"), o.optString("name")).toString();
            }
            case "/api/downloads/delete": {
                String name = new JSONObject(body).optString("name");
                if (!DL_DELETE.matcher(name).matches()) throw new HttpError(400, "bad name");
                for (File root : Downloads.roots(app)) Util.deleteTree(new File(root, name));
                return "{\"ok\":true}";
            }
            case "/api/downloads/cancel": {
                String name = new JSONObject(body).optString("name");
                return "{\"ok\":" + Downloads.cancel(name) + "}";
            }
            case "/api/downloaddir": {
                // Settings → Podcasts → Download folder ("" = the app's own storage); moves what's there
                JSONObject o = new JSONObject(body);
                String path = o.optString("path", "").trim();
                File old = Downloads.root(app);
                JSONObject out = new JSONObject();
                if (path.length() > 0) {
                    String err = Downloads.checkWritable(new File(path));
                    if (err != null) { out.put("ok", false); out.put("error", err); return out.toString(); }
                }
                app.ui().edit().putString("downloadDir", path).apply();
                File now = Downloads.root(app);
                int moved = o.optBoolean("move", true) ? Downloads.move(old, now) : 0;
                Downloads.mark(new File(now, "podcasts"));
                out.put("ok", true);
                out.put("path", now.getAbsolutePath());
                out.put("moved", moved);
                return out.toString();
            }
            case "/api/theme": {
                final JSONObject o = new JSONObject(body);
                app.saveTheme(o);
                act.runOnUiThread(new Runnable() { @Override public void run() { ((MainActivity) act).applyTheme(); } });
                PlayerWidget.updateAll(act);
                return "{\"ok\":true}";
            }
            case "/api/analyze": return Analyzer.analyze(new JSONObject(body).getString("path")).toString();
            case "/api/duck": {
                JSONObject o = new JSONObject(body);
                MuzApp.app.player.setAutoDuck(o.optBoolean("on"), (float) o.optDouble("level", 0.35), o.optBoolean("mic", true),
                        o.optBoolean("voice", false), o.optDouble("voiceDb", -45));
                return "{\"ok\":true}";
            }
            case "/api/duck/level": {
                // Settings shows the microphone's level: keep listening for a moment more, even if paused
                if (body != null && !body.isEmpty() && new JSONObject(body).optBoolean("calibrate")) MuzApp.app.player.calibrate();
                return MuzApp.app.player.voiceJson();
            }
            case "/api/micperm": {
                act.runOnUiThread(new Runnable() {
                    @Override public void run() {
                        if (act.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED)
                            act.requestPermissions(new String[]{android.Manifest.permission.RECORD_AUDIO}, 42);
                    }
                });
                return "{\"ok\":true}";
            }
            case "/api/vizperm": {
                act.runOnUiThread(new Runnable() {
                    @Override public void run() {
                        if (act.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED)
                            act.requestPermissions(new String[]{android.Manifest.permission.RECORD_AUDIO}, 41);
                    }
                });
                return "{\"ok\":true}";
            }
            case "/api/crash/seen": Crash.markSeen(); return "{\"ok\":true}";
            case "/api/sync/server": return Link.the.configure(new JSONObject(body)).toString();
            case "/api/link/poke": Link.the.poke(); return "{\"ok\":true}";
            case "/api/update/download": Updater.download(app, new JSONObject(body)); return "{\"ok\":true}";
            case "/api/update/auto": return Updater.auto(app, new JSONObject(body)).toString();
            case "/api/update/install": {
                try { return Updater.install(app).toString(); } catch (Exception e) { throw new HttpError(500, e.getMessage()); }
            }
            case "/api/out/select": {
                JSONObject o = new JSONObject(body);
                String id = o.isNull("id") ? null : o.optString("id", null);
                Outputs.Output out = null;
                if (id != null && id.startsWith("dev:")) {
                    JSONObject peer = Link.the.peerById(id.substring(4));
                    if (peer == null) throw new HttpError(404, "that device isn’t paired");
                    for (JSONObject d : Link.the.connectedDevices()) if (d.optString("id").equals(peer.optString("id"))) { peer.put("host", d.optString("host")); peer.put("port", d.optInt("port")); }
                    out = new Outputs.Peer(peer, Link.the.me(true));
                } else if (id != null) {
                    out = found.get(id);
                    if (out == null) throw new HttpError(404, "look for it again");
                }
                final Outputs.Output target = out;
                new android.os.Handler(android.os.Looper.getMainLooper()).post(new Runnable() { @Override public void run() { app.player.setOutput(target); } });
                return "{\"ok\":true}";
            }
            case "/api/log": {
                // errors in the page, and notes from it, into the app log
                JSONObject o = new JSONObject(body);
                String msg = o.optString("msg", "");
                Crash.log("[page " + o.optString("level", "info") + "] " + (msg.length() > 4000 ? msg.substring(0, 4000) : msg));
                return "{\"ok\":true}";
            }
            case "/api/keepawake": {
                final boolean on = new JSONObject(body).optBoolean("on");
                act.runOnUiThread(new Runnable() {
                    @Override public void run() {
                        if (on) act.getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                        else act.getWindow().clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                    }
                });
                return "{\"ok\":true}";
            }
        }
        throw new HttpError(404, "no such route");
    }

    // ---------------- handlers ----------------
    JSONObject info() throws Exception {
        JSONObject o = new JSONObject();
        o.put("platform", "android");
        o.put("version", BuildInfo.VERSION);
        o.put("deviceId", app.deviceId);
        o.put("deviceName", app.deviceName);
        o.put("configDir", app.cfg.getAbsolutePath());
        o.put("home", Environment.getExternalStorageDirectory().getAbsolutePath());
        o.put("canSyncServer", true);
        o.put("allFiles", allFiles());
        o.put("canAskAllFiles", Build.VERSION.SDK_INT >= 30);
        o.put("hasAudioPermission", hasAudioPermission());
        o.put("dataDir", app.dataDir().getAbsolutePath());
        o.put("downloadDir", Downloads.root(app).getAbsolutePath());
        o.put("downloadDirSet", app.ui().getString("downloadDir", "").length() > 0);
        o.put("podcastsDir", new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_PODCASTS), "MuZiqMD").getAbsolutePath());
        boolean metered = false;
        try {
            android.net.ConnectivityManager cm = (android.net.ConnectivityManager) act.getSystemService(android.content.Context.CONNECTIVITY_SERVICE);
            metered = cm != null && cm.isActiveNetworkMetered();
        } catch (Exception ignored) { }
        o.put("metered", metered);
        return o;
    }

    boolean allFiles() {
        return Build.VERSION.SDK_INT >= 30 ? Environment.isExternalStorageManager() : hasAudioPermission();
    }

    boolean hasAudioPermission() {
        String perm = Build.VERSION.SDK_INT >= 33 ? Manifest.permission.READ_MEDIA_AUDIO : Manifest.permission.READ_EXTERNAL_STORAGE;
        return act.checkSelfPermission(perm) == PackageManager.PERMISSION_GRANTED || allFiles30();
    }

    boolean allFiles30() { return Build.VERSION.SDK_INT >= 30 && Environment.isExternalStorageManager(); }

    JSONObject ls(String path) throws Exception {
        JSONObject o = new JSONObject();
        if (path == null || path.isEmpty()) {
            JSONArray places = new JSONArray();
            File primary = Environment.getExternalStorageDirectory();
            places.put(place("Internal storage", primary.getAbsolutePath(), "device"));
            for (String sub : new String[]{"Music", "Download", "Podcasts"}) {
                File f = new File(primary, sub);
                if (f.isDirectory()) places.put(place(sub, f.getAbsolutePath(), "folder"));
            }
            File[] ext = act.getExternalFilesDirs(null);
            if (ext != null) {
                for (File f : ext) {
                    if (f == null) continue;
                    String s = f.getAbsolutePath();
                    int i = s.indexOf("/Android/");
                    if (i <= 0) continue;
                    String root = s.substring(0, i);
                    if (root.equals(primary.getAbsolutePath())) continue;
                    places.put(place("SD card (" + new File(root).getName() + ")", root, "device"));
                }
            }
            o.put("places", places);
            o.put("needsPermission", !hasAudioPermission());
            return o;
        }
        File dir = new File(path);
        if (!dir.isDirectory()) throw new HttpError(404, "folder not found");
        File[] kids = dir.listFiles();
        if (kids == null) throw new HttpError(403, "no permission to open this folder");
        List<String> dirs = new ArrayList<>();
        int audio = 0;
        for (File k : kids) {
            String n = k.getName();
            if (n.startsWith(".")) continue;
            if (k.isDirectory()) dirs.add(n);
            else if (AUDIO.matcher(n).matches()) audio++;
        }
        Collections.sort(dirs, String.CASE_INSENSITIVE_ORDER);
        o.put("path", dir.getAbsolutePath());
        String parent = dir.getParent();
        o.put("parent", parent == null || dir.getAbsolutePath().equals("/storage") ? JSONObject.NULL : parent);
        o.put("dirs", new JSONArray(dirs));
        o.put("audio", audio);
        return o;
    }

    static JSONObject place(String name, String path, String icon) throws Exception {
        JSONObject o = new JSONObject();
        o.put("name", name);
        o.put("path", path);
        o.put("icon", icon);
        return o;
    }

    JSONObject scan(String root) throws Exception {
        if (root == null) throw new HttpError(400, "no root");
        File r = new File(root);
        if (!r.isDirectory()) throw new HttpError(404, "folder not found");
        JSONArray files = new JSONArray(), images = new JSONArray();
        Set<String> seen = new HashSet<>();
        walk(r, files, images, seen, 0);
        JSONObject o = new JSONObject();
        o.put("root", root);
        o.put("files", files);
        o.put("images", images);
        return o;
    }

    void walk(File dir, JSONArray files, JSONArray images, Set<String> seen, int depth) throws Exception {
        if (depth > 40) return;
        String canon;
        try { canon = dir.getCanonicalPath(); } catch (Exception e) { return; }
        if (!seen.add(canon)) return;
        File[] kids = dir.listFiles();
        if (kids == null) return;
        Arrays.sort(kids);
        for (File k : kids) {
            String n = k.getName();
            if (n.startsWith(".")) continue;
            if (k.isDirectory()) {
                if (depth == 0 && n.equals("Android")) continue;
                if (new File(k, Downloads.MARKER).exists()) continue;   // downloaded podcast episodes, not songs
                walk(k, files, images, seen, depth + 1);
            } else if (AUDIO.matcher(n).matches()) {
                JSONObject f = new JSONObject();
                f.put("p", k.getAbsolutePath());
                f.put("s", k.length());
                f.put("m", k.lastModified());
                files.put(f);
            } else if (IMAGE.matcher(n).matches()) {
                images.put(k.getAbsolutePath());
            }
        }
    }

    List<String> roots() {
        File f = new File(app.cfg, "settings.json");
        long m = f.lastModified();
        if (m != settingsMtime) {
            settingsMtime = m;
            List<String> out = new ArrayList<>();
            try {
                JSONArray a = new JSONObject(Util.readText(f)).optJSONArray("roots");
                if (a != null) for (int i = 0; i < a.length(); i++) out.add(new File(a.getString(i)).getCanonicalPath());
            } catch (Exception ignored) { }
            roots = out;
        }
        return roots;
    }

    boolean allowed(String path) {
        try {
            String c = new File(path).getCanonicalPath();
            for (String r : roots()) if (c.equals(r) || c.startsWith(r.endsWith("/") ? r : r + "/")) return true;
        } catch (Exception ignored) { }
        return false;
    }

    WebResourceResponse read(Uri u) throws Exception {
        String path = u.getQueryParameter("path");
        if (path == null) throw new HttpError(400, "no path");
        File f = new File(path);
        if ("1".equals(u.getQueryParameter("opt")) && !f.isFile()) return respond(204, "text/plain", new byte[0]);
        if (!(AUDIO.matcher(path).matches() || IMAGE.matcher(path).matches() || SIDE.matcher(path).matches()))
            throw new HttpError(403, "not a media file");
        if (!allowed(path)) throw new HttpError(403, "outside your library folders");
        if (!f.isFile()) throw new FileNotFoundException(path);
        byte[] data = Util.readRange(f, longParam(u, "off"), intParam(u, "len"));
        if ("1".equals(u.getQueryParameter("b64pic"))) {
            byte[] raw = Base64.decode(data, Base64.DEFAULT);
            int ml = be32(raw, 4), dl = be32(raw, 8 + ml), off = 12 + ml + dl + 16, n = be32(raw, off);
            data = Arrays.copyOfRange(raw, off + 4, off + 4 + n);
        }
        String type = u.getQueryParameter("type");
        if (type == null || !type.startsWith("image/")) type = Util.mimeFor(path);
        return respond(200, type, data);
    }

    /** A cover made small for where it's shown (a row in a list, a card in the grid): `src` is the
     *  picture's own /api/read, /api/cache or /api/vart address, `w` the pixels wanted. Covers built
     *  into songs are often 1000-3000 pixels across; drawn as small thumbnails they still took their
     *  full size in memory (up to 30 MB each). Made once, kept in the cache folder. */
    WebResourceResponse thumb(Uri u) throws Exception {
        String src = u.getQueryParameter("src");
        int w = Math.max(32, Math.min(1024, intParam(u, "w")));
        if (src == null || !src.startsWith("/api/")) throw new HttpError(400, "bad src");
        File out = new File(new File(act.getCacheDir(), "thumb"), Util.sha1(src + "|" + w) + ".jpg");
        if (out.isFile() && out.length() > 0) return respond(200, "image/jpeg", Util.readRange(out, 0, 0));
        Uri su = Uri.parse("http://localhost" + src);
        WebResourceResponse r = handle(new SimpleRequest(su));
        if (r == null || r.getStatusCode() != 200) return r;
        byte[] data = Util.readStream(r.getData());
        android.graphics.BitmapFactory.Options o = new android.graphics.BitmapFactory.Options();
        o.inJustDecodeBounds = true;
        android.graphics.BitmapFactory.decodeByteArray(data, 0, data.length, o);
        if (o.outWidth <= 0 || o.outHeight <= 0) throw new HttpError(415, "not a picture");
        if (o.outWidth <= w * 5 / 4 && o.outHeight <= w * 5 / 4) return respond(200, r.getMimeType(), data);   // small already
        int ss = 1;
        while (o.outWidth / (ss * 2) >= w && o.outHeight / (ss * 2) >= w) ss *= 2;
        android.graphics.BitmapFactory.Options o2 = new android.graphics.BitmapFactory.Options();
        o2.inSampleSize = ss;
        android.graphics.Bitmap b = android.graphics.BitmapFactory.decodeByteArray(data, 0, data.length, o2);
        if (b == null) throw new HttpError(415, "not a picture");
        float k = (float) w / Math.min(b.getWidth(), b.getHeight());
        if (k < 1f) {
            android.graphics.Bitmap s2 = android.graphics.Bitmap.createScaledBitmap(b, Math.max(1, Math.round(b.getWidth() * k)), Math.max(1, Math.round(b.getHeight() * k)), true);
            if (s2 != b) b.recycle();
            b = s2;
        }
        java.io.ByteArrayOutputStream bo = new java.io.ByteArrayOutputStream();
        b.compress(android.graphics.Bitmap.CompressFormat.JPEG, 86, bo);
        b.recycle();
        byte[] jpg = bo.toByteArray();
        Media.write(out, jpg);
        return respond(200, "image/jpeg", jpg);
    }

    /** Just enough of a request to run one of our own GET routes from the inside. */
    static class SimpleRequest implements WebResourceRequest {
        final Uri u;
        SimpleRequest(Uri u) { this.u = u; }
        @Override public Uri getUrl() { return u; }
        @Override public boolean isForMainFrame() { return false; }
        @Override public boolean isRedirect() { return false; }
        @Override public boolean hasGesture() { return false; }
        @Override public String getMethod() { return "GET"; }
        @Override public Map<String, String> getRequestHeaders() { return new HashMap<>(); }
    }

    static int be32(byte[] b, int i) {
        return ((b[i] & 0xff) << 24) | ((b[i + 1] & 0xff) << 16) | ((b[i + 2] & 0xff) << 8) | (b[i + 3] & 0xff);
    }

    String storeGet(String name) throws Exception {
        if (name == null || !STORE.matcher(name).matches()) throw new HttpError(400, "bad store name");
        File f = new File(app.cfg, name);
        return f.isFile() ? Util.readText(f) : "null";
    }

    JSONArray discover() throws Exception {
        Map<String, JSONObject> found = new HashMap<>();
        try (DatagramSocket s = new DatagramSocket()) {
            s.setBroadcast(true);
            s.setSoTimeout(200);
            Set<InetAddress> targets = new HashSet<>();
            targets.add(InetAddress.getByName("255.255.255.255"));
            Enumeration<NetworkInterface> ifs = NetworkInterface.getNetworkInterfaces();
            while (ifs != null && ifs.hasMoreElements()) {
                NetworkInterface ni = ifs.nextElement();
                if (!ni.isUp() || ni.isLoopback()) continue;
                for (InterfaceAddress ia : ni.getInterfaceAddresses()) if (ia.getBroadcast() != null) targets.add(ia.getBroadcast());
            }
            byte[] msg = "MUZIQMD_DISCOVER".getBytes(StandardCharsets.US_ASCII);
            for (InetAddress t : targets) {
                try { s.send(new DatagramPacket(msg, msg.length, t, 47801)); } catch (Exception ignored) { }
            }
            long end = System.currentTimeMillis() + 1500;
            byte[] buf = new byte[2048];
            while (System.currentTimeMillis() < end) {
                DatagramPacket pk = new DatagramPacket(buf, buf.length);
                try { s.receive(pk); } catch (SocketTimeoutException e) { continue; }
                try {
                    JSONObject o = new JSONObject(new String(pk.getData(), 0, pk.getLength(), StandardCharsets.UTF_8));
                    if (!"muziqmd".equals(o.optString("app")) || app.deviceId.equals(o.optString("id"))) continue;
                    o.put("host", pk.getAddress().getHostAddress());
                    found.put(o.optString("id"), o);
                } catch (Exception ignored) { }
            }
        }
        return new JSONArray(found.values());
    }

    /** When the broadcast goes unanswered (some routers block it): knock on port 47800 of every
     *  address on this Wi-Fi network (a /24) and see who's a MuZiqMD. Takes a couple of seconds. */
    JSONArray scanLan(final int port) throws Exception {
        final List<String> hosts = new ArrayList<>();
        Set<String> mine = new HashSet<>();
        Enumeration<NetworkInterface> ifs = NetworkInterface.getNetworkInterfaces();
        while (ifs != null && ifs.hasMoreElements()) {
            NetworkInterface ni = ifs.nextElement();
            if (!ni.isUp() || ni.isLoopback()) continue;
            for (InterfaceAddress ia : ni.getInterfaceAddresses()) {
                InetAddress a = ia.getAddress();
                if (!(a instanceof java.net.Inet4Address) || !a.isSiteLocalAddress()) continue;
                String ip = a.getHostAddress();
                mine.add(ip);
                String base = ip.substring(0, ip.lastIndexOf('.') + 1);
                for (int i = 1; i < 255; i++) if (!hosts.contains(base + i)) hosts.add(base + i);
            }
        }
        hosts.removeAll(mine);
        final Map<String, JSONObject> found = new java.util.concurrent.ConcurrentHashMap<>();
        java.util.concurrent.ExecutorService ex = java.util.concurrent.Executors.newFixedThreadPool(48);
        for (final String host : hosts) {
            ex.submit(new Runnable() {
                @Override public void run() {
                    java.net.HttpURLConnection c = null;
                    try {
                        c = (java.net.HttpURLConnection) new java.net.URL("http://" + host + ":" + port + "/sync/ping").openConnection(java.net.Proxy.NO_PROXY);
                        c.setConnectTimeout(450);
                        c.setReadTimeout(800);
                        if (c.getResponseCode() != 200) return;
                        JSONObject o = new JSONObject(new String(Util.readAll(c.getInputStream()), StandardCharsets.UTF_8));
                        if (!"muziqmd".equals(o.optString("app")) || app.deviceId.equals(o.optString("id"))) return;
                        o.put("host", host);
                        o.put("port", port);
                        found.put(o.optString("id"), o);
                    } catch (Exception ignored) {
                    } finally {
                        if (c != null) c.disconnect();
                    }
                }
            });
        }
        ex.shutdown();
        ex.awaitTermination(8, java.util.concurrent.TimeUnit.SECONDS);
        ex.shutdownNow();
        return new JSONArray(found.values());
    }

    /** Album art and podcast episodes from the web; written to a .part file, then moved into place. */
    JSONObject download(String url, String name) throws Exception {
        if (name == null || !DOWNLOAD.matcher(name).matches()) throw new HttpError(400, "bad download name");
        if (!(url.startsWith("http://") || url.startsWith("https://"))) throw new HttpError(400, "bad url");
        boolean art = name.startsWith("art/");
        JSONObject out = new JSONObject();
        if (!art) {
            // an episode is downloaded once: already here (in any download folder) or on its way
            for (File root : Downloads.roots(app)) {
                File have = new File(root, name);
                if (have.exists()) { out.put("ok", true); out.put("already", true); out.put("path", have.getAbsolutePath()); return out; }
            }
        }
        Downloads.Job job = new Downloads.Job();
        if (!art && Downloads.active.putIfAbsent(name, job) != null) {
            out.put("ok", false);
            out.put("error", "already downloading");
            return out;
        }
        File root = art ? app.cfg : Downloads.root(app);
        File dest = new File(root, name);
        dest.getParentFile().mkdirs();
        if (!art) Downloads.mark(new File(root, "podcasts"));
        File tmp = new File(dest.getPath() + ".part");
        java.net.HttpURLConnection c = null;
        try {
            c = Util.open(url, null, 60000);
            int code = c.getResponseCode();
            if (code >= 400) throw new Exception("HTTP " + code);
            String ct = c.getContentType() == null ? "" : c.getContentType();
            if (art && !ct.startsWith("image/")) throw new Exception("not an image");
            long limit = art ? (20L << 20) : (2L << 30), size = 0;
            job.total = c.getContentLengthLong();
            try (InputStream in = c.getInputStream(); java.io.FileOutputStream fo = new java.io.FileOutputStream(tmp)) {
                byte[] buf = new byte[1 << 16];
                int n;
                while ((n = in.read(buf)) > 0) {
                    if (job.cancel) throw new Exception("cancelled");
                    size += n;
                    job.size = size;
                    if (size > limit) throw new Exception("file too large");
                    fo.write(buf, 0, n);
                }
            }
            if (job.cancel) throw new Exception("cancelled");
            if (!tmp.renameTo(dest)) throw new Exception("couldn't save the file");
            out.put("ok", true);
            out.put("size", size);
            out.put("path", dest.getAbsolutePath());
        } catch (Exception e) {
            tmp.delete();
            out.put("ok", false);
            out.put("error", String.valueOf(e.getMessage()));
        } finally {
            if (c != null) c.disconnect();
            if (!art) Downloads.active.remove(name, job);
        }
        return out;
    }

    /** Streams a web file to the WebView (keeps Range requests working for seeking). */
    WebResourceResponse proxy(String url, Map<String, String> reqHeaders) throws Exception {
        if (url == null || !(url.startsWith("http://") || url.startsWith("https://"))) throw new HttpError(400, "bad url");
        Map<String, String> h = new HashMap<>();
        String range = null;
        if (reqHeaders != null) for (Map.Entry<String, String> e : reqHeaders.entrySet()) if ("range".equalsIgnoreCase(e.getKey())) range = e.getValue();
        if (range != null) h.put("Range", range);
        java.net.HttpURLConnection c = Util.open(url, h, 30000);
        int code = c.getResponseCode();
        if (code >= 400) { c.disconnect(); return error(code, "upstream error"); }
        Map<String, String> out = new HashMap<>();
        for (String k : new String[]{"Content-Length", "Content-Range", "Accept-Ranges"}) {
            String v = c.getHeaderField(k);
            if (v != null) out.put(k, v);
        }
        out.put("Cache-Control", "no-store");
        String ct = c.getContentType() == null ? "audio/mpeg" : c.getContentType().split(";")[0];
        return new WebResourceResponse(ct, null, code, code == 206 ? "Partial Content" : "OK", out, c.getInputStream());
    }

    // ---------------- responses ----------------
    WebResourceResponse asset(String path) throws Exception {
        if (path.contains("..")) throw new HttpError(403, "bad path");
        InputStream in = act.getAssets().open(path);
        Map<String, String> h = new HashMap<>();
        h.put("Cache-Control", "no-cache");
        String mime = Util.mimeFor(path);
        return new WebResourceResponse(mime, mime.startsWith("text/") || mime.endsWith("json") ? "utf-8" : null, 200, "OK", h, in);
    }

    static WebResourceResponse json(String body) {
        return respond(200, "application/json", body.getBytes(StandardCharsets.UTF_8));
    }

    static WebResourceResponse error(int code, String msg) {
        String body = "{\"error\":" + JSONObject.quote(msg == null ? "error" : msg) + "}";
        return respond(code, "application/json", body.getBytes(StandardCharsets.UTF_8));
    }

    static WebResourceResponse respond(int code, String mime, byte[] data) {
        Map<String, String> h = new HashMap<>();
        h.put("Cache-Control", mime.startsWith("image/") ? "private, max-age=86400" : "no-store");
        String reason = code == 200 ? "OK" : code == 204 ? "No Content" : code == 403 ? "Forbidden" : code == 404 ? "Not Found" : code == 400 ? "Bad Request" : "Error";
        return new WebResourceResponse(mime, mime.startsWith("application/json") || mime.startsWith("text/") ? "utf-8" : null, code, reason, h, new ByteArrayInputStream(data));
    }

    static int intParam(Uri u, String k) {
        try { return Integer.parseInt(u.getQueryParameter(k)); } catch (Exception e) { return 0; }
    }

    static long longParam(Uri u, String k) {
        try { return Long.parseLong(u.getQueryParameter(k)); } catch (Exception e) { return 0; }
    }
}
