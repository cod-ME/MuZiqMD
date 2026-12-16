package app.muziqmd;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.MediaPlayer;
import android.media.PlaybackParams;
import android.media.audiofx.Equalizer;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.List;

/**
 * Native playback that keeps going with the screen off:
 *  - gapless: the next song is prepared early and chained with setNextMediaPlayer(),
 *  - optional crossfade with equal-power volume ramps on two players,
 *  - equaliser (platform Equalizer on a shared audio session),
 *  - sleep timer with fade, podcast speed, resume positions, play logging,
 *  - audio focus, headphones unplugged, lock screen / notification / widget controls.
 * All state changes run on the main thread; the JS bridge reads volatile snapshots.
 */
public final class PlayerCore implements AudioManager.OnAudioFocusChangeListener {
    static final String TAG = "MuZiqMD";
    static final int[] EQ_FREQS = {31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000};

    static final class Item {
        String path, key, title, artist, album, cv, art, artCache, picMime, albumKey;
        double dur, resume;
        boolean done;          // a podcast episode / book part you've already finished
        boolean fav;           // your like and rating (sent with the song when it plays on another device)
        double rating;
        long picOff;
        int picLen, disc, track;
        boolean pod;
        JSONObject meta;

        boolean remote() { return path.startsWith("http://") || path.startsWith("https://"); }

        static Item from(JSONObject o) {
            Item i = new Item();
            i.path = o.optString("p");
            i.key = o.optString("k");
            i.title = o.optString("title", "");
            i.artist = o.optString("artist", "");
            i.album = o.optString("album", "");
            i.albumKey = o.optString("ak", "");
            i.dur = o.optDouble("dur", 0);
            i.resume = o.optDouble("resume", 0);
            i.done = o.optBoolean("done", false);
            i.disc = o.optInt("disc", 0);
            i.track = o.optInt("track", 0);
            i.pod = o.optBoolean("pod", false);
            i.cv = o.isNull("cv") ? null : o.optString("cv", null);
            i.art = o.isNull("art") ? null : o.optString("art", null);
            i.artCache = o.isNull("artCache") ? null : o.optString("artCache", null);
            JSONArray pic = o.optJSONArray("pic");
            if (pic != null && pic.length() >= 2) {
                i.picOff = pic.optLong(0);
                i.picLen = pic.optInt(1);
                i.picMime = pic.optString(2, "image/jpeg");
            }
            i.meta = o.optJSONObject("m");
            i.fav = o.optBoolean("fv", false);
            i.rating = o.optDouble("rt", 0);
            return i;
        }
    }

    /** One MediaPlayer with the song it plays. */
    final class Voice implements MediaPlayer.OnPreparedListener, MediaPlayer.OnCompletionListener, MediaPlayer.OnErrorListener {
        final MediaPlayer mp = new MediaPlayer();
        final Item item;
        boolean prepared, wantStart, started, failed;
        int startAtMs;
        float gain = 1f;
        long listenedMs;
        int lastPos;

        Voice(Item it) {
            item = it;
            mp.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(it.pod ? AudioAttributes.CONTENT_TYPE_SPEECH : AudioAttributes.CONTENT_TYPE_MUSIC).build());
            mp.setWakeMode(ctx, PowerManager.PARTIAL_WAKE_LOCK);
            try { mp.setAudioSessionId(sessionId); } catch (Exception ignored) { }
            mp.setOnPreparedListener(this);
            mp.setOnCompletionListener(this);
            mp.setOnErrorListener(this);
            try {
                mp.setDataSource(it.path);
                mp.prepareAsync();
            } catch (Exception e) {
                Log.e(TAG, "can't open " + it.path, e);
                failed = true;
            }
        }

        @Override public void onPrepared(MediaPlayer m) {
            prepared = true;
            if (startAtMs > 0) m.seekTo(startAtMs);
            applyGain();
            if (this == cur) {
                snapDur = m.getDuration() / 1000.0;
                applySpeed();
                if (wantStart) startCurrent();
                updateSession();
                refreshUi();
            } else if (this == nxt) {
                linkNext();
            }
        }

        @Override public void onCompletion(MediaPlayer m) { onVoiceDone(this); }

        @Override public boolean onError(MediaPlayer m, int what, int extra) {
            Log.e(TAG, "playback error " + what + "/" + extra + " on " + item.path);
            failed = true;
            if (this == cur) {
                final Voice v = this;
                main.postDelayed(new Runnable() { @Override public void run() { if (cur == v) skipBroken(); } }, 800);
            } else if (this == nxt) {
                nxt = null;
                release(this);
            }
            return true;
        }

        void applyGain() {
            float v = volume * duck * autoDuck * fade * gain;
            try { mp.setVolume(v, v); } catch (Exception ignored) { }
        }

