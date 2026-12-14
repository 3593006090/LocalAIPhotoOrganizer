"""Test-only egress guard and local inference timings."""
import os
import sys
import time
import threading
import psutil

os.environ.update(HF_HUB_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",TRANSFORMERS_OFFLINE="1")
blocked=[]


def guard(event,args):
    if event in ("socket.connect","socket.sendto","socket.getaddrinfo"):
        addr=args[0] if event=="socket.getaddrinfo" else args[1]
        host=addr[0] if isinstance(addr,tuple) else addr
        if host not in ("127.0.0.1","localhost","::1",None):
            blocked.append(event)
            raise OSError("offline test")


sys.addaudithook(guard)


class Monitor:
    def __init__(self,model):
        self.first=self.second=0.
        self.samples=[]
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self.sample,daemon=True)
        self.original=model.infer
        model.infer=self.timed

    def timed(self,frames,vl,device):
        start=time.monotonic()
        result=self.original(frames,vl,device)
        if vl:
            self.second+=time.monotonic()-start
        else:
            self.first+=time.monotonic()-start
        return result

    def sample(self):
        p=psutil.Process()
        p.cpu_percent()
        while not self.stop.wait(.25):
            self.samples.append((p.cpu_percent()/psutil.cpu_count(),p.memory_info().rss/2**20))

    def __enter__(self):
        self.thread.start()

    def __exit__(self,*args):
        self.stop.set()
        self.thread.join()
        if self.samples:
            cpu,mem=zip(*self.samples)
            print("predict seconds incl load",round(self.first,2),round(self.second,2),
                  "CPU avg %",round(sum(cpu)/len(cpu),2),"RSS max MiB",round(max(mem)),
                  "blocked",len(blocked),flush=True)

