import webbrowser
from pathlib import Path
from ..scan import local
from .server import Server
from .reopen import active, read_link, shortcut, NAME
from .. import runtime


def main(page=None):
    home=local(Path(__file__).resolve().parents[3])
    try:
        existing=read_link(home/NAME)
    except (OSError,ValueError):
        existing=""
    if active(existing):
        webbrowser.open(existing)
        return
    print("本地图片审核 · 仅本机访问")
    print("在网页中新建或打开工程，旧图库经确认后接入。")
    print("不会自动扫描、移动或删除图片。保持此窗口开启。")
    if page is None and input("按回车启动，输入其他内容退出：").strip():
        return
    runtime.configure(home/".lpo-state")
    with Server(home=home) as server:
        url=server.origin+"/#"+server.token+(":"+page if page else "")
        print("若浏览器未打开，请使用此本机会话地址",url)
        print("结束前请等待任务完成或暂停，再按 Ctrl+C 退出。")
        with shortcut(url):
            webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__=="__main__":
    main()
