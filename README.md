# TVDS

Live TV, sourced and verified by script, served locally, and shipped as an Android app.

**111 channels, each one proved to be English or Cantonese by listening to it, all 720p or 1080p.** Every
channel in the catalogue carries the transcript that earned it its slot: a 40-second
sample is recorded and run through Whisper, and the language the model hears is written
back as `language` + `language_evidence`. Anything that came back Spanish, Italian,
Polish, Czech, Slovak, Korean or Hindi was removed, not muted. See
[HANDOFF_LANGUAGE.md](HANDOFF_LANGUAGE.md) for the full run and
[SOP.md](SOP.md) for the pipeline.

**2026-11-28: 40 channels added from free, official streams** (broadcasters' own free
streams and free ad-supported channels such as Pluto TV; no relays, no token guessing).
Each passed the same gates: H.264 at 720p or better with a real 2–6 Mbps measured from a
downloaded segment, a 35–75 s sample that Whisper heard as English (the opening words are
stored in `language_evidence`), and a live frame showing the channel it claims to be:

| Group | Added |
|---|---|
| News | ABC News Live, Scripps News, LiveNOW from FOX, Reuters TV, Dateline 24/7, TODAY All Day, ABC News (Australia), India Today, TRT World; DW English and WION revived with official streams |
| Canada | Global News National, Toronto, BC, Calgary, Edmonton, Montreal |
| Sports | FIFA+, NFL Channel, PGA Tour, beIN SPORTS XTRA, Red Bull TV, Outside TV, Stadium, NBC Sports NOW, TSN The Ocho |
| Entertainment (new) | Buzzr, Charge!, Bounce XL, ION Plus, Dove Channel, Tastemade, Gusto TV, FailArmy, Forensic Files, Hell's Kitchen, MythBusters, Star Trek, Baywatch, Antiques Roadshow UK |

Turned away: NHK World and Arirang (Whisper heard Japanese / Korean on the feeds available),
Pet Club TV (Mandarin, not Cantonese), The Pet Collective (no speech to prove a language),
Top Gear and Unsolved Mysteries (0.7 Mbps), World Poker Tour (684p), and a "FOX Weather" stream that was really KTVU
San Francisco. **No Cantonese channel could be added**: RTHK TV 34/35, HOY, TDM (Macau) and
the other Hong Kong services only stream to Hong Kong / Macau addresses. Pluto TV channels are
reached through the `jmp2.uk` session redirect and follow Pluto's regional line-up, so they
may not all play outside the US.

**Quality rule: 720p or 1080p only.** Channels whose best stream is below 720p were taken out
of the shipping list (`status: dead`, the reason in `status_note`): FX (540p), AMC (432p),
Disney Junior (576p), NFL Network (432p), Sky News (576p), CTV (480p, and not CTV at all),
CP24 (432p) and CityNews Edmonton (540p; the same Alberta feed as CityNews Calgary, which
stays at 720p). No free official stream at 720p+ exists for them; they come back when one is
found. TRT World streams at 1440p and is kept.

Every channel also carries a measured **tier**, so the grid can be read at a glance:

| tier | means |
|---|---|
| `hq` | 1080p+, ≥ 3 Mbps, starts in under 1.5 s — the **HQ only** button keeps just these |
| `ok` | ≥ 720p and a sane bitrate, or a 1080p feed that takes a moment to start |
| `low` | 576p/540p/432p, or a bitrate under ~1.5 Mbps, or a slow start |
| `dead` | the playlist itself no longer answers |

A local proxy handles the CORS and Referer problems that make public relays unplayable in a
browser. The Android app is a 7.2 MB signed APK built with the SDK tools alone (no Gradle,
no Android Studio).

**Full write-up, including every bug and its fix: [SOP.md](SOP.md).**
**The language rule, and what it removed: [HANDOFF_LANGUAGE.md](HANDOFF_LANGUAGE.md).**

---

## Full build log

[SOP_TVDS_Live_TV_Pipeline.md](SOP_TVDS_Live_TV_Pipeline.md) is the complete, re-runnable write-up:
sourcing rules, the verification gate, audio/bitrate measurement, the proxy and its latency
numbers, the player, the guide matching rules and their failure, packaging, publishing, and
every bug that cost a rebuild.

