package app.muziqmd;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.os.Build;
import android.os.Bundle;
import android.widget.RemoteViews;

/** The bigger home-screen widget: art, title, artist, a seek bar (tap anywhere on it to jump there)
 *  with the time gone and the length, and previous / back / play-pause / forward / next. */
public class PlayerWidgetSeek extends AppWidgetProvider {
    static final int ZONES = 20;
    static final int[] ZONE_IDS = {
        R.id.w2_z0, R.id.w2_z1, R.id.w2_z2, R.id.w2_z3, R.id.w2_z4, R.id.w2_z5, R.id.w2_z6, R.id.w2_z7, R.id.w2_z8, R.id.w2_z9,
        R.id.w2_z10, R.id.w2_z11, R.id.w2_z12, R.id.w2_z13, R.id.w2_z14, R.id.w2_z15, R.id.w2_z16, R.id.w2_z17, R.id.w2_z18, R.id.w2_z19,
    };

    // which widgets exist (looked up now and then, not every second)
    static int[] ids;
    static long idsAt;
    static long lastTick;

    @Override
    public void onUpdate(Context c, AppWidgetManager m, int[] widgetIds) {
        ids = null;
        for (int id : widgetIds) m.updateAppWidget(id, build(c, m, id, true));
    }

    @Override
    public void onAppWidgetOptionsChanged(Context c, AppWidgetManager m, int id, Bundle o) {
        m.updateAppWidget(id, build(c, m, id, true));   // resized: redraw the bar at the new width
    }

    @Override
    public void onDeleted(Context c, int[] widgetIds) { ids = null; }

    @Override
    public void onDisabled(Context c) { ids = null; }

    static int[] ids(Context c) {
        long now = System.currentTimeMillis();
        if (ids == null || now - idsAt > 30000) {
            try {
                ids = AppWidgetManager.getInstance(c).getAppWidgetIds(new ComponentName(c, PlayerWidgetSeek.class));
            } catch (Exception e) {
                ids = new int[0];
            }
            idsAt = now;
        }
        return ids;
    }

    /** Everything (new song, play / pause, theme). */
    static void updateAll(Context c) {
        try {
            int[] w = ids(c);
            if (w == null || w.length == 0) return;
            AppWidgetManager m = AppWidgetManager.getInstance(c);
            for (int id : w) m.updateAppWidget(id, build(c, m, id, true));
        } catch (Exception ignored) { }
    }

    /** While playing, about once a second: just the bar and the times. */
    static void tick(Context c) {
        long now = System.currentTimeMillis();
        if (now - lastTick < 1000) return;
        lastTick = now;
        try {     // nobody sees the home screen with the screen off
            android.os.PowerManager pm = (android.os.PowerManager) c.getSystemService(Context.POWER_SERVICE);
            if (pm != null && !pm.isInteractive()) return;
        } catch (Exception ignored) { }
        try {
            int[] w = ids(c);
            if (w == null || w.length == 0) return;
            AppWidgetManager m = AppWidgetManager.getInstance(c);
            for (int id : w) m.partiallyUpdateAppWidget(id, build(c, m, id, false));
        } catch (Exception ignored) { }
    }

    static PendingIntent seekAction(Context c, double frac, int code) {
        Intent i = new Intent(c, PlayerService.class).setAction(PlayerService.A_SEEK).putExtra("frac", frac);
        int fl = PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT;
        return Build.VERSION.SDK_INT >= 26 ? PendingIntent.getForegroundService(c, 200 + code, i, fl) : PendingIntent.getService(c, 200 + code, i, fl);
    }

    static PendingIntent skipAction(Context c, int dir, int code) {
        Intent i = new Intent(c, PlayerService.class).setAction(PlayerService.A_SKIP).putExtra("dir", dir);
        int fl = PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT;
        return Build.VERSION.SDK_INT >= 26 ? PendingIntent.getForegroundService(c, 200 + code, i, fl) : PendingIntent.getService(c, 200 + code, i, fl);
    }

    static String time(double s) {
        int t = (int) Math.max(0, Math.round(s));
        int h = t / 3600, m = (t / 60) % 60, sec = t % 60;
        return h > 0 ? String.format(java.util.Locale.ROOT, "%d:%02d:%02d", h, m, sec) : String.format(java.util.Locale.ROOT, "%d:%02d", m, sec);
    }

    /** The seek bar, drawn at the widget's own width so the dot stays round. */
    static Bitmap bar(Context c, int widthPx, int heightPx, double frac, int accent, int track) {
        int w = Math.max(40, Math.min(widthPx, 1400)), h = Math.max(12, Math.min(heightPx, 96));
        Bitmap b = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        Canvas cv = new Canvas(b);
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        float d = c.getResources().getDisplayMetrics().density;
        float th = 4 * d, r = 7 * d, cy = h / 2f;
        float left = r, right = w - r;
        float x = left + (float) Math.max(0, Math.min(1, frac)) * (right - left);
        p.setColor(track);
        cv.drawRoundRect(new RectF(left, cy - th / 2, right, cy + th / 2), th / 2, th / 2, p);
        p.setColor(accent);
        cv.drawRoundRect(new RectF(left, cy - th / 2, Math.max(left + th, x), cy + th / 2), th / 2, th / 2, p);
        cv.drawCircle(x, cy, r, p);
        return b;
    }

