"""Two sequential starts of the same disposable candidate container."""
from pathlib import Path
import json
import subprocess
from cryptography.fernet import Fernet
from unittest.mock import patch
from script_backend.security import Config
from script_backend.service import Service
from script_backend.catalog import Catalog
from script_backend.automation import Automation
from script_backend.jobs import JobManager
from script_engine.subtitles import read_srt
from tests.automation.test_automation import MediaTransport,Clock
from tests.engine.fixtures import srt,MockTransport,FixtureHandler


def main():
    root=Path('/tmp/script-stage1201-restart')
    media=root/'media'; marker=root/'extraction.json'; first=not marker.exists()
    if first:
        root.mkdir();media.mkdir()
        (root/'key').write_text(Fernet.generate_key().decode(),encoding='ascii')
        starts=(10000,18000,26000,40000,50000,62000)
        (media/'Show.ar.srt').write_bytes(srt([(i,t,t+3000,f'عبارة عربية تجريبية {i}') for i,t in enumerate(starts,1)]))
        english=root/'en.srt'
        english.write_bytes(srt([(i,t,t+3000,f'Synthetic source {i}') for i,t in enumerate(starts,1)]))
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=black:s=16x16:r=1:d=66','-i',str(english),
                        '-map','0:v','-map','1:s','-c:v','ffv1','-c:s','srt','-metadata:s:s:0','language=eng',
                        str(media/'Show.mkv')],check=True,timeout=30)
    transport=MediaTransport()
    transport.episodes=[{'id':10,'seriesId':1,'seasonNumber':2,'episodeNumber':6,'episodeFileId':20}]
    transport.files=[{'id':20,'seriesId':1,'path':'/media/Show.mkv'}]
    ai=MockTransport(FixtureHandler())
    config=Config(root/'data',(root/'key').read_text(encoding='ascii'),input_roots=(media,),output_roots=(media,),
                  inference_enabled=True,integration_endpoints=('http://sonarr:8989',))
    service=Service(config,transport_factory=lambda _:ai)
    manager=JobManager(service);manager.start(background=False)
    catalog=Catalog(service,lambda _:transport)
    clock=Clock();automation=Automation(service,catalog,manager,clock)
    try:
        automation.configure({**automation.configuration(),'startup_scan':False,'periodic_enabled':False,'stable_seconds':1})
        automation.start(background=False)
        clock.advance()
        if first:
            catalog.configure('sonarr','http://sonarr:8989',True,[{'source':'/media','destination':str(media)}],'synthetic')
            service.put_provider('fixture',{'kind':'openai','model':'fixture-model','enabled':True})
            service.credential('fixture','synthetic')
            service.select('fixture','fixture-model')
            automation.integration_sync('sonarr')
            view=catalog.detail('sonarr:item:10')
            assert view['state']=='ready',view['state']
            path=media/view['files'][0]['pair']['english']
            marker.write_text(json.dumps({'name':path.name,'digest':read_srt(path).sha256,'mtime':path.stat().st_mtime_ns}),encoding='utf8')
            assert not ai.requests
            print('PASS initial container start extracted and published a persistent SRT')
        else:
            # A new worker/catalog process trusts the validated, identity-bound artifact
            # and does not probe or extract the media again.
            with patch.object(catalog.embedded,'streams',side_effect=AssertionError('Redundant probe after restart')):
                automation.discovery.reconcile(origin='startup',force=True)
                view=catalog.detail('sonarr:item:10')
                assert view['state']=='ready',view['state']
                path=media/view['files'][0]['pair']['english']
                info=json.loads(marker.read_text(encoding='utf8'))
                assert (path.name,read_srt(path).sha256,path.stat().st_mtime_ns)==(info['name'],info['digest'],info['mtime'])
                admission=automation.admit({'kind':'episode','work_ids':[],'item_ids':['sonarr:item:10'],'season':None,'reprocess':False,
                                            'acknowledge_unmatched':False,'request_id':'restart','priority':False},'fixture')
                job=admission['accepted'][0]['job_id']
                assert manager.claim()==job
                manager.run(job)
                done=manager.get(job)
                assert done['state']=='completed',done
                output=read_srt(media/done['receipt']['path']);arabic=read_srt(media/'Show.ar.srt')
                assert [(c.id,c.timestamp) for c in output.cues]==[(c.id,c.timestamp) for c in arabic.cues]
                assert len(list(media.glob('*.script-embedded-*.srt')))==1
                print('PASS restarted container reused one extracted SRT and published structurally valid NOIR via mock worker')
    finally:
        automation.close();manager.close()


if __name__=='__main__':
    main()
