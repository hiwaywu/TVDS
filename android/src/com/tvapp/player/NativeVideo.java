package com.tvapp.player;

import android.graphics.Color;
import android.graphics.Matrix;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.TextureView;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebView;
import android.widget.FrameLayout;

import androidx.media3.common.AudioAttributes;
import androidx.media3.common.C;
import androidx.media3.common.Format;
import androidx.media3.common.MediaItem;
import androidx.media3.common.PlaybackException;
import androidx.media3.common.Player;
import androidx.media3.common.VideoSize;
import androidx.media3.datasource.DefaultHttpDataSource;
import androidx.media3.exoplayer.DefaultRenderersFactory;
import androidx.media3.exoplayer.ExoPlayer;
import androidx.media3.exoplayer.analytics.AnalyticsListener;
import androidx.media3.exoplayer.hls.HlsMediaSource;
import androidx.media3.exoplayer.trackselection.DefaultTrackSelector;

import org.json.JSONObject;

import java.util.HashMap;
import java.util.Map;

/**
 * Native player for the channels the WebView cannot decode: HEVC video and Dolby AC-3 /
 * E-AC-3 (or MP2) audio. Media3 ExoPlayer decodes HEVC with the phone's hardware decoder and
 * the Dolby audio with Jellyfin's FFmpeg build (FfmpegAudioRenderer, picked up by
 * DefaultRenderersFactory when the platform has no decoder for the format).
 *
 * The picture is a TextureView in a black box that sits UNDER the WebView, at the rectangle
 * the page reports for its video area (nvRect). The page makes that area see-through, so its
 * own controls, gestures, sheets and the tuning card keep drawing on top. In the mini player
 * and picture-in-picture there is nothing to draw over the video, so the box moves above the
 * WebView instead (the list behind the mini player is opaque).
 *
 * Everything here runs on the main thread; Bridge posts its calls there.
 */
final class NativeVideo {

    private static final String TAG = "tvapp";
    private static final String UA = "Mozilla/5.0 (Linux; Android) TVDS/2 ExoPlayer";

    private final MainActivity act;
    private final WebView web;
    private final FrameLayout box;
    private final TextureView tex;
    private final Handler main = new Handler(Looper.getMainLooper());

    private ExoPlayer player;
    private int vw, vh;
    private float par = 1f;
    private String aspect = "contain";
    private String videoDecoder = "", audioDecoder = "";

    /** Snapshot for the page's Info tab and watchdog; read from the JS bridge thread. */
    volatile String info = "{}";

    private final Runnable tick = new Runnable() {
        public void run() {
            snapshot();
            main.postDelayed(this, 1000);
        }
    };

