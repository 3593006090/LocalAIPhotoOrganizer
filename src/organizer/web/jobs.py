"""Independent indexing and tagging jobs share a single writer."""
import json
import logging
import threading
from .. import scan,storage
from .review import backup
from .activity import Activity
from ..ai import repository,tagging


def tag_settings(db,data):
    saved=json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0] or "{}")
    return data.get("tagModel",saved.get("tagModel","siglip")),data.get("useCustom",saved.get("useCustom",True))


def ai_tasks(db,data):
    model,use_custom=tag_settings(db,data)
    selection=tagging.snapshot(db,model,use_custom)
    custom=selection.custom if use_custom else tagging.snapshot(db,model).custom
    return dict(tasks=repository.indexed_tasks(db,selection),tagModel=model,useCustom=use_custom,
                customCount=len(custom),examples=[name for _,name in custom[:5]])


def preview_ai(db,data):
    model,use_custom=tag_settings(db,data)
    return ai_plan(db,data.get("task"),data.get("retry"),data.get("lowUsage",False),
                   model,use_custom,force=data.get("force",False))


def ai_plan(db,task,retry=None,low_usage=False,tag_model="siglip",use_custom=True,force=False):
    if type(low_usage)!=bool or type(force)!=bool:
        raise ValueError("请选择有效的打标签模式")
    selection=tagging.snapshot(db,tag_model,use_custom)
    if type(task)!=int or (retry is not None and type(retry)!=int):
        raise ValueError("请选择扫描任务")
    scope=repository.select_task(db,task)
    count=repository.image_count(db,task,retry)
    if not count:
        raise ValueError("该任务已无可分析图片，请选择较新的扫描任务")
    revision=db.execute("SELECT revision FROM review_settings").fetchone()[0]
    return dict(task=task,count=count,roots=scope["roots"],revision=revision,retry=retry,lowUsage=low_usage,
                tagModel=tag_model,useCustom=use_custom,customCount=len(selection.custom),force=force)


def plan(folder,data):
    if data.get("analyse"):
        raise ValueError("索引和 AI 打标签已分开，请刷新网页后分别启动。")
    roots=data.get("roots",[])
    if (not isinstance(roots,list) or not roots or any(not isinstance(r,str) or not r.strip() for r in roots)
            or not isinstance(data.get("target"),str) or not data["target"].strip()):
        raise ValueError("请填写图片目录和整理目标目录")
    config=scan.plan(roots,data.get("exclude",[]),data["target"],folder,deep=data.get("deep") is True)
    return scan.validate_directories(config)


