package com.tvapp.player;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.PictureInPictureParams;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import android.util.Rational;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.FrameLayout;
import android.graphics.Color;
import android.view.Window;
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
 * WebView shell around assets/index.html (hls.js) - the phone / tablet app.
 *
 * The WebView, not MediaPlayer, is the player: framework MediaPlayer rejects
 * CMAF/fMP4 HLS with error -1007, which is what ABC 7 and most modern station
 * feeds use.
 *
 * The page is always the bundled one. It looks for the PC server (server.py /
 * tvapp.exe) itself and, when one answers, takes the live catalogue, the TV guide
 * and the stream proxy from it; without one it plays the bundled catalogue directly.
 *
 * Native surface lives in Bridge.java (public class - private inner classes are
 * silently dropped by addJavascriptInterface).
 */
public class MainActivity extends Activity {

    private static final int REQ_PLAYLIST = 4711;
    private static final String TAG = "tvapp";
    private static final int BG = 0xFF08090E;      // page background
    private static final int BAR = 0xFF0B0C13;     // tab bar
    private WebView web;
    NativeVideo nv;                                // HEVC / Dolby channels (see NativeVideo)
    private boolean immersive = false;
    boolean playing = false;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Window w = getWindow();
        w.setStatusBarColor(BG);
        w.setNavigationBarColor(BAR);
        w.getDecorView().setBackgroundColor(BG);

