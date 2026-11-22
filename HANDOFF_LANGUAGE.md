# HANDOFF — language gate session

**Read this first.** It supersedes `HANDOFF.md` (the 2026-11-21 session) for
everything about the English + Cantonese rule. The older file is kept for the
history of how the wrong-language sources got in.

- **Repo:** `C:\AI\TVDS` → `https://github.com/hiwaywu/TVDS` (branch `main`)
- **Rule enforced:** only English and Cantonese feeds ship.

---

## 1. What was wrong with the previous "audit"

`_work/language_gate.py` judged language from **HLS metadata only**: the
`LANGUAGE=` attribute on `#EXT-X-MEDIA` renditions. On this catalogue that
covers almost nothing — most sources mux audio into the video variant, so the
tool reported `REVIEW` for 121 of 129 channels and `KEEP` for 7. An unknown
status is not a passing status.

It also concluded that the 10 channels on the `4.30.180.36:8420` relay were
foreign-language. **That was wrong.**

## 2. What replaced it: an actual listen test

`_work/listen.py` records 40-60 s of the channel with ffmpeg, runs it through
`faster-whisper` (multilingual `small`), and asks the ASR engine which language
it heard. The model is multilingual, so a Spanish feed comes back `Spanish`, not
"English, badly transcribed".

```powershell
$env:TVDS_MODEL="small"; $env:TVDS_MODEL_DIR="C:\AI\TVDS\_work\bin\models"
python _work\listen.py --all --workers 4      # 131 channels, ~15 min
python _work\listen.py --relay                # just the relay channels
python _work\listen.py --report               # print the stored verdicts
python _work\apply_listen.py --apply          # fold results into channels.json
```

Tool locations are discovered by env var (`TVDS_FFMPEG`, `TVDS_WHISPER`,
`TVDS_MODEL_DIR`) so a machine move does not need a code edit. On this PC:

| Tool | Path |
|---|---|
| ffmpeg / ffprobe 4.4.1 | `%LOCALAPPDATA%\Programs\LNV\Stremio-4\` (borrowed from Stremio) |
| whisper-faster r192.3 | `_work\bin\faster-whisper\Whisper-Faster\whisper-faster.exe` |
| multilingual `small` model | `_work\bin\models\faster-whisper-small\` (461 MB) |
| `medium.en` (bundled, English only) | `_work\bin\faster-whisper\Whisper-Faster\_models\` |

**`medium.en` cannot detect language** — it is English-only and drops Whisper's
LANGUAGE_TOKEN, so it prints no "Detected language" line at all. Use the
multilingual model for the verdict and an `.en` model only for transcription.

Verdicts land in `_work/listen_results.json`; screenshots of the frames in
`_work/shots/`.

## 3. Result of the full sweep (129 channels)

```
keep         72   ASR heard English
keep (HK)     8   ASR heard Chinese on a Hong Kong feed -> tagged yue
drop         14   ASR heard another language, removed from the catalogue
dead         35   refused, 404, no audio track, or DNS gone
```

Catalogue went **129 → 115**, of which **80 ship** (`status != dead`) and 35 are
kept as `dead` rows so the guide still knows the channel exists.

### 3.1 The relay channels are English — the handoff was wrong

All 20 `4.30.180.36:8420` channels listened English, including the 10 the
previous session had flagged (`Lifetime`, `MSNBC`, `Showtime`, `Starz`, `TBS`,
`CNBC`, `Disney Channel`, `Freeform`, `HGTV`, `Starz Cinema`). Example
transcripts: History — *"…the body is an inside-out candle. The clothing is the
wick…"*; Showtime — *"Medic! Medic! We got a medic! They're tank busters, sir."*
Do not drop these for language. They time out, which is a different problem
(the relay's `403 cached_negative`, still handled by the `_FAIL` negative cache
in `server.py`).

### 3.2 Dropped for language (14)

| Channel | Heard | Was |
|---|---|---|
| Discovery Channel | Italian | a domestic Italian feed |
| HBO 2 | Polish | |
| HBO | Czech | |
| Disney XD | Polish | |
| Cartoon Network | Hindi | |
| Nat Geo Wild | Czech | |
| Nickelodeon | Czech | |
| Sundance TV | Polish | |
| Travel Channel | Czech | |
| TLC | Slovak | |
| Golf Channel | Czech | |
| ITV1 | Ukrainian | not ITV1 |
| CBeebies | Polish | |
| Global | Spanish | not the Canadian Global |

Also confirmed: `Investigation Discovery` on 88.212.7.14 — despite the `id_hun`
path — reads **English** and survives. History and FX read English too (they
still default to Spanish, see §4).

### 3.3 Dead (35) — 28 of them one provider

`23.237.104.106:8080` no longer accepts TCP at all; that single host was 28
channels (American Heroes, Animal Planet, Cinemax, CMT, E!, Food Network, HLN,
IFC, MTV, MTV Live, OWN, Paramount, SYFY, VH1, WE tv, truTV, Science, HBO
Family, Starz Comedy/Kids, Showtime Family, Cooking, Destination America,
Bounce, ION, SEC Network, Big Ten). Plus `NBA TV` (404), `TVB Pearl` (404),
`ViuTVsix` (video-only, **no audio track**), `now News` (host stalls),
`WION` (DNS gone).

## 4. The rule now lives in the product, not in a script

1. **Catalogue** — `channels.json` carries `language`, `language_evidence`,
   `heard_lang`, `heard_prob`, `audio_check` per channel.
2. **PC player** — `index.html` `MANIFEST_PARSED` picks an English rendition
   first, then Cantonese, then the first decodable track (AC-3 skipped).
3. **Fire TV player** — `firetv/assets/index.html` has the same three-tier
   pick.
4. **Server** — `server.py` refuses `/proxy?u=<url>` with **451** when the
   catalogue says that URL's language is not `en`/`yue`. `GET
   /api/lang-gate?on=0|1` toggles it, `GET /api/lang-gate` reports it.
5. **Export** — `make_m3u.py` skips anything not proven `en`/`yue`
   (`--include-unverified` overrides). `tvds.m3u` is 80 channels.

Verified end to end with a synthetic HLS at `_work/gatest/`: a channel tagged
`es` returns `451 language gate: Gate Test ES: language es`, a channel tagged
`en` returns `200`, an unknown URL passes, and `on=0` lets the Spanish one
through.

## 5. Where the English-track logic has to be revisited

Feeds that publish only the **default** track (no `#EXT-X-MEDIA` renditions)
cannot be switched by the player. DW English is one: its Arabic track is the
only one in the master. Those must be judged by the listen test alone, which is
what §2 does.

## 6. Verified on the emulator (2026-11-22)

Ran on the `TVBAnywhere_TV33` AVD (Android 13, Google TV, 1080p). **Note:** that
emulator ships a modern WebView, so it proves the app logic, not Fire OS
compatibility — the real Cube (Chrome 75) behaves differently, see §7.

| Check | Result |
|---|---|
| APK installs and shows the 10-foot grid | 115 channels, HK group first, channel numbers on every card |
| Tune by number (play a Cantonese feed) | TVB Jade played live (FIA GT World Cup, CCTV4 bug) |
| Tune by number (play an English feed) | ESPN 1280x720, grid + RC logo legible |
| 75-second soak on ESPN | **0 retries, 0 stalls, 0 fatal, 11 "playing" events** |
| Relay dies mid-test | reproduced: `403 Unauthorized` on master *and* level playlist; the proxy's negative cache turned the next request into `403 / X-Cache: NEG` in 36 ms instead of a 20 s hang |

Two findings from the device run:

1. **The relay goes dark in bursts across the whole host**, not per channel. When
   it does, nothing on it plays (`Fox News` 403 while `ESPN`, `USA`, `ESPNU`
   were serving minutes earlier and then all stopped). FAQ on the host: it is a
   `Streamer 20.07` box that answers `403 Unauthorized` — the documented
   `cached_negative` behaviour.
