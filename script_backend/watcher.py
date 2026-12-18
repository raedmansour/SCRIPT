"""Native Watchdog events with a bounded, coalesced hint queue."""
from pathlib import Path
from threading import Lock
from queue import Full
from time import monotonic,time
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer
from watchdog.observers.api import EventQueue
from .discovery import normalized
from .media_client import safe_local
from .media_subtitles import MEDIA_EXTENSIONS

VIDEO=MEDIA_EXTENSIONS
EVENT_LIMIT=2048


class ChangeBuffer:
    def __init__(self,wake):
        self.wake=wake
        self.lock=Lock()
        self.pending={}
        self.recent={}
        self.overflow=False
        self.received=0
        self.coalesced=0
        self.dropped=0

    def mark_overflow(self):
        with self.lock:
            self.overflow=True
            self.dropped+=1
        self.wake.set()

    def push(self,path,*,directory=False):
        path=Path(path)
        if not directory and path.suffix.lower() not in VIDEO|{'.srt'}:
            return
        parent=normalized(path if directory else path.parent)
        with self.lock:
            self.received+=1
            if parent in self.pending:
                self.coalesced+=1
            elif len(self.pending)>=EVENT_LIMIT:
                self.dropped+=1
                self.overflow=True
                self.wake.set()
                return
            current=self.pending.setdefault(parent,{'first':monotonic(),'last':monotonic(),'names':set(),'event_at':time(),'directory':False})
            current['last']=monotonic()
            current['event_at']=time()
            current['directory']|=directory
            if len(current['names'])<100 and not directory:
                current['names'].add(path.name)
            elif not directory:
                self.overflow=True
                self.dropped+=1
        self.wake.set()

    def drain(self,quiet,*,force=False):
        with self.lock:
            clock=monotonic()
            keys=[key for key,item in self.pending.items() if force or clock-item['last']>=quiet or clock-item['first']>=max(quiet*4,10)]
            output={}
            for key in keys:
                item=self.pending.pop(key)
                public={'names':sorted(item['names']),'event_at':item['event_at'],'directory':item['directory']}
                output[key]=public
                self.recent[key]=public
            cutoff=time()-300
            self.recent={key:item for key,item in self.recent.items() if item['event_at']>=cutoff}
            while len(self.recent)>EVENT_LIMIT:
                self.recent.pop(next(iter(self.recent)))
            overflow=self.overflow
            self.overflow=False
            return output,overflow

    def evidence(self):
        with self.lock:
            cutoff=time()-300
            return {key:dict(item) for key,item in self.recent.items() if item['event_at']>=cutoff}

    def next_delay(self,quiet):
        with self.lock:
            if self.overflow:
                return 0
            if not self.pending:
                return 60
            return max(0,min(item['last']+quiet-monotonic() for item in self.pending.values()))

    def stats(self):
        with self.lock:
            return {'events_received':self.received,'events_coalesced':self.coalesced,'events_dropped':self.dropped,'pending_directories':len(self.pending)}


class BoundedQueue(EventQueue):
    """Watchdog's dispatch queue, bounded without blocking OS emitter threads."""
    def __init__(self,buffer):
        super().__init__(maxsize=4096)
        self.buffer=buffer

    def put(self,item,block=True,timeout=None):
        try:
            super().put(item,block=False)
        except Full:
            self.buffer.mark_overflow()


class Handler(FileSystemEventHandler):
    def __init__(self,buffer):
        self.buffer=buffer

    def on_any_event(self,event):
        if event.event_type not in ('created','modified','deleted','moved'):
            return
        if event.is_directory and event.event_type=='modified':
            return
        self.buffer.push(event.src_path,directory=event.is_directory)
        if event.event_type=='moved' and event.dest_path:
            self.buffer.push(event.dest_path,directory=event.is_directory)


class NativeWatcher:
    def __init__(self,roots,buffer):
        self.roots=roots
        self.buffer=buffer
        self.observer=None
        self.status='disabled'

    def start(self):
        if self.observer is not None:
            return
        if not self.roots:
            self.status='no-roots'
            return
        observer=Observer()
        # Watchdog 6.0.0 creates emitters from this event queue.
        observer._event_queue=BoundedQueue(self.buffer)
        handler=Handler(self.buffer)
        scheduled=[]
        try:
            for root in sorted(self.roots,key=lambda p:len(p.parts)):
                root=safe_local(root,self.roots,directory=True)
                if any(root.is_relative_to(prior) for prior in scheduled):
                    continue
                observer.schedule(handler,str(root),recursive=True)
                scheduled.append(root)
            observer.start()
            self.observer=observer
            self.status='native'
        except Exception:
            if observer.is_alive():
                observer.stop()
                observer.join()
            else:
                observer.unschedule_all()
            self.status='fallback'

    def healthy(self):
        return self.observer is not None and self.observer.is_alive() and all(emitter.is_alive() for emitter in self.observer.emitters)

    def close(self):
        if self.observer:
            self.observer.stop()
            self.observer.join()
            self.observer=None
        self.status='disabled'
