"""Explicit installation only. Never contact a model host during inference."""
import hashlib
from functools import lru_cache
import json
import os
from pathlib import Path
import tempfile
import urllib.request

from .models import ENCODER, VLM, ROOT


def verify(path,size,digest):
    with path.open("rb") as source:
        if path.stat().st_size!=size or hashlib.file_digest(source,"sha256").hexdigest()!=digest:
            raise ValueError(f"校验失败，已停止，未覆盖文件 {path}")


def fetch(path,url,size,digest,*,report=None,opener=None):
    if path.exists():
        verify(path,size,digest)
        return
    print("下载",path.name,round(size/2**20,1),"MiB",flush=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        tmp=Path(work)/"partial"
        if opener:
            request=urllib.request.Request(url,headers={"User-Agent":"LPO/2.1"})
            stream=opener.open(request,timeout=45)
        else:
            stream=urllib.request.urlopen(url,timeout=120)
        with stream as source,tmp.open("xb") as dest:
            if not source.geturl().startswith("https://"):
                raise ValueError("下载地址必须使用 HTTPS")
            progress=0
            while block:=source.read(1024*1024):
                if dest.tell()+len(block)>size:
                    raise ValueError("模型大小超出清单")
                dest.write(block)
                if report:
                    report(dest.tell(),"正在下载")
                if size>=64*2**20 and dest.tell()*100//size>=progress+5:
                    progress=dest.tell()*100//size
                    print(f"  {path.name}  {progress}%  {dest.tell()//2**20} MiB",flush=True)
        if report:
            report(size,"正在校验")
        verify(tmp,size,digest)
        # Windows rename refuses to replace an existing destination.
        os.rename(tmp,path)


@lru_cache(maxsize=64)
def checked(path,size,digest,identity,mtime,ctime):
    verify(path,size,digest)


LARGE="Qwen/Qwen3-VL-4B-Instruct@ebb281ec70b05090aa6165b016eac8ec08e71b17"
BNB="0.51.0"


def large_files():
    from ..scan import local
    entries=json.loads(Path(__file__).with_name("qwen4.json").read_text())
    for name,(size,digest) in entries.items():
        if Path(name).name!=name or ":" in name:
            raise ValueError("模型清单路径异常")
        yield local(ROOT/"Qwen4"/name),size,digest


def large_ready():
    from importlib.metadata import version, PackageNotFoundError
    try:
        return version("bitsandbytes")==BNB and all(
            p.is_file() and p.stat().st_size==size for p,size,_ in large_files())
    except (OSError,PackageNotFoundError):
        return False


def install_large(offline=True):
    repo,revision=LARGE.split("@")
    if offline and not large_ready():
        raise ValueError("请先运行 install_qwen4.bat 安装 4B 模型和量化依赖")
    for path,size,digest in large_files():
        if offline:
            stat=path.stat()
            checked(path,size,digest,stat.st_ino,stat.st_mtime_ns,stat.st_ctime_ns)
        else:
            path.parent.mkdir(exist_ok=True,parents=True)
            fetch(path,f"https://huggingface.co/{repo}/resolve/{revision}/{path.name}",size,digest)


def install(offline=False,quiet=False,models=None):
    from ..scan import local
    entries=json.loads(Path(__file__).with_name("weights.json").read_text())
    for model in models or (ENCODER,VLM):
        repo,revision=model.split("@")
        owner=repo.split("/")[0]
        if not quiet:
            print("检查",model,flush=True)
        files={key.split("/",1)[1]:value for key,value in entries.items() if key.startswith(owner+"/")}
        if not {"model.safetensors","config.json","tokenizer.json"}<=files.keys():
            raise ValueError("模型清单不完整")
        for name,(size,digest) in files.items():
            if Path(name).name!=name or ":" in name:
                raise ValueError("模型清单路径异常")
            path=local(ROOT/owner/name)
            if offline:
                if not path.is_file():
                    action="联网后重新双击 EXE" if os.environ.get("SHIGUANG_BASIC")=="1" else "打开模型管理补齐文件"
                    raise ValueError(f"缺少模型文件 {path}，请{action}")
                stat=path.stat()
                if stat.st_size!=size:
                    raise ValueError(f"模型文件大小异常 {path}")
                checked(path,size,digest,stat.st_ino,stat.st_mtime_ns,stat.st_ctime_ns)
            else:
                path.parent.mkdir(exist_ok=True,parents=True)
                fetch(path,f"https://huggingface.co/{repo}/resolve/{revision}/{name}",size,digest)
    if not quiet:
        print("模型文件全部通过校验")