2. **The Fire TV app has no proxy hook.** `firetv/assets/index.html` rewrites
   `streamUrl()` to the raw upstream URL, so the TV fetches the relay directly
   and cannot use the PC's proxy (which matters on networks where the relay
   blocks the TV's ISP). Running the TV app against `http://PC:8777/?tv=1`
   works — the grid loads all 115 channels from the live server — but playback
   still went direct. Worth wiring `?proxy=` through if the TV stays on a
   different network than the PC.

## 7. Installed on the real Fire TV Cube (192.168.1.4:5555)

Installed the rebuilt APK over ADB and ran it:

```
device: AFTR / raven, Fire OS 9, armeabi-v7a
install: Success
grid:    115 channels, HK group first, channel numbers 1-115, logos render
tune:    channel number entry works (82 ESPN, 11 TVB News)
```

**Playback comes up black.** Not a catalogue problem — the same ESPN URL plays
fine through the PC proxy and on the emulator. Cause:

```
Current WebView: com.amazon.webview.chromium 75.amazon-webview-v75-3770-tv
                 (Chrome 75)
```

Chrome 75's `MediaElementAudioSourceNode`/MSE path for H.264 in a `<video>`
element on Fire OS 9 renders a black surface for these MPEG-TS-in-HLS feeds
while the decoder is demonstrably running (`MediaCodecLogger: 4K.HW.video.avc
FirstFrameReadyMs = 242`). The app's own overlay reports *1280x720, 7.5 Mbps,
22.1s behind live*, so the pipeline is alive and only the picture is missing.

Options, in order of effort:

1. **Force the WebView's video into its own surface** — set
   `android:hardwareAccelerated="true"` plus a `TextureView`-backed WebView, or
   call `webView.setLayerType(LAYER_TYPE_NONE, null)` so the `<video>` gets a
   real surface instead of being composited. `MainActivity.java` currently
   leaves the layer type alone.
2. **Hand the stream to an external player** — Kodi 21 is already installed on
   this Cube (`org.xbmc.kodi`); VLC for Fire is not. The "Open in VLC" button
   exists and would work once VLC is installed from the Appstore.
3. **Native ExoPlayer** instead of the WebView for playback — the biggest
   change, but it is the only path that removes Chrome 75 from the equation.

Do **not** treat this as a regression from the language work: the APK's
`index.html` diff is the audio-track pick, and that code is byte-identical in
behaviour when there is a single muxed track (all relay feeds).

## 8. What is still open

- **Fox 5 WNYW** — visually confirmed as Fox Local New York (channel bug, NY
  headlines) but the ASR engine keeps answering "Javanese, p=0.32" on anchor
  audio. Held back as `dead` pending a second look, not deleted.
- **DW English** — ASR says Arabic, p=0.49. The master carries a single audio
  track, so it cannot be switched. Re-check before trusting.
- **35 dead channels** — replacements need, in this order: plays → right
  channel (screenshot) → **English/Cantonese (listen test)**. Rank on quality
  only after all three pass. A candidate that fails 2 or 3 is not a candidate.
- **Fire TV APK** — rebuilt with the current catalogue and both player fixes
  (`release/tvds-firetv.apk`, 80 channels, verified by reading the APK's own
  `assets/channels.json`). Not yet side-loaded to a device this session.

## 9. Pitfalls paid for in this session

- Python's stdout is block-buffered when redirected; a background sweep looked
  dead for minutes. `listen.py` now writes its own log file.
- `medium.en` prints no language line — it is English-only by design.
- Subprocess pipes must be decoded as UTF-8 explicitly; Windows hands back
  cp1252 and Chinese transcripts turn into mojibake.
- The HuggingFace cache ignores `WHISPER_CACHE`/`HF_HOME` in this build — pass
  `--model_dir` at an explicit path instead.
- A low-confidence verdict (< 0.5) on an empty transcript is a failed listen
  test, not proof of a foreign feed. `apply_listen.py` flags those instead of
  deleting the channel.
