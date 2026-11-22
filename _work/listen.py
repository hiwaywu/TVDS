#!/usr/bin/env python3
"""listen.py - prove what language a channel's audio actually is.

The 2026-11-21 handoff left 121 of 131 channels in REVIEW because HLS metadata
says nothing about muxed audio. This tool answers the question the only honest
way: it records ~30 s of the channel, runs it through Whisper, and asks the ASR
engine which language it heard. The model is multilingual, so a Spanish History
Channel comes back "Spanish", not "English, poorly transcribed".

Output per channel (also written to _work/listen_results.json):

    heard_lang      'en' | 'yue' | 'zh' | 'es' | ...   ASR verdict
    heard_prob      confidence of that verdict
    transcript      first ~400 chars, so a human can sanity-check the verdict
    screenshot      frame path + a look at the channel bug

Rule: audio must be English or Cantonese. PDF/ID/relay sources that come back
Spanish/Hungarian/Portuguese are dropped, not shipped.

Usage
-----
  python _work\\listen.py 1                 # the 10 relay channels
  python _work\\listen.py --group "Hong Kong"
  python _work\\listen.py --name CNN
  python _work\\listen.py --all --workers 3
  python _work\\listen.py --resume 1        # skip channels already in results
"""

from __future__ import annotations

import argparse
import concurrent.futures as futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "_work")
CATALOGUE = os.path.join(ROOT, "channels.json")
RESULTS = os.path.join(WORK, "listen_results.json")
SHOTS = os.path.join(WORK, "shots")

FFMPEG = os.environ.get("TVDS_FFMPEG") or r"C:\Users\hiway\AppData\Local\Programs\LNV\Stremio-4\ffmpeg.exe"
FFPROBE = os.environ.get("TVDS_FFPROBE") or r"C:\Users\hiway\AppData\Local\Programs\LNV\Stremio-4\ffprobe.exe"
WHISPER = os.environ.get("TVDS_WHISPER") or os.path.join(
    WORK, "bin", "faster-whisper", "Whisper-Faster", "whisper-faster.exe"
)
MODEL_DIR = os.environ.get("TVDS_MODEL_DIR") or os.path.join(
    WORK, "bin", "faster-whisper", "Whisper-Faster", "_models"
)
MODEL = os.environ.get("TVDS_MODEL") or "medium.en"

SECONDS = int(os.environ.get("TVDS_LISTEN_SECONDS", "30"))
UA = "VLC/3.0.20 LibVLC/3.0.20"

# Soft log: Python's stdout is block-buffered when redirected to a file and the
# parent then shows no progress for minutes. Write the log file ourselves.
LOG = os.path.join(WORK, "listen_sweep.log")


def log(line: str) -> None:
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass

# Whisper's multilingual labels -> our vocabulary. Cantonese and Mandarin are
# separate whisper languages ('yue' / 'zh'), which is exactly the distinction
# the catalogue rule needs.
ACCEPT = {"en": "en", "english": "en", "yue": "yue", "cantonese": "yue"}
RULES = {"zh": "zh-mandarin", "chinese": "zh-mandarin", "mandarin": "zh-mandarin"}


