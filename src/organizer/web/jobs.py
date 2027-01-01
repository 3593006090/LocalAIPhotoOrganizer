"""Independent indexing and tagging jobs share a single writer."""
import json
import logging
import os
import threading
from .. import projects,scan,storage
from .review import backup
from .activity import Activity
from ..ai import repository,tagging,download


def tag_settings(db,data):
    saved=json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0] or "{}")
    model=data.get("tagModel",saved.get("tagModel","siglip"))
    use_custom=data.get("useCustom",saved.get("useCustom",True))
    omit=data.get("omitTags",saved.get("omitTags",[]))
    return model,use_custom,omit


def ai_tasks(db,data):
    if os.environ.get("SHIGUANG_BASIC")=="1":
        raise ValueError("AI 尚未安装完成。请退出LPO，联网后重新双击 EXE 自动补齐。")
    model,use_custom,omit=tag_settings(db,data)
    ready=download.large_ready()
    if not ready and model=="qwen4":
        model="qwen"
    selection=tagging.snapshot(db,model,use_custom,omit)
    options=tagging.options(db)
    revision=db.execute("SELECT revision FROM review_settings").fetchone()[0]
    return dict(tasks=repository.indexed_tasks(db,selection),tagModel=model,useCustom=use_custom,
                revision=revision,largeReady=ready,options=options,omitTags=omit)


def preview_ai(db,data,*,frozen=None):
    if os.environ.get("SHIGUANG_BASIC")=="1":
        raise ValueError("本地 AI 尚未安装完成，可先手动标注或退出后联网重新打开 EXE")
    if data.get("scheme") or data.get("resume") or data.get("retry"):
        from .. import schemes
        from ..ai import candidates
        task,retry,resume=data.get("task"),data.get("retry"),data.get("resume")
        if task == "all":
            if retry or resume or not data.get("scheme"):
                raise ValueError("全部索引仅支持使用已保存的方案启动新识别")
            rows = repository.indexed_tasks(db)
            if not rows:
                raise ValueError("没有待识别的索引")
            if "filter" in data:
                from hashlib import sha256
                from . import queries,source_panel
                query = data["filter"]
                if not isinstance(query,dict) or not any((query.get("source") or {}).values()) and not any(
                        query.get(k) for k in ("q","status","category","tag","formats","pixels","fromDate","toDate",
                                              "folder","flag","scheme","semantic","similar")):
                    raise ValueError("请先设置筛选条件")
                ids = queries.library(db,dict(query,reviewQueue=True,board=True))["ids"]
                batches = source_panel.eligible(db,ids)
                if not batches:
                    raise ValueError("当前筛选没有可识别图片")
                single = dict(data,task=batches[0]["task"])
                del single["filter"]
                plan = preview_ai(db,single)
                digest = sha256(schemes.dump([query,batches,db.execute("PRAGMA database_list").fetchone()[2]]).encode()).hexdigest()
                if frozen is not None:
                    frozen.extend(batches)
                roots = [root for r in rows if any(b["task"]==r["task"] for b in batches) for root in r["roots"]]
                return dict(plan,task="all",roots=roots,scopeDigest=digest,
                            batches=[dict(task=b["task"],count=b["count"]) for b in batches],
                            count=sum(b["count"] for b in batches))
            plan = preview_ai(db,dict(data,task=rows[0]["task"]))
            batches = [dict(task=r["task"],count=r["total"]) for r in rows]
            return dict(plan,task="all",batches=batches,count=sum(r["total"] for r in rows),
                        roots=[root for r in rows for root in r["roots"]])
        if "filter" in data:
            raise ValueError("请使用仅识别当前筛选入口")
        scope=repository.select_task(db,task)
        original=candidates.original(db,task,retry or resume) if retry or resume else {}
        if resume and db.execute("SELECT state FROM ai_runs WHERE id=?",(resume,)).fetchone()[0] not in ("interrupted","running"):
            raise ValueError("该识别任务已经结束")
        with db:
            scheme=original.get("scheme") or schemes.freeze(db,data["scheme"])
        if not original:
            model=data.get("tagModel",scheme["model"])
            if model not in schemes.MODELS:
                raise ValueError("请选择有效的识别模型")
            scheme["model"]=model
            from ..sources import preferences, RULES
            prefs = preferences(db)
            scheme.update(sourceMode=prefs.get("mode","legacy"),sourceRules=RULES,
                          roles=prefs.get("bindings",{}).get(str(scheme["id"]),{}))
        if scheme["model"]=="qwen4" and not download.large_ready():
            raise ValueError("请先安装 4B 模型，或在 AI 识别中选择其他模型启动新任务")
        versions=candidates.scope(db,task,retry,resume)
        if not versions:
            raise ValueError("没有可识别项。已确认图片请先选中重审")
        revision=db.execute("SELECT revision FROM review_settings").fetchone()[0]
        return dict(scheme=scheme,task=task,count=len(versions),roots=scope["roots"],revision=revision,
                    retry=retry,resume=resume,tagModel=scheme["model"],useCustom=True,omitTags=[],
                    lowUsage=original.get("low_usage",data.get("lowUsage") is True),
                    force=original.get("force",data.get("force") is True))

    model,use_custom,omit=tag_settings(db,data)
    plan=ai_plan(db,data.get("task"),data.get("retry"),data.get("lowUsage",False),
                 model,use_custom,force=data.get("force",False),omit=omit)
    if data.get("revision",plan["revision"])!=plan["revision"]:
        raise ValueError("图库已更新，请重新打开 AI 打标签")
    return plan