## Fire TV / Fire TV Cube app

`release\tvds-firetv.apk` — a separate TV app (package `com.tvapp.firetv`), not the phone UI.
It shows up in **Your Apps & Channels** with its own banner and is driven entirely by the remote.

| Where | Key | Does |
|---|---|---|
| Home | ◀ ▶ ▲ ▼ | move between the category rail and the channel grid |
| Home | OK | watch the focused channel |
| Home | MENU | add / remove favourite |
| Anywhere | 0–9 | tune by channel number (shown on every card) |
| Watching | ▲ ▼ (also ⏪ ⏩, CH+/CH−) | previous / next channel in the list you came from |
| Watching | ◀ | channel list over the video |
| Watching | ▶ | info banner: resolution, bitrate, delay behind live |
| Watching | OK or MENU | options: channels, favourite, quality, aspect, open in VLC, stop |
| Watching | ⏯ | pause; pressing it again resumes at the live edge |
| Anywhere | BACK | close overlay → home → rail → exit |

Channel logos are bundled in the APK (`firetv/assets/logos/`, sourced from the iptv-org
database), so they load offline. `logos.json` also stores a brand colour for each channel,
which drives the background glow behind the focused card, and a `light` flag that puts dark
logos on a light tile. After changing the channel list, rerun `firetv/tools/match_logos.py`
and then `fetch_logos.py`.

Pressing Home stops the stream, and coming back re-tunes it. HEVC channels and channels with
AC-3/MP2 audio (marked *needs VLC*) can't be decoded by hls.js. They show a prompt that hands the
stream to VLC (install *VLC for Fire* from the Appstore).

Build and sideload (Fire TV: Settings → My Fire TV → Developer options → ADB debugging on):

```powershell
cd firetv
powershell -ExecutionPolicy Bypass -File .\build-firetv.ps1 -Install 192.168.1.13
```

## Windows PC app

`release\tvapp.exe` â€” one file, 12 MB, **no Python and no browser tab**. Double-click it and a
chromeless app window opens on the channel list; close the window and the local proxy exits
with it.

```powershell
.\release\tvapp.exe                       # app window in Chrome (falls back to Edge/Firefox)
.\release\tvapp.exe --browser chrome      # pin the browser; remembered for next launch
.\release\tvapp.exe --browser edge        # Brave / Vivaldi / Firefox also accepted
.\release\tvapp.exe --browser default     # hand the URL to the system default browser
.\release\tvapp.exe --port 9000           # different port
```

Browser order for `auto` (the default): **Chrome â†’ Brave â†’ Vivaldi â†’ Edge â†’ Firefox**. Chromium
browsers get a real `--app=` window with a throwaway profile (so closing it ends the proxy);
Firefox has no app mode, so it opens `-kiosk` with its own profile (`--windowed` for a normal
window instead). If the requested browser is missing, the exe silently uses the next one
installed rather than dropping you into a browser tab.

First launch may raise *Windows protected your PC* (unsigned binary): **More info â†’ Run anyway**.

Rebuild it after changing the channel list:

```powershell
cd pc
powershell -ExecutionPolicy Bypass -File .\build-pc.ps1     # -> release\tvapp.exe
```

### No sound on one channel?

Nothing is wrong with the player â€” the metadata bar now tells you which case you hit:

| Pill | Meaning | What to do |
|---|---|---|
| `AAC` | normal, browser decodes it | nothing |
| `AC-3 Â· VLC` / `MP2 Â· VLC` (orange) | the feed's audio is Dolby / MPEG-1 audio, which Chromium has no decoder for | press **VLC** |
| `no audio` (red) | the relay publishes a **video-only** stream | pick another feed |

The audio codec of every channel is measured with ffprobe and stored as `"audio"` in
`channels.json` (`python audio_scan.py` refreshes it). Re-check with:

```powershell
python audio_scan.py --workers 10          # tag every channel
python audio_scan.py --unknown             # retry the ones that timed out
python audio_scan.py --drop-silent         # additionally remove video-only feeds
```

