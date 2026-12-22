"""Reversible list preferences, separate from votes, AI snapshots and paths."""
import json

from .. import schemes
from ..ai import tagging
from . import review


def hidden(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hidden_choices'").fetchone():
        return set()
    return {key for key, in db.execute("SELECT key FROM hidden_choices")}


def scheme_key(key):
    return f"scheme:{key}"


def tag_key(name):
    return "tag:"+name.casefold()


def choices(db):
    excluded=hidden(db)
    # The archive filter uses task snapshots, including schemes since deleted or renamed.
    recent={}
    for key,config in db.execute("""SELECT json_extract(config,'$.scheme.id'),json_extract(config,'$.scheme')
            FROM ai_runs WHERE json_extract(config,'$.scheme.id') IS NOT NULL ORDER BY id"""):
        recent[key]=config
    live={s["id"]:s for s in schemes.all_schemes(db)}
    plans=[]
    for key in sorted(live.keys() | recent.keys(),reverse=True):
        past=json.loads(recent[key]) if key in recent else {}
        scheme=live.get(key,past)
        names={tag_key(t["name"]) for t in scheme["labels"]}
        plans.append(dict(key=scheme_key(key),name=scheme["name"],history=past.get("name"),
                          saved=key in live,tags=sorted(names),hidden=scheme_key(key) in excluded))
    labels={tag_key(name):name for name in tagging.options(db)}
    labels.update({tag_key(name):name for name in review.catalog(db).values()})
    tags=[dict(key=k,name=n,hidden=k in excluded) for k,n in sorted(labels.items())]
    return dict(schemes=plans,tags=tags,revision=db.execute("SELECT revision FROM review_settings").fetchone()[0])


def update(db,data):
    keys=data.get("keys")
    restore=data.get("restore")
    if (type(restore) is not bool or not isinstance(keys,list) or not keys
            or not all(isinstance(k,str) for k in keys) or len(keys)!=len(set(keys))):
        raise ValueError("请勾选要清理或恢复的项目")
    current=choices(db)
    valid={r["key"] for r in current["schemes"]+current["tags"] if r["hidden"]==restore}
    if data.get("revision")!=current["revision"] or not set(keys)<=valid:
        raise ValueError("方案或标签已经变化，请重新打开清理页面")
    with db:
        if not db.execute("UPDATE review_settings SET revision=revision+1 WHERE revision=?",
                          (current["revision"],)).rowcount:
            raise ValueError("图库已变化，请重新打开清理页面")
        db.execute("CREATE TABLE IF NOT EXISTS hidden_choices(key TEXT PRIMARY KEY)")
        sql="DELETE FROM hidden_choices WHERE key=?" if restore else "INSERT INTO hidden_choices VALUES(?)"
        db.executemany(sql,[(k,) for k in keys])
    return choices(db)
