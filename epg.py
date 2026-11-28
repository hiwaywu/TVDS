#!/usr/bin/env python3
"""
epg.py - TV guide for the catalogue.

Sources are public XMLTV dumps from epg.pw, one file per country. They are big (US is
161 MB), so this module streams them with iterparse, keeps a 36-hour window, and writes a
compact JSON index that the server reads on every /api/epg request.

  python epg.py --refresh            # download + index HK, CA, US
  python epg.py --refresh --only CA
  python epg.py --query "CNN"        # what does the index say right now
"""

import argparse
import gzip
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import calendar

ROOT = os.path.dirname(os.path.abspath(__file__))
# the frozen PC build cannot write next to its bundled files, so the exe points this at
# %LOCALAPPDATA%\tvapp\epg through TVDS_EPG_CACHE
CACHE = os.environ.get("TVDS_EPG_CACHE") or os.path.join(ROOT, ".cache", "epg")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

SOURCES = {
    "HK": "https://epg.pw/xmltv/epg_HK.xml",
    "CA": "https://epg.pw/xmltv/epg_CA.xml",
    "US": "https://epg.pw/xmltv/epg_US.xml",
    "GB": "https://epg.pw/xmltv/epg_GB.xml",
}

# epgshare01 publishes rips of the real listing providers (zap2it / tvguide style), which
# carry per-channel ids such as "CMT.HD.us2". They are gzipped and much better behaved
# than epg.pw, so they are indexed first and epg.pw stays as the fallback.
SOURCES2 = {
    "US": "https://epgshare01.online/epgshare01/epg_ripper_US2.xml.gz",
    "US-LOCAL": "https://epgshare01.online/epgshare01/epg_ripper_US_LOCALS1.xml.gz",
    "US-SPORT": "https://epgshare01.online/epgshare01/epg_ripper_US_SPORTS1.xml.gz",
    "GB": "https://epgshare01.online/epgshare01/epg_ripper_UK1.xml.gz",
    "CA": "https://epgshare01.online/epgshare01/epg_ripper_CA2.xml.gz",
    "HK": "https://epgshare01.online/epgshare01/epg_ripper_HK1.xml.gz",
}

# every file is indexed into the country bucket the matcher asks for
TAG_COUNTRY = {"US": "US", "US-LOCAL": "US", "US-SPORT": "US",
               "GB": "GB", "CA": "CA", "HK": "HK"}

# ---- English listings
# epg.pw and epgshare01 carry the Hong Kong channels in Chinese only. TVB (its myTV SUPER
# guide API) and RTHK (its English timetable page) publish English titles for their own
# channels, so those are fetched directly into en-HK.json. guide_map.json pins each channel
# to the "<name> (English guide)" entry; if a fetch fails the pin finds nothing and the
# Chinese listing is used as before.
EN_TVB = {"J": "TVB Jade", "C": "TVB News", "P": "TVB Pearl"}       # myTV SUPER network codes
EN_RTHK = {"tv31": "RTHK TV 31", "tv32": "RTHK TV 32", "tv33": "RTHK TV 33"}
EN_SUFFIX = " (English guide)"
HKT = 8 * 3600                    # Hong Kong time, no DST

# Streaming-only (FAST) channels such as NBC News NOW, Bloomberg TV+ and BBC Food have no
# cable listing at all, and several catalogue streams are the 24/7 streaming version of a
# station rather than its broadcast feed (CBS News New York, not WCBS). i.mjh.nz republishes
# the Pluto, Roku and Samsung TV Plus guides as XMLTV. They are indexed after everything else,
# so they only fill names no other source has; guide_map.json pins a channel to one of them
# when a live frame showed that is what the stream carries. Pluto is loaded first (its
# Bloomberg TV+ has real titles, Samsung's only says "Bloomberg TV+").
FAST_SOURCES = {
    "US-PLUTO": "https://i.mjh.nz/PlutoTV/us.xml.gz",
    "US-ROKU": "https://i.mjh.nz/Roku/all.xml.gz",
    "US-SAMSUNG": "https://i.mjh.nz/SamsungTVPlus/us.xml.gz",
}