## Desktop (browser tab, source checkout)

```powershell
# one click â€” prefers release\tvapp.exe when it exists
tvapp.bat
# or
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

Open <http://127.0.0.1:8777>. Keys: `â†‘`/`â†“` channel, `f` fullscreen, `m` mute, `r` reload,
`a` toggle MAX/AUTO quality, `c` cycle captions (off â†’ track 1 â†’ track 2 â†’ off). The **VLC**
button hands a stream to VLC for HEVC / AC-3 feeds.

Captions: off by default. The **CC** button in the bar (or `c`) turns the feed's WebVTT
renditions on; `video::cue` pins them at 20px so a broadcaster's own styling cannot blow them
up to fill the frame. `?cc=0` in the URL forces the first track on for a given channel.

## TV guide

**Guide** in the bar (or `g`) opens a channel-grid EPG: channel column pinned on the left,
a 4-hour time ruler across the top, programme blocks on each row with the current one
highlighted. Click any block to tune that channel; **Now** scrolls back to the present. The
playing channel's current programme also shows in the bottom bar.

Listings are English throughout. Sources, best first:

| Source | Covers |
|---|---|
| **myTV SUPER** (TVB's own guide API) and **RTHK's English timetable** | TVB Jade (and Jade North America), TVB News, TVB Pearl, RTHK TV 31/32/33: English titles instead of the Chinese ones the XMLTV dumps carry |
| **epgshare01** provider rips | US, US locals, US sports, UK, Canada, Hong Kong |
| **epg.pw** | the same countries, as a fallback |
| **i.mjh.nz** Pluto, Roku and Samsung TV Plus guides | streaming-only channels with no cable listing (NBC News NOW, BBC Food, BBC Home & Garden) and streams that are the 24/7 streaming edition of a channel rather than its broadcast (CBS News New York, Bloomberg TV+, Love Nature international). Used last, so they only fill gaps or take a channel pinned to them |

`epg.py` streams the XMLTV files with `iterparse`, keeps a 36-hour window and writes compact
JSON indexes; the server refreshes them in the background once a day and serves `/api/epg`.
The English Hong Kong entries are pinned in `guide_map.json`; if TVB or RTHK is unreachable the
pin finds nothing and the Chinese listing is used as before.

```powershell
python epg.py --refresh                 # rebuild the indexes now (~330 MB download, ~80 s)
python epg.py --query "CNN"             # what the index says for a channel
python make_guide.py --out guide.json   # the compact file the phone app downloads
python guide_check.py                   # live frame vs listing for every channel (needs ffmpeg)
```

**Online guide for the apps.** `.github/workflows/guide.yml` runs `epg.py --refresh` and
`make_guide.py` every 6 hours on GitHub and force-pushes the result to the `guide` branch
(one commit, replaced each run). The phone app downloads
`https://raw.githubusercontent.com/hiwaywu/TVDS/guide/guide.json` (140 KB, 28 KB compressed:
1 hour back, 30 hours ahead), so it has a guide without the PC; it keeps the last copy for
offline use and prefers the PC's own guide when the PC is connected. Run the workflow by hand
from the Actions tab (*TV guide* → *Run workflow*).

**Checked against the picture.** Two providers agreeing proves nothing if the stream is a
different feed from the one they describe, so `guide_check.py` grabs a live frame of every
channel and lays it next to what the guide says is on (now, before, after, and 3 hours ago for
a West Coast feed). The check of 2026-11-27 (43 channels reachable, two samples for each
suspect) found and fixed:

| Channel | The stream actually is | Fix |
|---|---|---|
| CBS 2 New York | CBS News New York, the 24/7 news stream | pinned to the *CBS News New York* listing (Pluto / Roku) |
| Bloomberg TV, Bloomberg Originals | both Bloomberg TV+ | pinned to *Bloomberg TV+* (Pluto: real titles) |
| Love Nature | the international feed | pinned to *Love Nature English* (Roku) |
| PBS | the Pacific feed, 3 hours behind | `"@offset": {"PBS": 180}` in `guide_map.json` |
| CityNews Toronto / Calgary / Vancouver / Edmonton | CityNews 24/7 rolling local news, which has no schedule | listings hidden |
| ABC 7 WABC | ABC7's own 24/7 stream ("The Loop"), matching no listing | listings hidden |
| Disney Junior | a regional feed matching neither US East, US Pacific nor UK | listings hidden |
| CTV | **not CTV**: Calabasas (California) community TV | listings hidden; the stream needs replacing |

