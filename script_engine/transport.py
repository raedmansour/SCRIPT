"""Bounded, cancellable HTTP JSON transport. No redirect or implicit proxy routing."""
from __future__ import annotations
import http.client
from dataclasses import dataclass,field
from queue import Queue,Empty
from threading import Thread,Event,Lock
from time import monotonic
import socket
import ssl
from urllib.parse import urlsplit
from typing import Protocol

from .errors import Cancellation,EngineError,ErrorCode


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str = field(repr=False)
    headers: dict[str,str] = field(repr=False)
    body: bytes | None = field(default=None,repr=False)
    timeout: float = 30.


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict[str,str] = field(repr=False)
    body: bytes = field(repr=False)


class Transport(Protocol):
    def send(self,request: HttpRequest,cancellation: Cancellation) -> HttpResponse: ...


class HttpTransport:
    """The caller's deadline bounds waiting, including by interrupting active sockets.

    A remote server may continue processing after local cancellation. Accounting
    therefore treats dispatched-timeout and cancellation charges as uncertain.
    """
    def __init__(self,max_response_bytes=4_000_000,*,connector=None):
        self.max_response_bytes=max_response_bytes;self.connector=connector

    def send(self,request,cancellation):
        cancellation.check();parsed=urlsplit(request.url);deadline=monotonic()+request.timeout
        if parsed.scheme not in ('https','http') or not parsed.hostname:
            raise EngineError(ErrorCode.CONFIGURATION,'Invalid provider transport endpoint.')
        queue=Queue(maxsize=1);stopped=Event();lock=Lock();state={'connection':None,'dispatched':False}
        def worker():
            connection=None
            try:
                if parsed.scheme=='https':connection=http.client.HTTPSConnection(parsed.hostname,parsed.port,timeout=request.timeout,context=ssl.create_default_context())
                else:connection=http.client.HTTPConnection(parsed.hostname,parsed.port,timeout=request.timeout)
                if self.connector is not None:connection._create_connection=self.connector
                with lock:state['connection']=connection
                if stopped.is_set():return
                connection.connect()
                with lock:
                    if stopped.is_set():return
                    state['dispatched']=True
                path=parsed.path or '/'
                if parsed.query:path+='?'+parsed.query
                connection.request(request.method,path,body=request.body,headers=request.headers)
                response=connection.getresponse();size=0;chunks=[]
                while not stopped.is_set():
                    chunk=response.read(min(65536,self.max_response_bytes+1-size))
                    if not chunk:break
                    chunks.append(chunk);size+=len(chunk)
                    if size>self.max_response_bytes:raise EngineError(ErrorCode.INVALID_RESPONSE,'Provider response exceeded size limit.',uncertain_charge=True)
                if not stopped.is_set():queue.put(HttpResponse(response.status,{k.lower():v for k,v in response.getheaders()},b''.join(chunks)))
            except EngineError as exc:queue.put(exc)
            except (TimeoutError,socket.timeout):queue.put(EngineError(ErrorCode.TIMEOUT,'Provider request timed out.',retryable=True,uncertain_charge=state['dispatched']))
            except (OSError,http.client.HTTPException,ValueError):queue.put(EngineError(ErrorCode.CONNECTION,'Provider connection failed.',retryable=True,uncertain_charge=state['dispatched']))
            finally:
                if connection:connection.close()
        Thread(target=worker,daemon=True).start()
        while True:
            remaining=deadline-monotonic()
            if cancellation.cancelled or remaining<=0:
                stopped.set()
                with lock:connection=state['connection'];dispatched=state['dispatched']
                if connection and connection.sock:
                    try:connection.sock.shutdown(socket.SHUT_RDWR)
                    except OSError:pass
                code=ErrorCode.CANCELLED if cancellation.cancelled else ErrorCode.TIMEOUT
                raise EngineError(code,'Processing cancelled.' if cancellation.cancelled else 'Provider request timed out.',retryable=code==ErrorCode.TIMEOUT,uncertain_charge=dispatched)
            try:result=queue.get(timeout=min(remaining,.05))
            except Empty:continue
            if isinstance(result,EngineError):raise result
            # Return a completed response to the caller so its accounting is retained
            # even if cancellation arrives at the response boundary.
            return result
