"""Bounded, session-only status stream shared by gallery and task windows."""
from collections import deque
from datetime import datetime
from threading import Lock
from time import monotonic


class Activity:
    def __init__(self):
        self.lock=Lock()
        self.entries=deque(maxlen=300)
        self.sequence=0
        self.finished=0
        self.kind="系统"
        self.started=None
        self.publish("本地运行",False)

    def _append(self,kind,message):
        self.sequence+=1
        self.entries.append(dict(id=self.sequence,time=datetime.now().strftime("%H:%M:%S"),
                                 kind=kind,message=message))

    def note(self,kind,message):
        """One-off actions must not trigger job completion or refresh the gallery."""
        with self.lock:
            self._append(kind,message)
            if not self.status["busy"]:
                self.status=dict(self.status,kind=kind,message=message)

    def publish(self,message,busy=True,kind=None):
        with self.lock:
            if kind:
                self.kind=kind
            if busy and self.started is None:
                self.started=monotonic()
            self._append(self.kind,message)
            if not busy:
                self.finished=self.sequence
                self.started=None
            self.status=dict(busy=busy,message=message,kind=self.kind,finished=self.finished)

    def snapshot(self,after):
        if type(after)!=int or after<0:
            raise ValueError("日志序号无效")
        with self.lock:
            elapsed=int(monotonic()-self.started) if self.started is not None else None
            resources=""
            if self.status["busy"]:
                import psutil,sys
                resources=f"CPU {psutil.cpu_percent():.0f}% · 内存 {psutil.virtual_memory().percent:.0f}%"
                torch=sys.modules.get("torch")
                if torch and hasattr(torch,"cuda") and torch.cuda.is_initialized():
                    resources+=f" · 显存已分配 {torch.cuda.memory_allocated()/2**20:.0f} MiB"
            return dict(self.status,elapsed=elapsed,resources=resources,entries=[e for e in self.entries if e["id"]>after])