class Jobs:
    def __init__(self,folder):
        self.folder=folder
        self.activity=Activity()
        self.pause=threading.Event()
        self.gate=threading.Lock()
        self.duplicate_result=None

    @property
    def status(self):
        return self.activity.status

    def request_pause(self):
        if self.status["busy"]:
            self.pause.set()
            self.activity.note(self.status["kind"],"已收到停止请求，正在等待当前步骤结束")

    def launch(self,kind,message,target,*args):
        from ..search.vectors import release_search
        release_search()
        self.pause.clear()
        self.activity.publish(message,kind=kind)
        try:
            threading.Thread(target=target,args=args,daemon=True).start()
        except Exception:
            self.activity.publish("任务未能启动",False)
            raise
        return self.status

    def check_duplicates(self):
        self.duplicate_result=None
        return self.launch("重复检查","正在准备重复检查",self._duplicates)

    def _duplicates(self):
        from . import review
        from ..search import duplicates
        try:
            with self.gate,storage.database(self.folder) as db:
                review.views(db)
                result=duplicates.detect(db,self.progress)
                self.duplicate_result=result
                self.activity.publish(f"检查了 {result['total']} 张 · 完全重复 {result['exact']} 组 · "
                                      f"视觉近似 {result['near']} 组 · 异常 {len(result['errors'])} 张")
                message=f"重复检查完成 · {len(result['groups'])} 组"
        except KeyboardInterrupt:
            message="重复检查已停止，可重新检查"
        except Exception as exc:
            logging.exception("重复检查失败")
            message=f"检查失败 {exc}"
        self.activity.publish(message,False)

    def progress(self,msg):
        if self.pause.is_set():
            raise KeyboardInterrupt
        self.activity.publish(msg)

    def start(self,db,data):
        config=plan(self.folder,data)
        if config!=data.get("plan"):
            raise ValueError("目录变化，请重新预览")
        active=db.execute("SELECT * FROM tasks WHERE state NOT IN ('cancelled','partial','done')").fetchone()
        # Older releases could leave an empty failed enumeration blocking a corrected path.
        abandoned=active and active["state"]=="enumerating" and db.execute("""
            SELECT 1 FROM errors WHERE task=? AND stage='scope'
            AND NOT EXISTS(SELECT 1 FROM work_items WHERE task=?)""",(active["id"],active["id"])).fetchone()
        if active and not abandoned and json.loads(active["plan"])!=config:
            raise ValueError("请先继续或结束上次未完成的扫描")
        self.activity.note("索引","正在备份当前索引和审核记录")
        backup(db,self.folder)
        with db:
            if abandoned:
                db.execute("UPDATE tasks SET state='cancelled',updated=CURRENT_TIMESTAMP WHERE id=?",(active["id"],))
                active=None
            # Keep the review preference separate from the resumable scan plan.
            saved=json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0] or "{}")
            settings=dict(config)
            for key in ("reviewAutoNext","reviewBatchSize","tagModel","useCustom"):
                if key in saved:
                    settings[key]=saved[key]
            db.execute("UPDATE review_settings SET revision=revision+1,config=?",(json.dumps(settings),))
        return self.launch("索引","正在建立索引",self.run_index,config,active["id"] if active else None)

    def start_ai(self,db,data):
        preview=preview_ai(db,data)
        if data.get("plan")!=preview:
            raise ValueError("分析范围变化，请重新预览")
        self.activity.note("AI 打标签","正在备份当前索引和审核记录")
        backup(db,self.folder)
        with db:
            db.execute("""UPDATE review_settings SET revision=revision+1,
                config=json_set(coalesce(config,'{}'),'$.tagModel',?,'$.useCustom',json(?))""",
                (preview["tagModel"],json.dumps(preview["useCustom"])))
        self.duplicate_result=None
        return self.launch("AI 打标签",f"正在准备索引 #{preview['task']} · 共 {preview['count']} 张",
                           self.run_ai,preview["task"],preview["retry"],preview["count"],preview["lowUsage"],
                           preview["tagModel"],preview["useCustom"],preview["force"])

    def run_index(self,config,resume):
        try:
            with self.gate, storage.database(self.folder) as db:
                outcome=scan.run(db,config,resume=resume,progress=self.progress)
                if outcome["state"]=="paused":
                    message="索引已暂停，按原目录设置继续"
                elif outcome["errors"]:
                    message="索引有异常，请查看任务报告。未运行 AI"
                else:
                    message=f"索引 #{outcome['task']} 已完成，可按需选择 AI 打标签"
        except KeyboardInterrupt:
            message="索引已暂停，按原目录设置继续"
        except Exception as exc:
            logging.exception("索引中止")
            message=f"索引中止 {exc}"
        self.activity.publish(message,False)

    def run_ai(self,task,retry,total,low_usage=False,tag_model="siglip",use_custom=True,force=False):
        try:
            from ..ai import engine,models
            from ..ai.report import write
            with self.gate, storage.database(self.folder) as db:
                mode="低占用" if low_usage else "标准"
                name="Qwen3-VL" if tag_model=="qwen" else "SigLIP 2"
                self.progress(f"正在校验本地模型并准备推理设备 · {name} · {mode}模式 · 共 {total} 张")
                model=models.Models(4608,cpu_threads=2) if low_usage else models.Models(5300)
                report=engine.execute(db,task,model,batch_size=2 if low_usage else 8,
                                      progress=self.progress,retry=retry,total=total,low_usage=low_usage,
                                      tag_model=tag_model,use_custom=use_custom,force=force)
                counts=report["处理情况"]
                self.activity.publish(f"已处理 {sum(counts.values())} 张 · 复用 {counts.get('cached',0)} 张 · "
                                      f"异常 {len(report['异常'])} 张 · 正在生成本地审核报告")
                write(db,report["任务"],self.folder)
                message="AI 打标签完成"
                if report["异常"]:
                    failed=counts.get("failed",0)
                    review_count=counts.get("review",0)
                    other=len(report["异常"])-failed-review_count
                    message+=f" · 失败 {failed} 张 · 需复核 {review_count} 张"
                    if other:
                        message+=f" · 其他异常 {other} 张"
                    message+=" · 请查看任务报告"
        except KeyboardInterrupt:
            message="AI 已暂停，重新选择该索引即可继续"
        except Exception as exc:
            logging.exception("AI 打标签中止")
            message=f"AI 打标签中止 {exc}"
        self.activity.publish(message,False)
