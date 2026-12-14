"""Only decode in workers. Bound submitted work to this batch and the next."""
from concurrent.futures import ThreadPoolExecutor
from itertools import batched

from . import frames


def prepare(row, cached):
    if cached:
        frames.snapshot(row)  # Discard full file bytes before returning the future.
        return None
    return frames.read(row)


def batches(items, size):
    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="tag-reader")
    try:
        pending = []
        for group in batched(items, size):
            following = [(row, prev, pool.submit(prepare, row, bool(prev)))
                         for row, prev in group]
            if pending:
                yield pending
            pending = following
        if pending:
            yield pending
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
