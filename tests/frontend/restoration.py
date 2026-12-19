"""Stage 05.04A browser regression, using disposable data and no inference."""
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
from tests.automation.test_automation import MediaTransport
from tests.engine.fixtures import MockTransport, response
from tests.frontend.smoke import ROOT, port, wait_for


def main():
    with TemporaryDirectory() as temp:
        external=MediaTransport()
        external.episodes.extend([{'id':19,'seasonNumber':0,'episodeNumber':1,'seriesId':1,'episodeFileId':20},{'id':18,'seasonNumber':8,'episodeNumber':1,'seriesId':1}])

        model_requests=[]
        def model_listing(request, cancellation):
            model_requests.append(request.method)
            assert request.method=='GET', 'No inference is permitted'
            return response({'data':[{'id':'fixture-model'},{'id':'second-model'}]})

        downloads=Path(temp)/'downloads';downloads.mkdir()
        for stem in ('Show','Second','Movie'):(downloads/(stem+'.mkv')).touch()
        config=Config(Path(temp)/'data',Fernet.generate_key().decode(),input_roots=(downloads,),output_roots=(downloads,),allow_local_setup=True)
        app=create_app(config,transport_factory=lambda _:MockTransport(model_listing),integration_transport_factory=lambda _:external,background=False)
        bp,fp=port(),port()
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=bp,log_level='warning',proxy_headers=False))
        thread=threading.Thread(target=server.run,daemon=True)
        thread.start()
        wait_for(lambda:server.started)
        vite=subprocess.Popen(['node',str(ROOT/'node_modules/vite/bin/vite.js'),'preview','--host','127.0.0.1','--port',str(fp),'--strictPort'],cwd=ROOT,env={**os.environ,'SCRIPT_BACKEND_URL':f'http://127.0.0.1:{bp}'})
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True)
                page=browser.new_page(viewport={'width':1440,'height':900})
                errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                url=f'http://127.0.0.1:{fp}'
                def ready():
                    try: return page.request.get(url).ok
                    except Exception: return False
                wait_for(ready)
                page.goto(url)
                page.get_by_label('Username',exact=True).fill('fixture-owner')
                page.get_by_label('Password',exact=True).fill('fixture-password')
                page.get_by_label('Confirm password',exact=True).fill('fixture-password')
                page.get_by_role('button',name='Create account').click()
                expect(page.get_by_role('button',name='Sign in')).to_be_visible()
                page.get_by_label('Password',exact=True).fill('fixture-password')
                page.get_by_role('button',name='Sign in').click()
                expect(page.get_by_role('heading',name='Dashboard')).to_be_visible()
                expect(page.get_by_role('heading',name='AI consumption')).to_be_visible()
                nav=page.get_by_role('navigation')
                nav.get_by_role('link',name='Integrations').click()
                for service,endpoint in [('Sonarr','http://sonarr:8989'),('Radarr','http://radarr:7878'),('Bazarr','http://bazarr:6767')]:
                    card=page.locator('section.panel').filter(has=page.get_by_role('heading',name=service,exact=True))
                    card.get_by_role('button',name='Configure').click()
                    dialog=page.get_by_role('dialog')
                    dialog.get_by_label('Server URL').fill(endpoint)
                    dialog.get_by_label('API key').fill('fixture-key')
                    dialog.get_by_role('button',name='Test connection').click()
                    dialog.get_by_role('button',name='Save',exact=True).click()
                    expect(card.get_by_role('switch')).to_have_attribute('aria-checked','true')
                    expect(card.get_by_text('Connected',exact=True)).to_be_visible()
                for kind in ('sonarr','radarr'):
                    app.state.catalog.configure(kind,'http://'+kind+(':8989' if kind=='sonarr' else ':7878'),True,[{'source':'/media','destination':str(downloads)}],owner_verified=True)
                    app.state.automation.integration_sync(kind)
                expect(page.locator('.service-mark')).to_have_count(0)
                expect(page.get_by_role('heading',name='Path mappings')).to_have_count(0)
                nav.get_by_role('link',name='Dashboard').click()
                coverage=page.locator('section.panel').filter(has=page.get_by_role('heading',name='Library coverage'))
                expect(coverage.locator('.coverage-legend')).to_contain_text('Missing3')
                expect(coverage.locator('.coverage-number')).to_contain_text('0%')
                expect(page.locator('.integration-mini h3')).to_have_text(['Sonarr','Radarr','Bazarr'])
                nav.get_by_role('link',name='TV Shows').click()
                expect(page.get_by_label('Select title')).to_have_count(0)
                expect(page.get_by_role('button',name='Next',exact=True)).to_have_count(0)
                expect(page.get_by_label('Poster size')).to_have_count(0)
                page.get_by_label('Filter status').select_option('incomplete')
                page.get_by_label('Sort library').select_option('title')
                page.get_by_role('button',name='List',exact=True).click()
                page.get_by_role('textbox',name='Search').fill('Fixture')
                bookmark=page.locator('.library-card-wrap .monitor-bookmark')
                bookmark.click();expect(bookmark).to_have_attribute('aria-pressed','false')
                assert page.url.endswith('#/series')
                bookmark.click();expect(bookmark).to_have_attribute('aria-pressed','true')
                page.get_by_role('heading',name='Fixture series').click()
                expect(page.get_by_role('button',name='Season 1',exact=False)).to_have_attribute('aria-pressed','true')
                expect(page.locator('.season-tabs .season-monitor-card > button:first-child').last).to_contain_text('Specials')
                expect(page.get_by_role('button',name='Season 8',exact=False)).to_have_count(0)
                expect(page.get_by_text('S01E01',exact=True)).to_be_visible()
                expect(page.locator('th').filter(has_text='Generated subtitle')).to_be_visible()
                expect(page.get_by_text('Missing',exact=True).first).to_be_visible()
                page.get_by_role('button',name='Specials',exact=False).click()
                expect(page.get_by_text('S00E01',exact=True)).to_be_visible()
                expect(page.get_by_text('Missing',exact=True).first).to_be_visible()
                monitor=page.locator('.detail-title-monitor .monitor-bookmark')
                monitor.click()
                expect(monitor).to_have_attribute('aria-pressed','false')
                page.locator('.back-link').click()
                expect(page.get_by_label('Filter status')).to_have_value('incomplete')
                expect(page.get_by_label('Sort library')).to_have_value('title')
                expect(page.get_by_role('textbox',name='Search')).to_have_value('Fixture')
                expect(page.locator('.media-list')).to_be_visible()
                page.get_by_role('button',name='Grid',exact=True).click()
                page.set_viewport_size({'width':700,'height':330})
                page.get_by_role('heading',name='Fixture series').scroll_into_view_if_needed()
                scroll=page.evaluate('window.scrollY')
                assert scroll>0
                page.get_by_role('heading',name='Fixture series').click()
                page.locator('.back-link').click()
                expect(page.locator('.media-grid')).to_be_visible()
                wait_for(lambda:abs(page.evaluate('window.scrollY')-scroll)<=3)
                page.set_viewport_size({'width':1440,'height':900})
                page.get_by_label('Filter status').select_option('unmonitored')
                expect(page.get_by_role('heading',name='Fixture series')).to_be_visible()
                page.get_by_role('heading',name='Fixture series').click()
                expect(monitor).to_have_attribute('aria-pressed','false')
                assert page.request.get(url+'/api/v1/jobs').json()==[]
                nav.get_by_role('link',name='Movies').click()
                expect(page.get_by_label('Filter status')).to_have_value('all')
                expect(page.get_by_role('textbox',name='Search')).to_have_value('')
                page.get_by_role('heading',name='Fixture movie').click()
                expect(page.locator('.detail-stats')).to_be_visible()
                expect(page.locator('.season-tabs')).to_have_count(0)
                nav.get_by_role('link',name='AI Engine').click()
                assert not model_requests
                model=page.get_by_label('Model',exact=True)
                key=page.get_by_label('API key')
                key.fill('fixture-key')
                model.click()
                page.get_by_role('option',name='Enter model manually').click()
                dialog=page.get_by_role('dialog')
                dialog.get_by_label('Model name').fill('second-model')
                dialog.get_by_role('button',name='Save',exact=True).click()
                expect(model).to_contain_text('second-model')
                assert abs(key.locator('..').bounding_box()['y']-model.bounding_box()['y'])<1
                page.get_by_role('button',name='Discover models').click()
                expect(page.get_by_text('Model discovery available',exact=True)).to_be_visible()
                dropdown=page.get_by_role('combobox',name='Model')
                dropdown.focus()
                dropdown.press('Enter')
                expect(page.get_by_role('option',name='fixture-model')).to_be_visible()
                page.get_by_role('option',name='fixture-model').click()
                expect(model).to_contain_text('fixture-model')
                page.get_by_role('button',name='Test connection').click()
                page.get_by_role('button',name='Save changes').click()
                expect(key).to_have_value('')
                assert abs(key.locator('..').bounding_box()['y']-model.bounding_box()['y'])<1
                calls=len(model_requests)
                page.reload()
                expect(model).to_contain_text('fixture-model')
                model.click()
                expect(page.get_by_role('option',name='second-model')).to_be_visible()
                page.keyboard.press('Escape')
                assert len(model_requests)==calls
                expect(page.get_by_label('Per-job limit')).to_have_count(0)
                expect(page.get_by_text('Advanced Engine Settings',exact=True)).to_have_count(0)
                expect(page.get_by_role('switch',name='AI Review')).to_have_count(0)
                nav.get_by_role('link',name='Settings').click()
                expect(page.get_by_role('heading',name='Media Folders')).to_be_visible()
                media=Path(temp)/'media'
                media.mkdir()
                page.get_by_label('Local Path',exact=True).fill(str(media))
                page.get_by_role('button',name='Authorize folder').click()
                expect(page.get_by_role('button',name='Remove',exact=True)).to_be_visible()
                assert Path(page.request.get(url+'/api/v1/settings/roots').json()['editable_roots'][0])==media.resolve()
                nav.get_by_role('link',name='Integrations').click()
                expect(page.get_by_role('heading',name='Path mappings')).to_have_count(0)
                card=page.locator('section.panel').filter(has=page.get_by_role('heading',name='Sonarr',exact=True))
                card.get_by_role('button',name='Edit connection').click()
                dialog=page.get_by_role('dialog')
                dialog.get_by_role('button',name='Add mapping').click()
                dialog.get_by_label('Source Path').last.fill('/fixture')
                dialog.get_by_label('Local Path').last.fill(str(media))
                dialog.get_by_role('button',name='Save',exact=True).click()
                expect(dialog).not_to_be_visible()
                assert any(i['mappings'] for i in page.request.get(url+'/api/v1/integrations').json())
                nav.get_by_role('link',name='Settings').click()
                page.get_by_role('button',name='العربية',exact=True).click()
                nav.get_by_role('link',name='المسلسلات',exact=True).click()
                page.get_by_role('heading',name='Fixture series').click()
                expect(page.locator('.season-tabs .season-monitor-card > button:first-child').last).to_contain_text('الحلقات الخاصة')
                expect(page.locator('.detail-title-monitor .monitor-bookmark')).to_be_visible()
                page.set_viewport_size({'width':390,'height':844})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                page.set_viewport_size({'width':1440,'height':900})
                nav.get_by_role('link',name='محرك الترجمة',exact=True).click()
                rtl_model=page.get_by_label('النموذج',exact=True)
                rtl_key=page.get_by_label('مفتاح API',exact=True)
                expect(rtl_model).to_contain_text('fixture-model')
                assert abs(rtl_key.locator('..').bounding_box()['y']-rtl_model.bounding_box()['y'])<1
                rtl_model.click()
                expect(page.get_by_role('option',name='second-model')).to_be_visible()
                page.keyboard.press('Escape')
                assert not errors,errors
                browser.close()
                print('PASS V3.4 live title layouts, specials, monitoring, model picker and persistence, integration cards, and RTL/mobile.')
        finally:
            vite.terminate()
            vite.wait(10)
            server.should_exit=True
            thread.join(15)


if __name__=='__main__':
    main()
