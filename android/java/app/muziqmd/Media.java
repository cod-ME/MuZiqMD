package app.muziqmd;

import android.graphics.Bitmap;
import android.media.AudioFormat;
import android.media.MediaCodec;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.MediaMetadataRetriever;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.security.MessageDigest;
import java.util.Arrays;

/** Things worked out from a media file: the whole song's waveform (for the seek bar) and a
 *  picture for videos (the embedded cover, else a frame from 10% in). Both are cached in the
 *  app's files so each file is only read once. */
final class Media {
    static final int BINS = 1000;

    static String hash(String path, File f) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-1");
            md.update((path + "|" + f.length() + "|" + f.lastModified()).getBytes("UTF-8"));
            StringBuilder sb = new StringBuilder();
            for (byte b : md.digest()) sb.append(String.format("%02x", b));
            return sb.substring(0, 24);
        } catch (Exception e) { return Integer.toHexString(path.hashCode()); }
    }

    static byte[] readAll(File f) throws Exception {
        try (FileInputStream in = new FileInputStream(f)) {
            byte[] b = new byte[(int) f.length()];
            int n = 0;
            while (n < b.length) { int k = in.read(b, n, b.length - n); if (k < 0) break; n += k; }
            return n == b.length ? b : Arrays.copyOf(b, n);
        }
    }

    static void write(File f, byte[] data) {
        try {
            f.getParentFile().mkdirs();
            File tmp = new File(f.getPath() + ".tmp");
            try (FileOutputStream out = new FileOutputStream(tmp)) { out.write(data); }
            tmp.renameTo(f);
        } catch (Exception ignored) { }
    }

    /** BINS values 0..255: the loudest moment of each slice of the file. */
    static final java.util.concurrent.ConcurrentHashMap<String, Object> waveLocks = new java.util.concurrent.ConcurrentHashMap<>();
    static byte[] waveform(File dir, String path) throws Exception {
        File f = new File(path);
        File cache = new File(new File(dir, "wave"), hash(path, f) + ".u8");
        if (cache.isFile() && cache.length() == BINS) return readAll(cache);
        // the player may be working this song out already: wait for it rather than decode it twice
        Object mine = new Object(), lock = waveLocks.putIfAbsent(path, mine);
        if (lock == null) lock = mine;
        try {
            synchronized (lock) {
                if (cache.isFile() && cache.length() == BINS) return readAll(cache);
                return waveformNow(cache, path);
            }
        } finally { waveLocks.remove(path, lock); }
    }
    static byte[] waveformNow(File cache, String path) throws Exception {
        float[] peaks = decodePeaks(path);
        if (peaks == null || peaks.length == 0) return null;
        float[] out = new float[BINS];
        for (int i = 0; i < BINS; i++) {
            int a = (int) ((long) i * peaks.length / BINS), b = Math.max(a + 1, (int) ((long) (i + 1) * peaks.length / BINS));
            float m = 0;
            for (int k = a; k < b && k < peaks.length; k++) m = Math.max(m, peaks[k]);
            out[i] = m;
        }
        float[] sorted = out.clone();
        Arrays.sort(sorted);
        float top = sorted[(int) (BINS * 0.99)];
        if (top <= 0) top = sorted[BINS - 1];
        if (top <= 0) top = 1;
        byte[] res = new byte[BINS];
        for (int i = 0; i < BINS; i++) res[i] = (byte) Math.round(255 * Math.pow(Math.min(1, out[i] / top), 0.7));
        write(cache, res);
        return res;
    }

    /** One value per 20 ms: the loudest sample (decoding the whole file once). */
    static float[] decodePeaks(String path) throws Exception {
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
            if (track < 0) return null;
            ex.selectTrack(track);
            dec = MediaCodec.createDecoderByType(fmt.getString(MediaFormat.KEY_MIME));
            dec.configure(fmt, null, null, 0);
            dec.start();
            int rate = fmt.getInteger(MediaFormat.KEY_SAMPLE_RATE);
            int channels = fmt.getInteger(MediaFormat.KEY_CHANNEL_COUNT);
            boolean isFloat = false;
            long durUs = fmt.containsKey(MediaFormat.KEY_DURATION) ? fmt.getLong(MediaFormat.KEY_DURATION) : 600_000_000L;
            float[] out = new float[(int) (durUs / 20000) + 64];
            int n = 0, win = Math.max(1, rate / 50), cnt = 0;
            float m = 0;
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            boolean inDone = false, outDone = false;
            long guard = System.currentTimeMillis() + 90000;
            while (!outDone && System.currentTimeMillis() < guard) {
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
                    win = Math.max(1, rate / 50);
                } else if (oi >= 0) {
                    ByteBuffer b = dec.getOutputBuffer(oi);
                    b.position(info.offset);
                    b.limit(info.offset + info.size);
                    b.order(ByteOrder.nativeOrder());
                    int frames = info.size / ((isFloat ? 4 : 2) * channels);
                    for (int fr = 0; fr < frames; fr++) {
                        for (int c = 0; c < channels; c++) {
                            float v = Math.abs(isFloat ? b.getFloat() : b.getShort() / 32768f);
                            if (v > m) m = v;
                        }
                        if (++cnt >= win) {
                            if (n >= out.length) out = Arrays.copyOf(out, out.length * 2);
                            out[n++] = m; m = 0; cnt = 0;
                        }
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

    /** JPEG of a video's embedded cover, else of a frame from 10% into it. Null if there's neither. */
    static byte[] videoPicture(File dir, String path) throws Exception {
        File f = new File(path);
        File cache = new File(new File(dir, "vart"), hash(path, f) + ".jpg");
        if (cache.isFile() && cache.length() > 0) return readAll(cache);
        MediaMetadataRetriever r = new MediaMetadataRetriever();
        try {
            r.setDataSource(path);
            byte[] pic = r.getEmbeddedPicture();
            if (pic != null && pic.length > 0) { write(cache, pic); return pic; }
            String d = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION);
            long us = d == null ? 0 : Long.parseLong(d) * 100;   // 10% of the length, in microseconds
            Bitmap bm = r.getFrameAtTime(us, MediaMetadataRetriever.OPTION_CLOSEST_SYNC);
            if (bm == null) return null;
            int w = bm.getWidth(), h = bm.getHeight();
            float s = Math.min(1f, 640f / Math.max(w, h));
            if (s < 1f) bm = Bitmap.createScaledBitmap(bm, Math.max(2, (int) (w * s)), Math.max(2, (int) (h * s)), true);
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            bm.compress(Bitmap.CompressFormat.JPEG, 85, out);
            byte[] jpg = out.toByteArray();
            write(cache, jpg);
            return jpg;
        } finally {
            try { r.release(); } catch (Exception ignored) { }
        }
    }
}
