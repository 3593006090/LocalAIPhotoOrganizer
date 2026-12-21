"""Preview and reset current image annotations without altering source files."""
import hashlib
from uuid import uuid4

from ..organize import snapshots


def clear(db, folder, data):
    revision = db.execute("SELECT revision FROM review_settings").fetchone()[0]
    if data.get("revision") != revision:
        raise ValueError("图库已更新，请刷新后重新预览")

    db.execute("DROP TABLE IF EXISTS temp.clear_scope")
    db.execute("""CREATE TEMP TABLE clear_scope AS
        SELECT DISTINCT f.version,d.stamp,d.destination
        FROM gallery_files f LEFT JOIN decisions d USING(version)
        WHERE f.status!='trash' AND (
            d.destination IS NOT NULL OR d.selected!='[]' OR d.additions!='[]'
            OR EXISTS(SELECT 1 FROM suggestions s WHERE s.run=d.run AND s.version=f.version)
            OR f.version IN (SELECT version FROM base_tags WHERE tag IS NOT NULL)
        )""")
    count, confirmed = db.execute("SELECT count(*),count(destination) FROM clear_scope").fetchone()
    digest = hashlib.sha256(str(revision).encode())
    for version, stamp in db.execute("SELECT version,stamp FROM clear_scope ORDER BY version"):
        digest.update(f"|{version}:{stamp}".encode())
    if data.get("preview") is True:
        return dict(count=count, confirmed=confirmed, token=digest.hexdigest())
    if not count or data.get("confirm") != digest.hexdigest():
        raise ValueError("请先核对清除范围，重新预览后再确认")

    snapshots.save(db, folder, "清除全部标签前")
    with db:
        if not db.execute("UPDATE review_settings SET revision=revision+1 WHERE revision=?", (revision,)).rowcount:
            raise ValueError("图库已更新，请重新预览")
        db.execute("""INSERT INTO reviews(version,batch,action,before_json,after_json)
            SELECT version,?,'clear_tags',json_object('previous',coalesce(destination,'有标注')),
                   json_object('result','标签已清除') FROM clear_scope""", (uuid4().hex,))
        # Remove old votes so the next recognition can suggest the same labels.
        db.execute("DELETE FROM manual_tags WHERE version IN (SELECT version FROM clear_scope)")
        # Suppress only legacy AI positives exposed by removing manual overrides.
        db.execute("""INSERT OR REPLACE INTO manual_tags(version,tag,present)
            SELECT DISTINCT version,tag,0 FROM base_tags
            WHERE tag IS NOT NULL AND version IN (SELECT version FROM clear_scope)""")
        db.execute("""UPDATE review_state SET confirmed=0,category=NULL
            WHERE version IN (SELECT version FROM clear_scope)""")
        db.execute("""UPDATE decisions SET run=NULL,state='pending',selected='[]',destination=NULL,
            target=NULL,additions='[]',stamp=lower(hex(randomblob(16)))
            WHERE version IN (SELECT version FROM clear_scope)""")
    return dict(count=count, revision=revision+1)
