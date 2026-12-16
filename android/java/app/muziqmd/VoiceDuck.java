package app.muziqmd;

import android.content.pm.PackageManager;
import android.media.AudioDeviceCallback;
import android.media.AudioDeviceInfo;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;

/** Lowering the music when someone talks to you: the microphone, measured, never recorded.
 *
 *  While music plays (or while Settings shows the level), the microphone is read 64 ms at a time and one
 *  number is taken from each piece: how loud the voice frequencies (250-3,500 Hz) are. The sound itself is
 *  thrown away at once; nothing is saved or sent anywhere. The same rules as the desktop app
 *  (desktop/muziqmd/audio/voice.py): a voice counts when, at least three times in half a second, it is
 *  louder than the line set in Settings, clearly louder than the room's steady background, and clearly
 *  louder than this app's own music coming back through the microphone when it plays on the speaker
 *  (learnt while nobody talks; with headphones the microphone hears none of it). */
final class VoiceDuck {
    static final String TAG = "MuZiqMD.voice";
    static final int RATE = 16000, N = 1024;              // 64 ms a piece
    static final double LOW = 250, HIGH = 3500, HOLD_MS = 1600, ABOVE_FLOOR = 9, ABOVE_MUSIC = 8;

    /** How loud this app's own music is right now (dB, about the same scale), or NaN when it isn't playing. */
    interface Own { double db(); }

    /** Told when talking starts or stops. */
    interface Change { void talking(boolean on); }

    final Detector det = new Detector();
    final Own own;
    final Change change;
    volatile boolean wanted;       // listening is wanted now (the setting is on and music plays, or Settings shows the level)
    volatile String status = "";
    volatile boolean silenced;     // Android isn't letting this app hear the microphone right now
    volatile boolean restart;      // a microphone was plugged in or out: start again on the one Android uses now
    Thread thread;
    AudioDeviceCallback devices;
    boolean lastTalking;

    VoiceDuck(Own own, Change change) { this.own = own; this.change = change; }

    boolean running() { return thread != null; }

    static boolean allowed() {
        return MuzApp.app.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
    }

    synchronized void listen(boolean on) {
        wanted = on;
        if (on && thread == null) {
            if (!allowed()) { status = "MuZiqMD may not use the microphone (Android settings, Apps, MuZiqMD, Permissions)"; return; }
            final Thread t = new Thread(new Runnable() { @Override public void run() { loop(Thread.currentThread()); } }, "muziqmd-voice");
            thread = t;
            watchDevices(true);
            t.start();
        } else if (!on && thread != null) {
            thread.interrupt();
            thread = null;
            watchDevices(false);
        }
    }

    /** A headset (or another microphone) plugged in or out: the recording follows the microphone Android
     *  picks then, without having to turn the setting off and on. */
    void watchDevices(boolean on) {
        if (Build.VERSION.SDK_INT < 23) return;
        AudioManager am = MuzApp.app.getSystemService(AudioManager.class);
        if (am == null) return;
        try {
            if (on && devices == null) {
                // (it first reports the devices that are already there: not a change)
                final long since = android.os.SystemClock.uptimeMillis() + 1500;
                devices = new AudioDeviceCallback() {
                    @Override public void onAudioDevicesAdded(AudioDeviceInfo[] added) {
                        if (android.os.SystemClock.uptimeMillis() > since && anyInput(added)) restart = true;
                    }
                    @Override public void onAudioDevicesRemoved(AudioDeviceInfo[] removed) { if (anyInput(removed)) restart = true; }
                };
                am.registerAudioDeviceCallback(devices, new Handler(Looper.getMainLooper()));
            } else if (!on && devices != null) {
                am.unregisterAudioDeviceCallback(devices);
                devices = null;
            }
        } catch (RuntimeException e) {
            Log.w(TAG, "can't follow microphones being plugged in", e);
        }
    }

    static boolean anyInput(AudioDeviceInfo[] ds) {
        if (ds == null) return false;
        for (AudioDeviceInfo d : ds) if (d.isSource()) return true;
        return false;
    }

    void loop(Thread me) {
        try {
            // listen until a microphone is plugged in or out (or the one in use stops answering), then start
            // again on the microphone Android uses now
            boolean first = true;
            while (thread == me && !me.isInterrupted()) {
                if (!first) Thread.sleep(400);       // (let the new microphone settle)
                first = false;
                restart = false;
                if (!listenOnce(me)) Thread.sleep(2000);   // couldn't open it: try again in a moment
            }
        } catch (InterruptedException ignored) {
        } finally {
            synchronized (this) { if (thread == me) thread = null; }
            if (lastTalking) { lastTalking = false; change.talking(false); }
        }
    }

