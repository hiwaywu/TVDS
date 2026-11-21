#!/usr/bin/env python3
"""language_gate.py - enforce the English + Cantonese only rule.

The catalogue (`channels.json`) has no language field, so a channel's language
can only be proved from its source, not guessed from its name. That is exactly
how a Portuguese "Lifetime" and a Hungarian "Investigation Discovery" got into
the catalogue during the 2026-11-21 session: the name matched, the language did
not.

This tool does two things:

  1. AUDIT  - for every channel, report what language(s) the source serves:
              declared HLS audio renditions (LANGUAGE=) plus a screenshot of the
              channel bug/on-screen text for sources with no separate audio
              groups.
  2. TAG    - write the verified language back into channels.json as
                  "language": "en" | "yue" | "zh-HK" | ...
                  "language_evidence": "<how it was proved>"
              so the player, the m3u export and the next pipeline pass can all
              filter on it.

Rule being enforced: a channel is KEPT only if the audio a viewer actually
hears is English or Cantonese. Anything else is DROPPED, not "played but
muted" and not "shown with a foreign soundtrack".

Usage
-----
  python _work/language_gate.py audit            # print a language report
  python _work/language_gate.py audit --json     # machine readable
  python _work/language_gate.py probe <url>      # inspect one source
  python _work/language_gate.py tag --apply      # write language fields

Exit codes: 0 ok, 1 nothing to do / tool missing, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOGUE = os.path.join(ROOT, "channels.json")

# Languages we accept as "the viewer hears this". Feeds tag sloppily - ISO-639-2
# "eng" ("NDTV 24x7" publishes exactly that) is still English.
ACCEPT = {"en", "eng"}
# Cantonese: HLS almost never publishes "yue". Hong Kong feeds tag either
# "zh-HK"/"zh-yue", an opaque token like "ch1", or nothing at all.
ACCEPT_HK = {"yue", "zh-hk", "zh-yue", "yue-hk"}
# A Chinese track tagged just "zh"/"chi" is ambiguous between Cantonese and
# Mandarin - flag it, do not silently accept it.
AMBIGUOUS = {"zh", "chi", "cmn", "zho", "chs", "cht"}
# Not a language code at all: some encoders dump a track index into LANGUAGE=.
# ViuTV publishes LANGUAGE="ch1". Treat as untagged, never as a verdict.
NOT_A_LANGUAGE = re.compile(r"^(ch|a|audio|track|trk)?\d+$", re.I)

# Names that make a source obviously not English without probing it. Used as a
# *rejection* signal only - never as proof of English.
FOREIGN_URL_HINTS = re.compile(
    r"(?:/|_|-)(hun|id_hun|ara|arab|arb|spa|esp|por|pt|fra|fre|deu|ger|ita|ita|"
    r"tur|rus|pol|nld|dut|swe|nor|dan|fin|ell|gre|heb|hin|tam|tel|urd|ben|"
    r"vie|tha|ind|msa|fil|tgl)(?:/|_|-|\.|$)",
    re.I,
)


def load_catalogue() -> dict:
    with open(CATALOGUE, "r", encoding="utf-8") as fh:
        return json.load(fh)


def iter_channels(data: dict):
    for group in data.get("groups", []):
        for ch in group.get("channels", []):
            yield group.get("name", ""), ch


def fetch(url: str, timeout: float = 12.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "VLC/3.0.20 LibVLC/3.0.20"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def audio_renditions(playlist: str) -> list[dict]:
    """Pull every #EXT-X-MEDIA:TYPE=AUDIO rendition out of a master playlist."""
    out = []
    for line in playlist.splitlines():
        line = line.strip()
        if not line.startswith("#EXT-X-MEDIA:"):
            continue
        if 'TYPE=AUDIO' not in line:
            continue
        attrs = {}
        body = line[len("#EXT-X-MEDIA:"):]
        for match in re.finditer(r'([A-Z-]+)=("[^"]*"|[^,]*)', body):
            attrs[match.group(1)] = match.group(2).strip('"')
        out.append(
            {
                "name": attrs.get("NAME", ""),
                "lang": (attrs.get("LANGUAGE") or "").lower(),
                "default": attrs.get("DEFAULT", "").upper() == "YES",
                "group": attrs.get("GROUP-ID", ""),
            }
        )
    return out


def normalise_lang(raw: str) -> str:
    """Lower-case and strip region/script: 'en-US' -> 'en', 'zh-Hant-HK' -> 'zh'."""
    lang = (raw or "").strip().lower().replace("_", "-")
    if not lang:
        return ""
    return lang.split("-")[0] if not lang.startswith("zh-") else lang


