"""Target checks for v2 archives and already staged v1 transfers."""
import json

from .. import scan
from ..web import review
from .winfiles import safe


def archive_route(db,version):
    row=db.execute("""SELECT d.destination path,d.stamp,d.target id,n.name,d.run
        FROM decisions d JOIN names n ON n.id=d.target
        JOIN manual_tags m ON m.tag=d.target AND m.version=d.version AND m.present=1
        WHERE d.version=? AND d.state='confirmed'
        AND EXISTS (SELECT 1 FROM json_each(d.selected) WHERE value=n.name)
        UNION ALL
        SELECT '识别失败',stamp,NULL,'识别失败',run FROM decisions
        WHERE version=? AND state='failed'""",(version,version)).fetchone()
    return dict(row) if row else None


def validate(db,row,route,dst):
    expected=archive_route(db,row["version"])
    if not expected or row["status"] not in ("pending","confirmed") or not route or any(
            route.get(k)!=v for k,v in expected.items()):
        raise ValueError("归档标签或确认目标已变化，请撤回副本后重新整理")
    target=safe(json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0])["target"])
    base=safe(route["base"])
    if (target!=safe(route["root"]) or safe(target/route["path"])!=dst.parent
            or not dst.is_relative_to(base) or scan.identity(base.stat())!=route["identity"]):
        raise ValueError("结果目录身份发生变化")
    if "folderIdentity" in route and scan.identity(dst.parent.stat())!=route["folderIdentity"]:
        raise ValueError("结果子目录发生变化")


def metadata(db, batch):
    rows = db.execute("""SELECT e.op,e.detail FROM operation_events e
        JOIN operations o ON e.op=o.id WHERE o.batch=? AND e.state IN ('planned','verified') ORDER BY e.seq""", (batch,))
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
