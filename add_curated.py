#!/usr/bin/env python3
"""
add_curated.py - add well-known English networks the catalogue is missing, keeping only the
feeds that are high quality AND fast.

Unlike a blind sweep of a public playlist (which fills the list with local affiliates and
FAST filler), this starts from the curated English allowlist in expand.py: every target in
an English group that is not in channels.json yet. Each candidate feed is then measured
live and must clear the gate:

    H.264                          (hls.js cannot decode HEVC)
    height >= 1080,  or >= 720 with >= 3.5 Mbps
    measured bitrate >= 2.5 Mbps   (real segment bytes / EXTINF duration)
    load_ms <= 1800                (master + variant + segment)

  python add_curated.py                 # hunt, gate, append to channels.json
  python add_curated.py --dry-run --show
  python add_curated.py --only "TNT,TSN"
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
import expand as X                  # noqa: E402  (TARGETS, playlists, matching, extras)

ROOT = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(ROOT, "channels.json")
CACHE = os.path.join(ROOT, ".cache")

ENGLISH_GROUPS = ["New York", "US Cable", "Sports", "News", "UK", "Canada"]

# brands that are English-language even though a same-named service exists elsewhere
EXTRA_HAND = {
    "TNT": ["http://212.5.144.156:8080/tnt/index.m3u8"],
    "A&E": ["http://23.239.31.26:8989/aande/index.m3u8"],
    "BBC One": ["https://vs-hls-push-uk-live.akamaized.net/x=4/i=urn:bbc:pips:service:bbc_one_hd/t=3840/v=pv14/b=5070016/main.m3u8"],
    "BBC Two": ["https://vs-hls-push-uk-live.akamaized.net/x=4/i=urn:bbc:pips:service:bbc_two_hd/t=3840/v=pv14/b=5070016/main.m3u8"],
    "Channel 4": ["https://cdnuk.worldlive.tv/stream/1/1.m3u8"],
    "Sky Sports News": ["https://linear417-gb-hls1-prd-ak.cdn.skycdp.com/100e/Content/HLS_001_6_2/Live/channel(skysportsnews)/index.m3u8"],
    "Sky News Australia": ["https://i.mjh.nz/SkyNewsAu/mvhd.m3u8"],
    "ABC News (Australia)": ["https://c.mjh.nz/abc-news.m3u8"],
    "CBC": ["https://cbclive.akamaized.net/hls/live/1052623/cbclive/master.m3u8"],
    "TSN 1": ["https://tsn1-lh.akamaihd.net/i/tsn1_lh@143222/master.m3u8"],
    "Sportsnet": ["https://sportsnet1-lh.akamaihd.net/i/sportsnet1_lh@143232/master.m3u8"],
    "CNN": ["https://tvsen6.aynaott.com/cnn/index.m3u8"],
    "Fox Business Network": ["https://tvsen6.aynaott.com/foxbusiness/index.m3u8"],
    "Bloomberg TV": ["http://23.237.104.106:8080/USA_BLOOMBERG/tracks-v1a1/mono.m3u8"],
    "NewsNation": ["http://198.58.104.90:8989/newsnation/index.m3u8"],
    "C-SPAN": ["https://cspan1.akamaized.net/hls/live/2012680/cspan1/master.m3u8"],
    "ABC News Live": ["https://content.uplynk.com/channel/3324f2467c414329b3b0cc5cd987b6be.m3u8"],
    "Scripps News": ["https://content.uplynk.com/channel/1f93bc5c5f4c4b6ba3d3d1b5d0b3e4a5.m3u8"],
    "Sky Arts": ["https://linear417-gb-hls1-prd-ak.cdn.skycdp.com/100e/Content/HLS_001_6_2/Live/channel(skyarts)/index.m3u8"],
}


# The public relays that already carry most of this catalogue. A token guess against them
# is how the US/UK/CA blocks were found in the first place (expand.py does the same for the
# Hong Kong block), and it is the only way to reach premium networks that iptv-org has
# dropped from its public playlists.
RELAY_HOSTS = [
    "https://tvsen6.aynaott.com/{slug}/index.m3u8",
    "https://tvsen7.aynascope.net/{slug}/index.m3u8",
    "http://4.30.180.36:8420/{slug}/index.m3u8?token=test",
    "http://198.58.104.90:8989/{slug}/index.m3u8",
    "http://212.5.144.156:8080/{slug}/tracks-v1a1/mono.m3u8",
    "http://23.239.31.26:8989/{slug}/index.m3u8",
    "http://41.205.93.154/{SLUG}/tracks-v1a1/mono.m3u8",
    "http://85.237.89.160:9590/usa-s/{SLUG}-HD/index.m3u8",
    "http://23.237.104.106:8080/USA_{SLUG}/tracks-v1a1/mono.m3u8",
]

# how a relay spells a network: the brand, plus the slugs these boxes actually use
SLUG_HINTS = {
    "A&E": ["aande", "a&e"],
    "FXX": ["fxx"],
    "FX Movie Channel": ["fxm", "fxmovie"],
    "Oxygen True Crime": ["oxygen"],
    "Hallmark Movies & Mysteries": ["hallmarkmovies", "hallmarkmystery"],
    "Adult Swim": ["adultswim"],
    "Fox Sports 2": ["fs2", "foxsports2"],
    "ACC Network": ["accnetwork", "accn"],
    "CBS Sports Network": ["cbssportsnetwork", "cbssn"],
    "TNT": ["tnt"],
    "TBS": ["tbs"],
    "BET": ["bet"],
    "MTV2": ["mtv2"],
    "TV Land": ["tvland"],
    "MeTV": ["metv"],
    "Cozi TV": ["cozi", "cozitv"],
    "Reelz": ["reelz"],
    "AXS TV": ["axstv", "axs"],
    "LMN": ["lmn", "lifetimemovies"],
    "BBC America": ["bbcamerica"],
    "BBC One": ["bbcone"],
    "BBC Two": ["bbctwo"],
    "Channel 4": ["channel4", "c4"],
    "E4": ["e4"],
    "Film4": ["film4"],
    "Dave": ["dave"],
    "Quest": ["quest"],
    "Blaze": ["blaze"],
    "Sky Arts": ["skyarts"],
    "Sky Atlantic": ["skyatlantic"],
    "Sky Max": ["skymax"],
    "Sky Witness": ["skywitness"],
    "Sky Crime": ["skycrime"],
    "Sky Comedy": ["skycomedy"],
    "Sky Documentaries": ["skydocs", "skydocumentaries"],
    "Sky History": ["skyhistory"],
    "Sky Nature": ["skynature"],
    "Sky Sports News": ["skysportsnews"],
    "TNT Sports 1": ["tntsports1"],
    "CBC": ["cbc"],
    "CTV News Channel": ["ctvnews", "ctvnewschannel"],
    "Global News": ["globalnews"],
    "TSN 1": ["tsn1"], "TSN 2": ["tsn2"], "TSN 3": ["tsn3"], "TSN 4": ["tsn4"], "TSN 5": ["tsn5"],
    "Sportsnet": ["sportsnet"], "Sportsnet 360": ["sportsnet360"],
    "Sportsnet One": ["sportsnetone"],
    "Much": ["much"], "Crave": ["crave"], "Showcase": ["showcase"],
    "W Network": ["wnetwork"], "Slice": ["slice"], "YTV": ["ytv"],
    "Treehouse": ["treehouse"], "Family Channel": ["familychannel"],
    "BNN Bloomberg": ["bnn", "bnnbloomberg"], "CPAC": ["cpac"],
    "NBC 4 New York": ["nbc4", "wnbc"], "PIX 11 (New York)": ["pix11", "wpix"],
    "News 12 New York": ["news12"], "CBS News New York": ["cbsnewsnewyork"],
    "ABC News Live": ["abcnewslive"], "Scripps News": ["scrippsnews"],
    "NewsNation": ["newsnation"], "C-SPAN": ["cspan", "c-span"], "C-SPAN2": ["cspan2"],
    "Fox Business Network": ["foxbusiness"], "Yahoo Finance": ["yahoofinance"],
    "Sky News Australia": ["skynewsau"], "ABC News (Australia)": ["abcnewsau"],
    "NHK World Japan": ["nhkworld"], "TRT World": ["trtworld"],
}


def slugs(name):
    out = []
    base = re.sub(r"[^a-z0-9]+", "", name.lower())
    out.append(base)
    stripped = re.sub(r"[^a-z0-9]+", "", re.sub(r"\(.*?\)|&", " ", name).lower())
    out.append(stripped)
    out += SLUG_HINTS.get(name, [])
    seen, uniq = set(), []
    for s in out:
        if s and s not in seen:
            seen.add(s)
            uniq.append(s)
    return uniq


def relay_candidates(name):
    urls = []
    for s in slugs(name):
        for host in RELAY_HOSTS:
            u = host.format(slug=s, SLUG=s.upper())
            if u not in urls:
                urls.append(u)
    return urls


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=PATH)
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument("--only", help="comma separated channel names")
    ap.add_argument("--min-ms", type=int, default=1800)
    ap.add_argument("--min-mbps", type=float, default=2.5)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--report", default=os.path.join(CACHE, "add_curated_report.json"))
    args = ap.parse_args()

    data = json.load(open(args.file, encoding="utf-8"))
    have = {X.norm(c["name"]) for g in data["groups"] for c in g["channels"]}
    only = {s.strip().lower() for s in args.only.split(",")} if args.only else None

    targets = [t for t in X.TARGETS
               if t["group"] in ENGLISH_GROUPS
               and X.norm(t["name"]) not in have
               and t["name"] not in A.NON_ENGLISH
               and not A.CJK.search(t["name"])
               and (only is None or t["name"].lower() in only)]
    print("%d curated English networks missing from the catalogue" % len(targets), flush=True)
    if not targets:
        return

    # candidate feeds per target: hand picks + the allowlist extras + playlist matches
    cands = X.collect_candidates()                       # cached under .cache for 6 h
    cands += X.load_existing(args.file)
    plan, _hits = X.build_target_urls(cands)
    index_of = {id(t): i for i, t in enumerate(X.TARGETS)}

    jobs = []
    for t in targets:
        urls = [{"url": u, "referer": None, "src": "hand"}
                for u in EXTRA_HAND.get(t["name"], [])]
        seen = {u["url"] for u in urls}
        for u in plan.get(index_of[id(t)], []):
            if u["url"] not in seen:
                seen.add(u["url"])
                urls.append(u)
        for u in relay_candidates(t["name"]):
            if u not in seen:
                seen.add(u)
                urls.append({"url": u, "referer": None, "src": "relay"})
        if urls:
            jobs.append((t, urls[:40]))
    print("%d feeds to probe for %d networks" % (sum(len(u) for _t, u in jobs), len(jobs)), flush=True)

    flat = [(t, u) for t, us in jobs for u in us]
    res = {}
    done, t0 = 0, time.time()
    with cf.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(A.measure, u, 2): (t, u) for t, u in flat}
        for fut in cf.as_completed(futs):
            t, u = futs[fut]
            done += 1
            try:
                r = fut.result()
            except Exception as exc:
                r = {"h": 0, "mbps": 0, "load_ms": 0, "codec": "", "err": str(exc)[:40]}
            res.setdefault(t["name"], []).append((u, r, t))
            if done % 50 == 0:
                print("  %d/%d %.0fs" % (done, len(flat), time.time() - t0), flush=True)

    picked, rejected = [], []
    for name, rows in res.items():
        best = None
        for u, r, t in rows:
            if r.get("err") or not r.get("mbps") or r.get("codec") == "HEVC":
                continue
            h, mb, ms = r.get("h") or 0, r["mbps"], r.get("load_ms") or 0
            if not (h >= 1080 or (h >= 720 and mb >= 3.5)):
                continue
            if mb < args.min_mbps or not (0 < ms <= args.min_ms):
                continue
            score = (h, mb, -ms)
            if best is None or score > best[0]:
                best = (score, u, r, t)
        if best:
            picked.append(best)
        else:
            why = rows[0][1].get("err") if rows else "no candidates"
            rejected.append((name, (rows[0][1] if rows else {}).get("h"),
                             (rows[0][1] if rows else {}).get("mbps"), why))

    picked.sort(key=lambda b: (b[3]["group"], -b[2]["h"], -b[2]["mbps"]))
    print("\n%-30s %-10s %6s %7s %7s" % ("NEW CHANNEL", "GROUP", "HEIGHT", "MBPS", "LOAD"))
    print("-" * 68)
    for _s, u, r, t in picked:
        print("%-30s %-10s %6d %7.2f %7d" % (t["name"][:30], t["group"][:10],
                                             r["h"], r["mbps"], r["load_ms"]))
    print("\n%d of %d networks cleared the gate" % (len(picked), len(res)))

    json.dump({"picked": [{"name": t["name"], "group": t["group"], "url": u["url"],
                           "h": r["h"], "mbps": round(r["mbps"], 2), "load_ms": r["load_ms"]}
                          for _s, u, r, t in picked],
               "rejected": [{"name": n, "h": h, "mbps": mb, "why": w} for n, h, mb, w in rejected]},
              open(args.report, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    if args.dry_run:
        print("dry run - %s untouched" % args.file)
        return
    if not picked:
        print("nothing cleared the gate; catalogue unchanged")
        return

    groups = {g["name"]: g for g in data["groups"]}
    for _s, u, r, t in picked:
        g = groups.setdefault(t["group"], {"name": t["group"], "channels": []})
        ch = {
            "name": t["name"],
            "badge": "%dp" % r["h"],
            "height": r["h"],
            "quality": "%dx%d %.2f Mbps" % (r["h"] * 16 // 9, r["h"], r["mbps"]),
            "url": u["url"],
            "note": "%dp | %s | %.1f Mbps | verified" % (r["h"], r.get("codec") or "H.264", r["mbps"]),
            "measured_mbps": round(r["mbps"], 2),
            "load_ms": r["load_ms"],
            "status": "ok",
            "play": "ok",
            "play_note": "h264 %dp" % r["h"],
            "tier": A.tier_of(r["h"], r["mbps"], r["load_ms"], "ok"),
            "lang": "en",
            "source": "add_curated",
        }
        if u.get("referer"):
            ch["referer"] = u["referer"]
        g["channels"].append(ch)

    order = [g["name"] for g in data["groups"]]
    for name in groups:
        if name not in order:
            order.append(name)
    rank = {"hq": 0, "ok": 1, "low": 2, "dead": 3}
    out = {"groups": []}
    for name in order:
        g = groups[name]
        g["channels"].sort(key=lambda c: (rank.get(c.get("tier"), 9), -(c.get("height") or 0),
                                          -(c.get("measured_mbps") or 0),
                                          c.get("load_ms") or 99999, c["name"].lower()))
        if g["channels"]:
            out["groups"].append(g)
    json.dump(out, open(args.file, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    total = sum(len(g["channels"]) for g in out["groups"])
    print("added %d channels -> %d total" % (len(picked), total))


if __name__ == "__main__":
    main()
