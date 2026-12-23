package app.muziqmd;

import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInstaller;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.provider.Settings;
import android.util.Log;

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

/** Updates from GitHub (github.com/cod-ME/MuZiqMD/releases): find the newest release, download its APK
 *  into your Downloads folder, and hand it to Android's installer — which asks you to confirm, and first
 *  asks you to let MuZiqMD install apps. If you'd rather not, the APK is in Downloads to install yourself. */
final class Updater {
    static final String TAG = "MuZiqMD";
    static final String PAGE = "https://github.com/cod-ME/MuZiqMD";
    static final String API = "https://api.github.com/repos/cod-ME/MuZiqMD/releases/latest";
    static final String ACTION = "app.muziqmd.INSTALL_STATUS";

    static volatile String state = "idle";      // idle, downloading, downloaded, installing, failed
    static volatile long done, total;
    static volatile String error, where, latest;
    static volatile Uri savedUri;
    static volatile File savedFile;

    static int[] parse(String v) {
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("\\d+").matcher(v == null ? "" : v);
        int[] out = new int[4];
        for (int i = 0; i < 4 && m.find(); i++) out[i] = Integer.parseInt(m.group());
        return out;
    }

    static boolean newer(String a, String b) {
        int[] x = parse(a), y = parse(b);
        for (int i = 0; i < 4; i++) if (x[i] != y[i]) return x[i] > y[i];
        return false;
    }

    /** The app store this copy was installed from, if it's one that keeps its apps up to date (F-Droid and
     *  the apps that use F-Droid's repositories), else null. Then that store updates MuZiqMD, not the app. */
    static String store(Context ctx) {
        String inst = null;
        try {
            android.content.pm.PackageManager pm = ctx.getPackageManager();
            if (Build.VERSION.SDK_INT >= 30) inst = pm.getInstallSourceInfo(ctx.getPackageName()).getInstallingPackageName();
            else inst = pm.getInstallerPackageName(ctx.getPackageName());
        } catch (Exception ignored) { }
        if (inst == null) return null;
        switch (inst) {
            case "org.fdroid.fdroid": case "org.fdroid.basic": case "org.fdroid.fdroid.privileged": return "F-Droid";
            case "com.looker.droidify": return "Droid-ify";
            case "com.machiav3lli.fdroid": return "Neo Store";
            case "dev.imranr.obtainium": case "dev.imranr.obtainium.fdroid": return "Obtainium";
            default: return null;
        }
    }

    static JSONObject check() throws Exception {
        String from = store(MuzApp.app);
        if (from != null) {
            JSONObject o = new JSONObject();
            o.put("current", BuildInfo.VERSION);
            o.put("managedBy", from);
            return o;
        }
        HttpURLConnection c = (HttpURLConnection) new URL(API).openConnection();
        c.setConnectTimeout(10000);
        c.setReadTimeout(15000);
        c.setRequestProperty("Accept", "application/vnd.github+json");
        c.setRequestProperty("User-Agent", "MuZiqMD/" + BuildInfo.VERSION + " (Android)");
        int code;
        String body;
        try {
            code = c.getResponseCode();
            InputStream in = code >= 400 ? c.getErrorStream() : c.getInputStream();
            body = in == null ? "" : new String(Util.readAll(in), StandardCharsets.UTF_8);
        } catch (Exception e) {
            throw new Exception("Couldn’t reach GitHub (" + e.getMessage() + ")");
        } finally {
            c.disconnect();
        }
        if (code == 404) throw new Exception("No releases have been published on GitHub yet");
        if (code == 403) throw new Exception("GitHub is limiting requests from this network right now; try again in a while");
        if (code != 200) throw new Exception("GitHub answered HTTP " + code);
        JSONObject rel = new JSONObject(body);
        int[] v = parse(rel.optString("tag_name", rel.optString("name")));
        String ver = v[0] + "." + v[1] + "." + v[2];
        JSONObject o = new JSONObject();
        o.put("latest", ver);
        o.put("current", BuildInfo.VERSION);
        o.put("newer", newer(ver, BuildInfo.VERSION));
        o.put("notes", rel.optString("body", ""));
        o.put("page", rel.optString("html_url", PAGE + "/releases"));
        JSONArray assets = rel.optJSONArray("assets");
        for (int i = 0; assets != null && i < assets.length(); i++) {
            JSONObject a = assets.getJSONObject(i);
            if (a.optString("name").toLowerCase(java.util.Locale.ROOT).endsWith(".apk")) {
                JSONObject x = new JSONObject();
                x.put("name", a.getString("name"));
                x.put("url", a.getString("browser_download_url"));
                x.put("size", a.optLong("size", 0));
                o.put("asset", x);
                break;
            }
        }
        latest = ver;
        return o;
    }

