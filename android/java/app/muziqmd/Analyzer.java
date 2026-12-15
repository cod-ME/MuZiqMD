package app.muziqmd;

import android.media.AudioFormat;
import android.media.MediaCodec;
import android.media.MediaExtractor;
import android.media.MediaFormat;

import org.json.JSONArray;
import org.json.JSONObject;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.Arrays;

/**
 * Listens to a song: tempo (BPM), musical key, a 12-note "melody fingerprint" (chroma),
 * loudness and brightness — the same method as the desktop app (core/analysis.py), so the
 * numbers agree whichever device worked them out. Decodes 75 s from the middle of the song.
 */
final class Analyzer {
    static final int SR = 22050, N = 2048, HOP = 512;
    static final String[] NAMES = {"C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"};
    static final double[] MAJOR = {6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88};
    static final double[] MINOR = {6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17};
    static final int[] CAM_MAJ = {8, 3, 10, 5, 12, 7, 2, 9, 4, 11, 6, 1};   // by root note C..B
    static final int[] CAM_MIN = {5, 12, 7, 2, 9, 4, 11, 6, 1, 8, 3, 10};

    static JSONObject analyze(String path) throws Exception {
        float[] x = decode(path, 75);
        if (x.length < SR * 3) throw new IllegalStateException("too short");
        int frames = 1 + (x.length - N) / HOP;
        int bins = N / 2 + 1;
        float[][] mag = new float[frames][bins];
        double[] win = new double[N];
        for (int i = 0; i < N; i++) win[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / (N - 1));
        double[] re = new double[N], im = new double[N];
        for (int f = 0; f < frames; f++) {
            int o = f * HOP;
            for (int i = 0; i < N; i++) { re[i] = x[o + i] * win[i]; im[i] = 0; }
            fft(re, im);
            for (int k = 0; k < bins; k++) mag[f][k] = (float) Math.hypot(re[k], im[k]);
        }
        double[] chroma = chroma(mag);
        String[] key = key(chroma);
        double rms = 0;
        for (float v : x) rms += v * v;
        rms = Math.sqrt(rms / x.length);
        double[] cents = new double[frames];
        for (int f = 0; f < frames; f++) {
            double tot = 0, w = 0;
            for (int k = 0; k < bins; k++) { tot += mag[f][k]; w += mag[f][k] * k * (double) SR / N; }
            cents[f] = tot > 1e-9 ? w / tot : 0;
        }
        Arrays.sort(cents);
        JSONObject r = new JSONObject();
        r.put("bpm", tempo(mag));
        r.put("key", key[0]);
        r.put("camelot", key[1]);
        JSONArray ch = new JSONArray();
        for (double v : chroma) ch.put(Math.round(v * 10000) / 10000.0);
        r.put("chroma", ch);
        r.put("loud", Math.round(20 * Math.log10(Math.max(rms, 1e-6)) * 10) / 10.0);
        r.put("bright", Math.round(cents[frames / 2]));
        return r;
    }