        int pos() { try { return prepared ? mp.getCurrentPosition() : startAtMs; } catch (Exception e) { return 0; } }
    }

    final Context ctx;
    final Handler main = new Handler(Looper.getMainLooper());
    final AudioManager am;
    final MediaSession session;
    final SecureRandom rng = new SecureRandom();
    final int sessionId;
    Equalizer eq;

    final List<Item> list = new ArrayList<>();
    List<Item> queue = new ArrayList<>();
    List<Item> pendingLap;
    int index = -1;
    boolean shuffle = false;
    String repeat = "off";

    Voice cur, nxt;
    int nxtIndex = -1;
    boolean crossfading, wantPlay, resumeOnFocus, noisyRegistered, hasFocus;
    int crossfadeMs = 0;
    boolean smartCrossfade = true;
    float volume = 1f, duck = 1f, fade = 1f, speed = 1f;
    // auto-volume: lower the music while other apps play sound or use the microphone
    float autoDuck = 1f, autoDuckTarget = 1f, autoDuckLevel = 0.35f;
    boolean autoDuckOn, autoDuckMic = true, othersPlaying, micBusy;
    Object playbackCb, recordingCb;
    // visualiser
    android.media.audiofx.Visualizer viz;
    volatile float[] vizLevels = new float[0];
    float[] vizPrev;
    String sleepMode = null;
    long sleepAt = 0;

    volatile boolean snapPlaying;
    volatile double snapPos, snapDur;
    volatile int version = 0;

    // ---- playing on another device or a TV (the queue stays here) ----
    volatile Outputs.Output out;
    Item remoteItem;
    double remoteListened, remoteLastPos = -1;
    long nextPoll;
    volatile boolean polling;
    int misses;
    volatile boolean remoteAway;        // the device we play on went its own way: stopped here, place kept; Play takes it back
    volatile String remoteUrl;          // the address it plays the song from
    volatile boolean remoteLoading;     // it's still getting the song: the position waits for it
    long remoteLoadedAt;                // when we last sent it a song (it may not have taken it in yet)
    boolean remoteToldBlocked;
    PowerManager.WakeLock castLock;
    final java.util.concurrent.ExecutorService outWorker = java.util.concurrent.Executors.newSingleThreadExecutor();
    // ---- playing for another device (this phone as its speaker) ----
    volatile JSONObject guest;          // {id, name, title, artist, album, art, dur}
    volatile boolean guestEnded;
    List<Item> savedQueue;
    int savedIndex = -1;
    double savedPos;
    volatile long guestSeen;            // when the device we play for last checked on us
    volatile JSONObject guestMarks;     // {key, fav, rating}: its song's like and rating (likes and ratings given here go there)
    volatile String guestWave;          // the waveform it sent for its song (base64), and for which address
    volatile String guestWaveUrl;
    volatile int guestWaves;            // counts them, so the page knows to show a new one
    static final long GUEST_QUIET_MS = 30_000;
    // ---- Android 12+: starting to play from the background ----
    volatile boolean playBlocked;       // Android didn't let us start (the app wasn't on screen): tap play to start
    boolean holdForeground;             // between two songs of a handover: don't leave the foreground

    /** The playback service stays in the foreground (see PlayerService.update). */
    boolean keepForeground() {
        // also while a call (or another app) has the sound for a moment and the music waits to go on:
        // leaving the foreground then means Android won't let it start again afterwards
        return snapPlaying || wantPlay || guest != null || holdForeground || resumeOnFocus;
    }

    AudioFocusRequest focusRequest;

    final BroadcastReceiver noisy = new BroadcastReceiver() {
        @Override public void onReceive(Context c, Intent i) {
            if (AudioManager.ACTION_AUDIO_BECOMING_NOISY.equals(i.getAction())) pause();
        }
    };

    final Runnable ticker = new Runnable() {
        @Override public void run() {
            tick();
            if (snapPlaying || crossfading) main.postDelayed(this, tickDelay());
        }
    };

    android.os.PowerManager pm;

    /** 4 times a second while someone could be looking, or near a crossfade / fade; once a second with
     *  the screen off (each wake-up keeps the phone from resting). */
    long tickDelay() {
        if (crossfading || fadeOutVoice != null || autoDuck != autoDuckTarget) return 250;
        if ("time".equals(sleepMode) && sleepAt > 0 && sleepAt - System.currentTimeMillis() < 25000) return 250;
        double left = snapDur - snapPos;
        if (snapDur > 0 && left * 1000 < crossfadeMs + 2500) return 250;
        if (snapDur > 0 && left < 32 && nxt == null) return 250;      // time to get the next song ready
        try {
            if (pm == null) pm = (android.os.PowerManager) ctx.getSystemService(Context.POWER_SERVICE);
            if (pm != null && !pm.isInteractive()) return 1000;
        } catch (Exception ignored) { }
        return 250;
    }

    PlayerCore(Context c) {
        ctx = c;
        am = (AudioManager) c.getSystemService(Context.AUDIO_SERVICE);
        sessionId = am.generateAudioSessionId();
        session = new MediaSession(c, "MuZiqMD");
        if (Build.VERSION.SDK_INT < 26) session.setFlags(3);
        session.setCallback(new MediaSession.Callback() {
            @Override public void onPlay() { play(); }
            @Override public void onPause() { pause(); }
            @Override public void onSkipToNext() { next(); }
            @Override public void onSkipToPrevious() { prev(); }
            @Override public void onSeekTo(long pos) { seek(pos / 1000.0); }
            @Override public void onStop() { pause(); }
        });
        try { eq = new Equalizer(0, sessionId); eq.setEnabled(false); } catch (Throwable t) { eq = null; Log.w(TAG, "no equaliser", t); }
        restore();
    }

    // ---------------- remembered queue (so the widget and headset buttons work after the app was closed) ----------------
    final java.util.concurrent.ExecutorService saver = java.util.concurrent.Executors.newSingleThreadExecutor();

    java.io.File queueFile() { return new java.io.File(MuzApp.app.cfg, "nowplaying.json"); }

    void saveQueue(final String json) {
        saver.execute(new Runnable() {
            @Override public void run() {
                try { Util.writeAtomic(queueFile(), json.getBytes(java.nio.charset.StandardCharsets.UTF_8)); } catch (Exception ignored) { }
            }
        });
    }

    void savePos() {
        MuzApp.app.ui().edit().putInt("np_index", index).putFloat("np_pos", (float) snapPos).apply();
    }

    void restore() {
        try {
            java.io.File f = queueFile();
            if (!f.isFile()) return;
            JSONObject o = new JSONObject(Util.readText(f));
            JSONArray items = o.getJSONArray("items");
            for (int i = 0; i < items.length(); i++) queue.add(Item.from(items.getJSONObject(i)));
            list.addAll(queue);
            shuffle = o.optBoolean("shuffle", false);
            repeat = o.optString("repeat", "off");
            index = Math.min(MuzApp.app.ui().getInt("np_index", o.optInt("index", 0)), queue.size() - 1);
            snapPos = MuzApp.app.ui().getFloat("np_pos", 0);
            Item it = current();
            snapDur = it == null ? 0 : it.dur;
        } catch (Exception e) {
            Log.w(TAG, "couldn't restore the queue", e);
        }
    }

    // ---------------- commands from the UI ----------------
    void command(String cmd, String arg) {
        try {
            JSONObject o;
            switch (cmd) {
                case "queue": setQueue(new JSONObject(arg)); break;
                case "jump":
                    o = new JSONObject(arg);
                    jump(o.getInt("index"), o.isNull("play") ? null : o.getBoolean("play"), o.optDouble("startAt", 0));
                    break;
                case "play": play(); break;
                case "pause": pause(); break;
                // the app's own Next / Previous: the same as the notification's and the widget's
                case "next": next(); break;
                case "prev": prev(); break;
                case "seek": seek(Double.parseDouble(arg)); break;
                case "volume":
                    volume = (float) Math.max(0, Math.min(1, Double.parseDouble(arg)));
                    if (out != null) remoteVolume(volume); else gains();
                    break;
                case "speed": speed = (float) Math.max(0.5, Math.min(3, Double.parseDouble(arg))); applySpeed(); break;
                case "modes":
                    o = new JSONObject(arg);
                    shuffle = o.optBoolean("shuffle", shuffle);
                    repeat = o.optString("repeat", repeat);
                    pendingLap = null;
                    dropNext();
                    break;
                case "audio": audio(new JSONObject(arg)); break;
                // a like or rating changed (here, or in a sync): {k, fav, rating}
                case "marks": marksChanged(new JSONObject(arg)); break;
                // you liked or rated the song another device plays through this phone: {kind, v}
                case "mark": guestMark(new JSONObject(arg)); break;
                case "sleep":
                    if (arg == null || "null".equals(arg)) { sleepMode = null; sleepAt = 0; fade = 1f; gains(); }
                    else { o = new JSONObject(arg); sleepMode = o.optString("mode", null); sleepAt = o.optLong("at", 0); }
                    dropNext();
                    refreshUi();
                    break;
                default: Log.w(TAG, "unknown command " + cmd);
            }
        } catch (Exception e) {
            Log.e(TAG, "command " + cmd + " failed", e);
        }
        notifyPage();     // the page shows the result now, not at its next check
    }

    void audio(JSONObject o) {
        crossfadeMs = (int) (Math.max(0, Math.min(12, o.optDouble("crossfade", 0))) * 1000);
        smartCrossfade = o.optBoolean("smartCrossfade", true);
        applyEq(o.optJSONObject("eq"));
        dropNext(); // re-chain with the new transition style
    }

    // 10-band settings mapped onto the phone's own equaliser bands (log-frequency interpolation).
    void applyEq(JSONObject cfg) {
        if (eq == null) return;
        try {
            boolean on = cfg != null && cfg.optBoolean("on", false);
            if (!on) { eq.setEnabled(false); return; }
            JSONArray g = cfg.optJSONArray("gains");
            double pre = cfg.optDouble("preamp", 0);
            short[] range = eq.getBandLevelRange();
            short bands = eq.getNumberOfBands();
            for (short b = 0; b < bands; b++) {
                double f = eq.getCenterFreq(b) / 1000.0;
                double lf = Math.log(f);
                double gain = 0;
                if (f <= EQ_FREQS[0]) gain = g.optDouble(0, 0);
                else if (f >= EQ_FREQS[9]) gain = g.optDouble(9, 0);
                else for (int i = 0; i < 9; i++) {
                    if (f >= EQ_FREQS[i] && f <= EQ_FREQS[i + 1]) {
                        double t = (lf - Math.log(EQ_FREQS[i])) / (Math.log(EQ_FREQS[i + 1]) - Math.log(EQ_FREQS[i]));
                        gain = g.optDouble(i, 0) * (1 - t) + g.optDouble(i + 1, 0) * t;
                        break;
                    }
                }
                int mb = (int) Math.round((gain + Math.min(0, pre)) * 100);
                eq.setBandLevel(b, (short) Math.max(range[0], Math.min(range[1], mb)));
            }
            eq.setEnabled(true);
        } catch (Throwable t) {
            Log.w(TAG, "equaliser failed", t);
        }
    }

    synchronized void setQueue(JSONObject o) throws Exception {
        if (guest != null) guestLeave(false);   // your own music: no longer the other device's speaker
        saveQueue(o.toString());
        JSONArray items = o.getJSONArray("items");
        List<Item> q = new ArrayList<>(items.length());
        for (int i = 0; i < items.length(); i++) q.add(Item.from(items.getJSONObject(i)));
        queue = q;
        list.clear();
        list.addAll(q);
        pendingLap = null;
        shuffle = o.optBoolean("shuffle", shuffle);
        repeat = o.optString("repeat", repeat);
        int idx = Math.min(o.optInt("index", 0), q.size() - 1);
        Boolean play = o.isNull("play") ? null : o.optBoolean("play");
        double startAt = o.optDouble("startAt", 0);
        if (play == null && idx >= 0 && cur != null && q.get(idx).path.equals(cur.item.path)) {
            index = idx; // same song keeps playing; only the order around it changed
            dropNext();
            updateSession();
        } else if (idx >= 0) {
            load(idx, play != null && play, startAt);
        }
    }

    synchronized void jump(int i, Boolean play, double startAt) {
        if (i < 0 || i >= queue.size()) return;
        if (guest != null) return;
        if (play == null && cur != null && queue.get(i).path.equals(cur.item.path)) { index = i; dropNext(); return; }
        load(i, play == null || play, startAt);
    }

    // ---------------- loading / chaining ----------------
    void release(Voice v) {
        if (v == null) return;
        try { v.mp.setNextMediaPlayer(null); } catch (Exception ignored) { }
        try { v.mp.reset(); v.mp.release(); } catch (Exception ignored) { }
    }

    // ---- staying awake between songs and while streaming ----
    // Between one song ending and the next starting (a podcast episode connecting, say) no player is
    // playing, so nothing keeps the phone awake: with the screen off it could fall asleep mid-load and
    // never start. A wake lock covers that gap; a Wi-Fi lock keeps Wi-Fi up while streaming.
    PowerManager.WakeLock gapLock;
    android.net.wifi.WifiManager.WifiLock wifiLock;

    void holdAwake(boolean streaming) {
        try {
            if (gapLock == null) {
                gapLock = ((PowerManager) ctx.getSystemService(Context.POWER_SERVICE)).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "muziqmd:next");
                gapLock.setReferenceCounted(false);
            }
            gapLock.acquire(90_000);     // let go by itself if something goes wrong
        } catch (Exception e) { Log.w(TAG, "no wake lock", e); }
        wifi(streaming);
    }

    void releaseAwake() {
        try { if (gapLock != null && gapLock.isHeld()) gapLock.release(); } catch (Exception ignored) { }
    }

    void wifi(boolean on) {
        try {
            if (on) {
                if (wifiLock == null) {
                    android.net.wifi.WifiManager wm = (android.net.wifi.WifiManager) ctx.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
                    wifiLock = wm.createWifiLock(Build.VERSION.SDK_INT >= 29 ? android.net.wifi.WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                            : android.net.wifi.WifiManager.WIFI_MODE_FULL_HIGH_PERF, "muziqmd:stream");
                    wifiLock.setReferenceCounted(false);
                }
                if (!wifiLock.isHeld()) wifiLock.acquire();
            } else if (wifiLock != null && wifiLock.isHeld()) {
                wifiLock.release();
            }
        } catch (Exception e) { Log.w(TAG, "no wifi lock", e); }
    }

    synchronized void load(int i, boolean play, double startAt) {
        if (out != null) { remoteLoad(i, play, startAt); return; }
        if (play) holdAwake(queue.get(i).remote());
        if (cur != null) { finishListen(cur, false); savePodcastPos(cur); }
        dropNext();
        release(cur);
        crossfading = false;
        if (fadeOutVoice != null) { release(fadeOutVoice); fadeOutVoice = null; }
        index = i;
        savePos();
        Item it = queue.get(i);
        if (startAt <= 0 && it.pod && it.resume > 5) startAt = it.resume;
        Voice v = new Voice(it);
        v.startAtMs = (int) (startAt * 1000);
        v.lastPos = v.startAtMs;
        v.wantStart = play;
        wantPlay = play;
        cur = v;
        snapPos = startAt;
        snapDur = it.dur;
        snapPlaying = false;
        if (v.failed) main.postDelayed(new Runnable() { @Override public void run() { skipBroken(); } }, 500);
        updateSession();
        refreshUi();
    }

    void startCurrent() {
        if (cur == null || !cur.prepared) { if (cur != null) cur.wantStart = true; return; }
        if (!requestFocus()) return;
        if (!mayStart()) return;
        try { cur.mp.start(); } catch (Exception e) { Log.e(TAG, "start failed", e); return; }
        cur.started = true;
        snapPlaying = true;
        wantPlay = true;
        releaseAwake();                  // playing again: the player's own wake lock takes over
        wifi(cur.item.remote());
        if (!noisyRegistered) {
            ctx.registerReceiver(noisy, new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY));
            noisyRegistered = true;
        }
        session.setActive(true);
        main.removeCallbacks(ticker);
        main.post(ticker);
        PlayerService.ensure(ctx);
        updateSession();
        prepareNextSoon();
        waveAhead();
    }

    /** Android 12 and later don't let an app that isn't on screen start playing by itself (a command from
     *  another device, say), and crashed the app when it tried. So the foreground comes first: if Android
     *  says no, the music stays paused, the notification offers its play button (a tap there is allowed),
     *  and a device we play for hears about it. */
    boolean mayStart() {
        wantPlay = true;
        boolean was = playBlocked;
        playBlocked = false;
        if (PlayerService.ensure(ctx)) {
            if (was) refreshUi();
            return true;
        }
        wantPlay = false;
        if (cur != null) cur.wantStart = false;
        playBlocked = true;
        abandonFocus();
        updateSession();
        PlayerService.showIdle(ctx);         // "Tap play to start", with the play button
        PlayerWidget.updateAll(ctx);
        notifyPage();
        return false;
    }

    /** Work out the seek bar's waveform for this song and the next while they play, at low priority,
     *  so it's there straight away when you open the app (it used to start only when the page asked,
     *  and a long song took seconds). Each song is decoded once; after that it comes from the cache. */
    final java.util.concurrent.ExecutorService waver = java.util.concurrent.Executors.newSingleThreadExecutor(new java.util.concurrent.ThreadFactory() {
        @Override public Thread newThread(final Runnable r) {
            Thread t = new Thread(new Runnable() {
                @Override public void run() { android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_LOWEST); r.run(); }
            }, "muziqmd-wave");
            t.setDaemon(true);
            return t;
        }
    });
    void waveAhead() {
        java.util.List<String> paths = new java.util.ArrayList<>();
        if (cur != null && !cur.item.remote()) paths.add(cur.item.path);
        int ni = peekIndex();
        if (ni >= 0 && ni < queue.size() && !queue.get(ni).remote()) paths.add(queue.get(ni).path);
        if (paths.isEmpty()) return;
        final java.io.File dir = ctx.getFilesDir();
        for (final String p : paths)
            waver.execute(new Runnable() {
                @Override public void run() { try { if (new java.io.File(p).isFile()) Media.waveform(dir, p); } catch (Throwable ignored) { } }
            });
    }

    /** What plays after the current song when it ends by itself (mirrors the JS player). */
    int peekIndex() {
        if (queue.isEmpty() || index < 0 || guest != null) return -1;
        if ("one".equals(repeat)) return index;
        if ("track".equals(sleepMode)) return -1;
        if ("queue".equals(sleepMode) && index + 1 >= queue.size()) return -1;
        if (index + 1 < queue.size()) return index + 1;
        if ("all".equals(repeat)) {
            if (pendingLap == null) {
                pendingLap = new ArrayList<>(list);
                if (shuffle) {
                    for (int i = pendingLap.size() - 1; i > 0; i--) { int j = rng.nextInt(i + 1); Item t = pendingLap.get(i); pendingLap.set(i, pendingLap.get(j)); pendingLap.set(j, t); }
                    Item last = queue.get(index);
                    if (pendingLap.size() > 1 && pendingLap.get(0) == last) { int j = 1 + rng.nextInt(pendingLap.size() - 1); Item t = pendingLap.get(0); pendingLap.set(0, pendingLap.get(j)); pendingLap.set(j, t); }
                }
            }
            return 0; // index into pendingLap
        }
        return -1;
    }
    Item peekItem(int i) {
        if (i < 0) return null;
        boolean lap = index + 1 >= queue.size() && !"one".equals(repeat) && "all".equals(repeat);
        return lap ? pendingLap.get(i) : queue.get(i);
    }

    void prepareNextSoon() {
        if (nxt != null || cur == null) return;
        int ni = peekIndex();
        Item it = peekItem(ni);
        if (it == null || it.remote()) return; // streams load when their turn comes
        nxtIndex = ni;
        nxt = new Voice(it);
        nxt.gain = 0f;
    }

    boolean useCrossfade(Item a, Item b) {
        if (crossfadeMs <= 0 || a.pod || b.pod) return false;
        if (smartCrossfade && a.albumKey.equals(b.albumKey) && a.track > 0 && b.track == a.track + 1 && a.disc == b.disc) return false;
        return true;
    }

    void linkNext() {
        if (nxt == null || cur == null || !nxt.prepared) return;
        if (!useCrossfade(cur.item, nxt.item)) {
            nxt.gain = 1f;
            nxt.applyGain();
            try { cur.mp.setNextMediaPlayer(nxt.mp); } catch (Exception e) { Log.w(TAG, "gapless chain failed", e); }
        }
    }

    void dropNext() {
        if (nxt == null) return;
        if (cur != null) { try { cur.mp.setNextMediaPlayer(null); } catch (Exception ignored) { } }
        release(nxt);
        nxt = null;
        nxtIndex = -1;
        if (cur != null && crossfading) { crossfading = false; cur.gain = 1f; cur.applyGain(); }
    }

    // The current song finished: the chained next player has already started (gapless).
    void onVoiceDone(Voice v) {
        if (v == fadeOutVoice) { endFade(); return; }
        if (v != cur) return;
        tick();
        finishListen(cur, true);
        savePodcastPos(cur);
        if ("track".equals(sleepMode) || ("queue".equals(sleepMode) && index + 1 >= queue.size())) { sleepMode = null; stopAtEnd(); return; }
        if (nxt != null && nxt.prepared && !crossfading) { promote(true); return; }
        if (crossfading && nxt != null) { promote(false); return; }
        int ni = peekIndex();
        if (ni < 0) { stopAtEnd(); return; }
        applyLapIfNeeded();
        ni = skipFinished(ni);
        if (ni < 0) { stopAtEnd(); return; }
        load(ni, true, 0);
    }

    /** Moving on by itself after a podcast episode: skip episodes you've already finished. */
    int skipFinished(int ni) {
        if (cur == null || !cur.item.pod || "one".equals(repeat)) return ni;
        int i = ni;
        while (i >= 0 && i < queue.size() && queue.get(i).pod && queue.get(i).done) i++;
        return i < queue.size() ? i : -1;
    }

    void applyLapIfNeeded() {
        if (index + 1 >= queue.size() && "all".equals(repeat) && pendingLap != null && !"one".equals(repeat)) {
            queue = pendingLap;
            pendingLap = null;
            version++;
        }
    }

    Voice fadeOutVoice;

    void promote(boolean chained) {
        Voice old = cur;
        applyLapIfNeeded();
        index = nxtIndex >= 0 ? nxtIndex : index + 1;
        cur = nxt;
        nxt = null;
        nxtIndex = -1;
        crossfading = false;
        if (chained) { cur.gain = 1f; cur.applyGain(); } // after a crossfade the ramp carries on in tick()
        cur.started = true;
        // Chained players start by themselves; a crossfade partner that never got going is started here.
        try { if (!cur.mp.isPlaying()) cur.mp.start(); } catch (Exception ignored) { }
        cur.lastPos = cur.pos();
        if (chained) release(old);
        else fadeOutVoice = old; // still fading; released when it finishes
        snapDur = cur.item.dur > 0 ? cur.item.dur : snapDur;
        try { snapDur = cur.mp.getDuration() / 1000.0; } catch (Exception ignored) { }
        applySpeed();
        snapPlaying = true;
        savePos();
        updateSession();
        refreshUi();
        prepareNextSoon();
    }

    void stopAtEnd() {
        if (guest != null) guestEnded = true;   // the device we play for moves on (it asks every second)
        wantPlay = false;
        snapPlaying = false;
        releaseAwake();
        wifi(false);
        if (cur != null) { try { cur.mp.pause(); cur.mp.seekTo(0); } catch (Exception ignored) { } cur.lastPos = 0; }
        snapPos = 0;
        fade = 1f;
        gains();
        unregisterNoisy();
        updateSession();
        refreshUi();
    }

    void skipBroken() {
        int ni = peekIndex();
        if (ni >= 0 && ni != index) { applyLapIfNeeded(); load(ni, true, 0); }
        else stopAtEnd();
    }

    // ---------------- transport ----------------
    synchronized void play() {
        if (index < 0 || index >= queue.size()) return;
        if (out != null) { remotePlay(); return; }
        if (cur == null) { load(index, true, snapPos); return; }
        if (cur.prepared) startCurrent();
        else { cur.wantStart = true; wantPlay = true; }   // reported as playing while it gets ready
        refreshUi();
    }

    synchronized void pause() {
        if (out != null) { remotePause(); return; }
        wantPlay = false;
        resumeOnFocus = false;
        releaseAwake();
        wifi(false);
        tick();
        try { if (cur != null && cur.prepared && cur.mp.isPlaying()) cur.mp.pause(); } catch (Exception ignored) { }
        if (crossfading) dropNext();
        endFade();
        snapPlaying = false;
        savePodcastPos(cur);
        savePos();
        unregisterNoisy();
        updateSession();
        refreshUi();
    }

    /** Finish a crossfade at once: the old song stops, the new one is at full volume. */
    void endFade() {
        if (fadeOutVoice != null) { release(fadeOutVoice); fadeOutVoice = null; }
        if (cur != null) { cur.gain = 1f; cur.applyGain(); }
    }

    void unregisterNoisy() {
        if (noisyRegistered) { try { ctx.unregisterReceiver(noisy); } catch (Exception ignored) { } noisyRegistered = false; }
    }

    synchronized void seek(double sec) {
        if (out != null) { remoteSeek(sec); return; }
        int ms = (int) Math.max(0, sec * 1000);
        if (cur == null) return;
        if (crossfading) dropNext();
        endFade();
        if (cur.prepared) cur.mp.seekTo(ms);
        else cur.startAtMs = ms;
        cur.lastPos = ms;
        snapPos = sec;
        updateSession();
    }

    /** Next, from any button: the app's, the notification's, the widget's, a headset's. After a podcast
     *  episode it goes to the next episode you haven't finished; at the end of the queue (no repeat) it
     *  stops at the start of the last song. */
    synchronized void next() {
        if (guest != null) { Link.the.tell(guest, "next"); return; }
        if (queue.isEmpty() || index < 0) return;
        int ni = index + 1;
        if (cur != null && cur.item.pod && !"one".equals(repeat)) {
            int i = ni;
            while (i < queue.size() && queue.get(i).pod && queue.get(i).done) i++;
            if (i < queue.size()) ni = i;
        }
        if (ni < queue.size()) { load(ni, true, 0); return; }
        if ("all".equals(repeat)) { peekIndex(); applyLapIfNeeded(); load(0, true, 0); return; }
        pause();
        seek(0);
    }

    synchronized void prev() {
        if (guest != null && snapPos <= 3) { Link.the.tell(guest, "prev"); return; }
        if (queue.isEmpty()) return;
        if (snapPos > 3 || index <= 0) { seek(0); return; }
        load(index - 1, true, 0);
    }

    void applySpeed() {
        if (cur == null || !cur.prepared || Build.VERSION.SDK_INT < 23) return;
        try {
            float s = cur.item.pod ? speed : 1f;
            boolean playing = cur.mp.isPlaying();
            PlaybackParams p = cur.mp.getPlaybackParams();
            if (Math.abs(p.getSpeed() - s) > 0.01) {
                cur.mp.setPlaybackParams(p.setSpeed(s));
                if (!playing) cur.mp.pause(); // setting params can start playback
            }
        } catch (Exception e) { Log.w(TAG, "speed failed", e); }
    }

    void gains() {
        if (cur != null) cur.applyGain();
        if (nxt != null) nxt.applyGain();
        if (fadeOutVoice != null) fadeOutVoice.applyGain();
    }

    // ---------------- every 250 ms while playing ----------------
    long duckCheckAt = 0;

    void tick() {
        if (out != null) { remoteTick(); return; }
        // our own play / pause changes the count of players too: look again every second
        if (autoDuckOn && Build.VERSION.SDK_INT >= 26 && System.currentTimeMillis() > duckCheckAt) {
            duckCheckAt = System.currentTimeMillis() + 1000;
            try { checkOthers(am.getActivePlaybackConfigurations()); } catch (Exception ignored) { }
        }
        Voice v = cur;
        if (v == null || !v.prepared) return;
        try {
            int pos = v.mp.getCurrentPosition();
            int d = pos - v.lastPos;
            boolean playing = v.mp.isPlaying();
            float rate = v.item.pod ? speed : 1f;
            if (playing && d > 0 && d < 2500) v.listenedMs += (long) (d / rate);
            v.lastPos = pos;
            snapPos = pos / 1000.0;
            snapPlaying = playing || crossfading;
            if (!playing) return;
            PlayerWidgetSeek.tick(ctx);      // the seek-bar widget moves along, about once a second
            double left = snapDur - snapPos;
            if (nxt == null && left < 30) prepareNextSoon();
            // crossfade
            if (nxt != null && nxt.prepared && !crossfading && useCrossfade(v.item, nxt.item) && left * 1000 <= crossfadeMs && left > 0.3) {
                crossfading = true;
                nxt.gain = 0f;
                nxt.applyGain();
                try { nxt.mp.start(); } catch (Exception e) { Log.w(TAG, "crossfade start failed", e); }
                cfStart = System.currentTimeMillis();
                cfLen = (long) (left * 1000);
            }
            if (crossfading && nxt != null) {
                double x = Math.min(1, (System.currentTimeMillis() - cfStart) / (double) Math.max(1, cfLen));
                v.gain = (float) Math.cos(x * Math.PI / 2);
                nxt.gain = (float) Math.sin(x * Math.PI / 2);
                gains();
                if (x >= 0.5 && v == cur) { finishListen(cur, true); promote(false); }
            }
            if (fadeOutVoice != null) {
                double x = Math.min(1, (System.currentTimeMillis() - cfStart) / (double) Math.max(1, cfLen));
                fadeOutVoice.gain = (float) Math.cos(x * Math.PI / 2);
                v.gain = (float) Math.sin(x * Math.PI / 2);
                gains();
                if (x >= 1) endFade();
            }
            // sleep timer: fade over the last 20 seconds
            if ("time".equals(sleepMode) && sleepAt > 0) {
                long ms = sleepAt - System.currentTimeMillis();
                if (ms <= 0) { sleepMode = null; sleepAt = 0; pause(); fade = 1f; gains(); refreshUi(); }
                else if (ms < 20000) { fade = Math.max(0.001f, ms / 20000f); gains(); }
            }
            // podcasts: remember the position every couple of minutes
            if (v.item.pod && System.currentTimeMillis() > podSaveAt) { podSaveAt = System.currentTimeMillis() + 120000; if (v.listenedMs > 5000) savePodcastPos(v); }
        } catch (Exception ignored) { }
    }
    long cfStart, cfLen, podSaveAt;

    void finishListen(Voice v, boolean ended) {
        if (v == null || v.item.key == null) return;
        double secs = v.listenedMs / 1000.0;
        v.listenedMs = 0;
        logPlay(v.item, secs, ended);
    }

    void logPlay(Item it, double secs, boolean ended) {
        if (it == null || it.key == null || it.key.isEmpty()) return;
        if (secs < 10) return;
        double dur = it.dur > 0 ? it.dur : snapDur;
        boolean full = dur <= 0 ? secs >= 30 : secs >= Math.min(240, dur * 0.5);
        if (ended && dur > 0 && secs >= dur * 0.5) full = true;
        try {
            JSONObject e = new JSONObject();
            e.put("type", "play");
            e.put("k", it.key);
            e.put("ts", System.currentTimeMillis() - (long) (secs * 1000));
            e.put("d", Math.round(secs));
            e.put("full", full);
            if (it.meta != null) e.put("m", it.meta);
            MuzApp.app.events.append(e);
        } catch (Exception ex) {
            Log.e(TAG, "couldn't log play", ex);
        }
    }

    void savePodcastPos(Voice v) {
        if (v == null || !v.item.pod || !v.prepared) return;
        try {
            double t = v.pos() / 1000.0;
            JSONObject e = new JSONObject();
            e.put("type", "pos"); e.put("k", v.item.key); e.put("t", Math.round(t)); e.put("ts", System.currentTimeMillis());
            MuzApp.app.events.append(e);
            v.item.resume = t;
            double dur = v.item.dur > 0 ? v.item.dur : snapDur;
            if (dur > 0 && t > dur - 30) {
                v.item.done = true;
                JSONObject d = new JSONObject();
                d.put("type", "done"); d.put("k", v.item.key); d.put("v", true); d.put("ts", System.currentTimeMillis());
                MuzApp.app.events.append(d);
            }
        } catch (Exception ignored) { }
    }

    // ---------------- audio focus ----------------
    boolean requestFocus() {
        if (hasFocus) return true;
        int r;
        if (Build.VERSION.SDK_INT >= 26) {
            if (focusRequest == null) {
                focusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                        .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
                        .setOnAudioFocusChangeListener(this, main).build();
            }
            r = am.requestAudioFocus(focusRequest);
        } else {
            r = am.requestAudioFocus(this, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN);
        }
        hasFocus = r == AudioManager.AUDIOFOCUS_REQUEST_GRANTED;
        return hasFocus;
    }

    @Override
    public void onAudioFocusChange(int change) {
        switch (change) {
            case AudioManager.AUDIOFOCUS_LOSS: hasFocus = false; pause(); break;
            case AudioManager.AUDIOFOCUS_LOSS_TRANSIENT: {
                hasFocus = false;
                boolean was = snapPlaying;
                holdForeground = was;           // (pause() would leave the foreground before resumeOnFocus is set)
                pause();
                resumeOnFocus = was;
                holdForeground = false;
                break;
            }
            case AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK: duck = 0.25f; gains(); break;
            case AudioManager.AUDIOFOCUS_GAIN:
                hasFocus = true; duck = 1f; gains();
                if (resumeOnFocus) { resumeOnFocus = false; play(); }
                break;
        }
    }

    // ---------------- auto-volume ----------------
    /** Turn the music down while other apps make sound (games, videos, navigation, calls, ringtones)
     *  or record from the microphone; back up when they stop. */
    void setAutoDuck(final boolean on, final float level, final boolean mic, final boolean voiceWanted, final double voiceDb) {
        main.post(new Runnable() {
            @Override public void run() {
                autoDuckOn = on; autoDuckLevel = Math.max(0.05f, Math.min(0.9f, level)); autoDuckMic = mic;
                voiceOn = voiceWanted;
                voice.det.threshold = Math.max(-70, Math.min(-15, voiceDb));
                voiceSync();
                PlayerService s = PlayerService.instance;
                if (s != null) s.update();      // the notification's service also says it uses the microphone now (or not)
                if (on && playbackCb == null && Build.VERSION.SDK_INT >= 26) {
                    AudioManager.AudioPlaybackCallback cb = new AudioManager.AudioPlaybackCallback() {
                        @Override public void onPlaybackConfigChanged(List<android.media.AudioPlaybackConfiguration> configs) { checkOthers(configs); }
                    };
                    am.registerAudioPlaybackCallback(cb, main);
                    playbackCb = cb;
                    checkOthers(am.getActivePlaybackConfigurations());
                }
                if (on && recordingCb == null) {
                    AudioManager.AudioRecordingCallback rc = new AudioManager.AudioRecordingCallback() {
                        @Override public void onRecordingConfigChanged(List<android.media.AudioRecordingConfiguration> configs) {
                            micBusy = configs != null && !configs.isEmpty();
                            retargetDuck();
                        }
                    };
                    am.registerAudioRecordingCallback(rc, main);
                    recordingCb = rc;
                    List<android.media.AudioRecordingConfiguration> rcs = am.getActiveRecordingConfigurations();
                    micBusy = rcs != null && !rcs.isEmpty();
                }
                if (!on) {
                    if (playbackCb != null && Build.VERSION.SDK_INT >= 26) am.unregisterAudioPlaybackCallback((AudioManager.AudioPlaybackCallback) playbackCb);
                    if (recordingCb != null) am.unregisterAudioRecordingCallback((AudioManager.AudioRecordingCallback) recordingCb);
                    playbackCb = null; recordingCb = null; othersPlaying = false; micBusy = false;
                }
                retargetDuck();
            }
        });
    }

    void checkOthers(List<android.media.AudioPlaybackConfiguration> configs) {
        if (Build.VERSION.SDK_INT < 26 || configs == null) return;
        // Our own players show up as media; anything else (a game, navigation, a call, a notification),
        // or more media players than we're running, means another app is making sound.
        int media = 0, other = 0;
        for (android.media.AudioPlaybackConfiguration c : configs) {
            android.media.AudioAttributes a = c.getAudioAttributes();
            int u = a == null ? android.media.AudioAttributes.USAGE_UNKNOWN : a.getUsage();
            if (u == android.media.AudioAttributes.USAGE_MEDIA || u == android.media.AudioAttributes.USAGE_UNKNOWN) media++;
            else other++;
        }
        int mine = snapPlaying ? (crossfading ? 2 : 1) : 0;
        othersPlaying = other > 0 || media > mine;
        retargetDuck();
    }

    void retargetDuck() {
        boolean others = autoDuckOn && (othersPlaying || (autoDuckMic && micBusy));
        autoDuckTarget = others || (voiceOn && voiceTalking) ? autoDuckLevel : 1f;
        main.removeCallbacks(duckRamp);
        main.post(duckRamp);
    }

    final Runnable duckRamp = new Runnable() {
        @Override public void run() {
            float rate = autoDuckTarget < autoDuck ? 0.25f : 0.05f;   // quick down, gentle back up
            autoDuck += (autoDuckTarget - autoDuck) * rate;
            if (Math.abs(autoDuckTarget - autoDuck) < 0.005f) autoDuck = autoDuckTarget;
            gains();
            if (autoDuck != autoDuckTarget) main.postDelayed(this, 50);
        }
    };

    // ---------------- someone talking to you (the microphone; see VoiceDuck) ----------------
    volatile boolean voiceOn, voiceTalking;
    volatile long calibrateUntil;            // Settings shows the level until then: listen even while paused
    android.media.audiofx.Visualizer levelViz;
    final VoiceDuck voice = new VoiceDuck(new VoiceDuck.Own() {
        @Override public double db() { return ownDb(); }
    }, new VoiceDuck.Change() {
        @Override public void talking(final boolean on) {
            main.post(new Runnable() { @Override public void run() { voiceTalking = on; retargetDuck(); } });
        }
    });

    /** Listen while the setting is on and music plays (or Settings shows the level); let go of the
     *  microphone a few seconds after a pause, not at every one. */
    void voiceSync() {
        boolean want = voiceOn && (snapPlaying || wantPlay || System.currentTimeMillis() < calibrateUntil) && out == null && guest == null;
        main.removeCallbacks(voiceLater);
        if (want) voice.listen(true);
        else if (voice.running()) main.postDelayed(voiceLater, 4000);
        if (!want && !voice.running()) releaseLevelViz();
    }

    final Runnable voiceLater = new Runnable() {
        @Override public void run() {
            boolean want = voiceOn && (snapPlaying || wantPlay || System.currentTimeMillis() < calibrateUntil) && out == null && guest == null;
            if (!want) { voice.listen(false); releaseLevelViz(); voiceTalking = false; retargetDuck(); }
        }
    };

    void calibrate() {
        calibrateUntil = System.currentTimeMillis() + 2500;
        main.post(new Runnable() { @Override public void run() { voiceSync(); } });
    }

    /** This app's own music right now (dB of its RMS), for telling it apart from a voice; NaN when quiet. */
    double ownDb() {
        if (!snapPlaying) return Double.NaN;
        try {
            synchronized (this) {
                if (levelViz == null) {
                    levelViz = new android.media.audiofx.Visualizer(sessionId);
                    levelViz.setMeasurementMode(android.media.audiofx.Visualizer.MEASUREMENT_MODE_PEAK_RMS);
                    levelViz.setEnabled(true);
                }
            }
            android.media.audiofx.Visualizer.MeasurementPeakRms m = new android.media.audiofx.Visualizer.MeasurementPeakRms();
            if (levelViz.getMeasurementPeakRms(m) != android.media.audiofx.Visualizer.SUCCESS) return Double.NaN;
            return m.mRms <= -9600 ? Double.NaN : m.mRms / 100.0 - 3;
        } catch (Throwable t) {
            return Double.NaN;
        }
    }

    synchronized void releaseLevelViz() {
        if (levelViz != null) { try { levelViz.setEnabled(false); levelViz.release(); } catch (Throwable ignored) { } levelViz = null; }
    }

    /** For the meter in Settings. */
    String voiceJson() {
        try {
            JSONObject o = new JSONObject();
            o.put("on", voiceOn);
            o.put("running", voice.running());
            o.put("allowed", VoiceDuck.allowed());
            o.put("level", Math.max(-120, voice.det.level));
            o.put("talking", voice.det.talkingNow());
            o.put("silenced", voice.silenced);
            o.put("status", voice.status);
            return o.toString();
        } catch (Exception e) { return "{}"; }
    }

    // ---------------- visualiser ----------------
    boolean vizWanted, vizSuspended;

    /** The app went to the background (true) or came back (false). */
    void vizSuspend(final boolean off) {
        main.post(new Runnable() {
            @Override public void run() {
                vizSuspended = off;
                vizApply();
            }
        });
    }

    void vizOn(final boolean on) {
        main.post(new Runnable() {
            @Override public void run() {
                vizWanted = on;
                vizApply();
            }
        });
    }

    void vizApply() {
        final boolean on = vizWanted && !vizSuspended;
        {
            {
                if (on && viz == null) {
                    if (ctx.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED) return;
                    try {
                        viz = new android.media.audiofx.Visualizer(sessionId);
                        int[] range = android.media.audiofx.Visualizer.getCaptureSizeRange();
                        viz.setCaptureSize(Math.max(range[0], Math.min(1024, range[1])));
                        viz.setDataCaptureListener(new android.media.audiofx.Visualizer.OnDataCaptureListener() {
                            @Override public void onWaveFormDataCapture(android.media.audiofx.Visualizer v, byte[] w, int rate) { }
                            @Override public void onFftDataCapture(android.media.audiofx.Visualizer v, byte[] fft, int rate) { vizFrame(fft, rate); }
                        }, Math.min(android.media.audiofx.Visualizer.getMaxCaptureRate(), 30000), false, true);
                        viz.setEnabled(true);
                    } catch (Throwable t) { Log.w(TAG, "no visualiser", t); viz = null; }
                } else if (!on && viz != null) {
                    try { viz.setEnabled(false); viz.release(); } catch (Throwable ignored) { }
                    viz = null;
                    vizLevels = new float[0];
                }
            }
        }
    }

    void vizFrame(byte[] fft, int rateMilliHz) {
        int n = fft.length / 2, bands = 48;
        float sr = 44100f;
        float[] out = new float[bands];
        double lo = Math.log(35), hi = Math.log(16000);
        for (int b = 0; b < bands; b++) {
            double f0 = Math.exp(lo + (hi - lo) * b / bands), f1 = Math.exp(lo + (hi - lo) * (b + 1) / bands);
            int k0 = Math.max(1, (int) (f0 / (sr / 2) * n)), k1 = Math.max(k0 + 1, Math.min(n - 1, (int) (f1 / (sr / 2) * n)));
            double m = 0;
            for (int k = k0; k < k1 && 2 * k + 1 < fft.length; k++) m = Math.max(m, Math.hypot(fft[2 * k], fft[2 * k + 1]));
            double db = 20 * Math.log10(m / 128.0 + 1e-6);
            out[b] = (float) Math.max(0, Math.min(1, (db + 48) / 48));
        }
        if (vizPrev != null && vizPrev.length == bands)
            for (int b = 0; b < bands; b++) if (out[b] < vizPrev[b]) out[b] = vizPrev[b] * 0.85f + out[b] * 0.15f;
        vizPrev = out;
        vizLevels = out;
    }

    String vizJson() {
        float[] v = vizLevels;
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < v.length; i++) { if (i > 0) sb.append(','); sb.append(Math.round(v[i] * 1000) / 1000.0); }
        return sb.append(']').toString();
    }

    // ---------------- playing on another device or a TV ----------------
    /** Play on `o` (null: this phone again). The song carries on there from where it was. */
    synchronized void setOutput(Outputs.Output o) {
        if (o == null && out == null) return;
        if (o != null && out != null && o.id.equals(out.id)) return;
        if (o != null && guest != null) guestEnd();
        double pos = snapPos;
        boolean playing = snapPlaying || wantPlay;
        final Outputs.Output old = out;
        if (old != null) {
            logPlay(remoteItem, remoteListened, false);
            remoteListened = 0;
            remoteItem = null;
            out = null;
            outWorker.execute(new Runnable() { @Override public void run() { old.stop(); old.close(); } });
            castAwake(false);
        } else if (o != null) {
            // leaving the phone's speakers: stop them, keep the place
            if (cur != null) { finishListen(cur, false); savePodcastPos(cur); }
            dropNext();
            release(cur);
            cur = null;
            if (fadeOutVoice != null) { release(fadeOutVoice); fadeOutVoice = null; }
            crossfading = false;
            abandonFocus();
            unregisterNoisy();
            releaseAwake();
            wifi(false);
        }
        out = o;
        remoteAway = false;
        remoteLoading = false;
        version++;
        if (index >= 0 && index < queue.size()) load(index, playing, pos);
        updateSession();
        refreshUi();
    }

    void abandonFocus() {
        try { if (Build.VERSION.SDK_INT >= 26 && focusRequest != null) am.abandonAudioFocusRequest(focusRequest); else am.abandonAudioFocus(this); } catch (Exception ignored) { }
        hasFocus = false;
    }

    void castAwake(boolean on) {
        try {
            if (on) {
                if (castLock == null) {
                    PowerManager p = (PowerManager) ctx.getSystemService(Context.POWER_SERVICE);
                    castLock = p.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "muziqmd:cast");
                    castLock.setReferenceCounted(false);
                }
                castLock.acquire(6 * 3600_000L);
            } else if (castLock != null && castLock.isHeld()) castLock.release();
        } catch (Exception ignored) { }
        wifi(on);
    }

    JSONObject metaFor(Item it) {
        JSONObject m = new JSONObject();
        try {
            m.put("title", it.title); m.put("artist", it.artist); m.put("album", it.album); m.put("dur", it.dur);
            m.put("mime", Outputs.mimeFor(it.path));
            // its key, like and rating: shown on the other device, and a like or rating given there comes back here
            if (it.key != null && !it.key.isEmpty()) { m.put("key", it.key); m.put("fav", it.fav); m.put("rating", it.rating); }
        } catch (Exception ignored) { }
        return m;
    }

    /** Where `it` can be fetched by `host`: the phone serves its own files; streams go as they are. */
    String[] urlFor(Item it, String host) {
        if (it.remote()) return new String[]{it.path, null};
        String song = Link.the.urlFor(Link.the.publish(new java.io.File(it.path), null, Outputs.mimeFor(it.path)), host, new java.io.File(it.path).getName());
        String art = null;
        try {
            if (it.art != null && it.art.startsWith("http")) art = it.art;
            else {
                byte[] pic = null;
                String mime = "image/jpeg";
                if (it.picLen > 0) { pic = Util.readRange(new java.io.File(it.path), it.picOff, it.picLen); if (it.picMime != null) mime = it.picMime; }
                else if (it.cv != null && new java.io.File(it.cv).isFile()) pic = Util.readAll(new java.io.FileInputStream(it.cv));
                else if (it.artCache != null && new java.io.File(MuzApp.app.cfg, it.artCache).isFile()) pic = Util.readAll(new java.io.FileInputStream(new java.io.File(MuzApp.app.cfg, it.artCache)));
                if (pic != null) art = Link.the.urlFor(Link.the.publish(null, pic, mime), host, "cover.jpg");
            }
        } catch (Exception ignored) { }
        return new String[]{song, art};
    }

    void remoteLoad(int i, final boolean play, final double startAt0) {
        logPlay(remoteItem, remoteListened, false);
        index = i;
        savePos();
        final Item it = queue.get(i);
        double startAt = startAt0;
        if (startAt <= 0 && it.pod && it.resume > 5) startAt = it.resume;
        final double start = startAt;
        remoteItem = it;
        remoteListened = 0;
        remoteLastPos = -1;
        remoteAway = false;
        remoteLoading = play;
        remoteLoadedAt = System.currentTimeMillis();
        snapPos = start;
        snapDur = it.dur;
        snapPlaying = play;
        wantPlay = play;
        misses = 0;
        final Outputs.Output o = out;
        if (play) { castAwake(true); PlayerService.ensure(ctx); }
        outWorker.execute(new Runnable() { @Override public void run() {
            try {
                String[] u = urlFor(it, o.host == null ? "8.8.8.8" : o.host);
                JSONObject meta = metaFor(it);
                if (u[1] != null) meta.put("art", u[1]);
                o.load(u[0], meta, start, play);
                remoteUrl = u[0];
                nextPoll = System.currentTimeMillis() + 500;
                if (o instanceof Outputs.Peer && !it.remote()) sendWave((Outputs.Peer) o, it, u[0]);
            } catch (final Exception e) {
                Log.w(TAG, "couldn't play on " + o.name, e);
                main.post(new Runnable() { @Override public void run() { lost(o, e.getMessage()); } });
            }
        } });
        main.removeCallbacks(ticker);
        main.post(ticker);
        updateSession();
        refreshUi();
    }

    /** The song's waveform for the other device's seek bar (worked out here, where the file is; cached after
     *  the first time). It follows the song a moment later. */
    void sendWave(final Outputs.Peer o, final Item it, final String url) {
        waver.execute(new Runnable() { @Override public void run() {
            try {
                final byte[] w = Media.waveform(ctx.getFilesDir(), it.path);
                if (w == null) return;
                outWorker.execute(new Runnable() { @Override public void run() {
                    if (o != out || remoteItem != it) return;
                    try { o.sendWave(url, android.util.Base64.encodeToString(w, android.util.Base64.NO_WRAP)); } catch (Exception ignored) { }
                } });
            } catch (Exception ignored) { }
        } });
    }

    void remotePlay() {
        final Outputs.Output o = out;
        // it went its own way (or this is the first Play): send the song again, from our place
        if (remoteItem == null) { load(index, true, snapPos); return; }
        snapPlaying = true; wantPlay = true;
        castAwake(true);
        PlayerService.ensure(ctx);
        outWorker.execute(new Runnable() { @Override public void run() {
            try {
                if (o instanceof Outputs.Peer && !((Outputs.Peer) o).playInSession()) {
                    // it isn't playing for us any more (its own music, or it was restarted) and we hadn't heard:
                    // Play takes it back all the same
                    main.post(new Runnable() { @Override public void run() { if (o == out) reclaim(); } });
                }
                else o.play();
            } catch (Exception e) { Log.w(TAG, "play failed", e); }
        } });
        main.removeCallbacks(ticker);
        main.post(ticker);
        updateSession();
        refreshUi();
    }

    void remotePause() {
        final Outputs.Output o = out;
        snapPlaying = false; wantPlay = false;
        castAwake(false);
        outWorker.execute(new Runnable() { @Override public void run() { try { o.pause(); } catch (Exception e) { Log.w(TAG, "pause failed", e); } } });
        savePos();
        updateSession();
        refreshUi();
    }

    synchronized void reclaim() {
        double kept = remoteListened;
        remoteItem = null;                  // (the listen goes on: not logged twice)
        load(index, true, snapPos);
        remoteListened = kept;
    }

    void remoteSeek(final double sec) {
        final Outputs.Output o = out;
        snapPos = sec;
        if (remoteItem == null) { updateSession(); refreshUi(); return; }    // away: the place to start from when it's taken back
        remoteLastPos = -1;
        outWorker.execute(new Runnable() { @Override public void run() { try { o.seek(sec); } catch (Exception e) { Log.w(TAG, "seek failed", e); } } });
        updateSession();
    }

    volatile Double pendingVolume;
    void remoteVolume(double v) {
        boolean first = pendingVolume == null;
        pendingVolume = v;
        if (!first) return;
        final Outputs.Output o = out;
        outWorker.execute(new Runnable() { @Override public void run() {
            Double x = pendingVolume;
            pendingVolume = null;
            try { if (x != null) o.setVolume(x); } catch (Exception e) { Log.w(TAG, "volume failed", e); }
        } });
    }

    /** About once a second: ask the device where it is; move on when the song has ended there. */
    void remoteTick() {
        if ("time".equals(sleepMode) && sleepAt > 0 && System.currentTimeMillis() >= sleepAt) { sleepMode = null; sleepAt = 0; pause(); refreshUi(); return; }
        // the position runs on between checks, but not while the other device is still getting the song: the
        // seek bar and its waveform would run ahead of what you hear there, then jump back
        if (snapPlaying && !remoteLoading) snapPos = Math.min(snapDur > 0 ? snapDur : 1e9, snapPos + tickDelay() / 1000.0);
        if (polling || remoteItem == null || System.currentTimeMillis() < nextPoll) return;
        polling = true;
        nextPoll = System.currentTimeMillis() + (remoteLoading ? 400 : 1000);
        final Outputs.Output o = out;
        outWorker.execute(new Runnable() { @Override public void run() {
            Outputs.Status st = null;
            Exception err = null;
            try { st = o.status(); } catch (Exception e) { err = e; }
            final Outputs.Status s = st;
            final Exception er = err;
            main.post(new Runnable() { @Override public void run() { polled(o, s, er); } });
        } });
    }

    synchronized void polled(Outputs.Output o, Outputs.Status s, Exception err) {
        polling = false;
        if (o != out) return;
        if (s == null) {
            if (++misses >= 4) lost(o, err == null ? "no answer" : err.getMessage());
            return;
        }
        misses = 0;
        if (s.gone) {
            if (System.currentTimeMillis() - remoteLoadedAt < 4000) return;   // it hasn't taken in the song we just sent
            // someone chose their own music there (or its app was restarted)
            remoteAway(o, o.name + " is playing its own music now. Press play to take it back.");
            return;
        }
        if (s.blocked && !remoteToldBlocked) {
            lostMessage = o.name + " can’t start playing while MuZiqMD isn’t open on it (an Android rule). Open MuZiqMD there, or tap play in its notification.";
            notifyPage();
        }
        remoteToldBlocked = s.blocked;
        remoteLoading = Outputs.LOADING.equals(s.state);
        boolean playing = Outputs.PLAYING.equals(s.state) || Outputs.LOADING.equals(s.state);
        if (Outputs.PLAYING.equals(s.state)) {
            if (remoteLastPos >= 0) { double d = s.pos - remoteLastPos; if (d > 0 && d < 5) remoteListened += d; }
            remoteLastPos = s.pos;
        }
        boolean changed = playing != snapPlaying;
        if (!Outputs.LOADING.equals(s.state)) snapPos = s.pos;
        if (s.dur > 0) snapDur = s.dur;
        snapPlaying = playing;
        if (s.ended) { remoteEnded(); return; }
        if (changed) { updateSession(); refreshUi(); }
        PlayerWidgetSeek.tick(ctx);
    }

    void remoteEnded() {
        logPlay(remoteItem, remoteListened, true);
        remoteItem = null;
        remoteListened = 0;
        if ("track".equals(sleepMode) || ("queue".equals(sleepMode) && index + 1 >= queue.size())) { sleepMode = null; remoteStopped(); return; }
        int ni = peekIndex();
        if (ni < 0) { remoteStopped(); return; }
        applyLapIfNeeded();
        ni = skipFinished(ni);
        if (ni < 0) { remoteStopped(); return; }
        load(ni, true, 0);
    }

    void remoteStopped() {
        snapPlaying = false; wantPlay = false; snapPos = 0;
        castAwake(false);
        updateSession();
        refreshUi();
    }

    /** The device we play on went its own way: stop there and keep our place; Play sends the song again
     *  and takes it back (whoever acted last is in charge). */
    synchronized void remoteAway(Outputs.Output o, String why) {
        if (o != out || remoteItem == null) return;
        logPlay(remoteItem, remoteListened, false);
        remoteItem = null;
        remoteListened = 0;
        remoteAway = true;
        remoteLoading = false;
        snapPlaying = false; wantPlay = false;
        castAwake(false);
        lostMessage = why;
        updateSession();
        refreshUi();
    }

    void lost(Outputs.Output o, String why) {
        if (o != out) return;
        Crash.log("lost " + o.name + ": " + why);
        lostMessage = "Lost touch with " + o.name + ", so the music came back to this phone";
        setOutput(null);
    }
    volatile String lostMessage;

    /** The device we play on asked for something: skip (its own buttons), or it's playing its own music now ("left"). */
    void remoteRequest(final String cmd, final String fromId) { remoteRequest(cmd, fromId, null); }

    /** A like or rating given on the device we play on, for the song playing there: it's ours, so it's saved here. */
    void remoteMark(JSONObject a) {
        Item it = remoteItem;
        if (a == null || it == null || it.key == null || !it.key.equals(a.optString("key"))) return;
        try {
            JSONObject e = new JSONObject();
            boolean fav = "fav".equals(a.optString("kind"));
            e.put("type", fav ? "fav" : "rate");
            e.put("k", it.key);
            if (fav) { e.put("v", a.optBoolean("v")); it.fav = a.optBoolean("v"); }
            else { e.put("v", a.optDouble("v", 0)); it.rating = a.optDouble("v", 0); }
            e.put("ts", System.currentTimeMillis());
            MuzApp.app.events.append(e);       // (the page picks it up: "events" goes up)
        } catch (Exception ex) {
            Log.w(TAG, "couldn't save a like from the other device", ex);
        }
    }

    /** A like or rating changed on this phone (or came in with a sync): keep the queue's copy right, and show
     *  it on the device we play on if it's the song playing there. */
    void marksChanged(JSONObject a) {
        String k = a.optString("k");
        if (k.isEmpty()) return;
        boolean fav = a.optBoolean("fav", false);
        double rating = a.optDouble("rating", 0);
        for (Item it : queue) if (k.equals(it.key)) { it.fav = fav; it.rating = rating; }
        final Outputs.Output o = out;
        final Item it = remoteItem;
        final String url = remoteUrl;
        if (!(o instanceof Outputs.Peer) || it == null || url == null || !k.equals(it.key)) return;
        final JSONObject m = new JSONObject();
        try { m.put("url", url); m.put("key", k); m.put("fav", fav); m.put("rating", rating); } catch (Exception ignored) { }
        outWorker.execute(new Runnable() { @Override public void run() {
            try { ((Outputs.Peer) o).sendMarks(m); } catch (Exception ignored) { }
        } });
    }

    /** You liked or rated the song another device plays through this phone: it's that device's song, so it goes there. */
    void guestMark(JSONObject a) {
        JSONObject g = guest, gm = guestMarks;
        if (g == null || gm == null || gm.optString("key").isEmpty()) return;
        try {
            String kind = a.optString("kind");
            if ("fav".equals(kind)) gm.put("fav", a.optBoolean("v"));
            else gm.put("rating", a.optDouble("v", 0));
            JSONObject arg = new JSONObject();
            arg.put("key", gm.optString("key")); arg.put("kind", kind);
            arg.put("v", "fav".equals(kind) ? a.optBoolean("v") : (Object) a.optDouble("v", 0));
            Link.the.tell(g, "mark", arg);
        } catch (Exception e) {
            Log.w(TAG, "couldn't send a like to the other device", e);
        }
    }

    void remoteRequest(final String cmd, final String fromId, final Object arg) {
        main.post(new Runnable() { @Override public void run() {
            Outputs.Output o = out;
            if (o == null || !o.id.equals("dev:" + fromId)) return;
            if ("left".equals(cmd)) remoteAway(o, o.name + " is playing its own music now. Press play to take it back.");
            else if ("mark".equals(cmd)) remoteMark(arg instanceof JSONObject ? (JSONObject) arg : null);
            else if ("next".equals(cmd)) next();
            else if ("prev".equals(cmd)) prev();
            notifyPage();
        } });
    }

    // ---------------- this phone as another device's speaker ----------------
    void guestPlay(final JSONObject data, final JSONObject from) {
        main.post(new Runnable() { @Override public void run() { guestPlayNow(data, from); notifyPage(); } });
    }

    synchronized void guestPlayNow(JSONObject data, JSONObject from) {
        // stay in the foreground through the handover (pausing your own music would leave it, and Android
        // won't let a background app back in)
        holdForeground = true;
        try {
            if (out != null) setOutput(null);
            JSONObject meta = data.optJSONObject("meta");
            if (meta == null) meta = new JSONObject();
            if (guest == null) {
                savedQueue = queue;
                savedIndex = index;
                savedPos = snapPos;
                if (snapPlaying) pause();
            }
            guestSeen = System.currentTimeMillis();
            guestWave = null; guestWaveUrl = null;
            JSONObject gm = new JSONObject();
            gm.put("key", meta.optString("key", "")); gm.put("fav", meta.optBoolean("fav", false)); gm.put("rating", meta.optDouble("rating", 0));
            guestMarks = gm;
            main.removeCallbacks(guestWatch);
            main.postDelayed(guestWatch, 5000);
            JSONObject g = new JSONObject();
            g.put("id", from.optString("id")); g.put("name", from.optString("name"));
            g.put("title", meta.optString("title")); g.put("artist", meta.optString("artist")); g.put("album", meta.optString("album"));
            g.put("art", meta.optString("art")); g.put("dur", meta.optDouble("dur", 0));
            Item it = new Item();
            it.path = data.getString("url");
            it.key = null;
            it.title = meta.optString("title", "A song");
            it.artist = meta.optString("artist", "");
            it.album = meta.optString("album", "");
            it.albumKey = "guest|" + from.optString("id");
            it.dur = meta.optDouble("dur", 0);
            it.art = meta.has("art") ? meta.getString("art") : null;
            guest = g;
            guestEnded = false;
            List<Item> q = new ArrayList<>();
            q.add(it);
            queue = q;
            version++;                        // the page takes this one-song queue and shows it
            load(0, data.optBoolean("play", true), data.optDouble("start", 0));
        } catch (Exception e) {
            Log.w(TAG, "couldn't play for another device", e);
        } finally {
            holdForeground = false;
        }
    }

    /** The device we play for went quiet (closed, asleep, off the network): once nothing plays any more,
     *  stop waiting for it and give you your own music back (paused). Playing on keeps the foreground,
     *  so this is what lets it go. */
    final Runnable guestWatch = new Runnable() { @Override public void run() {
        JSONObject g = guest;
        if (g == null) return;
        boolean quiet = System.currentTimeMillis() - guestSeen > GUEST_QUIET_MS;
        boolean busy = (snapPlaying || wantPlay) && !guestEnded;
        if (quiet && !busy) {
            Crash.log("the device playing here went quiet: back to your own music");
            guestEnd();
            lostMessage = g.optString("name", "The other device") + " stopped answering, so your own music is back";
            notifyPage();
            return;
        }
        main.postDelayed(this, 5000);
    } };

    /** You stopped being the other device's speaker (your own music, or the notification swiped away): it's
     *  told at once, so it stops there too and keeps its place instead of waiting for us. */
    synchronized void guestLeave(boolean restore) {
        JSONObject g = guest;
        if (g == null) return;
        Link.the.tell(g, "left");
        if (restore) { guestEnd(); return; }
        guest = null;
        savedQueue = null;
        guestWave = null; guestWaveUrl = null;
        main.removeCallbacks(guestWatch);
    }

    /** The waveform the device we play for sent, if `path` is its song. */
    String guestWaveFor(String path) {
        String w = guestWave, u = guestWaveUrl;
        return w != null && guest != null && path != null && path.equals(u) ? w : null;
    }

    void guestCmd(final String cmd, final Object arg, final String fromId) {
        main.post(new Runnable() { @Override public void run() {
            JSONObject g = guest;
            if (g == null || !g.optString("id").equals(fromId)) return;
            guestSeen = System.currentTimeMillis();
            if ("marks".equals(cmd)) {               // its like / rating for the song changed there
                JSONObject a = arg instanceof JSONObject ? (JSONObject) arg : null;
                Item it = current();
                JSONObject gm = guestMarks;
                if (a != null && it != null && gm != null && it.path.equals(a.optString("url"))) {
                    try { gm.put("fav", a.optBoolean("fav", false)); gm.put("rating", a.optDouble("rating", 0)); } catch (Exception ignored) { }
                    version++;                        // the page takes the queue again, with them
                    notifyPage();
                }
                return;
            }
            if ("wave".equals(cmd)) {
                JSONObject a = arg instanceof JSONObject ? (JSONObject) arg : null;
                Item it = current();
                if (a != null && it != null && it.path.equals(a.optString("url")) && !a.optString("peaks").isEmpty()) {
                    guestWaveUrl = it.path;
                    guestWave = a.optString("peaks");
                    guestWaves++;
                    notifyPage();
                }
                return;
            }
            double x = 0;
            try { x = arg == null ? 0 : Double.parseDouble(String.valueOf(arg)); } catch (Exception ignored) { }
            switch (cmd) {
                case "play": play(); break;
                case "pause": pause(); break;
                case "seek": seek(x); break;
                case "volume": volume = (float) Math.max(0, Math.min(1, x)); gains(); break;
                case "stop": guestEnd(); break;
                default: break;
            }
            notifyPage();
        } });
    }

    JSONObject guestState(String fromId) {
        JSONObject o = new JSONObject();
        try {
            JSONObject g = guest;
            if (g == null || !g.optString("id").equals(fromId)) { o.put("state", "stopped"); o.put("session", false); return o; }
            guestSeen = System.currentTimeMillis();
            o.put("blocked", playBlocked);
            boolean loading = wantPlay && cur != null && !cur.prepared;
            // "loading" while the song is still coming over the network: the other device's seek bar waits for it
            o.put("state", snapPlaying ? "playing" : loading ? "loading" : (cur == null ? "stopped" : "paused"));
            o.put("pos", snapPos);
            o.put("dur", snapDur);
            o.put("ended", guestEnded);
            o.put("session", true);
        } catch (Exception ignored) { }
        return o;
    }

    /** No longer the other device's speaker: your own queue comes back, paused where it was. */
    synchronized void guestEnd() {
        if (guest == null) return;
        guest = null;
        guestWave = null; guestWaveUrl = null;
        main.removeCallbacks(guestWatch);
        if (cur != null) { try { if (cur.prepared && cur.mp.isPlaying()) cur.mp.pause(); } catch (Exception ignored) { } }
        dropNext();
        release(cur);
        cur = null;
        snapPlaying = false; wantPlay = false;
        List<Item> q = savedQueue;
        savedQueue = null;
        queue = q == null ? new ArrayList<Item>() : q;
        index = Math.min(savedIndex, queue.size() - 1);
        snapPos = savedPos;
        Item it = current();
        snapDur = it == null ? 0 : it.dur;
        version++;
        updateSession();
        refreshUi();
    }

    /** History came in from another device (a sync to this phone): the page reloads it. */
    void notifyEvents() { notifyPage(); }

    // ---------------- session / notification / widget ----------------
    Item current() { return index >= 0 && index < queue.size() ? queue.get(index) : null; }

    void updateSession() {
        Item it = current();
        if (it == null) return;
        MediaMetadata.Builder mb = new MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, it.title)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, it.artist)
                .putString(MediaMetadata.METADATA_KEY_ALBUM, it.album)
                .putLong(MediaMetadata.METADATA_KEY_DURATION, (long) (snapDur * 1000));
        android.graphics.Bitmap art = PlayerService.art(it);
        if (art != null) mb.putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, art);
        session.setMetadata(mb.build());
        long actions = PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE | PlaybackState.ACTION_PLAY_PAUSE
                | PlaybackState.ACTION_SKIP_TO_NEXT | PlaybackState.ACTION_SKIP_TO_PREVIOUS | PlaybackState.ACTION_SEEK_TO | PlaybackState.ACTION_STOP;
        session.setPlaybackState(new PlaybackState.Builder().setActions(actions)
                .setState(snapPlaying ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED, (long) (snapPos * 1000), snapPlaying ? (it.pod ? speed : 1f) : 0f)
                .build());
    }

    void refreshUi() {
        if (voiceOn || voice.running()) voiceSync();
        PlayerService s = PlayerService.instance;
        if (s != null) s.update();
        PlayerWidget.updateAll(ctx);
        PlayerWidgetSeek.updateAll(ctx);
        notifyPage();
    }

    /** Tell the open app (if it's on screen) that the state changed. */
    void notifyPage() {
        MainActivity a = MainActivity.shown;
        if (a != null) a.playerChanged();
    }

    // ---------------- snapshots for the UI (any thread) ----------------
    String stateJson() {
        StringBuilder sb = new StringBuilder("{");
        sb.append("\"playing\":").append(snapPlaying || (wantPlay && cur != null && !cur.prepared));
        sb.append(",\"pos\":").append(snapPos);
        sb.append(",\"dur\":").append(snapDur);
        sb.append(",\"index\":").append(index);
        sb.append(",\"version\":").append(version);
        sb.append(",\"events\":").append(MuzApp.app.events.appended);
        sb.append(",\"sleepMode\":").append(sleepMode == null ? "null" : JSONObject.quote(sleepMode));
        sb.append(",\"sleepAt\":").append(sleepAt);
        sb.append(",\"eqBands\":").append(eq == null ? 0 : eq.getNumberOfBands());
        Outputs.Output o = out;
        JSONObject od = o == null ? null : o.describe();
        if (od != null && remoteAway) { try { od.put("away", true); } catch (Exception ignored) { } }
        sb.append(",\"output\":").append(od == null ? "null" : od.toString());
        sb.append(",\"gw\":").append(guestWaves);
        JSONObject g = guest;
        sb.append(",\"guest\":").append(g == null ? "null" : g.toString());
        String n = lostMessage;
        if (n != null) { lostMessage = null; sb.append(",\"notice\":").append(JSONObject.quote(n)); }
        return sb.append('}').toString();
    }

    synchronized String queueJson() {
        try {
            JSONObject o = new JSONObject();
            JSONArray a = new JSONArray(), full = new JSONArray();
            for (Item it : queue) {
                a.put(it.path);
                // everything the interface needs to show an item it can't find in the library
                // (a podcast episode started from the widget before the app was opened, say)
                JSONObject f = new JSONObject();
                f.put("p", it.path);
                f.put("k", it.key);
                JSONObject gm = guestMarks;
                if (it.key == null && guest != null && it.remote() && gm != null) {
                    // the song another device plays through this phone: likes and ratings on it go to that device
                    f.put("k", "guest|" + it.path);
                    f.put("gm", gm);
                }
                f.put("title", it.title);
                f.put("artist", it.artist);
                f.put("album", it.album);
                f.put("ak", it.albumKey);
                f.put("dur", it.dur);
                f.put("pod", it.pod);
                if (it.art != null) f.put("art", it.art);
                if (it.artCache != null) f.put("artCache", it.artCache);
                if (it.cv != null) f.put("cv", it.cv);
                if (it.meta != null) f.put("m", it.meta);
                full.put(f);
            }
            o.put("items", a);
            o.put("full", full);
            o.put("index", index);
            o.put("shuffle", shuffle);
            o.put("repeat", repeat);
            return o.toString();
        } catch (Exception e) {
            return "{}";
        }
    }
}
