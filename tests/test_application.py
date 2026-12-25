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


def test_default_real_sample_startup_and_routes(monkeypatch, tmp_path):
    at = app().run()
    assert not at.exception
    w = at.session_state['workspace']
    assert w.mode == 'real_sample'
    assert not w.demo
    assert w.db_path is None
    assert len(w.load_entries) > 0
    assert len(w.wellness_entries) > 0

    assert any('PUBLIC OPEN DATASET' in c.value and 'SOCCERMON CC BY 4.0' in c.value for c in at.sidebar.caption)
    assert any('SoccerMon' in m.value and 'CC BY 4.0' in m.value for m in at.info)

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

    # Fallback to fictional demo when bundled real sample JSON is absent
    monkeypatch.setattr(app_module, 'WORKSPACE_PATH', tmp_path / 'missing_sample.json')
    fallback = create_default_workspace()
    assert fallback.demo and fallback.mode == 'demo' and fallback.rows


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
