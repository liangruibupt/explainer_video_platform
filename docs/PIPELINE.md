# AI coding pipeline in this repo

Issues are worked by the [ai-coding-pipeline](https://github.com/liangruibupt/ai-coding-pipeline) Azure fleet: crews `alpha` and `beta` (label `crew:<name>`), a lead and a reviewer on the control VM. Labels and their meaning: ai-coding-pipeline `docs/protocol.md`. Merged branches are deleted (repo setting and reviewer).

## Change log
| Date | Change |
|---|---|
| 2026-12-23 | Bootstrap: `.pipeline/config.json`, `AGENTS.md`, PR template, Requirement issue form, `server/requirements-dev.txt`, `server/tests/foundry/test_contract.py`, spec `docs/FOUNDRY_MEDIA.md`. |
| 2026-12-23 | G0 (#91): `.pipeline/config.json` verify pytest command also runs `server/tests/film` (product owner approved on 2026-12-23). |