    static JSONObject progress() {
        JSONObject o = new JSONObject();
        try {
            o.put("state", state); o.put("done", done); o.put("total", total);
            o.put("where", where == null ? JSONObject.NULL : where);
            o.put("error", error == null ? JSONObject.NULL : error);
        } catch (Exception ignored) { }
        return o;
    }

    /** Download in the background into Downloads; progress() follows it. */
    static void download(final Context ctx, final JSONObject asset) {
        if ("downloading".equals(state)) return;
        state = "downloading"; done = 0; total = asset.optLong("size", 0); error = null; where = null;
        Thread t = new Thread(new Runnable() { @Override public void run() {
            try {
                fetch(ctx, asset);
                state = "downloaded";
            } catch (Exception e) {
                Log.w(TAG, "update download failed", e);
                error = "The download didn’t finish (" + e.getMessage() + ")";
                state = "failed";
            }
        } }, "muziqmd-update");
        t.setDaemon(true);
        t.start();
    }

    static void fetch(Context ctx, JSONObject asset) throws Exception { fetch(ctx, asset, false); }

    /** priv: into MuZiqMD's own storage (an automatic update: nothing left in your Downloads). */
    static void fetch(Context ctx, JSONObject asset, boolean priv) throws Exception {
        String name = asset.getString("name").replaceAll("[^A-Za-z0-9._-]+", "_");
        HttpURLConnection c = (HttpURLConnection) new URL(asset.getString("url")).openConnection();
        c.setConnectTimeout(15000);
        c.setReadTimeout(30000);
        c.setInstanceFollowRedirects(true);
        c.setRequestProperty("User-Agent", "MuZiqMD/" + BuildInfo.VERSION + " (Android)");
        int code = c.getResponseCode();
        if (code != 200) throw new Exception("HTTP " + code);
        long len = c.getContentLength();
        if (len > 0) total = len;
        InputStream in = c.getInputStream();
        OutputStream out;
        Uri uri = null;
        File file = null;
        ContentResolver cr = ctx.getContentResolver();
        if (priv) {
            File dir = new File(ctx.getFilesDir(), "update");
            Util.deleteTree(dir);
            dir.mkdirs();
            file = new File(dir, name);
            out = new FileOutputStream(file);
            where = file.getAbsolutePath();
        } else if (Build.VERSION.SDK_INT >= 29) {
            ContentValues v = new ContentValues();
            v.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
            v.put(MediaStore.MediaColumns.MIME_TYPE, "application/vnd.android.package-archive");
            v.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
            v.put(MediaStore.MediaColumns.IS_PENDING, 1);
            uri = cr.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
            if (uri == null) throw new Exception("couldn’t create the file in Downloads");
            out = cr.openOutputStream(uri);
            where = Environment.DIRECTORY_DOWNLOADS + "/" + name;
        } else {
            File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
            if (!dir.isDirectory() && !dir.mkdirs()) dir = ctx.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
            file = new File(dir, name);
            try { out = new FileOutputStream(file); }
            catch (Exception e) {   // no permission for the shared folder: the app's own Downloads folder
                dir = ctx.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
                file = new File(dir, name);
                out = new FileOutputStream(file);
            }
            where = file.getAbsolutePath();
        }
        try {
            byte[] buf = new byte[65536];
            int n;
            while ((n = in.read(buf)) > 0) { out.write(buf, 0, n); done += n; }
        } finally {
            out.close();
            in.close();
            c.disconnect();
        }
        if (total > 0 && done != total) throw new Exception("incomplete");
        if (uri != null) {
            ContentValues v = new ContentValues();
            v.put(MediaStore.MediaColumns.IS_PENDING, 0);
            cr.update(uri, v, null, null);
        }
        savedUri = uri;
        savedFile = file;
    }

