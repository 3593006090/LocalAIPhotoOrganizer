"""Human decisions are overlays on immutable AI suggestions."""
import json
import sqlite3
from pathlib import Path
from uuid import uuid4

from ..ai import frames, repository, rules
from ..ai.models import PIPELINE,PREVIOUS_PIPELINE,LEGACY_PIPELINE
from ..organize import IN_TRASH

CATEGORIES={"01":"照片","02":"截图","03":"插画","04":"学习资料","05":"其他"}
ACTIONS={"class":"修改分类","confirm":"确认分类","pending":"标为待确认","ignore":"本次忽略",
         "exclude":"永久排除","restore":"恢复显示","add":"添加标签","remove":"移除标签",
         "create":"新建标签","rename":"更名","merge":"合并标签","delete":"删除标签",
         "custom":"自定义标签","reject":"否认分类"}


def backup(db, folder):
    if db.execute("PRAGMA user_version").fetchone()[0]>=4:
        from ..organize.snapshots import save
        return save(db,folder,"审核或批量任务")
    path=folder/f"review-{uuid4().hex}.sqlite3"
    path.touch(exist_ok=False)
    dest=sqlite3.connect(path)
    try:
        db.backup(dest)
        if dest.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or dest.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("备份校验失败，已中止修改")
    finally:
        dest.close()
    return path


def upgrade(db,folder):
    repository.upgrade(db,folder)
    if db.execute("PRAGMA user_version").fetchone()[0]==2:
        backup(db,folder)
        try:
            db.executescript(Path(__file__).parents[1].joinpath("003.sql").read_text(encoding="utf8"))
        except Exception:
            db.rollback()
            raise
    if db.execute("PRAGMA user_version").fetchone()[0]==3:
        backup(db,folder)
        try:
            db.executescript(Path(__file__).parents[1].joinpath("004.sql").read_text(encoding="utf8"))
        except Exception:
            db.rollback()
            raise
    if db.execute("PRAGMA user_version").fetchone()[0]==4:
        backup(db,folder)
        try:
            db.executescript(Path(__file__).parents[1].joinpath("005.sql").read_text(encoding="utf8"))
        except Exception:
            db.rollback()
            raise


    if db.execute("PRAGMA user_version").fetchone()[0]==5:
        from ..organize import snapshots
        snapshots.save(db,folder,"升级至 v6 前")
        migrate_six(db)


def migrate_six(db):
    from ..organize.snapshots import verify
    with db:
        db.executescript(Path(__file__).parents[1].joinpath("006.sql").read_text(encoding="utf8"))
        verify(db)


