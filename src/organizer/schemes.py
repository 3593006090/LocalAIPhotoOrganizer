"""Versioned vocabularies. Historical configurations are values, never mutable references."""
import json
import os
from uuid import uuid4

from .web import review

MODELS = ("siglip", "qwen", "qwen4")


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def directory(name, value=None):
    if not value and ("/" in name or "\\" in name):
        raise ValueError("标签不能直接作为目录，请另填子目录")
    if value is not None and not isinstance(value, str):
        raise ValueError("目录无效")
    parts = (value or name).replace("\\", "/").split("/")
    if any(p in ("", ".", "..", "待删除") or ":" in p or os.path.isreserved(p) or
           p.strip() != p or len(p) > 255 for p in parts):
        raise ValueError("仅允许安全的相对子目录，不可使用保留名、待删除或上级路径")
    return "/".join(parts)


def normalize(data):
    labels, seen = [], set()
    model = data.get("model")
    if model not in MODELS or not isinstance(data.get("labels"), list):
        raise ValueError("模型或标签列表无效")
    for raw in data["labels"]:
        name = review.tag_name(raw.get("name"))
        if name.casefold() in seen:
            raise ValueError(f"重复标签「{name}」")
        seen.add(name.casefold())
        label = dict(name=name, path=None if raw.get("search") is True else directory(name, raw.get("path")))
        for field in ("hint", "exclude"):
            text = raw.get(field, "")
            if not isinstance(text, str) or len(text) > 240:
                raise ValueError("说明及排除条件各限 240 字")
            label[field] = text.strip()
        labels.append(label)
    return dict(model=model, labels=labels)


def read(row):
    data = json.loads(row["settings"])
    for label in data["labels"]:
        label.update(search=label["path"] is None)
    return dict(id=row["id"], name=row["name"], revision=row["revision"], **data)


def all_schemes(db):
    return [read(r) for r in db.execute("SELECT * FROM schemes ORDER BY id")]


def load(db, key):
    row = db.execute("SELECT * FROM schemes WHERE id=?", (key,)).fetchone()
    if not row:
        raise ValueError("方案不存在，请刷新")
    return read(row)


def change(db, data):
    key = data.get("id")
    if key is not None and load(db, key)["revision"] != data.get("revision"):
        raise ValueError("方案已修改，请重新加载")
    with db:
        if data.get("delete") is True:
            db.execute("DELETE FROM schemes WHERE id=?", (key,))
            db.execute("UPDATE review_settings SET revision=revision+1")
            return
        settings = normalize(data)
        name = review.tag_name(data.get("name"))
        if db.execute("SELECT 1 FROM schemes WHERE name=? AND id IS NOT ?", (name, key)).fetchone():
            raise ValueError("方案名称重复")
        # Validate existing names (including role restrictions) without publishing
        # draft-only categories to the whole library. freeze resolves new IDs.
        known = {n.casefold() for n in review.catalog(db).values()}
        for label in settings["labels"]:
            if label["name"].casefold() in known:
                review.resolve_tags(db, [label["name"]], uuid4().hex)
        if key is None:
            key = db.execute("INSERT INTO schemes(name,revision,settings) VALUES(?,1,?)",
                             (name, dump(settings))).lastrowid
        else:
            db.execute("UPDATE schemes SET name=?,revision=revision+1,settings=? WHERE id=?",
                       (name, dump(settings), key))
        db.execute("UPDATE review_settings SET revision=revision+1")
    return load(db, key)


def freeze(db, key):
    scheme = load(db, key)
    if not scheme["labels"]:
        raise ValueError("请先选择标签")
    for label in scheme["labels"]:
        label["id"], = review.resolve_tags(db, [label["name"]], uuid4().hex)
    return scheme


def recommend(labels, selected):
    return next((t for t in labels if t["path"] and t["name"] in selected), None)


def publish(db, run, version, scheme, evidence):
    target = recommend(scheme["labels"], evidence["matches"])
    db.execute("INSERT INTO suggestions VALUES(?,?,?,?)",
               (run, version, dump(evidence), target and target["path"]))
    db.execute("""INSERT INTO decisions(version,run,state,stamp) VALUES(?,?,?,?)
        ON CONFLICT(version) DO UPDATE SET run=excluded.run,state=excluded.state,stamp=excluded.stamp,
        selected='[]',destination=NULL,target=NULL,additions='[]' WHERE decisions.state!='confirmed'""",
               (version, run, "failed" if evidence.get("error") else "pending", uuid4().hex))


def import_history(db, key, task):
    """An explicit, idempotent suggestion import. Never changes a manual vote."""
    with db:
        scheme = freeze(db, key)
        rows = db.execute("""SELECT f.version,c.label FROM gallery_files f
              JOIN review_state r USING(version) JOIN categories c ON c.code=r.category
              LEFT JOIN decisions d USING(version)
              WHERE r.confirmed=1 AND f.last_task=? AND d.version IS NULL
              AND f.status='confirmed'""", (task,)).fetchall()
        if not rows:
            return 0
        run = db.execute("""INSERT INTO ai_runs(task,config,state,finished)
            VALUES(?,?,'done',CURRENT_TIMESTAMP)""", (task, dump(dict(scheme=scheme, history=True)))).lastrowid
        names = {t["name"] for t in scheme["labels"]}
        for version, name in rows:
            db.execute("INSERT INTO ai_items VALUES(?,?,'pending',NULL)", (run, version))
            publish(db, run, version, scheme, dict(matches=[name] if name in names else [],
                    extras=[], history=name, low=True, conflict=False))
        db.execute("UPDATE review_settings SET revision=revision+1")
    return len(rows)
