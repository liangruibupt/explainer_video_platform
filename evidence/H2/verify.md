# H2 verify
Re-run: `.venv/bin/python -m pytest -q -p no:warnings server/tests/test_media_atomic.py server/tests/foundry/test_studio_wiring.py`

Asserted:
- All `state.json`/`req.json` writes in `server/app/media.py` go through `write_json` (temp file in the same dir + `os.replace`); test checks Store.create uses it.
- A reader polling while 3000 writes (~20 KB each) happen never sees invalid JSON, and no temp files are left.
- `test_studio_wiring.py` passed 20 runs in a row (see commands.log).
- All verify commands pass (161 tests).

Not covered: other modules that write JSON in place (out of scope); no screenshots (no UI change); no Foundry calls.
