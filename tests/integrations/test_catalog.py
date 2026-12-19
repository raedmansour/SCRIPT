from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from unittest import TestCase
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from script_backend.security import Config
from script_backend.api import create_app
from script_backend.media_client import map_path
from script_engine.errors import EngineError
from script_engine.transport import HttpResponse
import json


class FixtureTransport:
    def __init__(self):
        self.calls=[]
        self.removed=False
    def send(self,request,cancellation):
        self.calls.append(request.method)
        path=urlsplit(request.url).path
        values={
            '/api/v3/system/status':{'version':'4.0','appName':'Radarr' if 'radarr' in urlsplit(request.url).hostname else 'Sonarr'},
            '/api/system/status':{'data':{'bazarr_version':'1.5'}},
            '/api/v3/series':[] if self.removed else [{'id':1,'title':'Synthetic','tvdbId':100}],
            '/api/v3/episode':[{'id':10,'seasonNumber':0,'episodeNumber':1,'episodeFileId':20},{'id':11,'seasonNumber':1,'episodeNumber':2,'episodeFileId':20,'absoluteEpisodeNumber':3},{'id':12,'seasonNumber':2,'episodeNumber':1}],
            '/api/v3/episodefile':[{'id':20,'path':'/tv/Show.mkv'}],
            '/api/v3/movie':[{'id':1,'title':'Same title','hasFile':True,'movieFileId':30}],
            '/api/v3/moviefile':[{'id':30,'path':'/tv/Movie.mkv'}],
            '/api/episodes':{'data':[{'sonarrEpisodeId':10,'subtitles':[{'code2':'ar'}]}]},
            '/api/movies':{'data':[{'radarrId':1,'subtitles':[]}],'total':1},
        }
        return HttpResponse(200,{},json.dumps(values[path]).encode())


