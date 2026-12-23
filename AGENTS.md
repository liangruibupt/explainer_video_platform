# AGENTS.md: rules for every coding agent (read before starting work)


This repo is built by an AI coding pipeline ([ai-coding-pipeline](https://github.com/liangruibupt/ai-coding-pipeline)):

- **Lead**: understands the requirements, breaks them into issues, dispatches them by label, reviews evidence, asks for fixes, merges PRs.
- **Workers** (each picks up only issues labelled `crew:<its name>`): write code, run the checks, **actually run the program**, keep evidence, open PRs.

## Required reading
1. `docs/FOUNDRY_MEDIA.md`: the requirements (source of truth). Only the lead changes it.
2. `docs/PRINCIPLES.md`: coding principles.
3. `.pipeline/config.json`: the verify commands, evidence folder and merge limit.
4. This file.

## Workflow (one issue = one branch = one PR)
1. Branch from the latest `master`: `feat/<task-id>-<short-name>`. Never push to `master`.
2. Change only what the issue's scope names. Unrelated refactors go in a separate issue.
3. Run every command in `.pipeline/config.json` → `verify` and get them passing.
4. Keep evidence in `evidence/<task-id>/` (`<task-id>` replaced):
   - `commands.log`: the full output of the verify commands, with exit codes
   - screenshots (or other artefacts) showing what the issue adds
   - `verify.md`: one command to re-run the checks, what was asserted, what was not covered
5. Fill in every section of `.github/pull_request_template.md`; the body says `Closes #<issue>`.
6. Change labels with the REST API (`gh api -X POST repos/<repo>/issues/<N>/labels -f 'labels[]=<label>'`, `gh api -X DELETE .../labels/<label>`), never `gh pr edit`.
7. The issue is sized for about 15 minutes. If it runs past that, stop, open the PR with what works, and list the rest under "Not covered".
8. Do not claim "done": the evidence speaks. Report a missing item as missing.

## Verification (do not just run tests)
- Run the program the way a user would (a browser check, a CLI run) and **assert behaviour** through a debug handle (the HTTP API (`/api/...` through FastAPI `TestClient` or a running server) and the module functions), not by eyeballing screenshots.
- Still keep at least one screenshot (or output sample) to catch layout and rendering problems.

## Prohibited
- Committing secrets, tokens or `.env`.
- Writing infrastructure identifiers anywhere (code, docs, issues, PRs, comments, evidence): account IDs, instance IDs, role or profile names, ARNs, private IPs or hostnames, network resource IDs. Refer to hosts by crew name. Scan `commands.log` before committing it.
- Disabling or skipping tests to make checks pass.
- Editing `docs/FOUNDRY_MEDIA.md`, or merging your own PR.
- Brand names, logos or copyrighted assets: generate them with code or use CC0 assets and record the source.

## Pipeline changes
Any change to the pipeline itself in this repo (labels, workflow, evidence rules, merge rule, CI gates, `.pipeline/config.json`) is recorded in `docs/PIPELINE.md` in the same PR, and needs the product owner's approval.

## This repo
- Studio server: Python 3.12, FastAPI, under `server/`. Tests: `server/tests/`. The verify commands run a fixed, environment-independent subset plus `server/tests/foundry/`; the rest of the suite needs ffmpeg, Node and the previs build (docs/STUDIO.md).
- Azure: keyless only (`DefaultAzureCredential`). Model names may appear in the repo; Foundry resource names, endpoints, subscription or tenant IDs may not. They come from `EVP_FOUNDRY_*` environment variables.
- Live model calls cost money and the image model allows 1 request per minute: run live tests once per issue, not in loops.