    // ---- decoding to mono float at 22.05 kHz ----
    static float[] decode(String path, double seconds) throws Exception {
        MediaExtractor ex = new MediaExtractor();
        MediaCodec dec = null;
        try {
            ex.setDataSource(path);
            int track = -1;
            MediaFormat fmt = null;
            for (int i = 0; i < ex.getTrackCount(); i++) {
                MediaFormat f = ex.getTrackFormat(i);
                String mime = f.getString(MediaFormat.KEY_MIME);
                if (mime != null && mime.startsWith("audio/")) { track = i; fmt = f; break; }
            }
            if (track < 0) throw new IllegalStateException("no audio");
            ex.selectTrack(track);
            long durUs = fmt.containsKey(MediaFormat.KEY_DURATION) ? fmt.getLong(MediaFormat.KEY_DURATION) : 0;
            double dur = durUs / 1e6;
            if (dur > seconds + 20) ex.seekTo((long) ((dur / 2 - seconds / 2) * 1e6), MediaExtractor.SEEK_TO_PREVIOUS_SYNC);
            dec = MediaCodec.createDecoderByType(fmt.getString(MediaFormat.KEY_MIME));
            dec.configure(fmt, null, null, 0);
            dec.start();
            int rate = fmt.getInteger(MediaFormat.KEY_SAMPLE_RATE);
            int channels = fmt.getInteger(MediaFormat.KEY_CHANNEL_COUNT);
            boolean isFloat = false;
            float[] out = new float[(int) (seconds * SR) + SR];
            int n = 0, need = (int) (seconds * SR);
            double step = rate / (double) SR, acc = 0, sum = 0;
            int cnt = 0;
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            boolean inDone = false, outDone = false;
            long guard = System.currentTimeMillis() + 30000;
            while (!outDone && n < need && System.currentTimeMillis() < guard) {
                if (!inDone) {
                    int ii = dec.dequeueInputBuffer(5000);
                    if (ii >= 0) {
                        ByteBuffer b = dec.getInputBuffer(ii);
                        int sz = ex.readSampleData(b, 0);
                        if (sz < 0) { dec.queueInputBuffer(ii, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM); inDone = true; }
                        else { dec.queueInputBuffer(ii, 0, sz, ex.getSampleTime(), 0); ex.advance(); }
                    }
                }
                int oi = dec.dequeueOutputBuffer(info, 5000);
                if (oi == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    MediaFormat of = dec.getOutputFormat();
                    rate = of.getInteger(MediaFormat.KEY_SAMPLE_RATE);
                    channels = of.getInteger(MediaFormat.KEY_CHANNEL_COUNT);
                    isFloat = of.containsKey(MediaFormat.KEY_PCM_ENCODING) && of.getInteger(MediaFormat.KEY_PCM_ENCODING) == AudioFormat.ENCODING_PCM_FLOAT;
                    step = rate / (double) SR;
                } else if (oi >= 0) {
                    ByteBuffer b = dec.getOutputBuffer(oi);
                    b.position(info.offset);
                    b.limit(info.offset + info.size);
                    b.order(ByteOrder.nativeOrder());
                    int frames = info.size / ((isFloat ? 4 : 2) * channels);
                    for (int f = 0; f < frames && n < need; f++) {
                        double m = 0;
                        for (int c = 0; c < channels; c++) m += isFloat ? b.getFloat() : b.getShort() / 32768.0;
                        m /= channels;
                        // average down to 22.05 kHz
                        sum += m; cnt++; acc += 1;
                        if (acc >= step) { out[n++] = (float) (sum / cnt); sum = 0; cnt = 0; acc -= step; }
                    }
                    dec.releaseOutputBuffer(oi, false);
                    if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) outDone = true;
                }
            }
            return Arrays.copyOf(out, n);
        } finally {
            if (dec != null) { try { dec.stop(); } catch (Exception ignored) { } dec.release(); }
            ex.release();
        }
    }

    // ---- in-place radix-2 FFT ----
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

    // ---- tempo: autocorrelation of spectral flux, gentle preference for 80–160 BPM ----
    static int tempo(float[][] mag) {
        int F = mag.length;
        if (F < 64) return 0;
        double[] flux = new double[F - 1];
        for (int f = 1; f < F; f++) {
            double s = 0;
            for (int k = 0; k < mag[f].length; k++) {
                double d = Math.log1p(mag[f][k] * 1000) - Math.log1p(mag[f - 1][k] * 1000);
                if (d > 0) s += d;
            }
            flux[f - 1] = s;
        }
        double[] hp = new double[flux.length];
        for (int i = 0; i < flux.length; i++) {
            double m = 0; int c = 0;
            for (int j = Math.max(0, i - 8); j < Math.min(flux.length, i + 8); j++) { m += flux[j]; c++; }
            hp[i] = Math.max(0, flux[i] - m / c);
        }
        double fps = SR / (double) HOP;
        int L = hp.length;
        int minLag = (int) Math.floor(60 * fps / 200), maxLag = (int) Math.ceil(60 * fps / 60);
        double[] ac = new double[Math.min(L, maxLag * 2 + 2)];
        for (int lag = 1; lag < ac.length; lag++) {
            double s = 0;
            for (int i = 0; i + lag < L; i++) s += hp[i] * hp[i + lag];
            ac[lag] = s;
        }
        double best = -1; int bestLag = 0;
        for (int lag = Math.max(1, minLag); lag <= Math.min(maxLag, ac.length - 1); lag++) {
            double bpm = 60 * fps / lag;
            if (bpm < 60 || bpm > 200) continue;
            double prior = Math.exp(-0.5 * Math.pow(Math.log(bpm / 120.0) / Math.log(2) / 0.9, 2));
            int l2 = Math.min(lag * 2, ac.length - 1);
            double sc = (ac[lag] + 0.5 * ac[l2]) * prior;
            if (sc > best) { best = sc; bestLag = lag; }
        }
        if (bestLag == 0) return 0;
        double lag = bestLag;
        if (bestLag >= 1 && bestLag < ac.length - 1) {
            double a = ac[bestLag - 1], b = ac[bestLag], c = ac[bestLag + 1], den = a - 2 * b + c;
            if (den != 0) lag += Math.max(-0.5, Math.min(0.5, (a - c) / (2 * den)));
        }
        return (int) Math.round(60 * fps / lag);
    }

    static double[] chroma(float[][] mag) {
        double[] ch = new double[12];
        int bins = mag[0].length;
        int[] pc = new int[bins];
        for (int k = 0; k < bins; k++) {
            double f = k * (double) SR / N;
            pc[k] = (f >= 55 && f <= 4200) ? (int) (((Math.round(12 * Math.log(f / 440.0) / Math.log(2)) + 9) % 12 + 12) % 12) : -1;
        }
        for (float[] fr : mag) for (int k = 0; k < bins; k++) if (pc[k] >= 0) ch[pc[k]] += (double) fr[k] * fr[k];
        double s = 0;
        for (double v : ch) s += v;
        if (s > 0) for (int i = 0; i < 12; i++) ch[i] /= s;
        return ch;
    }

    static String[] key(double[] ch) {
        double best = -2; int root = 0; boolean minor = false;
        for (int i = 0; i < 12; i++) {
            for (int m = 0; m < 2; m++) {
                double[] prof = m == 0 ? MAJOR : MINOR;
                double[] rot = new double[12];
                for (int j = 0; j < 12; j++) rot[(j + i) % 12] = prof[j];
                double r = corr(ch, rot);
                if (r > best) { best = r; root = i; minor = m == 1; }
            }
        }
        String name = NAMES[root] + (minor ? " minor" : " major");
        String cam = (minor ? CAM_MIN[root] : CAM_MAJ[root]) + (minor ? "A" : "B");
        return new String[]{name, cam};
    }

    static double corr(double[] a, double[] b) {
        double ma = 0, mb = 0;
        for (int i = 0; i < 12; i++) { ma += a[i]; mb += b[i]; }
        ma /= 12; mb /= 12;
        double s = 0, sa = 0, sb = 0;
        for (int i = 0; i < 12; i++) { s += (a[i] - ma) * (b[i] - mb); sa += (a[i] - ma) * (a[i] - ma); sb += (b[i] - mb) * (b[i] - mb); }
        return sa > 0 && sb > 0 ? s / Math.sqrt(sa * sb) : 0;
    }
}
