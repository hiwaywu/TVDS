# _work/ — 2026-11-21 session working data

This directory is **scratch data from the 2026-11-21 "stations timing out"
session**, kept so the next session can resume without re-doing hours of
probing. It is not part of the shipped app.

| File / dir | What it is | Keep? |
|---|---|---|
| `language_gate.py` | **The tool worth keeping.** Audits/proves per-channel language and writes `language` tags. See `HANDOFF.md`. | Keep, promote to repo root later |
| `language_audit.json` | Full 129-channel language audit output (JSON) | Keep, regenerate anytime |
| `channels.backup.json` | `channels.json` snapshot taken before this session's source swaps | Keep for one more session, then delete |
| `alternates.json`, `ranked.jsonl`, `best.txt`, `best.py`, `find_alternates.py`, `rank_alternates.py`, `apply_sources.py` | Source-hunting/ranking runs. **These are how the wrong-language sources got in** — see HANDOFF §5. | Reference only |
| `relay_probe.py`, `soak.py`, `check_syntax.py` | Probes for the `4.30.180.36` relay, playback soak, syntax gate | Reference only |
| `final_targets.json`, `index.m3u`, `movies.m3u`, `news.m3u` | Channel lists used during the sweep | Reference only |
| `installed.apk` | The APK that was side-loaded to the Fire TV for testing | Delete |
| `shots/`, `devshots/`, `v2/` | ffmpeg screen captures used to check channel identity/language | **Delete before committing** (regenerable) |

## Regenerating the language audit

```powershell
cd 'C:\AI STUFF\TVDS'
python _work\language_gate.py audit          # human readable
python _work\language_gate.py audit --json   # machine readable
python _work\language_gate.py probe <url>    # one source
python _work\language_gate.py shot <url> out.jpg   # look/listen test
python _work\language_gate.py tag --apply    # write verified tags (dry run by default)
```

Takes a few minutes — it opens every source.
