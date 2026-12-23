package app.muziqmd;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.View;
import android.view.Window;
import android.webkit.ConsoleMessage;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    static final String HOST = "appassets.androidplatform.net";
    static final String START = "https://" + HOST + "/ui/index.html";

    WebView web;
    LocalApi api;
    /** The activity on screen right now (null when it isn't): the player tells it about changes. */
    static volatile MainActivity shown;
    final Handler main = new Handler(Looper.getMainLooper());
    final ExecutorService pool = Executors.newCachedThreadPool(); // downloads can take a while; don't block other calls

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        api = new LocalApi(this);
        pool.execute(new Runnable() { @Override public void run() { Plugins.tidyInbox(MainActivity.this); } });
        makeWeb();
        askPermissions();
    }

    /** The page. Made again (and a crash report written) if its renderer crashes: by default that
     *  would take the whole app down. */
    void makeWeb() {
        web = new WebView(this);
        applyTheme();
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setTextZoom(100);
        // draw the page ahead of what's on screen too: smoother scrolling and page changes, for a little memory
        s.setOffscreenPreRaster(true);
        web.addJavascriptInterface(new Bridge(), "MuziqNative");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest req) {
                if (HOST.equals(req.getUrl().getHost())) return api.handle(req);
                return null;
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                Uri u = req.getUrl();
                if (HOST.equals(u.getHost())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception ignored) { }
                return true;
            }

            @Override
            public boolean onRenderProcessGone(WebView v, android.webkit.RenderProcessGoneDetail detail) {
                boolean crashed = Build.VERSION.SDK_INT < 26 || detail.didCrash();
                Crash.report(crashed ? "MuZiqMD's page crashed (the WebView renderer)" : "Android closed MuZiqMD's page to free memory",
                        "The page was loaded again. The music kept playing." + (Build.VERSION.SDK_INT >= 26
                                ? "\nRenderer priority at the time: " + detail.rendererPriorityAtExit() : ""));
                if (v == web) {
                    ((android.view.ViewGroup) v.getParent()).removeView(v);
                    v.destroy();
                    web = null;
                    main.post(new Runnable() { @Override public void run() { makeWeb(); } });
                }
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage m) {
                Log.d("MuzJS", m.message() + " (" + m.sourceId() + ":" + m.lineNumber() + ")");
                if (m.messageLevel() == ConsoleMessage.MessageLevel.ERROR)
                    Crash.log("[page console] " + m.message() + " (" + m.sourceId() + ":" + m.lineNumber() + ")");
                return true;
            }
        });
        setContentView(web);
        web.loadUrl(START);
    }

    /** Window colours follow the theme picked in the app (dark, pitch black or light). */
    void applyTheme() {
        MuzApp a = MuzApp.app;
        Window w = getWindow();
        w.setStatusBarColor(a.bg());
        w.setNavigationBarColor(a.bar());
        if (web != null) web.setBackgroundColor(a.bg());
        View d = w.getDecorView();
        int flags = d.getSystemUiVisibility();
        int lightBits = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | (Build.VERSION.SDK_INT >= 26 ? View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR : 0);
        d.setSystemUiVisibility(a.light() ? (flags | lightBits) : (flags & ~lightBits));
        if (Build.VERSION.SDK_INT >= 28) {
            try { setTaskDescription(new android.app.ActivityManager.TaskDescription("MuZiqMD", 0, a.bar())); } catch (Exception ignored) { }
        }
    }

    void askPermissions() {
        List<String> want = new ArrayList<>();
        if (Build.VERSION.SDK_INT >= 33) {
            want.add(Manifest.permission.READ_MEDIA_AUDIO);
            want.add(Manifest.permission.READ_MEDIA_IMAGES);
            want.add(Manifest.permission.POST_NOTIFICATIONS);
        } else {
            want.add(Manifest.permission.READ_EXTERNAL_STORAGE);
        }
        List<String> missing = new ArrayList<>();
        for (String p : want) if (checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) missing.add(p);
        if (!missing.isEmpty()) requestPermissions(missing.toArray(new String[0]), 1);
    }

    // ---- Settings → Plugins → Add from file: Android's file picker ----
    static final int PICK_PLUGIN = 7101;

    void pickPlugin() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");       // .muzplugin has no MIME type of its own
        try {
            startActivityForResult(i, PICK_PLUGIN);
        } catch (Exception e) {
            try { Plugins.picked = new JSONObject().put("error", "this phone has no file picker"); } catch (Exception ignored) { }
            js("window.__muzEvent && window.__muzEvent('plugin-picked')");
        }
    }

    @Override
    protected void onActivityResult(int req, int res, final Intent data) {
        super.onActivityResult(req, res, data);
        if (req != PICK_PLUGIN) return;
        if (res != RESULT_OK || data == null || data.getData() == null) {
            try { Plugins.picked = new JSONObject().put("cancelled", true); } catch (Exception ignored) { }
            js("window.__muzEvent && window.__muzEvent('plugin-picked')");
            return;
        }
        pool.execute(new Runnable() {
            @Override public void run() {
                Plugins.takePicked(MainActivity.this, data.getData());
                js("window.__muzEvent && window.__muzEvent('plugin-picked')");
            }
        });
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        js("window.__muzEvent && window.__muzEvent('permissions')");
    }

    void js(final String code) {
        main.post(new Runnable() {
            @Override public void run() { if (web != null) web.evaluateJavascript(code, null); }
        });
    }

    /** Back: the page decides (menus and dialogs close, pages step back to Now playing); from
     *  Now playing the app goes to the background — the music keeps going. */
    @Override
    public void onBackPressed() {
        if (web == null) { moveTaskToBack(true); return; }
        web.evaluateJavascript("(window.muzBack && window.muzBack()) ? 'yes' : 'no'", new android.webkit.ValueCallback<String>() {
            @Override public void onReceiveValue(String v) {
                if (v == null || !v.contains("yes")) moveTaskToBack(true);
            }
        });
    }

    @Override
    protected void onPause() {
        super.onPause();
        shown = null;
        web.onPause();
        web.pauseTimers(); // native service keeps playing and logging plays
        // nobody can see a visualiser now: let go of the audio effect (an active effect keeps the phone
        // from moving playback to its low-power audio path)
        MuzApp.app.player.vizSuspend(true);
    }

    @Override
    protected void onResume() {
        super.onResume();
        shown = this;
        web.onResume();
        web.resumeTimers();
        MuzApp.app.player.vizSuspend(false);
        js("window.__muzEvent && window.__muzEvent('resume')");
    }

    /** Something about playback changed: the page asks for the new state at once (instead of finding
     *  out at its next check). Several changes close together make one notice. */
    final Runnable playerNotice = new Runnable() {
        @Override public void run() { if (web != null) web.evaluateJavascript("window.__muzEvent && window.__muzEvent('player')", null); }
    };

    void playerChanged() {
        main.removeCallbacks(playerNotice);
        main.postDelayed(playerNotice, 15);
    }

    @Override
    protected void onDestroy() {
        // the app is closing (not just turning the screen): stop downloads and other background work
        if (isFinishing()) Downloads.cancelAll();
        pool.shutdownNow();
        if (web != null) { web.destroy(); web = null; }
        super.onDestroy();
    }

    /** window.MuziqNative */
    final class Bridge {
        @JavascriptInterface
        public void post(final int id, final String url, final String body) {
            pool.execute(new Runnable() {
                @Override
                public void run() {
                    String res;
                    try {
                        res = api.post(url, body);
                    } catch (LocalApi.HttpError e) {
                        res = "{\"__error\":" + JSONObject.quote(e.getMessage()) + ",\"status\":" + e.code + "}";
                    } catch (Exception e) {
                        res = "{\"__error\":" + JSONObject.quote(String.valueOf(e)) + ",\"status\":500}";
                    }
                    js("window.__muzCb(" + id + "," + JSONObject.quote(res) + ")");
                }
            });
        }

        @JavascriptInterface
        public void player(final String cmd, final String arg) {
            main.post(new Runnable() {
                @Override public void run() { MuzApp.app.player.command(cmd, arg); }
            });
        }

        @JavascriptInterface
        public String playerState() { return MuzApp.app.player.stateJson(); }

        @JavascriptInterface
        public String playerQueue() { return MuzApp.app.player.queueJson(); }

        /** Visualiser levels (0..1, 48 bands) of what's playing; vizOn starts / stops listening. */
        @JavascriptInterface
        public String viz() { return MuzApp.app.player.vizJson(); }

        @JavascriptInterface
        public void vizOn(boolean on) { MuzApp.app.player.vizOn(on); }

        /** "noperm" until the microphone permission is given (Android's rule for visualisers), else "ok". */
        @JavascriptInterface
        public String vizStatus() {
            return checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED ? "ok" : "noperm";
        }
    }
}
