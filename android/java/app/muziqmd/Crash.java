package app.muziqmd;

import android.app.ActivityManager;
import android.app.ApplicationExitInfo;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Arrays;
import java.util.Comparator;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** Crash reports and the app log.
 *  - Java crashes (any thread) are written to muziqmd/crash/crash-*.txt before the app closes.
 *  - Crashes Java can't see (in native code, the system killing the app for not responding) are
 *    picked up at the next start from Android's own record of why the app last exited (Android 11+).
 *  - The page's renderer crashing is caught by MainActivity, which writes a report and reloads it.
 *  - Errors in the page, and notes from the app, go to muziqmd/logs/app.log.
 *  The UI shows new reports once, and lists them all under Settings → About → Crash reports. */
final class Crash {
    static final int KEEP = 20;
    static final long LOG_MAX = 512 * 1024;

    private Crash() { }

    static File dir() { File d = new File(MuzApp.app.cfg, "crash"); d.mkdirs(); return d; }

    static File logFile() { File d = new File(MuzApp.app.cfg, "logs"); d.mkdirs(); return new File(d, "app.log"); }

    static void install() {
        final Thread.UncaughtExceptionHandler prev = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler(new Thread.UncaughtExceptionHandler() {
            @Override public void uncaughtException(Thread t, Throwable e) {
                try {
                    StringWriter sw = new StringWriter();
                    e.printStackTrace(new PrintWriter(sw));
                    report("MuZiqMD crashed (in thread \"" + t.getName() + "\")", sw.toString());
                } catch (Throwable ignored) { }
                if (prev != null) prev.uncaughtException(t, e);
                else { android.os.Process.killProcess(android.os.Process.myPid()); System.exit(10); }
            }
        });
    }

    /** A line in the app log. */
    static synchronized void log(String line) {
        try {
            File f = logFile();
            if (f.length() > LOG_MAX) {
                File old = new File(f.getParentFile(), "app.log.1");
                old.delete();
                f.renameTo(old);
            }
            FileOutputStream o = new FileOutputStream(f, true);
            try {
                o.write((stamp(System.currentTimeMillis()) + " " + line + "\n").getBytes(StandardCharsets.UTF_8));
            } finally { o.close(); }
        } catch (Exception ignored) { }
    }

    static String stamp(long t) {
        return new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).format(new Date(t));
    }

    static String system() {
        return "MuZiqMD " + BuildInfo.VERSION + "\nAndroid " + Build.VERSION.RELEASE + " (API " + Build.VERSION.SDK_INT + ")\n"
                + Build.MANUFACTURER + " " + Build.MODEL + "\n";
    }

    static String tail(File f, int max) {
        try {
            String s = Util.readText(f);
            return s.length() > max ? s.substring(s.length() - max) : s;
        } catch (Exception e) { return ""; }
    }

    /** Write a crash report now. */
    static synchronized File report(String title, String body) {
        long now = System.currentTimeMillis();
        File out = new File(dir(), "crash-" + new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(new Date(now)) + ".txt");
        try {
            String text = title + "\n" + "====================\n" + stamp(now) + "\n\n" + body + "\n\nSystem:\n" + system()
                    + "\nThe end of the log:\n" + tail(logFile(), 6000);
            Util.writeAtomic(out, text.getBytes(StandardCharsets.UTF_8));
            log("crash report: " + out.getName() + " — " + title);
            prune();
        } catch (Exception ignored) { }
        return out;
    }

    static void prune() {
        File[] fs = dir().listFiles();
        if (fs == null || fs.length <= KEEP) return;
        Arrays.sort(fs, new Comparator<File>() {
            @Override public int compare(File a, File b) { return Long.compare(b.lastModified(), a.lastModified()); }
        });
        for (int i = KEEP; i < fs.length; i++) fs[i].delete();
    }

    /** Android 11+: why did the app last stop? A crash in native code, or not responding, becomes a
     *  report (each one once). */
    static void checkExitReasons(Context c) {
        if (Build.VERSION.SDK_INT < 30) return;
        try {
            SharedPreferences p = c.getSharedPreferences("crash", Context.MODE_PRIVATE);
            long seen = p.getLong("exitSeen", 0), newest = seen;
            ActivityManager am = (ActivityManager) c.getSystemService(Context.ACTIVITY_SERVICE);
            List<ApplicationExitInfo> list = am.getHistoricalProcessExitReasons(c.getPackageName(), 0, 5);
            for (ApplicationExitInfo x : list) {
                if (x.getTimestamp() <= seen) continue;
                newest = Math.max(newest, x.getTimestamp());
                int r = x.getReason();
                String what = r == ApplicationExitInfo.REASON_CRASH_NATIVE ? "MuZiqMD crashed (in native code)"
                        : r == ApplicationExitInfo.REASON_ANR ? "MuZiqMD stopped responding and Android closed it"
                        : r == ApplicationExitInfo.REASON_CRASH ? null    // already reported by the handler above
                        : null;
                if (what == null) continue;
                String trace = "";
                try {
                    InputStream in = x.getTraceInputStream();
                    if (in != null) {
                        ByteArrayOutputStream bo = new ByteArrayOutputStream();
                        byte[] buf = new byte[16384];
                        int n, total = 0;
                        while ((n = in.read(buf)) > 0 && total < 200000) { bo.write(buf, 0, n); total += n; }
                        in.close();
                        trace = r == ApplicationExitInfo.REASON_CRASH_NATIVE ? "(a native crash record: " + total + " bytes, kept in the system)"
                                : new String(bo.toByteArray(), StandardCharsets.UTF_8);
                    }
                } catch (Exception ignored) { }
                report(what, "At " + stamp(x.getTimestamp()) + ". " + (x.getDescription() == null ? "" : x.getDescription()) + "\n" + trace);
            }
            p.edit().putLong("exitSeen", newest).apply();
        } catch (Exception ignored) { }
    }

    /** All reports, newest first (name, time, whether the UI has shown it yet). */
    static JSONArray list() throws Exception {
        File[] fs = dir().listFiles();
        JSONArray out = new JSONArray();
        if (fs == null) return out;
        Arrays.sort(fs, new Comparator<File>() {
            @Override public int compare(File a, File b) { return Long.compare(b.lastModified(), a.lastModified()); }
        });
        long seen = MuzApp.app.getSharedPreferences("crash", Context.MODE_PRIVATE).getLong("uiSeen", 0);
        for (File f : fs) {
            if (!f.getName().endsWith(".txt")) continue;
            JSONObject o = new JSONObject();
            o.put("name", f.getName());
            o.put("ts", f.lastModified());
            o.put("new", f.lastModified() > seen);
            String first = "";
            try { first = Util.readText(f).split("\n", 2)[0]; } catch (Exception ignored) { }
            o.put("title", first);
            out.put(o);
        }
        return out;
    }

    static String read(String name) throws Exception {
        if (name == null || name.contains("/") || name.contains("..")) throw new IllegalArgumentException("bad name");
        return Util.readText(new File(dir(), name));
    }

    static void markSeen() {
        MuzApp.app.getSharedPreferences("crash", Context.MODE_PRIVATE).edit().putLong("uiSeen", System.currentTimeMillis()).apply();
    }
}
