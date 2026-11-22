package com.tvapp.firetv;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.webkit.ConsoleMessage;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/**
 * Fire TV shell around assets/index.html (hls.js in a WebView).
 *
 * Key routing:
 *   D-pad + Select  -> left to the WebView, which delivers them to JS as Arrow* / Enter keydown.
 *   Back, Menu, media and channel keys -> intercepted here and sent to window.tvKey(name),
 *   because WebView either swallows them (Back, Menu) or does not map them at all (media keys).
 */
public class MainActivity extends Activity {

    private static final String TAG = "tvds";
    private WebView web;
    private boolean pageReady = false;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        web = new WebView(this);
        setContentView(web, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        web.getRootView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(true);
        s.setAllowFileAccessFromFileURLs(true);
        s.setAllowUniversalAccessFromFileURLs(true);
        s.setSupportZoom(false);
        s.setTextZoom(100);
        s.setUseWideViewPort(true);
        s.setLoadWithOverviewMode(true);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);

        WebView.setWebContentsDebuggingEnabled(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView view, String url) {
                pageReady = true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage m) {
                Log.i(TAG, "console " + m.messageLevel() + ": " + m.message()
                        + " @" + m.sourceId() + ":" + m.lineNumber());
                return true;
            }
        });

        web.setBackgroundColor(0xFF080A0D);
        web.setFocusable(true);
        web.setFocusableInTouchMode(true);
        web.addJavascriptInterface(new Bridge(this), "Android");

        String auto = getIntent() == null ? null : getIntent().getStringExtra("play");
        String url = "file:///android_asset/index.html";
        if (auto != null && auto.length() > 0) url += "?play=" + Uri.encode(auto);
        web.loadUrl(url);
        web.requestFocus();
    }

    /** Remote keys that JS cannot see on its own. Returns the name, or null to let WebView handle it. */
    private static String keyName(int code) {
        switch (code) {
            case KeyEvent.KEYCODE_BACK:                return "back";
            case KeyEvent.KEYCODE_MENU:                return "menu";
            case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE:
            case KeyEvent.KEYCODE_HEADSETHOOK:         return "playpause";
            case KeyEvent.KEYCODE_MEDIA_PLAY:          return "play";
            case KeyEvent.KEYCODE_MEDIA_PAUSE:         return "pause";
            case KeyEvent.KEYCODE_MEDIA_STOP:          return "stop";
            case KeyEvent.KEYCODE_MEDIA_REWIND:
            case KeyEvent.KEYCODE_MEDIA_PREVIOUS:      return "rew";
            case KeyEvent.KEYCODE_MEDIA_FAST_FORWARD:
            case KeyEvent.KEYCODE_MEDIA_NEXT:          return "ff";
            case KeyEvent.KEYCODE_CHANNEL_UP:
            case KeyEvent.KEYCODE_PAGE_UP:             return "chup";
            case KeyEvent.KEYCODE_CHANNEL_DOWN:
            case KeyEvent.KEYCODE_PAGE_DOWN:           return "chdown";
            case KeyEvent.KEYCODE_LAST_CHANNEL:        return "last";
            case KeyEvent.KEYCODE_GUIDE:               return "guide";
            case KeyEvent.KEYCODE_INFO:                return "info";
            default:                                   return null;
        }
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent e) {
        final String name = keyName(e.getKeyCode());
        if (name == null || web == null) return super.dispatchKeyEvent(e);
        // act on key-down (repeats allowed for channel zapping); swallow the matching up
        if (e.getAction() == KeyEvent.ACTION_DOWN) {
            if (!pageReady) {
                if ("back".equals(name)) finish();
                return true;
            }
            final boolean isBack = "back".equals(name);
            if (isBack && e.getRepeatCount() > 0) return true;
            web.evaluateJavascript("window.tvKey ? window.tvKey('" + name + "') : false", value -> {
                // JS returns false when there is nothing left to close: Back then leaves the app
                if (isBack && !"true".equals(value)) finish();
            });
        }
        return true;
    }

    private void js(String code) {
        if (web != null && pageReady) web.evaluateJavascript(code, null);
    }

    @Override
    protected void onPause() {
        super.onPause();
        // Fire TV rule: Home / sleep must stop playback, not leave audio running behind the launcher
        js("window.tvLifecycle && window.tvLifecycle('pause')");
        if (web != null) web.onPause();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web != null) {
            web.onResume();
            web.requestFocus();
        }
        js("window.tvLifecycle && window.tvLifecycle('resume')");
    }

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
