"""Local Windows menu. No scan or file action runs from a shortcut."""
import logging
from pathlib import Path
import subprocess
import sys
import threading
import webbrowser

ROOT=Path(__file__).resolve().parents[2]
PAGES={"1":"settings","2":"settings","3":"plans","4":"ai","5":"",
       "6":"reports","7":"organize","8":"duplicates","9":"characters",
       "10":"backups","11":"tasks","17":"manage"}


def initialize(folder):
    from . import storage
    from .web import review
    from .organize.snapshots import verify
    with storage.database(folder) as db:
        review.upgrade(db,folder)
        verify(db)
    print("数据库已就绪",folder/"index.sqlite3")


def menu(url, server):
    line = "─" * 72
    while True:
        print(f"""
  LPO  |  本地图片整理
  {line}
  本机网页  {url}
  {line}
  整理流程
    1  图片目录设置          2  建立 / 更新索引   3  分类方案
    4  AI 识别               5  确认工作台        6  任务报告

  图库工具
    7  文件整理与撤销        8  重复图片          9  OC 角色分组
   10  备份与恢复           11  任务中心         17  自定义标签

  设置与帮助
   13  离线环境检查         14  校验数据库       15  中文使用手册
   16  图片盲评（可选）     12  退出
  {line}
  请勿分享本机地址。使用网页时请保持窗口开启。""")
        choice=input("  输入编号，或按回车打开工作台 > ").strip() or "5"
        if choice=="12":
            return
        if choice in PAGES:
            page=PAGES[choice]
            if not webbrowser.open(url+(":"+page if page else "")):
                print("浏览器未打开，请复制上方完整地址。")
        elif choice=="13":
            subprocess.run([sys.executable,str(ROOT/"setup_local.py"),"--check"])
        elif choice=="14":
            if input("校验本地索引，输入 Y 继续 ").strip().upper()=="Y":
                with server.jobs.gate:
                    if server.jobs.status["busy"]:
                        print("请等待任务完成后再校验。")
                    else:
                        initialize(server.jobs.folder)
        elif choice=="15":
            print((ROOT/"docs"/"中文使用手册.md").read_text(encoding="utf8"))
        elif choice=="16":
            from .validation.window import run
            run(ROOT)
        else:
            print("请输入 1 到 17 的编号")


def main():
    from . import runtime
    from .scan import local
    from .web import reopen
    from .web.server import Server

    try:
        existing=reopen.read_link(ROOT/reopen.NAME)
    except (ValueError,OSError):
        existing=""
    if reopen.active(existing):
        print("LPO 已经运行，正在返回图库。")
        webbrowser.open(existing)
        return
    print("正在启动本机服务，必要时初始化或升级索引，升级前自动备份。")
    folder=local(ROOT/".local-index")
    runtime.configure(folder)
    with Server(folder) as server:
        url=server.origin+"/#"+server.token
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            with reopen.shortcut(url,ROOT):
                menu(url,server)
        finally:
            server.shutdown()
            worker.join()
            server.jobs.pause.set()
            with server.jobs.gate:
                pass


if __name__=="__main__":
    try:
        main()
    except (EOFError,KeyboardInterrupt):
        pass
    except Exception as exc:
        logging.exception("启动失败，请检查环境和目录，必要时运行 install.bat。%s",exc)
        sys.exit(1)

