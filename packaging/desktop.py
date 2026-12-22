"""Entry point for the private Windows runtime."""
import msvcrt
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request
import webbrowser

HOME = Path(__file__).resolve().parent
VC_URL = "https://aka.ms/vc14/vc_redist.x64.exe"


def prepare_vc():
    """Only needed on machines without the x64 Visual C++ runtime."""
    system = Path(os.environ["SystemRoot"]) / "System32"
    if all((system / name).is_file() for name in (
            "msvcp140.dll", "msvcp140_atomic_wait.dll", "vcruntime140_threads.dll")):
        return
    print("缺少 Visual C++ 运行库。正在从微软下载，请在微软安装窗口确认安装。")
    with tempfile.TemporaryDirectory(dir=HOME) as temp:
        exe = Path(temp) / "vc_redist.x64.exe"
        with urllib.request.urlopen(VC_URL, timeout=90) as response, exe.open("xb") as out:
            if not response.geturl().startswith("https://"):
                raise ValueError("微软运行库下载地址异常")
            while chunk := response.read(1024**2):
                if out.tell() + len(chunk) > 100 * 1024**2:
                    raise ValueError("微软运行库文件过大")
                out.write(chunk)
        verify = """$s = Get-AuthenticodeSignature -LiteralPath '.\\vc_redist.x64.exe'
if ($s.Status -ne 'Valid' -or $s.SignerCertificate.GetNameInfo('SimpleName',$false) -ne 'Microsoft Corporation') {exit 1}
"""
        subprocess.run([system / "WindowsPowerShell/v1.0/powershell.exe", "-NoProfile",
                        "-NonInteractive", "-Command", verify], cwd=temp, check=True)
        result = subprocess.run([exe, "/install", "/norestart"], cwd=temp)
        if result.returncode == 3010:
            raise RuntimeError("运行库安装完成，请重启电脑后再打开LPO")
        result.check_returncode()


def setup(mode):
    return subprocess.run([sys.executable, "-I", "-X", "utf8", "-u", "setup_local.py", mode],
                          cwd=HOME).returncode


def launch(mode):
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      PIP_DISABLE_PIP_VERSION_CHECK="1")
    if mode == "--check":
        return setup("--check")
    if mode == "--menu":
        from organizer.launcher import main
        main()
        return 0
    ready = HOME / ".ai-ready"
    if mode == "--install-only" or (mode != "--basic" and not ready.exists()):
        print("首次准备 AI，建议预留 15 GB，含可选 4B 时建议预留 25 GB。将从 PyPI、PyTorch 和 Hugging Face 下载依赖与模型。")
        print("不上传图片。下载失败后可重新双击 EXE 补齐。")
        prepare_vc()
        result = setup("--install")
        if result == 0:
            ready.write_text("2.1.0", encoding="ascii")
        elif mode != "--install-only":
            print("AI 安装未完成。先打开基础图库，可建索引、浏览和手动标注。")
        if mode == "--install-only":
            return result
    if not ready.is_file():
        os.environ["SHIGUANG_BASIC"] = "1"
    from organizer.web.__main__ import main
    main("" if (HOME / ".local-index/index.sqlite3").exists() else "settings")
    return 0


def main():
    from organizer.web import reopen
    with (HOME / ".running").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            url = reopen.read_link(HOME / reopen.NAME)
            if reopen.active(url) and webbrowser.open(url):
                return 0
            print("LPO正在启动或安装，请查看原窗口。")
            return 1
        return launch(sys.argv[1] if len(sys.argv) > 1 else "")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
