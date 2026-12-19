"""Real local HTTP smoke using synthetic catalog metadata."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic,sleep
import socket
import uvicorn
from cryptography.fernet import Fernet
from script_backend.api import create_app
from script_backend.security import Config
from tests.backend.smoke_runtime import request,stop
from tests.integrations.test_catalog import FixtureTransport


def main():
    with TemporaryDirectory() as tmp:
        root=Path(tmp); media=root/'media'; media.mkdir()
        url='http://sonarr:8989'
        config=Config(root/'data',Fernet.generate_key().decode(),'owner-'+'z'*40,(media,),(media,),(),False,(url,))
        transport=FixtureTransport()
        app=create_app(config,integration_transport_factory=lambda _:transport)
        sock=socket.socket()
        sock.bind(('127.0.0.1',0)); sock.listen(128)
        port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,access_log=False,log_level='warning'))
        thread=Thread(target=server.run,kwargs={'sockets':[sock]})
        start=monotonic(); thread.start()
        try:
            while not server.started and thread.is_alive() and monotonic()-start<10: sleep(.02)
            assert server.started
            startup=round((monotonic()-start)*1000)
            assert request(port,'/ready')[0]==200
            assert request(port,'/integrations')[0]==401
            token=request(port,'/auth/session','POST',{'owner_token':config.owner_token})[1]['token']
            draft={'url':url,'secret':'synthetic-smoke-key'}
            proof=request(port,'/integrations/sonarr/connection-test','POST',{**draft,'authorized':True},token)[1]['verification']
            assert request(port,'/integrations/sonarr','PUT',{**draft,'verification':proof,'mappings':[{'source':'/tv','destination':str(media)}]},token)[0]==200
            assert request(port,'/integrations/sonarr/sync','POST',{},token)[0]==200
            assert len(request(port,'/library/series',token=token)[1])==1
            assert request(port,'/jobs',token=token)[1]==[]
            assert set(transport.calls)=={'GET'}
            print({'startup_ms':startup,'mock_metadata_requests':len(transport.calls),'ai_requests':0,'database_bytes':(config.directory/'script.sqlite3').stat().st_size})
        finally:
            print({'shutdown_ms':stop(server,thread)})


if __name__=='__main__':
    main()
