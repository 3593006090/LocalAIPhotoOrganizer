"""Windows installer. Use only the project's private virtual environment."""
import importlib.metadata as packages
from pathlib import Path
import subprocess
import sys

HOME=Path(__file__).resolve().parent
PACKAGED=Path(sys.executable).resolve()==HOME/"runtime"/"python.exe"
ENV=HOME/("runtime" if PACKAGED else ".venv")
PY=ENV/"python.exe" if PACKAGED else ENV/"Scripts"/"python.exe"
GPU=["torch==2.14.1+cu130","torchvision==0.29.1+cu130"]


def missing(requirements):
    result=[]
    for line in requirements:
        name,version=line.split("==")
        try:
            if packages.version(name)==version:
                continue
        except packages.PackageNotFoundError:
            pass
        result.append(line)
    return result


def run(*args):
    subprocess.run([str(PY),"-I","-X","utf8","-u",*args],cwd=HOME,check=True)


def install_packages(source, need):
    flags=[]
    if PACKAGED:
        if not sys.flags.no_site or not sys.flags.isolated or any(
                not Path(p).resolve().is_relative_to(HOME) for p in sys.path):
            raise RuntimeError("运行环境未隔离，停止安装。请在新目录重新解压 EXE。")
        flags=["--ignore-installed","--no-warn-script-location","--no-compile"]
    run("-m","pip","--isolated","--disable-pip-version-check","install","--only-binary=:all:","--no-deps",
        "--index-url",source,*flags,*need)


def install(check):
    if sys.version_info[:2]!=(3,14) or sys.maxsize<=2**32:
        raise RuntimeError("需要 Python 3.14 64 位，请参阅中文使用手册")
    if ENV.is_junction() or ENV.is_symlink() or PY.resolve()!=PY:
        raise ValueError("环境路径异常，停止安装")
    if Path(sys.prefix).resolve()!=ENV:
        if not PY.exists():
            if check:
                raise RuntimeError("尚未安装，请双击 install.bat")
            subprocess.run([sys.executable,"-m","venv",str(ENV)],check=True)
        run("setup_local.py","--check" if check else "--install")
        return
    requirements=(HOME/"requirements.txt").read_text().splitlines()
    for pins,source in [(requirements,"https://pypi.org/simple"),(GPU,"https://download.pytorch.org/whl/cu130")]:
        need=missing(pins)
        if need:
            if check:
                action="请重新运行 EXE --install-only" if PACKAGED else "请运行 install.bat"
                raise RuntimeError("依赖缺失或版本不匹配，"+action+" "+str(need))
            print("正在安装",len(need),"项依赖，来源",source,flush=True)
            install_packages(source,need)
    run("-m","pip","check")
    sys.path.insert(0,str(HOME/"src"))
    from organizer.ai.download import install as weights
    weights(offline=check)
    import torch,torchvision,rawpy,pillow_heif,transformers,tkinter
    print("GPU",torch.cuda.get_device_name(0) if torch.cuda.is_available() else "不可用，将使用 CPU")
    print("检查通过。" if PACKAGED else "检查通过。双击 start.bat 进入中文菜单。")


def install_large():
    if Path(sys.prefix).resolve()!=ENV:
        raise RuntimeError("请先运行 install.bat")
    sys.path.insert(0,str(HOME/"src"))
    from organizer.ai.download import BNB,install_large as weights
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("4B 模型需要可用的 NVIDIA 显卡")
    need=missing(["bitsandbytes=="+BNB])
    if need:
        install_packages("https://pypi.org/simple",need)
    run("-m","pip","check")
    import bitsandbytes
    weights(offline=False)
    print("4B 模型校验通过，请重新打开 AI 打标签。")


if __name__=="__main__":
    try:
        if sys.argv[1:]==["--qwen4"]:
            install_large()
            sys.exit(0)
        if sys.argv[1:] not in (["--check"],["--install"]):
            raise ValueError("请使用 install.bat 或启动菜单")
        install(sys.argv[1]=="--check")
    except Exception as error:
        print("安装或检查中止",error)
        sys.exit(1)