`"@offset"` minutes are added to your own *Sync* nudge, never replaced by it. 36 channels
could not be checked from the test machine because their relays refused it (the
`4.30.180.36:8420` group, the Hong Kong `jdshipin` relays and the sports relay); re-run
`python guide_check.py` on the PC to look at those.

Coverage of the 111 shipping channels: **92** (CityNews Toronto / Calgary / Vancouver, ABC 7 and ION Plus are hidden on purpose; Global News, Reuters, India Today, ABC News (Australia), WION and TSN The Ocho publish no matching schedule). No English listing
exists for HOY TV 77, HOY Info 78 (their own guide is Chinese only) and Sky News Weather.
ViuTV's listing is English except for a few local shows.

Matching is strict and country-aware: a channel only takes a listing whose display name is
its own name (bar an `HD`/`East` suffix), an explicit alias, or a pin in `guide_map.json`
(its `@country` block moves a channel such as Sky News into the UK file). Loose substring
matching is never used — a wrong schedule is worse than no schedule.

Channels with no published schedule show `no guide listings` — the guide never invents a
programme.

Every row also prints what the channel measured (`1080p · 4.7 Mbps · 0.4 s start`) and a
tier dot: green `hq`, blue `ok`, amber `low`, red `offline`. **HQ only** (`h`) keeps the grid
to the `hq` set.

Requirements: Python 3.8+ on PATH, and a browser with hls.js support (any Chromium/Firefox).
VLC is optional.

## Android phone & tablet app

`release\tvapp.apk` — package `com.tvapp.player`, version 2.5, Android 6.0+, 7.7 MB (channel logos
and the HEVC / Dolby player included).
Copy it to the phone and tap it (allow *Install unknown apps*), or:

```powershell
adb install -r release\tvapp.apk
```

