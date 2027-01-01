"""Persistent catalog synchronization and trusted scope previews."""
from collections import OrderedDict
from pathlib import Path
from threading import RLock
import hashlib
import hmac
import secrets
import time
from script_engine.errors import EngineError
from .db import encode, decode, now, setting
from .service import fail, transition
from .monitoring import preference, save_preference, season_key, item_state, file_monitored
from .media_client import Client, endpoint, integration_transport, remote_path, safe_local, map_path
from .media_subtitles import discover
from .embedded import EmbeddedSubtitles
from .files import checked_path,media_signature
from script_engine.subtitles import read_srt
from script_engine.alignment import analyze, PairEvidence
from script_engine.storage import fingerprint

KINDS=('sonarr','radarr','bazarr')


def ident(value):
    if type(value)!=int or value<=0:
        fail('integration_invalid_response')
    return str(value)


def media_meta(row):
    return {k:row[k] for k in ('title','year','network','studio','monitored','tvdbId','tmdbId','imdbId','seriesType','seasonNumber','episodeNumber','absoluteEpisodeNumber','airDateUtc','quality','size','dateAdded','overview') if k in row and isinstance(row[k],(str,int,bool,type(None)))}


def work_summary(work):
    stats=work.get('statistics')
    stats=stats if isinstance(stats,dict) else {}
    return fingerprint({'metadata':{k:v for k,v in media_meta(work).items() if k not in ('network','studio')},'path':work.get('path'),'has_file':work.get('hasFile'),
                        'movie_file_id':work.get('movieFileId'),'episode_files':stats.get('episodeFileCount'),
                        'episode_count':stats.get('totalEpisodeCount'),'size':stats.get('sizeOnDisk')})


