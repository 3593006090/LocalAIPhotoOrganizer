"""Preview-bound local file operations."""

# f is the current files row. A restore can reuse IDs, so match path and digest too.
IN_TRASH = """EXISTS(SELECT 1 FROM operations o
    WHERE o.version=f.version AND o.image=f.image AND o.kind='trash'
    AND o.state IN ('registered','done') AND o.dst=f.path AND o.digest=f.sha256)"""