def ai_plan(db,task,retry=None,low_usage=False,tag_model="siglip",use_custom=True,force=False,omit=()):
    if type(low_usage)!=bool or type(force)!=bool:
        raise ValueError("请选择有效的打标签模式")
    selection=tagging.snapshot(db,tag_model,use_custom,omit)
    if tag_model=="qwen4" and not download.large_ready():
        raise ValueError("请先运行 install_qwen4.bat 安装 4B 模型")
    blocked=set(omit)
    active=[n for n,keys in tagging.options(db).items()
            if any(k not in blocked and (use_custom or not k.isdecimal()) for k in keys)]
    if not active:
        raise ValueError("请至少选择一个标签")
    if type(task)!=int or (retry is not None and type(retry)!=int):
        raise ValueError("请选择扫描任务")
    scope=repository.select_task(db,task)
    count=repository.image_count(db,task,retry)
    if not count:
        raise ValueError("该任务已无可分析图片，请选择较新的扫描任务")
    revision=db.execute("SELECT revision FROM review_settings").fetchone()[0]
    return dict(task=task,count=count,roots=scope["roots"],revision=revision,retry=retry,lowUsage=low_usage,
                tagModel=tag_model,useCustom=use_custom,customCount=len(selection.custom),force=force,
                omitTags=list(omit),tagCount=len(active),examples=active[:12])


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
    def __init__(self,folder,guard=None,protected=None):
        self.folder=folder
        self.guard=guard
        self.protected=protected
        self.activity=Activity()
        self.pause=threading.Event()
        self.sample=None
        self.gate=threading.Lock()
        self.duplicate_result=None

    def database(self):
        if self.guard:
            self.guard()
        return storage.database(self.folder, existing=self.guard is not None)

    def plan(self,data):
        if self.protected:
            projects.validate_scope(self.folder, data, self.protected(exclude=self.folder))
        return plan(self.folder,data)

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
            with self.gate,self.database() as db:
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
        config=self.plan(data)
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
            for key in ("reviewAutoNext","reviewBatchSize","immersiveBatchSize","tagModel","useCustom","omitTags","organizeTags"):
                if key in saved:
                    settings[key]=saved[key]
            db.execute("UPDATE review_settings SET revision=revision+1,config=?",(json.dumps(settings),))
        return self.launch("索引","正在建立索引",self.run_index,config,active["id"] if active else None)

    def start_ai(self,db,data):
        frozen=[]
        preview=preview_ai(db,data,frozen=frozen)
        if data.get("plan")!=preview:
            raise ValueError("分析范围变化，请重新预览")
        if frozen:
            preview["batches"]=frozen
            preview["scheme"]["scopeDigest"]=preview["scopeDigest"]
        self.activity.note("AI 打标签","正在备份当前索引和审核记录")
        backup(db,self.folder)
        with db:
            db.execute("""UPDATE review_settings SET revision=revision+1,
                config=json_set(coalesce(config,'{}'),'$.tagModel',?,'$.useCustom',json(?),'$.omitTags',json(?))""",
                (preview["tagModel"],json.dumps(preview["useCustom"]),json.dumps(preview["omitTags"])))
        self.duplicate_result=None
        scope = "当前筛选" if frozen else "全部索引" if preview.get("batches") else f"索引 #{preview['task']}"
        return self.launch("AI 打标签",f"正在准备{scope} · 共 {preview['count']} 张",
                           self.run_ai,preview["task"],preview["retry"],preview["count"],preview["lowUsage"],
                           preview["tagModel"],preview["useCustom"],preview["force"],preview["omitTags"],preview.get("scheme"),preview.get("resume"),preview.get("batches"))

    def run_index(self,config,resume):
        try:
            with self.gate, self.database() as db:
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

    def run_ai(self,task,retry,total,low_usage=False,tag_model="siglip",use_custom=True,force=False,omit=(),scheme=None,resume=None,batches=None):
        try:
            from ..ai import engine,models
            from ..ai.report import write
            with self.gate, self.database() as db:
                mode="低占用" if low_usage else "标准"
                name={"qwen4":"Qwen3-VL 4B NF4","qwen":"Qwen3-VL 2B","siglip":"SigLIP 2"}[tag_model]
                self.progress(f"正在校验本地模型并准备推理设备 · {name} · {mode}模式 · 共 {total} 张")
                queue = batches or [dict(task=task,count=total)]
                problems = 0
                for index, batch in enumerate(queue,1):
                    task = batch["task"]
                    self.progress(f"正在识别索引 #{task} · 第 {index} / {len(queue)} 批")
                    model=models.Models(4608,cpu_threads=2) if low_usage else models.Models(6656)
                    report=engine.execute(db,task,model,batch_size=2 if low_usage else 16,
                                          progress=self.progress,retry=retry,total=batch["count"],low_usage=low_usage,
                                          tag_model=tag_model,use_custom=use_custom,force=force,omit=omit,scheme=scheme,resume=resume,**({"scope_ids":batch["versions"]} if "versions" in batch else {}))
                    problems += len(report["异常"])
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
                if batches:
                    message=f"全部 {len(queue)} 个索引识别完成 · 异常 {problems} 张 · 请查看各索引报告"
        except KeyboardInterrupt:
            message="AI 已暂停，请在任务报告按原方案继续"
        except Exception as exc:
            logging.exception("AI 打标签中止")
            message=f"AI 打标签中止 {exc}"
        self.activity.publish(message,False)