def decide(ch: dict, renditions: list[dict], hk_origin: bool = False) -> tuple[str, str, str]:
    """Return (verdict, listening_language, evidence).

    verdict: keep | drop | review
    """
    url = ch.get("url", "")

    if renditions:
        langs = {normalise_lang(r["lang"]) for r in renditions if r["lang"]}
        langs = {l for l in langs if not NOT_A_LANGUAGE.match(l)}
        # The rendition the viewer hears by default is the one that matters.
        default = next((r for r in renditions if r["default"]), None)
        heard = normalise_lang(default["lang"]) if default else ""
        if NOT_A_LANGUAGE.match(heard or ""):
            heard = ""  # 'ch1' is a track index, not a language

        if heard in ACCEPT:
            return "keep", "en", f'HLS default audio LANGUAGE="{heard}"'
        if heard in ACCEPT_HK:
            return "keep", "yue", f'HLS default audio LANGUAGE="{heard}" (Cantonese)'
        if heard in AMBIGUOUS:
            if hk_origin:
                return "review", heard, f'HLS default audio LANGUAGE="{heard}" - Chinese but not Cantonese-tagged; hear it to confirm'
            return "review", heard, f'HLS default audio LANGUAGE="{heard}" is Chinese, not Cantonese'
        if langs & ACCEPT:
            return "keep", "en", f'HLS offers English; default is "{heard or "untagged"}" - player must select it explicitly'
        if langs & ACCEPT_HK:
            return "keep", "yue", f'HLS offers Cantonese; default is "{heard or "untagged"}" - player must select it explicitly'
        if heard:
            return "drop", heard, f'HLS default audio LANGUAGE="{heard}" is neither English nor Cantonese'
        # Renditions exist but none declare a usable language.
        if len(renditions) > 1:
            return "review", "", f"{len(renditions)} audio renditions with no usable LANGUAGE tag - needs a listen test"
        return "review", "", "single untagged audio rendition - needs a listen test"

    # No separate audio groups: audio is muxed into the video variant.
    if FOREIGN_URL_HINTS.search(url):
        hint = FOREIGN_URL_HINTS.search(url).group(1).lower()
        return "drop", hint, f"no LANGUAGE tag, but source path marks language '{hint}'"

    if ch.get("status") == "dead":
        return "review", "", "dead source - language cannot be checked"
    return "review", "", "muxed audio with no LANGUAGE tag - needs a screenshot/listen test"


def probe(url: str) -> dict:
    try:
        playlist = fetch(url)
    except Exception as exc:  # noqa: BLE001 - report, do not crash the sweep
        return {"ok": False, "error": str(exc), "renditions": []}
    return {"ok": True, "renditions": audio_renditions(playlist)}


def cmd_audit(as_json: bool) -> int:
    data = load_catalogue()
    rows = []
    for group, ch in iter_channels(data):
        info = probe(ch.get("url", ""))
        hk = "hong kong" in (group or "").lower()
        verdict, lang, evidence = decide(ch, info["renditions"], hk_origin=hk)
        rows.append(
            {
                "group": group,
                "name": ch.get("name", ""),
                "url": ch.get("url", ""),
                "verdict": verdict,
                "language": lang,
                "evidence": evidence,
                "reachable": info["ok"],
            }
        )

    if as_json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0

    buckets = {"keep": [], "review": [], "drop": []}
    for row in rows:
        buckets[row["verdict"]].append(row)

    print(f"KEEP   {len(buckets['keep']):3d}  proven English/Cantonese")
    print(f"REVIEW {len(buckets['review']):3d}  needs a listen test")
    print(f"DROP   {len(buckets['drop']):3d}  wrong language")
    print()
    for label in ("drop", "review"):
        if not buckets[label]:
            continue
        print(f"--- {label.upper()} ---")
        for row in buckets[label]:
            print(f"  [{row['group']}] {row['name']:<28} {row['language'] or '?':<8} {row['evidence']}")
        print()
    return 0


def cmd_probe(url: str) -> int:
    info = probe(url)
    print(json.dumps(info, indent=2, ensure_ascii=False))
    return 0 if info["ok"] else 1


def cmd_tag(apply: bool) -> int:
    data = load_catalogue()
    changed = 0
    for group, ch in iter_channels(data):
        info = probe(ch.get("url", ""))
        hk = "hong kong" in (group or "").lower()
        verdict, lang, evidence = decide(ch, info["renditions"], hk_origin=hk)
        if verdict == "review":
            continue  # never write a guess
        if ch.get("language") != lang or ch.get("language_evidence") != evidence:
            ch["language"] = lang
            ch["language_evidence"] = evidence
            changed += 1

    print(f"{changed} channels would gain a language tag")
    if not apply:
        print("(dry run - pass --apply to write channels.json)")
        return 0
    if not changed:
        return 0
    backup = CATALOGUE + ".bak-before-language"
    if not os.path.exists(backup):
        shutil.copy2(CATALOGUE, backup)
        print(f"backup -> {os.path.basename(backup)}")
    with open(CATALOGUE, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(f"wrote {os.path.basename(CATALOGUE)}")
    return 0


def cmd_screenshot(url: str, out: str, at: float = 4.0) -> int:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("ffmpeg not on PATH", file=sys.stderr)
        return 1
    cmd = [ffmpeg, "-y", "-v", "error", "-ss", str(at), "-i", url, "-frames:v", "1", out]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stderr.strip(), file=sys.stderr)
        return 1
    print(f"wrote {out}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    audit = sub.add_parser("audit", help="report the language of every channel")
    audit.add_argument("--json", action="store_true")

    one = sub.add_parser("probe", help="inspect one source URL")
    one.add_argument("url")

    tag = sub.add_parser("tag", help="write verified language tags into channels.json")
    tag.add_argument("--apply", action="store_true")

    shot = sub.add_parser("shot", help="screenshot a source (listen/see test)")
    shot.add_argument("url")
    shot.add_argument("out")
    shot.add_argument("--at", type=float, default=4.0)

    args = parser.parse_args(argv)

    if args.cmd == "audit":
        return cmd_audit(args.json)
    if args.cmd == "probe":
        return cmd_probe(args.url)
    if args.cmd == "tag":
        return cmd_tag(args.apply)
    if args.cmd == "shot":
        return cmd_screenshot(args.url, args.out, args.at)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
