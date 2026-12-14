"""Match observations to durable image IDs without merging ambiguous copies."""
from pathlib import Path


def matches(row, path, signature):
    fields = ("identity", "size", "mtime_ns", "ctime_ns")
    return row["path"] == str(path) and signature == tuple(row[c] for c in fields)


def retire(db, task, row, event):
    db.execute("UPDATE files SET state='missing',last_task=? WHERE image=?", (task,row["image"]))
    db.execute("INSERT INTO path_history VALUES(?,?,?,?)", (row["image"],task,row["path"],event))


def match_file(db, old, path, sig, digest, scope, local):
    identity, _, _, born = sig
    if old and old["identity"] == identity and old["ctime_ns"] == born:
        return old, None
    candidates = db.execute("""SELECT * FROM files WHERE identity=? AND sha256=?
                               AND ctime_ns=? LIMIT 2""", (identity,digest,born)).fetchall()
    if len(candidates) != 1 or path.stat().st_nlink != 1 or identity.endswith(":0"):
        return None, None
    candidate = candidates[0]
    previous = Path(candidate["path"])
    if not scope(previous):
        return None, None
    if path == previous:
        return candidate, "restored"
    try:
        info = local(previous).lstat()
        if f"{info.st_dev}:{info.st_ino}" == identity:
            return None, None
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        return None, None
    return candidate, "moved"
