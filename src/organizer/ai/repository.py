"""Explicit schema upgrade, immutable feature cache and per-version suggestions."""
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from .models import ENCODER, PIPELINE, PREVIOUS_PIPELINE
from .rules import combine, custom_matches
from . import tagging
from ..organize import IN_TRASH


def upgrade(db, folder):
    version=db.execute("PRAGMA user_version").fetchone()[0]
    if version in (2,3,4,5,6,7):
        return
    if version!=1:
        raise ValueError("不支持的数据库版本")
    path=folder/f"before-ai-{uuid4().hex}.sqlite3"
    path.touch(exist_ok=False)
    copy=sqlite3.connect(path)
    try:
        db.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or copy.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("备份校验失败")
    finally:
        copy.close()
    try:
        db.executescript(Path(__file__).parents[1].joinpath("002.sql").read_text(encoding="utf8"))
    except Exception:
        db.rollback()
        raise
    return path


def select_task(db, task):
    record=db.execute("SELECT * FROM tasks WHERE id=?", (task,)).fetchone()
    if not record or record["state"] not in ("done","partial","cancelled"):
        raise ValueError("请指定已结束的扫描任务")
    return json.loads(record["plan"])


_SOURCES=""" FROM files f JOIN versions v ON f.version=v.id LEFT JOIN exif e ON e.version=v.id """
_VISIBLE=""" AND NOT EXISTS(SELECT 1 FROM excluded_images x WHERE x.image=f.image)
             AND NOT EXISTS(SELECT 1 FROM review_state h WHERE h.version=f.version AND h.ignored_task=f.last_task)"""


def visible(db):
    version=db.execute("PRAGMA user_version").fetchone()[0]
    if version<4:
        return _VISIBLE if version>=3 else ""
    from ..organize.rejections import marked_ids
    ids=marked_ids(db)
    skip=" AND f.version NOT IN ("+",".join(map(str,ids))+")" if ids else ""
    return _VISIBLE+" AND NOT "+IN_TRASH+skip


def indexed_tasks(db,selection=None):
    """List eligible batches from SQLite only, including older independent roots."""
    selection=selection or tagging.snapshot(db)
    counts=db.execute("""WITH batches AS (SELECT f.last_task AS task,count(*) AS total,
        sum(v.format IN ('HEIF','HEIC')) AS heic,
        sum(CASE WHEN p.version IS NULL OR coalesce(json_extract(p.evidence,'$.tagKey'),'')!=?
                 OR json_extract(p.evidence,'$.needsTags')
                 OR (p.second IS NULL AND json_array_length(p.evidence,'$.reasons')>0)
                 THEN 1 ELSE 0 END) AS pending""" + _SOURCES + """
        LEFT JOIN ai_predictions p ON p.version=f.version AND p.pipeline=?
        WHERE f.state='online'""" + visible(db) + (""" AND NOT EXISTS(
        SELECT 1 FROM decisions d WHERE d.version=f.version AND d.state='confirmed')"""
        if db.execute("PRAGMA user_version").fetchone()[0]>=6 else "") + """ GROUP BY f.last_task)
        SELECT b.*,t.started,t.plan,t.state FROM batches b JOIN tasks t ON t.id=b.task
        WHERE t.state IN ('done','partial','cancelled') ORDER BY b.task DESC""",(selection.key,PIPELINE))
    return [dict(task=r["task"],total=r["total"],heic=r["heic"],pending=r["pending"],started=r["started"],
                 roots=json.loads(r["plan"])["roots"],state=r["state"]) for r in counts]


def _selection(db,task,retry):
    allowed = visible(db)
    if db.execute("PRAGMA user_version").fetchone()[0]>=6:
        allowed+=" AND NOT EXISTS(SELECT 1 FROM decisions d WHERE d.version=f.version AND d.state='confirmed')"
    params=[task]
    if retry is not None:
        allowed+=""" AND f.version IN (SELECT i.version FROM ai_items i JOIN ai_runs r ON r.id=i.run
                   WHERE i.run=? AND r.task=? AND i.state='failed')"""
        params.extend([retry,task])
    return " WHERE f.last_task=? AND f.state='online'"+allowed,params


def image_count(db,task,retry=None):
    where,params=_selection(db,task,retry)
    return db.execute("SELECT count(*)"+_SOURCES+where,params).fetchone()[0]


