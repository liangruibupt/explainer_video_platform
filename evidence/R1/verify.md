# R1 verify
Re-run: `python3 -m venv .venv && .venv/bin/pip install -q -r server/requirements-dev.txt && .venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py server/tests/film`

Result: 166 passed, exit 0 (`commands.log`).

Asserted (by reading the cited files): the new `## Runtime` section in `docs/PIPELINE.md` is 10 lines; Node `>=20.19` matches `web/package.json` engines; requirements file and verify command match `.pipeline/config.json`; `ffprobe` use matches `server/app/film/audio.py` and `ai_shots.py`; the `EVP_FILM_HOME` default and refusal of tmp paths match `docs/FILM.md`.

Not covered: docs only, no screenshot (output sample is `commands.log`). `docs/STUDIO.md` says Node 22, which differs from `engines`; noted in the section, not edited. The "fleet runs v26" claim comes from the issue text (also H1 commit message), not a file.
