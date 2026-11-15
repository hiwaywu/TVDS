package com.tvapp.player;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.ConsoleMessage;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;

/**
 * WebView shell around assets/index.html (hls.js).
 *
 * The WebView, not MediaPlayer, is the player: framework MediaPlayer rejects
 * CMAF/fMP4 HLS with error -1007, which is what ABC 7 and most modern station
 * feeds use.
 *
 * Native surface lives in Bridge.java (public class - private inner classes are
 * silently dropped by addJavascriptInterface).
 */
public class MainActivity extends Activity {

    private static final int REQ_PLAYLIST = 4711;
    private static final String TAG = "tvapp";
    private WebView web;

    // The PC that runs server.py. `adb reverse tcp:8777 tcp:8777` makes the first entry work
    // over the debug link; the second is plain LAN. Either gives the TV the full app (proxy,
    // guide, tier filters); if neither answers, the bundled assets are used instead, which
    // play the streams directly and show the catalogue without listings.
    private static final String[] SERVERS = {
            "http://127.0.0.1:8777",
            "http://192.168.1.15:8777",
    };

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        web = new WebView(this);
        setContentView(web, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        goImmersive();

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(true);
        s.setAllowFileAccessFromFileURLs(true);
        s.setAllowUniversalAccessFromFileURLs(true);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setTextZoom(100);
        // The page (tv=1) sets <meta viewport width=1280>; wide viewport + overview mode make
        // the WebView honour it and scale that 1280x720 layout to fill the 1080p/4K panel, so
        // everything is 1.5x the PC size. (initialScale is not used: with it, fixed-position
        // boxes laid out wider than the screen and the guide header ran off the right edge.)
        s.setUseWideViewPort(true);
        s.setLoadWithOverviewMode(true);
        if (Build.VERSION.SDK_INT >= 21) {
            s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        }

        WebView.setWebContentsDebuggingEnabled(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView view, String url) {
                view.evaluateJavascript(
                        "(typeof Android) + '|' + (window.Android && Android.ping ? Android.ping() : 'no-ping')"
                        + " + '|w=' + window.innerWidth + 'x' + window.innerHeight"
                        + " + '|dpr=' + window.devicePixelRatio",
                        value -> Log.i(TAG, "bridge=" + value));
            }
        });

        // surface JS errors - a silent exception is what "the button does nothing" looks like
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage m) {
                Log.i(TAG, "console " + m.messageLevel() + ": " + m.message()
                        + " @" + m.sourceId() + ":" + m.lineNumber());
                return true;
            }
        });

        web.setBackgroundColor(0xFF0B0D10);
        web.addJavascriptInterface(new Bridge(this), "Android");

        final String auto = getIntent() == null ? null : getIntent().getStringExtra("play");
        final boolean selftest = getIntent() != null && getIntent().hasExtra("test");

        // decide the base URL off the UI thread: a dead server must not freeze the launch
        new Thread(() -> {
            String base = selftest ? null : aliveServer();
            runOnUiThread(() -> {
                if (selftest) {
                    web.loadUrl("file:///android_asset/index.html?selftest=1");
                } else if (base != null) {
                    Log.i(TAG, "using server " + base);
                    // cb= defeats the WebView's HTTP cache after a rebuild; tv=1 switches the
                    // page to the 1920x1080 surface + remote layout
                    String url = base + "/?tv=1&cb=" + System.currentTimeMillis();
                    if (auto != null && auto.length() > 0) {
                        url += "&play=" + Uri.encode(auto);
                    }
                    web.loadUrl(url);
                } else {
                    Log.i(TAG, "no server reachable - bundled assets");
                    String url = "file:///android_asset/index.html?tv=1";
                    if (auto != null && auto.length() > 0) {
                        url += "&play=" + Uri.encode(auto);
                    }
                    web.loadUrl(url);
                }
            });
        }, "server-probe").start();
    }

    /** First server that answers /api/channels within ~1 s, or null. */
    private String aliveServer() {
        for (String base : SERVERS) {
            java.net.HttpURLConnection c = null;
            try {
                java.net.URL u = new java.net.URL(base + "/api/channels");
                c = (java.net.HttpURLConnection) u.openConnection();
                c.setConnectTimeout(900);
                c.setReadTimeout(1200);
                c.setRequestMethod("GET");
                if (c.getResponseCode() == 200) {
                    return base;
                }
            } catch (Exception ignored) {
            } finally {
                if (c != null) c.disconnect();
            }
        }
        return null;
    }

    /** Forward a remote key to the page's navigation entry point. */
    private void key(String name) {
        if (web != null) {
            web.evaluateJavascript("window.tvKey && window.tvKey('" + name + "')", null);
        }
    }

    void openPlaylistPicker() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");
        i.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                "audio/x-mpegurl", "application/x-mpegurl", "application/vnd.apple.mpegurl",
                "text/plain", "text/*", "application/octet-stream"});
        try {
            startActivityForResult(i, REQ_PLAYLIST);
        } catch (Exception e) {
            Toast.makeText(this, "no file picker", Toast.LENGTH_SHORT).show();
        }
    }

    private void goImmersive() {
        try {
            if (Build.VERSION.SDK_INT >= 30) {
                getWindow().setDecorFitsSystemWindows(false);
                WindowInsetsController c = getWindow().getInsetsController();
                if (c != null) {
                    c.hide(WindowInsets.Type.systemBars());
                    c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                }
            } else {
                getWindow().getDecorView().setSystemUiVisibility(
                        View.SYSTEM_UI_FLAG_FULLSCREEN
                                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                                | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                                | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
            }
        } catch (Throwable ignored) {
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQ_PLAYLIST || resultCode != RESULT_OK || data == null) return;
        Uri uri = data.getData();
        if (uri == null) return;
        try {
            InputStream in = getContentResolver().openInputStream(uri);
            BufferedReader br = new BufferedReader(new InputStreamReader(in, "UTF-8"));
            StringBuilder sb = new StringBuilder();
            String line;
            while ((line = br.readLine()) != null) sb.append(line).append('\n');
            br.close();
            final String text = sb.toString();
            runOnUiThread(new Runnable() {
                public void run() {
                    web.evaluateJavascript(
                            "window.tvImport && window.tvImport(" + jsString(text) + ")", null);
                }
            });
        } catch (Exception e) {
            Toast.makeText(this, "read failed: " + e.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    private static String jsString(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"':  b.append("\\\""); break;
                case '\\': b.append("\\\\"); break;
                case '\n': b.append("\\n"); break;
                case '\r': b.append("\\r"); break;
                case '\t': b.append("\\t"); break;
                default:
                    if (c < 0x20) b.append(String.format("\\u%04x", (int) c));
                    else b.append(c);
            }
        }
        return b.append('"').toString();
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        switch (keyCode) {
            case KeyEvent.KEYCODE_BACK:
                web.evaluateJavascript("window.tvappBack ? window.tvappBack() : false", value -> {
                    if (!"true".equals(value)) finish();
                });
                return true;
            // Fire TV remote: D-pad moves the guide selection, OK plays, BACK goes up a level
            case KeyEvent.KEYCODE_DPAD_UP:
            case KeyEvent.KEYCODE_MEDIA_PREVIOUS:
                key("up");
                return true;
            case KeyEvent.KEYCODE_DPAD_DOWN:
            case KeyEvent.KEYCODE_MEDIA_NEXT:
                key("down");
                return true;
            case KeyEvent.KEYCODE_DPAD_LEFT:
                key("left");
                return true;
            case KeyEvent.KEYCODE_DPAD_RIGHT:
                key("right");
                return true;
            case KeyEvent.KEYCODE_DPAD_CENTER:
            case KeyEvent.KEYCODE_ENTER:
            case KeyEvent.KEYCODE_NUMPAD_ENTER:
            case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE:
            case KeyEvent.KEYCODE_MEDIA_PLAY:
            case KeyEvent.KEYCODE_MEDIA_PAUSE:
                key("ok");
                return true;
            case KeyEvent.KEYCODE_MENU:
                key("menu");           // toggles "HQ only" in the guide, opens the list in the player
                return true;
            default:
                return super.onKeyDown(keyCode, event);
        }
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) goImmersive();
    }

    @Override protected void onPause()  { super.onPause();  if (web != null) web.onPause(); }
    @Override protected void onResume() { super.onResume(); if (web != null) web.onResume(); }

    @Override
    protected void onDestroy() {
        if (web != null) {
            web.loadUrl("about:blank");
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
