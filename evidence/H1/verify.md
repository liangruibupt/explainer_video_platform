# H1 verify

Re-run: `cd web && npm ci && npm run build`, then the pytest command from `.pipeline/config.json`. The smoke test is in `commands.log`: uvicorn on 127.0.0.1 with a free port, run from `server/`.

Asserted (full output in `commands.log`):
- `node -v` is v26.15.1. `npm ci` and `npm run build` exit 0, with no dependency or config change needed. Build output is 1.3 MB, listed per file in the log.
- `GET /` returns 200 `text/html; charset=utf-8`, and its body is byte-identical to `web/dist/index.html`.
- `GET /api/videos` returns 200 `application/json` with body `[]`.
- The server was stopped cleanly.
- Verify pytest: 161 passed, exit 0.
- `studio-home.png` is a headless Chromium render of `/` served from the build. The layout and JS bundle load. CJK glyphs show as boxes because the VM has no CJK font; that is not a build problem.

Not covered:
- No Node versions other than 26 were tried, so the `>=20.19` floor is taken from the Vite 8 requirement and not tested.
- Only the `/` and `/api/videos` routes were checked, with no UI interaction.
- The existing build warning about a chunk over 500 kB (AssetsPage) is untouched.
