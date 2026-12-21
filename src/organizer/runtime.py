"""Keep scratch files on the library volume for this process and its workers."""
import os
import tempfile

from .scan import local


def configure(folder):
    root = local(folder / "runtime-cache")
    locations = {
        "temp": ("TEMP", "TMP", "TMPDIR"),
        "huggingface": ("HF_HOME",),
        "huggingface/hub": ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE"),
        "huggingface/modules": ("HF_MODULES_CACHE",),
        "torch": ("TORCH_HOME",),
        "extensions": ("TORCH_EXTENSIONS_DIR",),
        "inductor": ("TORCHINDUCTOR_CACHE_DIR",),
        "triton": ("TRITON_CACHE_DIR",),
        "cuda": ("CUDA_CACHE_PATH",),
        "kernels": ("PYTORCH_KERNEL_CACHE_PATH",),
        "xdg": ("XDG_CACHE_HOME",),
    }
    paths = {}
    for name, keys in locations.items():
        path = local(root / name)
        path.mkdir(parents=True, exist_ok=True)
        paths.update(dict.fromkeys(keys, str(path)))
    # tempfile caches its choice and normally falls back to the system disk.
    # Check writability explicitly before changing any process settings.
    with tempfile.TemporaryFile(dir=paths["TEMP"]):
        pass
    os.environ.update(paths)
    tempfile.tempdir = paths["TEMP"]
    return root
