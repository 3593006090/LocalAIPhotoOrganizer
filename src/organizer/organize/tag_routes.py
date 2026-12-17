"""Ordered tag rules. A move has one destination, a copy can have several."""
import json
from pathlib import Path

from .. import scan
from ..web import review
from .winfiles import safe


def rules(db, value):
    if not isinstance(value, dict) or not isinstance(value.get("tags"), list):
        raise ValueError("请设置标签整理规则")
    names = review.catalog(db)
    ordered = []
    seen = set()
    for option in value["tags"]:
        tag = option.get("id") if isinstance(option, dict) else None
        if type(tag) is not int or tag not in names or tag in seen:
            raise ValueError("标签已变化或重复，请重新选择")
        path = option.get("path", "")
        if not isinstance(path, str) or len(path) > 1024:
            raise ValueError("目标路径无效")
        seen.add(tag)
        ordered.append(dict(id=tag, name=names[tag], path=path.strip()))
    if not ordered and value.get("untagged") is not True:
        raise ValueError("请至少选择一个标签或未分类")
    return dict(tags=ordered, includeAI=value.get("includeAI") is True,
                untagged=value.get("untagged") is True)


def match(db, row, rules, action):
    if row["status"] not in ("pending", "confirmed"):
        return []
    tags = review.tags(db, row["version"])
    confirmed = row["status"] == "confirmed"
    if not tags and confirmed and rules["untagged"]:
        return [dict(id=None, name="未分类", path="未分类", manual=False)]
    active = {t["id"] for t in tags}
    manual = {t["id"] for t in tags if t["manual"]}
    result = []
    for rule in rules["tags"]:
        tag = rule["id"]
        if tag not in active or (tag not in manual and not (confirmed and rules["includeAI"])):
            continue
        path = rule["path"]
        if not path:
            path = rule["name"]
            if Path(path).name != path or "/" in path or "\\" in path or ":" in path:
                raise ValueError(f"标签“{path}”无法直接用作文件夹，请指定子目录")
        result.append(dict(rule, path=path, manual=tag in manual))
        if action == "move":
            break
    return result


def resolve(target, value, config, folder):
    """Relative paths are confined to target. External folders must already exist."""
    path = Path(value)
    if ".." in path.parts or not path.parts or value in (".", ".."):
        raise ValueError("请使用有效的子目录名，不能包含上级路径")
    if path.is_absolute():
        directory = safe(path)
    elif path.anchor:
        raise ValueError("请填写子目录或完整的本地目录路径")
    else:
        directory = safe(target / path)
    if directory.is_relative_to(target):
        if directory == target or directory.is_relative_to(target / "待删除"):
            raise ValueError("请选择整理目标下的独立子目录，不能使用待删除目录")
        anchor = directory
        while not anchor.exists():
            anchor = anchor.parent
            if not anchor.is_relative_to(target):
                raise ValueError("整理目标已断开")
        if not anchor.is_dir():
            raise ValueError(f"目录已被文件占用：{anchor}")
        return directory, anchor
    roots = [folder, target, *map(Path, config["roots"])]
    if (not directory.is_dir() or directory == Path(directory.anchor)
            or scan.within(directory, roots) or any(p.is_relative_to(directory) for p in roots)):
        raise ValueError("外部目录须已存在，且与来源、索引和整理目标互相独立")
    return directory, directory


def metadata(db, batch):
    rows = db.execute("""SELECT e.op,e.detail FROM operation_events e
        JOIN operations o ON e.op=o.id WHERE o.batch=? AND e.state='planned'""", (batch,))
    return {op: json.loads(detail) for op, detail in rows if detail}


def verify(db, row, route, dst):
    if not route or row["status"] not in ("confirmed", "pending"):
        raise ValueError("标签整理记录或图片状态已变化，不能继续移动")
    base = safe(route["base"])
    if not dst.is_relative_to(base) or scan.identity(base.stat()) != route["identity"]:
        raise ValueError("标签目标目录已变化，请重新核对")
    tags = review.tags(db, row["version"])
    if route["id"] is None:
        valid = not tags
    else:
        valid = any(t["id"] == route["id"] and t["name"] == route["name"]
                    and (t["manual"] or not route["manual"]) for t in tags)
    if not valid or (not route["manual"] and row["status"] != "confirmed"):
        raise ValueError("标签或审核状态已变化，请撤回副本后重新整理")
