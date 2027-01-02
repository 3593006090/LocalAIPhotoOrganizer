"""Build the Windows x64 bootstrapper from a stock python.org 3.14 installation."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PYTHON = Path(sys.base_prefix)
CSC = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
CORE = {"ExifRead", "numpy", "pillow", "pillow_heif", "psutil", "rawpy"}


def add_tree(archive, folder, prefix, ignore=()):
    for root, dirs, files in folder.walk():
        dirs[:] = sorted(d for d in dirs if d != "__pycache__" and d not in ignore)
        for name in sorted(files):
            path = root / name
            if path.suffix not in {".pyc", ".pyo"} and name != "direct_url.json":
                archive.write(path, prefix / path.relative_to(folder))


def payload(archive, work, wheels):
    runtime = Path("runtime")
    for name in ("python.exe", "pythonw.exe", "python314.dll", "python3.dll",
                 "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
        archive.write(PYTHON / name, runtime / name)
    for name in ("DLLs", "Lib", "tcl"):
        add_tree(archive, PYTHON / name, runtime / name, {"site-packages", "test", "idlelib", "demos"})
    # Explicit paths only. Importing site here would also load per-user packages.
    archive.writestr("runtime/python314._pth", ".\nDLLs\nLib\nLib/site-packages\n../src\n")
    pins = [s for s in (ROOT / "requirements.txt").read_text().splitlines() if s.split("==")[0] in CORE]
    if len(pins) != len(CORE):
        raise ValueError("缺少基础依赖版本")
    pip = next((PYTHON / "Lib/ensurepip/_bundled").glob("pip-*.whl"))
    site = work / "site"
    source = ["--no-index", "--find-links", str(wheels)] if wheels else []
    subprocess.run([sys.executable, "-I", "-m", "pip", "--isolated", "install", "--no-compile",
                    "--only-binary=:all:", "--no-deps", "--target", str(site),
                    *source, str(pip), *pins], check=True)
    add_tree(archive, site, runtime / "Lib/site-packages", {"Scripts", "bin"})
    # Only tracked application files. Never recurse through the working directory.
    files = subprocess.check_output(["git", "ls-files", "-z", "--", "src/organizer"], cwd=ROOT)
    for name in files.decode("utf8").split("\0"):
        if Path(name).suffix in {".py", ".sql", ".js", ".css", ".html", ".json", ".svg"}:
            archive.write(ROOT / name, name)
    for name in ("requirements.txt", "setup_local.py", "install_qwen4.bat", "docs/中文使用手册.md",
                 "docs/目录设置示例.png", "docs/索引与打标签.png", "docs/任务日志示例.png",
                 "docs/LPO使用流程.svg", "docs/确认工作台示例.png",
                 "使用说明.md", "第一次使用请看这里.html"):
        archive.write(ROOT / name, name)
    archive.write(ROOT / "docs/图文教程.md", "docs/图文教程.md")
    for name in ("batch-pair.png", "docs/角色检索实测.md"):
        archive.write(ROOT / name, name)
    for figure in ("01-index", "02-plan", "03-ai", "04-board", "05-copy", "06-oc"):
        name = f"docs/tutorial/{figure}.png"
        archive.write(ROOT / name, name)
    archive.write(ROOT / "packaging/desktop.py", "desktop.py")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheels", type=Path, help="offline directory of pinned core wheels")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 14) or sys.maxsize <= 2**32:
        raise SystemExit("请用 Python 3.14 x64 构建")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dist) as tmp:
        work = Path(tmp)
        with zipfile.ZipFile(work / "app.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            payload(archive, work, args.wheels)
        exe = "LPO-2.6.0-win-x64.exe"
        icon = ROOT / "packaging/lpo.ico"
        subprocess.run([str(CSC), "/nologo", "/platform:x64", "/optimize+", "/codepage:65001",
                        "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
                        "/resource:app.zip,app.zip", "/win32icon:" + str(icon), "/out:" + exe,
                        str(ROOT / "packaging/Launcher.cs")],
                       cwd=work, check=True)
        (work / exe).replace(dist / exe)
        with (dist/exe).open("rb") as stream:
            digest=hashlib.file_digest(stream,"sha256").hexdigest()
        (dist/(exe+".sha256")).write_text(f"{digest}  {exe}\n",encoding="utf8")
        summary=dist/"SHA256SUMS.txt"
        old=summary.read_text(encoding="utf8").splitlines() if summary.exists() else []
        lines=[line for line in old if not line.endswith("  "+exe)]
        (work/"SHA256SUMS.txt").write_text("\n".join(lines+[f"{digest}  {exe}"])+"\n",encoding="utf8")
        (work/"SHA256SUMS.txt").replace(summary)
        print(dist / exe,digest)


if __name__ == "__main__":
    main()
