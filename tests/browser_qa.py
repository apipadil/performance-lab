"""Real Chromium QA against the local server, using QA-only fixtures; no deployment."""
import argparse
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

from openpyxl import load_workbook
from playwright.sync_api import expect, sync_playwright
from pypdf import PdfReader

NAV = {
    'Overview': 'Performance overview',
    'Load & Availability': 'Load, readiness & availability',
    'Academy & Maturation': 'Academy, maturation & pathway',
    'Performance Analytics': 'Performance analytics',
    'Team Monitoring': 'Team monitoring',
    'Athletes & Squads': 'Athlete directory',
    'Testing & Batch Entry': 'Testing & assessment',
    'Reports & IDP': 'Reporting center',
    'Data & Workspaces': 'Data & Workspaces',
    'Settings': 'Workspace settings',
    'About': 'About Performance Lab',
}


def qa(url, artifacts: Path):
    assert urlparse(url).hostname in ('localhost', '127.0.0.1'), 'This check accepts only loopback.'
    artifacts.mkdir(exist_ok=True, parents=True)
    outside, page_errors, failed_local = [], [], []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        print('Chromium', browser.version, flush=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1040}, color_scheme='light')

        def intercept(route):
            if urlparse(route.request.url).netloc != urlparse(url).netloc:
                outside.append(route.request.url)
                route.abort()
            else:
                route.continue_()

        context.route('http*://**/*', intercept)
        page = context.new_page()
        page.on('websocket', lambda ws: outside.append(ws.url) if urlparse(ws.url).netloc != urlparse(url).netloc else None)
        page.on('pageerror', lambda error: page_errors.append(str(error)))
        page.on('response', lambda response: failed_local.append((response.status, response.url)) if response.status >= 400 else None)
        page.set_default_timeout(7500)
        page.goto(url)

        def text(value):
            return page.get_by_text(value, exact=True)

        def settle():
            # Streamlit renders old and new widgets transiently during a rerun.
            # Wait for the connected app's DOM and script state to stay stable.
            page.evaluate('''() => new Promise((resolve, reject) => {
                const app = document.querySelector('[data-testid="stApp"]');
                let quiet;
                const observer = new MutationObserver(arm);
                const limit = setTimeout(() => { observer.disconnect(); reject(Error('App did not settle')); }, 6500);
                function arm() {
                    clearTimeout(quiet);
                    quiet = setTimeout(() => {
                        if (app.dataset.testScriptState !== 'notRunning') return arm();
                        clearTimeout(limit); observer.disconnect(); resolve();
                    }, 240);
                }
                observer.observe(app, {subtree:true, childList:true, attributes:true, attributeFilter:['data-test-script-state','aria-expanded','open','disabled']});
                arm();
            })''')

        def visible(value):
            expect(text(value).first).to_be_visible()

        def check(caption):
            settle()
            checkbox = page.get_by_role('checkbox', name=caption, exact=True)
            expect(checkbox).to_have_count(1)
            expect(text(caption)).to_have_count(1)
            text(caption).click()
            expect(checkbox).to_be_checked()
            settle()

        def button(label):
            return page.get_by_role('button', name=label, exact=True)

        def expand(title):
            summary = text(title)
            group = summary.locator('xpath=ancestor::details[1]')
            if group.get_attribute('open') is None:
                summary.click()
                # Wait for the native expander to stop moving before opening its popovers.
                group.evaluate('async el => { await new Promise(requestAnimationFrame); await Promise.all(el.getAnimations({subtree:true}).filter(a=>a.effect.getTiming().iterations !== Infinity).map(a=>a.finished.catch(()=>{}))); }')
                settle()

        def nav(label):
            page.get_by_test_id('stSidebarNavLink').get_by_text(label, exact=True).click()
            expect(page.get_by_role('heading', name=NAV[label], exact=True)).to_be_visible()
            assert not page.get_by_test_id('stException').count()

        def choose(label, value):
            widget = page.get_by_test_id('stSelectbox').filter(has=text(label))
            expect(page.get_by_test_id('stApp')).to_have_attribute('data-test-script-state', 'notRunning')
            if widget.get_by_role('combobox').input_value() == value:
                return
            combo = widget.get_by_role('combobox')
            combo.scroll_into_view_if_needed()
            combo.fill(value)
            try:
                page.get_by_role('option', name=value, exact=True).click(timeout=3000)
            except Exception:
                print(label, 'widget:', widget.aria_snapshot(), 'visible options:', page.get_by_role('option').all_text_contents(), flush=True)
                page.screenshot(path=artifacts/'selection-failure.png')
                raise
            expect(widget.get_by_role('combobox')).to_have_value(value)
            settle()

        def multi(label, value):
            widget = page.get_by_test_id('stMultiSelect').filter(has=text(label))
            combo = widget.get_by_role('combobox')
            widget.get_by_role('button', name='Open').click()
            expect(combo).to_have_attribute('aria-expanded', 'true')
            combo.fill(value)
            page.get_by_role('option', name=value, exact=True).click()
            expect(widget).to_contain_text(value)
            page.keyboard.press('Escape')
            settle()

        def fill(label, value):
            field = page.get_by_role('textbox', name=label, exact=True)
            field.fill(value)
            expect(field).to_have_value(value)
            field.press('Tab')

        def metric(name, value):
            expect(page.get_by_test_id('stMetric').filter(has=text(name)).get_by_test_id('stMetricValue')).to_have_text(value)

        def choose_radio(value):
            page.get_by_test_id('stRadio').get_by_text(value, exact=True).click()

        def download(label):
            with page.expect_download() as event:
                button(label).click()
            return event.value.path().read_bytes()

        # Cold-start check on bundled real_sample workspace (SoccerMon CC BY 4.0 + SkillCorner Open Data).
        expect(page.get_by_role('heading', name=NAV['Overview'], exact=True)).to_be_visible()
        expect(page.get_by_text('PUBLIC OPEN DATASET · SOCCERMON CC BY 4.0', exact=True)).to_be_visible()
        metric('Testing records', '88')
        metric('Squad Availability', '94%')
        metric('Flagged ACWR Count', '11')
        metric('Open Complaints', '16')
        expect(page.get_by_test_id('stSidebarNavLink')).to_have_count(11)
        expect(page.locator('.js-plotly-plot').first).to_be_visible()
        assert page.evaluate("document.fonts.ready.then(() => Array.from(document.fonts).some(f => f.family === 'Inter' && f.status === 'loaded'))")
        assert page.get_by_test_id('stSidebarNavLink').first.evaluate("e=>getComputedStyle(e,'::before').maskImage.includes('layout-dashboard.svg')")
        assert not button('Deploy').is_visible()
        page.screenshot(path=artifacts/'overview-light.png')
        for name in NAV:
            nav(name)
        nav('Load & Availability')
        metric('Squad Availability', '97.5%')
        metric('Athletes Flagged', '11')
        metric('Open Complaints', '16')
        choose('Squad scope', 'SoccerMon Elite Team A')
        metric('Squad Availability', '94.4%')
        expect(page.locator('.js-plotly-plot').first).to_be_visible()
        nav('Academy & Maturation')
        expect(page.get_by_role('heading', name=NAV['Academy & Maturation'], exact=True)).to_be_visible()
        print('PASS all 11 routes, cold-start real_sample counts, Plotly rendering, local Inter/Lucide, no deploy control', flush=True)

        # Switch to Legacy Fictional Demo (sample.csv) for the 11-row fictional walkthrough.
        nav('Data & Workspaces')
        button('Legacy Fictional Demo (sample.csv)').click()
        settle()
        nav('Overview')
        metric('Testing records', '11')

        nav('Performance Analytics')
        choose('Test and unit', '10 m Sprint · s')
        metric('Latest result', '1.84 s')
        visible('Baseline: 2026-11-06 · Latest: 2026-11-27 · Favorable direction.')
        choose_radio('Compare')
        choose('Chart type', 'Box plot')
        expect(page.locator('.js-plotly-plot').first).to_be_visible()
        choose_radio('Pre/post')
        metric('Paired athletes', '1')
        nav('Team Monitoring')
        check('This test was required once for each scoped roster member during the filtered period.')
        metric('Recorded completion', '100%')
        expect(page.locator('.js-plotly-plot').nth(3)).to_be_visible()
        print('PASS demo longitudinal direction, paired view and team completion/heatmap', flush=True)

        nav('Reports & IDP')
        choose('Export format', 'PDF')
        button('Prepare PDF').click()
        pdf = PdfReader(BytesIO(download('Download PDF')))
        assert 'FICTIONAL DEMO DATA' in pdf.pages[0].extract_text()
        choose('Export format', 'XLSX')
        button('Prepare XLSX').click()
        payload = download('Download XLSX')
        book = load_workbook(BytesIO(payload), read_only=True)
        results = list(book['Results'].values)
        assert len(results) == 8 and {row[1] for row in results[1:]} == {'ATH-01'}
        book.close()
        print('PASS browser PDF and XLSX downloads reopened and contents verified', flush=True)

        nav('Data & Workspaces')
        button('Start empty workspace').click()
        expect(page.get_by_role('heading', name='Import observations (5-column testing CSV)')).to_be_visible()
        uploader = page.get_by_test_id('stFileUploader').filter(has=text('Upload a UTF-8 CSV')).locator('input[type=file]')
        uploader.set_input_files({'name': 'qa-only.csv', 'mimeType': 'text/csv', 'buffer': (
            b'date,athlete_id,test,value,unit\n2026-04-02,QA-1,10 m Sprint,2.15,s\n'
            b'2026-04-02,QA-1,Countermovement Jump,34,cm\n2026-04-02,QA-1,10 m Sprint,abc,s\n')})
        metric('Valid records', '2')
        metric('Rejected records', '1')
        expect(button('Import valid records')).to_be_disabled()
        check('I reviewed the rejected rows and warnings; import only the valid records.')
        button('Import valid records').click()
        visible('Imported 2 observation(s); 1 rejected and not saved.')
        filtered = download('Export filtered observations').decode()
        assert 'QA-1' in filtered and 'abc' not in filtered and 'ATH-01' not in filtered
        print('PASS mixed CSV validation, acknowledgement, isolation, import and CSV download', flush=True)

        nav('Athletes & Squads')
        expand('Add or edit athlete')
        fill('Athlete ID (required)', 'QA-2')
        fill('Name (optional)', 'QA fixture')
        fill('Team', 'QA team')
        button('Save athlete').click()
        visible('2 of 2 athlete profiles shown')
        fill('Search by ID or name', 'QA-2')
        page.get_by_role('textbox', name='Search by ID or name').press('Enter')
        visible('1 of 2 athlete profiles shown')
        visible('QA fixture · QA team')
        expand('Add or edit athlete')
        choose('Profile to edit', 'QA-2')
        expect(page.get_by_role('textbox', name='Athlete ID (required)')).to_be_disabled()
        expect(page.get_by_role('textbox', name='Name (optional)')).to_have_value('QA fixture')
        fill('Position', 'QA position')
        button('Save athlete').click()
        visible('QA fixture · QA team · QA position')
        nav('Testing & Batch Entry')
        choose('Entry test and unit', '10 m Sprint · s')
        fill('Athlete ID', 'QA-2')
        fill('Result in s', '2.55')
        button('Add observation').click()
        expect(page.get_by_test_id('stToast').last).to_contain_text('Observation saved')
        page.get_by_test_id('stButtonGroup').get_by_text('Edit', exact=True).click()
        choose('Choose an observation', 'QA-1 · 10 m Sprint · s · 2026-04-02')
        expect(page.get_by_role('textbox', name='Result in s')).to_have_value('2.15')
        fill('Result in s', '2.07')
        button('Save changes').click()
        expect(page.get_by_test_id('stToast').last).to_contain_text('Observation saved')
        page.get_by_test_id('stButtonGroup').get_by_text('Delete', exact=True).click()
        choose('Choose an observation', 'QA-1 · Countermovement Jump · cm · 2026-04-02')
        visible('Deletion target: QA-1 · Countermovement Jump · cm · 2026-04-02')
        expect(button('Delete observation')).to_be_disabled()
        check('I confirm deletion of this observation.')
        button('Delete observation').click()
        expect(page.get_by_test_id('stToast').last).to_contain_text('Observation deleted')
        nav('Data & Workspaces')
        filtered = download('Export filtered observations').decode()
        assert '2.07' in filtered and '2.55' in filtered and 'Countermovement Jump' not in filtered
        print('PASS athlete create/edit and observation add/edit/guarded delete, verified by CSV readback', flush=True)

        nav('Settings')
        choose('Test definition', '10 m Sprint · s')
        expect(page.get_by_role('textbox', name='Test name', exact=True)).to_be_disabled()
        visible('Current protocol: Not documented')
        fill('Protocol, equipment and version', 'Synthetic QA-only protocol v1')
        fill('SEM (optional)', '0.025')
        fill('Reliability source, unit and population', 'Synthetic QA fixture; seconds, not athlete evidence')
        button('Save definition').click()
        visible('Current protocol: Synthetic QA-only protocol v1')
        ack = 'I verified that all current observations for this definition follow the documented protocol.'
        expect(button('Confirm protocol comparability')).to_be_disabled()
        check(ack)
        button('Confirm protocol comparability').click()
        visible('Protocol confirmed for current observations.')
        nav('Performance Analytics')
        metric('Latest result', '2.07 s')
        expect(text('SEM 0.03 s · MDC95 0.07 s · Source: Synthetic QA fixture; seconds, not athlete evidence')).to_be_visible()
        print('PASS protocol lock/confirmation and SEM/MDC readback', flush=True)

        expand('Workspace filters')
        multi('Filter athlete IDs', 'QA-1')
        multi('Filter units', 's')
        nav('Overview')
        metric('Testing records', '1')
        nav('Data & Workspaces')
        filtered = download('Export filtered observations').decode()
        assert 'QA-1,' in filtered and 'QA-2,' not in filtered
        expand('Clear session / return to demo')
        expect(button('Clear workspace')).to_be_disabled()
        check('I understand this clears the active tab session (saved SQLite files on disk remain intact).')
        button('Clear workspace').click()
        nav('Overview')
        metric('Testing records', '0')
        print('PASS shared athlete/unit filters and guarded clearing', flush=True)

        dark = context.new_page()
        dark.goto(url)
        expect(dark.get_by_role('heading', name=NAV['Overview'], exact=True)).to_be_visible()
        dark.get_by_role('button', name='Main menu').click()
        dark.get_by_role('menuitemradio', name='Dark').click()
        expect(dark.get_by_test_id('stApp')).to_have_css('background-color', 'rgb(16, 23, 34)')
        dark.keyboard.press('Escape')
        expect(dark.locator('.js-plotly-plot').nth(1)).to_be_visible()
        assert dark.get_by_test_id('stSidebarNavLink').first.evaluate("e=>getComputedStyle(e,'::before').maskImage.includes('layout-dashboard.svg')")
        dark.screenshot(path=artifacts/'overview-dark.png')
        if not dark.get_by_role('menu', name='Main menu').is_visible():
            dark.get_by_role('button', name='Main menu').click()
        dark.get_by_role('menuitemradio', name='Light').click()
        expect(dark.get_by_test_id('stApp')).to_have_css('background-color', 'rgb(248, 250, 253)')
        assert not dark.get_by_test_id('stException').count()
        mobile = context.new_page()
        mobile.set_viewport_size({'width': 390, 'height': 844})
        mobile.goto(url)
        expect(mobile.get_by_role('heading', name=NAV['Overview'], exact=True)).to_be_visible()
        expect(mobile.get_by_test_id('stMetric').filter(has=mobile.get_by_text('Testing records', exact=True)).get_by_test_id('stMetricValue')).to_have_text('88')
        expect(mobile.locator('.js-plotly-plot').first).to_be_attached()
        assert mobile.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        mobile.screenshot(path=artifacts/'overview-mobile.png')
        assert not outside, outside
        assert not page_errors, page_errors
        assert not failed_local, failed_local
        print('PASS dark and mobile viewports; no non-loopback requests, browser errors or HTTP error responses', flush=True)
        browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8501')
    parser.add_argument('--artifacts', type=Path, default=Path('browser-artifacts'))
    args = parser.parse_args()
    qa(args.url, args.artifacts)
