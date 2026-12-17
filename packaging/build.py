"""Build the Windows x64 bootstrapper from a stock python.org 3.14 installation."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
PYTHON = Path(sys.base_prefix)
CSC = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
CORE = {"ExifRead", "numpy", "pillow", "pillow_heif", "psutil", "rawpy"}


def app_icon(path):
    # Match the landscape mark in web/static/index.html.
    icon = Image.new("RGBA", (400, 400))
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle((0, 0, 399, 399), radius=120, fill="#157260")
    draw.ellipse((220, 90, 300, 170), fill="#fad588")
    draw.polygon([(60, 290), (160, 140), (250, 260), (300, 210), (350, 290)], fill="white")
    icon.save(path, sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])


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
        if Path(name).suffix in {".py", ".sql", ".js", ".css", ".html", ".json"}:
            archive.write(ROOT / name, name)
    for name in ("requirements.txt", "setup_local.py", "install_qwen4.bat", "docs/中文使用手册.md",
                 "docs/目录设置示例.png", "docs/索引与打标签.png", "docs/任务日志示例.png",
                 "docs/拾光使用流程.svg", "docs/确认工作台示例.png",
                 "使用说明.md", "第一次使用请看这里.html"):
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
        exe = "拾光-2.0.0-win-x64.exe"
        app_icon(work / "app.ico")
        subprocess.run([str(CSC), "/nologo", "/platform:x64", "/optimize+", "/codepage:65001",
                        "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
                        "/resource:app.zip,app.zip", "/win32icon:app.ico", "/out:" + exe,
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