def views(db):
    # Connection-local views keep filtering, display and confirmation consistent.
    db.executescript("""
    CREATE TEMP VIEW IF NOT EXISTS names AS
      SELECT t.id,coalesce(n.name,t.name) name FROM tags t
      LEFT JOIN tag_names n ON n.tag=t.id LEFT JOIN tag_routes r ON r.source=t.id
      WHERE r.source IS NULL;
    CREATE TEMP VIEW IF NOT EXISTS current_ai AS
      SELECT p.* FROM ai_predictions p WHERE p.pipeline='%s' OR
      (p.pipeline IN ('%s','%s') AND NOT EXISTS(
        SELECT 1 FROM ai_predictions newer WHERE newer.version=p.version AND
        (newer.pipeline='%s' OR (p.pipeline='%s' AND newer.pipeline='%s'))));
    CREATE TEMP VIEW IF NOT EXISTS base_tags AS
      SELECT a.version,CASE WHEN r.source IS NULL THEN a.tag ELSE r.target END tag,
        a.confidence,0 manual FROM image_tags a LEFT JOIN tag_routes r ON r.source=a.tag
      JOIN current_ai curr ON curr.version=a.version AND curr.pipeline=a.pipeline
      WHERE a.decision='Y' AND NOT EXISTS(
        SELECT 1 FROM manual_tags m WHERE m.version=a.version AND m.tag=coalesce(r.target,a.tag))
      UNION ALL SELECT version,tag,NULL,1 FROM manual_tags WHERE present=1;
    CREATE TEMP VIEW IF NOT EXISTS furry_versions AS
      SELECT DISTINCT b.version FROM base_tags b JOIN names n ON n.id=b.tag WHERE n.name='Furry' COLLATE NOCASE;
    CREATE TEMP VIEW IF NOT EXISTS effective_tags AS
      SELECT * FROM base_tags UNION ALL
      SELECT m.version,g.tag,NULL,1 FROM oc_members m JOIN oc_groups g ON g.id=m.group_id
      JOIN furry_versions f ON f.version=m.version WHERE g.confirmed=1 AND g.tag IS NOT NULL;
    CREATE TEMP VIEW IF NOT EXISTS gallery_files AS
      SELECT f.*,h.category manual_category,
        CASE WHEN %s THEN 'trash'
        WHEN x.image IS NOT NULL THEN 'excluded' WHEN h.ignored_task=f.last_task THEN 'ignored'
        WHEN h.confirmed=1 THEN 'confirmed' ELSE 'pending' END status
      FROM files f
      LEFT JOIN review_state h ON h.version=f.version
      LEFT JOIN excluded_images x ON x.image=f.image WHERE f.state='online' AND f.version IS NOT NULL;
    CREATE TEMP VIEW IF NOT EXISTS board_files AS
      SELECT f.*,coalesce(d.state,'pending') phase,d.run,
        CASE WHEN d.state='confirmed' THEN 'saved/'||d.destination
             WHEN d.state IN ('failed','skipped') THEN d.state
             WHEN s.recommended IS NOT NULL THEN 'dir/'||s.recommended ELSE 'missing' END folder
      FROM gallery_files f LEFT JOIN decisions d USING(version)
      LEFT JOIN suggestions s ON s.version=f.version AND s.run=d.run;
    CREATE TEMP VIEW IF NOT EXISTS library AS
      SELECT f.*,v.width,v.height,v.format,v.preview,i.original_path,i.original_name,e.capture_time,
        coalesce(f.manual_category,p.candidate) category,p.candidate,p.confidence,p.description,p.evidence,p.second,p.pipeline
      FROM gallery_files f JOIN images i ON f.image=i.id JOIN versions v ON v.id=f.version
      LEFT JOIN exif e ON e.version=v.id
      LEFT JOIN current_ai p ON p.version=f.version;
    """ % (*(p.replace("'","''") for p in (PIPELINE,PREVIOUS_PIPELINE,LEGACY_PIPELINE,
                                          PIPELINE,LEGACY_PIPELINE,PREVIOUS_PIPELINE)),IN_TRASH))


def tags(db,version):
    # Restrict both the Furry check and OC membership to this one image.
    return [dict(r) for r in db.execute("""WITH local_tags AS (
        SELECT DISTINCT n.id,n.name,e.manual,e.confidence
        FROM base_tags e JOIN names n ON n.id=e.tag WHERE e.version=?)
        SELECT * FROM local_tags UNION
        SELECT n.id,n.name,1,NULL FROM oc_members m JOIN oc_groups g ON g.id=m.group_id
        JOIN names n ON n.id=g.tag WHERE m.version=? AND g.confirmed=1
        AND EXISTS(SELECT 1 FROM local_tags WHERE name='Furry' COLLATE NOCASE)
        ORDER BY name""",(version,version))]


BY_VERSION=" FROM library WHERE version=?1 AND image=(SELECT image FROM versions WHERE id=?1)"


def item(db,version,*,allow_trash=False):
    row=db.execute("SELECT *"+BY_VERSION,(version,)).fetchone()
    if not row:
        raise ValueError("图片版本已变化，请刷新")
    if row["status"]=="trash" and not allow_trash:
        raise ValueError("图片已移至待删除，请刷新图库或在文件整理记录中撤销")
    return dict(row)


