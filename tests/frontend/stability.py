"""Stage 05.01 development-mode lifecycle regression using disposable owner data."""
import os
import subprocess
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from cryptography.fernet import Fernet
from playwright.sync_api import sync_playwright, expect
from script_backend.api import create_app
from script_backend.security import Config
from tests.frontend.smoke import ROOT, port, wait_for

ROUTES={'Dashboard':'','TV Shows':'series','Movies':'movies','Queue':'queue','History':'history','Integrations':'integrations','AI Engine':'engine','Settings':'settings','Logs':'logs'}
# Chromium 133 ships void scrollTo. Exercise the Promise-returning newer browser API.
SCROLL_PROMISE="""(() => { const scroll = window.scrollTo.bind(window);
window.scrollTo = (...args) => { scroll(...args); return Promise.resolve(); }; })();"""

def main():
    with TemporaryDirectory() as tmp:
        config=Config(Path(tmp)/'data',Fernet.generate_key().decode(),allow_local_setup=True)
        bp,fp=port(),port()
        def start():
            server=uvicorn.Server(uvicorn.Config(create_app(config),host='127.0.0.1',port=bp,log_level='warning',proxy_headers=False))
            thread=threading.Thread(target=server.run,daemon=True)
            thread.start()
            wait_for(lambda:server.started)
            return server,thread
        server,thread=start()
        frontend=subprocess.Popen(['node',str(ROOT/'node_modules/vite/bin/vite.js'),'--host','127.0.0.1','--port',str(fp),'--strictPort'],cwd=ROOT,env={**os.environ,'SCRIPT_BACKEND_URL':f'http://127.0.0.1:{bp}'})
        try:
            import urllib.request
            def ready():
                try:
                    return urllib.request.urlopen(f'http://127.0.0.1:{fp}/',timeout=1).status==200
                except OSError:
                    return False
            wait_for(ready)
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True)
                context=browser.new_context(viewport={'width':1440,'height':900})
                context.add_init_script(SCROLL_PROMISE)
                errors=[]; cleanup_warnings=[]
                def watch(page):
                    page.on('pageerror',lambda err: errors.append(str(err)))
                    page.on('console',lambda msg:cleanup_warnings.append(msg.text) if 'must not return anything besides a function' in msg.text or 'destroy is not a function' in msg.text else None)
                context.on('page',watch)
                page=context.new_page()
                url=f'http://127.0.0.1:{fp}/'
                page.goto(url)
                expect(page.get_by_role('heading',name='Create owner account')).to_be_visible()
                page.get_by_label('Username',exact=True).fill('fixture-owner')
                page.get_by_label('Password',exact=True).fill('synthetic-password-123')
                page.get_by_label('Confirm password',exact=True).fill('synthetic-password-123')
                page.get_by_role('button',name='Create account').click()
                expect(page.get_by_role('button',name='Sign in')).to_be_visible()
                page.get_by_label('Password',exact=True).fill('synthetic-password-123')
                page.get_by_label('Remember me').check()
                page.get_by_role('button',name='Sign in').click()
                def dashboard():
                    expect(page.get_by_role('heading',name='Dashboard',exact=True)).to_be_visible()
                    expect(page.get_by_text('No jobs',exact=True).first).to_be_visible()
                dashboard()
                for _ in range(3):
                    page.reload();dashboard()
                for _ in range(2):
                    for name in ROUTES:
                        page.get_by_role('navigation').get_by_role('link',name=name,exact=True).click()
                        expect(page.get_by_role('heading',name=name,exact=True).first).to_be_visible()
                page.close();page=context.new_page();page.goto(url);dashboard()
                server.should_exit=True;thread.join(15);assert not thread.is_alive()
                page.reload()
                expect(page.get_by_role('alert')).to_be_visible()
                server,thread=start()
                page.get_by_role('button',name='Retry').click();dashboard()
                evidence=Path(os.environ.get('SCRIPT_TEST_EVIDENCE',str(ROOT/'test-results'/'stability')))
                evidence.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=evidence/'en-desktop.png')
                page.set_viewport_size({'width':390,'height':844})
                page.wait_for_timeout(350);page.screenshot(path=evidence/'en-mobile.png')
                page.get_by_role('navigation').get_by_role('link',name='Settings',exact=True).click()
                page.set_viewport_size({'width':1440,'height':900})
                expect(page.get_by_role('heading',name='Appearance')).to_be_visible()
                suffix=page.get_by_label('Output suffix')
                suffix.fill('LOCALTEST')
                page.get_by_role('navigation').get_by_role('link',name='AI Engine',exact=True).click()
                guard=page.get_by_role('dialog')
                expect(guard.get_by_text('Unsaved changes',exact=True)).to_be_visible()
                guard.get_by_role('button',name='Cancel').click()
                expect(suffix).to_have_value('LOCALTEST')
                page.get_by_role('button',name='Save changes').click()
                expect(page.get_by_role('button',name='Save changes')).to_be_disabled()
                expect(page.get_by_text('Saved',exact=True)).to_be_visible()
                page.reload()
                expect(page.get_by_label('Output suffix')).to_have_value('LOCALTEST')
                page.get_by_label('Output suffix').fill('DISCARD')
                page.get_by_role('navigation').get_by_role('link',name='AI Engine',exact=True).click()
                page.get_by_role('dialog').get_by_role('button',name='Discard changes').click()
                expect(page.get_by_role('heading',name='Primary provider')).to_be_visible()
                expect(page.get_by_label('Server URL')).to_have_count(0)
                page.get_by_label('AI provider').select_option('ollama')
                expect(page.get_by_label('Server URL')).to_be_visible()
                page.get_by_label('AI provider').select_option('openai')
                page.get_by_role('navigation').get_by_role('link',name='Settings',exact=True).click()
                if page.get_by_role('dialog').is_visible():
                    page.get_by_role('dialog').get_by_role('button',name='Discard changes').click()
                expect(page.get_by_label('Output suffix')).to_have_value('LOCALTEST')
                page.screenshot(path=evidence/'settings-en-desktop.png')
                page.get_by_text('Advanced Settings',exact=True).click()
                page.screenshot(path=evidence/'settings-advanced-en-desktop.png')
                page.get_by_text('Advanced Settings',exact=True).click()
                page.get_by_role('button',name='العربية',exact=True).click()
                page.screenshot(path=evidence/'settings-ar-desktop.png')
                page.set_viewport_size({'width':390,'height':844})
                page.wait_for_timeout(350)
                page.screenshot(path=evidence/'settings-ar-mobile.png')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
                page.get_by_role('navigation').get_by_role('link',name='الرئيسية',exact=True).click()
                expect(page.get_by_role('heading',name='الرئيسية',exact=True)).to_be_visible()
                page.screenshot(path=evidence/'ar-mobile.png')
                page.set_viewport_size({'width':1440,'height':900})
                page.reload();expect(page.get_by_role('heading',name='الرئيسية',exact=True)).to_be_visible()
                page.wait_for_timeout(350);page.screenshot(path=evidence/'ar-desktop.png')
                assert not errors,errors
                assert not cleanup_warnings,cleanup_warnings
                print('PASS StrictMode development, Promise scrollTo, refresh, all routes, tab reopen, backend restart, EN/AR, zero fatal exceptions and cleanup warnings.')
                browser.close()
        finally:
            frontend.terminate();frontend.wait(10)
            server.should_exit=True;thread.join(15)

if __name__=='__main__':
    main()
