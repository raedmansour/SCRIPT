"""Authenticated Stage 06.03 UI checks against the isolated Docker fixture."""
from playwright.sync_api import sync_playwright,expect
from pathlib import Path
import os

URL=os.environ.get('SCRIPT_STAGE_TEST_URL','http://127.0.0.1:15151')


def main():
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page(viewport={'width':1440,'height':900})
        errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(URL)
        page.get_by_label('Username',exact=True).fill('stage-test')
        page.get_by_label('Password',exact=True).fill('fixture-password-only')
        page.get_by_role('button',name='Sign in').click()
        expect(page.get_by_role('heading',name='Dashboard')).to_be_visible()
        page.goto(URL+'/#/series/sonarr:1')
        season2=page.get_by_role('button',name='Season 2')
        expect(season2).to_have_attribute('aria-pressed','true')
        page.get_by_role('button',name='Season 1').click()
        expect(page.get_by_role('button',name='Season 1')).to_have_attribute('aria-pressed','true')
        page.goto(URL+'/#/series')
        page.goto(URL+'/#/series/sonarr:1')
        expect(page.get_by_role('button',name='Season 2')).to_have_attribute('aria-pressed','true')
        page.get_by_role('button',name='Details',exact=True).click()
        dialog=page.get_by_role('dialog')
        expect(dialog.get_by_role('heading',name='Subtitle Details')).to_be_visible()
        for title in ('Enhanced Subtitles','Arabic Subtitles','English Subtitles'):
            expect(dialog.get_by_role('heading',name=title)).to_be_visible()
        expect(dialog.locator('input[type=file]')).to_have_count(3)
        expect(dialog.get_by_role('button',name='Automatic',exact=True)).to_have_count(3)
        expect(dialog.get_by_role('button',name='Clear selection')).to_have_count(0)
        row=dialog.locator('[title="Show.S02E01.ar.NOIR.srt"]')
        expect(row).to_be_enabled()
        row.click()
        expect(row).to_have_attribute('aria-pressed','true')
        dialog.get_by_role('button',name='Automatic',exact=True).first.click()
        expect(dialog.get_by_role('button',name='Automatic',exact=True).first).to_have_attribute('aria-pressed','true')
        box=dialog.bounding_box();assert box['width']>=760
        page.set_viewport_size({'width':390,'height':800})
        box=dialog.bounding_box();assert box['width']<390
        page.set_viewport_size({'width':1440,'height':900})
        page.evaluate("localStorage.setItem('script-interface-language','ar')")
        page.reload()
        expect(page.locator('html')).to_have_attribute('dir','rtl')
        page.locator('button').filter(has_text='التفاصيل').first.click()
        expect(page.get_by_role('dialog').locator('input[type=file]')).to_have_count(3)
        page.goto(URL+'/#/movies/radarr:1')
        page.locator('button').filter(has_text='التفاصيل').first.click()
        expect(page.get_by_role('dialog').locator('input[type=file]')).to_have_count(3)
        assert not errors,errors
        browser.close()
        print('Authenticated English and Arabic, responsive episode/movie dialog, selection and monitored-season navigation passed.')


if __name__=='__main__':
    main()

