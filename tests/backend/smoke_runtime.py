"""Real loopback HTTP smoke test with a temporary database and mocked inference."""
from pathlib import Path
from threading import Thread
from time import monotonic, sleep, process_time
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError
import json
import os
import socket
import subprocess
import sys

import uvicorn
from cryptography.fernet import Fernet
from script_backend.api import create_app
from script_backend.security import Config

sys.path.insert(0,str(Path(__file__).parents[1]/'engine'))
from fixtures import FixtureProject, FixtureHandler, MockTransport, response


def request(port, path, method='GET', data=None, token=None):
    headers={'Content-Type':'application/json'}
    if token:
        headers['Authorization']='Bearer '+token
    url=f'http://127.0.0.1:{port}/api/v1{path}'
    call=Request(url,data=json.dumps(data).encode() if data is not None else None,headers=headers,method=method)
    try:
        with build_opener(ProxyHandler({})).open(call,timeout=5) as result:
            return result.status,json.load(result)
    except HTTPError as exc:
        return exc.code,json.load(exc)


def start(config, transport):
    app=create_app(config,transport_factory=lambda _:transport)
    listener=socket.socket()
    listener.bind(('127.0.0.1',0))
    listener.listen(128)
    port=listener.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,access_log=False,log_level='warning'))
    thread=Thread(target=server.run,kwargs={'sockets':[listener]})
    before=monotonic()
    thread.start()
    while not server.started and thread.is_alive() and monotonic()-before<10:
        sleep(.02)
    if not server.started:
        server.should_exit=True
        thread.join(5)
        raise RuntimeError('Startup failed')
    return app,server,thread,port,round((monotonic()-before)*1000)


def stop(server,thread):
    before=monotonic()
    server.should_exit=True
    thread.join(10)
    assert not thread.is_alive()
    return round((monotonic()-before)*1000)


def main():
    with FixtureProject() as project:
        config=Config(project.root/'data',Fernet.generate_key().decode(),'smoke-'+'x'*40,
                      (project.root,),(project.out,),(),True)
        handler=FixtureHandler()
        transport=MockTransport(lambda req,cancel: response({'data':[{'id':'fixture-model'}]}) if req.method=='GET' else handler(req,cancel))
        app,server,thread,port,start_ms=start(config,transport)
        try:
            assert request(port,'/health')[0]==200
            assert request(port,'/ready')[0]==200
            assert request(port,'/settings')[0]==401
            token=request(port,'/auth/session','POST',{'owner_token':config.owner_token})[1]['token']
            settings=request(port,'/settings',token=token)[1]
            prefs=settings['preferences']; prefs.pop('mode'); prefs['batch_size']=2
            assert request(port,'/settings','PUT',prefs,token)[0]==200
            draft={'kind':'openai','model':'fixture-model','secret':'synthetic-smoke-key'}
            proof=request(port,'/providers/fixture/connection-test','POST',draft,token)[1]['verification']
            assert request(port,'/providers/fixture','PUT',{**draft,'verification':proof},token)[0]==200
            assert request(port,'/selection','PUT',{'provider_id':'fixture','model':'fixture-model'},token)[0]==200
            service=app.state.service
            service.register_pair('pair',project.a,project.e,project.out,identity_confirmed=True)
            service.register_scope('scope','episode',['pair'])
            original=project.a.read_bytes(),project.e.read_bytes()
            status,data=request(port,'/jobs','POST',{'scope_id':'scope','approved':True,'allow_paid':True},token)
            assert status==202,data
            job=data['job_ids'][0]
            deadline=monotonic()+10
            while monotonic()<deadline:
                _,state=request(port,f'/jobs/{job}',token=token)
                if state['state'] in ('completed','failed','blocked-prerequisites','blocked-budget'):
                    break
                sleep(.05)
            assert state['state']=='completed',state
            assert original==(project.a.read_bytes(),project.e.read_bytes())
            assert sum(req.method=='POST' for req in transport.requests)==3
            cpu_start=process_time()
            sleep(2)
            cpu_ms=round((process_time()-cpu_start)*1000)
            working_set=None
            if os.name=='nt':
                working_set=round(int(subprocess.check_output(['powershell','-NoProfile','-Command',f'(Get-Process -Id {os.getpid()}).WorkingSet64'],text=True).strip())/1024/1024,1)
        finally:
            shutdown_ms=stop(server,thread)
        app,server,thread,port,restart_ms=start(config,transport)
        try:
            assert request(port,'/ready')[0]==200
            assert request(port,'/settings',token=token)[1]['preferences']['batch_size']==2
            assert request(port,f'/jobs/{job}',token=token)[1]['state']=='completed'
            assert sum(req.method=='POST' for req in transport.requests)==3
            assert len(list(project.out.glob('*.srt')))==1
            usage=request(port,'/usage',token=token)[1]
            assert usage['usage']['requests']==3
            assert request(port,'/auth/session','DELETE',token=token)[0]==200
            assert request(port,'/settings',token=token)[0]==401
        finally:
            restart_shutdown_ms=stop(server,thread)
        print(json.dumps({'health':200,'readiness':200,'unauthorized':401,'job':'completed',
                          'mock_requests':3,'restart':'persisted job, preferences, usage, session; no repeated request',
                          'startup_ms':start_ms,'shutdown_ms':shutdown_ms,'restart_ms':restart_ms,
                          'restart_shutdown_ms':restart_shutdown_ms,'idle_cpu_ms_over_2s':cpu_ms,
                          'working_set_mib':working_set,'database_bytes':(config.directory/'script.sqlite3').stat().st_size}))


if __name__=='__main__':
    main()