    NativeVideo(MainActivity a, FrameLayout root, WebView web) {
        this.act = a;
        this.web = web;
        box = new FrameLayout(a);
        box.setBackgroundColor(Color.BLACK);
        box.setOutlineProvider(null);              // translationZ below: no elevation shadow
        box.setVisibility(View.GONE);
        tex = new TextureView(a);
        box.addView(tex, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));
        tex.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> applyTransform());
        root.addView(box, 0, new FrameLayout.LayoutParams(0, 0));
        web.setOutlineProvider(null);
        web.setTranslationZ(1f);                    // the page is drawn over the box ...
    }

    boolean active() {
        return player != null;
    }

    /* ------------------------------------------------------------------ control */

    void play(String url, String referer, boolean best) {
        stop();
        DefaultRenderersFactory rf = new DefaultRenderersFactory(act)
                // platform decoders first, FFmpeg for what the phone cannot decode (AC-3, E-AC-3, MP2)
                .setExtensionRendererMode(DefaultRenderersFactory.EXTENSION_RENDERER_MODE_ON)
                .setEnableDecoderFallback(true);
        DefaultTrackSelector ts = new DefaultTrackSelector(act);
        ts.setParameters(ts.buildUponParameters()
                .setPreferredAudioLanguages("en", "yue", "zh")
                .setForceHighestSupportedBitrate(best));
        player = new ExoPlayer.Builder(act, rf).setTrackSelector(ts).build();
        player.setAudioAttributes(new AudioAttributes.Builder()
                .setUsage(C.USAGE_MEDIA)
                .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE)
                .build(), true);
        player.setVideoTextureView(tex);
        player.addListener(listener);
        player.addAnalyticsListener(decoders);

        DefaultHttpDataSource.Factory http = new DefaultHttpDataSource.Factory()
                .setUserAgent(UA)
                .setAllowCrossProtocolRedirects(true)
                .setConnectTimeoutMs(15000)
                .setReadTimeoutMs(20000);
        if (referer != null && referer.length() > 0) {
            Map<String, String> h = new HashMap<>();
            h.put("Referer", referer);
            http.setDefaultRequestProperties(h);
        }
        player.setMediaSource(new HlsMediaSource.Factory(http)
                .setAllowChunklessPreparation(true)
                .createMediaSource(MediaItem.fromUri(url)));
        player.prepare();
        player.setPlayWhenReady(true);

        act.setPageTransparent(true);
        box.setVisibility(View.VISIBLE);
        main.removeCallbacks(tick);
        main.post(tick);
        Log.i(TAG, "native play " + url);
    }

    void stop() {
        main.removeCallbacks(tick);
        if (player != null) {
            player.removeListener(listener);
            player.release();
            player = null;
        }
        vw = vh = 0;
        par = 1f;
        videoDecoder = audioDecoder = "";
        info = "{}";
        box.setVisibility(View.GONE);
        act.setPageTransparent(false);
    }

    void pause() {
        if (player != null) player.pause();
    }

    void resume() {
        if (player != null) player.play();
    }

    /** Back to the live edge (after a pause). */
    void live() {
        if (player == null) return;
        player.seekToDefaultPosition();
        player.play();
    }

    /** Where the page's video area is, in physical pixels; top = draw above the page. */
    void rect(int x, int y, int w, int h, boolean top) {
        if (player == null) return;
        if (w <= 0 || h <= 0) {
            box.setVisibility(View.INVISIBLE);
            return;
        }
        FrameLayout.LayoutParams lp = (FrameLayout.LayoutParams) box.getLayoutParams();
        if (lp.width != w || lp.height != h || lp.leftMargin != x || lp.topMargin != y) {
            lp.width = w;
            lp.height = h;
            lp.leftMargin = x;
            lp.topMargin = y;
            box.setLayoutParams(lp);
        }
        box.setTranslationZ(top ? 2f : 0f);
        box.setVisibility(View.VISIBLE);
    }

    /** contain = letterbox, cover = crop to fill, fill = stretch (same names as CSS object-fit). */
    void aspect(String mode) {
        aspect = mode == null ? "contain" : mode;
        applyTransform();
    }

    private void applyTransform() {
        int w = tex.getWidth(), h = tex.getHeight();
        if (w == 0 || h == 0 || vw == 0 || vh == 0) return;
        float va = vw * par / vh, wa = (float) w / h, sx = 1f, sy = 1f;
        if ("cover".equals(aspect)) {
            if (va > wa) sx = va / wa; else sy = wa / va;
        } else if (!"fill".equals(aspect)) {
            if (va > wa) sy = wa / va; else sx = va / wa;
        }
        Matrix m = new Matrix();
        m.setScale(sx, sy, w / 2f, h / 2f);
        tex.setTransform(m);
    }

    /* ------------------------------------------------------------------ events -> page */

    private void emit(String type, String detail) {
        web.evaluateJavascript("window.nvEvent && window.nvEvent(" + MainActivity.jsString(type) + ","
                + MainActivity.jsString(detail == null ? "" : detail) + ")", null);
    }

    private final Player.Listener listener = new Player.Listener() {
        @Override
        public void onPlaybackStateChanged(int state) {
            if (state == Player.STATE_BUFFERING) emit("buffering", null);
            else if (state == Player.STATE_ENDED) emit("error", "stream ended");
        }

        @Override
        public void onIsPlayingChanged(boolean playing) {
            if (playing) emit("playing", null);
            else if (player != null && !player.getPlayWhenReady()) emit("paused", null);
        }

        @Override
        public void onVideoSizeChanged(VideoSize s) {
            vw = s.width;
            vh = s.height;
            par = s.pixelWidthHeightRatio > 0 ? s.pixelWidthHeightRatio : 1f;
            applyTransform();
            emit("size", vw + "x" + vh);
        }

        @Override
        public void onPlayerError(PlaybackException e) {
            if (player != null && e.errorCode == PlaybackException.ERROR_CODE_BEHIND_LIVE_WINDOW) {
                // fell off the back of the live window: rejoin at the edge, no need to tell the page
                player.seekToDefaultPosition();
                player.prepare();
                return;
            }
            Log.i(TAG, "native error " + e.getErrorCodeName() + ": " + e.getMessage());
            emit("error", e.getErrorCodeName());
        }
    };

    private final AnalyticsListener decoders = new AnalyticsListener() {
        @Override
        public void onVideoDecoderInitialized(EventTime t, String name, long a, long b) {
            videoDecoder = name;
        }

        @Override
        public void onAudioDecoderInitialized(EventTime t, String name, long a, long b) {
            audioDecoder = name;
        }
    };

    private void snapshot() {
        if (player == null) return;
        try {
            JSONObject o = new JSONObject();
            Format v = player.getVideoFormat(), au = player.getAudioFormat();
            int state = player.getPlaybackState();
            o.put("state", state == Player.STATE_READY ? (player.isPlaying() ? "playing" : "paused")
                    : state == Player.STATE_BUFFERING ? "buffering" : state == Player.STATE_ENDED ? "ended" : "idle");
            o.put("pos", player.getCurrentPosition());
            long live = player.getCurrentLiveOffset();
            o.put("live", live == C.TIME_UNSET ? -1 : live);
            o.put("buf", player.getTotalBufferedDuration());
            o.put("w", vw);
            o.put("h", vh);
            if (v != null) {
                o.put("vmime", v.sampleMimeType == null ? "" : v.sampleMimeType);
                o.put("vbr", v.bitrate != Format.NO_VALUE ? v.bitrate : v.peakBitrate);
            }
            if (au != null) {
                o.put("amime", au.sampleMimeType == null ? "" : au.sampleMimeType);
                o.put("lang", au.language == null ? "" : au.language);
            }
            o.put("vdec", videoDecoder);
            o.put("adec", audioDecoder);
            info = o.toString();
        } catch (Exception ignored) {
        }
    }
}
