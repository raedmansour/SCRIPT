"""Trusted path validation and durable publication intents."""
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import os
import stat

from script_engine.errors import EngineError, ErrorCode
from script_engine.storage import OutputDirectory
from .db import encode, decode


def checked_path(path, roots, *, directory=False):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts or str(path).startswith(('\\\\', '//')):
        raise EngineError(ErrorCode.CONFIGURATION, 'Path outside trusted roots.')
    try:
        # Inspect every component before resolving, including Windows junctions.
        for component in (path, *path.parents):
            info = component.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError()
        path = path.resolve(strict=True)
        approved = any(path.is_relative_to(Path(root).resolve(strict=True)) and path.stat().st_dev == Path(root).stat().st_dev for root in roots)
        if not approved or (directory and not path.is_dir()) or (not directory and not path.is_file()):
            raise ValueError()
        if not directory and (path.suffix.lower() != '.srt' or path.stat().st_nlink != 1):
            raise ValueError()
        return path
    except (OSError, ValueError):
        raise EngineError(ErrorCode.CONFIGURATION, 'Path outside trusted roots or unsafe file.') from None


def file_hash(path):
    try:
        with path.open('rb') as file:
            data = file.read(10_000_001)
    except OSError:
        raise EngineError(ErrorCode.INVALID_SUBTITLE,'Subtitle unavailable.') from None
    if len(data) > 10_000_000:
        raise EngineError(ErrorCode.INVALID_SUBTITLE, 'Subtitle exceeds size limit.')
    return sha256(data).hexdigest()


def catalog_source_issue(row, pair):
    if not row or not row['available']:
        return 'media-unavailable'
    current = decode(row['pair']) if row['pair'] else None
    if not current:
        return row['state'] if row['state'] not in ('ready','already-enhanced','enhanced-stale','output-unverified') else 'missing_prerequisites'
    if (any(current.get(key)!=pair.get(key) for key in ('arabic_hash','english_hash','media_signature'))
            or current['arabic']!=Path(pair['arabic']).name or current['english']!=Path(pair['english']).name):
        return 'source_changed'
    return None


def authorized_catalog_issue(connection, pair):
    file_id=pair.get('catalog_file_id')
    if not file_id:
        return None
    row=connection.execute('SELECT pair,state,available FROM media_files WHERE id=?',(file_id,)).fetchone()
    for choice in connection.execute("SELECT language,name,digest FROM subtitle_choices WHERE file_id=? AND language IN ('ar','en')",(file_id,)):
        key='arabic' if choice['language']=='ar' else 'english'
        if choice['name']!=Path(pair[key]).name or choice['digest']!=pair[key+'_hash']:
            return 'source_changed'
    if row and row['available'] and row['state']=='stabilizing':
        return None  # Unrelated sidecar events do not invalidate verified sources.
    return catalog_source_issue(row,pair)


def verify_pair(config, pair):
    try:
        a = checked_path(pair['arabic'], config.input_roots)
        e = checked_path(pair['english'], config.input_roots)
        out = checked_path(pair['output'], config.output_roots, directory=True)
    except EngineError as exc:
        raise EngineError('source_file_inaccessible', 'A selected subtitle or output folder is inaccessible.') from exc
    if a == e:
        raise EngineError(ErrorCode.INCOMPATIBLE, 'Distinct subtitle files are required.')
    if file_hash(a) != pair['arabic_hash'] or file_hash(e) != pair['english_hash']:
        raise EngineError('source_changed', 'Authorized source fingerprints changed.')
    if pair.get('media_path'):
        from .media_client import safe_local
        media=safe_local(Path(pair['media_path']),config.input_roots)
        if media_signature(media)!=pair.get('media_signature') or a.parent!=media.parent or e.parent!=media.parent:
            raise EngineError('source_changed','Authorized media association changed.')
    return a, e, out


def media_signature(path):
    info=path.stat()
    return {'device':info.st_dev,'inode':info.st_ino,'size':info.st_size,'mtime_ns':info.st_mtime_ns}


class JournaledOutput(OutputDirectory):
    def __init__(self, service, job_id, pair):
        self.service = service
        self.job_id = job_id
        self.pair = pair
        super().__init__(verify_pair(service.config, pair)[2])

    def before_publish(self, temp, dest, receipt, arabic, english):
        a, e, out = verify_pair(self.service.config, self.pair)
        if arabic.path != a or english.path != e or dest.parent != out or arabic.sha256 != self.pair['arabic_hash'] or english.sha256 != self.pair['english_hash']:
            raise EngineError(ErrorCode.OUTPUT, 'Publication no longer matches authorization.')
        info = temp.stat()
        if not info.st_ino:
            raise EngineError(ErrorCode.OUTPUT, 'Output filesystem lacks stable file identity.')
        intent = {'receipt': asdict(receipt), 'temp': str(temp), 'device': info.st_dev, 'inode': info.st_ino}
        with self.service.db.transaction(True) as connection:
            row = connection.execute('SELECT command FROM jobs WHERE id=?', (self.job_id,)).fetchone()
            if row['command']:
                raise EngineError(ErrorCode.CANCELLED, 'Processing interrupted.')
            issue=authorized_catalog_issue(connection,self.pair)
            if issue:
                raise EngineError(issue,'Authorized subtitle selection changed.')
            connection.execute('UPDATE jobs SET intent=? WHERE id=?', (encode(intent), self.job_id))

    def publication_collision(self):
        with self.service.db.transaction(True) as connection:
            connection.execute('UPDATE jobs SET intent=NULL WHERE id=?', (self.job_id,))


def recover_receipt(config, intent):
    if not intent:
        return None
    receipt = intent['receipt']
    path = Path(receipt['path'])
    try:
        checked_path(path.parent, config.output_roots, directory=True)
        # An interrupted pre-publication write or a POSIX hard-link may leave
        # an owned temporary. Never remove a path without its journaled identity.
        temp = Path(intent['temp'])
        if temp.parent == path.parent and temp.name.startswith('.script-output-'):
            try:
                temp_info=temp.lstat()
                if stat.S_ISREG(temp_info.st_mode) and not getattr(temp_info,'st_file_attributes',0)&0x400 and (temp_info.st_dev,temp_info.st_ino)==(intent['device'],intent['inode']):
                    temp.unlink()
            except FileNotFoundError:
                pass
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            return None
        if (info.st_dev, info.st_ino) != (intent['device'], intent['inode']) or file_hash(path) != receipt['sha256']:
            return None
        if os.name!='nt':
            directory=os.open(path.parent,os.O_RDONLY)
            try:os.fsync(directory)
            finally:os.close(directory)
        return receipt
    except (OSError, EngineError):
        return None


def publication_unresolved(intent):
    return bool(intent and os.path.lexists(intent['receipt']['path']))
