"""Incremental, stable filesystem evidence and automatic eligibility transitions."""
from datetime import datetime,timezone
from itertools import islice
from pathlib import Path
import os
import stat

from script_engine.errors import EngineError
from script_engine.storage import fingerprint
from .db import decode,encode,setting,now
from .files import media_signature,file_hash
from .media_client import map_path,mapped_candidate
from .media_subtitles import FORMATS,associated_sidecars
from .automation_policy import policy_valid
from .catalog_admission import READY_STATES,file_row

MISSING_STATES=('both-missing','arabic-missing','english-missing')
DIRECTORY_LIMIT=10000


def event_log(connection,kind,reference=None,code=None,details=None):
    connection.execute('INSERT INTO automation_events(timestamp,kind,reference,code,details) VALUES (?,?,?,?,?)',(now(),kind,reference,code,encode(details) if details is not None else None))
    connection.execute('DELETE FROM automation_events WHERE id <= (SELECT coalesce(max(id),0)-2000 FROM automation_events)')


def timestamp():
    return datetime.now(timezone.utc)


def epoch_seconds(value):
    return datetime.fromisoformat(value).timestamp() if value else 0.


def directory_entries(path):
    entries=list(islice(path.iterdir(),DIRECTORY_LIMIT+1))
    if len(entries)>DIRECTORY_LIMIT:
        raise EngineError('directory_entry_limit','Too many entries in media directory.')
    return entries


def sidecar_signature(media,entries):
    """Metadata only. No unchanged subtitle content is hashed on a fallback tick."""
    relevant={}
    entries,_=associated_sidecars(media,entries)
    for path in entries:
        try:
            info=path.lstat()
        except OSError:
            continue
        relevant[path.name]=[info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns,info.st_mode,info.st_nlink,getattr(info,'st_file_attributes',0)]
    return relevant


def normalized(path):
    return os.path.normcase(str(Path(path).absolute()))


