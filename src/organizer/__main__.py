"""Chinese CLI. Preview by default, no startup writes."""
import argparse
import json
import logging
from pathlib import Path

from . import projects, scan, storage, runtime


def summary(report):
    states = {"done":"扫描结束", "paused":"已暂停", "cancelled":"已取消",
              "running":"尚未完成", "enumerating":"正在列出文件", "partial":"部分目录或文件未能检查"}
    labels = {"new":"新增", "updated":"更新", "unchanged":"无变化", "verified":"已校验",
              "restored":"重新找到", "moved":"位置变化", "failed":"读取失败",
              "pending":"待处理", "cancelled":"已取消"}
    print(f"任务 {report['task']} · {states.get(report['state'], report['state'])}")
    print("，".join(f"{name} {report['counts'][code]} 项" for code,name in labels.items()
                   if code in report["counts"]) or "没有可统计的文件")
    if report["missing"]:
        print(f"有 {report['missing']} 项在原位置找不到，已保留历史记录。")
    if report["state"] == "partial":
        print("请检查以下位置的访问权限，恢复后重新扫描。")
        for error in report["errors"]:
            if error["stage"] == "enumeration":
                print(error["path"])
    if report["errors"]:
        print(f"本次任务记录了 {len(report['errors'])} 条异常，详情见下方报告。")


def main():
    parser = argparse.ArgumentParser(description="阶段 1 只读索引，默认仅预览")
    parser.add_argument("--project", help="已建立的 LPO 工程目录")
    parser.add_argument("--root", action="append", default=[])
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--target")
    parser.add_argument("--deep",action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--resume",type=int)
    modes.add_argument("--report",type=int)
    modes.add_argument("--cancel",type=int)
    parser.add_argument("--limit",type=int)
    parser.add_argument("--confirm",action="store_true")
    args = parser.parse_args()
    home = Path(__file__).resolve().parents[2]
    folder = scan.local(args.project or home/".local-index")
    expected = projects.inspect(folder) if args.project else None
    if expected and expected["version"] != projects.VERSION:
        parser.error("请先在图库中接入或创建工程")
    if args.limit is not None and args.limit<1:
        parser.error("批次数量必须为正数")
    if args.report is not None or args.cancel is not None:
        if not (folder/"index.sqlite3").is_file():
            raise ValueError("索引尚未建立")
        print(f"内部目录 {folder}")
        if args.cancel is not None:
            print(f"停止任务 {args.cancel}，保留已提交的索引，不更改图片")
        else:
            print(f"查询任务 {args.report} 报告")
    else:
        if not args.target or not args.root:
            parser.error("请指定 --root 和 --target，继续时也请提供原范围")
        config = scan.plan(args.root,args.exclude,args.target,folder,args.deep)
        # CLI paths are explicit and must stay separate from managed state.
        recent = projects.Recent(home)
        protected = [home/".local-index", recent.folder, home/"weights", home/"src",
                     *[Path(row["path"]) for row in recent.rows]]
        projects.validate_scope(folder, config, [p for p in protected if p != folder])
        scan.validate_directories(config)
        print("只读扫描范围及排除配置，folder 为唯一内部写入目录")
        print(json.dumps(config,ensure_ascii=False,indent=2))
        print("继续任务" if args.resume is not None else "新建任务",args.resume or "")
    if not args.confirm:
        print("未执行。核对后增加 --confirm，扫描时 Ctrl+C 暂停。")
        return
    runtime.configure(home/".lpo-state")
    # A legacy invocation may still create only the default index.
    if not args.project:
        folder.mkdir(exist_ok=True)
    with projects.session_lock(folder), storage.database(folder, existing=args.project is not None) as db:
        if expected and projects.project_info(db)["id"] != expected["id"]:
            raise ValueError("工程身份变化，请重新预览")
        if args.cancel is not None:
            value = storage.cancel(db,args.cancel)
        elif args.report is not None:
            if not db.execute("SELECT 1 FROM tasks WHERE id=?", (args.report,)).fetchone():
                raise ValueError("任务不存在")
            value = storage.report(db,args.report)
        else:
            value = scan.run(db,config,args.resume,args.limit)
        summary(value)
        print(json.dumps(value,ensure_ascii=False,indent=2))


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        logging.error("任务中止 %s",exc)
        raise SystemExit(1) from exc