def load_results() -> dict:
    if os.path.exists(RESULTS):
        with open(RESULTS, "r", encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def save_results(data: dict) -> None:
    os.makedirs(WORK, exist_ok=True)
    with open(RESULTS, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False, sort_keys=True)


def catalogue() -> list[dict]:
    with open(CATALOGUE, "r", encoding="utf-8-sig") as fh:
        cat = json.load(fh)
    rows = []
    for group in cat.get("groups", []):
        for ch in group.get("channels", []):
            rows.append({"group": group.get("name", ""), "name": ch.get("name", ""),
                         "url": ch.get("url", ""), "status": ch.get("status", ""),
                         "channel": ch})
    return rows


def run(cmd: list[str], timeout: int = 150) -> tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return (p.returncode,
                p.stdout.decode("utf-8", "replace") if p.stdout else "",
                p.stderr.decode("utf-8", "replace") if p.stderr else "")
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"


def capture_audio(url: str, wav: str) -> tuple[bool, str]:
    """Pull a WAV straight from the live stream; ffmpeg handles HLS itself."""
    cmd = [FFMPEG, "-y", "-nostdin", "-v", "error", "-user_agent", UA,
           "-i", url, "-t", str(SECONDS), "-vn", "-ac", "1", "-ar", "16000",
           "-af", "volume=3", wav]
    code, _, err = run(cmd, timeout=SECONDS + 90)
    ok = code == 0 and os.path.exists(wav) and os.path.getsize(wav) > 8000
    return ok, err.strip()[-300:]


def capture_frame(url: str, out_jpg: str) -> bool:
    cmd = [FFMPEG, "-y", "-nostdin", "-v", "error", "-user_agent", UA,
           "-ss", "6", "-i", url, "-frames:v", "1", "-q:v", "4", out_jpg]
    code, _, _ = run(cmd, timeout=120)
    return code == 0 and os.path.exists(out_jpg) and os.path.getsize(out_jpg) > 2000


LANG_RE = re.compile(r"Detected language '([^']+)' with probability ([0-9.]+)")


def transcribe(wav: str, tmpdir: str) -> dict:
    cmd = [WHISPER, "--model", MODEL, "--model_dir", MODEL_DIR, wav,
           "--device", "cpu", "--output_format", "json", "--output_dir", tmpdir,
           "--language_detection_threshold", "0", "--vad_filter", "False",
           "--threads", "4"]
    code, out, err = run(cmd, timeout=900)
    blob = out + err
    hit = LANG_RE.search(blob)
    heard, prob = (hit.group(1), float(hit.group(2))) if hit else ("?" , 0.0)
    text = ""
    stem = os.path.splitext(os.path.basename(wav))[0]
    jpath = os.path.join(tmpdir, stem + ".json")
    if os.path.exists(jpath):
        with open(jpath, "r", encoding="utf-8", errors="replace") as fh:
            try:
                text = (json.load(fh).get("text") or "").strip()
            except json.JSONDecodeError:
                text = ""
    return {"asr_code": code, "heard_lang": heard, "heard_prob": prob,
            "transcript": text[:600], "nonspeech": not text}


def verdict_for(heard: str) -> str:
    key = heard.strip().lower()
    if key in ACCEPT:
        return "keep"
    if key in RULES:
        return "drop" if RULES[key] == "zh-mandarin" else "review"
    if key in {"?", ""}:
        return "review"
    return "drop"


def listen_one(row: dict, slug: str) -> dict:
    tmpdir = tempfile.mkdtemp(prefix="tvds_")
    wav = os.path.join(tmpdir, "a.wav")
    jpg = os.path.join(SHOTS, slug + ".jpg")
    try:
        ok, err = capture_audio(row["url"], wav)
        if not ok:
            return {"group": row["group"], "name": row["name"], "url": row["url"],
                    "verdict": "unreachable", "heard_lang": "", "heard_prob": 0.0,
                    "transcript": "", "error": err or "no audio"}
        info = transcribe(wav, tmpdir)
        os.makedirs(SHOTS, exist_ok=True)
        capture_frame(row["url"], jpg)
        return {"group": row["group"], "name": row["name"], "url": row["url"],
                "verdict": verdict_for(info["heard_lang"]),
                "heard_lang": info["heard_lang"], "heard_prob": info["heard_prob"],
                "transcript": info["transcript"], "nonspeech": info["nonspeech"],
                "shot": os.path.basename(jpg) if os.path.exists(jpg) else "",
                "checked": "audio-asr"}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def select(rows: list[dict], args) -> list[dict]:
    if args.name:
        want = [n.strip().lower() for n in args.name.split(",")]
        return [r for r in rows if r["name"].lower() in want or any(r["name"].lower() == w for w in want)]
    if args.group:
        return [r for r in rows if r["group"].lower() == args.group.lower()]
    if args.relay:
        return [r for r in rows if "4.30.180.36" in r["url"]]
    if args.all:
        return rows
    if args.only_dead:
        return [r for r in rows if r["status"] == "dead"]
    return rows


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--relay", action="store_true", help="the 4.30.180.36 relay channels")
    ap.add_argument("--group")
    ap.add_argument("--name", help="comma separated channel names")
    ap.add_argument("--only-dead", action="store_true")
    ap.add_argument("--resume", action="store_true", help="skip channels already measured")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--report", action="store_true", help="only print the existing results")
    args = ap.parse_args(argv)

    for tool in (FFMPEG, WHISPER):
        if not os.path.exists(tool):
            print(f"missing tool: {tool}", file=sys.stderr)
            return 1

    results = load_results()

    if args.report:
        summarise(results)
        return 0

    rows = select(catalogue(), args)
    if args.resume:
        rows = [r for r in rows if r["name"] not in results]
    if not rows:
        print("nothing selected")
        summarise(results)
        return 0

    os.makedirs(SHOTS, exist_ok=True)
    log(f"listening to {len(rows)} channels, {SECONDS}s each, {args.workers} workers")
    done = 0
    with futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = {}
        for row in rows:
            slug = re.sub(r"[^a-z0-9]+", "-", row["name"].lower()).strip("-")
            jobs[pool.submit(listen_one, row, slug)] = row
        for job in futures.as_completed(jobs):
            row = jobs[job]
            try:
                res = job.result()
            except Exception as exc:  # noqa: BLE001
                res = {"group": row["group"], "name": row["name"], "url": row["url"],
                       "verdict": "error", "heard_lang": "", "heard_prob": 0.0,
                       "transcript": "", "error": str(exc)}
            results[row["name"]] = res
            done += 1
            log(f"[{done:3d}/{len(rows)}] {res['verdict']:<8} {res['name']:<26} "
                f"{res.get('heard_lang','') or '?':<10} {res.get('heard_prob',0):.2f}  "
                f"{(res.get('transcript') or res.get('error',''))[:90]}")
            save_results(results)

    summarise(results)
    return 0


def summarise(results: dict) -> None:
    buckets: dict[str, list[dict]] = {}
    for res in results.values():
        buckets.setdefault(res.get("verdict", "?"), []).append(res)
    for key in ("keep", "review", "drop", "unreachable", "error"):
        print(f"{key.upper():<12}{len(buckets.get(key, []))}")
    for key in ("drop", "unreachable", "review"):
        items = buckets.get(key, [])
        if not items:
            continue
        print(f"\n--- {key.upper()} ---")
        for res in sorted(items, key=lambda r: r["name"]):
            print(f"  {res['name']:<28} {(res.get('heard_lang') or '?'):<12} "
                  f"{(res.get('transcript') or res.get('error',''))[:110]}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

