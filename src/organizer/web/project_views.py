"""Read-only summaries and current annotations for unavailable source files."""
import json

from .. import scan
from ..organize import IN_TRASH


def summary(db, info):
    config = json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0] or "{}")
    roots = {path for path, in db.execute("SELECT DISTINCT path FROM roots")}
    roots.update(config.get("roots", []))
    sources = []
    for value in sorted(roots):
        try:
            available = scan.local(value).is_dir()
        except (ValueError, OSError):
            available = False
        sources.append(dict(path=value, available=available))
    indexed = db.execute("SELECT count(*) FROM files").fetchone()[0]
    phases = dict(db.execute(f"""SELECT coalesce(d.state,'pending'),count(*)
        FROM files f LEFT JOIN decisions d ON d.version=f.version
        WHERE f.state IN ('online','missing') AND f.version IS NOT NULL AND NOT {IN_TRASH}
          AND NOT EXISTS(SELECT 1 FROM excluded_images x WHERE x.image=f.image)
          AND NOT EXISTS(SELECT 1 FROM review_state h WHERE h.version=f.version AND h.ignored_task=f.last_task)
        GROUP BY coalesce(d.state,'pending')"""))
    last = db.execute("SELECT max(updated) FROM tasks").fetchone()[0]
    return dict(info, indexed=indexed, confirmed=phases.get("confirmed",0),
                pending=phases.get("pending",0), sources=sources,
                last=last, target=config.get("target"))


def unavailable(db, data):
    offset = max(0, int(data.get("offset", 0)))
    rows = db.execute(f"""SELECT f.name,f.version,d.destination,d.state,
               (SELECT json_group_array(n.name) FROM effective_tags t JOIN names n ON n.id=t.tag
                 WHERE t.version=f.version) AS tags
        FROM files f LEFT JOIN decisions d ON d.version=f.version
        WHERE f.state='missing' AND NOT {IN_TRASH}
          AND NOT EXISTS(SELECT 1 FROM excluded_images x WHERE x.image=f.image)
          AND NOT EXISTS(SELECT 1 FROM review_state h WHERE h.version=f.version AND h.ignored_task=f.last_task)
        ORDER BY f.image LIMIT 51 OFFSET ?""", (offset,)).fetchall()
    return dict(items=[dict(row, tags=json.loads(row["tags"])) for row in rows[:50]], more=len(rows)>50)
