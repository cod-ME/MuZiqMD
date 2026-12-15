package app.muziqmd;

import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;

/** Podcast downloads: one at a time per episode, with progress, cancel, a folder you choose,
 *  and all of them stopped when the app is closed. */
final class Downloads {
    private Downloads() { }

    static final class Job {
        volatile boolean cancel;
        volatile long size, total;
    }

    /** name ("podcasts/<feed>/<episode>.mp3") -> the download in progress */
    static final ConcurrentHashMap<String, Job> active = new ConcurrentHashMap<>();

    /** Marks a downloads folder so the music scan leaves its episodes out of your songs. */
    static final String MARKER = ".muziqmd-downloads";

    static void cancelAll() {
        for (Job j : active.values()) j.cancel = true;
    }

    static boolean cancel(String name) {
        Job j = active.get(name);
        if (j == null) return false;
        j.cancel = true;
        return true;
    }

    static JSONObject progress() throws Exception {
        JSONObject o = new JSONObject();
        for (java.util.Map.Entry<String, Job> e : active.entrySet()) {
            Job j = e.getValue();
            o.put(e.getKey(), j.total > 0 ? Math.min(1.0, (double) j.size / j.total) : 0.0);
        }
        return o;
    }

    /** Where episodes are downloaded: the folder chosen in Settings, else the app's own storage. */
    static File root(MuzApp app) {
        String p = app.ui().getString("downloadDir", "");
        if (p != null && p.length() > 0) {
            File f = new File(p);
            if ((f.isDirectory() || f.mkdirs()) && f.canWrite()) return f;
        }
        return app.dataDir();
    }

    /** The folders to look in for downloaded episodes: the one in use, then the default one. */
    static List<File> roots(MuzApp app) {
        List<File> out = new ArrayList<>();
        File r = root(app);
        out.add(r);
        try {
            if (!r.getCanonicalPath().equals(app.dataDir().getCanonicalPath())) out.add(app.dataDir());
        } catch (Exception e) {
            out.add(app.dataDir());
        }
        return out;
    }

    static void mark(File podcastsDir) {
        try {
            podcastsDir.mkdirs();
            File m = new File(podcastsDir, MARKER);
            if (!m.exists()) new FileOutputStream(m).close();
        } catch (Exception ignored) { }
    }

    /** Can we write there? (Makes the folder if it isn't there yet.) */
    static String checkWritable(File dir) {
        if (!dir.isDirectory() && !dir.mkdirs()) return "Couldn’t make that folder";
        File t = new File(dir, ".muziqmd-test");
        try {
            new FileOutputStream(t).close();
            t.delete();
            return null;
        } catch (Exception e) {
            return "Can’t save files there" + (e.getMessage() != null ? " (" + e.getMessage() + ")" : "");
        }
    }

    /** After you pick another folder: move what's already downloaded there. Returns files moved. */
    static int move(File fromRoot, File toRoot) {
        File src = new File(fromRoot, "podcasts"), dst = new File(toRoot, "podcasts");
        try { if (src.getCanonicalPath().equals(dst.getCanonicalPath())) return 0; } catch (Exception e) { return 0; }
        File[] feeds = src.listFiles();
        if (feeds == null) return 0;
        int n = 0;
        for (File fd : feeds) {
            File[] eps = fd.listFiles();
            if (eps == null) continue;
            for (File ep : eps) {
                if (ep.getName().endsWith(".part") || ep.getName().startsWith(".")) continue;
                File to = new File(new File(dst, fd.getName()), ep.getName());
                to.getParentFile().mkdirs();
                if (ep.renameTo(to) || (copy(ep, to) && ep.delete())) n++;
            }
            fd.delete();
        }
        return n;
    }

    static boolean copy(File a, File b) {
        try (InputStream in = new FileInputStream(a); OutputStream out = new FileOutputStream(b)) {
            byte[] buf = new byte[1 << 16];
            int k;
            while ((k = in.read(buf)) > 0) out.write(buf, 0, k);
            return true;
        } catch (Exception e) {
            b.delete();
            return false;
        }
    }
}
