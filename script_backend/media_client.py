"""Read-only media service clients and safe cross-platform path mapping."""
from pathlib import Path, PureWindowsPath, PurePosixPath
from urllib.parse import urlsplit, urlencode
import ipaddress
import json
import socket
import stat

from script_engine.transport import HttpTransport, HttpRequest
from script_engine.errors import Cancellation, EngineError
from .security import local_address
from .service import fail


def endpoint(url, allowed=None):
    url = url.rstrip('/')
    try:
        p = urlsplit(url)
        _ = p.port
    except ValueError:
        fail('invalid_integration_url')
    if (p.scheme not in ('http','https') or not p.hostname
            or p.username or p.password or p.query or p.fragment or '%' in url
            or '\\' in url or '..' in p.path or any(ord(c)<33 for c in url)):
        fail('invalid_integration_url')
    if allowed is not None and url not in allowed:
        fail('unsafe_integration_endpoint')
    try:
        literal=ipaddress.ip_address(p.hostname)
    except ValueError:
        literal=None
    if literal is not None and not local_address(literal):
        fail('unsafe_integration_endpoint')
    return url


def integration_transport(url):
    base = urlsplit(url)
    def connect(address, timeout, source_address=None):
        if address != (base.hostname,base.port or (443 if base.scheme=='https' else 80)):
            fail('unsafe_integration_endpoint')
        answers = socket.getaddrinfo(*address,type=socket.SOCK_STREAM)
        if not answers or any(not local_address(ipaddress.ip_address(a[4][0])) for a in answers):
            fail('unsafe_integration_endpoint')
        for family, kind, proto, _, sockaddr in answers:
            sock = socket.socket(family,kind,proto)
            try:
                sock.settimeout(timeout)
                if source_address:
                    sock.bind(source_address)
                sock.connect(sockaddr)
                return sock
            except OSError:
                sock.close()
        raise OSError('Integration unavailable')
    return HttpTransport(max_response_bytes=16_000_000,connector=connect)


def remote_path(value):
    if not isinstance(value,str) or not value or any(ord(c)<32 for c in value):
        fail('unsafe_media_path')
    path = PureWindowsPath(value) if '\\' in value or (len(value)>1 and value[1]==':') else PurePosixPath(value)
    if not path.is_absolute() or '..' in path.parts or any(':' in p for p in path.parts[1:]):
        fail('unsafe_media_path')
    return path


def safe_local(path, roots, *, directory=False):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        fail('unsafe_media_path')
    if not any(path.is_relative_to(root.absolute()) for root in roots):
        fail('unsafe_media_path')
    try:
        for component in (path,*path.parents):
            info=component.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:
                fail('unsafe_media_path')
        path=path.resolve(strict=True)
        if not any(path.is_relative_to(root.resolve(strict=True)) and path.stat().st_dev==root.stat().st_dev for root in roots):
            fail('unsafe_media_path')
        if not (path.is_dir() if directory else path.is_file()):
            fail('media_unavailable')
        return path
    except OSError:
        fail('media_unavailable')


def mapped_candidate(value,mappings):
    path=remote_path(value)
    matches=[]
    for mapping in mappings:
        prefix=remote_path(mapping['source'])
        if type(prefix)==type(path) and path.is_relative_to(prefix):
            matches.append((len(prefix.parts),prefix,mapping['destination']))
    if not matches:
        candidate=Path(value)
        if not candidate.is_absolute():
            fail('path_mapping_required')
        return candidate
    _,prefix,dest=max(matches,key=lambda m:m[0])
    return Path(dest).joinpath(*path.relative_to(prefix).parts)


def map_path(value, mappings, roots):
    candidate=mapped_candidate(value,mappings)
    if not roots:
        fail('trusted_library_root_required')
    if not any(candidate.is_relative_to(root.absolute()) for root in roots):
        fail('trusted_library_root_required')
    return safe_local(candidate,roots)


