"""Per-server JPEG cache. Only reuse after verifying current access and file content."""
from collections import OrderedDict
import threading

from .. import storage
from ..ai import frames
from . import queries


class Previews:
    def __init__(self,folder):
        self.folder=folder
        self.slots=threading.BoundedSemaphore(2)
        self.lock=threading.Lock()
        self.cache=OrderedDict()

    def get(self,version,expected=None):
        with self.slots:
            with storage.reader(self.folder) as db:
                row=queries.preview_source(db,version)
            if expected is not None and row["sha256"]!=expected:
                raise ValueError("图片内容已变更，请刷新图库")
            payload=frames.snapshot(row)
            key=(row["sha256"],row["format"],row["preview"])
            with self.lock:
                if key in self.cache:
                    self.cache.move_to_end(key)
                    return self.cache[key]
            jpeg=queries.render_preview(row,payload)
            if len(jpeg)<=256*1024:
                with self.lock:
                    self.cache[key]=jpeg
                    if len(self.cache)>96:
                        self.cache.popitem(last=False)
            return jpeg
