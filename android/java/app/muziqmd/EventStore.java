package app.muziqmd;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/** Append-only per-device event logs (same format as the Linux app). */
public final class EventStore {
    static final Pattern DEV = Pattern.compile("^[0-9a-f]{8,32}$");
    static final int MAX_EVENT = 256 * 1024;

    final File dir;
    final String deviceId;
    final Map<String, Integer> counts = new HashMap<>();
    volatile int appended = 0;

    EventStore(File cfg, String deviceId) {
        this.dir = new File(cfg, "events");
        this.deviceId = deviceId;
        dir.mkdirs();
        File[] files = dir.listFiles();
        if (files != null) {
            for (File f : files) {
                String n = f.getName();
                if (n.endsWith(".jsonl") && DEV.matcher(n.substring(0, n.length() - 6)).matches()) {
                    counts.put(n.substring(0, n.length() - 6), lines(f).size());
                }
            }
        }
    }

    private File file(String dev) {
        if (!DEV.matcher(dev).matches()) throw new IllegalArgumentException("bad device id");
        return new File(dir, dev + ".jsonl");
    }

    private static List<String> lines(File f) {
        List<String> out = new ArrayList<>();
        if (!f.exists()) return out;
        try (BufferedReader r = new BufferedReader(new InputStreamReader(new FileInputStream(f), StandardCharsets.UTF_8))) {
            String l;
            while ((l = r.readLine()) != null) if (l.trim().length() > 0) out.add(l);
        } catch (Exception e) { /* treat as empty */ }
        return out;
    }

    private void write(String dev, List<String> evs) throws Exception {
        try (FileOutputStream o = new FileOutputStream(file(dev), true)) {
            for (String e : evs) o.write((e + "\n").getBytes(StandardCharsets.UTF_8));
            o.getFD().sync();
        }
    }

    public synchronized JSONObject have() throws Exception {
        JSONObject o = new JSONObject();
        for (Map.Entry<String, Integer> e : counts.entrySet()) o.put(e.getKey(), e.getValue());
        return o;
    }

    public synchronized JSONObject append(JSONObject ev) throws Exception {
        if (!ev.has("type")) throw new IllegalArgumentException("event needs a type");
        int seq = (counts.containsKey(deviceId) ? counts.get(deviceId) : 0) + 1;
        ev.put("dev", deviceId);
        ev.put("seq", seq);
        String line = ev.toString();
        if (line.length() > MAX_EVENT) throw new IllegalArgumentException("event too large");
        List<String> one = new ArrayList<>();
        one.add(line);
        write(deviceId, one);
        counts.put(deviceId, seq);
        appended++;
        JSONObject r = new JSONObject();
        r.put("dev", deviceId);
        r.put("seq", seq);
        return r;
    }

    public synchronized String get(String dev, int after) {
        StringBuilder sb = new StringBuilder("[");
        if (!counts.containsKey(dev)) return "[]";
        List<String> ls = lines(file(dev));
        boolean first = true;
        for (int i = after; i < ls.size(); i++) {
            if (!first) sb.append(',');
            sb.append(ls.get(i));
            first = false;
        }
        return sb.append(']').toString();
    }

    public synchronized String all() {
        StringBuilder sb = new StringBuilder("{\"self\":").append(JSONObject.quote(deviceId)).append(",\"events\":[");
        boolean first = true;
        for (String dev : counts.keySet()) {
            for (String l : lines(file(dev))) {
                if (!first) sb.append(',');
                sb.append(l);
                first = false;
            }
        }
        return sb.append("]}").toString();
    }

    /** Import other devices' events, keeping each log gap-free. */
    public synchronized int importEvents(JSONArray arr) throws Exception {
        Map<String, List<JSONObject>> byDev = new HashMap<>();
        for (int i = 0; i < arr.length(); i++) {
            JSONObject e = arr.optJSONObject(i);
            if (e == null) continue;
            String dev = e.optString("dev", "");
            if (!DEV.matcher(dev).matches() || dev.equals(deviceId) || !e.has("seq")) continue;
            List<JSONObject> l = byDev.get(dev);
            if (l == null) byDev.put(dev, l = new ArrayList<>());
            l.add(e);
        }
        int imported = 0;
        for (Map.Entry<String, List<JSONObject>> en : byDev.entrySet()) {
            List<JSONObject> evs = en.getValue();
            java.util.Collections.sort(evs, new java.util.Comparator<JSONObject>() {
                public int compare(JSONObject a, JSONObject b) { return Integer.compare(a.optInt("seq"), b.optInt("seq")); }
            });
            int n = counts.containsKey(en.getKey()) ? counts.get(en.getKey()) : 0;
            List<String> fresh = new ArrayList<>();
            for (JSONObject e : evs) {
                if (e.optInt("seq") == n + 1) {
                    String s = e.toString();
                    if (s.length() <= MAX_EVENT) { fresh.add(s); n++; }
                }
            }
            if (!fresh.isEmpty()) {
                write(en.getKey(), fresh);
                counts.put(en.getKey(), n);
                imported += fresh.size();
            }
        }
        if (imported > 0) appended++;
        return imported;
    }
}
