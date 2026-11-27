#!/usr/bin/env python3
"""
make_guide.py - write the TV guide as one small JSON file the apps can download directly.

The phone app has no PC to ask for listings, so a GitHub Action (.github/workflows/guide.yml)
runs `epg.py --refresh` and this script every few hours and publishes the result on the
`guide` branch:

    https://raw.githubusercontent.com/hiwaywu/TVDS/guide/guide.json

The payload has the same shape as the server's /api/epg?full=1 ({channels: {name: {now,
next, progs: [[start, stop, title], ...]}}}), with a longer window (1 hour back, 30 hours
ahead) so a file that is a few hours old still covers the rest of the day.

  python epg.py --refresh
  python make_guide.py --out guide.json
"""

import argparse
import json
import os
import sys
import time

import epg

ROOT = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--channels", default=os.path.join(ROOT, "channels.json"))
    ap.add_argument("--out", default=os.path.join(ROOT, "guide.json"))
    ap.add_argument("--hours", type=int, default=30, help="hours of listings ahead of now")
    ap.add_argument("--min-covered", type=int, default=30,
                    help="refuse to write a guide that lost most of its sources")
    args = ap.parse_args()

    data = json.load(open(args.channels, encoding="utf-8"))
    chans = [(g["name"], c["name"]) for g in data["groups"] for c in g["channels"]
             if c.get("status") != "dead"]
    hidden = {c["name"] for g in data["groups"] for c in g["channels"] if c.get("guide_hidden")}

    guide = epg.guide(chans, full=True, hidden=hidden, ahead=args.hours * 3600, cap=None)
    covered = len(guide)
    if covered < args.min_covered:
        print("only %d of %d channels have listings - not publishing" % (covered, len(chans)))
        sys.exit(1)

    payload = {
        "generated": int(time.time()),
        "covered": covered,
        "total": len(chans),
        "channels": guide,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    missing = [n for _, n in chans if n not in guide]
    print("guide: %d of %d channels, %d programmes, %.0f KB -> %s" % (
        covered, len(chans), sum(len(v.get("progs") or []) for v in guide.values()),
        os.path.getsize(args.out) / 1024, args.out))
    if missing:
        print("no listings: " + ", ".join(missing))


if __name__ == "__main__":
    main()
