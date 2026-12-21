import webbrowser
from pathlib import Path
from ..scan import local
from .server import Server
from .reopen import shortcut
from .. import runtime


def main(page=None):
    folder=local(Path(__file__).resolve().parents[3]/".local-index")
    print("本地图片审核 · 仅本机访问")
    print("将初始化或升级索引，升级前自动备份。存储位置",folder)
    print("不会自动扫描、移动或删除图片。保持此窗口开启。")
    if page is None and input("按回车启动，输入其他内容退出：").strip():
        return
    print("本次临时文件和 AI 缓存目录", runtime.configure(folder))
    with Server(folder) as server:
        url=server.origin+"/#"+server.token+(":"+page if page else "")
        print("若浏览器未打开，请使用此本机会话地址",url)
        print("结束前请等待任务完成或暂停，再按 Ctrl+C 退出。")
        with shortcut(url):
            webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                server.jobs.pause.set()
                with server.jobs.gate:
                    pass


if __name__=="__main__":
    main()
