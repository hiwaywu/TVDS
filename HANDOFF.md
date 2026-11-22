# HANDOFF — 2026-11-21 TVDS session

**Read this first.** It replaces re-reading the session log, which no longer fits in context.

- **Previous session:** `session-10b49d07` — *"Stations timing out and stopping playback"*
- **Superseding session:** `session-09a12c73` (this handoff)
- **Repo:** `C:\AI STUFF\TVDS` → `https://github.com/hiwaywu/TVDS` (branch `main`)
- **Status at handoff:** goal **incomplete**, 3 of 40 rounds used, ~2 h 20 m elapsed

---

## 1. The new requirement (this is the actual brief now)

> **Only English and Cantonese feeds. Every other language is unwanted.**

That is a *filter*, not a preference. It changes the plan: the previous session
spent hours hunting replacements for whatever played, which is how a Portuguese
"Lifetime" and a Hungarian "Investigation Discovery" entered the catalogue. From
now on a channel must **prove** it serves English or Cantonese audio, or it does
not ship.

---

## 2. What is already done and verified

| # | Work | State | Evidence |
|---|---|---|---|
| 1 | Root cause of the timeouts found | ✅ | Shared relay `4.30.180.36:8420` returns `403 cached_negative` and refuses **everyone** for 1–2 min. A channel dies, you press Play, it works — because the cache cleared. |
| 2 | 10 channels moved off that relay | ⚠️ done but **not language-verified** | see §5 |
| 3 | Server fast-fail on dead playlists | ✅ | `server.py`: `_FAIL` table, 8 s TTL, only 401/403/404/410/451 cached. Cuts the retry wait from a connect timeout to ~1 ms. |
| 4 | Auto-reconnect + stall watchdog | ✅ | `firetv/assets/index.html` and `index.html`: `scheduleRetry()` (2→20 s exponential, 8 attempts), `startWatchdog()` (12 s no picture progress = stall; `startLoad()`, then rebuild from stall 3), reset on `LEVEL_LOADED`/`FRAG_LOADED`/`FRAG_BUFFERED`/`playing`. |
| 5 | Retry-counter bug fixed | ✅ | Counter never reset while playing → channel parked on the error card at 8/8 even while the picture was fine. Fixed in both players. |
| 6 | English audio-track selection | ✅ Fire TV, ⚠️ PC | `firetv/assets/index.html` prefers `LANGUAGE="eng"` over the server default (US feeds often mark Spanish `DEFAULT=YES`). `index.html` (PC) still takes "first non-AC3 track" — **not yet language-aware**. |
| 7 | CNN verified on device | ✅ | **5 minutes, zero retries, zero stalls.** |
| 8 | Fox News, USA, Comedy Central verified on device | ✅ | clean playback. |
| 9 | Language gate tool written | ✅ | `_work/language_gate.py` — audits/proves language, writes tags. **Untested beyond the audit run; review it.** |
| 10 | Full 129-channel language audit run | ✅ | `_work/language_audit.json` |

### Device verified vs not

Fire TV side-loaded build was tested on a real Fire TV. Channels confirmed
working: **CNN, Fox News, USA Network, Comedy Central**. Everything else is
either untested on device or was only probed from the PC.

---

## 3. What is NOT done — the remaining work

Do these in order.

### 3.1 Language audit is mostly inconclusive (biggest job)

`_work/language_gate.py audit` on 129 channels:

```
KEEP     7   proven English/Cantonese (from HLS LANGUAGE= tags)
DROP     1   Investigation Discovery  (source path id_hun = Hungarian)
REVIEW 121   muxed audio, no LANGUAGE tag — needs a listen/screenshot test
```

**121 channels cannot be judged from metadata alone.** Most sources mux audio
into the video variant with no `LANGUAGE=` attribute. The only honest way to
clear them is a listen test:

```powershell
python _work\language_gate.py shot <url> out.jpg --at 6
```

Take 2–3 shots a few seconds apart and check the **channel bug / on-screen
language** (a Spanish History Channel shows "History" but the lower-third and
any caption text will be Spanish; a Hungarian ID reveals itself the same way).
Best sources for this: news and sports carry burned-in text constantly —
clear them first, then the entertainment channels.

The 7 already proven: **ABC 7 WABC, History, FX, CBS Sports Golazo,
CBS Sports HQ, NDTV 24x7, TalkTV**.

> **Note on Hong Kong group:** TVB Jade, TVB Pearl, ViuTV, HOY, now News,
> RTHK, TVB News, ViuTVsix are Cantonese by origin and are almost certainly
> wanted. They are in REVIEW only because the sources carry no language tag.
> Confirm rather than drop them. `ViuTVsix` is the English-language ViuTV
> service — check that one, it may be English rather than Cantonese.
> The gate already treats a Hong Kong channel's ambiguous `zh` track as
> `review`, never as an automatic reject.

### 3.2 Ten channels still on the dead relay

Still pointing at `4.30.180.36:8420` — no replacement was ever found for them:

```
Lifetime · MSNBC · Showtime · Starz · TBS · CNBC
Disney Channel · Freeform · HGTV · Starz Cinema
```

These are the 10 the previous session refused to swap for foreign-language
sources. With the new rule, **a foreign-language replacement is not an option at
all** — find an English source or drop the channel.

### 3.3 Sources from this session that violate the new rule

These were installed during the previous session. Verify language, then fix or
revert:

| Channel | Source installed | Problem |
|---|---|---|
| **History** | `15.204.246.24:8080/HistoryHD` | default track is **Spanish** (`spa a1`); English `eng a2` exists but is not default. Gate says KEEP because English is offered — **the player must force `eng`**. Player-side fix is in place on Fire TV, not PC. |
| **FX** | `15.204.246.24:8080/FXHD` | same: Spanish default, English secondary. Same server as History — if it dies, both go. |
| **Investigation Discovery** | `88.212.7.14/live/id_hun` | path says **`id_hun` = Hungarian**. Gate says DROP. Replace or drop the channel. |
| **Bravo** | `41.205.93.154/BRAVO` | was 1080p verified, now 432p, no language evidence |
| **Hallmark Channel** | `41.205.93.154/HALLMARK` | no language evidence |
| **USA Network** | `138.121.15.230:9002/USA` | played clean on device, but **no language evidence** |
| **Comedy Central** | `r.eu.cdn-redge.media` | EU CDN; played clean on device, no language evidence |
| **Fox News** | `tvsen6.aynaott.com` | played clean on device, no language evidence |
| **AMC, NFL Network, CP24** | `tvsen6.aynaott.com` | installed, never verified |
| **ESPN, ESPN 2, ESPNU, Fox Sports 1, ESPN News** | `85.237.89.160:9590` | installed, never verified |

**`channels.backup.json` in `_work/` is the pre-session catalogue** if you need
to revert any of these.

### 3.4 PC player not language-aware

`index.html` (the PC/browser build) picks the first non-AC3 audio track. It does
not look for English. Port the logic from `firetv/assets/index.html`
(`MANIFEST_PARSED` handler).

### 3.5 Server-side language enforcement (strong suggestion)

Right now the rule lives in the player and in a scratch script. The durable
place for it is `server.py`:

- Serve a channel's playlist with the **English/Cantonese rendition forced**, or
  refuse to serve a channel tagged `language` outside the allowlist.
- `channels.json` now has *no* `language` field. `_work/language_gate.py tag --apply`
  adds `language` + `language_evidence`, but only for channels with proof.
- Filter `build.py` / `make_m3u.py` on `language` so the exported `tvds.m3u`
  cannot regress either.

### 3.6 APK is stale

`release/tvds-firetv.apk` (1.6 MB, 12:14) contains the current
`channels.json` **with all 10 relay channels still in it**, and an
`index.html` that is 56,216 bytes vs 57,284 in the repo — so the last player
fixes are **not** in the shipped APK. Rebuild before handing the Fire TV away:

```powershell
cd 'C:\AI STUFF\TVDS'
python build.py            # or: .\tvapp.bat / firetv build per SOP.md
adb install -r release\tvds-firetv.apk
```

---

## 4. How the app works (fast orientation)

```
channels.json     129 channels in 7 groups (Hong Kong, New York, US Cable,
                  Sports, News, UK, Canada) — the catalogue
server.py         local proxy + static host. Rewrites upstream URLs, prefetches
                  segments, range requests, negative cache, CORS for the players
index.html        PC/browser player (hls.js)
firetv/assets/    Fire TV player + bundled channels.json/logos (10-foot UI)
build.py          builds the Fire TV APK
make_m3u.py       exports tvds.m3u for VLC/other players
*_scan.py         bitrate / latency / playability / audio verification sweeps
SOP.md            the long operational manual — read this for pipeline detail
```

Pitfalls already learned:

- Public relays refuse with **403 `cached_negative`** for minutes. That is the
  "it died and pressing Play fixed it" bug.
- Some relays answer **200 on the playlist while every segment is refused** —
  so a healthy playlist does *not* mean a healthy channel, and retry counters
  must reset on fragment events, not just on playlist load.
- US feeds frequently mark a **Spanish track `DEFAULT=YES`**. Always select the
  audio rendition explicitly.
- A "same channel, different provider" source is often the **wrong regional
  edition** (CNBC Arabiya, Portuguese Lifetime, Hungarian History/ID). Always
  confirm with a screenshot before accepting a source.
- Do not let the image count in a long session climb — the model 400s at >20
  images with `Total number of images exceeds the maximum allowed of 20`, which
  is what froze the previous session at the end. Start fresh sessions instead.

---

## 5. Lesson worth writing into SOP.md

The previous session's source-replacement flow **ranked candidates by
playability only**. That is precisely how foreign-language feeds got in: they
are frequently *more* reliable than the English ones. Any future replacement
must check, in this order:

1. **Does it play?** (existing scans)
2. **Is it the right channel?** (screenshot)
3. **Is the audio English or Cantonese?** (`language_gate.py`)

A candidate that fails 2 or 3 is not a candidate. Rank on quality only *after*
those pass.

---

## 6. Where the leftover work data lives

`_work/README.md` indexes it. The one file worth keeping permanently is
`_work/language_gate.py`; everything else there is scratch and can be deleted
once the catalogue is clean.

---

## 7. Suggested first moves in the new session

1. `python _work\language_gate.py audit` — get the current 7/1/121 split.
2. Clear the **7 proven** channels and the **Hong Kong group** first (biggest
   win for effort: the HK group is ~12 of the 129 and almost certainly all
   wanted).
3. Screenshot-test the US cable, sports and news feeds in batches of ~10,
   tagging as you go with `language_gate.py tag --apply`.
4. For the 10 relay channels: English source or delete. No third option.
5. Port the English-track selection to `index.html`.
6. Move the allowlist into `server.py` + `build.py` so it cannot regress.
7. Rebuild and re-install the APK, then soak-test 5–10 channels on the device.