def snapshot(db,version):
    obj=item(db,version)
    return dict(category=obj["category"],status=obj["status"],tags=[t["name"] for t in tags(db,version)])


def record(db,version,batch,action,before,after):
    db.execute("INSERT INTO reviews(version,batch,action,before_json,after_json) VALUES(?,?,?,?,?)",
               (version,batch,action,json.dumps(before,ensure_ascii=False),json.dumps(after,ensure_ascii=False)))


def suggested_tags(db,version):
    """Only positive AI suggestions, mapped to live names even after a human veto."""
    return [dict(r) for r in db.execute("""
        SELECT DISTINCT n.id,n.name,m.present FROM current_ai p
        JOIN image_tags a ON a.version=p.version AND a.pipeline=p.pipeline
        LEFT JOIN tag_routes r ON r.source=a.tag
        JOIN names n ON n.id=coalesce(r.target,a.tag)
        LEFT JOIN manual_tags m ON m.version=a.version AND m.tag=n.id
        WHERE p.version=? AND a.decision='Y'
          AND NOT EXISTS (SELECT 1 FROM oc_groups g WHERE g.tag=n.id)
        ORDER BY n.name""",(version,))]


def apply_tag_reviews(db,folder,data,*,continuing=False):
    entries=data.get("entries")
    if not isinstance(entries,list) or not 1<=len(entries)<=100:
        raise ValueError("每次请保存 1 至 100 张图片")
    revision=db.execute("SELECT revision FROM review_settings").fetchone()[0]
    if data.get("revision")!=revision:
        raise ValueError("图库已更新，请退出并刷新后重新审核")
    checked={}
    for entry in entries:
        if not isinstance(entry,dict) or type(entry.get("version"))!=int:
            raise ValueError("图片编号无效")
        version=entry["version"]
        row=item(db,version)
        if version in checked or row["status"] not in ("confirmed","pending") or row["sha256"]!=entry.get("sha256"):
            raise ValueError("图片重复、隐藏或内容已变化")
        votes=entry.get("votes")
        names=entry.get("add",[])
        if not isinstance(names,list) or len(names)>20:
            raise ValueError("每张图一次最多补充 20 个标签")
        names=[tag_name(name) for name in names]
        allowed={str(t["id"]):t for t in suggested_tags(db,version)}
        if not isinstance(votes,dict) or not (votes or names) or any(
                k not in allowed or type(v)!=bool for k,v in votes.items()):
            raise ValueError("只能审核当前图片的 AI 标签")
        frames.verify(row)
        checked[version]=(row,[(allowed[k],v) for k,v in votes.items()],names)
    if not continuing:
        backup(db,folder)
    batch=uuid4().hex
    added={}
    with db:
        if not db.execute("UPDATE review_settings SET revision=revision+1 WHERE revision=?",(revision,)).rowcount:
            raise ValueError("审核记录已变化")
        for version,(row,choices,names) in checked.items():
            frames.check(row)
            before=snapshot(db,version)
            if names:
                ids=resolve_tags(db,names,batch)
                if any(t["id"] in ids for t in suggested_tags(db,version)):
                    raise ValueError("已有 AI 建议的标签请直接勾选并确认")
                db.executemany("INSERT OR REPLACE INTO manual_tags(version,tag,present) VALUES(?,?,1)",
                               [(version,tag) for tag in ids])
                labels=catalog(db)
                added[version]=[dict(id=tag,name=labels[tag],manual=1) for tag in ids]
            db.executemany("INSERT OR REPLACE INTO manual_tags(version,tag,present) VALUES(?,?,?)",
                           [(version,t["id"],value) for t,value in choices])
            after=snapshot(db,version)
            after["judgments"]=[[t["name"],value] for t,value in choices]
            record(db,version,batch,"judgeTags" if choices else "custom",before,after)
    result={"revision":revision+1,"count":len(checked)}
    if added:
        result["added"]=added
    return result