WINDOW_BACK = 6 * 3600          # keep programmes that started up to 6 h ago
WINDOW_FWD = 36 * 3600          # and up to 36 h ahead

# our name -> extra needles to look for in a guide's display-name
ALIASES = {
    # Hong Kong services are no longer in the catalogue (English-only lineup), kept here
    # so an old channels.json still resolves its listings instead of inventing them
    "tvb jade": ["翡翠台", "jade"],
    "tvb pearl": ["明珠台", "pearl"],
    "tvb news": ["無綫新聞", "无线新闻", "tvb news"],
    "tvb jade north america": ["翡翠台北美", "jade"],
    "viutv": ["viutv", "viu"],
    "viutvsix": ["viutvsix", "viu six", "viu6"],
    "hoy tv 77": ["hoy", "77台"],
    "hoy info 78": ["hoy", "78台", "hoy infotainment"],
    "now news": ["now新聞", "now news"],
    "rthk tv 31": ["港台电视31", "港台電視31", "rthk 31"],
    "rthk tv 32": ["港台电视32", "港台電視32", "rthk 32"],
    "rthk tv 33": ["港台电视33", "港台電視33", "rthk 33"],
    # US locals
    "abc 7 wabc (new york)": ["wabc", "abc 7"],
    "cbs 2 new york": ["wcbs", "cbs 2"],
    "fox 5 wnyw (new york)": ["wnyw", "fox 5"],
    "nbc 4 new york": ["wnbc", "nbc 4"],
    "pix 11 (new york)": ["wpix", "pix 11"],
    "cbs news new york": ["wcbs", "cbs news new york"],
    "news 12 new york": ["news 12", "news12"],
    # US cable: the guide spells several of these with a prefix or without the spaces
    "hgtv": ["home and garden television"],
    "e!": ["e! entertainment television"],
    "hbo 2": ["hbo2"],
    "hbo family": ["hbo family"],
    "mtv": ["mtv music television"],
    "mtv live": ["mtvlive"],
    "starz kids & family": ["starz kids", "starz kids and family"],
    "travel channel": ["the travel channel"],
    "pbs": ["pbs stream"],
    "pbs kids": ["pbs kids stream"],
    "showtime": ["paramount+ with showtime", "showtime"],
    "showtime family zone": ["showtime familyzone"],
    "ion": ["ion television"],
    "american heroes channel": ["american heroes"],
    "the weather channel": ["weather channel"],
    "fox news channel": ["fox news"],
    "fox business network": ["fox business"],
    "hallmark movies & mysteries": ["hallmark mystery"],
    "nick jr.": ["nick jr"],
    "national geographic": ["nat geo"],
    "nat geo wild": ["nat geo wild"],
    "cooking channel": ["cooking channel"],
    # sports
    "espn 2": ["espn2"],
    "espn news": ["espnews"],
    "fox sports 1": ["fs1 fox sports 1", "fs1"],
    "fox sports 2": ["fs2 fox sports 2", "fs2"],
    # international news
    "al jazeera english": ["al jazeera english", "al jazeera"],
    "dw english": ["dw"],
    "france 24 english": ["france 24"],
    "euronews english": ["euronews"],
    "channel newsasia": ["channel newsasia", "cna"],
    "ndtv 24x7": ["ndtv 24x7"],
    "wion": ["wion"],
    "sky news": ["sky news"],
    "cgtn": ["cgtn", "cgtn english"],
    "nbc news now": ["nbc news now"],
    "bloomberg originals": ["bloomberg originals"],
    "cbs news 24/7": ["cbs news national stream", "cbs news 24/7"],
    # UK
    "bbc news": ["bbc news", "bbc world news"],
    "talktv": ["talkradio talktv", "talk tv"],
    "itv1": ["itv1", "itv 1"],
    "gb news": ["gb news"],
    # Canada
    "ctv": ["ctv", "cfcf", "ctv toronto"],
    "ctv news channel": ["ctv news channel", "ctv news"],
    "citynews toronto": ["citytv toronto", "citynews"],
    "citynews vancouver": ["citytv vancouver", "citynews"],
    "citynews calgary": ["citytv calgary", "citynews"],
    "citynews edmonton": ["citytv edmonton", "citynews"],
    "cp24": ["cable pulse 24 cp24", "cp24"],
    "cbc news network": ["cbc news network", "cbc news"],
    "global": ["global toronto", "global"],
    "the weather network": ["weather network"],
}

