"""Live, read-only recommendations from explicit human decisions."""
from collections import defaultdict
from itertools import batched
import json

from ..search import vectors
from . import review


# Only use the current version of visible files. Neither AI predictions nor
# role memberships count as votes. Same-content copies share one vote.
SOURCES = """ FROM gallery_files WHERE version IN (
    SELECT version FROM review_state WHERE confirmed=1
    UNION SELECT version FROM manual_tags)
    AND status IN ('confirmed','pending') AND version!=?"""
MIN_SIMILARITY = 0.95
MIN_EXAMPLES = 3


def neighbors(db, target):
    version = target["version"]
    exact = db.execute("SELECT version"+SOURCES+" AND sha256=?", (version, target["sha256"]))
    yield from (v for v, in exact)
    reasons = json.loads(target["evidence"] or "{}").get("reasons", [])
    if "存在无细节画面" in reasons or "动画帧冲突" in reasons:
        return
    if not db.execute("SELECT 1 FROM features WHERE version=? AND encoder=?",
                      (version, vectors.ENCODER)).fetchone():
        return
    try:
        ranked = vectors.rank(db, SOURCES+" AND sha256!=?", (version, target["sha256"]), "", version,
                              minimum=MIN_SIMILARITY)
    except ValueError:
        return  # A missing or invalid vector must not block exact matches.
    yield from (other for other, _ in ranked)


def recommendations(db, version):
    target = review.item(db, version)
    if target["status"] not in ("pending", "confirmed"):
        return []
    votes = defaultdict(lambda: defaultdict(set))
    for ids in batched(neighbors(db, target), 400):
        params = ",".join("?" for _ in ids)
        rows = db.execute(f"""SELECT f.sha256, f.status, f.manual_category, m.tag, m.present
            FROM gallery_files f LEFT JOIN manual_tags m ON m.version=f.version
            WHERE f.version IN ({params})""", ids)
        for digest, status, category, tag, present in rows:
            if status == "confirmed" and category:
                votes[None][digest].add(category)
            if tag is not None:
                votes[tag][digest].add(present)
    if not votes:
        return []
    current = {t["id"] for t in review.tags(db, version)}
    protected = {t for t, in db.execute("SELECT tag FROM manual_tags WHERE version=?", (version,))}
    protected.update(t for t, in db.execute("SELECT tag FROM oc_groups WHERE tag IS NOT NULL"))
    names = review.catalog(db)
    result = []
    for tag, samples in votes.items():
        exact = target["sha256"] in samples
        if not exact and len(samples) < MIN_EXAMPLES:
            continue
        # Exact evidence wins for this field only. Never break conflicting
        # labels by file count, recency, or model score.
        values = samples[target["sha256"]] if exact else set().union(*samples.values())
        if len(values) != 1:
            continue
        value, = values
        basis = dict(exact=exact, count=1 if exact else len(samples))
        if tag is None:
            if target["manual_category"] is None:
                result.append(dict(action="class", category=value, **basis))
        elif tag in names and tag not in protected and bool(value) != (tag in current):
            result.append(dict(action="add" if value else "remove", tag=tag, name=names[tag], **basis))
    return result
