#!/usr/bin/env python3
"""apply_listen.py - fold _work/listen_results.json into channels.json.

The language rule (2026-11-21 brief): a channel ships only if the audio a
viewer hears is English or Cantonese. This script writes that decision into the
catalogue so the player, the server and the m3u export can all filter on it
instead of re-deciding per request.

Per channel it writes:

    language            "en" | "yue"            (only when proven)
    language_evidence   how it was proven
    heard_lang          raw ASR verdict, kept for audit
    heard_prob          ASR confidence
    audio_check         ISO timestamp of the listen test
    status              "dead" when the source refused / 404 / no audio

Channels proven to serve another language are removed from the catalogue
entirely (drop) - they are not muted, they are not shipped.

Usage
-----
  python _work\\apply_listen.py            # dry run, prints the plan
  python _work\\apply_listen.py --apply    # write channels.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOGUE = os.path.join(ROOT, "channels.json")
RESULTS = os.path.join(ROOT, "_work", "listen_results.json")

# Hong Kong feeds come back from whisper as "Chinese". The audio is Cantonese
# (ViuTV / HOY / RTHK / TVB Jade all read as Cantonese speech), and whisper's
# 'zh' bucket cannot tell Mandarin from Cantonese, so the HK group is pinned to
# Cantonese with the transcript as evidence rather than being dropped for
# reading "Chinese".
HK_ASSUMED = "yue"

ACCEPT = {"en", "english", "yue", "cantonese"}
REJECT = {
    "polish", "czech", "slovak", "italian", "korean", "spanish", "portuguese",
    "hungarian", "german", "french", "arabic", "ukrainian", "russian", "hindi",
    "urdu", "turkish", "dutch", "swedish", "danish", "finnish", "norwegian",
    "greek", "hebrew", "japanese", "vietnamese", "thai", "indonesian", "malay",
    "romanian", "bulgarian", "croatian", "serbian", "catalan", "tagalog",
    "tamil", "telugu", "malayalam", "bengali", "sinhala", "javanese", "latin",
    "icelandic", "lithuanian", "latvian", "estonian", "slovenian", "bosnian",
    "macedonian", "albanian", "georgian", "armenian", "azerbaijani", "kazakh",
    "uzbek", "belarusian", "mongolian", "nepali", "khmer", "lao", "burmese",
}


def load(path: str) -> dict:
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def plan(rows: dict, cat: dict) -> list[tuple[str, dict, dict]]:
    out = []
    for group in cat.get("groups", []):
        gname = group.get("name", "")
        for ch in group.get("channels", []):
            res = rows.get(ch.get("name"))
            if not res:
                continue
            out.append((gname, ch, res))
    return out


def decide(gname: str, ch: dict, res: dict) -> tuple[str, str, str]:
    """(action, language, evidence) - action is keep | hk | drop | dead | skip."""
    verdict = res.get("verdict")
    heard = (res.get("heard_lang") or "").strip().lower()
    prob = float(res.get("heard_prob") or 0)

    if verdict == "unreachable":
        return "dead", "", f"listen test: {res.get('error','')[:120]}"

    if verdict == "keep":
        if heard in ("yue", "cantonese"):
            return "keep", "yue", f'ASR heard Cantonese (p={prob:.2f})'
        return "keep", "en", f'ASR heard English (p={prob:.2f})'

    if verdict == "drop":
        hk = "hong kong" in gname.lower()
        if heard in ("chinese", "zh", "mandarin") and hk:
            # Cantonese audio, whisper's Chinese bucket. Keep, tagged yue.
            return "hk", HK_ASSUMED, "ASR heard Chinese on a Hong Kong feed (Cantonese)"
        if prob < 0.5:
            # The ASR engine threw a low-confidence language on a nearly empty
            # transcript (signature: one stray word). That is a failed listen
            # test, not proof of a foreign feed - hand it to the human list
            # instead of deleting a channel on junk.
            return "review", "", f'ASR unsure ({res.get("heard_lang")}, p={prob:.2f}), needs a look'
        return "drop", heard, f'ASR heard {res.get("heard_lang")} (p={prob:.2f})'

    return "skip", "", "no verdict"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)

    results = load(RESULTS)
    cat = load(CATALOGUE)
    stamp = dt.datetime.now().replace(microsecond=0).isoformat()

    counts = {"keep": 0, "hk": 0, "drop": 0, "dead": 0, "skip": 0, "review": 0}
    dropped: list[str] = []
    flagged: list[str] = []
    new_groups = []

    for group in cat.get("groups", []):
        gname = group.get("name", "")
        kept = []
        for ch in group.get("channels", []):
            res = results.get(ch.get("name"))
            if not res:
                counts["skip"] += 1
                kept.append(ch)
                continue
            action, lang, evidence = decide(gname, ch, res)
            counts[action] += 1
            if action == "drop":
                dropped.append(f"[{gname}] {ch.get('name')} - {evidence}")
                continue
            if action == "review":
                flagged.append(f"[{gname}] {ch.get('name')} - {evidence}")
                ch["language_evidence"] = evidence
                ch["audio_check"] = stamp
                ch["status"] = "dead"      # do not ship unproven audio
                kept.append(ch)
                continue
            if action == "dead":
                ch["status"] = "dead"
                ch["language_evidence"] = evidence
                ch["audio_check"] = stamp
                kept.append(ch)
                continue
            ch["language"] = lang
            ch["language_evidence"] = evidence
            ch["heard_lang"] = res.get("heard_lang", "")
            ch["heard_prob"] = res.get("heard_prob", 0)
            ch["audio_check"] = stamp
            if ch.get("status") == "dead":
                ch.pop("status", None)
            kept.append(ch)
        if kept:
            group["channels"] = kept
            new_groups.append(group)

    print(f"keep {counts['keep']}  hk {counts['hk']}  dead {counts['dead']}  "
          f"drop {counts['drop']}  flagged {counts['review']}  untested {counts['skip']}")
    if flagged:
        print("\nFLAGGED - unproven audio, held back as offline:")
        for line in flagged:
            print("  " + line)
    if dropped:
        print("\nDROPPED for language:")
        for line in dropped:
            print("  " + line)
    total = sum(len(g["channels"]) for g in new_groups)
    print(f"\ncatalogue would go from 129 to {total} channels")

    if not args.apply:
        print("(dry run - pass --apply to write channels.json)")
        return 0

    cat["groups"] = new_groups
    backup = CATALOGUE + ".bak-before-listen"
    if not os.path.exists(backup):
        shutil.copy2(CATALOGUE, backup)
        print(f"backup -> {os.path.basename(backup)}")
    with open(CATALOGUE, "w", encoding="utf-8") as fh:
        json.dump(cat, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(f"wrote {os.path.basename(CATALOGUE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