# English-language channels whose listing lives in another country's file than the group
# they sit in (the News group is a mix of US, UK and international services)
INTERNATIONAL = {
    "Al Jazeera English", "DW English", "France 24 English", "Euronews English",
    "Channel NewsAsia", "NDTV 24x7", "WION", "Sky News", "Sky News Australia",
    "CGTN", "NHK World Japan", "TRT World", "ABC News (Australia)", "Bloomberg Originals",
    "BBC News", "GB News", "TalkTV", "Sky News Weather",
}

# a channel's group tells us which country file to prefer when a name exists in several
GROUP_COUNTRY = {
    "Hong Kong": "HK", "US Cable": "US", "Sports": "US", "News": "US",
    "New York": "US", "UK": "GB", "Canada": "CA", "Entertainment": "US",
}


def norm(name):
    n = (name or "").lower()
    n = re.sub(r"[()\[\]]", " ", n)      # keep the words, drop only the brackets
    n = re.sub(r"\b(hd|sd|fhd|uhd|4k|1080p|720p|plus|\+1)\b", " ", n)
    n = re.sub(r"[\s_\-]+", " ", n)
    return n.strip()


def stamp(s):
    """XMLTV 'YYYYMMDDHHMMSS +0000' -> epoch seconds.

    calendar.timegm reads the 14 digits as UTC instead of local time, so this stays
    correct across a DST boundary (time.mktime - time.timezone silently shifted an hour
    twice a year). epg.pw writes +0000 on every entry, but an explicit offset is honoured
    if one ever appears.
    """
    try:
        raw = s.strip()
        base = calendar.timegm(time.strptime(raw[:14], "%Y%m%d%H%M%S"))
        parts = raw.split()
        if len(parts) > 1 and len(parts[1]) == 5:
            sign = 1 if parts[1][0] == "+" else -1
            base -= sign * (int(parts[1][1:3]) * 3600 + int(parts[1][3:5]) * 60)
        return base
    except Exception:
        return 0


