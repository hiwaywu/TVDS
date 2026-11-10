package com.tvapp.firetv;

import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.webkit.JavascriptInterface;
import android.widget.Toast;

import java.lang.ref.WeakReference;

/**
 * JS bridge exposed to the WebView as `Android`.
 * Public top-level class on purpose: private inner classes are silently skipped by
 * addJavascriptInterface on newer WebView builds.
 */
public class Bridge {

    private static final String VLC = "org.videolan.vlc";
    private final WeakReference<MainActivity> act;

    public Bridge(MainActivity a) {
        this.act = new WeakReference<>(a);
    }

    /** Hand the stream to VLC when installed (it decodes HEVC / AC-3), else a chooser. */
    @JavascriptInterface
    public void openExternal(final String url, final String title) {
        final MainActivity m = act.get();
        if (m == null) return;
        m.runOnUiThread(new Runnable() {
            public void run() {
                Intent i = new Intent(Intent.ACTION_VIEW);
                i.setDataAndType(Uri.parse(url), "video/*");
                if (title != null) i.putExtra("title", title);
                try {
                    if (hasVlc(m)) {
                        i.setPackage(VLC);
                        m.startActivity(i);
                    } else {
                        m.startActivity(Intent.createChooser(i, "Open stream with"));
                    }
                } catch (Exception e) {
                    Toast.makeText(m, "No video player installed - get VLC from the Appstore",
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
    public void exit() {
        final MainActivity m = act.get();
        if (m == null) return;
        m.runOnUiThread(new Runnable() {
            public void run() { m.finish(); }
        });
    }

    @JavascriptInterface
    public String device() {
        return Build.MANUFACTURER + " " + Build.MODEL;
    }

    @JavascriptInterface
    public String version() {
        return "firetv 1.0";
    }
}
