package app.muziqmd;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapShader;
import android.graphics.Canvas;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Shader;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.widget.RemoteViews;

/** Home-screen widget: the song's cover behind its title, artist and previous / play-pause / next (in the app's
 *  theme and accent when there's no cover). */
public class PlayerWidget extends AppWidgetProvider {

    @Override
    public void onUpdate(Context c, AppWidgetManager m, int[] ids) {
        for (int id : ids) m.updateAppWidget(id, build(c, m, id));
    }

    @Override
    public void onAppWidgetOptionsChanged(Context c, AppWidgetManager m, int id, Bundle o) {
        m.updateAppWidget(id, build(c, m, id));   // resized: the cover is drawn at the new size
    }

    static void updateAll(Context c) {
        try {
            AppWidgetManager m = AppWidgetManager.getInstance(c);
            int[] ids = m.getAppWidgetIds(new ComponentName(c, PlayerWidget.class));
            if (ids == null || ids.length == 0) return;
            for (int id : ids) m.updateAppWidget(id, build(c, m, id));
        } catch (Exception ignored) { }
    }

    /** A widget's size on the home screen now (dp): {width, height}. */
    static int[] sizeDp(Context c, AppWidgetManager m, int id, int w, int h) {
        try {
            Bundle o = m.getAppWidgetOptions(id);
            boolean portrait = c.getResources().getConfiguration().orientation == android.content.res.Configuration.ORIENTATION_PORTRAIT;
            int ww = o.getInt(portrait ? AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH : AppWidgetManager.OPTION_APPWIDGET_MAX_WIDTH, 0);
            int hh = o.getInt(portrait ? AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT : AppWidgetManager.OPTION_APPWIDGET_MIN_HEIGHT, 0);
            if (ww > 0) w = ww;
            if (hh > 0) h = hh;
        } catch (Exception ignored) { }
        return new int[] {w, h};
    }

    static Bitmap bg;
    static String bgKey;

    /** The cover as a widget's background: filling it (cropped to its shape, with its rounded corners),
     *  softened a little and darkened so the title and the buttons stay easy to read. Null without a cover. */
    static Bitmap artBackground(Context c, PlayerCore.Item it, int wdp, int hdp) {
        Bitmap art = it == null ? null : PlayerService.art(it);
        if (art == null || art.getWidth() < 2 || art.getHeight() < 2) return null;
        float d = c.getResources().getDisplayMetrics().density;
        // drawn smaller than the widget (it's soft anyway): RemoteViews are sent across processes
        float scale = Math.min(d, 560f / Math.max(1, Math.max(wdp, hdp)));
        int w = Math.max(8, Math.round(wdp * scale)), h = Math.max(8, Math.round(hdp * scale));
        String key = PlayerService.artKey + "|" + w + "x" + h;
        if (key.equals(bgKey) && bg != null) return bg;
        try {
            // crop the cover to the widget's shape (its middle), then soften it: down to a quarter and back up
            float sw = art.getWidth(), sh = art.getHeight();
            float k = Math.max(w / sw, h / sh);
            int cw = Math.round(w / k), ch = Math.round(h / k);
            int cx = Math.max(0, Math.round((sw - cw) / 2)), cy = Math.max(0, Math.round((sh - ch) / 2));
            Bitmap crop = Bitmap.createBitmap(art, cx, cy, Math.min(cw, art.getWidth() - cx), Math.min(ch, art.getHeight() - cy));
            Bitmap small = Bitmap.createScaledBitmap(crop, Math.max(2, w / 4), Math.max(2, h / 4), true);
            Bitmap soft = Bitmap.createScaledBitmap(small, w, h, true);
            Bitmap out = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
            Canvas cv = new Canvas(out);
            Paint p = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
            p.setShader(new BitmapShader(soft, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP));
            float r = 22 * scale;
            RectF all = new RectF(0, 0, w, h);
            cv.drawRoundRect(all, r, r, p);
            Paint dim = new Paint(Paint.ANTI_ALIAS_FLAG);
            dim.setColor(0x73000000);              // about 45% black over it
            cv.drawRoundRect(all, r, r, dim);
            bg = out;
            bgKey = key;
            return out;
        } catch (RuntimeException | OutOfMemoryError e) {
            return null;
        }
    }

    /** The background: the cover when there is one (light text and buttons over it), else the theme's. */
    static boolean background(Context c, RemoteViews v, int root, int bgView, PlayerCore.Item it, int[] size) {
        Bitmap b = artBackground(c, it, size[0], size[1]);
        MuzApp app = MuzApp.app;
        if (b != null) {
            v.setImageViewBitmap(bgView, b);
            v.setViewVisibility(bgView, View.VISIBLE);
            v.setInt(root, "setBackgroundResource", 0);
            return true;
        }
        v.setViewVisibility(bgView, View.GONE);
        v.setInt(root, "setBackgroundResource",
                "black".equals(app.theme()) ? R.drawable.widget_bg_black : app.light() ? R.drawable.widget_bg_light : R.drawable.widget_bg_dark);
        return false;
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

    static RemoteViews build(Context c, AppWidgetManager m, int id) {
        MuzApp app = MuzApp.app;
        PlayerCore p = app.player;
        PlayerCore.Item it = p.current();
        RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget);

        // over the cover, light text and buttons whatever the theme
        boolean onArt = background(c, v, R.id.w_root, R.id.w_bg, it, sizeDp(c, m, id, 250, 64));
        boolean light = app.light() && !onArt;
        int accent = app.accent();
        v.setTextColor(R.id.w_title, light ? 0xFF1E1A26 : 0xFFF3F0F7);
        v.setTextColor(R.id.w_artist, light ? 0xFF6A6178 : onArt ? 0xFFD9D3E3 : 0xFFA89EBA);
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
