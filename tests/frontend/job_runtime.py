"""Authenticated queue/history UI regression with disposable jobs and mock inference."""
import os
import subprocess
import threading

import uvicorn
from cryptography.fernet import Fernet
from playwright.sync_api import expect, sync_playwright

from script_backend.api import create_app
from script_backend.accounts import Accounts
from script_backend.security import Config
from script_engine.errors import EngineError, ErrorCode
from tests.engine.fixtures import FixtureProject, FixtureHandler, MockTransport
from tests.frontend.smoke import ROOT, port, wait_for


def main():
    with FixtureProject() as project:
        transport = MockTransport(FixtureHandler())
        config = Config(project.root/'data', Fernet.generate_key().decode(),
                        input_roots=(project.root,), output_roots=(project.out,), inference_enabled=True)
        app = create_app(config, transport_factory=lambda _:transport, background=False)
        bp, fp = port(), port()
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=bp, log_level='warning', proxy_headers=False))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        wait_for(lambda:server.started)
        frontend = None
        try:
            service, manager = app.state.service, app.state.manager
            Accounts(service.db).setup('fixture-owner','fixture-password','fixture-password')
            service.put_provider('fixture',{'kind':'openai','model':'fixture-model','enabled':True})
            service.credential('fixture','synthetic-fixture-key')
            service.select('fixture','fixture-model')
            service.register_pair('pair',project.a,project.e,project.out,identity_confirmed=True)
            service.register_scope('scope','episode',['pair'])
            completed = service.admit('scope',actor='fixture',approved=True,allow_paid=True)[0]
            assert manager.claim()==completed
            manager.run(completed)
            assert manager.get(completed)['state']=='completed'
            failed = service.admit('scope',actor='fixture',approved=True,allow_paid=True,reprocess=True)[0]
            def failure(request,cancel):
                raise EngineError(ErrorCode.QUOTA,'Synthetic failure')
            transport.handler = failure
            assert manager.claim()==failed
            manager.run(failed)
            assert manager.get(failed)['state']=='failed'
            frontend = subprocess.Popen(['node',str(ROOT/'node_modules/vite/bin/vite.js'),'--host','127.0.0.1','--port',str(fp),'--strictPort'],
                                        cwd=ROOT,env={**os.environ,'SCRIPT_BACKEND_URL':f'http://127.0.0.1:{bp}'})
            url=f'http://127.0.0.1:{fp}/'
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True)
                page=browser.new_page()
                def ready():
                    try: return page.request.get(url).ok
                    except Exception: return False
                wait_for(ready)
                page.goto(url)
                page.get_by_label('Username',exact=True).fill('fixture-owner')
                page.get_by_label('Password',exact=True).fill('fixture-password')
                page.get_by_role('button',name='Sign in').click()
                queue=page.locator('section.panel').filter(has=page.get_by_role('heading',name='Processing queue',exact=True))
                recent=page.locator('section.panel').filter(has=page.get_by_role('heading',name='Recent Activity',exact=True))
                expect(queue.locator('.job-row')).to_have_count(1)
                expect(recent.locator('.history-row')).to_have_count(2)
                expect(queue.get_by_role('alert')).to_have_count(0)
                expect(recent.get_by_role('alert')).to_have_count(0)
                page.get_by_role('navigation').get_by_role('link',name='History').click()
                expect(page.locator('.history-entry')).to_have_count(2)
                page.get_by_role('navigation').get_by_role('link',name='Queue').click()
                row=page.locator('.job-entry').first
                expect(row.get_by_role('button',name='Details')).to_be_visible()
                row.get_by_role('button',name='Details').click()
                expect(row.get_by_text('Request retries:',exact=False)).to_be_visible()
                row.get_by_role('button',name='Retry',exact=True).click()
                dialog=page.get_by_role('dialog')
                expect(dialog).to_be_visible()
                before=len(transport.requests)
                with page.expect_response(lambda r:r.url.endswith(f'/jobs/{failed}/retry')) as result:
                    dialog.get_by_role('button',name='Retry',exact=True).click()
                assert result.value.status==200,result.value.text()
                assert result.value.json()['state']=='queued'
                expect(dialog).not_to_be_visible()
                expect(page.locator('.nav-badge')).to_have_text('1')
                assert len(transport.requests)==before
                browser.close()
            print('PASS authenticated fixture Dashboard queue, Recent activity, History, Queue and Retry admission')
        finally:
            if frontend:
                frontend.terminate()
                frontend.wait(timeout=10)
            server.should_exit=True
            thread.join(timeout=15)


if __name__=='__main__':
    main()
