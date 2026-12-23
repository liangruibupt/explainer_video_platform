# Image and video on Microsoft Foundry (spec)

Source of truth for moving the image and video modules off the self-managed AWS GPU EC2 backend
(open-source models) onto models hosted on Microsoft Foundry. Only the lead changes this file.

## 1. Goal

| Module | Before | After |
|---|---|---|
| Image (`server/app/image.py`) | Qwen-Image 2.1 on GPU EC2 (`infra/gpu_ec2/modules/image.json`) | `gpt-image-2.6-sunburst` |
| Video (`server/app/video.py`) | MiniMax H3 open weights on GPU EC2 (`infra/gpu_ec2/modules/video.json`) | `Fal-Kling-V3-Pro` and `Fal-MiniMax-H3-Max`, chosen per request |

Music, avatar and mesh stay on their current backends. No GPU instance is started for image or
video after this change.

## 2. Rules

- **Model names are the only infrastructure detail in the repo.** Subscription, tenant, resource
  group, Foundry resource names, endpoints and principal IDs come from the environment and never
  appear in code, docs, tests, evidence, issues or PRs. Scan `commands.log` before committing it.
- **Keyless only.** Authenticate with `azure.identity.DefaultAzureCredential` and the scope
  `https://cognitiveservices.azure.com/.default`. No API keys, no key fallback. On the crew VMs the
  credential is the VM's managed identity; on a laptop it is `az login`.
- Configuration (environment variables; the deployment names default to the model names):

  | Variable | Meaning |
  |---|---|
  | `EVP_FOUNDRY_IMAGE_RESOURCE` | Foundry resource name that hosts the image deployment |
  | `EVP_FOUNDRY_VIDEO_RESOURCE` | Foundry resource name that hosts the video deployments |
  | `EVP_IMAGE_MODEL` | image deployment, default `gpt-image-2.6-sunburst` |
  | `EVP_VIDEO_MODEL` | default video deployment, `Fal-MiniMax-H3-Max` or `Fal-Kling-V3-Pro` |

## 3. Interface (must not change for callers)

Callers: `images.py`, `media.py`, `pipeline.py`, `mesh_api.py`, `workflows/nodes.py`, `main.py`.
`server/tests/foundry/test_contract.py` guards the call shapes.

- `image.generate(prompt, ratio="16:9", mode="t2i", seed=42, steps=40, n=1, timeout=2400, on_wait=None) -> list[bytes]`
  returns PNG bytes. `mode`: `t2i`, `rgba` (transparent background), `edit` (with reference images).
  `steps` is accepted and ignored. `seed` is passed through only if the API supports it.
- `video.generate(prompt, aspect="16:9", short_edge=768, duration=5.0, seed=7, first_frame=None, timeout=3600, on_wait=None, model=None) -> bytes`
  returns MP4 bytes. `first_frame` (PNG bytes) switches to image-to-video. `model=None` uses
  `EVP_VIDEO_MODEL`. New keyword arguments are allowed; removing or renaming one is not.
- `status()` keeps the dict shape the UI reads (`deployed`, `state`, `instances`, `desired`,
  `instance_type`), with `backend: "foundry"`, `state: "ready"` when configured and
  `"unavailable"` (with `error`) when the environment variables are missing. There is no
  `starting`/`idle` phase any more.
- `on_wait(seconds)` is still called while waiting.

## 4. APIs (checked live on 2026-12-23)

### Image: `gpt-image-2.6-sunburst`
- `POST https://<image resource>.openai.azure.com/openai/v1/images/generations`, JSON body with
  `model` (deployment name), `prompt`, `size`, `n`, optional `quality`, `background`. The response
  has `data[i].b64_json` (PNG).
- `size`: width and height must both be divisible by 16. Use the repo's 1080p plan
  (docs/IMAGE.md section 2): 16:9 → 1920x1088 cropped to 1920x1080, 9:16 → 1088x1920 cropped to
  1080x1920, 1:1 → 1440x1440. If the API rejects a size, record the error and use the nearest
  accepted size, cropped or resized to the same output.
- `rgba`: `background: "transparent"` (verify the PNG really has an alpha channel).
- `edit`: `POST .../openai/v1/images/edits` (multipart, `image[]` files). Not yet checked live.
- **Rate limit: 1 request per minute.** HTTP 429 must be retried after `Retry-After` (or 60 s),
  within `timeout`. Live tests make at most one image call each.

### Video: fal on Foundry
- Base: `https://<video resource>.services.ai.azure.com/providers/falai/v1/<route>`. Microsoft's
  docs show the path both with and without `/v1`; the first live call settles it, and the client
  keeps the working form.
- Routes: Kling `kling/v3/pro/text-to-video`, `kling/v3/pro/image-to-video`; MiniMax
  `minimax/h3-max/text-to-video`, `minimax/h3-max/image-to-video`.
- Flow: `POST <route>` with `model` (deployment name) and the model's fields → `request_id`;
  poll `GET <base for the model>/requests/<id>/status` until `COMPLETED`; `GET .../requests/<id>`
  → `video.url`; download it (send the bearer token too).
- Field mapping:
  | Ours | Kling V3 Pro | MiniMax H3 Max |
  |---|---|---|
  | `duration` | integer seconds 3 to 15 | seconds 0.92 to 15 |
  | `aspect` | `aspect_ratio` `16:9`/`9:16`/`1:1` | from the start image or the default |
  | `short_edge` | not in the schema | `resolution`: ≤480 → `480P`, ≤768 → `768P`, else `1080P` |
  | `first_frame` | `start_image_url` (or `image_url`; check) | `image_url` |
  The start image is sent as a `data:image/png;base64,...` URL; if the API refuses data URLs,
  stop and report it on the issue (do not upload images anywhere public).
- MiniMax: send `prompt_expansion_mode: "disabled"`. Kling generates audio natively.
- Field names above follow Microsoft's examples and fal's public schemas
  (https://fal.ai/docs/documentation/model-apis/models). Where the live API disagrees, the live
  API wins and the client documents what it sends.

## 5. Tests and evidence

- Unit tests (`server/tests/foundry/`) mock HTTP and the credential: request bodies, size and
  resolution mapping, 429 retry, polling, failure and timeout paths. They run in the verify
  commands with no network.
- Live smoke tests are marked and skipped unless `EVP_FOUNDRY_*` is set. Run them once per issue
  and keep the output in evidence: one image per mode touched; one video per model, text-to-video,
  shortest cheap setting (MiniMax `480P` 5 s, Kling 5 s). Check the MP4 with `ffprobe`
  (duration, has video stream) and keep a frame grab as a JPEG.

## 6. Out of scope

Music, avatar and mesh GPU backends; the AWS settings page beyond hiding the two retired
modules; any change to prompts or storyboards.