> **Upgrading from 1.x:** the `release\tvapp.apk` for 2.0 was built on another machine, so its
> debug key differs from 1.x and Android refuses to install it over the old app ("App not
> installed"). Either uninstall the old **TV** app first (`adb uninstall com.tvapp.player`), or
> rebuild with `build-apk.ps1` on the PC that built 1.x: it reuses that `debug.keystore` and
> upgrades in place.

A touch UI built like a modern IPTV app, in portrait and landscape:

| Tab | What it shows |
|---|---|
| **Home** | a swipeable hero (continue watching, favourites, top pick per category), then rows of channel cards per category with the show on air and its progress |
| **Live TV** | search (channel, category, number or show), category chips, every channel with its logo, number, FHD/HD badge and what is on now; ☆ pins it |
| **Guide** | a scrollable English timeline of the next 6 hours with a live "now" line, downloaded from GitHub (no PC needed, see *TV guide* above) |
| **Favourites** | the pinned channels |
| **Settings** | quality (Best / Auto), buffer (Live / Smooth / Deep), picture (Fit / Zoom / Stretch), captions, offline channels, M3U / stream import, PC server address |

The player opens over the list. While a channel connects it shows that channel's logo and
colours (and "Reconnecting · attempt n of 8" if the relay is refusing), not a black box.
Portrait puts the show on air, its progress and action chips (favourite, pop out, audio &
subtitles, sleep timer, VLC) under the picture, with three tabs: **Channels** (the list you came
from), **Schedule** (the rest of the day on this channel) and **Info** (resolution, bitrate,
codec, delay behind live, buffer, source). Fullscreen shows the channel at the top and the show,
its times and a progress bar, and what's next at the bottom. Picking or switching a channel
shows only the picture: the controls appear when you tap it (or pause, or a stream fails).

| Gesture on the picture | Does |
|---|---|
| tap | controls on / off |
| swipe ← → | next / previous channel |
| swipe ↑ / ↓ (portrait) | fullscreen / shrink to the mini player |
| swipe up/down, right half (fullscreen) | media volume |
| swipe up/down, left half (fullscreen) | screen brightness (this app only; reset when you leave fullscreen) |
| pinch out / in | zoom to fill / fit |

The ⚙ sheet holds quality, buffer, picture size, audio & subtitle tracks (shown by language
name), a sleep timer (15 min to 2 h, or *when this show ends*), *Open in VLC* and *Copy stream
link*. 🔒 on the left of the fullscreen picture locks the screen: controls, gestures and BACK
are ignored until *Tap to unlock*. **BACK** otherwise shrinks the player to a mini bar above
the tab bar, and pressing **Home** while a channel plays pops it out into a picture-in-picture
window (Android 8+). The screen stays on only while something is playing.

**HEVC video and Dolby audio play in the app.** hls.js in the WebView cannot decode HEVC or
AC-3 / E-AC-3 / MP2 audio, so those channels (marked `"play": "vlc"` in `channels.json`, today
RTHK TV 33, National Geographic and Nick Jr.) — and any other channel whose codec hls.js rejects
— play in a native player instead: Media3 ExoPlayer, which decodes HEVC with the phone's
hardware decoder and Dolby / MP2 audio with Jellyfin's FFmpeg build. Its picture is a native view
under the page; the page leaves the video area see-through and keeps its own controls, gestures,
tabs and mini player on top, so it looks and behaves like every other channel. The Info tab
shows which player and decoders are in use. Only if the phone has no decoder at all does the
channel offer *Open in VLC*.

The libraries are not committed. `android/fetch-libs.py` downloads the exact versions pinned in
`android/libs.lock` (Media3 1.9.0, its AndroidX/Guava dependencies and the FFmpeg decoder,
checked by SHA-256) into `android/libs/`; both build scripts run it on first use (needs Python 3
and internet once). Media3 1.9 is why the app needs Android 6.0.

The app works on its own from the bundled `channels.json` (streams are played directly). It
also looks for the PC server at `http://127.0.0.1:8777` (works over `adb reverse tcp:8777 tcp:8777`),
`http://192.168.1.15:8777`, and any address entered in *Settings → PC server*; when one answers,
it takes the live catalogue, the stream proxy and the PC's own guide (with your *Sync* tweaks)
from it. The PC is optional: without it the app uses the online guide. To serve the LAN the
proxy must listen beyond localhost:

```powershell
python server.py --host 0.0.0.0
```

Deep link straight into a stream:

```powershell
adb shell am start -n com.tvapp.player/.MainActivity --es play "https://.../index.m3u8"
```

Rebuild after changing the channel list or the page (`android/assets/index.html`); the
script copies `channels.json`, `hls.min.js` and the Fire TV logos in, then writes
`release\tvapp.apk`:

```powershell
cd android
powershell -ExecutionPolicy Bypass -File .\build-apk.ps1     # needs JDK 21 + Android SDK
./build-apk.sh                                              # same thing on Linux / macOS
```

`python make-icons.py res` redraws the launcher icon (legacy PNGs + the Android 8+ adaptive icon).

## Updating the channel list â€” one command

Relays rot and channels get added, so the whole catalogue is rebuilt from the allowlist in
`expand.py`:

```powershell
python expand.py --workers 64        # probe every candidate, keep the best copy per network
python fix_heights.py                # ffprobe the feeds that never declare a resolution
python make_m3u.py                   # regenerate tvds.m3u for TiviMate / VLC / Kodi
```

`expand.py` pulls the iptv-org country playlists (us / uk / ca / hk / zho / cn), the iptv-org
API, the [hk-iptv](https://github.com/ineed2underfit/hk-iptv) Cantonese playlist and the
current `channels.json`, matches every entry against the allowlist, probes each feed
(master playlist â†’ variant â†’ real segment â‰¥ 20 KB), and writes one entry per network.

Useful flags:

```powershell
python expand.py --dry-run --show     # report only, list what would ship
python expand.py --explain "MSNBC"    # why a channel was picked or dropped, feed by feed
python expand.py --min-height 720 --fallback-height 432
python expand.py --keep-existing      # keep an already-listed feed this run could not reach
```

Adding a channel is one `T(...)` line in the allowlist at the top of `expand.py`, then a
re-run. Results are cached in `.cache/probe_cache.json`, so a second run takes seconds.

## Keeping it English-only, high quality and fast

Four scripts own that job, and each one measures the real feed instead of trusting a manifest:

```powershell
python audit_stations.py --workers 16 --report .cache\audit_report.md
python upgrade_low.py                # rescue low/dead rows, retire what cannot be saved
python add_curated.py                # add missing big English networks that clear the gate
python make_m3u.py
```

| script | what it does |
|---|---|
| `audit_stations.py` | probes master → variant → newest segment for every channel, records height / Mbps / `load_ms`, classifies language (**drops everything that is not English**), grades `hq`/`ok`/`low`/`dead`, and re-orders each group best-first |
| `upgrade_low.py` | for each `low`/`dead` row, hunts a better feed of the *same* station (allowlist extras, hand picks, public playlists) and swaps it in only if it wins on height, bitrate **and** start time; unrescued `dead` rows are retired and recorded in `.cache/dropped_low.json` |
| `add_curated.py` | takes the English allowlist entries the catalogue is missing, probes them (including token guesses against the relays that already serve this catalogue) and adds only feeds that clear 1080p / 3 Mbps / 1.8 s |
| `bitrate_scan.py`, `latency_scan.py`, `playability_scan.py` | single-axis scanners kept from the first pipeline (bitrate only, latency only, playability only) |

The language rule is an explicit table, not a guess: `NON_ENGLISH` in `audit_stations.py`
lists the Cantonese/Mandarin services (TVB, ViuTV, HOY, RTHK, now, i-CABLE, Phoenix, GDTV,
GZTV, TVS, Shenzhen, TDM), `ENGLISH_OK` whitelists the international English broadcasters
(CGTN, DW, France 24, Al Jazeera, CNA, NHK World, TRT, WION, NDTV), and a CJK check on the
name catches anything new. A station is never dropped because of how its name is spelled.

## Layout

| Path | What |
|---|---|
| `server.py` | proxy (playlist rewriting, CORS, Referer, 192 MB segment cache + read-ahead), `/api/*`, `/open` → VLC |
| `index.html` | desktop UI — hls.js, MAX quality lock, latency HUD, guide grid with tier dots |
| `channels.json` | the 117-channel English catalogue, each row carrying `tier`, `lang`, `height`, `measured_mbps`, `load_ms` |
| `audit_stations.py` | language + quality + speed audit, tier grading, best-first ordering |
| `upgrade_low.py` | swap in a better feed for a weak channel, retire what stays dead |
| `add_curated.py` | add missing English networks that clear the quality/speed gate |
| `expand.py` | the original rebuild pipeline: allowlist → probe → best copy per network |
| `audio_scan.py` | ffprobe every channel for its audio track (`AAC` / `AC-3` / `none`) |
| `build.py`, `import_m3u.py`, `finalize.py`, `fix_heights.py`, `final_pass.py` | first-generation harvest pipeline; still used for `fix_heights` and for importing any single external playlist |
| `overrides.json` | hand-picked streams that beat the automatic pick |
| `tvds.m3u` | the catalogue as a standard playlist |
| `pc/` | Windows app source (`app.py`) + `build-pc.ps1` |
| `release/tvapp.exe` | the PC app — one file, no Python needed |
| `android/` | manifest, `MainActivity`, mobile UI, `build-apk.ps1` |
| `release/tvapp.apk` | signed Android build |

## Sources

`iptv-org` catalogue APIs and country/language playlists (us / uk / ca / au / ie / nz / eng),
the Pluto TV channel API, station pages (`abc7ny.com/watch`, `cbsnews.com/newyork/live`),
broadcaster HLS endpoints (BBC, Sky, PBS, NHL, Tennis Channel, CBC/Corus) and the public
relays that `expand.py` re-verifies on every run. Nothing here re-hosts a stream — the player
points at whatever the broadcaster or relay already serves.

No affiliation with any broadcaster. For personal use.

