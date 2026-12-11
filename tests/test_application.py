import tomllib
from pathlib import Path

from streamlit.testing.v1 import AppTest

from app import create_workspace


def app():
    return AppTest.from_file(Path(__file__).resolve().parents[1] / 'app.py', default_timeout=12)


def test_demo_overview_and_filter_widgets():
    at = app().run()
    assert not at.exception
    assert {m.label:m.value for m in at.metric}['Testing records'] == '11'
    at.multiselect(key='global_athletes').select('ATH-01').run()
    assert not at.exception
    assert {m.label:m.value for m in at.metric}['Testing records'] == '7'
    at.multiselect(key='global_units').select('cm').run()
    assert not at.exception
    assert {m.label:m.value for m in at.metric}['Testing records'] == '4'
    assert len(at.get('plotly_chart')) >= 3


def test_empty_workspace():
    at = app()
    at.session_state['workspace'] = create_workspace(demo=False)
    at.run()
    assert not at.exception
    assert {m.label:m.value for m in at.metric}['Testing records'] == '0'
    assert any('No observations' in msg.value for msg in at.info)


def test_separate_workspace_and_local_config():
    demo = create_workspace(demo=True)
    real = create_workspace(demo=False)
    assert demo.rows and demo.demo and not real.rows and not real.confirmed and not real.demo
    config = tomllib.loads(Path('.streamlit/config.toml').read_text())
    assert config['server']['address'] == '127.0.0.1'
    assert config['browser']['gatherUsageStats'] is False
    assert config['server']['enableXsrfProtection'] and config['server']['enableCORS']