class IntegrationTests(TestCase):
    def test_owner_media_root_authorization_persists_and_can_be_removed(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            media=root/'media'
            media.mkdir()
            config=Config(root/'data',Fernet.generate_key().decode(),'owner-'+'x'*40)
            base='/api/v1'
            with TestClient(create_app(config,background=False)) as client:
                token=client.post(base+'/auth/session',json={'owner_token':config.owner_token}).json()['token']
                headers={'Authorization':'Bearer '+token}
                self.assertEqual(client.put(base+'/settings/roots',json={'roots':[str(media)]}).status_code,401)
                self.assertEqual(client.put(base+'/settings/roots',headers=headers,json={'roots':[str(root.anchor)]}).status_code,400)
                self.assertEqual(client.put(base+'/settings/roots',headers=headers,json={'roots':[str(root/'missing')]}).status_code,400)
                saved=client.put(base+'/settings/roots',headers=headers,json={'roots':[str(media)]})
                self.assertEqual(saved.status_code,200,saved.text)
                self.assertEqual(saved.json()['editable_roots'],[str(media.resolve())])
            with TestClient(create_app(config,background=False)) as client:
                self.assertEqual(client.get(base+'/settings/roots',headers=headers).json()['editable_roots'],[str(media.resolve())])
                reply=client.put(base+'/settings/roots',headers=headers,json={'roots':[]})
                self.assertEqual(reply.json()['input_roots'],[])
                self.assertEqual(reply.json()['output_roots'],[])

    def test_authenticated_catalog_discovery_restart_and_removal(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); media=root/'media'; media.mkdir()
            for name in ('Show','Movie'):
                (media/(name+'.mkv')).touch()
                for lang,text in (('ar','مرحبا'),('en','Hello there')):
                    (media/(name+'.'+lang+'.srt')).write_text('\n\n'.join(f'{i}\n00:00:{i*3:02},000 --> 00:00:{i*3+2:02},000\n{text}' for i in range(1,8))+'\n',encoding='utf8')
            originals={p:p.read_bytes() for p in media.glob('*.srt')}
            transport=FixtureTransport()
            url='http://sonarr:8989'
            config=Config(root/'data',Fernet.generate_key().decode(),'owner-'+'x'*40,(media,),(media,),(),False,(url,))
            app=create_app(config,integration_transport_factory=lambda _:transport,background=False)
            with TestClient(app) as client:
                base='/api/v1'
                self.assertEqual(client.get(base+'/integrations').status_code,401)
                token=client.post(base+'/auth/session',json={'owner_token':config.owner_token}).json()['token']
                headers={'Authorization':'Bearer '+token}
                for kind in ('sonarr','radarr','bazarr'):
                    draft={'url':f'http://{kind}:8989','secret':'synthetic-secret'}
                    self.assertEqual(client.put(base+'/integrations/'+kind,headers=headers,json=draft).status_code,400)
                    verification=client.post(base+'/integrations/'+kind+'/connection-test',headers=headers,json=draft).json()['verification']
                    response=client.put(base+'/integrations/'+kind,headers=headers,json={**draft,'verification':verification,'mappings':[{'source':'/tv','destination':str(media)}]})
                    self.assertEqual(response.status_code,200,response.text)
                    self.assertEqual(response.json()['status'],'synchronized')
                    self.assertEqual(client.put(base+'/integrations/'+kind,headers=headers,json={**draft,'url':'http://192.168.100.200:8989','verification':verification}).status_code,400)
                    self.assertNotIn('synthetic-secret',response.text)
                    self.assertEqual(client.post(base+'/integrations/'+kind+'/connection-test',headers=headers,json={'url':draft['url']}).status_code,200)
                    response=client.post(base+'/integrations/'+kind+'/sync',headers=headers)
                    self.assertEqual(response.status_code,200,response.text)
                seasons=client.get(base+'/library/works/sonarr:1/seasons',headers=headers).json()
                self.assertEqual([s['season'] for s in seasons],[1,0])
                self.assertEqual([s['items'] for s in seasons],[1,1])
                items=client.get(base+'/library/works/sonarr:1/items',headers=headers).json()
                self.assertEqual(items[0]['files'][0]['id'],items[1]['files'][0]['id'])
                self.assertIsNotNone(items[1]['bazarr'])
                work=client.get(base+'/library/works/sonarr:1',headers=headers).json()
                self.assertEqual(work['metadata']['title'],'Synthetic')
                self.assertEqual(client.get(base+'/library/works/missing',headers=headers).status_code,404)
                rows=client.get(base+'/library/series?q=synthetic&sort=title&limit=1',headers=headers).json()
                self.assertEqual(len(rows),1)
                self.assertEqual(rows[0]['summary']['total'],1)
                self.assertLessEqual(rows[0]['summary']['ready'],len({i['files'][0]['id'] for i in items if i['state']=='ready'}))
                self.assertEqual(client.get(base+'/library/series?q=unknown',headers=headers).json(),[])
                overview=client.get(base+'/library/overview',headers=headers).json()
                self.assertEqual((overview['series'],overview['movies'],overview['total']),(1,1,2))
                self.assertEqual(overview['enhanced']+overview['remaining']+overview['missing'],overview['total'])
                self.assertEqual(overview['remaining'],overview['ready'])
                self.assertEqual(client.get(base+'/library/works/sonarr:1/items?season=2',headers=headers).json(),[])
                preview=client.post(base+'/library/scope-preview',headers=headers,json={'work_ids':['sonarr:1']}).json()
                self.assertEqual(preview['total'],2)
                self.assertFalse(preview['authorized'])
                jobs=client.get(base+'/jobs',headers=headers)
                self.assertEqual(jobs.json(),[])
                self.assertEqual(client.get(base+'/jobs',headers={**headers,'If-None-Match':jobs.headers['etag']}).status_code,304)
                self.assertEqual(set(transport.calls),{'GET'})
                self.assertEqual(originals,{p:p.read_bytes() for p in media.glob('*.srt')})
                self.assertEqual(map_path(str(media/'Show.mkv'),[],(media,)),media/'Show.mkv')
                self.assertEqual(map_path('C:\\TV\\Show.mkv',[{'source':'C:\\TV','destination':str(media)}],(media,)),media/'Show.mkv')
                with self.assertRaises(EngineError):
                    map_path('/tv/../Show.mkv',[{'source':'/tv','destination':str(media)}],(media,))
            with TestClient(create_app(config,integration_transport_factory=lambda _:transport,background=False)) as client:
                self.assertEqual(len(client.get(base+'/library/series',headers=headers).json()),1)
                transport.removed=True
                self.assertEqual(client.post(base+'/integrations/sonarr/sync',headers=headers).status_code,200)
                self.assertEqual(client.get(base+'/library/series',headers=headers).json(),[])

    def test_subtitle_rank_forced_ambiguous_enhanced_stale(self):
        from script_backend.media_subtitles import discover
        from script_backend.files import file_hash
        with TemporaryDirectory() as tmp:
            root=Path(tmp); video=root/'Film.mkv'; video.touch()
            def subtitle(name,text):
                p=root/name
                p.write_text('\n\n'.join(f'{i}\n00:00:{i*3:02},000 --> 00:00:{i*3+2:02},000\n{text}' for i in range(1,8))+'\n',encoding='utf8')
                return p
            ar=subtitle('Film.ar.srt','مرحبا')
            en=subtitle('Film.eng.srt','Hello there')
            subtitle('Film.ar.sdh.srt','مرحبا')
            subtitle('Film.en.forced.srt','Hello there')
            state,pair,rows=discover(video,(root,),'NOIR',{})
            self.assertEqual(state,'ready',rows)
            self.assertEqual(pair['arabic'],ar.name)
            extra=subtitle('Film.ara.srt','أهلا')
            self.assertEqual(discover(video,(root,),'NOIR',{})[0],'ambiguous')
            extra.unlink()
            output=subtitle('Film.ar.NOIR.2.srt','مرحبا')
            self.assertEqual(discover(video,(root,),'NOIR',{})[0],'already-enhanced')
            receipts={str(output):{'sha256':file_hash(output),'hashes':[file_hash(ar),file_hash(en)]}}
            self.assertEqual(discover(video,(root,),'NOIR',receipts)[0],'already-enhanced')
            subtitle('Film.ar.srt','أهلا')
            self.assertEqual(discover(video,(root,),'NOIR',receipts)[0],'already-enhanced')

    def test_client_authentication_and_pagination(self):
        from script_backend.media_client import Client, endpoint
        class Paged:
            def __init__(self): self.n=0
            def send(self,request,cancellation):
                self.n+=1
                if self.n==1:
                    return HttpResponse(200,{},json.dumps({'data':[{'radarrId':i+1} for i in range(100)],'total':101}).encode())
                return HttpResponse(200,{},b'{"data":[{"radarrId":101}],"total":101}')
        self.assertEqual(len(Client('bazarr','http://bazarr','secret',Paged()).bazarr_rows('/api/movies')),101)
        class Denied:
            def send(self,*args): return HttpResponse(401,{},b'private')
        with self.assertRaises(EngineError) as raised:
            Client('sonarr','http://sonarr','secret',Denied()).status()
        self.assertEqual(str(raised.exception.code),'integration_authentication')
        with self.assertRaises(EngineError):
            endpoint('http://169.254.169.254',())

    def test_owner_authorization_and_credential_isolation(self):
        class AuthTransport(FixtureTransport):
            def send(self,request,cancellation):
                if request.headers['X-Api-Key']!='owner-key':
                    return HttpResponse(401,{},b'{}')
                return super().send(request,cancellation)
        with TemporaryDirectory() as tmp:
            root=Path(tmp); transport=AuthTransport()
            config=Config(root/'data',Fernet.generate_key().decode(),'owner-'+'x'*40)
            with TestClient(create_app(config,integration_transport_factory=lambda _:transport,background=False)) as client:
                token=client.post('/api/v1/auth/session',json={'owner_token':config.owner_token}).json()['token']
                headers={'Authorization':'Bearer '+token}
                route='/api/v1/integrations/sonarr'
                draft={'url':'http://192.168.100.200:8989','secret':'owner-key'}
                self.assertEqual(client.post(route+'/connection-test',json=draft).status_code,401)
                proof=client.post(route+'/connection-test',headers=headers,json=draft).json()['verification']
                self.assertEqual(client.get('/api/v1/integrations',headers=headers).json(),[])
                self.assertEqual(client.put(route,headers=headers,json={**draft,'secret':'wrong','verification':proof}).status_code,400)
                self.assertEqual(client.put('/api/v1/integrations/radarr',headers=headers,json={**draft,'verification':proof}).status_code,400)
                saved=client.put(route,headers=headers,json={**draft,'verification':proof,'enabled':False})
                self.assertEqual(saved.status_code,200)
                self.assertNotIn('owner-key',saved.text)
                self.assertIs(saved.json()['enabled'],True)
                self.assertEqual(saved.json()['catalog_count'],1)
                self.assertEqual(saved.json()['sync_result']['requests'],4)
                self.assertEqual(client.get('/api/v1/library/overview',headers=headers).json()['missing'],1)
                self.assertEqual(client.get('/api/v1/library/overview',headers=headers).json()['unavailable'],1)
                self.assertEqual(client.post(route+'/connection-test',headers=headers,json={**draft,'secret':'wrong'}).status_code,400)
                self.assertEqual(client.get('/api/v1/integrations',headers=headers).json()[0]['status'],'synchronized')
                self.assertEqual(client.post(route+'/connection-test',headers=headers,json={'url':draft['url']}).status_code,200)
                disabled=client.put(route,headers=headers,json={'url':draft['url'],'enabled':False}).json()
                self.assertIs(disabled['enabled'],False)
                self.assertTrue(disabled['credential_present'])
                self.assertEqual(disabled['catalog_count'],1)
                proof=client.post(route+'/connection-test',headers=headers,json={'url':draft['url']}).json()['verification']
                self.assertIs(client.put(route,headers=headers,json={'url':draft['url'],'enabled':False,'verification':proof}).json()['enabled'],False)
                self.assertEqual(client.put(route,headers=headers,json={'url':draft['url'],'enabled':True}).status_code,400)
                proof=client.post(route+'/connection-test',headers=headers,json={'url':draft['url']}).json()['verification']
                self.assertEqual(client.put(route,headers=headers,json={'url':draft['url'],'enabled':True,'verification':proof}).json()['status'],'synchronized')
                self.assertEqual(client.post('/api/v1/automation/refresh',headers=headers).json()['status'],'idle')
                self.assertEqual(client.get('/api/v1/jobs',headers=headers).json(),[])
                self.assertEqual(client.put(route,headers=headers,json={'url':draft['url'],'enabled':False,'remove_credential':True}).status_code,200)
                self.assertFalse(client.get('/api/v1/integrations',headers=headers).json()[0]['credential_present'])

    def test_catalog_scoped_posters(self):
        class Posters(FixtureTransport):
            poster_requests=0
            def send(self,request,cancellation):
                path=urlsplit(request.url).path
                if path=='/api/v3/series':
                    return HttpResponse(200,{},json.dumps([{'id':1,'title':'Synthetic','images':[{'coverType':'poster','url':'https://invalid.example/ignored.jpg'}]}]).encode())
                if path=='/api/v3/mediacover/1/poster-250.jpg':
                    self.poster_requests+=1
                    return HttpResponse(200,{'content-type':'image/jpeg'},b'\xff\xd8fixture\xff\xd9')
                return super().send(request,cancellation)
        with TemporaryDirectory() as tmp:
            transport=Posters(); config=Config(Path(tmp)/'data',Fernet.generate_key().decode(),'owner-'+'x'*40)
            with TestClient(create_app(config,integration_transport_factory=lambda _:transport,background=False)) as client:
                base='/api/v1'; route=base+'/integrations/sonarr'; poster=base+'/library/works/sonarr:1/poster'
                token=client.post(base+'/auth/session',json={'owner_token':config.owner_token}).json()['token']
                headers={'Authorization':'Bearer '+token}; draft={'url':'http://sonarr:8989','secret':'synthetic-key'}
                proof=client.post(route+'/connection-test',headers=headers,json=draft).json()['verification']
                self.assertEqual(client.put(route,headers=headers,json={**draft,'verification':proof}).status_code,200)
                self.assertEqual(client.get(poster).status_code,401)
                self.assertEqual(client.get(base+'/library/works/sonarr:999/poster',headers=headers).status_code,404)
                self.assertEqual(client.get(poster,headers=headers).headers['content-type'],'image/jpeg')
                self.assertEqual(client.get(poster,headers=headers).status_code,200)
                self.assertEqual(transport.poster_requests,1)

    def test_dns_scope_and_redirect_rejection(self):
        import socket
        from unittest.mock import patch
        from script_backend.media_client import endpoint,integration_transport,Client
        for url in ('http://192.168.100.200:8989','http://[fd00::200]:8989','http://sonarr:8989'):
            self.assertEqual(endpoint(url),url)
        for url in ('http://169.254.169.254','http://[fe80::1]','http://8.8.8.8'):
            with self.assertRaises(EngineError):
                endpoint(url)
        answers=[(socket.AF_INET,socket.SOCK_STREAM,0,'',('192.168.1.2',8989)),(socket.AF_INET,socket.SOCK_STREAM,0,'',('169.254.169.254',8989))]
        with patch('socket.getaddrinfo',return_value=answers),patch('socket.socket') as opened:
            with self.assertRaises(EngineError):
                integration_transport('http://sonarr:8989').connector(('sonarr',8989),1)
            opened.assert_not_called()
        class Redirect:
            calls=0
            def send(self,request,cancellation):
                self.calls+=1
                return HttpResponse(302,{'location':'http://169.254.169.254'},b'')
        remote=Redirect()
        with self.assertRaises(EngineError):
            Client('sonarr','http://sonarr:8989','owner-key',remote).status()
        self.assertEqual(remote.calls,1)
        class WrongService:
            def send(self,request,cancellation):
                return HttpResponse(200,{},b'{"appName":"Radarr","version":"7.0"}')
        with self.assertRaises(EngineError) as mismatch:
            Client('sonarr','http://sonarr:8989','owner-key',WrongService()).status()
        self.assertEqual(str(mismatch.exception.code),'integration_identity_mismatch')

    def test_path_mapping_longest_prefix_missing_and_link_guard(self):
        from script_backend.media_client import safe_local
        from unittest.mock import patch
        from types import SimpleNamespace
        with TemporaryDirectory() as tmp:
            root=Path(tmp); one=root/'one'; two=root/'two'
            one.mkdir(); two.mkdir(); file=two/'movie.mkv'; file.touch()
            mappings=[{'source':'/media','destination':str(one)},{'source':'/media/movies','destination':str(two)}]
            self.assertEqual(map_path('/media/movies/movie.mkv',mappings,(root,)),file)
            with self.assertRaises(EngineError):
                map_path('/unknown/movie.mkv',mappings,(root,))
            with self.assertRaises(EngineError):
                map_path('/media/movies/missing.mkv',mappings,(root,))
            with patch.object(Path,'lstat',return_value=SimpleNamespace(st_mode=0,st_file_attributes=0x400)):
                with self.assertRaises(EngineError):
                    safe_local(file,(root,))

    def test_partial_response_preserves_catalog(self):
        class Partial(FixtureTransport):
            damaged=False
            def send(self,request,cancellation):
                if self.damaged and urlsplit(request.url).path=='/api/v3/episodefile':
                    return HttpResponse(503,{},b'{}')
                return super().send(request,cancellation)
        with TemporaryDirectory() as tmp:
            root=Path(tmp); url='http://sonarr:8989'; transport=Partial()
            (root/'Show.mkv').touch()
            config=Config(root/'data',Fernet.generate_key().decode(),'owner-'+'x'*40,(root,),(root,),(),False,(url,))
            with TestClient(create_app(config,integration_transport_factory=lambda _:transport,background=False)) as client:
                token=client.post('/api/v1/auth/session',json={'owner_token':config.owner_token}).json()['token']
                headers={'Authorization':'Bearer '+token}
                draft={'url':url,'secret':'synthetic-secret'}
                proof=client.post('/api/v1/integrations/sonarr/connection-test',headers=headers,json=draft).json()['verification']
                client.put('/api/v1/integrations/sonarr',headers=headers,json={**draft,'verification':proof,'mappings':[{'source':'/tv','destination':str(root)}]})
                self.assertEqual(client.post('/api/v1/integrations/sonarr/sync',headers=headers).status_code,200)
                transport.damaged=True
                self.assertEqual(client.post('/api/v1/integrations/sonarr/sync',headers=headers).status_code,400)
                self.assertEqual(len(client.get('/api/v1/library/series',headers=headers).json()),1)
                self.assertTrue(client.get('/api/v1/library/series',headers=headers).json()[0]['available'])
