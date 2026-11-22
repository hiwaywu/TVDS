# _work - working data for the language gate

This directory is scratch: probes, models, captures and screenshots. It is not
part of the shipped app. `HANDOFF_LANGUAGE.md` in the repo root is the write-up;
this file only indexes what is here.

| File / dir | What it is | Keep? |
|---|---|---|
| `listen.py` | **The tool.** Records 40-60 s of a channel, runs Whisper, returns the language it heard. Drives the whole rule. | Keep |
| `apply_listen.py` | Folds `listen_results.json` into `channels.json` (language tags, dead rows, drops). Dry run by default. | Keep |
| `listen_results.json` | Per-channel verdict: heard language, confidence, transcript, screenshot name. | Keep, regenerate anytime |
| `listen_sweep.log` | The last full run, channel by channel, with transcripts. | Regenerable |
| `bin/faster-whisper/` | whisper-faster r192.3 standalone (CUDA build; run with `--device cpu`). | Keep, 88 MB |
| `bin/models/faster-whisper-small/` | Multilingual `small` - the only model that reports "Detected language". 461 MB. | Keep |
| `bin/models/small.en/` | English-only small. Never use for detection. | Optional |
| `shots/` | Captured frames used to confirm channel identity. | Regenerable |
| `gatest/` | Synthetic HLS + catalogue used to prove the server gate returns 451. | Regenerable |
| `language_gate.py`, `language_audit.json` | The previous metadata-only audit. Superseded by `listen.py`; kept for history. | Reference |
| `channels.backup.json` (in repo `_work/`) | Pre-session catalogue if a revert is needed. | One more session |

## Regenerating the verdicts

```powershell
cd C:\AI\TVDS
$env:TVDS_MODEL="small"; $env:TVDS_MODEL_DIR="C:\AI\TVDS\_work\bin\models"
python _work\listen.py --all --workers 4      # ~15 min for the whole catalogue
python _work\listen.py --report               # print what is stored
python _work\apply_listen.py                  # dry run: who ships, who drops
python _work\apply_listen.py --apply          # write channels.json
python make_m3u.py                            # re-export the 80-channel playlist
```

ffmpeg is taken from `%LOCALAPPDATA%\Programs\LNV\Stremio-4\ffmpeg.exe` unless
`TVDS_FFMPEG` says otherwise.