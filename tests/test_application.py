import tomllib
from pathlib import Path

from streamlit.testing.v1 import AppTest

from app import create_default_workspace, create_workspace
import app as app_module
from core.storage import create_local_workspace


def app():
    return AppTest.from_file(Path(__file__).resolve().parents[1] / 'app.py', default_timeout=15)


def _switch_nav_route(at: AppTest, url_path: str) -> AppTest:
    page_hash = next(
        h for h, info in at._registered_pages.items()
        if info.get('url_pathname') == url_path
    )
    at._page_hash = page_hash
    return at.run()


def test_default_universal_starter_and_real_sample_switch():
    at = app().run()
    assert not at.exception
    w = at.session_state['workspace']
    assert w.mode == 'demo' and w.demo and w.db_path is None
    assert (w.sample_provenance or {}).get('kind') == 'universal_starter_demo'
    assert len(w.rows) >= 100
    assert len(w.load_entries) >= 200
    assert len(w.wellness_entries) >= 200
    # Contains sample.csv weekly dates verbatim (Nov 6, 13, 20, 27)
    sprint_dates = sorted({r.date for r in w.rows.values() if r.athlete_id == 'ATH-01' and r.test == '10 m Sprint'})
    assert len(sprint_dates) == 4

    assert any('UNIVERSAL MULTI-DATE DEMO' in c.value for c in at.sidebar.caption)

    expected_routes = {
        '',
        'workload',
        'academy',
        'analytics',
        'team-monitoring',
        'athletes',
        'testing',
        'reports',
        'data-management',
        'settings',
        'about',
    }
    assert set(at.session_state['_navigation']) == expected_routes
    registered_paths = {info.get('url_pathname') for info in at._registered_pages.values()}
    assert expected_routes.issubset(registered_paths)

    for route in ('workload', 'academy', 'analytics', 'team-monitoring', 'athletes', 'testing', 'reports', 'data-management', 'settings', 'about'):
        _switch_nav_route(at, route)
        assert not at.exception, f'Route {route!r} raised exception: {at.exception}'

    _switch_nav_route(at, 'workload')
    assert any('Load, readiness & availability' in t.value for t in at.title)

    _switch_nav_route(at, 'academy')
    assert any('Academy, maturation & pathway' in t.value for t in at.title)

    # 1-click sidebar switch to Public Open Dataset (SoccerMon CC BY 4.0)
    next(b for b in at.sidebar.button if b.key == 'sb_sw_real').click().run()
    assert not at.exception
    w_real = at.session_state['workspace']
    assert w_real.mode == 'real_sample' and not w_real.demo
    assert any('PUBLIC OPEN DATASET' in c.value and 'SOCCERMON CC BY 4.0' in c.value for c in at.sidebar.caption)
    assert any('SoccerMon' in m.value and 'CC BY 4.0' in m.value for m in at.info)

    # 1-click sidebar switch back to Universal Multi-Date Demo
    next(b for b in at.sidebar.button if b.key == 'sb_sw_universal').click().run()
    assert not at.exception
    assert (at.session_state['workspace'].sample_provenance or {}).get('kind') == 'universal_starter_demo'


def test_local_db_mode_badge_and_banner(tmp_path):
    local_ws = create_local_workspace('Northside FC Academy', preset='football_academy_elite', root=tmp_path)
    at = app()
    at.session_state['workspace'] = local_ws
    at.run()
    assert not at.exception
    assert any('LOCAL CLUB DB · SQLITE' in c.value and 'northside-fc-academy.db' in c.value for c in at.sidebar.caption)
    assert any('LOCAL CLUB DB · SQLITE' in m.value and 'northside-fc-academy.db' in m.value for m in at.info)


def test_demo_overview_and_filter_widgets():
    at = app()
    at.session_state['workspace'] = create_workspace(demo=True)
    at.run()
    assert not at.exception
    assert any('FICTIONAL DEMO' in c.value for c in at.sidebar.caption)
    assert {m.label: m.value for m in at.metric}['Testing records'] == '11'
    at.multiselect(key='global_athletes').select('ATH-01').run()
    assert not at.exception
    assert {m.label: m.value for m in at.metric}['Testing records'] == '7'
    at.multiselect(key='global_units').select('cm').run()
    assert not at.exception
    assert {m.label: m.value for m in at.metric}['Testing records'] == '4'
    assert len(at.get('plotly_chart')) >= 3


def test_empty_workspace():
    at = app()
    at.session_state['workspace'] = create_workspace(demo=False)
    at.run()
    assert not at.exception
    assert any('LOCAL SESSION' in c.value for c in at.sidebar.caption)
    assert {m.label: m.value for m in at.metric}['Testing records'] == '0'
    assert any('No observations' in msg.value for msg in at.info)


def test_separate_workspace_and_local_config():
    demo = create_workspace(demo=True)
    real = create_workspace(demo=False)
    assert demo.rows and demo.demo and demo.mode == 'demo'
    assert not real.rows and not real.confirmed and not real.demo and real.mode == 'memory'
    config = tomllib.loads(Path('.streamlit/config.toml').read_text())
    assert config['server']['address'] == '127.0.0.1'
    assert config['browser']['gatherUsageStats'] is False
    assert config['server']['enableXsrfProtection'] and config['server']['enableCORS']
