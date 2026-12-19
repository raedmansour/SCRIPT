"""Native local filesystem + real HTTP smoke with mock catalog and AI."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic,sleep,process_time
from datetime import datetime,timezone
import json
import os
import socket
import subprocess

import uvicorn
from cryptography.fernet import Fernet
from script_backend.api import create_app
from script_backend.security import Config
from tests.backend.smoke_runtime import request,stop
from tests.automation.test_automation import MediaTransport
from tests.engine.fixtures import FixtureHandler,MockTransport,srt,response


def wait_for(fn,timeout=20):
    start=monotonic()
    while monotonic()-start<timeout:
        result=fn()
        if result:
            return result,round((monotonic()-start)*1000)
        sleep(.1)
    raise AssertionError('Expected discovery or processing did not finish')


def create_subtitles(media,stem,lang,text):
    path=media/(stem+'.'+lang+'.srt')
    starts=(10000,18000,26000,40000,50000,62000)
    # Simulate a downloader publishing a completed sidecar by rename.
    temp=path.with_suffix('.part')
    temp.write_bytes(srt([(i+1,t,t+3000,f'{text} {i+1}') for i,t in enumerate(starts)]))
    temp.rename(path)
    return path


def start(config,metadata,ai):
    app=create_app(config,transport_factory=lambda _:ai,integration_transport_factory=lambda _:metadata)
    listener=socket.socket()
    listener.bind(('127.0.0.1',0)); listener.listen(128)
    port=listener.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,access_log=False,log_level='warning'))
    thread=Thread(target=server.run,kwargs={'sockets':[listener]})
    begin=monotonic(); thread.start()
    try:
        wait_for(lambda:server.started and thread.is_alive(),10)
    except Exception:
        server.should_exit=True; thread.join(10)
        raise
    return app,server,thread,port,round((monotonic()-begin)*1000)


def main():
    with TemporaryDirectory() as tmp:
        root=Path(tmp); media=root/'media'; media.mkdir()
        for stem in ('Show','Second','Movie'):
            (media/(stem+'.mkv')).touch()
        endpoints=('http://sonarr:8989','http://radarr:7878')
        config=Config(root/'data',Fernet.generate_key().decode(),'smoke-owner-'+'x'*40,(media,),(media,),(),True,endpoints,'sonarr-'+'s'*40)
        metadata=MediaTransport(); handler=FixtureHandler(); ai=MockTransport(lambda req,cancel: response({'data':[{'id':'fixture-model'}]}) if req.method=='GET' else handler(req,cancel))
        app,server,thread,port,startup_ms=start(config,metadata,ai)
        token=None
        originals={}
        try:
            assert request(port,'/ready')[0]==200
            assert request(port,'/automation/status')[0]==401
            token=request(port,'/auth/session','POST',{'owner_token':config.owner_token})[1]['token']
            def call(path,method='GET',data=None):
                status,value=request(port,path,method,data,token)
                assert status in (200,202),(path,status,value)
                return value
            settings=call('/automation/settings')
            settings.update(periodic_enabled=True,scan_minutes=300,fallback_seconds=3600,stable_seconds=1,startup_scan=False)
            call('/automation/settings','PUT',settings)
            wait_for(lambda:call('/automation/status')['watcher']=='native',10)
            assert call('/settings')['preferences']['mode']=='manual'
            for kind,url in zip(('sonarr','radarr'),endpoints):
                draft={'url':url,'secret':'synthetic-integration-key'}
                proof=call('/integrations/'+kind+'/connection-test','POST',{**draft,'authorized':True})['verification']
                call('/integrations/'+kind,'PUT',{**draft,'verification':proof,'mappings':[{'source':'/media','destination':str(media)}]})
                call('/integrations/'+kind+'/sync','POST',{})
            draft={'kind':'openai','model':'fixture-model','secret':'synthetic-ai-key'}
            proof=call('/providers/fixture/connection-test','POST',draft)['verification']
            call('/providers/fixture','PUT',{**draft,'verification':proof})
            call('/selection','PUT',{'provider_id':'fixture','model':'fixture-model'})
            call('/pricing/fixture?model=fixture-model','PUT',{'currency':'USD','source':'smoke fixture','effective_date':datetime.now(timezone.utc).date().isoformat(),'input_per_million':'1','output_per_million':'1','cached_per_million':'1','cache_write_per_million':'1'})
            call('/budget','PUT',{'currency':'USD','job':'2','monthly':'10'})
            assert call('/library/items/sonarr:item:10')['state']=='both-missing'
            # Leave the five-hour periodic scan and one-hour fallback waiting.
            next_scan=call('/automation/status')['scheduler']['next_scan']
            assert (datetime.fromisoformat(next_scan)-datetime.now(timezone.utc)).total_seconds()>4*3600
            ar=create_subtitles(media,'Show','ar','عبارة تجريبية')
            _,arabic_ms=wait_for(lambda:call('/library/items/sonarr:item:10')['state']=='english-missing')
            en=create_subtitles(media,'Show','en','Synthetic show')
            _,manual_ready_ms=wait_for(lambda:call('/library/items/sonarr:item:10')['state']=='ready')
            originals.update({ar:ar.read_bytes(),en:en.read_bytes()})
            assert call('/jobs')==[] and not any(req.method=='POST' for req in ai.requests)
            admitted=call('/automation/admit','POST',{'kind':'episode','item_ids':['sonarr:item:10'],'request_id':'smoke-manual','approved':True,'allow_paid':True})
            assert len(admitted['accepted'])==1,admitted
            job=admitted['accepted'][0]['job_id']
            wait_for(lambda:call('/jobs/'+job)['state']=='completed')
            assert sum(req.method=='POST' for req in ai.requests)==1
            call('/processing-mode','PUT',{'mode':'automatic','allow_paid':True})
            assert len(call('/jobs'))==1
            ar=create_subtitles(media,'Movie','ar','نص سينمائي اصطناعي')
            en=create_subtitles(media,'Movie','en','Distinct synthetic movie')
            originals.update({ar:ar.read_bytes(),en:en.read_bytes()})
            _,auto_admit_ms=wait_for(lambda:len(call('/jobs'))==2)
            wait_for(lambda:all(j['state']=='completed' for j in call('/jobs')))
            assert sum(req.method=='POST' for req in ai.requests)==2
            wait_for(lambda:call('/library/items/radarr:item:1')['state']=='already-enhanced')
            metrics=call('/automation/status')
            assert metrics['watcher']=='native' and metrics['scheduler']['next_scan']==next_scan
            assert metrics['metrics']['automatic_admissions']==1
            assert all(p.read_bytes()==data for p,data in originals.items())
            assert len(list(media.glob('*.NOIR.srt')))==2
            idle_start=process_time(); sleep(2)
            idle=round((process_time()-idle_start)*1000)
            working_set=None
            if os.name=='nt':
                working_set=round(int(subprocess.check_output(['powershell','-NoProfile','-Command',f'(Get-Process -Id {os.getpid()}).WorkingSet64'],text=True).strip())/1024/1024,1)
            print(json.dumps({'startup_ms':startup_ms,'native_watcher':metrics['watcher'],'periodic_minutes':300,'fallback_seconds':3600,
                              'arabic_detection_ms':arabic_ms,'manual_ready_ms':manual_ready_ms,'automatic_admission_ms':auto_admit_ms,
                              'native_metrics':metrics['metrics'],'mock_ai_requests':sum(req.method=='POST' for req in ai.requests),'mock_metadata_requests':len(metadata.calls),
                              'idle_cpu_ms_over_2s':idle,'working_set_mib':working_set,'database_bytes':(config.directory/'script.sqlite3').stat().st_size}))
        finally:
            print(json.dumps({'shutdown_ms':stop(server,thread),'watcher_after_stop':app.state.automation.watcher.status}))
        # A third eligible pair exists after shutdown, and must become backlog.
        create_subtitles(media,'Second','ar','عبارة أخرى')
        create_subtitles(media,'Second','en','Another synthetic source')
        app,server,thread,port,restart_ms=start(config,metadata,ai)
        try:
            wait_for(lambda:request(port,'/library/items/sonarr:item:12',token=token)[1].get('state')=='ready')
            assert len(request(port,'/jobs',token=token)[1])==2
            assert sum(req.method=='POST' for req in ai.requests)==2
            assert request(port,'/settings',token=token)[1]['preferences']['mode']=='automatic'
            print(json.dumps({'restart_ms':restart_ms,'restart_backlog':'ready without inference','mock_ai_requests':sum(req.method=='POST' for req in ai.requests)}))
        finally:
            print(json.dumps({'restart_shutdown_ms':stop(server,thread),'watcher_after_stop':app.state.automation.watcher.status}))


if __name__=='__main__':
    main()
