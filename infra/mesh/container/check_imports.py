"""Import check (build time on CPU with a libcuda stub, and again on the GPU at startup):
tries every import the adapter needs and reports all failures at once, then exits 1.

Besides the packages it covers the hy3dgen modules the shape and Paint paths load (some only
when a model is created, e.g. the Paint multiview pipeline that diffusers loads as custom code)
and resolves that custom pipeline class through diffusers the way Paint does, so a diffusers /
transformers upgrade that breaks either path fails the build, not the first GPU request."""
import importlib, os, sys, traceback

sys.path[:0] = ["/app", "/opt/hunyuan3d"]
MODS = ["torch", "diffusers", "transformers", "accelerate", "huggingface_hub", "tokenizers",
        "safetensors", "trimesh", "pymeshlab", "xatlas", "pygltflib",
        "omegaconf", "rembg", "onnxruntime", "pynvml", "custom_rasterizer", "custom_rasterizer_kernel",
        "hy3dgen.rembg", "hy3dgen.shapegen", "hy3dgen.shapegen.pipelines",
        "hy3dgen.shapegen.models.conditioner", "hy3dgen.shapegen.models.denoisers.moe_layers",
        "hy3dgen.texgen", "hy3dgen.texgen.pipelines", "hy3dgen.texgen.utils.multiview_utils",
        "hy3dgen.texgen.utils.dehighlight_utils", "hy3dgen.texgen.hunyuanpaint.pipeline",
        "hy3dgen.texgen.hunyuanpaint.unet.modules",
        "hy3dgen.texgen.differentiable_renderer.mesh_processor", "serve"]
bad = []


def _check(m):
    if m == "paint custom pipeline":
        # Paint: DiffusionPipeline.from_pretrained(custom_pipeline=<hunyuanpaint dir>); diffusers
        # >= 0.38 needs trust_remote_code=True there (Dockerfile patch).
        from diffusers.utils.dynamic_modules_utils import get_class_from_dynamic_module
        mv = importlib.import_module("hy3dgen.texgen.utils.multiview_utils")
        if "trust_remote_code=True" not in open(mv.__file__).read():
            raise RuntimeError(f"{mv.__file__}: trust_remote_code patch missing")
        d = os.path.join(os.path.dirname(mv.__file__), "..", "hunyuanpaint")
        cls = get_class_from_dynamic_module(d, module_file="pipeline.py", trust_remote_code=True)
        return cls.__name__
    if m == "shape internals":
        from accelerate import cpu_offload_with_hook  # noqa: F401 - shapegen offload path
        from diffusers.utils.import_utils import is_accelerate_available, is_accelerate_version
        from transformers import (CLIPImageProcessor, CLIPTextModel, CLIPTokenizer,  # noqa: F401
                                  CLIPVisionModelWithProjection, Dinov2Model)
        assert is_accelerate_available() and is_accelerate_version(">=", "0.17.0.dev0")
        return ""
    mod = importlib.import_module(m)
    extra = ""
    if m == "hy3dgen.texgen.differentiable_renderer.mesh_processor":
        extra = mod.__file__  # must be the compiled .so, not the pure-python fallback
        if not extra.endswith(".so"):
            raise ImportError(f"mesh_processor is the python fallback: {extra}")
    return f"{getattr(mod, '__version__', '')} {extra}"


for m in MODS + ["shape internals", "paint custom pipeline"]:
    try:
        print("ok  ", m, _check(m), flush=True)
    except Exception as e:  # noqa: BLE001
        if "CUDA driver is a stub" in str(e) or "cudaGetDeviceCount" in str(e):
            print("SKIP", m, "(touches CUDA at import; checked on the GPU)", flush=True)
            continue
        bad.append(m)
        print("FAIL", m, flush=True)
        traceback.print_exc(limit=3)
if bad:
    sys.exit(f"import failures: {bad}")
print("imports ok")