        // root: [native video box, WebView]. The box only exists while a channel plays through
        // NativeVideo; the page is drawn over it and leaves the video area see-through.
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(BG);
        web = new WebView(this);
        root.addView(web, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(root);
        nv = new NativeVideo(this, root, web);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);                 // favourites, recents, settings
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(true);
        // the page lives on file:// and reads its own channels.json / logos.json, then talks
        // to the PC server and the stream hosts on http(s)
        s.setAllowFileAccessFromFileURLs(true);
        s.setAllowUniversalAccessFromFileURLs(true);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setTextZoom(100);                           // the layout is sized in CSS px already
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);

        WebView.setWebContentsDebuggingEnabled(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return !url.startsWith("file:");      // never navigate away from the app page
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

        web.setBackgroundColor(BG);
        web.addJavascriptInterface(new Bridge(this), "Android");

        String url = "file:///android_asset/index.html";
        String auto = getIntent() == null ? null : getIntent().getStringExtra("play");
        if (auto != null && auto.length() > 0) url += "?play=" + Uri.encode(auto);
        web.loadUrl(url);
        applyBars();
    }

    /* ------------------------------------------------------------------ page hooks */

    private void js(String code) {
        if (web != null) web.evaluateJavascript(code, null);
    }

    /** Fullscreen video hides the status and navigation bars; browsing shows them. */
    void setFullscreenBars(boolean on) {
        immersive = on;
        applyBars();
    }

    private void applyBars() {
        try {
            if (Build.VERSION.SDK_INT >= 30) {
                WindowInsetsController c = getWindow().getInsetsController();
                if (c == null) return;
                if (immersive) {
                    c.hide(WindowInsets.Type.systemBars());
                    c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                } else {
                    c.show(WindowInsets.Type.systemBars());
                }
            } else {
                getWindow().getDecorView().setSystemUiVisibility(immersive
                        ? View.SYSTEM_UI_FLAG_FULLSCREEN
                          | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                          | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        : 0);
            }
        } catch (Throwable ignored) {
        }
    }

    /** Screen stays on only while a channel is actually playing; also arms auto-PiP. */
    void setPlaying(boolean on) {
        playing = on;
        if (on) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if (Build.VERSION.SDK_INT >= 31 && canPip()) {
            try {
                setPictureInPictureParams(new PictureInPictureParams.Builder()
                        .setAspectRatio(new Rational(16, 9))
                        .setAutoEnterEnabled(on)
                        .build());
            } catch (Throwable ignored) {
            }
        }
    }

    boolean canPip() {
        return Build.VERSION.SDK_INT >= 26
                && getPackageManager().hasSystemFeature(PackageManager.FEATURE_PICTURE_IN_PICTURE);
    }

    void enterPip() {
        if (!canPip()) {
            Toast.makeText(this, "Picture-in-picture is not available on this device", Toast.LENGTH_SHORT).show();
            return;
        }
        try {
            enterPictureInPictureMode(new PictureInPictureParams.Builder()
                    .setAspectRatio(new Rational(16, 9)).build());
        } catch (Throwable e) {
            Log.i(TAG, "pip failed: " + e);
        }
    }

    private boolean inPip() {
        return Build.VERSION.SDK_INT >= 24 && isInPictureInPictureMode();
    }

    /** Home pressed while a channel plays: keep watching in a small window (Android 8-11). */
    @Override
    protected void onUserLeaveHint() {
        super.onUserLeaveHint();
        if (playing && Build.VERSION.SDK_INT >= 26 && Build.VERSION.SDK_INT < 31) enterPip();
    }

    @Override
    public void onPictureInPictureModeChanged(boolean inPip, Configuration cfg) {
        super.onPictureInPictureModeChanged(inPip, cfg);
        js("window.appPip && window.appPip(" + inPip + ")");
    }

    /* ------------------------------------------------------------------ playlist import */

    void openPlaylistPicker() {
        setPlaying(false);           // the picker is not a reason to shrink into PiP
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");
        i.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                "audio/x-mpegurl", "application/x-mpegurl", "application/vnd.apple.mpegurl",
                "text/plain", "text/*", "application/octet-stream"});
        try {
            startActivityForResult(i, REQ_PLAYLIST);
        } catch (Exception e) {
            Toast.makeText(this, "No file picker on this device", Toast.LENGTH_SHORT).show();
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
            js("window.tvImport && window.tvImport(" + jsString(sb.toString()) + ")");
        } catch (Exception e) {
            Toast.makeText(this, "Could not read that file: " + e.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    /** The page only needs a transparent WebView while the native player is under it. */
    void setPageTransparent(boolean on) {
        if (web != null) web.setBackgroundColor(on ? Color.TRANSPARENT : BG);
    }

    static String jsString(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"':  b.append("\\\""); break;
                case '\\': b.append("\\\\"); break;
                case '\n': b.append("\\n"); break;
                case '\r': b.append("\\r"); break;
                case '\t': b.append("\\t"); break;
                case ' ': b.append("\\u2028"); break;
                case ' ': b.append("\\u2029"); break;
                default:
                    if (c < 0x20) b.append(String.format("\\u%04x", (int) c));
                    else b.append(c);
            }
        }
        return b.append('"').toString();
    }

    /* ------------------------------------------------------------------ keys */

    private void key(String name) {
        js("window.tvKey && window.tvKey('" + name + "')");
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        switch (keyCode) {
            case KeyEvent.KEYCODE_BACK:
                // the page peels one layer per press (sheet, fullscreen, player, tab) and
                // answers false once it is on Home - only then does the app close
                web.evaluateJavascript("window.tvappBack ? window.tvappBack() : false", value -> {
                    if (!"true".equals(value)) finish();
                });
                return true;
            // Bluetooth remotes, keyboards and headset buttons
            case KeyEvent.KEYCODE_MEDIA_PREVIOUS:
            case KeyEvent.KEYCODE_CHANNEL_UP:
                key("up");
                return true;
            case KeyEvent.KEYCODE_MEDIA_NEXT:
            case KeyEvent.KEYCODE_CHANNEL_DOWN:
                key("down");
                return true;
            case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE:
            case KeyEvent.KEYCODE_MEDIA_PLAY:
            case KeyEvent.KEYCODE_MEDIA_PAUSE:
            case KeyEvent.KEYCODE_HEADSETHOOK:
                key("ok");
                return true;
            case KeyEvent.KEYCODE_MENU:
                key("menu");
                return true;
            default:
                return super.onKeyDown(keyCode, event);
        }
    }

    /* ------------------------------------------------------------------ lifecycle */

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) applyBars();
    }

    // PiP pauses the activity but the picture must keep running, so only a real stop
    // (app in the background, PiP window closed) ends the stream; coming back re-tunes it
    @Override
    protected void onPause() {
        super.onPause();
        if (web != null && !inPip()) web.onPause();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web != null) web.onResume();
    }

    @Override
    protected void onStop() {
        super.onStop();
        // the native player would keep playing behind the home screen; the page also stops it
        // (appPause) and re-tunes on the way back
        if (nv != null && !inPip()) nv.stop();
        js("window.appPause && window.appPause()");
        if (web != null) web.onPause();
    }

    @Override
    protected void onStart() {
        super.onStart();
        if (web != null) web.onResume();
        js("window.appResume && window.appResume()");
    }

    @Override
    protected void onDestroy() {
        if (nv != null) nv.stop();
        if (web != null) {
            web.loadUrl("about:blank");
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