    /** One stretch of listening. False when the microphone couldn't be opened. */
    boolean listenOnce(Thread me) throws InterruptedException {
        AudioRecord rec = null;
        try {
            int min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
            // VOICE_RECOGNITION: no automatic gain on the microphone (Android requires that of it), so the
            // levels mean the same thing from one moment to the next
            rec = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT, Math.max(min, N * 4));
            if (rec.getState() != AudioRecord.STATE_INITIALIZED) { status = "The microphone couldn’t be opened"; return false; }
            rec.startRecording();
            status = "Listening for voices" + through(rec);
            short[] buf = new short[N];
            float[] x = new float[N];
            int quiet = 0, errors = 0;
            while (thread == me && !me.isInterrupted() && !restart) {
                int got = 0;
                while (got < N && thread == me && !restart) {
                    int r = rec.read(buf, got, N - got);
                    if (r <= 0) {
                        // an error (the microphone went away): after a second of them, start again
                        if (r < 0 && ++errors > 50) { restart = true; break; }
                        Thread.sleep(20);
                        continue;
                    }
                    errors = 0;
                    got += r;
                }
                if (thread != me || restart) break;
                boolean any = false;
                for (int i = 0; i < N; i++) { x[i] = buf[i] / 32768f; if (buf[i] != 0) any = true; }
                // all zeros for a second: Android has silenced this app's microphone (it's in the background
                // without being allowed to listen, or a call has the microphone)
                quiet = any ? 0 : quiet + 1;
                boolean nowSilenced = quiet > 15;
                if (nowSilenced != silenced) {
                    silenced = nowSilenced;
                    status = silenced ? "Android has paused the microphone for MuZiqMD (a call, or the app was in the background when the music started; open MuZiqMD once)" : "Listening for voices";
                }
                boolean talking = det.feed(bandDb(x, RATE), own.db(), System.currentTimeMillis());
                if (talking != lastTalking) { lastTalking = talking; change.talking(talking); }
            }
            return true;
        } catch (InterruptedException e) {
            throw e;
        } catch (Throwable t) {
            Log.w(TAG, "listening stopped", t);
            status = "The microphone stopped (" + t.getMessage() + ")";
            return false;
        } finally {
            if (rec != null) { try { rec.stop(); } catch (Throwable ignored) { } rec.release(); }
        }
    }

    static String through(AudioRecord rec) {
        if (Build.VERSION.SDK_INT < 24) return "";
        try {
            AudioDeviceInfo d = rec.getRoutedDevice();
            CharSequence n = d == null ? null : d.getProductName();
            return n == null || n.length() == 0 ? "" : " through " + n;
        } catch (RuntimeException e) { return ""; }
    }

    // ---------------- the measurement ----------------
    static float[] window;

    /** Loudness (dB, RMS; a full-scale sine is -3 dB) of x in the voice band. */
    static double bandDb(float[] x, int rate) {
        int n = x.length;
        if (window == null || window.length != n) {
            float[] w = new float[n];
            for (int i = 0; i < n; i++) w[i] = (float) (0.5 - 0.5 * Math.cos(2 * Math.PI * i / (n - 1)));
            window = w;
        }
        double[] re = new double[n], im = new double[n];
        double wsum = 0;
        for (int i = 0; i < n; i++) { re[i] = x[i] * window[i]; wsum += window[i] * window[i]; }
        fft(re, im);
        int k0 = Math.max(1, (int) (LOW * n / rate)), k1 = Math.min(n / 2, (int) (HIGH * n / rate));
        double p = 0;
        for (int k = k0; k <= k1; k++) p += re[k] * re[k] + im[k] * im[k];
        p = 2 * p / (n * wsum);
        return 10 * Math.log10(p + 1e-12);
    }

    /** In-place radix-2 FFT (n a power of two). */
    static void fft(double[] re, double[] im) {
        int n = re.length;
        for (int i = 1, j = 0; i < n; i++) {
            int bit = n >> 1;
            for (; (j & bit) != 0; bit >>= 1) j ^= bit;
            j ^= bit;
            if (i < j) { double t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
        }
        for (int len = 2; len <= n; len <<= 1) {
            double ang = -2 * Math.PI / len, wr = Math.cos(ang), wi = Math.sin(ang);
            for (int i = 0; i < n; i += len) {
                double cr = 1, ci = 0;
                for (int k = 0; k < len / 2; k++) {
                    int a = i + k, b = a + len / 2;
                    double xr = re[b] * cr - im[b] * ci, xi = re[b] * ci + im[b] * cr;
                    re[b] = re[a] - xr; im[b] = im[a] - xi;
                    re[a] += xr; im[a] += xi;
                    double t = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = t;
                }
            }
        }
    }

    /** Fed one level a piece; says whether someone is talking. (desktop: voice.Detector) */
    static final class Detector {
        volatile double threshold = -45;
        volatile double level = -120;
        double floor = Double.NaN, bleed = Double.NaN;
        int learnt;
        final boolean[] recent = new boolean[8];
        int ri;
        double lastVoice = -1e12;

        synchronized boolean feed(double mic, double ownDb, double nowMs) {
            level = mic;
            if (Double.isNaN(floor)) floor = mic;
            else if (mic < floor) floor += (mic - floor) * 0.3;
            else floor += Math.min(mic - floor, 0.05);
            boolean music = !Double.isNaN(ownDb) && ownDb > -60;
            if (music && learnt < 15) {
                double d = mic - ownDb;
                bleed = Double.isNaN(bleed) ? d : bleed + (d - bleed) * 0.3;
                learnt++;
                push(false);
                return talking(nowMs);
            }
            double predicted = music && !Double.isNaN(bleed) ? ownDb + bleed : -1e9;
            boolean voice = mic > threshold && mic > floor + ABOVE_FLOOR && mic > predicted + ABOVE_MUSIC;
            if (music && !voice && mic < predicted + 3) {
                double d = mic - ownDb;
                bleed = Double.isNaN(bleed) ? d : bleed + (d - bleed) * 0.05;
                learnt++;
            } else if (music && !voice && !talking(nowMs) && mic < predicted + ABOVE_MUSIC) {
                bleed += Math.min(0.05, mic - predicted);
            }
            push(voice);
            int c = 0;
            for (boolean b : recent) if (b) c++;
            if (c >= 3) lastVoice = nowMs;
            return talking(nowMs);
        }

        void push(boolean v) { recent[ri] = v; ri = (ri + 1) % recent.length; }

        boolean talking(double nowMs) { return nowMs - lastVoice < HOLD_MS; }

        /** For the meter in Settings. */
        synchronized boolean talkingNow() { return talking(System.currentTimeMillis()); }
    }
}
