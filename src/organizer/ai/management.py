"""Application-wide model files. Only paths from bundled manifests are writable."""
import json
import os
import threading
import urllib.request
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from . import download
from .. import scan, storage

SOURCES = {"modelscope": "https://modelscope.cn/models", "mirror": "https://hf-mirror.com", "official": "https://huggingface.co"}
CATALOG = {
    "siglip": ("SigLIP 2", "google", download.ENCODER),
    "qwen": ("Qwen3-VL 2B", "Qwen", download.VLM),
    "qwen4": ("Qwen3-VL 4B", "Qwen4", download.LARGE),
}


def files(key):
    _, folder, _ = CATALOG[key]
    if key == "qwen4":
        return list(download.large_files())
    entries = json.loads(Path(download.__file__).with_name("weights.json").read_text())
    return [(scan.local(download.ROOT / name), size, digest)
            for name, (size, digest) in entries.items()
            if name.startswith(folder+"/") and len(Path(name).parts)==2]


def inventory():
    result = []
    for key, (name, _, _) in CATALOG.items():
        entries = files(key)
        total = sum(size for _, size, _ in entries)
        sizes = []
        for path, _, _ in entries:
            try:
                sizes.append(path.stat().st_size if path.is_file() else None)
            except FileNotFoundError:
                sizes.append(None)
        complete = all(actual == expected for actual, (_, expected, _) in zip(sizes, entries))
        result.append(dict(key=key, name=name, total=total, used=sum(n or 0 for n in sizes),
                           present=any(n is not None for n in sizes), complete=complete))
    return result


class Manager:
    def __init__(self):
        self.lock = threading.Lock()
        self.status = dict(busy=False)
        self.cancel = threading.Event()

    def snapshot(self):
        try:
            quant = version("bitsandbytes") == download.BNB
        except PackageNotFoundError:
            quant = False
        status = self.status
        return dict(task=status, models=None if status["busy"] else inventory(), quant=quant,
                    basic=os.environ.get("SHIGUANG_BASIC")=="1")

    def start(self, data):
        key, action = data.get("key"), data.get("action")
        source = data.get("source","modelscope")
        if key not in CATALOG or action not in ("download","delete") or source not in SOURCES:
            raise ValueError("请选择列表中的模型和下载源")
        if action=="delete" and data.get("confirm") != CATALOG[key][0]:
            raise ValueError("请确认要删除的模型")
        if not self.lock.acquire(blocking=False):
            raise ValueError("已有模型任务正在运行")
        self.cancel.clear()
        self.status = dict(key=key, busy=True, action=action, message="正在准备…", done=0, total=0)
        try:
            threading.Thread(target=self.run,args=(key,action,source),daemon=True).start()
        except Exception:
            self.status = dict(busy=False)
            self.lock.release()
            raise
        return self.status

    def run(self,key,action,source):
        name, folder, spec = CATALOG[key]
        try:
            from ..search.vectors import release_search
            release_search()
            entries = files(key)
            directory = scan.local(download.ROOT / folder)
            if not entries or any(path.parent != directory for path,_,_ in entries):
                raise ValueError("模型清单异常")
            for path,_,_ in entries:
                storage.internal_file(directory,path.name)
            if action=="delete":
                for path,_,_ in entries:
                    storage.internal_file(scan.local(directory),path.name).unlink(missing_ok=True)
                message = name+" 已删除，可重新下载"
            else:
                directory.mkdir(parents=True,exist_ok=True)
                repo, revision = spec.split("@")
                if source=="modelscope":
                    revision="master"
                opener = (urllib.request.build_opener() if source=="official" else
                          urllib.request.build_opener(urllib.request.ProxyHandler({})))
                total = sum(size for _,size,_ in entries)
                done = 0
                for path,size,digest in entries:
                    def progress(amount,stage):
                        if self.cancel.is_set():
                            raise InterruptedError
                        self.status = dict(key=key, busy=True, action=action, total=total,
                                           done=done+amount, message=stage+" · "+path.name)
                    progress(0,"正在检查")
                    url = f"{SOURCES[source]}/{repo}/resolve/{revision}/{path.name}"
                    download.fetch(path,url,size,digest,report=progress,opener=opener)
                    done += size
                message = name+" 下载并校验完成"
            download.checked.cache_clear()
        except InterruptedError:
            message = "下载已停止，重新下载时会复用已校验的文件"
        except ValueError:
            message = "文件或路径校验失败，请核对模型目录。文件损坏时可删除后重新下载"
        except Exception:
            message = "操作未完成，请检查网络、空间和文件占用，或切换下载源后重试"
        finally:
            self.status = dict(busy=False,message=message,key=key)
            self.lock.release()