def images(db,task,retry=None,*,cached=False,second_run=None,tag_key="",scope_run=None):
    where,params=_selection(db,task,retry)
    if scope_run:
        where+=" AND f.version IN (SELECT version FROM ai_items WHERE run=? AND state IN ('queued','second'))"
        params.append(scope_run)
    fields="SELECT f.*,v.format,v.width,v.height,v.preview,e.make,e.model,e.capture_time,e.lens,e.offset,e.status AS exif_status"
    source=_SOURCES
    if cached:
        fields+=",p.evidence AS cached_evidence,p.second IS NOT NULL AS reviewed"
        source+=" LEFT JOIN ai_predictions p ON p.version=f.version AND p.pipeline=?"
        params.insert(0,PIPELINE)
        if second_run is None:
            source+=" AND coalesce(json_extract(p.evidence,'$.tagKey'),'')=?"
            params.insert(1,tag_key)
            # Still images use identical first-pass evidence and prompts in
            # rules 3 and 4. GIFs need fresh per-frame tag scores.
            fields+=",old.evidence AS old_evidence,old.second AS old_second"
            source+=""" LEFT JOIN ai_predictions old ON p.version IS NULL
                AND old.version=f.version AND old.pipeline=? AND upper(v.format)!='GIF'
                AND NOT EXISTS (SELECT 1 FROM ai_predictions newer
                    WHERE newer.version=f.version AND newer.pipeline=?)"""
            params[2:2]=[None if tag_key else PREVIOUS_PIPELINE,PIPELINE]
    if second_run is not None:
        where+=" AND f.version IN (SELECT version FROM ai_items WHERE run=? AND state='second')"
        params.append(second_run)
    return db.execute(fields+source+where+" ORDER BY f.image",params)


def mark(db, run, version, state, reason=None):
    from .candidates import checkpoint
    checkpoint(db,run,version,state,reason)
    db.execute("""INSERT INTO ai_items VALUES(?,?,?,?) ON CONFLICT(run,version)
                  DO UPDATE SET state=excluded.state,reason=excluded.reason""",(run,version,state,reason))


def save(db, run, version, evidence, vector=None, second=None):
    main,tags,description=combine(evidence,second)
    if evidence.get("scheme"):
        from .candidates import result
        output=result(evidence,second)
        main,tags,description=None,{},output["description"]
    score=evidence["scores"].get(main)
    if vector is not None:
        if evidence.get("rawDecoder"):
            # Replace the vector in the same transaction as the new RAW prediction.
            db.execute("DELETE FROM features WHERE version=? AND encoder=?", (version,ENCODER))
        db.execute("INSERT OR IGNORE INTO features VALUES(?,?,?,?)",
                   (version,ENCODER,len(vector),vector.astype("<f4").tobytes()))
    db.execute("""INSERT INTO ai_predictions VALUES(?,?,?,?,?,NULL,'pending',?,?,?)
       ON CONFLICT(version,pipeline) DO UPDATE SET run=excluded.run,candidate=excluded.candidate,
       main_score=excluded.main_score,description=excluded.description,second=excluded.second,
       evidence=excluded.evidence,confidence=NULL,status='pending'""",
       (version,PIPELINE,run,main,score,description,json.dumps(evidence,ensure_ascii=False),
        json.dumps(second) if second else None))
    db.execute("DELETE FROM image_tags WHERE version=? AND pipeline=?",(version,PIPELINE))
    for name,(decision,raw) in tags.items():
        db.execute("INSERT OR IGNORE INTO tags(name) VALUES(?)",(name,))
        db.execute("""INSERT INTO image_tags SELECT ?,?,id,?,?,NULL,'pending' FROM tags WHERE name=?""",
            (version,PIPELINE,decision,raw,name))
    db.executemany("INSERT INTO image_tags VALUES(?,?,?,'Y',?,NULL,'pending')",
                   [(version,PIPELINE,tag,raw) for tag,_,raw in custom_matches(evidence)])
    if evidence.get("scheme"):
        for tag,label in ((t["id"],t) for t in json.loads(db.execute(
                "SELECT config FROM ai_runs WHERE id=?", (run,)).fetchone()[0])["scheme"]["labels"]):
            name=label["name"]
            if name in output["matches"]:
                db.execute("INSERT INTO image_tags VALUES(?,?,?,'Y',?,NULL,'pending')",
                           (version,PIPELINE,tag,output["votes"][name]["score"]))
    waiting=evidence.get("needsTags") or (evidence["reasons"] and not second)
    mark(db,run,version,"second" if waiting else "pending")


def run_pipeline(db,run):
    row=db.execute("SELECT config FROM ai_runs WHERE id=?",(run,)).fetchone()
    if not row:
        raise ValueError("分析任务不存在")
    return json.loads(row[0]).get("pipeline",PIPELINE)


ITEM_ERROR="(i.state IN ('failed','review') OR i.reason IS NOT NULL)"


def results(db, run):
    counts=dict(db.execute("SELECT state,count(*) FROM ai_items WHERE run=? GROUP BY state",(run,)))
    classes=dict(db.execute("""SELECT coalesce(c.label,'未确定'),count(*) FROM ai_items i
       LEFT JOIN ai_predictions p ON i.version=p.version AND p.pipeline=? AND p.run<=i.run
       LEFT JOIN categories c ON c.code=p.candidate
       WHERE i.run=? AND i.state!='failed' GROUP BY c.label""",(run_pipeline(db,run),run)))
    problems=[dict(x) for x in db.execute(f"""SELECT version,state,
        coalesce(nullif(reason,''),'未记录异常详情') reason FROM ai_items i
        WHERE run=? AND {ITEM_ERROR} ORDER BY version""",(run,))]
    return {"任务":run,"处理情况":counts,"主类建议":classes,"异常":problems,
            "说明":"全部结果待人工审核，尚未校准，未自动确认。"}