class Client:
    def __init__(self,kind,url,key,transport,cancellation=None):
        self.kind,self.url,self.key,self.transport=kind,url,key,transport
        self.requests=0
        self.cancellation=cancellation or Cancellation()

    def get(self,path,params=None,*,missing_ok=False):
        url=self.url+path+('?' + urlencode(params,doseq=True) if params else '')
        for attempt in range(2):
            self.cancellation.check()
            self.requests+=1
            if self.requests>10000:
                fail('integration_request_limit')
            try:
                response=self.transport.send(HttpRequest('GET',url,{'X-Api-Key':self.key,'Accept':'application/json'},timeout=15),self.cancellation)
            except EngineError as exc:
                if attempt==0 and str(exc.code) in ('timeout','connection'):
                    continue
                raise
            if response.status in (401,403):
                fail('integration_authentication')
            if response.status==404 and missing_ok:
                return None
            if response.status in (502,503,504) and attempt==0:
                continue
            if response.status in (502,503,504):
                fail('integration_unavailable')
            if response.status!=200:
                fail('integration_http_error')
            try:
                value=json.loads(response.body)
                def contains_secret(item):
                    if isinstance(item,str): return self.key in item
                    if isinstance(item,list): return any(contains_secret(v) for v in item)
                    if isinstance(item,dict): return any(contains_secret(k) or contains_secret(v) for k,v in item.items())
                    return False
                if contains_secret(value):
                    fail('integration_sensitive_response')
                return value
            except (ValueError,UnicodeError):
                fail('integration_invalid_response')
        fail('integration_unavailable')

    def poster(self,external_id):
        # Only the service's fixed, size-limited cached poster endpoint is used.
        if self.kind not in ('sonarr','radarr') or type(external_id)!=int or external_id<=0:
            fail('not_found')
        response=self.transport.send(HttpRequest('GET',self.url+f'/api/v3/mediacover/{external_id}/poster-250.jpg',{'X-Api-Key':self.key,'Accept':'image/jpeg'},timeout=10),self.cancellation)
        if response.status!=200 or response.headers.get('content-type','').split(';')[0].lower()!='image/jpeg':
            fail('not_found')
        if not response.body.startswith(b'\xff\xd8') or not response.body.endswith(b'\xff\xd9') or len(response.body)>256_000 or self.key.encode() in response.body:
            fail('integration_invalid_response')
        return response.body

    def rows(self,path,params=None):
        data=self.get(path,params)
        if not isinstance(data,list) or any(not isinstance(row,dict) for row in data) or len(data)>100000:
            fail('integration_invalid_response')
        return data

    def status(self):
        data=self.get('/api/system/status' if self.kind=='bazarr' else '/api/v3/system/status')
        if not isinstance(data,dict):
            fail('integration_invalid_response')
        if self.kind=='bazarr':
            source=data.get('data',data)
            if not isinstance(source,dict) or 'bazarr_version' not in source:
                fail('integration_identity_mismatch')
            version=source['bazarr_version']
        else:
            name=data.get('appName')
            if not isinstance(name,str) or name.lower()!=self.kind:
                fail('integration_identity_mismatch')
            version=data.get('version')
        if not isinstance(version,str) or not version.strip():
            fail('integration_invalid_response')
        return version[:80]

    def bazarr_rows(self,path):
        result=[]
        for start in range(0,100000,100):
            page=self.get(path,{'start':start,'length':100})
            if not isinstance(page,dict) or not isinstance(page.get('data'),list):
                fail('integration_invalid_response')
            rows=page['data']
            if any(not isinstance(row,dict) for row in rows):
                fail('integration_invalid_response')
            result.extend(rows)
            total=page.get('total')
            if type(total)==int and len(result)>=total or len(rows)<100:
                if type(total)==int and len(result)!=total:
                    fail('integration_partial_response')
                return result
        fail('integration_response_limit')
