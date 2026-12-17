"""Local Windows menu. No scan or file action runs from a shortcut."""
import logging
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
PAGES={"1":"settings","2":"settings","3":"settings","4":"ai","5":"",
       "6":"reports","7":"organize","8":"duplicates","9":"characters",
       "10":"backups","11":"settings"}


def initialize(folder):
    from . import storage
    from .web import review
    from .organize.snapshots import verify
    with storage.database(folder) as db:
        review.upgrade(db,folder)
        verify(db)
    print("数据库已就绪",folder/"index.sqlite3")


def main():
    print("""
    拾光  |  本地图片整理
    ─────────────────────────────────────
     1  图片目录设置       2  建立图片索引
     3  更新或继续索引     4  方案与 AI 识别
     5  确认工作台（回车）   6  分类与任务报告
     7  文件整理与撤销     8  重复图片
     9  OC 角色分组       10  备份与恢复
    11  软件设置（目录）  12  退出
    13  离线环境检查      14  初始化或检查数据库
    15  中文使用手册      16  图片盲评（可选）
    ─────────────────────────────────────
    进入网页会初始化或升级 .local-index，升级前自动备份。
    扫描、分析与文件操作需在网页内确认。""")
    while True:
        choice=input("请选择编号，直接按回车打开确认工作台 ").strip() or "5"
        if choice=="12":
            return
        if choice=="13":
            subprocess.run([sys.executable,str(ROOT/"setup_local.py"),"--check"],check=True)
        elif choice=="14":
            from .scan import local
            folder=local(ROOT/".local-index")
            print("将初始化或升级并校验数据库，升级前备份。路径",folder)
            if input("输入 Y 继续 ").strip().upper()=="Y":
                initialize(folder)
        elif choice=="15":
            print((ROOT/"docs"/"中文使用手册.md").read_text(encoding="utf8"))
        elif choice=="16":
            from .validation.window import run
            run(ROOT)
        elif choice in PAGES:
            from .web.__main__ import main as serve
            serve(PAGES[choice])
            return
        else:
            print("请输入 1 到 16 的编号")


if __name__=="__main__":
    try:
        main()
    except (EOFError,KeyboardInterrupt):
        pass
    except Exception as exc:
        logging.exception("启动失败，请检查环境和目录，必要时运行 install.bat。%s",exc)
        sys.exit(1)

