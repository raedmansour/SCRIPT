"""Persistent catalog synchronization and trusted scope previews."""
from pathlib import Path
from threading import Lock
from script_engine.errors import EngineError
from .db import encode, decode, now, setting
from .service import fail
from .media_client import Client, endpoint, integration_transport, remote_path, safe_local, map_path
from .media_subtitles import discover

KINDS=('sonarr','radarr','bazarr')


def ident(value):
    if type(value)!=int or value<=0:
        fail('integration_invalid_response')
    return str(value)


def media_meta(row):
    return {k:row[k] for k in ('title','year','monitored','tvdbId','tmdbId','imdbId','seriesType','seasonNumber','episodeNumber','absoluteEpisodeNumber','airDateUtc','quality','size','dateAdded','overview') if k in row and isinstance(row[k],(str,int,bool,type(None)))}


class Catalog:
    def __init__(self,service,transport_factory=None):
        self.service=service
        self.db=service.db
        self.config=service.config
        self.transport_factory=transport_factory or integration_transport
        self.lock=Lock()

    def configuration(self):
        with self.db.transaction() as c:
            return [self.public(r) for r in c.execute('SELECT * FROM integrations ORDER BY kind')]

    @staticmethod
    def public(row):
        return {k:row[k] for k in ('kind','url','enabled','status','last_success','error','version')}|{'mappings':decode(row['mappings']),'credential_present':row['secret'] is not None,'progress':decode(row['progress']) if row['progress'] else None}

    def configure(self,kind,url,enabled,mappings,secret=None,remove_credential=False):
        if kind not in KINDS:
            fail('not_found')
        url=endpoint(url,self.config.integration_endpoints)
        seen=set()
        for m in mappings:
            source=remote_path(m['source'])
            if source in seen:
                fail('duplicate_mapping')
            seen.add(source)
            safe_local(Path(m['destination']),self.config.input_roots,directory=True)
        with self.lock,self.db.transaction(True) as c:
            old=c.execute('SELECT * FROM integrations WHERE kind=?',(kind,)).fetchone()
            encrypted=old['secret'] if old and old['url']==url else None
            if remove_credential:
                encrypted=None
            elif secret is not None:
                if not 1<=len(secret)<=4000 or any(not 32<ord(x)<127 for x in secret):
                    fail('configuration')
                encrypted=self.service.vault.cipher.encrypt((kind+':'+url+':'+secret).encode())
            c.execute('INSERT INTO integrations(kind,url,enabled,mappings,secret,status) VALUES (?,?,?,?,?,?) ON CONFLICT(kind) DO UPDATE SET url=excluded.url,enabled=excluded.enabled,mappings=excluded.mappings,secret=excluded.secret,status=excluded.status,error=NULL,version=NULL,progress=NULL,last_success=CASE WHEN integrations.url=excluded.url THEN integrations.last_success ELSE NULL END',
                      (kind,url,int(enabled),encode(mappings),encrypted,'configured' if enabled else 'disabled'))
            if old and old['url']!=url and kind!='bazarr':
                c.execute('UPDATE media_works SET available=0 WHERE service=?',(kind,))
            return self.public(c.execute('SELECT * FROM integrations WHERE kind=?',(kind,)).fetchone())

    def client(self,kind):
        with self.db.transaction() as c:
            row=c.execute('SELECT * FROM integrations WHERE kind=?',(kind,)).fetchone()
        if not row or not row['enabled'] or not row['secret']:
            fail('integration_missing_prerequisites')
        url=endpoint(row['url'],self.config.integration_endpoints)
        prefix=kind+':'+url+':'
        try:
            raw=self.service.vault.cipher.decrypt(row['secret']).decode()
            if not raw.startswith(prefix):
                fail('integration_authentication')
        except Exception:
            fail('integration_authentication')
        return Client(kind,url,raw[len(prefix):],self.transport_factory(url)),decode(row['mappings'])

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

    def sync(self,kind):
        if not self.lock.acquire(blocking=False):
            fail('synchronization_busy')
        try:
            client,mappings=self.client(kind)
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
                count=self.sync_library(kind,client,mappings)
            self.update(kind,'synchronized',version=version,success=True)
            return {'kind':kind,'status':'synchronized','items':count}
        except EngineError as exc:
            self.update(kind,'error',str(exc.code))
            raise
        except (ValueError,TypeError,KeyError,OSError):
            self.update(kind,'error','integration_invalid_response')
            fail('integration_invalid_response')
        finally:
            self.lock.release()

    def sync_library(self,kind,client,mappings):
        works=client.rows('/api/v3/series' if kind=='sonarr' else '/api/v3/movie')
        new_works={}; items={}; files={}; links=set(); directories={}
        with self.db.transaction() as c:
            suffix=setting(c,'preferences')['suffix']
            receipts={}
            for row in c.execute('SELECT receipt,snapshot FROM jobs WHERE receipt IS NOT NULL'):
                r=decode(row['receipt']); pair=decode(row['snapshot'])['pair']
                receipts[r['path']]={**r,'hashes':[pair['arabic_hash'],pair['english_hash']]}
        self.progress(kind,0,len(works))
        for completed,work in enumerate(works,1):
            external=ident(work.get('id'))
            work_id=kind+':'+external
            if work_id in new_works:
                fail('integration_duplicate_identity')
            new_works[work_id]=media_meta(work)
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
                    if local.parent not in directories:
                        from itertools import islice
                        entries=list(islice(local.parent.iterdir(),10001))
                        if len(entries)>10000:
                            fail('directory_entry_limit')
                        directories[local.parent]=entries
                    state,pair,subtitles=discover(local,self.config.input_roots,suffix,receipts,directories[local.parent])
                    if pair:
                        from script_engine.storage import fingerprint
                        info=local.stat()
                        pair['id']=fingerprint({'file_id':file_id,'pair':pair['id'],'size':info.st_size,'mtime':info.st_mtime_ns,'inode':info.st_ino})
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
            for table,current,query in (
                ('media_works',new_works,'SELECT id FROM media_works WHERE service=? AND available=1'),
                ('media_items',items,'SELECT id FROM media_items WHERE work_id IN (SELECT id FROM media_works WHERE service=?) AND available=1'),
                ('media_files',files,'SELECT id FROM media_files WHERE work_id IN (SELECT id FROM media_works WHERE service=?) AND available=1')):
                missing={r[0] for r in c.execute(query,(kind,))}-current.keys()
                c.executemany(f'UPDATE {table} SET available=0 WHERE id=?',((id,) for id in missing))
            c.executemany('INSERT INTO media_works VALUES (?,?,?,1) ON CONFLICT(id) DO UPDATE SET metadata=excluded.metadata,available=1 WHERE media_works.metadata<>excluded.metadata OR media_works.available=0',((k,kind,encode(v)) for k,v in new_works.items()))
            c.executemany('INSERT INTO media_items VALUES (?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET work_id=excluded.work_id,season=excluded.season,metadata=excluded.metadata,available=1 WHERE media_items.metadata<>excluded.metadata OR media_items.work_id<>excluded.work_id OR media_items.season IS NOT excluded.season OR media_items.available=0',((k,w,s,encode(m)) for k,(w,s,m) in items.items()))
            c.executemany('INSERT INTO media_files VALUES (?,?,?,?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET work_id=excluded.work_id,path=excluded.path,metadata=excluded.metadata,state=excluded.state,pair=excluded.pair,subtitles=excluded.subtitles,available=1 WHERE media_files.work_id<>excluded.work_id OR media_files.path<>excluded.path OR media_files.metadata<>excluded.metadata OR media_files.state<>excluded.state OR media_files.pair<>excluded.pair OR media_files.subtitles<>excluded.subtitles OR media_files.available=0',((k,w,p,encode(m),state,encode(pair),encode(sub)) for k,(w,p,m,state,pair,sub) in files.items()))
            old_links={tuple(r) for r in c.execute('SELECT item_id,file_id FROM media_links WHERE item_id IN (SELECT id FROM media_items WHERE work_id IN (SELECT id FROM media_works WHERE service=?))',(kind,))}
            c.executemany('DELETE FROM media_links WHERE item_id=? AND file_id=?',old_links-links)
            c.executemany('INSERT INTO media_links VALUES (?,?)',links-old_links)
        return len(items)

    def works(self,kind,offset,limit):
        with self.db.transaction() as c:
            return [{'id':r['id'],'available':bool(r['available']),'metadata':decode(r['metadata'])} for r in c.execute('SELECT * FROM media_works WHERE service=? ORDER BY id LIMIT ? OFFSET ?',(kind,limit,offset))]

    def seasons(self,work):
        with self.db.transaction() as c:
            return [{'season':r[0],'items':r[1]} for r in c.execute('SELECT season,count(*) FROM media_items WHERE work_id=? AND available=1 AND season IS NOT NULL GROUP BY season ORDER BY season',(work,))]

    def item_view(self,c,row):
        files=[{'id':r['id'],'state':r['state'],'metadata':decode(r['metadata']),'pair':decode(r['pair']),'subtitles':decode(r['subtitles'])} for r in c.execute('SELECT f.* FROM media_files f JOIN media_links l ON l.file_id=f.id WHERE l.item_id=? AND f.available=1 ORDER BY f.id',(row['id'],))]
        work=c.execute('SELECT available FROM media_works WHERE id=?',(row['work_id'],)).fetchone()
        available=bool(row['available'] and work[0])
        state='media-unavailable' if not available or not files else 'ambiguous' if len(files)>1 else files[0]['state']
        integration=c.execute('SELECT enabled,status,last_success FROM integrations WHERE kind=?',(row['work_id'].split(':')[0],)).fetchone()
        stale=not integration or not integration['enabled'] or integration['status']!='synchronized' or not integration['last_success']
        if stale and state in ('ready','already-enhanced','enhanced-stale','output-unverified'):
            state='catalog-stale'
        bazarr=c.execute('SELECT metadata FROM bazarr_metadata WHERE id=?',(row['id'].replace(':item:',':'),)).fetchone()
        return {'id':row['id'],'work_id':row['work_id'],'season':row['season'],'metadata':decode(row['metadata']),'state':state,'files':files,'bazarr':decode(bazarr[0]) if bazarr else None}

    def items(self,work,season,offset,limit):
        with self.db.transaction() as c:
            return [self.item_view(c,r) for r in c.execute('SELECT * FROM media_items WHERE work_id=? AND (? IS NULL OR season=?) ORDER BY id LIMIT ? OFFSET ?',(work,season,season,limit,offset))]

    def detail(self,id):
        with self.db.transaction() as c:
            row=c.execute('SELECT * FROM media_items WHERE id=?',(id,)).fetchone()
            if not row: fail('not_found')
            return self.item_view(c,row)

    def preview(self,works,items,season,reprocess):
        with self.db.transaction() as c:
            ids=set(items)
            for work in works:
                ids.update(r[0] for r in c.execute('SELECT id FROM media_items WHERE work_id=? AND (? IS NULL OR season=?)',(work,season,season)))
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
