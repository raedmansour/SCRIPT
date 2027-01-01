"""Authenticated, real LAN HTTP subtitle workflows against a disposable mock-provider server."""
import json
import os
from pathlib import Path
import sys
from time import monotonic, sleep

ROOT=Path(__file__).resolve().parents[2]
STEM='Stage.S02E'
OWNER='stage1201-fixture'
PASSWORD='synthetic-stage-password-only'
STARTS=(10,18,26,40,50,62)


def subtitle(language):
    rows=[]
    for i,start in enumerate(STARTS,1):
        text='عبارة عربية تجريبية' if language=='ar' else 'Synthetic source dialogue'
        rows.append(f'{i}\n00:{start//60:02}:{start%60:02},000 --> 00:{(start+3)//60:02}:{(start+3)%60:02},000\n{text} {i}')
    return ('\n\n'.join(rows)+'\n').encode('utf8')


def serve():
    import socket
    import struct
    import subprocess
    from tempfile import TemporaryDirectory
    from datetime import datetime,timezone
    import uvicorn
    from cryptography.fernet import Fernet
    from script_backend.api import create_app
    from script_backend.accounts import Accounts
    from script_backend.security import Config
    from script_engine.subtitles import read_srt
    from tests.automation.test_automation import MediaTransport
    from tests.engine.fixtures import FixtureHandler,MockTransport

    # Opt into the actual host LAN IP and the fixture container's exact gateway.
    gateway=next(row.split()[2] for row in Path('/proc/net/route').read_text().splitlines()[1:] if row.split()[1]=='00000000')
    os.environ['SCRIPT_LOCAL_PROXY_PEERS']=socket.inet_ntoa(struct.pack('<I',int(gateway,16)))
    with TemporaryDirectory() as folder:
        root=Path(folder);media=root/'media';media.mkdir()
        transport=MediaTransport()
        transport.series=[{'id':1,'title':'Stage 12.01 fixture'}]
        transport.episodes=[];transport.files=[]
        for n in (6,7,8,9):
            stem=f'{STEM}{n:02}'
            transport.episodes.append({'id':n,'seriesId':1,'seasonNumber':2,'episodeNumber':n,'episodeFileId':100+n})
            transport.files.append({'id':100+n,'seriesId':1,'path':f'/media/{stem}.mkv'})
            (media/f'{stem}.mkv').touch()
            (media/f'{stem}.ar.srt').write_bytes(subtitle('ar'))
            if n==8:
                (media/f'{stem}.en.srt').write_bytes(subtitle('en'))
        srt=root/'english.srt';srt.write_bytes(subtitle('en'))
        alternate=root/'other.srt';alternate.write_bytes(subtitle('en').replace(b'Synthetic',b'Another'))
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=c=black:s=16x16:r=1:d=66','-i',str(srt),'-i',str(alternate),
                        '-map','0:v','-map','1:s','-map','2:s','-c:v','ffv1','-c:s','srt','-metadata:s:s:0','language=eng',
                        '-metadata:s:s:1','language=eng','-disposition:s:0','0','-disposition:s:1','0',str(media/f'{STEM}07.mkv')],check=True,timeout=30)
        ai=MockTransport(FixtureHandler())
        config=Config(root/'data',Fernet.generate_key().decode(),input_roots=(media,),output_roots=(media,),
                      inference_enabled=True,integration_endpoints=('http://sonarr:8989',))
        app=create_app(config,transport_factory=lambda _:ai,integration_transport_factory=lambda _:transport)
        service=app.state.service;service.initialize()
        Accounts(service.db).setup(OWNER,PASSWORD,PASSWORD)
        service.put_provider('fixture',{'kind':'openai','model':'fixture-model','enabled':True})
        service.credential('fixture','synthetic-fixture-key')
        service.select('fixture','fixture-model')
        service.set_price('fixture','fixture-model',{'currency':'USD','source':'mock','effective_date':datetime.now(timezone.utc).date().isoformat(),
                              'input_per_million':'1','output_per_million':'1','cached_per_million':'1','cache_write_per_million':'1'})
        service.set_budget({'currency':'USD','job':None,'monthly':'2'})
        catalog=app.state.catalog; automation=app.state.automation
        catalog.configure('sonarr','http://sonarr:8989',True,[{'source':'/media','destination':str(media)}],'synthetic-key')
        automation.configure({**automation.configuration(),'startup_scan':False,'periodic_enabled':False,'stable_seconds':1})
        automation.integration_sync('sonarr')
        automation.discovery.reconcile(origin='selection',force=True)
        print('READY synthetic fixture',flush=True)
        uvicorn.run(app,host='0.0.0.0',port=5151,proxy_headers=False,access_log=False)
        for n in (6,7,8):
            source=read_srt(media/f'{STEM}{n:02}.ar.srt')
            output=read_srt(media/f'{STEM}{n:02}.ar.NOIR.srt')
            assert [(c.id,c.timestamp) for c in source.cues]==[(c.id,c.timestamp) for c in output.cues]
        assert not (media/f'{STEM}09.ar.NOIR.srt').exists()
        print(f'PASS three structurally validated NOIR files; {len(ai.requests)} mocked inference requests',flush=True)


