package app.muziqmd;

import android.app.Application;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.os.Build;

import org.json.JSONObject;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;

/** Process-wide singletons: config folder, device identity, event store, player. */
public class MuzApp extends Application {
    static MuzApp app;
    File cfg;
    String deviceId, deviceName;
    EventStore events;
    PlayerCore player;

    @Override
    public void onCreate() {
        super.onCreate();
        app = this;
        cfg = new File(getFilesDir(), "muziqmd");
        new File(cfg, "lyrics").mkdirs();
        Crash.install();                       // crash reports, from here on
        Crash.log("==== MuZiqMD " + BuildInfo.VERSION + " started ====");
        new Thread(new Runnable() {
            @Override public void run() { Crash.checkExitReasons(MuzApp.this); }
        }, "muziqmd-exits").start();
        File dev = new File(cfg, "device.json");
        try {
            JSONObject d = new JSONObject(Util.readText(dev));
            deviceId = d.getString("id");
            deviceName = d.optString("name", Build.MODEL);
            if (!EventStore.DEV.matcher(deviceId).matches()) throw new Exception("bad id");
        } catch (Exception e) {
            byte[] b = new byte[8];
            new SecureRandom().nextBytes(b);
            StringBuilder sb = new StringBuilder();
            for (byte x : b) sb.append(String.format("%02x", x & 0xff));
            deviceId = sb.toString();
            deviceName = (Build.MANUFACTURER == null ? "" : capitalize(Build.MANUFACTURER) + " ") + Build.MODEL;
            saveDevice();
        }
        events = new EventStore(cfg, deviceId);
        try {
            if (!events.counts.containsKey(deviceId)) {
                JSONObject ev = new JSONObject();
                ev.put("type", "device");
                ev.put("name", deviceName);
                ev.put("ts", System.currentTimeMillis());
                events.append(ev);
            }
        } catch (Exception ignored) { }
        player = new PlayerCore(this);
        new Link(this).start();          // your other devices: sync, connected, playing between them
    }

    void saveDevice() {
        try {
            JSONObject d = new JSONObject();
            d.put("id", deviceId);
            d.put("name", deviceName);
            Util.writeAtomic(new File(cfg, "device.json"), d.toString().getBytes(StandardCharsets.UTF_8));
        } catch (Exception ignored) { }
    }

    /** Downloaded podcast episodes live in app-specific external storage (no permission needed, removed with the app). */
    File dataDir() {
        File d = getExternalFilesDir(null);
        if (d == null) d = new File(getFilesDir(), "data");
        d.mkdirs();
        return d;
    }

    // Theme chosen in the UI; remembered for the window colours at start-up, the widget and the notification.
    SharedPreferences ui() { return getSharedPreferences("ui", Context.MODE_PRIVATE); }

    void saveTheme(JSONObject o) {
        ui().edit()
                .putString("theme", o.optString("theme", "dark"))
                .putInt("bg", parse(o.optString("bg"), 0xFF17131F))
                .putInt("bar", parse(o.optString("bar"), 0xFF1C1726))
                .putInt("accent", parse(o.optString("accent"), 0xFFFF4FA3))
                .putBoolean("light", o.optBoolean("light", false))
                .apply();
    }

    String theme() { return ui().getString("theme", "dark"); }
    int accent() { return ui().getInt("accent", 0xFFFF4FA3); }
    int bg() { return ui().getInt("bg", 0xFF17131F); }
    int bar() { return ui().getInt("bar", 0xFF1C1726); }
    boolean light() { return ui().getBoolean("light", false); }

    static int parse(String c, int dflt) {
        try { return Color.parseColor(c.trim()); } catch (Exception e) { return dflt; }
    }

    static String capitalize(String s) {
        return s.isEmpty() ? s : Character.toUpperCase(s.charAt(0)) + s.substring(1);
    }
}