    /** Hand the APK to Android's installer. -> {ok} or {needsPermission} (the setting was opened). */
    static JSONObject install(final Context ctx) throws Exception {
        JSONObject o = new JSONObject();
        o.put("where", where);
        if (savedUri == null && savedFile == null) throw new Exception("Download it first");
        if (Build.VERSION.SDK_INT >= 26 && !ctx.getPackageManager().canRequestPackageInstalls()) {
            Intent i = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + ctx.getPackageName()));
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            try { ctx.startActivity(i); } catch (Exception ignored) { }
            o.put("needsPermission", true);
            return o;
        }
        state = "installing";
        commit(ctx, false);
        o.put("ok", true);
        return o;
    }

    /** Hand the downloaded APK to Android's package installer. quiet (an automatic update): without asking
     *  when Android allows it (MuZiqMD installed the version it replaces), and if Android does ask, the
     *  question waits in a notification instead of jumping in front of whatever you're doing. */
    static void commit(Context ctx, boolean quiet) throws Exception {
        PackageInstaller pi = ctx.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams sp = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        sp.setAppPackageName(ctx.getPackageName());
        if (Build.VERSION.SDK_INT >= 31) sp.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
        int id = pi.createSession(sp);
        PackageInstaller.Session s = pi.openSession(id);
        try {
            InputStream in = savedUri != null ? ctx.getContentResolver().openInputStream(savedUri) : new FileInputStream(savedFile);
            OutputStream out = s.openWrite("muziqmd.apk", 0, -1);
            try {
                byte[] buf = new byte[65536];
                int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                s.fsync(out);
            } finally {
                out.close();
                in.close();
            }
            quietInstall = quiet;
            listen(ctx);
            Intent status = new Intent(ACTION).setPackage(ctx.getPackageName());
            int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
            PendingIntent p = PendingIntent.getBroadcast(ctx, 7, status, flags);
            s.commit(p.getIntentSender());
        } catch (Exception e) {
            s.abandon();
            state = "failed";
            throw e;
        } finally {
            s.close();
        }
    }

    // ---------------- automatic updates (Settings → About; off unless you turn it on) ----------------
    static volatile boolean quietInstall, autoWaiting;
    static final String UPDATES = "updates";
    static final int NOTE = 7302;

    /** A newer MuZiqMD (from check()): download it in the background, then put it in when nothing is
     *  playing and MuZiqMD is out of sight. Not when an app store (F-Droid…) brings the updates. */
    static synchronized JSONObject auto(final Context ctx, JSONObject info) throws Exception {
        JSONObject o = new JSONObject();
        if (store(ctx) != null) return o.put("managedBy", store(ctx));
        final JSONObject asset = info.optJSONObject("asset");
        if (asset == null || !newer(info.optString("latest"), BuildInfo.VERSION)) return o.put("nothing", true);
        if (autoWaiting || "downloading".equals(state) || "installing".equals(state)) return o.put("busy", true);
        latest = info.optString("latest");
        state = "downloading"; done = 0; total = asset.optLong("size", 0); error = null; where = null;
        Thread t = new Thread(new Runnable() { @Override public void run() {
            try {
                fetch(ctx, asset, true);
                state = "downloaded";
                autoWaiting = true;
                whenIdle(ctx.getApplicationContext(), 20000);
            } catch (Exception e) {
                Log.w(TAG, "automatic update download failed", e);
                error = e.getMessage();
                state = "failed";
            }
        } }, "muziqmd-auto-update");
        t.setDaemon(true);
        t.start();
        return o.put("started", true);
    }

    /** Wait until you're not listening and MuZiqMD isn't on screen, then install. */
    static void whenIdle(final Context ctx, long delay) {
        final android.os.Handler h = new android.os.Handler(android.os.Looper.getMainLooper());
        h.postDelayed(new Runnable() { @Override public void run() {
            if (!autoWaiting) return;
            PlayerCore p = MuzApp.app.player;
            if ((p != null && p.keepForeground()) || MainActivity.shown != null) { h.postDelayed(this, 60000); return; }
            autoWaiting = false;
            try {
                if (Build.VERSION.SDK_INT >= 26 && !ctx.getPackageManager().canRequestPackageInstalls()) {
                    Intent i = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + ctx.getPackageName()));
                    note(ctx, "MuZiqMD " + latest + " is ready", "Allow MuZiqMD to install its updates, then open MuZiqMD again", i, false);
                    state = "downloaded";
                    return;
                }
                state = "installing";
                commit(ctx, true);
            } catch (Exception e) {
                Log.w(TAG, "automatic update didn't install", e);
                error = e.getMessage();
                state = "failed";
            }
        } }, delay);
    }

    static void note(Context c, String title, String text, Intent tap, boolean broadcast) {
        try {
            android.app.NotificationManager nm = c.getSystemService(android.app.NotificationManager.class);
            if (Build.VERSION.SDK_INT >= 26) {
                android.app.NotificationChannel ch = new android.app.NotificationChannel(UPDATES, "Updates", android.app.NotificationManager.IMPORTANCE_DEFAULT);
                ch.setDescription("A new version of MuZiqMD is ready to install");
                nm.createNotificationChannel(ch);
            }
            android.app.Notification.Builder b = Build.VERSION.SDK_INT >= 26 ? new android.app.Notification.Builder(c, UPDATES) : new android.app.Notification.Builder(c);
            tap.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            int fl = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
            b.setSmallIcon(PlayerService.smallIcon()).setContentTitle(title).setContentText(text).setAutoCancel(true)
                    .setContentIntent(PendingIntent.getActivity(c, 8, tap, fl));
            nm.notify(NOTE, b.build());
        } catch (Exception e) {
            Log.w(TAG, "no update notification", e);
        }
    }

    static boolean listening;

    static synchronized void listen(Context ctx) {
        if (listening) return;
        listening = true;
        BroadcastReceiver r = new BroadcastReceiver() {
            @Override public void onReceive(Context c, Intent i) {
                int st = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
                if (st == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                    Intent confirm = i.getParcelableExtra(Intent.EXTRA_INTENT);
                    if (confirm != null && quietInstall) {
                        // the first automatic update (or Android wants to be asked): a notification to tap
                        note(c, "MuZiqMD " + (latest == null ? "update" : latest) + " is ready to install", "Tap to install it", confirm, false);
                    } else if (confirm != null) {
                        confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                        try { c.startActivity(confirm); } catch (Exception e) { Log.w(TAG, "installer didn't open", e); }
                    }
                } else if (st != PackageInstaller.STATUS_SUCCESS) {
                    String m = i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
                    error = "Android didn’t install it" + (m == null ? "" : " (" + m + ")") + ". The APK is in " + where + ".";
                    state = "failed";
                }
            }
        };
        IntentFilter f = new IntentFilter(ACTION);
        if (Build.VERSION.SDK_INT >= 33) ctx.getApplicationContext().registerReceiver(r, f, Context.RECEIVER_NOT_EXPORTED);
        else ctx.getApplicationContext().registerReceiver(r, f);
    }
}