class Discovery:
    def __init__(self,service,catalog,admission,clock=timestamp):
        self.service,self.catalog,self.admission=service,catalog,admission
        self.db=service.db
        self.clock=clock
        self.index={}
        self.names={}
        self.stopping=None
        self.metrics={'checked':0,'unchanged':0,'parsed':0,'stabilizing':0,'automatic_admissions':0}

    def refresh_index(self):
        index={}; names={}
        with self.db.transaction() as c:
            rows=c.execute('SELECT f.id,f.path,i.mappings FROM media_files f JOIN media_works w ON f.work_id=w.id JOIN integrations i ON i.kind=w.service WHERE f.available=1 AND w.available=1 AND i.enabled=1').fetchall()
        for row in rows:
            try:
                local=mapped_candidate(row['path'],decode(row['mappings']))
                if not any(local.is_relative_to(root.absolute()) for root in self.service.config.input_roots):
                    continue
                parent=local.parent
                index.setdefault(normalized(parent),set()).add(row['id'])
                names.setdefault(normalized(parent),set()).add(local.name.casefold())
            except (EngineError,ValueError):
                continue
        self.index=index
        self.names=names

    def ids_for_directories(self,directories):
        return set().union(*(self.index.get(normalized(d),set()) for d in directories))

    def due(self):
        with self.db.transaction() as c:
            stable=setting(c,'automation')['stable_seconds']
            cutoff=self.clock().timestamp()-stable
            return [r['file_id'] for r in c.execute('SELECT file_id,pending_at FROM discovery_files WHERE pending_signature IS NOT NULL') if epoch_seconds(r['pending_at'])<=cutoff]

    def reconcile(self,ids=None,*,origin='fallback',evidence=None,force=False):
        evidence=evidence or {}
        with self.db.transaction() as c:
            settings=setting(c,'automation')
            policy=setting(c,'automatic')
            epoch=policy['enabled_at'] if policy else None
            options=self.catalog.discovery_options(c)
            if ids is None:
                ids=[r[0] for r in c.execute('SELECT f.id FROM media_files f JOIN media_works w ON w.id=f.work_id JOIN integrations i ON i.kind=w.service WHERE f.available=1 AND w.available=1 AND i.enabled=1')]
            ids=list(dict.fromkeys(ids))
        dirs={}
        for id in ids:
            if self.stopping is not None and self.stopping.is_set():
                break
            with self.db.transaction() as c:
                row=file_row(c,id)
                previous=c.execute('SELECT * FROM discovery_files WHERE file_id=?',(id,)).fetchone()
            if not row['available'] or not row['work_available'] or not row['enabled']:
                with self.db.transaction(True) as c:
                    c.execute('UPDATE discovery_files SET pending_signature=NULL,pending_at=NULL,pending_origin=NULL,pending_epoch=NULL,pending_evidence=NULL,context=NULL,state=? WHERE file_id=?',('media-unavailable',id))
                continue
            self.metrics['checked']+=1
            stamp=self.clock().isoformat()
            try:
                media=map_path(row['path'],decode(row['mappings']),self.service.config.input_roots)
                media_stat=media_signature(media)
                media_key=fingerprint({'id':id,'path':str(media),'stat':media_stat})
                suffix,receipts,choices,suffixes,adoptions=options
                # Reconnection, mapping, source selection and output-policy changes
                # start a fresh observation context rather than authorizing backlog.
                context=fingerprint({'media':media_key,'url':row['url'],'mappings':decode(row['mappings']),
                    'catalog_verified':row['integration_status']=='synchronized','choices':choices.get(id,{}),'suffix':suffix,'known_suffixes':suffixes,'adoptions':adoptions.get(id,[]),'recovery_version':3})
                if media.parent not in dirs:
                    dirs[media.parent]=directory_entries(media.parent)
                entries=dirs[media.parent]
                markers=sidecar_signature(media,entries)
                _,shared_stem=associated_sidecars(media,entries)
                relevant_receipts={str(media.parent/name):receipts[str(media.parent/name)] for name in markers if str(media.parent/name) in receipts}
                signature=fingerprint({'files':markers,'receipts':relevant_receipts,'shared_stem':shared_stem})
            except (EngineError,OSError,ValueError) as exc:
                code=str(exc.code).replace('_','-') if isinstance(exc,EngineError) else 'media-unavailable'
                with self.db.transaction(True) as c:
                    c.execute('UPDATE media_files SET state=?,pair=?,subtitles=? WHERE id=?',(code,'null','[]',id))
                    c.execute('INSERT INTO discovery_files(file_id,context,signature,state,epoch,observed_at) VALUES (?,NULL,NULL,?,?,?) ON CONFLICT(file_id) DO UPDATE SET context=NULL,signature=NULL,state=excluded.state,epoch=excluded.epoch,observed_at=excluded.observed_at,pending_signature=NULL,pending_at=NULL,pending_origin=NULL,pending_epoch=NULL,pending_evidence=NULL',(id,code,epoch,stamp))
                continue

            same=previous and previous['context']==context and previous['signature']==signature
            pending=previous and previous['pending_signature']==signature
            if same and not force and not previous['pending_signature']:
                self.metrics['unchanged']+=1
                continue

            local_evidence=evidence.get(normalized(media.parent),{})
            effective_origin=origin
            effective_epoch=epoch
            effective_evidence=local_evidence
            if pending and origin not in ('manual','baseline','startup','selection'):
                effective_origin=previous['pending_origin']
                effective_epoch=previous['pending_epoch']
                effective_evidence=decode(previous['pending_evidence']) if previous['pending_evidence'] else {}
            if not settings['live_discovery'] and effective_origin in ('event','fallback','webhook','webhook-new','filesystem-new'):
                effective_origin='baseline'
            quiet=settings['stable_seconds']
            newest=max((max(v[3],v[4])/1e9 for v in markers.values()),default=0)
            old_enough=self.clock().timestamp()-newest>=quiet
            settled=pending and self.clock().timestamp()-epoch_seconds(previous['pending_at'])>=quiet
            # Native/fallback observations require two quiet samples. Owner/manual
            # and baseline checks can use older stat evidence and a post-read check.
            immediate=origin=='selection' or origin in ('manual','baseline','startup') and old_enough
            if not same and not ((settled and old_enough) or immediate):
                wait_since=previous['pending_at'] if pending and not settled else stamp
                self.defer(id,signature,wait_since,effective_origin,effective_epoch,effective_evidence)
                continue
            if same and previous['pending_signature'] and not old_enough:
                self.defer(id,signature,stamp,effective_origin,effective_epoch,effective_evidence)
                continue
            created=set()
            state,pair,subtitles=self.catalog.inspect_local(id,media,entries,options,created=created)
            self.metrics['parsed']+=1
            # A complete parse alone is insufficient if the file changed during it.
            try:
                after_entries=directory_entries(media.parent)
                after=sidecar_signature(media,after_entries)
                changed={n:v for n,v in after.items() if n not in created}!=markers or associated_sidecars(media,after_entries)[1]!=shared_stem or media_signature(media)!=media_stat
                if created and not changed:
                    expected={r['name']:r['digest'] for r in subtitles if r.get('valid') and r['name'] in created}
                    changed=any(name not in after or expected.get(name)!=file_hash(media.parent/name) for name in created)
                if created and not changed:
                    markers=after
                    dirs[media.parent]=after_entries
                    signature=fingerprint({'files':markers,'receipts':relevant_receipts,'shared_stem':shared_stem})
            except (OSError,EngineError):
                changed=True
            if changed:
                self.defer(id,signature,stamp,effective_origin,effective_epoch,effective_evidence)
                continue
            with self.db.transaction(True) as c:
                current=file_row(c,id)
                if current['path']!=row['path'] or current['mappings']!=row['mappings'] or not current['available']:
                    continue
                current_policy=setting(c,'automatic')
                current_epoch=current_policy['enabled_at'] if current_policy else None
                current_settings=setting(c,'automation')
                seen=c.execute('SELECT 1 FROM discovery_seen WHERE file_id=? AND media_identity=?',(id,media_key)).fetchone()
                c.execute('UPDATE media_files SET state=?,pair=?,subtitles=? WHERE id=?',(state,encode(pair),encode(subtitles),id))
                c.execute('INSERT INTO discovery_files(file_id,context,signature,state,epoch,observed_at) VALUES (?,?,?,?,?,?) ON CONFLICT(file_id) DO UPDATE SET context=excluded.context,signature=excluded.signature,state=excluded.state,epoch=excluded.epoch,observed_at=excluded.observed_at,pending_signature=NULL,pending_at=NULL,pending_origin=NULL,pending_epoch=NULL,pending_evidence=NULL',(id,context,signature,state,current_epoch,stamp))
                for candidate in subtitles:
                    if candidate.get('adopted') and candidate['valid']:
                        c.execute('UPDATE subtitle_adoptions SET name=? WHERE file_id=? AND digest=?',(candidate['name'],id,candidate['digest']))
                for category in choices.get(id,{}):
                    manual=next((r for r in subtitles if r.get('manual_selected') and ('enhanced' if r['enhanced'] else r['language'])==category),None)
                    if manual:
                        c.execute('UPDATE subtitle_choices SET name=?,digest=? WHERE file_id=? AND language=?',(manual['name'],manual['digest'],id,category))
                    elif category=='enhanced':
                        c.execute('DELETE FROM subtitle_choices WHERE file_id=? AND language=?',(id,category))
                if state=='already-enhanced' or state in READY_STATES and pair:
                    c.execute('INSERT OR IGNORE INTO discovery_seen VALUES (?,?,?)',(id,media_key,stamp))
                if not same or not previous or previous['state']!=state:
                    event_log(c,'eligibility',id,state)
                selected_names={pair['arabic'],pair['english']} if pair else set()
                selected_newest=max((max(markers[n][3],markers[n][4])/1e9 for n in selected_names if n in markers),default=0)
                observed_after=selected_newest>epoch_seconds(current_epoch) or (
                    effective_evidence.get('event_at',0)>epoch_seconds(current_epoch) and selected_names.intersection(effective_evidence.get('names',[])))
                prior_missing=previous and previous['context']==context and previous['epoch']==current_epoch and previous['state'] in MISSING_STATES and previous['signature']!=signature
                # A new media import can be first-observed ready only when an
                # authenticated targeted add/import and post-policy file evidence agree.
                native_new=effective_origin=='filesystem-new' and effective_evidence.get('event_at',0)>epoch_seconds(current_epoch) and (media.name in effective_evidence.get('names',[]) or selected_names.intersection(effective_evidence.get('names',[])))
                new_import=(effective_origin=='webhook-new' or native_new) and (not previous or previous['observed_at'] is None) and media_stat['mtime_ns']/1e9>epoch_seconds(current_epoch)
                allowed_origin=effective_origin in ('event','fallback','periodic','webhook','webhook-new','filesystem-new')
                allowed_origin=allowed_origin and (current_settings['periodic_enabled'] if effective_origin=='periodic' else current_settings['live_discovery'])
                if (state=='ready' and pair and not seen and current_epoch and effective_epoch==current_epoch
                        and not created and allowed_origin and observed_after and (prior_missing or new_import) and policy_valid(c)):
                    outcome=self.admission.automatic(c,id,current_epoch)
                    if outcome:
                        self.metrics['automatic_admissions']+=len(outcome['accepted'])
                        event_log(c,'automatic-admission',id,'accepted' if outcome['accepted'] else 'blocked',{'accepted':len(outcome['accepted']),'blocked':len(outcome['blocked'])})

    def defer(self,id,signature,stamp,origin,epoch,evidence):
        self.metrics['stabilizing']+=1
        with self.db.transaction(True) as c:
            c.execute('UPDATE media_files SET state=?,pair=? WHERE id=?',('stabilizing','null',id))
            c.execute('INSERT INTO discovery_files(file_id,pending_signature,pending_at,pending_origin,pending_epoch,pending_evidence) VALUES (?,?,?,?,?,?) ON CONFLICT(file_id) DO UPDATE SET pending_signature=excluded.pending_signature,pending_at=excluded.pending_at,pending_origin=excluded.pending_origin,pending_epoch=excluded.pending_epoch,pending_evidence=excluded.pending_evidence',(id,signature,stamp,origin,epoch,encode(evidence)))
