# F4 verify

Re-run: `.venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py` (109 passed, see commands.log).

## Deleted files
- infra/image/ (whole directory: container, deploy.py, endpoint.json)
- infra/video/ (whole directory: container, deploy.py, endpoint.json)
- infra/gpu_ec2/modules/image.json
- infra/gpu_ec2/modules/video.json

## `grep -rn "gpu_ec2\|GpuEC2" server/app` (acceptance 1)
Remaining hits are only music, avatar, mesh, the generic settings/validate code and gpu_ec2.py/gpu_client.py themselves; none is image or video (full output in commands.log). `image.py` and `video.py` do not import them.

## Asserted
- Settings page API lists modules `avatar, mesh, music` (test_deploy_cards); regions now only us-east-1 (test_account).
- Settings tests use mesh/avatar/music instead of the retired modules; test_mesh compares mesh.json to music.json instead of image.json.
- Docs (IMAGE, VIDEO, STUDIO, DESIGN, README) name models and `EVP_FOUNDRY_*`/`EVP_IMAGE_MODEL`/`EVP_VIDEO_MODEL`, `az login`; no resource names, endpoints or subscription details; commands.log scanned for account/instance IDs, ARNs, IPs, hostnames, role names: none.

## Not covered
- No browser screenshot: the change deletes files and edits docs/tests, no UI change (web/ is F3). Settings page behaviour is checked through the API with TestClient in test_settings_api.py.
- docs/MESH.md, AVATAR_CONTRACT.md, PREVIS_CONTRACT.md, TEST_REPORT_pillow13.md still mention `image.json`/`infra/image` in passing (outside the issue's doc scope).
- Historical measurement sections (DESIGN section 4 rationale, STUDIO 2026-11-04 example) are kept and marked as history.
