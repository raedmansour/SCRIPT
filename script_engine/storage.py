"""Private batch cache, concurrent duplicate prevention, and no-overwrite output."""
from __future__ import annotations
from dataclasses import dataclass,field
from hashlib import sha256
from pathlib import Path
from threading import RLock
from typing import Protocol
import json
import os
import re
import tempfile

from .errors import EngineError,ErrorCode,Cancellation
from .subtitles import Cue,Subtitle,serialize


def fingerprint(value) -> str:
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf8')).hexdigest()


class BatchCache(Protocol):
    def get(self,key: str) -> dict[str,str]|None: ...
    def put(self,key: str,value: dict[str,str]) -> None: ...


class MemoryBatchCache:
    def __init__(self):self._lock=RLock();self._entries={}
    def get(self,key):
        with self._lock:return dict(self._entries[key]) if key in self._entries else None
    def put(self,key,value):
        with self._lock:self._entries[key]=dict(value)


class FileBatchCache:
    """Optional private, engine-controlled cache directory; never store credentials."""
    def __init__(self,directory: Path):
        self.directory=Path(directory).resolve(strict=True)
        if not self.directory.is_dir():raise EngineError(ErrorCode.CONFIGURATION,'Batch cache requires an existing private directory.')
        self._lock=RLock()
    def _path(self,key):
        if not re.fullmatch(r'[a-f0-9]{64}',key):raise EngineError(ErrorCode.CONFIGURATION,'Invalid cache fingerprint.')
        return self.directory/(key+'.json')
    def get(self,key):
        path=self._path(key)
        with self._lock:
            try:
                if path.is_symlink() or path.stat().st_size>4_000_000:return None
                body=json.loads(path.read_text(encoding='utf8'))
                value=body['value']
                if body['key']!=key or body['checksum']!=fingerprint(value) or not isinstance(value,dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in value.items()):return None
                return value
            except (OSError,ValueError,KeyError,TypeError):return None
    def put(self,key,value):
        path=self._path(key);data=json.dumps({'key':key,'value':value,'checksum':fingerprint(value)},ensure_ascii=False).encode('utf8')
        with self._lock:
            # Cache entries are replaceable after validating; this is not an output subtitle.
            temp=None
            try:
                with tempfile.NamedTemporaryFile(dir=self.directory,prefix='.script-cache-',delete=False) as f:
                    temp=Path(f.name);f.write(data);f.flush();os.fsync(f.fileno())
                os.replace(temp,path)
            except OSError:raise EngineError(ErrorCode.OUTPUT,'Could not save the private batch cache.') from None
            finally:
                if temp and temp.exists():temp.unlink(missing_ok=True)


class JobRegistry:
    """Shared in-process claim table. Durable equivalents can be provided by Stage 02."""
    def __init__(self):self._lock=RLock();self._running={};self._completed={};self._job_keys={};self._finished_jobs=set()
    def claim(self,key,job_id,reprocess):
        with self._lock:
            if key in self._running or job_id in self._running.values() or job_id in self._finished_jobs or (job_id in self._job_keys and self._job_keys[job_id]!=key) or (key in self._completed and not reprocess):
                raise EngineError(ErrorCode.DUPLICATE,'Matching work is already running or completed.')
            self._running[key]=job_id;self._job_keys[job_id]=key
    def finish(self,key,job_id,path=None):
        with self._lock:
            if self._running.get(key)!=job_id:raise ValueError('Job claim does not belong to this job.')
            self._running.pop(key)
            if path is not None:self._completed[key]=path;self._finished_jobs.add(job_id)