def catalog(db):
    return dict(db.execute("SELECT id,name FROM names ORDER BY name"))


def tag_name(value):
    name=value.strip() if isinstance(value,str) else ""
    if not 1<=len(name)<=40 or any(ord(c)<32 for c in name):
        raise ValueError("每个标签请填写 1 至 40 个字符，不能包含换行或控制字符")
    return name


def manage(db,action,data,batch):
    names=catalog(db)
    tag=data.get("tag")
    target=data.get("target")
    if db.execute("SELECT 1 FROM oc_groups WHERE tag IN (?,?)",(tag,target)).fetchone():
        raise ValueError("角色标签请在角色分组中管理")
    if action!="create" and (names.get(tag,"").casefold()=="furry" or names.get(target,"").casefold()=="furry"):
        raise ValueError("Furry 是角色识别保留标签，请在图片上添加或移除")
    if action!="create" and db.execute(
            "SELECT 1 FROM decisions WHERE target=? AND state='confirmed'",(tag,)).fetchone():
        raise ValueError("该标签是已确认的归档目标，请先在工作台重审相关图片")
    if action!="create" and tag not in names:
        raise ValueError("标签不存在")
    if action in ("create","rename"):
        name=tag_name(data.get("name"))
        if name.casefold() in {n.casefold() for n in names.values()}:
            raise ValueError("标签名重复")
        if name.casefold()=="furry":
            if action!="create":
                raise ValueError("请直接创建 Furry 保留标签")
            name="Furry"
            if db.execute("SELECT 1 FROM tags WHERE name=?", (name,)).fetchone():
                raise ValueError("已有 Furry 标签被重命名或合并，请检查历史标签设置")
        unused_builtin=name in rules.BUILTIN_TAGS and not db.execute("SELECT 1 FROM tags WHERE name=?",(name,)).fetchone()
        if action=="create":
            # Reuse the model's stable key when manual tagging precedes the first AI run.
            key=name if unused_builtin else "custom-"+uuid4().hex
            tag=db.execute("INSERT INTO tags(name) VALUES(?)",(key,)).lastrowid
        elif unused_builtin:
            # Keep the original ID and route future model suggestions to it.
            source=db.execute("INSERT INTO tags(name) VALUES(?)",(name,)).lastrowid
            db.execute("INSERT INTO tag_routes VALUES(?,?)",(source,tag))
        db.execute("INSERT OR REPLACE INTO tag_names(tag,name) VALUES(?,?)",(tag,name))
    else:
        if action=="merge" and (target not in names or target==tag):
            raise ValueError("请指定不同的目标标签")
        target=target if action=="merge" else None
        if target:
            # Routes already carry model output. Only transfer explicit votes,
            # retaining a manual addition if either synonym was added.
            db.execute("""INSERT INTO manual_tags(version,tag,present)
                        SELECT version,?,present FROM manual_tags WHERE tag=?
                        ON CONFLICT(version,tag) DO UPDATE SET present=max(manual_tags.present,excluded.present)""",
                       (target,tag))
        db.execute("DELETE FROM manual_tags WHERE tag=?",(tag,))
        db.execute("DELETE FROM tag_names WHERE tag=?",(tag,))
        db.execute("UPDATE tag_routes SET target=? WHERE target=?",(target,tag))
        db.execute("INSERT INTO tag_routes VALUES(?,?)",(tag,target))
    record(db,None,batch,action,names,catalog(db))
    return tag


def resolve_tags(db,values,batch):
    if not isinstance(values,list) or not 1<=len(values)<=20:
        raise ValueError("一次请添加 1 至 20 个标签")
    names={}
    for value in values:
        name=tag_name(value)
        names.setdefault(name.casefold(),name)
    known={}
    for tag,name in catalog(db).items():
        known.setdefault(name.casefold(),[]).append(tag)
    result=[]
    for key,name in names.items():
        matches=known.get(key,[])
        if len(matches)>1:
            raise ValueError(f"存在多个同名标签「{name}」，请先在管理标签中区分")
        tag=matches[0] if matches else manage(db,"create",{"name":name},batch)
        if db.execute("SELECT 1 FROM oc_groups WHERE tag=?",(tag,)).fetchone():
            raise ValueError("请在角色分组中调整成员")
        result.append(tag)
    return result


