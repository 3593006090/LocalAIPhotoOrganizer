"""Only decode in workers. Bound submitted work to this batch and the next."""
from concurrent.futures import ThreadPoolExecutor
from itertools import batched

from . import frames


def prepare(row, cached):
    if cached:
        frames.verify(row)
        return None
    return frames.read(row)


def batches(items, size, workers=2):
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="tag-reader")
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
