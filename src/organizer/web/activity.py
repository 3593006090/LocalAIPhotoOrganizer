"""Bounded, session-only status stream shared by gallery and task windows."""
from collections import deque
from datetime import datetime
from threading import Lock


class Activity:
    def __init__(self):
        self.lock=Lock()
        self.entries=deque(maxlen=300)
        self.sequence=0
        self.finished=0
        self.kind="系统"
        self.publish("本地运行",False)

    def publish(self,message,busy=True,kind=None):
        with self.lock:
            if kind:
                self.kind=kind
            self.sequence+=1
            if not busy:
                self.finished=self.sequence
            self.status=dict(busy=busy,message=message,kind=self.kind,finished=self.finished)
            self.entries.append(dict(id=self.sequence,time=datetime.now().strftime("%H:%M:%S"),
                                     kind=self.kind,message=message))

    def snapshot(self,after):
        if type(after)!=int or after<0:
            raise ValueError("日志序号无效")
        with self.lock:
            return dict(self.status,entries=[e for e in self.entries if e["id"]>after])