def change(db,version,action,data,batch,custom_tags=None):
    obj=item(db,version)
    if action in ("class","confirm","reject","add","remove","custom"):
        if obj["status"] in ("ignored","excluded"):
            raise ValueError("请先恢复显示")
        if obj["format"] in ("HEIF","HEIC") and action in ("class","confirm"):
            # Fast indexing may not have decoded the pixels. Fail closed before approval.
            frames.read(obj)
        else:
            frames.verify(obj)
    before=snapshot(db,version)
    db.execute("INSERT OR IGNORE INTO review_state(version) VALUES(?)",(version,))
    if action in ("class","confirm"):
        category=data.get("category") if action=="class" else obj["category"]
        if category not in CATEGORIES:
            raise ValueError("有图片尚无分类，请先指定分类")
        db.execute("UPDATE review_state SET category=?,confirmed=1 WHERE version=?",(category,version))
    elif action in ("pending","reject"):
        db.execute("UPDATE review_state SET confirmed=0 WHERE version=?",(version,))
    elif action in ("ignore","exclude","restore"):
        db.execute("UPDATE review_state SET ignored_task=? WHERE version=?",
                   (obj["last_task"] if action=="ignore" else None,version))
        db.execute("DELETE FROM excluded_images WHERE image=?",(obj["image"],))
        if action=="exclude":
            db.execute("UPDATE excluded_images SET key='image:'||image WHERE key=?",(obj["key"],))
            db.execute("INSERT INTO excluded_images VALUES(?,?)",(obj["image"],obj["key"]))
    elif action=="custom":
        db.executemany("INSERT OR REPLACE INTO manual_tags VALUES(?,?,1)",
                       [(version,tag) for tag in custom_tags])
    else:
        tag=data.get("tag")
        if action=="remove" and db.execute(
                "SELECT 1 FROM decisions WHERE version=? AND target=? AND state='confirmed'",(version,tag)).fetchone():
            raise ValueError("不能移除已确认目标，请先重新审核")
        if tag not in catalog(db):
            raise ValueError("请选择有效标签")
        if db.execute("SELECT 1 FROM oc_groups WHERE tag=?",(tag,)).fetchone():
            raise ValueError("请在角色分组中调整成员")
        db.execute("INSERT OR REPLACE INTO manual_tags VALUES(?,?,?)",(version,tag,int(action=="add")))
    record(db,version,batch,action,before,snapshot(db,version))


def apply(db,folder,data):
    action=data.get("action")
    ids=data.get("ids",[])
    if action not in ACTIONS or not isinstance(ids,list) or len(ids)>100:
        raise ValueError("无效操作或选择超过一页")
    if data.get("revision")!=db.execute("SELECT revision FROM review_settings").fetchone()[0]:
        raise ValueError("内容已更新，请刷新后重新选择")
    global_edit=action in ("create","rename","merge","delete")
    if not global_edit and (not ids or any(type(i)!=int for i in ids)):
        raise ValueError("请先选图")
    if global_edit or len(ids)>1 or action=="custom":
        backup(db,folder)
    batch=uuid4().hex
    with db:
        if global_edit:
            manage(db,action,data,batch)
        else:
            custom=resolve_tags(db,data.get("names"),batch) if action=="custom" else None
            for version in dict.fromkeys(ids):
                change(db,version,action,data,batch,custom)
        db.execute("UPDATE review_settings SET revision=revision+1")
    return {"ok":True,"revision":db.execute("SELECT revision FROM review_settings").fetchone()[0]}
