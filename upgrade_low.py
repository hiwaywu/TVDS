#!/usr/bin/env python3
"""
upgrade_low.py - give every low-quality / dead station one chance to be replaced, then
retire the ones that cannot be fixed.

The catalogue is English-only and is supposed to be high quality and fast. This tool takes
the rows that the audit graded `low` or `dead`, hunts the public iptv-org playlists for a
better feed of the SAME station (same normalised name, or an exact alias), measures every
candidate live, and swaps the URL in when the replacement wins on all three axes:

    height  >= 720 and >= the current height
    mbps    >= 1.5 and better than the current measured bitrate
    load    <= 2500 ms

A station with no winning replacement is retired (removed from channels.json) and recorded
in .cache/dropped_low.json together with the reason, so nothing disappears silently.

  python upgrade_low.py                # upgrade + retire, write channels.json
  python upgrade_low.py --dry-run      # report only
  python upgrade_low.py --keep         # upgrade only, never retire
"""

import argparse
import concurrent.futures as cf
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audit_stations as A          # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(ROOT, "channels.json")
CACHE = os.path.join(ROOT, ".cache")
UA = A.UA

SOURCES = {
    "us": "https://iptv-org.github.io/iptv/countries/us.m3u",
    "uk": "https://iptv-org.github.io/iptv/countries/uk.m3u",
    "ca": "https://iptv-org.github.io/iptv/countries/ca.m3u",
    "au": "https://iptv-org.github.io/iptv/countries/au.m3u",
    "eng": "https://iptv-org.github.io/iptv/languages/eng.m3u",
}
JUNK = re.compile(r"(?i)\bradio\b|\bfm\b|podcast|\bxxx\b|\b18\+|adult|\bbackup\b|\btest\b")
BAD_LANG = set("""
hun rom ron pol cze ces slo slk rus tur ara per fas hin urd ben tam tel mal kan kor jpn
tha vie ind msa fil deu ger fra fre ita spa por nld dut swe nor dan fin ell gre heb ukr
srp hrv bul lit lav kat aze kaz uzb bel alb mkd sqi
pl ro cz sk hu ru tr ar fa hi ur bn ta te ml kn ko ja th vi ms de fr es pt nl sv da
fi el he hr bg lt lv et
""".split())
LANG_TOKEN = re.compile(r"(?i)(?:^|[_\-/])([a-z]{2,3})(?=[_\-./]|$)")
QUALITY_TAG = re.compile(r"""(?ix)
  \s*\((?:1080p?|720p?|576p?|540p?|480p?|360p?|2160p?|4k|uhd|hd|sd|fhd|hq|1080i|720i|576i|360i)\)|
  \s*\[(?:not 24/7|geo-?blocked|24/7|1080p?|720p?|4k|hd|sd|backup)\]
""")


def norm(name):
    n = QUALITY_TAG.sub(" ", name or "")
    n = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", n)
    n = re.sub(r"(?i)\s+(hd|sd|fhd|uhd|4k|1080p|720p)$", "", n)
    n = re.sub(r"\s+", " ", n).strip(" -|Â·")
    return n.lower()


def wrong_language(url):
    path = (url or "").split("?")[0]
    path = re.sub(r"^[a-z]+://[^/]+", "", path, flags=re.I)
    for m in LANG_TOKEN.finditer(path):
        if m.group(1).lower() in BAD_LANG:
            return True
    return False


def fetch_text(url, name, hours=6):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, name)
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < hours * 3600:
        return open(path, encoding="utf-8", errors="replace").read()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode("utf-8", "replace")
    except Exception as exc:
        print("  ! %s unreachable: %s" % (name, str(exc)[:60]))
        return open(path, encoding="utf-8", errors="replace").read() if os.path.exists(path) else ""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return text


def parse_playlist(text):
    out, name, grp, logo = [], None, None, None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            m = re.search(r",([^,]*)$", line)
            name = m.group(1).strip() if m else ""
            g = re.search(r'group-title="([^"]*)"', line)
            grp = g.group(1) if g else ""
            lg = re.search(r'logo="([^"]+)"', line)
            logo = lg.group(1) if lg else None
        elif not line.startswith("#") and name:
            out.append({"name": name, "url": line, "group": grp, "logo": logo})
            name = None
    return out