def browser():
    from playwright.sync_api import sync_playwright,expect
    origin=os.environ['SCRIPT_STAGE_TEST_URL']
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(headless=True)
        for language,number in [('en',6),('ar',7)]:
            labels=json.loads((ROOT/f'src/locales/{language}.json').read_text(encoding='utf8'))
            page=browser.new_page(viewport={'width':1440,'height':900})
            page.add_init_script(f"localStorage.setItem('script-interface-language','{language}')")
            errors=[]
            page.on('pageerror',lambda err:errors.append(str(err)))
            page.goto(origin)
            assert not page.evaluate('isSecureContext')
            page.get_by_label(labels['Username'],exact=True).fill(OWNER)
            page.get_by_label(labels['Password'],exact=True).fill(PASSWORD)
            page.get_by_role('button',name=labels['Sign in']).click()
            page.wait_for_function("async () => (await fetch('/api/v1/auth/session')).ok")
            page.goto(origin+'/#/series/sonarr:1')
            row=page.get_by_role('row').filter(has_text=f'S02E{number:02}')
            row.get_by_role('button',name=labels['Details'],exact=True).click()
            dialog=page.get_by_role('dialog')
            expect(dialog.get_by_role('heading',name=labels['Subtitle Details'])).to_be_visible()
            group=dialog.get_by_role('group',name=labels['English Subtitles'])
            if language=='en':
                dialog.locator('input[type=file]').nth(2).set_input_files({'name':'upload.srt','mimeType':'application/x-subrip','buffer':subtitle('en')})
                expect(group.get_by_role('button').filter(has_text='custom.srt')).to_have_attribute('aria-pressed','true')
                expect(group.get_by_text(labels['Manual upload'],exact=False)).to_be_visible()
            else:
                expect(page.locator('html')).to_have_attribute('dir','rtl')
                options=group.get_by_role('button').filter(has_text=labels['embedded_extract_available'])
                expect(options).to_have_count(2)
                options.first.click()
                expect(group.get_by_role('button').filter(has_text='script-embedded')).to_have_attribute('aria-pressed','true')
            dialog.get_by_role('button',name=labels['Close'],exact=True).click()
            row.get_by_role('button',name=labels['Process'],exact=True).click()
            deadline=monotonic()+20
            while monotonic()<deadline:
                response=page.request.get(origin+f'/api/v1/library/items/sonarr:item:{number}')
                if response.ok and response.json()['state']=='already-enhanced':
                    assert response.json()['files'][0]['job_state']=='completed'
                    break
                sleep(.2)
            else:
                raise AssertionError(f'Job {number} did not publish')
            if language=='ar':
                page.reload()
                page.get_by_role('button',name=labels['Process remaining'],exact=True).last.click()
                deadline=monotonic()+20
                while monotonic()<deadline:
                    result=page.request.get(origin+'/api/v1/library/items/sonarr:item:8')
                    if result.ok and result.json()['state']=='already-enhanced':
                        break
                    sleep(.2)
                else:
                    raise AssertionError('Process Remaining did not publish')
                missing=page.request.get(origin+'/api/v1/library/items/sonarr:item:9').json()
                assert missing['state']=='english-missing'
            assert not errors,errors
            print(f'PASS authenticated {language} LAN HTTP, subtitle selection, worker publication',flush=True)
            page.close()
        browser.close()


if __name__=='__main__':
    serve() if '--serve' in sys.argv else browser()
