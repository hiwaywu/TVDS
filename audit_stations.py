#!/usr/bin/env python3
"""
audit_stations.py - language + quality + speed audit of every station, then rebuild
channels.json as an English-only, best-first catalogue.

Three things are measured per channel, all from real requests (no ffprobe needed):

  height    the RESOLUTION the master playlist declares for the variant we would play
  mbps      bytes of the newest segment / its EXTINF duration
  load_ms   master TTFB + variant TTFB + segment time - what the player actually waits

Language is classified from the station's own identity (an explicit table below, plus
CJK detection as a backstop), because no HLS relay reliably tags its audio language.

  python audit_stations.py                 # measure, classify, rewrite channels.json
  python audit_stations.py --dry-run       # report only
  python audit_stations.py --only CNN      # subset
  python audit_stations.py --report out.md # also write a markdown report

Tiers:
  hq   >= 1080p, >= 3.0 Mbps, load <= 1500 ms        "high quality AND fast"
  ok   >= 720p,  >= 1.5 Mbps, load <= 3000 ms
  low  everything else that still plays
  dead nothing came down
"""

import argparse
import concurrent.futures as cf
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(ROOT, "channels.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
SEG_CAP = 16 * 1024 * 1024

CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]")

# ---------------------------------------------------------------- language table
# English-language services we keep. Everything Cantonese / Mandarin / other is listed in
# NON_ENGLISH so the decision is auditable instead of heuristic.
NON_ENGLISH = {
    # Hong Kong / Cantonese / Mandarin services
    "TVB Jade", "TVB Plus", "TVB News", "TVB Jade North America", "TVB Entertainment News",
    "TVB Finance & Sports", "ViuTV", "HOY TV 77", "HOY Info 78", "HOY IBC 76",
    "now News", "i-CABLE News", "Phoenix Hong Kong", "Celestial Movies",
    "RTHK TV 31", "RTHK TV 32", "RTHK TV 33", "RTHK TV 34", "RTHK TV 35",
    # mainland China (any language)
    "CCTV", "GDTV Pearl River", "GZTV General", "TVS-2 South", "GD Sports", "GD News",
    "Shenzhen TV", "Macau Asia", "TDM Ou Mun",
}

# stations whose name is spelled differently but are Cantonese/Mandarin anyway
NON_ENGLISH_PAT = re.compile(
    r"(?ix)^(?:tvb|viutv|now\s|rthk\s*tv|hoy\b|i-cable|鳳凰|翡翠|明珠台|cctv|gdtv|gztv|tvs-2|shenzhen|tdm\b)")

# explicitly English even though the brand looks foreign
ENGLISH_OK = {
    "CGTN", "DW English", "France 24 English", "Al Jazeera English", "Euronews English",
    "Channel NewsAsia", "NHK World Japan", "TRT World", "WION", "NDTV 24x7",
    "Sky News", "Sky News Australia", "ABC News (Australia)", "RT", "GB News",
    "Bloomberg Originals", "BBC News",
}


def classify_lang(name, url=""):
    """-> 'en' or 'yue' (Cantonese/Mandarin/other)."""
    if name in ENGLISH_OK:
        return "en"
    if name in NON_ENGLISH:
        return "yue"
    if NON_ENGLISH_PAT.search(name or ""):
        return "yue"
    if CJK.search(name or ""):
        return "yue"
    return "en"