_RESERVED={'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}


def _publish_no_replace(source: Path,destination: Path):
    # Windows rename fails if the destination already exists. POSIX rename can
    # replace a file, so use exclusive hard-link creation on the same filesystem.
    if os.name=='nt':os.rename(source,destination)
    else:os.link(source,destination)


def output_name(source: Path,suffix: str,version: int=1) -> str:
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,31}',suffix) or version<1:
        raise EngineError(ErrorCode.OUTPUT,'Unsafe output suffix or revision.')
    base=re.sub(r'\.ar(?:\.(?:hi|sdh|forced|custom(?:\.\d+)?|(?:(?:sdh|default)\.)*script-embedded-[a-f0-9]{16}-\d+))?$', '',source.stem,flags=re.I)
    base=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',base).strip(' .') or 'subtitle'
    if base.split('.')[0].upper() in _RESERVED:base='_'+base
    # Limit encoded filename length on Windows and common Linux filesystems.
    tail=f'.ar.{suffix}'+('' if version==1 else f'.{version}')+'.srt'
    if len((base+tail).encode('utf8'))>230:
        digest=sha256(base.encode('utf8')).hexdigest()[:10]
        base=base.encode('utf8')[:230-len(tail.encode('utf8'))-11].decode('utf8','ignore').rstrip(' .')+'-'+digest
    return base+tail


@dataclass(frozen=True)
class OutputReceipt:
    path: Path
    sha256: str
    cue_count: int
    input_fingerprint: str


class OutputDirectory:
    def __init__(self,directory: Path):
        try:self.directory=Path(directory).resolve(strict=True)
        except OSError:raise EngineError(ErrorCode.OUTPUT,'Output directory must already exist.') from None
        if not self.directory.is_dir():raise EngineError(ErrorCode.OUTPUT,'Output location must be a directory.')

    def check_available(self,arabic: Subtitle,suffix,reprocess):
        if arabic.path is None:raise EngineError(ErrorCode.OUTPUT,'Expected a filesystem source subtitle.')
        name=output_name(arabic.path,suffix)
        if os.path.lexists(self.directory/name) and not reprocess:raise EngineError(ErrorCode.DUPLICATE,'An enhanced subtitle already exists; reprocessing must be authorized.')

    def before_publish(self,temp,dest,receipt,arabic,english):
        """Optional durable intent hook before the exclusive filesystem operation."""

    def publication_collision(self):
        """Optional durable intent hook on a failed exclusive publication."""

    def publish(self,cues: tuple[Cue,...],arabic: Subtitle,english: Subtitle,suffix,key,reprocess,cancellation: Cancellation):
        self.check_available(arabic,suffix,reprocess);data=serialize(cues);temp=None
        try:
            for source in (arabic,english):
                if source.path is None:raise EngineError(ErrorCode.OUTPUT,'Source subtitle is unavailable.')
                with source.path.open('rb') as f:current=f.read(10_000_001)
                if sha256(current).hexdigest()!=source.sha256:
                    raise EngineError(ErrorCode.OUTPUT,'Source subtitles changed during processing.')
            cancellation.check()
            with tempfile.NamedTemporaryFile(dir=self.directory,prefix='.script-output-',delete=False) as f:
                temp=Path(f.name);f.write(data);f.flush();os.fsync(f.fileno())
            # Atomic same-directory no-replace publication, including race handling.
            version=1
            while version<=10000:
                dest=self.directory/output_name(arabic.path,suffix,version)
                if dest in (arabic.path,english.path):raise EngineError(ErrorCode.OUTPUT,'Output would refer to an original subtitle.')
                if os.path.lexists(dest):
                    if not reprocess:raise EngineError(ErrorCode.DUPLICATE,'An enhanced subtitle already exists.')
                    version+=1;continue
                cancellation.check()
                receipt=OutputReceipt(dest,sha256(data).hexdigest(),len(cues),key)
                self.before_publish(temp,dest,receipt,arabic,english)
                try:_publish_no_replace(temp,dest)
                except FileExistsError:
                    self.publication_collision()
                    if not reprocess:raise EngineError(ErrorCode.DUPLICATE,'An enhanced subtitle was published concurrently.') from None
                    version+=1;continue
                if os.name!='nt':
                    descriptor=os.open(self.directory,os.O_RDONLY)
                    try:os.fsync(descriptor)
                    finally:os.close(descriptor)
                return receipt
            raise EngineError(ErrorCode.OUTPUT,'Output revision limit exceeded.')
        except OSError:raise EngineError(ErrorCode.OUTPUT,'Atomic no-overwrite subtitle publication failed.') from None
        finally:
            if temp is not None:
                try:temp.unlink(missing_ok=True)
                except OSError:pass
