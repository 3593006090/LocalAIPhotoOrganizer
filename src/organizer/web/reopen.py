"""Reopen the running local gallery without starting a second server."""
import os
import re
import tempfile
import webbrowser
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
NAME = "返回LPO图库.url"
HEADER = "[InternetShortcut]\r\nURL="
ADDRESS = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/#[A-Za-z0-9_-]{43}(?::[a-z]+)?")


def valid(url):
    match = ADDRESS.fullmatch(url)
    return bool(match and int(match[1]) <= 65535)


def read_link(path):
    try:
        raw = path.read_bytes().decode("ascii")
    except FileNotFoundError:
        return ""
    url = raw.removeprefix(HEADER).removesuffix("\r\n")
    if not valid(url) or raw != HEADER + url + "\r\n":
        raise ValueError("快捷方式内容不匹配，请检查同名文件。")
    return url


def save_link(path, url):
    if not valid(url):
        raise ValueError("请复制启动窗口中的完整本机会话地址，包含 # 后的内容。")
    read_link(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        tmp.write_bytes((HEADER + url + "\r\n").encode("ascii"))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def shortcut(url, root=ROOT):
    path = root / NAME
    try:
        save_link(path, url)
    except (OSError, ValueError):
        print("未能更新图库快捷方式，请使用启动窗口中的地址。")
    else:
        print("浏览器关闭后，可双击项目文件夹里的「返回LPO图库.url」。请勿分享此文件。")
    try:
        yield
    finally:
        try:
            if read_link(path) == url:
                path.unlink()
        except (OSError, ValueError):
            pass


def active(url):
    if not valid(url):
        return False
    origin, fragment = url.split("/#", 1)
    conn = HTTPConnection("127.0.0.1", int(origin.rsplit(":", 1)[1]), timeout=3)
    try:
        conn.request("POST", "/health", b"{}", {"Origin": origin, "X-Review": fragment.split(":")[0]})
        with conn.getresponse() as response:
            if response.status == 200:
                return True
            if response.status != 400:
                return False
            response.read()
        conn.request("POST", "/status", b"{}", {"Origin": origin, "X-Review": fragment.split(":")[0]})
        return conn.getresponse().status == 200
    except (OSError, HTTPException):
        return False
    finally:
        conn.close()


def main():
    path = ROOT / NAME
    url = read_link(path)
    if not active(url):
        print("若LPO未运行，请关闭此窗口并双击 start.bat。")
        print("若旧版仍在运行，请从原黑色窗口复制完整本机会话地址。仅在本机粘贴，请勿分享。")
        url = input("粘贴地址并按回车（直接回车退出）：").strip()
        if not url:
            return
        if not active(url):
            raise ValueError("无法连接此会话，请核对完整地址和启动窗口。")
        save_link(path, url)
    if not webbrowser.open(url):
        raise ValueError("浏览器未打开，请双击「返回LPO图库.url」。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, EOFError):
        print("无法重新打开图库。请检查本机地址、快捷方式及启动窗口。")
        raise SystemExit(1)
