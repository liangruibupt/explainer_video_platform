# H3 verify
Re-run: `.venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py server/tests/film` (166 passed, see commands.log).

Asserted: `film_home()` raises `TimelineError` naming `EVP_FILM_HOME` for `/tmp`, `/tmp/x`, `/var/tmp/...` and `$TMPDIR` paths; a persistent path and the default (`~/.cache/evp-film`) are unchanged; the `ai` dry run prints `ledger file: <path>`. `dryrun_sample.txt` is a real CLI run of both cases (no screenshot: CLI-only change).

Not covered: no Foundry or AI generation calls; the refusal applies only to the env var (the default is never under a temp dir); the CLI prefixes the error with "invalid timeline:", existing behaviour.
