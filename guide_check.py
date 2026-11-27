#!/usr/bin/env python3
"""
guide_check.py - is each channel's guide right? Look at the picture.

Comparing two listing providers only shows whether they agree with each other. The common real
fault is different: the stream is another feed than the one the listing describes (a station's
24/7 streaming channel instead of its broadcast, the Pacific feed 3 hours behind, a regional
edition). The only reliable test is what is on screen, so this grabs one live frame per channel
and lays it out next to what the guide says is on now, before and after, and 3 hours ago (what a
West Coast feed would be showing).

  python epg.py --refresh
  python guide_check.py                     # -> _work/guidecheck/sheet*.jpg + report.json
  python guide_check.py --only "PBS,Comet"  # just these channels

Read the sheets, then fix a wrong channel in guide_map.json (a pin to the listing that matches,
an "@offset" for a delayed feed) or hide it with "guide_hidden": true in channels.json.
Needs ffmpeg on PATH and Pillow.
"""

import argparse
import concurrent.futures as cf
import json
import os
import re
import subprocess
import time

import epg
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.abspath(__file__))


def font(size, bold=False):
    for f in (("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), ("arialbd.ttf" if bold else "arial.ttf")):
        for d in ("/usr/share/fonts/truetype/dejavu", "C:/Windows/Fonts", "/Library/Fonts", ""):
            try:
                return ImageFont.truetype(os.path.join(d, f) if d else f, size)
            except Exception:
                continue
    return ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "_work", "guidecheck"))
    ap.add_argument("--only", help="comma separated channel names")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    data = json.load(open(os.path.join(ROOT, "channels.json"), encoding="utf-8"))
    chans = [(g["name"], c) for g in data["groups"] for c in g["channels"] if c.get("status") != "dead"]
    if args.only:
        want = {n.strip() for n in args.only.split(",")}
        chans = [x for x in chans if x[1]["name"] in want]
    pairs = [(g, c["name"]) for g, c in chans]
    hidden = {c["name"] for _, c in chans if c.get("guide_hidden")}

    now = time.time()
    g_now = epg.guide(pairs, full=True, hidden=hidden, ahead=6 * 3600, cap=None)
    real = epg.time.time
    epg.time.time = lambda: now - 3 * 3600
    try:
        g_west = epg.guide(pairs, hidden=hidden)
    finally:
        epg.time.time = real
    hm = lambda t: time.strftime("%H:%M", time.localtime(t))

    def grab(item):
        _, c = item
        dst = os.path.join(args.out, re.sub(r"[^\w.-]+", "_", c["name"]) + ".jpg")
        hdr = ["-headers", "Referer: %s\r\n" % c["referer"]] if c.get("referer") else []
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-rw_timeout", "15000000"] + hdr + [
            "-i", c["url"], "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "5", dst]
        try:
            subprocess.run(cmd, timeout=40, check=True, capture_output=True)
            return c["name"], dst if os.path.exists(dst) else None
        except Exception:
            return c["name"], None

    with cf.ThreadPoolExecutor(10) as ex:
        shots = dict(ex.map(grab, chans))

    def fmt(r):
        return r and "%s-%s %s" % (hm(r[0][0]), hm(r[0][1]), r[0][2])

    report = {}
    for g, c in chans:
        n = c["name"]
        rows = (g_now.get(n) or {}).get("progs") or []
        w = (g_west.get(n) or {}).get("now")
        report[n] = {
            "group": g, "frame": shots.get(n), "hidden": n in hidden,
            "matched": n in g_now and g_now[n]["src"] + ":" + g_now[n]["matched"],
            "now": fmt([r for r in rows if r[0] <= now < r[1]]),
            "prev": fmt([r for r in rows if r[1] <= now][-1:]),
            "next": fmt([r for r in rows if r[0] >= now][:1]),
            "west": w and w["title"],
        }
    json.dump(report, open(os.path.join(args.out, "report.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    f, b = font(15), font(17, True)
    have = [n for n in report if report[n]["frame"]]
    TW, TH, TXT, PER = 640, 360, 112, 12
    for s in range(0, len(have), PER):
        batch = have[s:s + PER]
        sheet = Image.new("RGB", (3 * TW, ((len(batch) + 2) // 3) * (TH + TXT)), (20, 20, 26))
        d = ImageDraw.Draw(sheet)
        for i, n in enumerate(batch):
            x, y = (i % 3) * TW, (i // 3) * (TH + TXT)
            try:
                im = Image.open(report[n]["frame"]).convert("RGB")
                im.thumbnail((TW, TH))
                sheet.paste(im, (x + (TW - im.width) // 2, y))
            except Exception:
                pass
            r = report[n]
            d.text((x + 8, y + TH + 4), "%d. %s%s" % (s + i + 1, n, "  [hidden]" if r["hidden"] else ""), font=b, fill=(255, 230, 120))
            d.text((x + 8, y + TH + 26), "NOW  " + (r["now"] or "-")[:62], font=f, fill=(255, 255, 255))
            d.text((x + 8, y + TH + 46), "prev " + (r["prev"] or "-")[:62], font=f, fill=(170, 170, 180))
            d.text((x + 8, y + TH + 66), "next " + (r["next"] or "-")[:62], font=f, fill=(170, 170, 180))
            d.text((x + 8, y + TH + 86), "-3h  " + (r["west"] or "-")[:62], font=f, fill=(120, 200, 255))
        sheet.save(os.path.join(args.out, "sheet%d.jpg" % (s // PER + 1)), quality=82)
    print("frames %d of %d at %s -> %s" % (len(have), len(chans), hm(now), args.out))
    missing = [n for n in report if not report[n]["frame"]]
    if missing:
        print("no picture (stream unreachable from here): " + ", ".join(missing))


if __name__ == "__main__":
    main()
