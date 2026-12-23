# F5 verify

Re-run: `.venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py`

Result: 123 passed (`commands.log`). `grep -rn "gpu:image\|gpu:video" server/app` returns nothing.

Asserted (`server/tests/foundry/test_workflow_nodes.py`):
- `test_image_and_video_nodes_never_touch_gpu`: a workflow with image.qwen and video.h3 (generate functions mocked, `gpu_client` replaced by an object that fails on any use, warming enabled) finishes `done`; no node note contains "GPU"; the per-node video model reaches `video.generate`.
- `test_nodes_name_foundry_models_and_have_no_gpu_runner`: runners are `foundry:*`, labels name gpt-image-2.6-sunburst and the two video models.
- `test_planner_estimates_say_foundry`: planner COST/gpu_cost figures for image and video mention Foundry, not GPU.
- `test_foundry_nodes_run_one_at_a_time_per_module`: serial lock key and "queued" note.
- `test_templates_still_validate`: every template in `server/app/workflows/templates/` validates.
- Also updated: `test_validate.py::test_gpu_module_must_be_configured` (now uses music, the remaining GPU module) and `test_cache.py` warm test (image/video are no longer warmed). test_cache, test_editor_candidates, test_candidates_remember pass.

Output sample: `output_sample.txt` (labels, runners, planner estimates).

Not covered: live Foundry calls; browser screenshot of the editor palette (labels checked through the module, not rendered); video ~2 min estimate is an estimate, not measured here. Music still runs as a GPU node (out of scope).
