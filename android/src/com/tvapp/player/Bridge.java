package com.tvapp.player;

import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.net.Uri;
import android.os.Build;
import android.util.Log;
import android.webkit.JavascriptInterface;
import android.widget.Toast;

import java.lang.ref.WeakReference;

/**
 * JS bridge exposed to the WebView as `Android`.
 *
 * Must be a PUBLIC top-level class: private inner classes are silently skipped by
 * addJavascriptInterface on newer WebView builds, which looks exactly like "the
 * button does nothing".
 */
public class Bridge {

    static final String VLC = "org.videolan.vlc";
    private final WeakReference<MainActivity> act;

    public Bridge(MainActivity a) {
        this.act = new WeakReference<>(a);
    }

    private void ui(final Runnable r) {
        MainActivity m = act.get();
        if (m != null) m.runOnUiThread(r);
    }

    /** Hand the stream to VLC when installed (it decodes HEVC / AC-3), else a chooser. */
    @JavascriptInterface
    public void openExternal(final String url) {
        final MainActivity m = act.get();
        if (m == null) return;
        ui(new Runnable() {
            public void run() {
                m.setPlaying(false);      // leaving for another player is not a reason for PiP
                Intent i = new Intent(Intent.ACTION_VIEW);
                i.setDataAndType(Uri.parse(url), "video/*");
                try {
                    if (hasVlc(m)) {
                        i.setPackage(VLC);
                        m.startActivity(i);
                    } else {
                        m.startActivity(Intent.createChooser(i, "Open stream with"));
                    }
                } catch (Exception e) {
                    Toast.makeText(m, "No video player installed - get VLC from the Play Store",
                            Toast.LENGTH_LONG).show();
                }
            }
        });
    }

    @JavascriptInterface
    public boolean hasVlc() {
        MainActivity m = act.get();
        return m != null && hasVlc(m);
    }

    private static boolean hasVlc(MainActivity m) {
        try {
            m.getPackageManager().getPackageInfo(VLC, 0);
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    @JavascriptInterface
    public void pickPlaylist() {
        final MainActivity m = act.get();
        if (m == null) return;
        ui(new Runnable() {
            public void run() { m.openPlaylistPicker(); }
        });
    }

    /** "landscape" (fullscreen button), "portrait" (leaving fullscreen) or "auto" (follow the sensor). */
    @JavascriptInterface
    public void setOrientation(final String mode) {
        final MainActivity m = act.get();
        if (m == null) return;
        ui(new Runnable() {
            public void run() {
                try {
                    Log.i("tvapp", "setOrientation(" + mode + ")");
                    if ("landscape".equals(mode)) {
                        m.setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
                    } else if ("portrait".equals(mode)) {
                        m.setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
                    } else {
                        // respects the user's rotation lock
                        m.setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_FULL_USER);
                    }
                } catch (Exception ignored) {
                }
            }
        });
    }

    @JavascriptInterface
    public void setImmersive(final boolean on) {
        final MainActivity m = act.get();
        if (m == null) return;
        ui(new Runnable() {
            public void run() { m.setFullscreenBars(on); }
        });
    }

    @JavascriptInterface
    public void setPlaying(final boolean on) {
        final MainActivity m = act.get();
        if (m == null) return;
        ui(new Runnable() {
            public void run() { m.setPlaying(on); }
        });
    }

    @JavascriptInterface
    public boolean canPip() {
        MainActivity m = act.get();
        return m != null && m.canPip();
    }

    @JavascriptInterface
    public void enterPip() {
        final MainActivity m = act.get();
        if (m == null) return;
        ui(new Runnable() {
            public void run() { m.enterPip(); }
        });
    }

    @JavascriptInterface
    public void copy(final String text, final String label) {
        final MainActivity m = act.get();
        if (m == null) return;
        ui(new Runnable() {
            public void run() {
                try {
                    ClipboardManager cm = (ClipboardManager) m.getSystemService(Context.CLIPBOARD_SERVICE);
                    cm.setPrimaryClip(ClipData.newPlainText(label == null ? "tvds" : label, text));
                    Toast.makeText(m, "Link copied", Toast.LENGTH_SHORT).show();
                } catch (Exception e) {
                    Toast.makeText(m, "Clipboard failed", Toast.LENGTH_SHORT).show();
                }
            }
        });
    }

    @JavascriptInterface
    public String device() {
        return Build.MANUFACTURER + " " + Build.MODEL + " · Android " + Build.VERSION.RELEASE;
    }

    @JavascriptInterface
    public String version() {
        MainActivity m = act.get();
        try {
            return m == null ? "2.0" : m.getPackageManager().getPackageInfo(m.getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "2.0";
        }
    }

    @JavascriptInterface
    public String ping() {
        return "ok";
    }
}