class Catalog:
    def __init__(self,service,transport_factory=None):
        self.service=service
        self.db=service.db
        self.config=service.config
        self.transport_factory=transport_factory or integration_transport
        self.lock=RLock()
        self.verification_key=secrets.token_bytes(32)
        self.poster_lock=RLock()
        self.posters=OrderedDict()
        self.embedded=EmbeddedSubtitles(self.config)

    def configuration(self):
        with self.db.transaction() as c:
            result=[]
            for row in c.execute('SELECT * FROM integrations ORDER BY kind'):
                view=self.public(row)
                if row['kind']=='bazarr':
                    view['catalog_count']=c.execute('SELECT count(*) FROM bazarr_metadata').fetchone()[0]
                else:
                    view['catalog_count']=c.execute('SELECT count(*) FROM media_works WHERE service=? AND available=1',(row['kind'],)).fetchone()[0]
                result.append(view)
            return result

    @staticmethod
    def public(row):
        return {k:row[k] for k in ('kind','url','status','last_success','last_full_sync','error','version')}|{'enabled':bool(row['enabled']),'mappings':decode(row['mappings']),'credential_present':row['secret'] is not None,'progress':decode(row['progress']) if row['progress'] else None}

    def configure(self,kind,url,enabled,mappings,secret=None,remove_credential=False, *, owner_verified=False):
        if kind not in KINDS:
            fail('not_found')
        url=endpoint(url,None if owner_verified else self.config.integration_endpoints)
        seen=set()
        for m in mappings:
            source=remote_path(m['source'])
            if source in seen:
                fail('duplicate_mapping')
            seen.add(source)
            destination=Path(m['destination'])
            if not any(destination.is_absolute() and destination.is_relative_to(root.absolute()) for root in self.config.input_roots):
                fail('trusted_library_root_required')
            safe_local(destination,self.config.input_roots,directory=True)
        with self.lock,self.db.transaction(True) as c:
            old=c.execute('SELECT * FROM integrations WHERE kind=?',(kind,)).fetchone()
            encrypted=old['secret'] if old and old['url']==url else None
            if remove_credential:
                encrypted=None
                enabled=False
            elif secret is not None:
                if not 1<=len(secret)<=4000 or any(not 32<ord(x)<127 for x in secret):
                    fail('configuration')
                encrypted=self.service.vault.cipher.encrypt((kind+':'+url+':'+secret).encode())
            c.execute('INSERT INTO integrations(kind,url,enabled,mappings,secret,status) VALUES (?,?,?,?,?,?) ON CONFLICT(kind) DO UPDATE SET url=excluded.url,enabled=excluded.enabled,mappings=excluded.mappings,secret=excluded.secret,status=excluded.status,error=NULL,version=NULL,progress=NULL,last_success=CASE WHEN integrations.url=excluded.url THEN integrations.last_success ELSE NULL END',
                      (kind,url,int(enabled),encode(mappings),encrypted,'configured' if enabled else 'disabled'))
            if old and old['url']==url and old['secret']==encrypted and old['enabled']==int(enabled) and not remove_credential:
                c.execute('UPDATE integrations SET status=?,error=?,version=?,progress=? WHERE kind=?',(old['status'],old['error'],old['version'],old['progress'],kind))
            if old and old['url']!=url and kind!='bazarr':
                c.execute('UPDATE media_works SET available=0 WHERE service=?',(kind,))
            if old and (old['url']!=url or old['mappings']!=encode(mappings)):
                c.execute('UPDATE integrations SET last_full_sync=NULL WHERE kind=?',(kind,))
            return self.public(c.execute('SELECT * FROM integrations WHERE kind=?',(kind,)).fetchone())

    def draft(self,kind,url,secret):
        url=endpoint(url)
        with self.db.transaction() as c:
            old=c.execute('SELECT * FROM integrations WHERE kind=?',(kind,)).fetchone()
        revision=old['secret'] if old and old['secret'] else b''
        if secret is None and old and old['url']==url and revision:
            prefix=kind+':'+url+':'
            raw=self.service.vault.cipher.decrypt(revision).decode()
            if not raw.startswith(prefix):
                fail('integration_authentication')
            secret=raw[len(prefix):]
        if not secret or len(secret)>4000 or any(not 32<ord(x)<127 for x in secret):
            fail('integration_missing_prerequisites')
        return url,secret,revision,old

    def proof(self,kind,url,secret,revision,expiry):
        data=encode([kind,url,secret,revision.hex(),expiry]).encode()
        return hmac.new(self.verification_key,data,hashlib.sha256).hexdigest()

    def test_draft(self,kind,url,secret):
        with self.lock:
            url,key,revision,_=self.draft(kind,url,secret)
            version=Client(kind,url,key,self.transport_factory(url)).status()
            expiry=int(time.time())+300
            return {'status':'connected','version':version,'verification':f'{expiry}.{self.proof(kind,url,key,revision,expiry)}'}

    def save_draft(self,kind,url,enabled,mappings,secret,remove,verification):
        with self.lock:
            with self.db.transaction() as c:
                old=c.execute('SELECT * FROM integrations WHERE kind=?',(kind,)).fetchone()
            unchanged=old and old['url']==url.rstrip('/') and secret is None
            if remove or (unchanged and not verification and (not enabled or old['enabled'])):
                if not unchanged:
                    fail('integration_verification_required')
                return self.configure(kind,url,enabled,mappings,None,remove,owner_verified=True),False
            url,key,revision,_=self.draft(kind,url,secret)
            try:
                expiry,signature=verification.split('.',1)
                expiry=int(expiry)
                valid=expiry>=time.time() and hmac.compare_digest(signature,self.proof(kind,url,key,revision,expiry))
            except (AttributeError,ValueError):
                valid=False
            if not valid:
                fail('integration_verification_required')
            enabled=True if old is None or old['secret'] is None else enabled
            result=self.configure(kind,url,enabled,mappings,secret,False,owner_verified=True)
            return result,enabled

    def client(self,kind,cancellation=None):
        with self.db.transaction() as c:
            row=c.execute('SELECT * FROM integrations WHERE kind=?',(kind,)).fetchone()
        if not row or not row['enabled'] or not row['secret']:
            fail('integration_missing_prerequisites')
        url=endpoint(row['url'])
        prefix=kind+':'+url+':'
        try:
            raw=self.service.vault.cipher.decrypt(row['secret']).decode()
            if not raw.startswith(prefix):
                fail('integration_authentication')
        except Exception:
            fail('integration_authentication')
        return Client(kind,url,raw[len(prefix):],self.transport_factory(url),cancellation),decode(row['mappings'])

    def update(self,kind,status,error=None,version=None,success=False):
        with self.db.transaction(True) as c:
            c.execute('UPDATE integrations SET status=?,error=?,version=coalesce(?,version),last_success=CASE WHEN ? THEN ? ELSE last_success END WHERE kind=?',(status,error,version,int(success),now(),kind))

    def progress(self,kind,done,total):
        with self.db.transaction(True) as c:
            c.execute('UPDATE integrations SET progress=? WHERE kind=?',(encode({'completed':done,'total':total}),kind))

    def test(self,kind):
        with self.lock:
            try:
                client,_=self.client(kind)
                version=client.status()
                with self.db.transaction() as c:
                    previous=c.execute('SELECT status FROM integrations WHERE kind=?',(kind,)).fetchone()[0]
                self.update(kind,'synchronized' if previous=='synchronized' else 'connected',version=version)
                return {'status':'connected','version':version}
            except EngineError as exc:
                self.update(kind,'error',str(exc.code))
                raise

    def sync(self,kind,*,target=None,scan_subtitles=True,cancellation=None):
        if not self.lock.acquire(blocking=False):
            fail('synchronization_busy')
        try:
            started=time.monotonic()
            client,mappings=self.client(kind,cancellation)
            with self.db.transaction() as c:
                previous_status=c.execute('SELECT status FROM integrations WHERE kind=?',(kind,)).fetchone()[0]
            self.update(kind,'synchronizing')
            self.progress(kind,0,None)
            version=client.status()
            if kind=='bazarr':
                rows={}
                with self.db.transaction() as c:
                    series=[int(r[0].split(':')[1]) for r in c.execute("SELECT id FROM media_works WHERE service='sonarr' AND available=1")]
                batches=[]
                for start in range(0,len(series),20):
                    data=client.get('/api/episodes',{'seriesid[]':series[start:start+20]})
                    if not isinstance(data,dict) or not isinstance(data.get('data'),list):
                        fail('integration_invalid_response')
                    batches.extend(data['data'])
                for entries,key,prefix in ((batches,'sonarrEpisodeId','sonarr'),(client.bazarr_rows('/api/movies'),'radarrId','radarr')):
                    for row in entries:
                        id=ident(row.get(key))
                        # Only store availability metadata, not arbitrary remote bodies.
                        subtitles=row.get('subtitles',[])
                        missing=row.get('missing_subtitles',[])
                        def safe_tracks(tracks):
                            return [{k:v for k,v in t.items() if k in ('code2','code3','name','language','path','forced','hi','hearing_impaired') and isinstance(v,(str,bool,type(None)))} for t in tracks if isinstance(t,dict)] if isinstance(tracks,list) else []
                        mapping_status='path-mapping-required'
                        if row.get('path'):
                            try:
                                map_path(row['path'],mappings,self.config.input_roots)
                                mapping_status='available'
                            except EngineError as exc:
                                mapping_status=str(exc.code).replace('_','-')
                        rows[prefix+':'+id]={'subtitles':safe_tracks(subtitles),'missing':safe_tracks(missing),'path_status':mapping_status}
                with self.db.transaction(True) as c:
                    c.execute('DELETE FROM bazarr_metadata')
                    c.executemany('INSERT INTO bazarr_metadata VALUES (?,?)',((k,encode(v)) for k,v in rows.items()))
                count=len(rows)
                self.progress(kind,count,count)
            else:
                count=self.sync_library(kind,client,mappings,target=target,scan_subtitles=scan_subtitles)
                if previous_status in ('error','configured','disabled','connected'):
                    with self.db.transaction(True) as c:
                        c.execute('UPDATE discovery_files SET context=NULL WHERE file_id IN (SELECT f.id FROM media_files f JOIN media_works w ON w.id=f.work_id WHERE w.service=?)',(kind,))
            self.update(kind,'synchronized',version=version,success=True)
            if target is None:
                with self.db.transaction(True) as c:
                    c.execute('UPDATE integrations SET last_full_sync=last_success WHERE kind=?',(kind,))
            metrics={'requests':client.requests,'duration_ms':round((time.monotonic()-started)*1000)}
            with self.db.transaction(True) as c:
                progress=decode(c.execute('SELECT progress FROM integrations WHERE kind=?',(kind,)).fetchone()[0])
                c.execute('UPDATE integrations SET progress=? WHERE kind=?',(encode({**progress,**metrics}),kind))
            return {'kind':kind,'status':'synchronized','items':count,**metrics}
        except EngineError as exc:
            self.update(kind,'error',str(exc.code))
            raise
        except (ValueError,TypeError,KeyError,OSError):
            self.update(kind,'error','integration_invalid_response')
            fail('integration_invalid_response')
        finally:
            self.lock.release()

    def discovery_options(self,connection):
        suffix=setting(connection,'preferences')['suffix']
        receipts={}
        for row in connection.execute('SELECT receipt,snapshot FROM jobs WHERE receipt IS NOT NULL'):
            r=decode(row['receipt']); pair=decode(row['snapshot'])['pair']
            receipts[r['path']]={**r,'hashes':[pair['arabic_hash'],pair['english_hash']]}
        choices={}
        for row in connection.execute('SELECT * FROM subtitle_choices'):
            choices.setdefault(row['file_id'],{})[row['language']]={'name':row['name'],'digest':row['digest']}
        suffixes=[r[0] for r in connection.execute('SELECT suffix FROM output_suffixes')]
        adoptions={}
        for row in connection.execute("SELECT * FROM subtitle_adoptions"):
            adoptions.setdefault(row["file_id"],[]).append(dict(row))
        return suffix,receipts,choices,suffixes,adoptions

    def probe(self,kind,cancellation=None):
        """One collection request, then refresh only changed work IDs."""
        if kind not in ('sonarr','radarr'):
            fail('configuration')
        if not self.lock.acquire(blocking=False):
            fail('synchronization_busy')
        try:
            client,_=self.client(kind,cancellation)
            works=client.rows('/api/v3/series' if kind=='sonarr' else '/api/v3/movie')
            current={}
            for work in works:
                id=ident(work.get('id'))
                if id in current:fail('integration_duplicate_identity')
                current[id]=work_summary(work)
            with self.db.transaction() as c:
                previous={r['id'].split(':')[1]:r['summary'] for r in c.execute('SELECT w.id,s.summary FROM media_works w LEFT JOIN media_work_sources s ON s.work_id=w.id WHERE w.service=? AND w.available=1',(kind,))}
            return sorted(int(id) for id in current.keys()|previous.keys() if current.get(id)!=previous.get(id) or id not in current or id not in previous)
        finally:
            self.lock.release()

    def inspect_local(self,file_id,local,entries,options,*,created=None,offer_embedded=True,include_all_streams=False):
        suffix,receipts,choices,suffixes,adoptions=options
        manual=choices.get(file_id,{})
        def inspect():
            return discover(local,self.config.input_roots,suffix,receipts,entries,choices=manual,
                            known_suffixes=suffixes,adopted=adoptions.get(file_id,()))
        state,pair,subtitles=inspect()
        streams=[]
        if offer_embedded and (include_all_streams or state not in ('ready','already-enhanced','output-unverified')):
            streams=self.embedded.streams(local)
            if created is not None and state not in ('ambiguous','selection-invalid','already-enhanced'):
                for language in ('en','ar') if state=='incompatible' else ('ar','en'):
                    if state=='ready':
                        break
                    if language in manual or state!='incompatible' and any(r.get('selected') and r['language']==language and not r['enhanced'] for r in subtitles):
                        continue
                    existing={r['name'] for r in subtitles}
                    candidates=[r for r in streams if r['language']==language and r['extractable'] and r['artifact'] not in existing]
                    candidates.sort(key=lambda r:(r['sdh'],not r['default']))
                    while candidates:
                        candidate=candidates.pop(0)
                        rank=(candidate['sdh'],candidate['default'])
                        if candidates and (candidates[0]['sdh'],candidates[0]['default'])==rank:
                            break  # Multiple equally preferred streams require selection.
                        reference=next((r for r in subtitles if r.get('selected') and not r['enhanced'] and r['language']!=language),None)
                        key=(candidate['digest'],reference['digest'] if reference else None)
                        if self.embedded.failures.get(key,0)>time.monotonic():
                            continue
                        def compatible(parsed):
                            if reference:
                                other=read_srt(checked_path(local.parent/reference['name'],self.config.input_roots))
                                analyze(parsed if language=='ar' else other,other if language=='ar' else parsed,PairEvidence(True))
                        try:
                            target,_,published=self.embedded.extract(local,candidate,accept=compatible)
                        except EngineError:
                            self.embedded.remember(self.embedded.failures,key,time.monotonic()+60)
                            continue
                        if published:
                            created.add(target.name)
                        entries=[*entries,target]
                        state,pair,subtitles=inspect()
                        break
            names={r['name'] for r in subtitles}
            remaining=[r for r in streams if r['artifact'] not in names]
            subtitles.extend(remaining[:max(0,100-len(subtitles))])
            if state in ('arabic-missing','english-missing','both-missing') and remaining and not pair:
                missing={'ar','en'} if state=='both-missing' else {'ar' if state=='arabic-missing' else 'en'}
                relevant=[r for r in remaining if r['language'] in missing and not r['forced']]
                if relevant and all(not r['extractable'] for r in relevant):
                    state='unsupported-format'
                elif relevant and any(r['extractable'] for r in relevant):
                    state='embedded-selection-required'
        if pair:
            pair['media_signature']=media_signature(local)
            pair['id']=fingerprint({'file_id':file_id,'pair':pair['id'],'media':pair['media_signature']})
            # Old databases already have canonical path/hash identities. Reuse
            # their IDs while distinguishing byte-identical files at new paths.
            identity=fingerprint({'arabic':str(local.parent/pair['arabic']),
                                  'english':str(local.parent/pair['english']),
                                  'arabic_hash':pair['arabic_hash'],'english_hash':pair['english_hash']})
            with self.db.transaction() as c:
                registered=c.execute('SELECT id FROM pairs WHERE identity=?',(identity,)).fetchone()
            if registered:
                pair['id']=registered['id']
        return state,pair,subtitles

    def sync_library(self,kind,client,mappings,*,target=None,scan_subtitles=True):
        path='/api/v3/series' if kind=='sonarr' else '/api/v3/movie'
        if target is None:
            works=client.rows(path)
        else:
            ident(target)
            work=client.get(path+'/'+str(target),missing_ok=True)
            if work is not None and (not isinstance(work,dict) or work.get('id')!=target):
                fail('integration_identity_mismatch')
            works=[work] if work else []
        new_works={}; items={}; files={}; links=set(); directories={}; sources={}
        with self.db.transaction() as c:
            options=self.discovery_options(c)
            previous_files={r['id']:dict(r) for r in c.execute('SELECT f.* FROM media_files f JOIN media_works w ON f.work_id=w.id WHERE w.service=?',(kind,))}
        self.progress(kind,0,len(works))
        for completed,work in enumerate(works,1):
            external=ident(work.get('id'))
            work_id=kind+':'+external
            if work_id in new_works:
                fail('integration_duplicate_identity')
            new_works[work_id]=media_meta(work)
            if isinstance(work.get('images'),list):
                new_works[work_id]['poster_available']=any(isinstance(image,dict) and image.get('coverType')=='poster' for image in work['images'])
            sources[work_id]=(work.get('path') if isinstance(work.get('path'),str) else None,work_summary(work))
            if kind=='sonarr':
                episodes=client.rows('/api/v3/episode',{'seriesId':external})
                media_files=client.rows('/api/v3/episodefile',{'seriesId':external})
            else:
                episodes=[work]
                media_files=client.rows('/api/v3/moviefile',{'movieId':external}) if work.get('hasFile') or work.get('movieFileId') else []
            by_file={}
            for row in media_files:
                association='seriesId' if kind=='sonarr' else 'movieId'
                if row.get(association) is not None and row[association]!=work['id']:
                    fail('integration_identity_mismatch')
                file_id=kind+':file:'+ident(row.get('id'))
                if file_id in files:
                    fail('integration_duplicate_identity')
                raw=row.get('path')
                if not raw and row.get('relativePath') and work.get('path'):
                    raw=str(remote_path(work['path'])/row['relativePath'])
                state='media-unavailable'; pair=None; subtitles=[]
                try:
                    local=map_path(raw,mappings,self.config.input_roots)
                    if not scan_subtitles:
                        previous=previous_files.get(file_id)
                        if previous and previous['path']==raw and previous['work_id']==work_id and previous['available']:
                            state,pair,subtitles=previous['state'],decode(previous['pair']),decode(previous['subtitles'])
                        else:
                            state='pending-discovery'
                    elif local.parent not in directories:
                        from itertools import islice
                        entries=list(islice(local.parent.iterdir(),10001))
                        if len(entries)>10000:
                            fail('directory_entry_limit')
                        directories[local.parent]=entries
                    if scan_subtitles:
                        state,pair,subtitles=self.inspect_local(file_id,local,directories[local.parent],options)
                except EngineError as exc:
                    state=str(exc.code).replace('_','-')
                except OSError:
                    state='media-unavailable'
                files[file_id]=(work_id,raw or '',media_meta(row),state,pair,subtitles)
                by_file[row['id']]=file_id
            for episode in episodes:
                if kind=='sonarr' and episode.get('seriesId') is not None and episode['seriesId']!=work['id']:
                    fail('integration_identity_mismatch')
                item_id=kind+':item:'+ident(episode.get('id'))
                if item_id in items:
                    fail('integration_duplicate_identity')
                items[item_id]=(work_id,episode.get('seasonNumber') if kind=='sonarr' else None,media_meta(episode))
                ref=episode.get('episodeFileId') if kind=='sonarr' else episode.get('movieFileId')
                if kind=='radarr' and len(by_file)>1:
                    links.update((item_id,f) for f in by_file.values())
                elif ref in by_file:
                    links.add((item_id,by_file[ref]))
                elif kind=='radarr' and not ref and len(by_file)==1:
                    links.add((item_id,next(iter(by_file.values()))))
            self.progress(kind,completed,len(works))
        with self.db.transaction(True) as c:
            scope=f'{kind}:{target}' if target is not None else None
            for table,current,query in (
                ('media_works',new_works,'SELECT id FROM media_works WHERE service=? AND available=1'),
                ('media_items',items,'SELECT id FROM media_items WHERE work_id IN (SELECT id FROM media_works WHERE service=?) AND available=1'),
                ('media_files',files,'SELECT id FROM media_files WHERE work_id IN (SELECT id FROM media_works WHERE service=?) AND available=1')):
                if scope:
                    query+=' AND '+('id' if table=='media_works' else 'work_id')+'=?'
                missing={r[0] for r in c.execute(query,(kind,scope) if scope else (kind,))}-current.keys()
                c.executemany(f'UPDATE {table} SET available=0 WHERE id=?',((id,) for id in missing))
            c.executemany('INSERT INTO media_works VALUES (?,?,?,1) ON CONFLICT(id) DO UPDATE SET metadata=excluded.metadata,available=1 WHERE media_works.metadata<>excluded.metadata OR media_works.available=0',((k,kind,encode(v)) for k,v in new_works.items()))
            c.executemany('INSERT INTO media_work_sources VALUES (?,?,?) ON CONFLICT(work_id) DO UPDATE SET path=excluded.path,summary=excluded.summary WHERE media_work_sources.path IS NOT excluded.path OR media_work_sources.summary<>excluded.summary',((k,*v) for k,v in sources.items()))
            c.executemany('INSERT INTO media_items VALUES (?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET work_id=excluded.work_id,season=excluded.season,metadata=excluded.metadata,available=1 WHERE media_items.metadata<>excluded.metadata OR media_items.work_id<>excluded.work_id OR media_items.season IS NOT excluded.season OR media_items.available=0',((k,w,s,encode(m)) for k,(w,s,m) in items.items()))
            c.executemany('INSERT INTO media_files VALUES (?,?,?,?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET work_id=excluded.work_id,path=excluded.path,metadata=excluded.metadata,state=excluded.state,pair=excluded.pair,subtitles=excluded.subtitles,available=1 WHERE media_files.work_id<>excluded.work_id OR media_files.path<>excluded.path OR media_files.metadata<>excluded.metadata OR media_files.state<>excluded.state OR media_files.pair<>excluded.pair OR media_files.subtitles<>excluded.subtitles OR media_files.available=0',((k,w,p,encode(m),state,encode(pair),encode(sub)) for k,(w,p,m,state,pair,sub) in files.items()))
            old_links={tuple(r) for r in c.execute('SELECT item_id,file_id FROM media_links WHERE item_id IN (SELECT id FROM media_items WHERE work_id IN (SELECT id FROM media_works WHERE service=?'+(' AND id=?' if scope else '')+'))',(kind,scope) if scope else (kind,))}
            c.executemany('DELETE FROM media_links WHERE item_id=? AND file_id=?',old_links-links)
            c.executemany('INSERT INTO media_links VALUES (?,?)',links-old_links)
        return len(items)

    @staticmethod
    def summaries(connection,work_id=None,library=False):
        """Classify each inventory file once, even when linked to multiple episodes."""
        return connection.execute("""
            WITH active_links AS (
              SELECT l.item_id,l.file_id,count(*) OVER (PARTITION BY l.item_id) AS file_count
              FROM media_links l JOIN media_items i ON i.id=l.item_id AND i.available=1
              JOIN media_files f ON f.id=l.file_id AND f.available=1
            ), eligible_links AS (
              SELECT DISTINCT file_id FROM active_links WHERE file_count=1
            ), inventory AS (
              SELECT f.id,f.work_id,f.state,CASE
                WHEN g.enabled=0 OR g.status<>'synchronized' OR g.last_success IS NULL
                  OR e.file_id IS NULL OR d.pending_signature IS NOT NULL THEN 'missing'
                WHEN f.state='already-enhanced' THEN 'completed'
                WHEN f.state IN ('ready','enhanced-stale','output-unverified') AND json_type(f.pair)='object' AND d.file_id IS NOT NULL THEN 'remaining'
                ELSE 'missing' END AS category
              FROM media_files f JOIN media_works w ON w.id=f.work_id AND w.available=1
              JOIN integrations g ON g.kind=w.service
              LEFT JOIN eligible_links e ON e.file_id=f.id
              LEFT JOIN discovery_files d ON d.file_id=f.id
              WHERE f.available=1
                AND (?=0 OR (f.state NOT IN ('media-unavailable','path-mapping-required','trusted-library-root-required','unsafe-media-path')))
                AND (?=1 OR NOT EXISTS (
                  SELECT 1 FROM media_links l JOIN media_items i ON i.id=l.item_id AND i.available=1
                  WHERE l.file_id=f.id AND (
                    EXISTS (SELECT 1 FROM settings s WHERE s.name='monitor:'||i.work_id AND s.value='false')
                    OR (i.season IS NOT NULL AND EXISTS (SELECT 1 FROM settings s WHERE s.name IN ('monitor:'||i.work_id||':season:'||i.season,'monitor:'||i.id) AND s.value='false'))
                  )
                ))
            )
            SELECT w.id,w.service,w.available,w.metadata,count(m.id) AS total,
              count(m.id) AS media_files,
              sum(CASE WHEN m.category='completed' THEN 1 ELSE 0 END) AS enhanced,
              sum(CASE WHEN m.category='remaining' THEN 1 ELSE 0 END) AS remaining,
              sum(CASE WHEN m.category='remaining' AND m.state='ready' THEN 1 ELSE 0 END) AS ready,
              sum(CASE WHEN m.category='missing' THEN 1 ELSE 0 END) AS missing,
              sum(CASE WHEN m.state IN ('media-unavailable','path-mapping-required','trusted-library-root-required','unsafe-media-path') THEN 1 ELSE 0 END) AS unavailable,
              sum(CASE WHEN m.state IN ('media-unavailable','path-mapping-required','trusted-library-root-required','unsafe-media-path') THEN 1 ELSE 0 END) AS inaccessible
            FROM media_works w LEFT JOIN inventory m ON m.work_id=w.id
            WHERE (? IS NULL OR w.id=?) GROUP BY w.id
        """,(library,library,work_id,work_id)).fetchall()

    def overview(self):
        with self.db.transaction() as c:
            rows=self.summaries(c)
            return {key:sum(r[key] or 0 for r in rows) for key in ('total','media_files','ready','remaining','enhanced','missing','unavailable','inaccessible')} | {'series':sum(r['service']=='sonarr' and r['available'] for r in rows),'movies':sum(r['service']=='radarr' and r['available'] for r in rows)}

    def works(self,kind,offset,limit,query='',sort='library',status='all'):
        with self.db.transaction() as c:
            rows=[]
            for r in self.summaries(c,library=True):
                if r['service']!=kind or not r['available'] or not r['total']:continue
                meta=decode(r['metadata']); meta['monitored']=preference(c,r['id']); summary={k:r[k] or 0 for k in ('total','media_files','ready','remaining','enhanced','missing','unavailable','inaccessible')}
                if query.casefold() not in str(meta.get('title','')).casefold():continue
                if status=='completed' and not (summary['total'] and summary['enhanced']==summary['total']):continue
                if status=='incomplete' and (not summary['total'] or summary['enhanced']==summary['total']):continue
                if status=='missing' and not summary['missing']:continue
                if status=='unmonitored' and meta.get('monitored') is not False:continue
                if status=='monitored' and meta.get('monitored') is False:continue
                rows.append({'id':r['id'],'available':bool(r['available']),'metadata':meta,'summary':summary})
            if sort=='title':rows.sort(key=lambda r:str(r['metadata'].get('title','')).casefold())
            elif sort=='year':rows.sort(key=lambda r:r['metadata'].get('year') or 0,reverse=True)
            elif sort=='completion':rows.sort(key=lambda r:r['summary']['enhanced']/max(1,r['summary']['total']),reverse=True)
            else:rows.sort(key=lambda r:r['id'])
            return rows[offset:offset+limit]

    def poster(self,work_id):
        with self.db.transaction() as c:
            row=c.execute('SELECT service,metadata FROM media_works WHERE id=? AND available=1',(work_id,)).fetchone()
        if not row or not decode(row['metadata']).get('poster_available'):
            fail('not_found')
        kind,external_id=work_id.split(':')
        if kind!=row['service'] or kind not in ('sonarr','radarr') or not external_id.isdecimal():
            fail('not_found')
        client,_=self.client(kind)
        key=(work_id,client.url,hashlib.sha256(client.key.encode()).digest())
        with self.poster_lock:
            cached=self.posters.get(key)
            if cached and cached[0]>time.monotonic():
                self.posters.move_to_end(key)
                return cached[1]
        data=client.poster(int(external_id))
        with self.poster_lock:
            self.posters[key]=(time.monotonic()+900,data)
            self.posters.move_to_end(key)
            while len(self.posters)>64:
                self.posters.popitem(last=False)
        return data

    def work(self,id):
        with self.db.transaction() as c:
            row=next(iter(self.summaries(c,id,library=True)),None)
            if not row:
                fail('not_found')
            meta=decode(row['metadata']); meta['monitored']=preference(c,id)
            summary={k:row[k] or 0 for k in ('total','media_files','ready','remaining','enhanced','missing','unavailable','inaccessible')}
            return {'id':row['id'],'available':bool(row['available']),'metadata':meta,'summary':summary}

    @staticmethod
    def hold_unmonitored(connection):
        for job in connection.execute("SELECT id,snapshot FROM jobs WHERE state='queued' AND json_extract(authorization,'$.mode')='automatic'").fetchall():
            file_id=decode(job['snapshot'])['pair'].get('catalog_file_id')
            if file_id and not file_monitored(connection,file_id):
                transition(connection,job['id'],'awaiting-authorization','unmonitored')

    def monitor(self,id,enabled):
        with self.db.transaction(True) as c:
            if not c.execute('SELECT 1 FROM media_works WHERE id=? AND available=1',(id,)).fetchone():
                fail('not_found')
            save_preference(c,id,enabled)
            if not enabled:self.hold_unmonitored(c)
        return {'monitored':enabled}

    def monitor_season(self,work,season,enabled):
        with self.db.transaction(True) as c:
            if not c.execute('SELECT 1 FROM media_items WHERE work_id=? AND season=? AND available=1',(work,season)).fetchone():
                fail('not_found')
            save_preference(c,season_key(work,season),enabled)
            if not enabled:self.hold_unmonitored(c)
        return {'monitored':enabled}

    def monitor_item(self,id,enabled):
        with self.db.transaction(True) as c:
            row=c.execute('SELECT work_id,season FROM media_items WHERE id=? AND available=1',(id,)).fetchone()
            if not row:
                fail('not_found')
            save_preference(c,id if row['season'] is not None else row['work_id'],enabled)
            if not enabled:self.hold_unmonitored(c)
        return {'monitored':enabled}

    def seasons(self,work):
        with self.db.transaction() as c:
            results=[dict(r) | {'monitored':preference(c,season_key(work,r['season'])),'effective_monitored':preference(c,work) and preference(c,season_key(work,r['season']))} for r in c.execute("""
                SELECT i.season,count(*) AS items,
                    sum(CASE WHEN f.file_count=1 AND f.state='ready' AND f.pending=0
                        AND g.enabled=1 AND g.status='synchronized' AND g.last_success IS NOT NULL THEN 1 ELSE 0 END) AS ready
                FROM media_items i JOIN media_works w ON w.id=i.work_id AND w.available=1
                JOIN integrations g ON g.kind=w.service
                JOIN (SELECT l.item_id,count(*) AS file_count,max(m.state) AS state,
                    max(CASE WHEN d.file_id IS NULL OR d.pending_signature IS NOT NULL THEN 1 ELSE 0 END) AS pending
                    FROM media_links l JOIN media_files m ON m.id=l.file_id AND m.available=1
                    LEFT JOIN discovery_files d ON d.file_id=m.id WHERE m.state NOT IN ('media-unavailable','path-mapping-required','trusted-library-root-required','unsafe-media-path') GROUP BY l.item_id) f ON f.item_id=i.id
                WHERE i.work_id=? AND i.available=1 AND i.season IS NOT NULL
                GROUP BY i.season ORDER BY i.season=0,i.season
            """,(work,))]
            for result in results:
                result['monitored_incomplete']=sum(
                    item_state(c,work,result['season'],r['id'])['effective_monitored'] and r['state']!='already-enhanced'
                    for r in c.execute("""SELECT i.id,max(f.state) AS state FROM media_items i
                        JOIN media_links l ON l.item_id=i.id JOIN media_files f ON f.id=l.file_id AND f.available=1
                        WHERE i.work_id=? AND i.season=? AND i.available=1 AND f.state NOT IN
                        ('media-unavailable','path-mapping-required','trusted-library-root-required','unsafe-media-path')
                        GROUP BY i.id""",(work,result['season'])))
            return results

    def item_view(self,c,row,include_job=False):
        files=[{'id':r['id'],'path':r['path'],'state':r['state'],'metadata':decode(r['metadata']),'pair':decode(r['pair']),'subtitles':decode(r['subtitles']),'choices':{choice['language']:{'name':choice['name'],'digest':choice['digest']} for choice in c.execute('SELECT * FROM subtitle_choices WHERE file_id=?',(r['id'],))}} for r in c.execute('SELECT f.* FROM media_files f JOIN media_links l ON l.file_id=f.id WHERE l.item_id=? AND f.available=1 ORDER BY f.id',(row['id'],))]
        work=c.execute('SELECT available FROM media_works WHERE id=?',(row['work_id'],)).fetchone()
        available=bool(row['available'] and work[0])
        state='media-unavailable' if not available or not files else 'ambiguous' if len(files)>1 else files[0]['state']
        integration=c.execute('SELECT enabled,status,last_success FROM integrations WHERE kind=?',(row['work_id'].split(':')[0],)).fetchone()
        stale=not integration or not integration['enabled'] or integration['status']!='synchronized' or not integration['last_success']
        if stale and state in ('ready','already-enhanced','enhanced-stale','output-unverified'):
            state='catalog-stale'
        bazarr=c.execute('SELECT metadata FROM bazarr_metadata WHERE id=?',(row['id'].replace(':item:',':'),)).fetchone()
        for file in files:
            if include_job and file['pair']:
                job=c.execute('SELECT state,error FROM jobs WHERE pair_id=? ORDER BY created DESC,id DESC LIMIT 1',(file['pair']['id'],)).fetchone()
                file['job_state']=job['state'] if job else None
                file['job_error']=job['error'] if job else None
                file['requires_reprocess']=bool(c.execute("SELECT 1 FROM jobs WHERE state='completed' AND (pair_id=? OR json_extract(snapshot,'$.pair.catalog_file_id')=?) LIMIT 1",(file['pair']['id'],file['id'])).fetchone())
        return {'id':row['id'],'work_id':row['work_id'],'season':row['season'],'metadata':decode(row['metadata']),'state':state,'files':files,'bazarr':decode(bazarr[0]) if bazarr else None} | item_state(c,row['work_id'],row['season'],row['id'])

    def items(self,work,season,offset,limit):
        with self.db.transaction() as c:
            return [self.item_view(c,r,include_job=True) for r in c.execute("SELECT i.* FROM media_items i WHERE i.work_id=? AND i.available=1 AND (? IS NULL OR i.season=?) AND EXISTS (SELECT 1 FROM media_links l JOIN media_files f ON f.id=l.file_id AND f.available=1 WHERE l.item_id=i.id AND f.state NOT IN ('media-unavailable','path-mapping-required','trusted-library-root-required','unsafe-media-path')) ORDER BY i.season=0,i.season,json_extract(i.metadata,'$.episodeNumber'),i.id LIMIT ? OFFSET ?",(work,season,season,limit,offset))]

    def detail(self,id,*,embedded=False):
        with self.db.transaction() as c:
            row=c.execute('SELECT * FROM media_items WHERE id=?',(id,)).fetchone()
            if not row: fail('not_found')
            result=self.item_view(c,row,include_job=True)
            if embedded:
                options=self.discovery_options(c)
                mappings=decode(c.execute('SELECT mappings FROM integrations WHERE kind=?',(row['work_id'].split(':')[0],)).fetchone()[0])
        if embedded:
            from .discovery import directory_entries
            for file in result['files']:
                try:
                    media=map_path(file['path'],mappings,self.config.input_roots)
                    _,_,subtitles=self.inspect_local(file['id'],media,directory_entries(media.parent),options,include_all_streams=True)
                    file['subtitles']=subtitles
                except (EngineError,OSError):
                    continue
        return result

    def preview(self,works,items,season,reprocess):
        with self.db.transaction() as c:
            ids=set(items)
            for work in works:
                ids.update(r[0] for r in c.execute('SELECT i.id FROM media_items i WHERE i.work_id=? AND i.available=1 AND (? IS NULL OR i.season=?) AND EXISTS (SELECT 1 FROM media_links l JOIN media_files f ON f.id=l.file_id AND f.available=1 WHERE l.item_id=i.id)',(work,season,season)))
            if len(ids)>5000: fail('scope_too_large')
            counts={}; pairs={}
            for id in sorted(ids):
                row=c.execute('SELECT * FROM media_items WHERE id=?',(id,)).fetchone()
                if not row: fail('not_found')
                view=self.item_view(c,row); state=view['state']
                counts[state]=counts.get(state,0)+1
                if state=='ready' or reprocess and state in ('already-enhanced','enhanced-stale','output-unverified'):
                    pair=view['files'][0]['pair']
                    if pair: pairs[pair['id']]=view['files'][0]['id']
            return {'total':len(ids),'counts':counts,'eligible_pairs':len(pairs),'pairs':[{'pair_id':k,'file_id':v} for k,v in list(pairs.items())[:100]],'authorized':False}