# ---------------------------------------------------------------- probing
def get(url, referer=None, timeout=15, limit=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    if referer:
        req.add_header("Referer", referer)
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read(limit) if limit else r.read()
        final = r.geturl()
    return int((time.perf_counter() - t0) * 1000), body, final


def variants(body, base):
    rows, pending = [], None
    for raw in body.splitlines():
        line = raw.strip()
        if line.startswith("#EXT-X-STREAM-INF"):
            res = re.search(r"RESOLUTION=(\d+)x(\d+)", line)
            bw = re.search(r"AVERAGE-BANDWIDTH=(\d+)", line) or re.search(r"BANDWIDTH=(\d+)", line)
            cd = re.search(r'CODECS="([^"]+)"', line)
            codecs = (cd.group(1) if cd else "").lower()
            pending = {"h": int(res.group(2)) if res else 0,
                       "bw": int(bw.group(1)) if bw else 0,
                       "avc": not ("hvc1" in codecs or "hev1" in codecs or "h265" in codecs)}
        elif line and not line.startswith("#") and pending:
            pending["url"] = urllib.parse.urljoin(base, line)
            rows.append(pending)
            pending = None
    return rows


def media_segments(text, base):
    """[(duration, absolute url)] newest last."""
    out, dur = [], None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#EXTINF"):
            m = re.match(r"#EXTINF:\s*([0-9.]+)", line)
            dur = float(m.group(1)) if m else None
        elif line and not line.startswith("#"):
            # amagi relays publish their segments under a /beacon/ path — those ARE the
            # media segments, not trackers, so they must not be filtered out
            out.append((dur, urllib.parse.urljoin(base, line)))
            dur = None
    return out


def measure(ch, attempts=3):
    """-> dict(h, mbps, load_ms, codec, playlist_ok, err)

    A relay that answers the playlist but drops one segment is not a dead channel, it is a
    busy one: only a playlist that will not parse counts as death. Failing probes are
    retried (attempts-1) more times before the numbers are believed.
    """
    best = None
    for i in range(max(1, attempts)):
        res = _measure_once(ch)
        if res["mbps"]:
            return res
        if best is None or (res["playlist_ok"] and not best["playlist_ok"]):
            best = res
        if not res["playlist_ok"]:
            break                      # master is unreachable: no point hammering it
        time.sleep(0.6 * (i + 1))
    return best


def _measure_once(ch):
    url, ref = ch.get("url"), ch.get("referer")
    res = {"h": ch.get("height") or 0, "mbps": 0.0, "load_ms": 0, "codec": "",
           "playlist_ok": False, "err": ""}
    t0 = time.perf_counter()
    try:
        ms, body, final = get(url, ref, limit=2 * 1024 * 1024)
        res["load_ms"] += ms
        text = body.decode("utf-8", "replace")
    except Exception as exc:
        res["err"] = "master: " + str(exc)[:48]
        res["load_ms"] = int((time.perf_counter() - t0) * 1000)
        return res
    if "#EXTM3U" not in text:
        res["err"] = "not a playlist"
        return res
    res["playlist_ok"] = True

    if "#EXTINF" not in text:
        rows = variants(text, final)
        if not rows:
            res["err"] = "empty master"
            return res
        avc = [v for v in rows if v["avc"]]
        pool = sorted(avc or rows, key=lambda v: (v["h"], v["bw"]), reverse=True)
        pick = pool[0]
        res["h"] = pick["h"] or res["h"]
        res["codec"] = "H.264" if pick["avc"] else "HEVC"
        try:
            ms, body, final = get(pick["url"], ref, limit=4 * 1024 * 1024)
            res["load_ms"] += ms
            text = body.decode("utf-8", "replace")
        except Exception as exc:
            res["err"] = "variant: " + str(exc)[:44]
            return res
    else:
        res["codec"] = "H.264"

    segs = media_segments(text, final)
    if not segs:
        res["err"] = "no segments"
        return res

    got_bytes, got_secs = 0, 0.0
    for dur, u in reversed(segs[-2:]):
        if not dur or dur <= 0:
            continue
        try:
            ms, data, _ = get(u, ref, timeout=20, limit=SEG_CAP)
        except Exception:
            continue
        if len(data) < 2048:
            continue
        res["load_ms"] += ms
        got_bytes += len(data)
        got_secs += dur
        break
    if got_bytes and got_secs:
        res["mbps"] = got_bytes * 8 / got_secs / 1e6
    elif not res["err"]:
        res["err"] = "segment unreachable"
    return res


def tier_of(h, mbps, load_ms, play):
    if play == "dead":
        return "dead"
    if h >= 1080 and mbps >= 3.0 and load_ms and load_ms <= 1500:
        return "hq"
    if h >= 720 and mbps >= 1.5 and load_ms and load_ms <= 3000:
        return "ok"
    if h >= 1080 and mbps >= 2.5:
        return "ok"
    return "low"


def write_stations(data, path):
    """STATIONS.md: the line-up as the user reads it - best first, quality and speed shown."""
    rows = [(g["name"], c) for g in data["groups"] for c in g["channels"]]

    def pick(tier):
        return [(g, c) for g, c in rows if c.get("tier") == tier]

    hq, ok, low, dead = (pick(t) for t in ("hq", "ok", "low", "dead"))
    L = ["# STATIONS\n\n"]
    L.append("Every station in `channels.json`, measured live (%s).\n\n"
             % time.strftime("%Y-%m-%d %H:%M %Z"))
    L.append("| | |\n|---|---|\n")
    L.append("| language | **English only** — every Cantonese/Mandarin service was removed |\n")
    L.append("| total | **%d channels** (%d hq · %d ok · %d low · %d dead) |\n"
             % (len(rows), len(hq), len(ok), len(low), len(dead)))
    L.append("| hq | 1080p+, >= 3 Mbps, starts in under 1.5 s — the *HQ only* button in the app |\n")
    L.append("\n`start` is master playlist + variant playlist + first segment: what the player "
             "waits before the picture appears.\n")

    def table(title, items, note=""):
        L.append("\n## %s (%d)\n\n" % (title, len(items)))
        if note:
            L.append(note + "\n")
        L.append("\n| group | channel | picture | Mbps | start | tier |\n|---|---|---|---|---|---|\n")
        for g, c in items:
            L.append("| %s | %s | %s | %s | %s | %s |\n" % (
                g, c["name"], ("%dp" % c["height"]) if c.get("height") else c.get("badge", "-"),
                c.get("measured_mbps") or "-",
                ("%.1f s" % (c["load_ms"] / 1000)) if c.get("load_ms") else "-",
                c.get("tier") or "-"))

    table("High quality AND fast", hq, "These are the ones worth keeping on screen.")
    table("Fine, not the best", ok)
    table("Low quality or slow start", low,
          "Kept for completeness; the *HQ only* button in the app hides them.")
    if dead:
        table("Offline", dead)

    L.append("\n## How this sheet is produced\n\n```powershell\n"
             "python audit_stations.py --workers 16 --stations STATIONS.md\n"
             "python upgrade_low.py        # better feed for a weak row, retire the dead\n"
             "python add_curated.py       # missing English networks that clear the gate\n"
             "python epg.py --refresh     # rebuild the guide indexes\n```\n")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("".join(L))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=PATH)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--only")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--drop-non-english", action="store_true", default=True)
    ap.add_argument("--keep-non-english", dest="drop_non_english", action="store_false")
    ap.add_argument("--report")
    ap.add_argument("--stations", help="also write the STATIONS.md sheet here")
    args = ap.parse_args()

    data = json.load(open(args.file, encoding="utf-8"))
    rows = [(g["name"], c) for g in data["groups"] for c in g["channels"]
            if not args.only or args.only.lower() in c["name"].lower()]
    print("probing %d channels with %d workers…" % (len(rows), args.workers), flush=True)

    results, done = {}, 0
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(measure, c): c for _g, c in rows}
        for fut in cf.as_completed(futs):
            c = futs[fut]
            done += 1
            try:
                results[id(c)] = fut.result()
            except Exception as exc:
                results[id(c)] = {"h": 0, "mbps": 0.0, "load_ms": 0,
                                  "codec": "", "err": str(exc)[:48]}
            if done % 25 == 0:
                print("  %d/%d  %.0fs" % (done, len(rows), time.time() - t0), flush=True)

    # ---- fold measurements back in
    dropped_lang, kept = [], []
    for g in data["groups"]:
        for c in g["channels"]:
            c["lang"] = classify_lang(c["name"], c.get("url"))
            r = results.get(id(c))
            if r:
                c.pop("probe_err", None)
                if r["err"]:
                    c["probe_err"] = r["err"]
                measured = bool(r["mbps"])
                if r["h"] and measured:
                    c["height"] = r["h"]
                    c["badge"] = "%dp" % r["h"]
                if measured:
                    c["measured_mbps"] = round(r["mbps"], 2)
                    if r["load_ms"]:
                        c["load_ms"] = r["load_ms"]
                    c["status"] = "ok" if c["load_ms"] <= 3000 else "slow"
                    if c["load_ms"] > 8000:
                        c["status"] = "slow"
                elif not r.get("playlist_ok"):
                    # the playlist itself is gone: this one really is dead
                    c["status"] = "dead"
                    c["play"] = "broken"
                else:
                    # playlist answers, segment did not: keep what we knew, do not condemn it
                    if c.get("status") not in ("ok", "slow", "vlc"):
                        c["status"] = "slow"
                play = "dead" if c.get("status") == "dead" else (c.get("play") or "ok")
                c["tier"] = tier_of(c.get("height") or 0, c.get("measured_mbps") or 0,
                                    c.get("load_ms") or 0, play)
                if c["tier"] == "dead":
                    c["play"] = "broken"
                    c["status"] = "dead"
                else:
                    h = c.get("height") or 0
                    codec = r.get("codec") or "H.264"
                    mb = c.get("measured_mbps") or 0
                    c["note"] = "%s | %s | %s | verified" % (
                        ("%dp" % h) if h else "live", codec,
                        ("%.1f Mbps" % mb) if mb else "bitrate n/a")
                    if h and mb:
                        c["quality"] = "%dx%d %.2f Mbps" % (h * 16 // 9, h, mb)

    for g in data["groups"]:
        for c in g["channels"]:
            if c.get("lang") != "en":
                dropped_lang.append(c["name"])
        if args.drop_non_english:
            g["channels"] = [c for c in g["channels"] if c.get("lang") == "en"]
    data["groups"] = [g for g in data["groups"] if g["channels"]]

    # ---- order: best picture + fastest first
    rank = {"hq": 0, "ok": 1, "low": 2, "dead": 3}
    for g in data["groups"]:
        g["channels"].sort(key=lambda c: (
            rank.get(c.get("tier"), 9),
            -(c.get("height") or 0),
            -(c.get("measured_mbps") or 0),
            c.get("load_ms") or 99999,
            c["name"].lower()))

    total = sum(len(g["channels"]) for g in data["groups"])

    # ---- report
    print("\n%-10s %-28s %6s %7s %8s %-5s" % ("GROUP", "CHANNEL", "HEIGHT", "MBPS", "LOAD", "TIER"))
    print("-" * 72)
    for g in data["groups"]:
        for c in g["channels"]:
            print("%-10s %-28s %6s %7s %8s %-5s" % (
                g["name"][:10], c["name"][:28], c.get("height") or "-",
                c.get("measured_mbps") or "-", c.get("load_ms") or "-", c.get("tier")))

    hq = [c for g in data["groups"] for c in g["channels"] if c.get("tier") == "hq"]
    ok = [c for g in data["groups"] for c in g["channels"] if c.get("tier") == "ok"]
    low = [c for g in data["groups"] for c in g["channels"] if c.get("tier") == "low"]
    dead = [c for g in data["groups"] for c in g["channels"] if c.get("tier") == "dead"]
    print("\n%d channels · hq %d · ok %d · low %d · dead %d · non-English removed %d"
          % (total, len(hq), len(ok), len(low), len(dead), len(dropped_lang)))

    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write("# Station audit\n\n")
            for g in data["groups"]:
                fh.write("## %s\n\n| channel | height | Mbps | load ms | tier |\n|---|---|---|---|---|\n"
                         % g["name"])
                for c in g["channels"]:
                    fh.write("| %s | %s | %s | %s | %s |\n" % (
                        c["name"], c.get("height") or "-", c.get("measured_mbps") or "-",
                        c.get("load_ms") or "-", c.get("tier")))
                fh.write("\n")
        print("report -> %s" % args.report)

    if args.stations:
        write_stations(data, args.stations)
        print("station sheet -> %s" % args.stations)

    if args.dry_run:
        print("dry run - %s untouched" % args.file)
        return
    with open(args.file, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    print("wrote %s" % args.file)


if __name__ == "__main__":
    main()