    static RemoteViews build(Context c, AppWidgetManager m, int id, boolean full) {
        MuzApp app = MuzApp.app;
        PlayerCore p = app.player;
        PlayerCore.Item it = p.current();
        RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget_seek);
        // over the cover (when there is one), light text and buttons whatever the theme
        boolean onArt = it != null && PlayerService.art(it) != null;
        boolean light = app.light() && !onArt;
        int accent = app.accent();
        int muted = light ? 0xFF6A6178 : onArt ? 0xFFD9D3E3 : 0xFFA89EBA;

        // the bar and the times (every update)
        float d = c.getResources().getDisplayMetrics().density;
        int wdp = 280;
        try {
            Bundle o = m.getAppWidgetOptions(id);
            int a = o.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH, 0), b = o.getInt(AppWidgetManager.OPTION_APPWIDGET_MAX_WIDTH, 0);
            int portrait = c.getResources().getConfiguration().orientation == android.content.res.Configuration.ORIENTATION_PORTRAIT ? a : b;
            if (portrait > 0) wdp = portrait;
        } catch (Exception ignored) { }
        double dur = it == null ? 0 : (p.snapDur > 0 ? p.snapDur : it.dur);
        double pos = it == null ? 0 : p.snapPos;
        int track = light ? 0x33000000 : 0x40FFFFFF;
        v.setImageViewBitmap(R.id.w2_bar, bar(c, (int) ((wdp - 28) * d), (int) (24 * d), dur > 0 ? pos / dur : 0, accent, track));
        v.setTextViewText(R.id.w2_pos, it == null ? "" : time(pos));
        v.setTextViewText(R.id.w2_dur, it == null ? "" : time(dur));
        boolean playing = p.snapPlaying;
        v.setImageViewResource(R.id.w2_play, playing ? R.drawable.w_pause : R.drawable.w_play);
        v.setContentDescription(R.id.w2_play, playing ? "Pause" : "Play");
        if (!full) return v;

        PlayerWidget.background(c, v, R.id.w2_root, R.id.w2_bg, it, PlayerWidget.sizeDp(c, m, id, 250, 150));
        v.setTextColor(R.id.w2_title, light ? 0xFF1E1A26 : 0xFFF3F0F7);
        v.setTextColor(R.id.w2_artist, muted);
        v.setTextColor(R.id.w2_pos, muted);
        v.setTextColor(R.id.w2_dur, muted);
        int icon = light ? 0xFF3A3346 : 0xFFE9E4F0;
        for (int b : new int[] {R.id.w2_prev, R.id.w2_back, R.id.w2_fwd, R.id.w2_next}) v.setInt(b, "setColorFilter", icon);
        v.setInt(R.id.w2_play, "setColorFilter", accent);
        v.setTextViewText(R.id.w2_title, it == null ? "MuZiqMD" : it.title);
        v.setTextViewText(R.id.w2_artist, it == null ? "Tap to open your library" : it.artist);
        boolean spoken = it != null && it.pod;
        v.setContentDescription(R.id.w2_back, spoken ? "Back 15 seconds" : "Back 10 seconds");
        v.setContentDescription(R.id.w2_fwd, spoken ? "Forward 30 seconds" : "Forward 10 seconds");

        Bitmap small = PlayerWidget.smallArt(it);
        if (small != null) {
            v.setImageViewBitmap(R.id.w2_art, small);
        } else {
            v.setImageViewResource(R.id.w2_art, R.mipmap.ic_launcher);
        }

        Intent open = new Intent(c, MainActivity.class).setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent openPi = PendingIntent.getActivity(c, 98, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        v.setOnClickPendingIntent(R.id.w2_art, openPi);
        v.setOnClickPendingIntent(R.id.w2_text, openPi);
        v.setOnClickPendingIntent(R.id.w2_prev, PlayerWidget.action(c, PlayerService.A_PREV, 11));
        v.setOnClickPendingIntent(R.id.w2_play, PlayerWidget.action(c, PlayerService.A_TOGGLE, 12));
        v.setOnClickPendingIntent(R.id.w2_next, PlayerWidget.action(c, PlayerService.A_NEXT, 13));
        v.setOnClickPendingIntent(R.id.w2_back, skipAction(c, -1, 14));
        v.setOnClickPendingIntent(R.id.w2_fwd, skipAction(c, 1, 15));
        for (int i = 0; i < ZONES; i++) v.setOnClickPendingIntent(ZONE_IDS[i], seekAction(c, (i + 0.5) / ZONES, 20 + i));
        return v;
    }
}
