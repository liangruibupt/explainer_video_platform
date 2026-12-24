# AI coding pipeline in this repo

Issues are worked by the [ai-coding-pipeline](https://github.com/liangruibupt/ai-coding-pipeline) Azure fleet: crews `alpha` and `beta` (label `crew:<name>`), a lead and a reviewer on the control VM. Labels and their meaning: ai-coding-pipeline `docs/protocol.md`. Merged branches are deleted (repo setting and reviewer).

## Runtime
What a new VM or contributor needs before the verify commands (`.pipeline/config.json`) and the studio will run:

- **Node `>=20.19`**: `engines` in `web/package.json`. The fleet runs v26 LTS. (`docs/STUDIO.md` still says Node 22 for the studio; `engines` is the enforced minimum.)
- **Python 3.12 venv**: `python3 -m venv .venv && .venv/bin/pip install -q -r server/requirements-dev.txt` (the verify command in `.pipeline/config.json`; Python version from `AGENTS.md`).
- **`ffmpeg` and `ffprobe` on `PATH`**: the film code calls `ffprobe` for media probes (`server/app/film/audio.py`, `server/app/film/ai_shots.py`) and `ffmpeg` to assemble (`server/app/film/assemble.py`). The verify subset does not need them; the rest of the suite does (`AGENTS.md`).
- **`EVP_FILM_HOME` must be a persistent path** (default `~/.cache/evp-film`). A path under `/tmp`, `/var/tmp` or `$TMPDIR` is refused, because losing `ai/ledger.json` silently breaks the 90 s AI-video cap. Details: `docs/FILM.md`.
- **Azure is keyless** (`DefaultAzureCredential`); Foundry settings come from `EVP_FOUNDRY_*` environment variables, never the repo (`AGENTS.md`).

## Change log
| Date | Change |
|---|---|
| 2026-12-23 | Bootstrap: `.pipeline/config.json`, `AGENTS.md`, PR template, Requirement issue form, `server/requirements-dev.txt`, `server/tests/foundry/test_contract.py`, spec `docs/FOUNDRY_MEDIA.md`. |
| 2026-12-23 | G0 (#91): `.pipeline/config.json` verify pytest command also runs `server/tests/film` (product owner approved on 2026-12-23). |
