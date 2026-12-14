import hashlib
import json
import urllib.request as http
from pathlib import Path
import shutil
import time

for repo, rev in [
    ("google/siglip2-base-patch16-224","75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2"),
    ("Qwen/Qwen3-VL-2B-Instruct","89644892e4d85e24eaac8bacfd4f463576704203"),
]:
    root = Path("weights",repo.split("/")[0])
    root.mkdir(parents=True,exist_ok=True)
    meta = json.load(http.urlopen(f"https://huggingface.co/api/models/{repo}/revision/{rev}?blobs=true"))
    assert meta["sha"] == rev
    for f in sorted(meta["siblings"],key=lambda f:f["size"]):
        name=f["rfilename"]
        if not name.endswith((".json",".model",".txt",".safetensors")) or Path(name).name != name:
            continue
        path=root/name
        if path.exists() and path.stat().st_size==f["size"]:
            if "lfs" in f:
                with path.open("rb") as stream:
                    assert hashlib.file_digest(stream,"sha256").hexdigest()==f["lfs"]["sha256"]
            continue
        print(path,f["size"])
        for attempt in range(3):
            try:
                with http.urlopen(f"https://huggingface.co/{repo}/resolve/{rev}/{name}?download=true&try={attempt}",timeout=90) as r, path.open("wb") as out:
                    shutil.copyfileobj(r,out,1024**2)
                assert path.stat().st_size==f["size"]
                if "lfs" in f:
                    with path.open("rb") as stream:
                        assert hashlib.file_digest(stream,"sha256").hexdigest()==f["lfs"]["sha256"]
                break
            except Exception as e:
                print(type(e),str(e)[:100])
                if attempt==2:
                    raise
                time.sleep(1)
