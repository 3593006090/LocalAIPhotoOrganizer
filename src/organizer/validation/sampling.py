"""Fixed extension strata with deterministic random selection."""
from collections import defaultdict
from hashlib import file_digest
import os
from pathlib import Path
import random
import shutil
import stat

from ..organize.winfiles import safe

QUOTA={"jpg":120,"png":110,"gif":15,"webp":25,"heic":30}
SEED=81214


def sample(folder,seed,quota=None):
    pools=defaultdict(list)
    quota=quota or {"jpg":90,"png":70,"gif":10,"webp":15,"heic":15}
    for here,dirs,files in os.walk(folder,followlinks=False):
        dirs[:]=[n for n in dirs if not (Path(here)/n).lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT]
        for name in files:
            path=Path(here)/name
            ext=path.suffix.lower().lstrip(".")
            ext={"jpeg":"jpg","heif":"heic"}.get(ext,ext)
            if ext in quota and not path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                pools[ext].append(path)
    rand=random.Random(seed)
    chosen=[]
    for ext,n in quota.items():
        chosen.extend(rand.sample(sorted(pools[ext]),min(n,len(pools[ext]))))
    rand.shuffle(chosen)
    return chosen


def digest(path):
    with path.open("rb") as f:
        return file_digest(f,"sha256").digest()


def copy_samples(root,chosen,src):
    src.mkdir()
    fingerprints={}
    for i,original in enumerate(chosen):
        path=safe(original)
        if not path.is_relative_to(root):
            raise ValueError("样本超出授权目录")
        copy=src/(str(i)+path.suffix.lower())
        with path.open("rb") as source,copy.open("xb") as target:
            shutil.copyfileobj(source,target)
        fingerprints[path]=digest(copy)
    return fingerprints

