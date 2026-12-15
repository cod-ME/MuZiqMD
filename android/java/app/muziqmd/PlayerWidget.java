package app.muziqmd;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.os.Build;
import android.widget.RemoteViews;

/** Home-screen widget: album art, title, artist and previous / play-pause / next, in the app's theme and accent. */
public class PlayerWidget extends AppWidgetProvider {

    @Override
    public void onUpdate(Context c, AppWidgetManager m, int[] ids) {
        RemoteViews v = build(c);
        for (int id : ids) m.updateAppWidget(id, v);
    }

    static void updateAll(Context c) {
        try {
            AppWidgetManager m = AppWidgetManager.getInstance(c);
            int[] ids = m.getAppWidgetIds(new ComponentName(c, PlayerWidget.class));
            if (ids == null || ids.length == 0) return;
            m.updateAppWidget(ids, build(c));
        } catch (Exception ignored) { }
    }

    static PendingIntent action(Context c, String a, int code) {
        Intent i = new Intent(c, PlayerService.class).setAction(a);
        int fl = PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT;
        return Build.VERSION.SDK_INT >= 26 ? PendingIntent.getForegroundService(c, 100 + code, i, fl) : PendingIntent.getService(c, 100 + code, i, fl);
    }

    static Bitmap thumb;
    static String thumbKey;

    /** The cover, kept small: RemoteViews are sent across processes. */
    static Bitmap smallArt(PlayerCore.Item it) {
        Bitmap art = it == null ? null : PlayerService.art(it);
        if (art == null) return null;
        String key = PlayerService.artKey;
        if (thumb == null || key == null || !key.equals(thumbKey)) {
            int s = 192;
            thumb = Bitmap.createScaledBitmap(art, s, Math.max(1, art.getHeight() * s / Math.max(1, art.getWidth())), true);
            thumbKey = key;
        }
        return thumb;
    }

    static RemoteViews build(Context c) {
        MuzApp app = MuzApp.app;
        PlayerCore p = app.player;
        PlayerCore.Item it = p.current();
        RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget);

        String theme = app.theme();
        boolean light = app.light();
        int accent = app.accent();
        v.setInt(R.id.w_root, "setBackgroundResource",
                "black".equals(theme) ? R.drawable.widget_bg_black : light ? R.drawable.widget_bg_light : R.drawable.widget_bg_dark);
        v.setTextColor(R.id.w_title, light ? 0xFF1E1A26 : 0xFFF3F0F7);
        v.setTextColor(R.id.w_artist, light ? 0xFF6A6178 : 0xFFA89EBA);
        int icon = light ? 0xFF3A3346 : 0xFFE9E4F0;
        v.setInt(R.id.w_prev, "setColorFilter", icon);
        v.setInt(R.id.w_next, "setColorFilter", icon);
        v.setInt(R.id.w_play, "setColorFilter", accent);

        v.setTextViewText(R.id.w_title, it == null ? "MuZiqMD" : it.title);
        v.setTextViewText(R.id.w_artist, it == null ? "Tap to open your library" : it.artist);
        boolean playing = p.snapPlaying;
        v.setImageViewResource(R.id.w_play, playing ? R.drawable.w_pause : R.drawable.w_play);
        v.setContentDescription(R.id.w_play, playing ? "Pause" : "Play");

        Bitmap small = smallArt(it);
        if (small != null) {
            v.setImageViewBitmap(R.id.w_art, small);
        } else {
            v.setImageViewResource(R.id.w_art, R.mipmap.ic_launcher);
        }

        Intent open = new Intent(c, MainActivity.class).setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent openPi = PendingIntent.getActivity(c, 99, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        v.setOnClickPendingIntent(R.id.w_art, openPi);
        v.setOnClickPendingIntent(R.id.w_text, openPi);
        v.setOnClickPendingIntent(R.id.w_prev, action(c, PlayerService.A_PREV, 1));
        v.setOnClickPendingIntent(R.id.w_play, action(c, PlayerService.A_TOGGLE, 2));
        v.setOnClickPendingIntent(R.id.w_next, action(c, PlayerService.A_NEXT, 3));
        return v;
    }
}
