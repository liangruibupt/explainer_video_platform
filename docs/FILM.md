# Film working directory

Film tooling (`python -m app.film ...`) keeps its files under `$EVP_FILM_HOME`
(default `~/.cache/evp-film`): `renders/`, `audio/`, `ai/` (keyframes, clips, `ledger.json`).

**The film home must persist across turns.** `ai/ledger.json` is the only thing enforcing the
90 s AI-video cap. If it is lost (for example a `PrivateTmp=true` service wiping `/tmp`), clips are
regenerated and the cap is silently exceeded (seen in the first film run: 98 s generated).

- `film_home()` refuses an `EVP_FILM_HOME` under `/tmp`, `/var/tmp` or `$TMPDIR` with an error naming the variable.
- `python -m app.film ai --dry-run` prints `ledger file: <path>` so a reviewer can see where the cap is tracked.