def fetch(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    tmp = dest + ".part"
    with urllib.request.urlopen(req, timeout=180) as r, open(tmp, "wb") as fh:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
    os.replace(tmp, dest)
    return os.path.getsize(dest)


def build(cc, path, gzipped=False):
    """Stream-parse one XMLTV file into {channels: {...}, programmes: {...}}."""
    now = time.time()
    lo, hi = now - WINDOW_BACK, now + WINDOW_FWD
    names, progs = {}, {}

    stream = gzip.open(path, "rb") if gzipped else open(path, "rb")
    try:
        ctx = ET.iterparse(stream, events=("end",))
        for _, el in ctx:
            if el.tag == "channel":
                cid = el.get("id")
                dn = [d.text.strip() for d in el.findall("display-name") if d.text]
                if cid and dn:
                    names[cid] = dn
                el.clear()
            elif el.tag == "programme":
                cid = el.get("channel")
                start, stop = stamp(el.get("start", "")), stamp(el.get("stop", ""))
                title = el.findtext("title") or ""
                if cid and title and stop and start <= hi and stop >= lo:
                    progs.setdefault(cid, []).append([start, stop, title.strip()])
                el.clear()
    finally:
        stream.close()

    for cid in progs:
        progs[cid].sort(key=lambda p: p[0])
    return {"country": cc, "built": int(now), "channels": names, "programmes": progs}


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _clean_en(title):
    """'Good Morning Hong Kong[Can] and Traffic Report[Can]' -> without the language /
    rating tags ([Can], [Eng/Can], [PG]); the title itself stays as published."""
    t = re.sub(r"\[[^\]]{1,14}\]", "", title or "")
    return re.sub(r"\s{2,}", " ", t).strip()


def _rows_from_starts(starts, lo, hi, last_len=1800):
    """[(start, title)] sorted -> [[start, stop, title]]: each show runs until the next one
    starts, back-to-back segments of the same show are joined into one block."""
    starts = sorted(s for s in starts if s[1])
    rows = []
    for i, (t, title) in enumerate(starts):
        stop = starts[i + 1][0] if i + 1 < len(starts) else t + last_len
        if stop <= t:
            continue
        if rows and rows[-1][2] == title and rows[-1][1] == t:
            rows[-1][1] = stop
        else:
            rows.append([t, stop, title])
    return [r for r in rows if r[0] <= hi and r[1] >= lo]


def build_english_hk(verbose=True):
    """English listings for TVB (myTV SUPER) and RTHK, in the same shape build() writes."""
    import html as _html
    now = time.time()
    lo, hi = now - WINDOW_BACK, now + WINDOW_FWD
    names, progs = {}, {}
    day = lambda off: time.strftime("%Y%m%d", time.gmtime(now + HKT + off * 86400))

    for code, name in EN_TVB.items():
        try:
            raw = json.loads(_get("https://content-api.mytvsuper.com/v1/epg?network_code=%s"
                                  "&from=%s&to=%s&platform=web" % (code, day(-1), day(2))))
        except Exception as exc:
            if verbose:
                print("  %-8s myTV SUPER %s failed: %s" % ("EN-HK", code, str(exc)[:60]))
            continue
        starts = []
        for blk in raw or []:
            for item in blk.get("item") or []:
                for e in item.get("epg") or []:
                    try:
                        t = calendar.timegm(time.strptime(e["start_datetime"], "%Y-%m-%d %H:%M:%S")) - HKT
                    except Exception:
                        continue
                    starts.append((t, _clean_en(e.get("programme_title_en") or e.get("programme_title_tc"))))
        rows = _rows_from_starts(starts, lo, hi)
        if rows:
            names["en.tvb." + code] = [name + EN_SUFFIX]
            progs["en.tvb." + code] = rows

    for slug, name in EN_RTHK.items():
        try:
            page = _get("https://www.rthk.hk/timetable/%s?lang=en" % slug).decode("utf-8", "replace")
        except Exception as exc:
            if verbose:
                print("  %-8s RTHK %s failed: %s" % ("EN-HK", slug, str(exc)[:60]))
            continue
        starts = []
        # one block per show: data-startTime="<epoch>" ... class="shTitle" ... <a title="Title">
        for chunk in page.split('data-startTime="')[1:]:
            m = re.match(r"(\d+)\"", chunk)
            t = re.search(r'class="shTitle".*?<a title="([^"]*)"', chunk, re.S)
            if m and t:
                starts.append((int(m.group(1)), _html.unescape(t.group(1)).strip()))
        rows = _rows_from_starts(starts, lo, hi)
        if rows:
            names["en.rthk." + slug] = [name + EN_SUFFIX]
            progs["en.rthk." + slug] = rows

    return {"country": "HK", "built": int(now), "channels": names, "programmes": progs}


def _merge(dst, src):
    """Fold one index into another, keeping the first (better) source for a given id."""
    for cid, names in src["channels"].items():
        dst["channels"].setdefault(cid, names)
    for cid, rows in src["programmes"].items():
        if cid not in dst["programmes"]:
            dst["programmes"][cid] = rows


def refresh(only=None, verbose=True):
    """epgshare01 first (real provider rips), then epg.pw as the fallback per country."""
    os.makedirs(CACHE, exist_ok=True)
    out = {}

    for tag, url in SOURCES2.items():
        base = TAG_COUNTRY.get(tag, tag)
        if only and base not in only:
            continue
        path = os.path.join(CACHE, tag + ".xml.gz")
        try:
            size = fetch(url, path)
        except Exception as exc:
            if verbose:
                print("  %-8s download failed: %s" % (tag, str(exc)[:60]))
            continue
        t0 = time.time()
        idx = build(base, path, gzipped=True)
        try:
            os.remove(path)
        except OSError:
            pass
        with open(os.path.join(CACHE, "share-" + tag + ".json"), "w", encoding="utf-8") as fh:
            json.dump(idx, fh, ensure_ascii=False, separators=(",", ":"))
        out[tag] = idx
        if verbose:
            print("  %-8s %6.1f MB -> %d channels, %d programmes (%.0fs)" % (
                tag, size / 1e6, len(idx["channels"]),
                sum(len(v) for v in idx["programmes"].values()), time.time() - t0))

    for cc, url in SOURCES.items():
        if only and cc not in only:
            continue
        path = os.path.join(CACHE, cc + ".xml")
        try:
            size = fetch(url, path)
        except Exception as exc:
            if verbose:
                print("  %-8s download failed: %s" % (cc, str(exc)[:60]))
            continue
        t0 = time.time()
        idx = build(cc, path)
        try:
            os.remove(path)
        except OSError:
            pass
        with open(os.path.join(CACHE, "pw-" + cc + ".json"), "w", encoding="utf-8") as fh:
            json.dump(idx, fh, ensure_ascii=False, separators=(",", ":"))
        out[cc] = idx
        if verbose:
            print("  %-8s %6.1f MB -> %d channels, %d programmes (%.0fs)" % (
                cc, size / 1e6, len(idx["channels"]),
                sum(len(v) for v in idx["programmes"].values()), time.time() - t0))

    # English titles for the Hong Kong channels (TVB + RTHK publish their own)
    if not only or "HK" in only:
        t0 = time.time()
        idx = build_english_hk(verbose)
        if idx["channels"]:
            with open(os.path.join(CACHE, "en-HK.json"), "w", encoding="utf-8") as fh:
                json.dump(idx, fh, ensure_ascii=False, separators=(",", ":"))
            out["EN-HK"] = idx
        if verbose:
            print("  %-8s %-8s -> %d channels, %d programmes (%.0fs)" % (
                "EN-HK", "api", len(idx["channels"]),
                sum(len(v) for v in idx["programmes"].values()), time.time() - t0))

    # streaming-only channels, last so they never override a real listing
    try:
        os.remove(os.path.join(CACHE, "fast-US.json"))      # single-source file from 2.2
    except OSError:
        pass
    for cc, url in FAST_SOURCES.items():
        if only and "US" not in only:
            continue
        path = os.path.join(CACHE, "fast-" + cc + ".xml.gz")
        try:
            size = fetch(url, path)
        except Exception as exc:
            if verbose:
                print("  %-8s download failed: %s" % ("FAST-" + cc, str(exc)[:60]))
            continue
        t0 = time.time()
        idx = build("US", path, gzipped=True)
        try:
            os.remove(path)
        except OSError:
            pass
        with open(os.path.join(CACHE, "fast-" + cc + ".json"), "w", encoding="utf-8") as fh:
            json.dump(idx, fh, ensure_ascii=False, separators=(",", ":"))
        out["FAST-" + cc] = idx
        if verbose:
            print("  %-8s %6.1f MB -> %d channels, %d programmes (%.0fs)" % (
                "FAST-" + cc, size / 1e6, len(idx["channels"]),
                sum(len(v) for v in idx["programmes"].values()), time.time() - t0))
    return out


def load():
    """Merge every index into one bucket per country.

    epgshare01 files are loaded first so their (better) values win; an id that already
    exists keeps the first copy, and epg.pw only fills the gaps.
    """
    idx = {}
    if not os.path.isdir(CACHE):
        return idx

    # English HK guides, then epgshare01, then epg.pw, and the FAST guide only fills gaps
    rank = {"en-": 0, "share-": 1, "pw-": 2, "fast-": 3}

    def priority(fn):
        return (next((v for k, v in rank.items() if fn.startswith(k)), 2), fn)

    for fn in sorted(os.listdir(CACHE), key=priority):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(CACHE, fn), encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:
            continue
        cc = d.get("country", fn[:-5])
        if cc in idx:
            _merge(idx[cc], d)
        else:
            idx[cc] = d
    return idx


def _needles(channel_name):
    key = norm(channel_name)
    out = {key}
    for alias in ALIASES.get(key, []):
        out.add(norm(alias))
    return {n for n in out if n}


MAP_FILE = os.path.join(ROOT, "guide_map.json")
# writable location for user tweaks; the frozen build points this at %LOCALAPPDATA%\tvapp
DATA_DIR = os.environ.get("TVDS_DATA_DIR") or ROOT
OFFSET_FILE = os.path.join(DATA_DIR, "guide_offset.json")


def load_offsets():
    """{channel: minutes} - a per-channel nudge; None means 'hide these listings'."""
    try:
        with open(OFFSET_FILE, encoding="utf-8") as fh:
            return {k: v for k, v in json.load(fh).items() if not k.startswith("_")}
    except Exception:
        return {}


def set_offset(name, value):
    """value: int minutes, None to hide listings, 'clear' to forget the channel."""
    data = load_offsets()
    if value == "clear":
        data.pop(name, None)
    elif value is None:
        data[name] = None
    else:
        data[name] = int(value)
    try:
        os.makedirs(os.path.dirname(OFFSET_FILE), exist_ok=True)
        with open(OFFSET_FILE, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False, sort_keys=True)
    except Exception:
        pass
    return data

# suffixes that may follow a channel name in a guide and still mean the same channel
SAFE_SUFFIX = {"hd", "sd", "fhd", "east", "west", "eastern", "pacific", "us", "tv",
               "canada", "canadian", "feed", "channel", "network", "stream", "live"}


def load_map():
    try:
        with open(MAP_FILE, encoding="utf-8") as fh:
            return {k.lower(): v for k, v in json.load(fh).items() if not k.startswith("_")}
    except Exception:
        return {}


def load_fixed_offsets():
    """guide_map.json '@offset' block: {channel: minutes} for a stream that carries a delayed
    regional feed (PBS streams the Pacific feed: +180 against the Eastern listing). It is added
    to the user's own Sync nudge from guide_offset.json, never replaced by it."""
    try:
        with open(MAP_FILE, encoding="utf-8") as fh:
            block = json.load(fh).get("@offset") or {}
    except Exception:
        return {}
    return {k: int(v) for k, v in block.items() if isinstance(v, (int, float))}


def load_country_pins():
    """guide_map.json '@country' block: {channel: 'GB'} for a channel filed in the wrong
    country bucket (Sky News sits in the News group but its listing is in the UK file)."""
    try:
        with open(MAP_FILE, encoding="utf-8") as fh:
            block = json.load(fh).get("@country") or {}
    except Exception:
        return {}
    return {k.lower(): v for k, v in block.items() if isinstance(v, str)}


COUNTRY_FALLBACK = ["US", "GB", "CA", "HK"]


def country_order(group, name, pins):
    """Countries to try, best first. The group's own country always wins; the rest of the
    world is only consulted afterwards and only with an exact/alias/suffix match, so a name
    that exists in two countries still takes its own."""
    order = []
    pin = pins.get(name.lower())
    if pin:
        order.append(pin)
    own = GROUP_COUNTRY.get(group)
    if own:
        order.append(own)
    if group == "News" or name in INTERNATIONAL or own is None:
        order += COUNTRY_FALLBACK
    else:
        order += COUNTRY_FALLBACK
    seen, out = set(), []
    for cc in order:
        if cc and cc not in seen:
            seen.add(cc)
            out.append(cc)
    return out


def _strict_eq(a, b):
    """Same channel when the guide name is our name plus only harmless suffixes."""
    if a == b:
        return True
    if not b.startswith(a):
        return False
    for tail in b[len(a):].split():
        if tail not in SAFE_SUFFIX:
            return False
    return True


def guide(channels, idx=None, full=False, hidden=None, ahead=6 * 3600, cap=40):
    """channels: [(group, name)] -> {name: {now, next, src, matched, progs?}}

    Matching is deliberately strict: a channel only takes listings whose display name is
    the same name (bar an "HD"/"East" style suffix), an explicit alias, or a pin from
    guide_map.json. Loose substring matching used to put a Hong Kong schedule on HBO
    Family, which is worse than no guide at all.

    Country scope is tried in order (pin -> the group's country -> the rest), so the News
    group - a mix of US, UK and international services - finds Sky News in the UK file while
    every US name still takes its US listing first.
    """
    idx = idx if idx is not None else load()
    now = time.time()
    lo = now - 3600
    hi = now + ahead
    pins = load_map()
    country_pins = load_country_pins()
    offsets = load_offsets()
    fixed = load_fixed_offsets()

    per_country = {}
    for cc, d in idx.items():
        table = per_country.setdefault(cc, {})
        for cid, names in d.get("channels", {}).items():
            for dn in names:
                table.setdefault(norm(dn), []).append((cid, dn))

    hidden = hidden or set()
    out = {}
    for group, name in channels:
        if name in hidden:          # two providers disagree by >30 min: show nothing
            continue

        pick, want = None, None
        for cc in country_order(group, name, country_pins):
            table = per_country.get(cc)
            if not table:
                continue
            pin = pins.get(name.lower())
            if pin:
                hit = table.get(norm(pin))
                if hit:
                    exact = next((h for h in hit if h[1] == pin), None) or next((h for h in hit if h[1].lower() == pin.lower()), None)
                    pick, want = (exact or hit[0]), cc
                    break
            best, best_extra = None, 99.0
            for needle in _needles(name):
                for key, cands in table.items():
                    if _strict_eq(needle, key):
                        extra = len(key.split()) - len(needle.split())
                        if "pacific" in key or "west" in key:
                            extra += 0.5          # a US viewer wants the East feed
                        elif "east" in key:
                            extra -= 0.5
                        if extra < best_extra:
                            best, best_extra = cands[0], extra
                            if extra == 0:
                                break
                if best and best_extra <= 0:
                    break
            if best:
                pick, want = best, cc
                break
        if not pick:
            continue

        cid, matched = pick
        rows = idx.get(want, {}).get("programmes", {}).get(cid) or []

        # a per-channel nudge, when the provider's clock does not line up with the feed
        shift = offsets.get(name, 0)
        if shift is None:
            continue
        shift = ((int(shift) if shift else 0) + fixed.get(name, 0)) * 60
        if shift:
            rows = [[r[0] + shift, r[1] + shift, r[2]] for r in rows]

        cur = next((r for r in rows if r[0] <= now < r[1]), None)
        nxt = next((r for r in rows if r[0] > now), None)
        if not (cur or nxt):
            continue
        rec = {
            "src": want,
            "matched": matched,
            "now": {"title": cur[2], "start": cur[0], "stop": cur[1]} if cur else None,
            "next": {"title": nxt[2], "start": nxt[0], "stop": nxt[1]} if nxt else None,
        }
        if full:
            rec["progs"] = [[r[0], r[1], r[2]] for r in rows if r[1] > lo and r[0] < hi][:cap]
        out[name] = rec
    return out


def index_age():
    """Seconds since the newest index was built, or None when there is none."""
    try:
        stamps = [os.path.getmtime(os.path.join(CACHE, f)) for f in os.listdir(CACHE)
                  if f.endswith(".json")]
    except OSError:
        return None
    return (time.time() - max(stamps)) if stamps else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--only", help="comma separated country codes")
    ap.add_argument("--query")
    args = ap.parse_args()

    if args.refresh:
        only = set(args.only.split(",")) if args.only else None
        t0 = time.time()
        print("refreshing guide…", flush=True)
        refresh(only)
        print("done in %.0fs" % (time.time() - t0))
        return

    if args.query:
        data = json.load(open(os.path.join(ROOT, "channels.json"), encoding="utf-8"))
        chans = [(g["name"], c["name"]) for g in data["groups"] for c in g["channels"]]
        g = guide(chans)
        hits = {k: v for k, v in g.items() if args.query.lower() in k.lower()}
        print(json.dumps(hits, indent=2, ensure_ascii=False))
        print("matched %d of %d channels overall" % (len(g), len(chans)))


if __name__ == "__main__":
    main()
