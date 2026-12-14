"""Review service owns a single writer. A scan and inference run sequentially."""
import json
import logging
import threading
from .. import scan,storage
from .review import backup
from ..ai import repository


def ai_plan(db,task,retry=None):
    if type(task)!=int or (retry is not None and type(retry)!=int):
        raise ValueError("请选择扫描任务")
    scope=repository.select_task(db,task)
    count=sum(1 for _ in repository.images(db,task,retry))
    if not count:
        raise ValueError("该任务已无可分析图片，请选择较新的扫描任务")
    revision=db.execute("SELECT revision FROM review_settings").fetchone()[0]
    return dict(task=task,count=count,roots=scope["roots"],revision=revision,retry=retry)


def plan(folder,data):
    roots=data.get("roots",[])
    if not roots or not data.get("target"):
        raise ValueError("请填写图片目录和整理目标目录")
    return scan.plan(roots,data.get("exclude",[]),data["target"],folder)


class Jobs:
    def __init__(self,folder):
        self.folder=folder
        self.status={"busy":False,"message":"本地运行"}
        self.pause=threading.Event()
        self.gate=threading.Lock()
        self.duplicate_result=None

    def check_duplicates(self):
        self.pause.clear()
        self.duplicate_result=None
        self.status={"busy":True,"message":"正在准备重复检查"}
        threading.Thread(target=self._duplicates,daemon=True).start()
        return self.status

    def _duplicates(self):
        from . import review
        from ..search import duplicates
        try:
            with self.gate,storage.database(self.folder) as db:
                review.views(db)
                result=duplicates.detect(db,self.progress)
                self.duplicate_result=result
                message=f"重复检查完成 · {len(result['groups'])} 组"
        except KeyboardInterrupt:
            message="重复检查已停止，可重新检查"
        except Exception as exc:
            logging.exception("重复检查失败")
            message=f"检查失败 {exc}"
        self.status={"busy":False,"message":message}

    def progress(self,msg):
        self.status={"busy":True,"message":msg}
        if self.pause.is_set():
            raise KeyboardInterrupt

    def start(self,db,data):
        config=plan(self.folder,data)
        if config!=data.get("plan"):
            raise ValueError("目录变化，请重新预览")
        active=db.execute("SELECT * FROM tasks WHERE state NOT IN ('cancelled','partial','done')").fetchone()
        if active and json.loads(active["plan"])!=config:
            raise ValueError("请先继续或结束上次未完成的扫描")
        backup(db,self.folder)
        with db:
            db.execute("UPDATE review_settings SET revision=revision+1,config=?",(json.dumps(config),))
        self.pause.clear()
        self.status={"busy":True,"message":"正在准备"}
        threading.Thread(target=self.run,args=(config,active["id"] if active else None,
                                                data.get("analyse") is True),daemon=True).start()
        return self.status

    def start_ai(self,db,data):
        preview=ai_plan(db,data.get("task"),data.get("retry"))
        if data.get("plan")!=preview:
            raise ValueError("分析范围变化，请重新预览")
        backup(db,self.folder)
        with db:
            db.execute("UPDATE review_settings SET revision=revision+1")
        self.duplicate_result=None
        self.pause.clear()
        self.status={"busy":True,"message":"正在准备分析"}
        threading.Thread(target=self.run,args=(None,preview["task"],True,preview["retry"]),daemon=True).start()
        return self.status

    def run(self,config,resume,analyse,retry=None):
        try:
            with self.gate, storage.database(self.folder) as db:
                if config is None:
                    outcome=dict(task=resume,state="done",errors=[])
                else:
                    outcome=scan.run(db,config,resume=resume,progress=self.progress)
                message="扫描完成"
                if outcome["state"]=="paused":
                    message="已暂停，可按原设置继续"
                else:
                    if outcome["errors"]:
                        message="扫描有异常，请查看报告"
                    if analyse:
                        from ..ai import engine,models
                        from ..ai.report import write
                        self.progress("加载本地模型")
                        report=engine.execute(db,outcome["task"],models.Models(5300),progress=self.progress,retry=retry)
                        write(db,report["任务"],self.folder)
                        message="分析完成" if not report["异常"] and not outcome["errors"] else "部分异常，请查看报告"
        except KeyboardInterrupt:
            message="已暂停，下次分析会复用已保存结果"
        except Exception as exc:
            logging.exception("任务中止")
            message=f"任务中止 {exc}"
        self.status={"busy":False,"message":message}