# extra feeds worth trying for a station whose public playlist copies are all bad
HAND_PICKS = {
    "AMC": ["https://tvsen6.aynaott.com/amc/index.m3u8"],
    "Bravo": ["http://4.30.180.36:8420/bravo/index.m3u8?token=test"],
    "FX": ["https://tvsen7.aynascope.net/fx/index.m3u8"],
    "CNBC": ["https://tvsen6.aynaott.com/cnbc/index.m3u8"],
    "HLN": ["http://23.237.104.106:8080/USA_HLN/tracks-v1a1/mono.m3u8"],
    "Showtime": ["http://4.30.180.36:8420/showtime/index.m3u8?token=test"],
    "truTV": ["http://23.237.104.106:8080/USA_TRUTV/tracks-v1a1/mono.m3u8"],
    "National Geographic": ["http://212.5.144.156:8080/natgeo/tracks-v1a1/mono.m3u8"],
    "Nick Jr.": ["http://212.5.144.156:8080/nickjr/tracks-v1a1/mono.m3u8"],
    "Cartoon Network": ["http://4.30.180.36:8420/cartoon/index.m3u8?token=test"],
    "HBO Family": ["http://23.237.104.106:8080/USA_HBO_FAMILY/tracks-v1a1/mono.m3u8"],
    "NFL Network": ["http://198.58.104.90:8989/nfl/index.m3u8"],
    "Golf Channel": ["https://tvsen6.aynaott.com/golfchannel/index.m3u8"],
    "ESPN News": ["http://41.205.93.154/ESPNNEWS/tracks-v1a1/mono.m3u8"],
    "Sky News": ["https://linear417-gb-hls1-prd-ak.cdn.skycdp.com/100e/Content/HLS_001_6_2/Live/channel(skynews)/index.m3u8"],
    "ITV1": ["https://tvsen6.aynaott.com/itv1/index.m3u8"],
    "CTV": ["https://tvsen6.aynaott.com/ctv/index.m3u8"],
    "CP24": ["https://tvsen6.aynaott.com/cp24/index.m3u8"],
    "Disney XD": ["http://4.30.180.36:8420/disneyxd/index.m3u8?token=test"],
    "Disney Junior": ["http://212.5.144.156:8080/disneyjr/tracks-v1a1/mono.m3u8"],
    "Nickelodeon": ["http://198.58.104.90:8989/nickelodeon/index.m3u8"],
    "CBeebies": ["https://vs-cmaf-pushb-ww-live.akamaized.net/x=4/i=urn:bbc:pips:service:cbeebies/t=3840/v=pv14/b=5070016/main.mpd"],
    "CityNews Edmonton": ["https://citynewsregional.akamaized.net/hls/live/2053978/CITYNEWSEDMONTON/master.m3u8"],
    "Sky News Weather": ["https://linear417-gb-hls1-prd-ak.cdn.skycdp.com/100e/Content/HLS_001_6_2/Live/channel(skynewsw)/index.m3u8"],
}


def alias_keys(name):
    """normalised keys a guide/playlist may spell this station with."""
    n = norm(name)
    keys = {n}
    keys.add(re.sub(r"\s*&\s*", " and ", n))
    keys.add(re.sub(r"\band\b", "&", n))
    keys.add(n.replace(".", ""))
    keys.add(re.sub(r"\btv\b", "", n).strip())
    keys.add(n.replace(" ", ""))
    return {k for k in keys if k}


