"""Per-server JPEG cache. Only reuse after verifying current access and file content."""
from collections import OrderedDict
import threading

from .. import storage
from ..ai import frames
from . import queries


class Previews:
    # Two full 100-image pages, with the same worst-case byte budget as 96 x 256 KiB.
    max_bytes=24*1024*1024
    max_items=200

    def __init__(self,folder):
        self.folder=folder
        self.slots=threading.BoundedSemaphore(2)
        self.lock=threading.Lock()
        self.cache=OrderedDict()
        self.cached_bytes=0

    def get(self,version,expected=None,*,large=False,staged=False):
        with self.slots:
            with storage.reader(self.folder) as db:
                row=queries.preview_source(db,version,staged=staged)
            if expected is not None and row["sha256"]!=expected:
                raise ValueError("图片内容已变更，请刷新图库")
            payload=frames.snapshot(row)
            if large:
                # The review window holds only its neighbours, separate from thumbnails.
                return queries.render_preview(row,payload,edge=1440)
            key=(row["sha256"],row["format"],row["preview"])
            with self.lock:
                if key in self.cache:
                    self.cache.move_to_end(key)
                    return self.cache[key]
            jpeg=queries.render_preview(row,payload)
            if len(jpeg)<=256*1024:
                with self.lock:
                    if key not in self.cache:
                        self.cache[key]=jpeg
                        self.cached_bytes+=len(jpeg)
                    while len(self.cache)>self.max_items or self.cached_bytes>self.max_bytes:
                        self.cached_bytes-=len(self.cache.popitem(last=False)[1])
            return jpeg
