import argparse
import json
import logging
import sqlite3
from pathlib import Path

from .. import scan, storage, schemes, runtime
from ..web import review
from . import repository as repo
from .engine import execute
from .report import write
from .models import Models


def main():
    parser=argparse.ArgumentParser(description="本地 AI 分析，默认预览")
    parser.add_argument("--task",required=True,type=int)
    parser.add_argument("--batch",type=int,default=4,choices=range(1,17))
    parser.add_argument("--gpu-mib",type=int,default=5300)
    parser.add_argument("--scheme",type=int,help="已保存的方案编号，留空仅列出方案")
    parser.add_argument("--force",action="store_true",help="跳过识别缓存，强制重新打标签")
    parser.add_argument("--confirm",action="store_true")
    args=parser.parse_args()
    if not 0<=args.gpu_mib<=6144:
        parser.error("显存预算必须在 0 至 6144 MiB，0 表示只用 CPU")
    folder=scan.local(Path(__file__).resolve().parents[3]/".local-index")
    path=scan.local(folder/"index.sqlite3")
    if not path.is_file():
        parser.error("请先建立扫描索引")
    preview=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
    preview.execute("PRAGMA temp_store=MEMORY")
    preview.row_factory=sqlite3.Row
    try:
        scope=repo.select_task(preview,args.task)
        count=repo.image_count(preview,args.task)
        print(json.dumps(scope,ensure_ascii=False))
        print(f"任务 {args.task} 可分析 {count} 张。首次升级会在 {folder} 备份数据库，"
              f"写入分类建议、向量及中文 HTML 报告，不改原图。显存预算 {args.gpu_mib} MiB。")
        if preview.execute("PRAGMA user_version").fetchone()[0]!=6:
            parser.error("请先用菜单 14 升级并校验旧库")
        if not args.scheme:
            for item in schemes.all_schemes(preview):
                print(item["id"],item["name"],item["model"])
            return
        wanted=schemes.load(preview,args.scheme)
        print(json.dumps(wanted,ensure_ascii=False))
    finally:
        preview.close()
    if not args.confirm or not count:
        return
    print("本次临时文件和 AI 缓存目录", runtime.configure(folder))
    with storage.database(folder) as db:
        if scope!=repo.select_task(db,args.task) or count!=repo.image_count(db,args.task):
            raise ValueError("扫描范围发生变化，请重新预览")
        review.views(db)
        if schemes.load(db,args.scheme)!=wanted:
            raise ValueError("方案已变化，请重新核对")
        review.backup(db,folder)
        with db:
            scheme=schemes.freeze(db,args.scheme)
        model=Models(args.gpu_mib)
        report=execute(db,args.task,model,args.batch,scheme=scheme,force=args.force)
        print("本地报告",write(db,report["任务"],folder))
        print(json.dumps(report,ensure_ascii=False,indent=2))
        if report["异常"]:
            raise SystemExit(2)


if __name__=="__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已暂停，再次执行相同任务可复用已保存的结果。")
    except Exception as exc:
        logging.error("分析中止 %s",exc)
        raise SystemExit(1) from exc