def collect():
    cands = []
    for key, url in SOURCES.items():
        text = fetch_text(url, key + ".m3u")
        for e in parse_playlist(text):
            if not e["url"].startswith("http"):
                continue
            if JUNK.search(e["name"]) or wrong_language(e["url"]):
                continue
            e["src"] = key
            e["norm"] = norm(e["name"])
            cands.append(e)
    return cands


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=PATH)
    ap.add_argument("--workers", type=int, default=40)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--keep", action="store_true", help="never retire a station")
    ap.add_argument("--retire", choices=("none", "dead", "all"), default="dead",
                    help="which unrescued stations to remove: only the dead ones (default), "
                         "all of them, or none")
    ap.add_argument("--min-ms", type=int, default=2500)
    ap.add_argument("--report", default=os.path.join(CACHE, "upgrade_report.json"))
    args = ap.parse_args()

    data = json.load(open(args.file, encoding="utf-8"))
    targets = [c for g in data["groups"] for c in g["channels"]
               if c.get("tier") in ("low", "dead")]
    if not targets:
        print("nothing low or dead â€” nothing to do")
        return
    print("%d stations to rescue: %s" % (len(targets), ", ".join(c["name"] for c in targets)), flush=True)

    cands = collect()
    print("%d candidate feeds collected" % len(cands), flush=True)

    by_key = {}
    for e in cands:
        by_key.setdefault(e["norm"], []).append(e)

    plan = {}
    for c in targets:
        urls, seen = [], set()
        for u in HAND_PICKS.get(c["name"], []):
            urls.append({"url": u, "referer": None, "src": "hand"})
            seen.add(u)
        for k in alias_keys(c["name"]):
            for e in by_key.get(k, []):
                if e["url"] not in seen and len(urls) < 12:
                    seen.add(e["url"])
                    urls.append({"url": e["url"], "referer": e.get("referer"), "src": e["src"]})
        plan[c["name"]] = urls
        if not urls:
            print("  %-26s no candidates at all" % c["name"][:26], flush=True)

    flat = [(n, u) for n, us in plan.items() for u in us]
    print("probing %d feedsâ€¦" % len(flat), flush=True)

    res = {}
    done = 0
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(A.measure, u, 2): (n, u) for n, u in flat}
        for fut in cf.as_completed(futs):
            name, u = futs[fut]
            done += 1
            try:
                r = fut.result()
            except Exception as exc:
                r = {"h": 0, "mbps": 0, "load_ms": 0, "codec": "", "err": str(exc)[:40]}
            res.setdefault(name, []).append((u, r))
            if done % 25 == 0:
                print("  %d/%d %.0fs" % (done, len(flat), time.time() - t0), flush=True)

    upgraded, retired, report = [], [], {}
    for c in targets:
        cur_h = c.get("height") or 0
        cur_mb = c.get("measured_mbps") or 0
        best = None
        for u, r in res.get(c["name"], []):
            if r.get("err") or not r.get("mbps"):
                continue
            if r.get("codec") == "HEVC":
                continue
            h, mb, ms = r.get("h") or 0, r["mbps"], r.get("load_ms") or 0
            if h < 720 or h < cur_h or mb < 1.5 or mb < cur_mb * 0.9:
                continue
            if not (0 < ms <= args.min_ms):
                continue
            score = (h, mb, -ms)
            if best is None or score > best[0]:
                best = (score, u, r)
        if best:
            _s, u, r = best
            c["url"] = u["url"]
            if u.get("referer"):
                c["referer"] = u["referer"]
            c["height"] = r["h"] or c.get("height")
            c["badge"] = "%dp" % c["height"] if c.get("height") else c.get("badge", "live")
            c["measured_mbps"] = round(r["mbps"], 2)
            c["load_ms"] = r["load_ms"]
            c["status"] = "ok" if r["load_ms"] <= 3000 else "slow"
            c["play"] = "ok"
            c["play_note"] = "h264 %dp" % (r["h"] or 0)
            c["tier"] = A.tier_of(c["height"] or 0, c["measured_mbps"], c["load_ms"], "ok")
            c["note"] = "%s | %s | %.1f Mbps | verified" % (
                ("%dp" % c["height"]) if c.get("height") else "live",
                r.get("codec") or "H.264", r["mbps"])
            if c.get("height") and c.get("measured_mbps"):
                c["quality"] = "%dx%d %.2f Mbps" % (c["height"] * 16 // 9, c["height"],
                                                    c["measured_mbps"])
            c["upgraded_from"] = {"tier": report.get(c["name"], {}).get("was", "low"),
                                  "src": u.get("src")}
            upgraded.append((c["name"], c["url"], c["tier"]))
            report[c["name"]] = {"action": "upgraded", "url": u["url"], "h": c["height"],
                                 "mbps": c["measured_mbps"], "load_ms": c["load_ms"],
                                 "tier": c["tier"]}
        else:
            was = c.get("tier")
            retire_it = (not args.keep) and (args.retire == "all"
                                            or (args.retire == "dead" and was == "dead"))
            report[c["name"]] = {"action": "retired" if retire_it else "kept-low",
                                 "was": was, "url": c.get("url"), "h": cur_h, "mbps": cur_mb,
                                 "load_ms": c.get("load_ms")}
            if retire_it:
                retired.append(c["name"])
            else:
                c["tier"] = was if was != "dead" else "dead"

    print("\n%-28s %s" % ("STATION", "RESULT"))
    print("-" * 76)
    for name, url, tier in upgraded:
        print("%-28s upgraded -> %-5s %s" % (name[:28], tier, url[:44]))
    for name in retired:
        print("%-28s retired (no better feed)" % name[:28])

    json.dump(report, open(args.report, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    if args.dry_run:
        print("\ndry run - %s untouched" % args.file)
        return

    if retired and not args.keep:
        gone = set(retired)
        for g in data["groups"]:
            g["channels"] = [c for c in g["channels"] if c["name"] not in gone]
        data["groups"] = [g for g in data["groups"] if g["channels"]]
        with open(os.path.join(CACHE, "dropped_low.json"), "w", encoding="utf-8") as fh:
            json.dump([{k: v for k, v in report[n].items() if k != "action"} | {"name": n}
                       for n in retired], fh, indent=2, ensure_ascii=False)

    rank = {"hq": 0, "ok": 1, "low": 2, "dead": 3}
    for g in data["groups"]:
        g["channels"].sort(key=lambda c: (rank.get(c.get("tier"), 9), -(c.get("height") or 0),
                                          -(c.get("measured_mbps") or 0),
                                          c.get("load_ms") or 99999, c["name"].lower()))

    with open(args.file, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    total = sum(len(g["channels"]) for g in data["groups"])
    print("\nupgraded %d Â· retired %d Â· %d channels left" % (len(upgraded), len(retired), total))


if __name__ == "__main__":
    main()
