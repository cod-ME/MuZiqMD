package app.muziqmd;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.drawable.Icon;
import android.os.Build;
import android.os.IBinder;

import org.json.JSONObject;

import java.io.File;

/** Foreground service that keeps music playing with the screen off and shows the media notification. */
public class PlayerService extends Service {
    static final String CHANNEL = "playback";
    static final int NID = 7;
    static final String A_TOGGLE = "app.muziqmd.TOGGLE", A_NEXT = "app.muziqmd.NEXT", A_PREV = "app.muziqmd.PREV", A_STOP = "app.muziqmd.STOP";
    // from the seek-bar widget: jump to a point (extra "frac", 0..1) or skip back / forward (extra "dir", -1 / 1)
    static final String A_SEEK = "app.muziqmd.SEEK", A_SKIP = "app.muziqmd.SKIP";
    static PlayerService instance;
    static String artKey;
    static Bitmap artBmp;
    static Icon smallIcon;
    boolean foreground;

    static boolean refused;     // the last try to go into the foreground was refused (logged once)

    /** Start the service, or bring it up to date. False when Android won't let the app into the foreground
     *  now: since Android 12 an app that isn't on screen can't start playing by itself (a command from
     *  another device, say), only from a tap on its notification or widget. The caller stays paused then,
     *  and the notification's play button is there to tap. */
    static boolean ensure(Context c) {
        PlayerService s = instance;
        if (s != null) return s.update();
        Intent i = new Intent(c, PlayerService.class);
        try {
            if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i);
            else c.startService(i);
            return true;
        } catch (RuntimeException e) {          // ForegroundServiceStartNotAllowedException (an IllegalStateException)
            refusedOnce(e);
            showIdle(c);
            return false;
        }
    }

    static void refusedOnce(RuntimeException e) {
        if (refused) return;
        refused = true;
        Crash.log("Android didn't let playback start in the background: " + e);
    }

    /** The notification without the service (it couldn't start): what's there, with its play button. */
    static void showIdle(Context c) {
        try { c.getSystemService(NotificationManager.class).notify(NID, build(c)); } catch (RuntimeException ignored) { }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        instance = this;
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel ch = new NotificationChannel(CHANNEL, "Playback", NotificationManager.IMPORTANCE_LOW);
            ch.setDescription("Shows what's playing, with controls");
            ch.setShowBadge(false);
            getSystemService(NotificationManager.class).createNotificationChannel(ch);
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        // Must enter the foreground promptly when started with startForegroundService().
        if (!goForeground(build(this))) {
            // (can't happen for a start Android allowed: a tap on the notification or widget, the app on screen)
            stopSelf();
            return START_NOT_STICKY;
        }
        PlayerCore p = MuzApp.app.player;
        String a = intent == null ? null : intent.getAction();
        if (A_TOGGLE.equals(a)) { if (p.snapPlaying) p.pause(); else p.play(); }
        else if (A_NEXT.equals(a)) p.next();
        else if (A_PREV.equals(a)) p.prev();
        else if (A_SEEK.equals(a)) {
            double f = intent.getDoubleExtra("frac", -1);
            PlayerCore.Item it = p.current();
            double dur = p.snapDur > 0 ? p.snapDur : (it == null ? 0 : it.dur);
            if (f >= 0 && dur > 0) p.seek(Math.min(dur - 1, f * dur));
        }
        else if (A_SKIP.equals(a)) {
            int dir = intent.getIntExtra("dir", 1);
            PlayerCore.Item it = p.current();
            if (it != null) {
                double step = it.pod ? (dir < 0 ? 15 : 30) : 10;   // podcasts and audiobooks: 15 back, 30 forward
                double dur = p.snapDur > 0 ? p.snapDur : it.dur;
                double to = p.snapPos + dir * step;
                p.seek(Math.max(0, dur > 0 ? Math.min(dur - 1, to) : to));
            }
        }
        else if (A_STOP.equals(a)) {
            // Notification swiped away while paused: go away completely (and stop being another device's
            // speaker: it's told, and your own music comes back)
            if (p.guest != null) p.guestLeave(true);
            p.pause();
            stopForeground(Service.STOP_FOREGROUND_REMOVE);
            foreground = false;
            getSystemService(NotificationManager.class).cancel(NID);
            instance = null;
            stopSelf();
            return START_NOT_STICKY;
        }
        update();
        if (A_SEEK.equals(a) || A_SKIP.equals(a)) PlayerWidgetSeek.updateAll(this);
        return START_NOT_STICKY;
    }

    /** Into the foreground (or just a new notification, when it's there already). False when Android says
     *  no: since Android 12, a service that has left the foreground can't go back while the app is in the
     *  background, unless you tapped the notification or the widget. */
    boolean goForeground(Notification n) {
        try {
            if (Build.VERSION.SDK_INT >= 29) {
                int type = ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK;
                PlayerCore p = MuzApp.app.player;
                // listening for voices (Settings, Playback): Android lets the microphone be used with the app in
                // the background only when its service says so
                boolean mic = Build.VERSION.SDK_INT >= 30 && p != null && p.voiceOn && VoiceDuck.allowed();
                if (mic) type |= ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE;
                try {
                    startForeground(NID, n, type);
                } catch (RuntimeException e) {
                    if (!mic) throw e;
                    // (Android refuses the microphone to a service started while the app was in the background:
                    // the music plays on, and voices are listened for again once the app has been opened)
                    startForeground(NID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
                }
            } else startForeground(NID, n);
        } catch (RuntimeException e) {          // ForegroundServiceStartNotAllowedException
            refusedOnce(e);
            return false;
        }
        foreground = true;
        refused = false;
        return true;
    }

    /** Bring the notification up to date. False when the music should be in the foreground but Android
     *  wouldn't let it (see goForeground). */
    boolean update() {
        PlayerCore p = MuzApp.app.player;
        Notification n = build(this);
        // Stay a foreground service while playback is meant to go on, including the moment between one
        // episode ending and the next starting, and all the while this phone plays for another device
        // (paused too: that device's Play must still work): leaving it then makes the app a background
        // app, which Android may cut off from the network and (since Android 12) won't let back into the
        // foreground.
        if (p.keepForeground()) {
            if (goForeground(n)) return true;
            getSystemService(NotificationManager.class).notify(NID, n);
            return false;
        }
        if (foreground) {
            stopForeground(Service.STOP_FOREGROUND_DETACH);
            foreground = false;
        }
        getSystemService(NotificationManager.class).notify(NID, n);
        return true;
    }

    static PendingIntent action(Context c, String a, int code) {
        Intent i = new Intent(c, PlayerService.class).setAction(a);
        int fl = PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT;
        return Build.VERSION.SDK_INT >= 26 ? PendingIntent.getForegroundService(c, code, i, fl) : PendingIntent.getService(c, code, i, fl);
    }

    static Notification build(Context c) {
        PlayerCore p = MuzApp.app.player;
        PlayerCore.Item it = p.current();
        Notification.Builder b = Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(c, CHANNEL) : new Notification.Builder(c);
        Intent open = new Intent(c, MainActivity.class).setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        JSONObject g = p.guest;
        String sub = it == null ? null : it.album;
        if (p.playBlocked) sub = "Tap play to start";
        else if (g != null) sub = "Playing for " + g.optString("name", "another device");
        b.setSmallIcon(smallIcon())
                .setContentTitle(it == null ? "MuZiqMD" : it.title)
                .setContentText(it == null ? "" : it.artist)
                .setSubText(sub)
                .setContentIntent(PendingIntent.getActivity(c, 0, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT))
                .setDeleteIntent(action(c, A_STOP, 4))
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setOngoing(p.snapPlaying)
                .setShowWhen(false)
                .setColor(MuzApp.app.accent())
                .addAction(new Notification.Action.Builder(Icon.createWithResource(c, R.drawable.w_prev), "Previous", action(c, A_PREV, 1)).build())
                .addAction(new Notification.Action.Builder(Icon.createWithResource(c, p.snapPlaying ? R.drawable.w_pause : R.drawable.w_play),
                        p.snapPlaying ? "Pause" : "Play", action(c, A_TOGGLE, 2)).build())
                .addAction(new Notification.Action.Builder(Icon.createWithResource(c, R.drawable.w_next), "Next", action(c, A_NEXT, 3)).build())
                .setStyle(new Notification.MediaStyle().setMediaSession(p.session.getSessionToken()).setShowActionsInCompactView(0, 1, 2));
        Bitmap art = it == null ? null : art(it);
        if (art != null) b.setLargeIcon(art);
        return b.build();
    }

    /** Album art: your own picture, else the embedded one, the folder's cover or a downloaded cover; cached for the current song. */
    static Bitmap art(PlayerCore.Item it) {
        String key = it.path + "|" + it.picOff + "|" + it.cv + "|" + it.art + "|" + it.artCache;
        if (key.equals(artKey)) return artBmp;
        Bitmap bmp = null;
        try {
            BitmapFactory.Options o = new BitmapFactory.Options();
            File own = it.art == null ? null : new File(MuzApp.app.cfg, it.art);
            File dl = it.artCache == null ? null : new File(MuzApp.app.cfg, it.artCache);
            if (own != null && own.isFile()) {
                bmp = decodeFile(own.getPath(), o);
            } else if (it.picLen > 0 && !it.remote()) {
                byte[] data = Util.readRange(new File(it.path), it.picOff, it.picLen);
                o.inJustDecodeBounds = true;
                BitmapFactory.decodeByteArray(data, 0, data.length, o);
                o.inSampleSize = sample(o);
                o.inJustDecodeBounds = false;
                bmp = BitmapFactory.decodeByteArray(data, 0, data.length, o);
            } else if (it.cv != null && new File(it.cv).canRead()) {
                bmp = decodeFile(it.cv, o);
            } else if (dl != null && dl.isFile()) {
                bmp = decodeFile(dl.getPath(), o);
            }
        } catch (Throwable ignored) { }
        artKey = key;
        artBmp = bmp;
        return bmp;
    }

    static Bitmap decodeFile(String path, BitmapFactory.Options o) {
        o.inJustDecodeBounds = true;
        BitmapFactory.decodeFile(path, o);
        o.inSampleSize = sample(o);
        o.inJustDecodeBounds = false;
        return BitmapFactory.decodeFile(path, o);
    }

    static int sample(BitmapFactory.Options o) {
        int s = 1;
        while (o.outWidth / (s * 2) >= 512 && o.outHeight / (s * 2) >= 512) s *= 2;
        return s;
    }

    /** Status-bar icon: a pair of beamed notes, like the ones drifting from the willow in the logo. */
    static Icon smallIcon() {
        if (smallIcon != null) return smallIcon;
        Bitmap b = Bitmap.createBitmap(96, 96, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(b);
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setColor(0xFFFFFFFF);
        c.save(); c.rotate(-22, 26, 72); c.drawOval(new RectF(12, 62, 42, 82), p); c.restore();
        c.save(); c.rotate(-22, 70, 64); c.drawOval(new RectF(56, 54, 86, 74), p); c.restore();
        c.drawRect(36, 18, 42, 72, p);
        c.drawRect(80, 10, 86, 64, p);
        android.graphics.Path beam = new android.graphics.Path();
        beam.moveTo(36, 18); beam.lineTo(86, 8); beam.lineTo(86, 22); beam.lineTo(36, 32); beam.close();
        c.drawPath(beam, p);
        smallIcon = Icon.createWithBitmap(b);
        return smallIcon;
    }

    @Override
    public void onTaskRemoved(Intent rootIntent) {
        // swiped away from recent apps: downloads stop; music you're listening to keeps playing
        // (from the notification), anything else ends
        Downloads.cancelAll();
        if (!MuzApp.app.player.snapPlaying) stopSelf();
    }

    @Override
    public void onDestroy() {
        instance = null;
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) { return null; }
}
