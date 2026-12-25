"""AppTest and persistence tests for ui/workload.py, ui/academy.py, and persist_if_local."""
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from streamlit.testing.v1 import AppTest

from core.catalog import Athlete, TestingWindow as WindowSpec
from core.data import AvailabilityEntry, InjuryEpisode, LoadEntry, Result, WellnessEntry, Workspace
from core.samples import load_real_sample_workspace
from core.storage import create_local_workspace, load_workspace, save_workspace

ROOT = Path(__file__).resolve().parents[1]


def _build_populated_academy_workspace(tmp_path: Path) -> Workspace:
    w = create_local_workspace('Academy Test Club', preset='football_academy_elite', root=tmp_path)
    protocols = {
        ('Height', 'cm'): 'Barefoot stadiometer standing height.',
        ('Sitting Height', 'cm'): 'Standardized box sitting height.',
        ('Body Mass', 'kg'): 'Calibrated scale, morning light kit.',
        ('Countermovement Jump', 'cm'): 'Hands on hips force plate CMJ.',
        ('10 m Sprint', 's'): 'Timing gates at 0m and 10m.',
        ('NordBord Hamstring Left', 'N'): 'Bilateral Nordic peak force protocol.',
        ('NordBord Hamstring Right', 'N'): 'Bilateral Nordic peak force protocol.',
    }
    for key, proto in protocols.items():
        w.catalog[key] = replace(w.catalog[key], protocol=proto)
        w.confirmed.add(key)

    w.windows['pre-2026'] = WindowSpec(
        window_id='pre-2026',
        name='Pre-Season 2026',
        start_date=date(2026, 7, 1),
        end_date=date(2026, 9, 30),
    )

    athletes = [
        Athlete('U15-01', 'Alex One', 'Football', 'U-15', 'MF', date(2012, 1, 15), 'M', squad_id='u15', father_height_cm=180.0, mother_height_cm=166.0),
        Athlete('U15-02', 'Sam Two', 'Football', 'U-15', 'FW', date(2012, 4, 20), 'M', squad_id='u15', father_height_cm=178.0, mother_height_cm=164.0),
        Athlete('U15-03', 'Lee Three', 'Football', 'U-15', 'DF', date(2012, 8, 5), 'M', squad_id='u15'),
        Athlete('U15-04', 'Jo Four', 'Football', 'U-15', 'GK', date(2012, 11, 12), 'M', squad_id='u15'),
        Athlete('U17-01', 'Pat Five', 'Football', 'U-17', 'MF', date(2010, 2, 10), 'M', squad_id='u17'),
        Athlete('U17-02', 'Ray Six', 'Football', 'U-17', 'DF', date(2010, 7, 18), 'M', squad_id='u17'),
        Athlete('FT-01', 'Max Seven', 'Football', 'First Team', 'MF', date(2000, 3, 22), 'M', squad_id='first-team'),
        Athlete('FT-02', 'Ben Eight', 'Football', 'First Team', 'FW', date(1999, 9, 9), 'M', squad_id='first-team'),
    ]
    for a in athletes:
        w.athletes[a.athlete_id] = a

    d1, d2 = date(2026, 7, 5), date(2026, 9, 15)  # 72 days apart (>= 60d velocity threshold)
    obs: list[Result] = [
        # Dated anthropometrics for U15-01 (rapid growth > 7.5 cm/yr)
        Result(d1, 'U15-01', 'Height', 164.0, 'cm'),
        Result(d1, 'U15-01', 'Sitting Height', 84.0, 'cm'),
        Result(d1, 'U15-01', 'Body Mass', 52.0, 'kg'),
        Result(d2, 'U15-01', 'Height', 166.0, 'cm'),
        Result(d2, 'U15-01', 'Sitting Height', 85.0, 'cm'),
        Result(d2, 'U15-01', 'Body Mass', 53.5, 'kg'),
        # U15-02..U15-04 single point for bio-banding
        Result(d2, 'U15-02', 'Height', 170.0, 'cm'),
        Result(d2, 'U15-02', 'Sitting Height', 88.0, 'cm'),
        Result(d2, 'U15-02', 'Body Mass', 58.0, 'kg'),
        Result(d2, 'U15-03', 'Height', 160.0, 'cm'),
        Result(d2, 'U15-04', 'Height', 162.0, 'cm'),
        # Pathway CMJ & Sprint across U-15, U-17, First Team
        Result(d2, 'U15-01', 'Countermovement Jump', 32.0, 'cm'),
        Result(d2, 'U15-02', 'Countermovement Jump', 34.5, 'cm'),
        Result(d2, 'U15-03', 'Countermovement Jump', 31.0, 'cm'),
        Result(d2, 'U15-04', 'Countermovement Jump', 33.0, 'cm'),
        Result(d2, 'U17-01', 'Countermovement Jump', 37.5, 'cm'),
        Result(d2, 'U17-02', 'Countermovement Jump', 39.0, 'cm'),
        Result(d2, 'FT-01', 'Countermovement Jump', 43.0, 'cm'),
        Result(d2, 'FT-02', 'Countermovement Jump', 45.0, 'cm'),
        Result(d2, 'U15-01', '10 m Sprint', 1.88, 's'),
        Result(d2, 'U17-01', '10 m Sprint', 1.79, 's'),
        Result(d2, 'FT-01', '10 m Sprint', 1.70, 's'),
        # Bilateral NordBord pairs
        Result(d1, 'U15-01', 'NordBord Hamstring Left', 340.0, 'N'),
        Result(d1, 'U15-01', 'NordBord Hamstring Right', 360.0, 'N'),
        Result(d2, 'U15-01', 'NordBord Hamstring Left', 310.0, 'N'),
        Result(d2, 'U15-01', 'NordBord Hamstring Right', 390.0, 'N'),
        Result(d2, 'FT-01', 'NordBord Hamstring Left', 460.0, 'N'),
        Result(d2, 'FT-01', 'NordBord Hamstring Right', 445.0, 'N'),
    ]
    w.add(obs, preserve_confirmed=True)

    # 35 days of LoadEntry + WellnessEntry
    start = date(2026, 8, 12)
    for offset in range(35):
        day = start + timedelta(days=offset)
        # U15-01: steady then acute spike on last 4 days
        srpe_1 = 900.0 if offset >= 31 else (0.0 if offset % 7 == 6 else 350.0)
        if offset % 7 != 6:
            if offset == 20:
                # GPS-only missing sRPE day
                e1 = LoadEntry(day, 'U15-01', 'Training', 'AM', total_distance_m=5200.0, hsr_distance_m=420.0)
            else:
                e1 = LoadEntry(day, 'U15-01', 'Training', 'AM', duration_min=60.0, rpe=srpe_1 / 60.0, srpe_au=srpe_1, total_distance_m=6000.0)
            w.load_entries[e1.key] = e1
        if offset % 7 != 6:
            e2 = LoadEntry(day, 'U15-02', 'Training', 'AM', duration_min=60.0, rpe=5.0, srpe_au=300.0, total_distance_m=5500.0)
            w.load_entries[e2.key] = e2
        # Wellness with variance and a sharp final-day drop for U15-01
        if offset == 34:
            we1 = WellnessEntry(day, 'U15-01', sleep_quality=1.0, fatigue=1.0, soreness=2.0, stress=2.0, mood=2.0)
        else:
            base = 4.0 if offset % 2 == 0 else 3.0
            we1 = WellnessEntry(day, 'U15-01', sleep_quality=base, fatigue=base, soreness=base, stress=base, mood=base)
        w.wellness_entries[we1.key] = we1
        we2 = WellnessEntry(day, 'U15-02', sleep_quality=4.0, fatigue=3.5, soreness=4.0, stress=4.0, mood=4.0)
        w.wellness_entries[we2.key] = we2

    end_day = start + timedelta(days=34)
    w.availability_entries[(end_day, 'U15-02')] = AvailabilityEntry(end_day, 'U15-02', 'Available')
    w.injury_episodes['INJ-001'] = InjuryEpisode(
        episode_id='INJ-001',
        athlete_id='U15-01',
        onset_date=start + timedelta(days=10),
        rtt_date=start + timedelta(days=18),
        rtp_date=start + timedelta(days=23),
        body_region='Hamstring',
        side='Left',
        mechanism='Non-Contact',
        context='Training',
        clinical_clearance_noted=True,
        notes='PRIVATE_DO_NOT_LEAK_NOTE',
    )
    w.injury_episodes['INJ-002'] = InjuryEpisode(
        episode_id='INJ-002',
        athlete_id='U15-03',
        onset_date=start + timedelta(days=30),
        body_region='Ankle/Foot',
        side='Right',
        mechanism='Contact',
        context='Match',
        notes='PRIVATE_OPEN_NOTE',
    )
    save_workspace(w)
    return w


def test_workload_and_academy_pages_render_on_real_sample():
    script = """
import streamlit as st
from core.samples import load_real_sample_workspace
from ui.workload import workload_page
from ui.academy import academy_page

w = load_real_sample_workspace()
workload_page(w, list(w.rows.values()))
academy_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    assert len(at.metric) >= 4
    assert len(at.get('plotly_chart')) >= 1
    body_text = ' '.join(
        [el.value for el in at.info]
        + [el.value for el in at.caption]
        + [el.value for el in at.markdown]
        + [el.body for el in at.get('html') if hasattr(el, 'body')]
    )
    assert 'self-reported' in body_text.lower()
    assert 'not predict injury' in body_text.lower() or 'do not predict injury' in body_text.lower()


def test_workload_and_academy_pages_render_on_populated_academy_local_db(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
from core.storage import load_workspace
from ui.workload import workload_page
from ui.academy import academy_page

w = load_workspace(Path(r"{db_file}"))
workload_page(w, list(w.rows.values()))
academy_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    assert len(at.metric) >= 10
    assert len(at.get('plotly_chart')) >= 5
    # Verify private injury notes are never rendered into visible text elements
    all_text = ' '.join(
        str(getattr(el, 'value', '')) + ' ' + str(getattr(el, 'body', ''))
        for collection in (at.markdown, at.caption, at.info, at.warning, at.text, at.get('html'))
        for el in collection
    )
    assert 'PRIVATE_DO_NOT_LEAK_NOTE' not in all_text
    assert 'PRIVATE_OPEN_NOTE' not in all_text


def test_persist_if_local_only_writes_local_db(tmp_path):
    from ui.common import persist_if_local

    # No-op for memory, demo, real_sample, and local_db without db_path
    for mode in ('memory', 'demo', 'real_sample'):
        w = Workspace(mode=mode, db_path=str(tmp_path / f'{mode}.db'))
        persist_if_local(w)
        assert not (tmp_path / f'{mode}.db').exists()

    no_path = Workspace(mode='local_db', db_path=None)
    persist_if_local(no_path)  # should not raise or create files

    # Real local_db persists edits cleanly
    w = create_local_workspace('Persist Check', preset='multisport_blank', root=tmp_path)
    w.availability_entries[(date(2026, 9, 1), 'ATH-99')] = AvailabilityEntry(
        date(2026, 9, 1), 'ATH-99', 'Modified'
    )
    persist_if_local(w)
    reloaded = load_workspace(Path(w.db_path))
    assert (date(2026, 9, 1), 'ATH-99') in reloaded.availability_entries
    assert reloaded.availability_entries[(date(2026, 9, 1), 'ATH-99')].status == 'Modified'


def test_workload_and_academy_handle_empty_memory_workspace():
    script = """
from core.data import Workspace
from ui.workload import workload_page
from ui.academy import academy_page

w = Workspace(mode='memory')
workload_page(w, [])
academy_page(w, [])
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    assert len(at.info) >= 2


def test_workload_warns_when_bilateral_pair_unconfirmed(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    w.confirmed.discard(('NordBord Hamstring Left', 'N'))
    save_workspace(w)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
from core.storage import load_workspace
from ui.workload import workload_page

w = load_workspace(Path(r"{db_file}"))
workload_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    assert any('protocol' in warn.value.lower() and 'confirm' in warn.value.lower() for warn in at.warning)


def test_workload_local_db_forms_persist_availability_and_injury(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
import streamlit as st
from core.storage import load_workspace
from ui.workload import workload_page

if 'w' not in st.session_state:
    st.session_state['w'] = load_workspace(Path(r"{db_file}"))
workload_page(st.session_state['w'], list(st.session_state['w'].rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    # Initial availability: 7/8 = 87.5% (U15-03 has open INJ-002), 1 active injury
    init_metrics = {m.label: m.value for m in at.metric}
    assert init_metrics['Squad Availability'] == '87.5%'
    assert init_metrics['Active Injuries'] == '1'

    # Submit availability form — rerun must immediately refresh KPIs and render flash notice
    avail_btn = next(b for b in at.button if 'Save availability' in b.label)
    avail_sel = next(s for s in at.selectbox if s.key == 'wl_avail_status')
    avail_sel.select('Modified')
    avail_btn.click().run()
    assert not at.exception
    after_avail = {m.label: m.value for m in at.metric}
    assert after_avail['Squad Availability'] == '75.0%'
    assert any('Saved availability' in s.value for s in at.success)

    # Submit new injury episode form — rerun must immediately refresh Active Injuries count
    inj_btn = next(b for b in at.button if 'Log injury episode' in b.label)
    inj_btn.click().run()
    assert not at.exception
    after_inj = {m.label: m.value for m in at.metric}
    assert after_inj['Active Injuries'] == '2'
    assert any('Logged episode' in s.value for s in at.success)

    reloaded = load_workspace(Path(db_file))
    assert any(e.status == 'Modified' for e in reloaded.availability_entries.values())
    assert len(reloaded.injury_episodes) == 3


def test_lab_css_contains_workload_and_academy_nav_icons():
    css = (ROOT / 'styles' / 'lab.css').read_text(encoding='utf-8')
    assert '[href$="/workload"]' in css
    assert '[href$="/academy"]' in css
    assert '/app/static/' in css


def test_injury_update_form_switch_does_not_leak_stale_state(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
import streamlit as st
from core.storage import load_workspace
from ui.workload import workload_page

if 'w' not in st.session_state:
    st.session_state['w'] = load_workspace(Path(r"{db_file}"))
workload_page(st.session_state['w'], list(st.session_state['w'].rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    # Initial selection INJ-001 is closed with RTT, RTP, and clearance=True
    assert next(s for s in at.selectbox if s.key == 'wl_inj_edit_id').value == 'INJ-001'
    assert next(c for c in at.checkbox if c.key == 'wl_edit_has_rtt_INJ-001').value is True
    assert next(c for c in at.checkbox if c.key == 'wl_edit_has_rtp_INJ-001').value is True
    assert next(c for c in at.checkbox if c.key == 'wl_edit_clear_INJ-001').value is True

    # Switch to open episode INJ-002 — fresh namespaced widgets must reflect INJ-002 defaults
    next(s for s in at.selectbox if s.key == 'wl_inj_edit_id').select('INJ-002').run()
    assert not at.exception
    assert next(c for c in at.checkbox if c.key == 'wl_edit_has_rtt_INJ-002').value is False
    assert next(c for c in at.checkbox if c.key == 'wl_edit_has_rtp_INJ-002').value is False
    assert next(c for c in at.checkbox if c.key == 'wl_edit_clear_INJ-002').value is False

    # Submitting update on INJ-002 must preserve None/None/False and leave INJ-001 closed
    next(b for b in at.button if 'Update injury episode' in b.label).click().run()
    assert not at.exception
    reloaded = load_workspace(Path(db_file))
    assert reloaded.injury_episodes['INJ-002'].rtt_date is None
    assert reloaded.injury_episodes['INJ-002'].rtp_date is None
    assert reloaded.injury_episodes['INJ-002'].clinical_clearance_noted is False
    assert reloaded.injury_episodes['INJ-001'].rtp_date is not None
    assert reloaded.injury_episodes['INJ-001'].clinical_clearance_noted is True


def test_bilateral_chart_hovertemplate_has_no_double_braces(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
from core.storage import load_workspace
from ui.workload import workload_page

w = load_workspace(Path(r"{db_file}"))
workload_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    charts = at.get('plotly_chart')
    assert charts
    for el in charts:
        spec = el.proto.spec if hasattr(el.proto, 'spec') else str(el.proto)
        assert '{{' not in spec


def test_biobanding_tab_flags_unconfirmed_anthro_protocol(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    w.confirmed.discard(('Height', 'cm'))
    save_workspace(w)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
from core.storage import load_workspace
from ui.academy import academy_page

w = load_workspace(Path(r"{db_file}"))
academy_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    next(s for s in at.selectbox if s.key == 'acad_squad_select').select('u15').run()
    assert not at.exception
    assert any('bio-band' in warn.value.lower() and 'unconfirmed' in warn.value.lower() for warn in at.warning)
    assert any('rapid-growth velocity alerts are disabled' in warn.value.lower() for warn in at.warning)

    # Enable bio-banded peer table and confirm Maturation Status column shows Unconfirmed with no pooled stats
    next(c for c in at.checkbox if c.key == 'acad_bb_confirm').check().run()
    assert not at.exception
    dfs = at.dataframe
    assert any('Maturation Status' in df.value.columns for df in dfs)
    bb_df = next(df.value for df in dfs if 'Maturation Status' in df.value.columns)
    assert set(bb_df['Maturation Status']) == {'Unconfirmed'}
    assert bb_df['Band Median'].isna().all()
    assert bb_df['Within-Band Pct'].isna().all()


def test_growth_warning_scopes_to_sitting_or_mass_when_height_confirmed(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    w.confirmed.discard(('Sitting Height', 'cm'))
    save_workspace(w)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
from core.storage import load_workspace
from ui.academy import academy_page

w = load_workspace(Path(r"{db_file}"))
academy_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    next(s for s in at.selectbox if s.key == 'acad_squad_select').select('u15').run()
    assert not at.exception
    assert any('sitting height or body mass' in warn.value.lower() for warn in at.warning)
    assert not any('rapid-growth velocity alerts are disabled' in warn.value.lower() for warn in at.warning)


def test_pathway_focal_athlete_direction_wording(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
from core.storage import load_workspace
from ui.academy import academy_page

w = load_workspace(Path(r"{db_file}"))
academy_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception

    # Higher-is-better: CMJ (U15-01 = 32.00 cm vs U-17 median = 38.25 cm -> below by 6.25, needs +6.25)
    next(s for s in at.selectbox if s.key == 'acad_pathway_test').select(('Countermovement Jump', 'cm')).run()
    next(s for s in at.selectbox if s.key == 'acad_pathway_focal').select('U15-01').run()
    assert not at.exception
    html_text = ' '.join(el.body for el in at.get('html') if hasattr(el, 'body'))
    assert '6.25 cm below U-17 median' in html_text
    assert 'needs +6.25 cm to match' in html_text

    # Lower-is-better: 10 m Sprint (U15-01 = 1.88 s vs U-17 median = 1.79 s -> slower by 0.09, needs -0.09)
    next(s for s in at.selectbox if s.key == 'acad_pathway_test').select(('10 m Sprint', 's')).run()
    next(s for s in at.selectbox if s.key == 'acad_pathway_focal').select('U15-01').run()
    assert not at.exception
    html_text = ' '.join(el.body for el in at.get('html') if hasattr(el, 'body'))
    assert '0.09 s slower than U-17 median' in html_text
    assert 'needs -0.09 s to match' in html_text


def test_missing_metric_latest_day_not_flagged_as_spike_in_guidance(tmp_path):
    w = create_local_workspace('Missing Latest Test', preset='football_academy_elite', root=tmp_path)
    w.athletes['ATH-01'] = Athlete('ATH-01', 'One', 'Football', 'U-17', 'MF', squad_id='u17')
    start = date(2026, 8, 1)
    for offset in range(30):
        day = start + timedelta(days=offset)
        srpe = 1200.0 if offset >= 26 else 300.0
        entry = LoadEntry(day, 'ATH-01', 'Training', 'AM', duration_min=60.0, rpe=srpe / 60.0, srpe_au=srpe)
        w.load_entries[entry.key] = entry
    # Day 31: GPS-only session with srpe_au=None -> carried-forward ewma_acwr > 1.50 must NOT fire spike guidance
    missing_day = start + timedelta(days=30)
    gps_only = LoadEntry(missing_day, 'ATH-01', 'Training', 'AM', total_distance_m=5100.0)
    w.load_entries[gps_only.key] = gps_only
    save_workspace(w)
    db_file = str(Path(w.db_path).resolve())

    script = f"""
from pathlib import Path
from core.storage import load_workspace
from ui.workload import workload_page

w = load_workspace(Path(r"{db_file}"))
workload_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    metric_map = {m.label: m.value for m in at.metric}
    assert metric_map['Athletes Flagged'] == '0'
    html_text = ' '.join(el.body for el in at.get('html') if hasattr(el, 'body')).lower()
    assert 'acute workload spike' not in html_text
    assert 'no active acwr or monotony flags' in html_text


def test_operations_settings_and_idp_reports_render_on_local_db(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
import streamlit as st
from core.storage import load_workspace
from ui.common import shared_filters
from ui.operations import athletes_page, testing_page, data_page
from ui.admin import settings, reports_page
from ui.analytics import overview, team

if 'w' not in st.session_state:
    st.session_state['w'] = load_workspace(Path(r"{db_file}"))
w = st.session_state['w']
rows = shared_filters(w)
overview(w, rows)
team(w, rows)
athletes_page(w, rows)
testing_page(w, rows)
data_page(w, rows, lambda demo=False: None)
settings(w)
reports_page(w, rows)
"""
    at = AppTest.from_string(script, default_timeout=20).run()
    assert not at.exception

    # Sidebar squad filter must exist alongside all original global_* filters
    multiselect_keys = {ms.key for ms in at.multiselect}
    assert {
        'global_athletes',
        'global_squads',
        'global_categories',
        'global_tests',
        'global_units',
    }.issubset(multiselect_keys)

    all_text = ' '.join(
        [str(getattr(el, 'value', '')) for col in (at.markdown, at.caption, at.info, at.warning, at.text, at.subheader, at.header) for el in col]
        + [str(getattr(el, 'label', '')) for col in (at.button, at.checkbox, at.selectbox, at.radio, at.segmented_control, at.download_button, at.metric) for el in col]
        + [' '.join(map(str, getattr(el, 'options', ()))) for col in (at.segmented_control, at.radio, at.selectbox) for el in col]
        + [str(getattr(el, 'body', '')) for el in at.get('html')]
    ).lower()

    # Check Overview Readiness & Workload Snapshot, SQLite Workspace Manager, Station Batch Entry, IDP, Batch ZIP, FASE Lab
    metric_labels = {m.label for m in at.metric}
    assert {'Squad Availability', 'Flagged ACWR Count', 'Active Injury Episodes'}.issubset(metric_labels)
    assert 'local club workspace' in all_text
    assert 'station batch entry' in all_text
    assert '1-page player idp' in all_text
    assert 'squad batch idp' in all_text
    assert 'fase lab' in all_text

    # Verify private fields never leak into rendered page text
    assert 'PRIVATE_DO_NOT_LEAK_NOTE' not in all_text
    assert 'PRIVATE_OPEN_NOTE' not in all_text
    assert 'private_do_not_leak_note' not in all_text

    # Exercise 1-Page Player IDP PDF & Squad Batch IDP (.zip) preparation buttons
    next(b for b in at.button if b.key == 'btn_prep_idp').click().run()
    assert not at.exception
    next(b for b in at.button if b.key == 'btn_prep_batch_idp').click().run()
    assert not at.exception
    dl_labels = {d.label for d in at.get('download_button')}
    assert 'Download 1-Page Player IDP PDF' in dl_labels
    assert 'Download Squad Batch IDP (.zip)' in dl_labels
    assert 'Download FASE Lab Coach Lab Bridge (.csv)' in dl_labels
    # Real player names are enabled by default in the local club UI
    assert next(c for c in at.checkbox if c.key == 'idp_inc_identity').value is True
    assert next(c for c in at.checkbox if c.key == 'batch_idp_identity').value is True
    assert next(c for c in at.checkbox if c.key == 'faselab_real_names').value is True


def test_read_only_real_sample_blocks_write_forms():
    script = """
from core.samples import load_real_sample_workspace
from ui.operations import athletes_page, testing_page, data_page
from ui.admin import settings

w = load_real_sample_workspace()
rows = list(w.rows.values())
athletes_page(w, rows)
testing_page(w, rows)
data_page(w, rows, lambda demo=False: None)
settings(w)
"""
    at = AppTest.from_string(script, default_timeout=20).run()
    assert not at.exception
    button_labels = {b.label for b in at.button}
    assert 'Save athlete' not in button_labels
    assert 'Add observation' not in button_labels
    assert 'Import valid records' not in button_labels
    assert 'Save definition' not in button_labels
    assert 'Save preferences' not in button_labels


def test_shared_filters_squads_filters_observations(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
from core.storage import load_workspace
from ui.common import shared_filters
from ui.analytics import overview

w = load_workspace(Path(r"{db_file}"))
rows = shared_filters(w)
overview(w, rows)
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    assert {m.label: m.value for m in at.metric}['Athletes tested'] == '8'
    at.multiselect(key='global_squads').select('First Team').run()
    assert not at.exception
    assert {m.label: m.value for m in at.metric}['Athletes tested'] == '2'


def test_athlete_form_and_settings_persist_to_sqlite(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    db_file = str(Path(w.db_path).resolve())

    # 1. Update athlete maturation fields & squad via athletes_page
    ath_script = f"""
from pathlib import Path
import streamlit as st
from core.storage import load_workspace
from ui.operations import athletes_page

if 'w' not in st.session_state:
    st.session_state['w'] = load_workspace(Path(r"{db_file}"))
w = st.session_state['w']
athletes_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(ath_script, default_timeout=15).run()
    assert not at.exception
    at.selectbox(key='ath_edit_target').select('U15-03').run()
    at.text_input(key='a_sit_U15-03').set_value('82.5')
    at.text_input(key='a_fh_U15-03').set_value('179.0')
    at.text_input(key='a_mh_U15-03').set_value('165.0')
    next(b for b in at.button if 'Save athlete' in b.label).click().run()
    assert not at.exception
    assert not at.error

    reloaded = load_workspace(Path(db_file))
    assert reloaded.athletes['U15-03'].sitting_height_cm == 82.5
    assert reloaded.athletes['U15-03'].father_height_cm == 179.0
    assert reloaded.athletes['U15-03'].mother_height_cm == 165.0
    assert reloaded.athletes['U15-03'].team == 'U-15'

    # 2. Update Load/ACWR thresholds & add Squad via settings(w)
    set_script = f"""
from pathlib import Path
import streamlit as st
from core.storage import load_workspace
from ui.admin import settings

if 'w' not in st.session_state:
    st.session_state['w'] = load_workspace(Path(r"{db_file}"))
settings(st.session_state['w'])
"""
    at_set = AppTest.from_string(set_script, default_timeout=15).run()
    assert not at_set.exception
    at_set.radio(key='settings_section').set_value('Squads & Pathway').run()
    at_set.text_input(key='sq_id_new').set_value('u14')
    at_set.text_input(key='sq_name_new').set_value('U-14')
    next(b for b in at_set.button if 'Save squad' in b.label).click().run()
    assert not at_set.exception
    assert not at_set.error

    at_set.radio(key='settings_section').set_value('Bilateral Pairs & Thresholds').run()
    next(n for n in at_set.number_input if n.label == 'ACWR high spike bound').set_value(1.60)
    next(b for b in at_set.button if 'Save load & growth thresholds' in b.label).click().run()
    assert not at_set.exception
    assert not at_set.error

    reloaded2 = load_workspace(Path(db_file))
    assert 'u14' in reloaded2.squads
    assert reloaded2.squads['u14'].name == 'U-14'
    assert reloaded2.preferences.load_thresholds.acwr_high == 1.60


def test_station_batch_entry_renders_both_workflows(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
import streamlit as st
from core.storage import load_workspace
from ui.operations import testing_page

if 'w' not in st.session_state:
    st.session_state['w'] = load_workspace(Path(r"{db_file}"))
w = st.session_state['w']
testing_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    at.segmented_control(key='testing_action').set_value('Station Batch Entry').run()
    assert not at.exception
    assert any('All entries in this session follow the documented protocol' in c.label for c in at.checkbox)
    assert any(b.key == 'btn_save_batch_phys' for b in at.button)

    at.radio(key='batch_station_mode').set_value('Daily Load / Wellness Quick Entry (Squad × Date)').run()
    assert not at.exception
    assert any(b.key == 'btn_save_batch_wl' for b in at.button)


def test_station_batch_entry_guard_keys_change_with_squad_date_and_test(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
import streamlit as st
from core.storage import load_workspace
from ui.operations import testing_page

if 'w' not in st.session_state:
    st.session_state['w'] = load_workspace(Path(r"{db_file}"))
w = st.session_state['w']
testing_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    at.segmented_control(key='testing_action').set_value('Station Batch Entry').run()

    proto_cb_1 = next(c for c in at.checkbox if c.key and c.key.startswith('batch_phys_proto_'))
    key_1 = proto_cb_1.key
    proto_cb_1.check().run()
    assert next(c for c in at.checkbox if c.key == key_1).value is True

    # Switching squad must produce a brand-new unchecked guard key
    at.selectbox(key='batch_squad_select').select('u15').run()
    proto_cb_2 = next(c for c in at.checkbox if c.key and c.key.startswith('batch_phys_proto_'))
    assert proto_cb_2.key != key_1
    assert proto_cb_2.value is False

    # Switching date must produce a brand-new unchecked guard key
    proto_cb_2.check().run()
    at.date_input(key='batch_phys_date').set_value(date(2026, 9, 10)).run()
    proto_cb_3 = next(c for c in at.checkbox if c.key and c.key.startswith('batch_phys_proto_'))
    assert proto_cb_3.key != proto_cb_2.key
    assert proto_cb_3.value is False

    # Switching test series must produce a brand-new unchecked guard key
    proto_cb_3.check().run()
    at.selectbox(key='batch_phys_series').select(('Countermovement Jump', 'cm')).run()
    proto_cb_4 = next(c for c in at.checkbox if c.key and c.key.startswith('batch_phys_proto_'))
    assert proto_cb_4.key != proto_cb_3.key
    assert proto_cb_4.value is False


def test_faselab_bridge_empty_rows_does_not_export_unfiltered_workspace(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    db_file = str(Path(w.db_path).resolve())
    script = f"""
from pathlib import Path
import streamlit as st
from core.storage import load_workspace
from ui.admin import reports_page

if 'w' not in st.session_state:
    st.session_state['w'] = load_workspace(Path(r"{db_file}"))
reports_page(st.session_state['w'], [])
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    dl = next(d for d in at.get('download_button') if d.key == 'dl_faselab_csv')
    assert dl.disabled is True
    assert any('no testing observations in the current filter scope' in c.value.lower() for c in at.caption)
    # Ensure no workspace athlete IDs leaked into any FASE Lab protocol warning or download prompt
    assert not at.warning


def test_daily_load_quick_entry_srpe_partial_edit_and_gps_only_preserve():
    from ui.operations import _build_batch_load_entry

    day = date(2026, 9, 1)
    existing = LoadEntry(
        obs_date=day,
        athlete_id='U15-01',
        session_type='Training',
        session_label='Main',
        duration_min=60.0,
        rpe=5.0,
        srpe_au=300.0,
        total_distance_m=5000.0,
        hsr_distance_m=350.0,
    )

    # Partial edit: duration changed and RPE cleared -> stale srpe_au must be cleared
    cleared_rpe = _build_batch_load_entry(day, 'U15-01', 'Training', 'Main', 45.0, None, 5000.0, existing)
    assert cleared_rpe.srpe_au is None
    assert cleared_rpe.duration_min == 45.0
    assert cleared_rpe.rpe is None

    # Partial edit: RPE changed and duration cleared -> stale srpe_au must be cleared
    cleared_dur = _build_batch_load_entry(day, 'U15-01', 'Training', 'Main', None, 7.0, 5000.0, existing)
    assert cleared_dur.srpe_au is None
    assert cleared_dur.rpe == 7.0

    # GPS-only edit where duration & RPE are unchanged -> existing srpe_au & hsr_distance_m preserved
    gps_only = _build_batch_load_entry(day, 'U15-01', 'Training', 'Main', 60.0, 5.0, 6200.0, existing)
    assert gps_only.srpe_au == 300.0
    assert gps_only.total_distance_m == 6200.0
    assert gps_only.hsr_distance_m == 350.0

    # Manual-only srpe_au session with unchanged None/None on GPS edit -> preserves srpe_au
    manual_srpe = LoadEntry(obs_date=day, athlete_id='U15-01', session_type='Training', session_label='Main', srpe_au=320.0, total_distance_m=4800.0)
    gps_manual = _build_batch_load_entry(day, 'U15-01', 'Training', 'Main', None, None, 5100.0, manual_srpe)
    assert gps_manual.srpe_au == 320.0
    assert gps_manual.total_distance_m == 5100.0


def test_overview_readiness_snapshot_matches_workload_on_real_sample():
    ov_script = """
from core.samples import load_real_sample_workspace
from ui.common import shared_filters
from ui.analytics import overview

w = load_real_sample_workspace()
rows = shared_filters(w)
overview(w, rows)
"""
    wl_script = """
from core.samples import load_real_sample_workspace
from ui.workload import workload_page

w = load_real_sample_workspace()
workload_page(w, list(w.rows.values()))
"""
    at_ov = AppTest.from_string(ov_script, default_timeout=20).run()
    at_wl = AppTest.from_string(wl_script, default_timeout=20).run()
    assert not at_ov.exception
    assert not at_wl.exception

    ov_metrics = {m.label: m.value for m in at_ov.metric}
    wl_metrics = {m.label: m.value for m in at_wl.metric}
    assert ov_metrics['Squad Availability'] == '94%'
    assert wl_metrics['Squad Availability'] == '97.5%'
    assert ov_metrics['Open Complaints'] == '16'
    assert wl_metrics['Open Complaints'] == '16'
    assert 'Active Injury Episodes' not in ov_metrics
    assert ov_metrics['Flagged ACWR Count'] == wl_metrics['Athletes Flagged'] == '11'

    # Scoping Load & Availability to SoccerMon Team A matches Overview's monitored cohort (17/18 = 94.4%)
    at_wl.selectbox(key='wl_squad_scope').select('SM-TEAM-A').run()
    assert not at_wl.exception
    wl_sm_metrics = {m.label: m.value for m in at_wl.metric}
    assert wl_sm_metrics['Squad Availability'] == '94.4%'
    assert wl_sm_metrics['Athletes Flagged'] == '11'
    assert wl_sm_metrics['Open Complaints'] == '16'

    ov_html = ' '.join(el.body for el in at_ov.get('html') if hasattr(el, 'body'))
    assert '17/18 monitored athletes available' in ov_html
    assert '39/40' not in ov_html
    assert 'self-reported' in ov_html.lower()

    # Scoping solely to tracking-only SkillCorner squad yields empty monitoring pool
    at_ov.multiselect(key='global_squads').select('A-League Men (SkillCorner Open Data)').run()
    assert not at_ov.exception
    sc_metrics = {m.label: m.value for m in at_ov.metric}
    assert sc_metrics['Squad Availability'] == '—'
    assert sc_metrics['Flagged ACWR Count'] == '0'
    assert sc_metrics['Open Complaints'] == '0'


def test_flagged_athlete_ids_excludes_inactive_and_missing_metric():
    from core.catalog import LoadThresholds
    from core.workload import DailyWorkloadPoint, WorkloadSummary, active_workload_review_reasons, flagged_athlete_ids

    cfg = LoadThresholds()
    day = date(2026, 9, 1)

    def _summary(aid: str, *, acwr=1.0, wow=0.0, mono=1.0, inactive=False, missing=False, warm_up=False):
        pt = DailyWorkloadPoint(
            obs_date=day,
            daily_load=None if missing else 100.0,
            sessions_count=1,
            missing_metric=missing,
            ewma_acute=100.0,
            ewma_chronic=100.0,
            ewma_acwr=acwr,
            uncoupled_acwr=acwr,
            weekly_load=700.0,
            prev_weekly_load=700.0,
            wow_delta_au=0.0,
            wow_delta_pct=wow,
            monotony=mono,
            strain=700.0,
            warm_up=warm_up,
            flags=('High Acute Spike (> 1.50)',),
        )
        return WorkloadSummary(aid, 'srpe_au', day, (pt,), 1 if missing else 0, inactive, pt)

    summaries = {
        'INACTIVE': _summary('INACTIVE', acwr=1.80, wow=40.0, mono=2.5, inactive=True),
        'MISSING': _summary('MISSING', acwr=1.80, wow=40.0, mono=2.5, missing=True),
        'WARMUP_ACWR': _summary('WARMUP_ACWR', acwr=1.80, wow=5.0, mono=1.2, warm_up=True),
        'SPIKE': _summary('SPIKE', acwr=1.65),
        'RAMP': _summary('RAMP', wow=25.0),
        'MONO': _summary('MONO', mono=2.3),
        'OK': _summary('OK'),
    }
    assert active_workload_review_reasons(summaries['INACTIVE'], cfg) == ()
    assert active_workload_review_reasons(summaries['MISSING'], cfg) == ()
    assert active_workload_review_reasons(summaries['WARMUP_ACWR'], cfg) == ()
    assert flagged_athlete_ids(summaries, cfg) == {'SPIKE', 'RAMP', 'MONO'}


def test_load_csv_ack_key_includes_merge_gps():
    script = """
import streamlit as st
from core.data import Workspace
from ui.operations import data_page

class _FakeUpload:
    file_id = 'fid123'
    name = 'load.csv'
    def getvalue(self):
        return (
            b'date,athlete_id,session_type,session_label,duration_min,rpe,total_distance_m\\n'
            b'2026-09-01,ATH-1,Training,AM,60,6,5000\\n'
            b'2026-09-01,ATH-2,Training,AM,-10,6,5000\\n'
        )

orig_uploader = st.file_uploader
def _fake_uploader(label, *args, **kwargs):
    if 'Training Load CSV' in label:
        return _FakeUpload()
    return None

st.file_uploader = _fake_uploader
try:
    data_page(Workspace(mode='memory'), [], lambda demo=False: None)
finally:
    st.file_uploader = orig_uploader
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    ack_off = next(c for c in at.checkbox if c.key and c.key.startswith('load_ack_'))
    assert ack_off.key == 'load_ack_fid123_0_0'
    ack_off.check().run()
    assert next(c for c in at.checkbox if c.key == 'load_ack_fid123_0_0').value is True

    # Toggling merge_gps must produce a distinct unchecked acknowledgment key
    at.checkbox(key='load_merge_gps').check().run()
    assert not at.exception
    ack_on = next(c for c in at.checkbox if c.key and c.key.startswith('load_ack_'))
    assert ack_on.key == 'load_ack_fid123_1_0'
    assert ack_on.value is False


def test_squad_rename_and_removal_clean_all_references(tmp_path):
    w = _build_populated_academy_workspace(tmp_path)
    # Add a fallback athlete matching by team string without squad_id
    w.athletes['U15-FB'] = Athlete('U15-FB', 'Fallback Player', 'Football', 'U-15', 'MF', squad_id='')
    save_workspace(w)
    db_file = str(Path(w.db_path).resolve())

    script = f"""
from pathlib import Path
import streamlit as st
from core.storage import load_workspace
from ui.common import shared_filters
from ui.admin import settings

if 'w' not in st.session_state:
    st.session_state['w'] = load_workspace(Path(r"{db_file}"))
if 'init_gs' not in st.session_state:
    st.session_state['global_squads'] = ['U-15']
    st.session_state['init_gs'] = True
w = st.session_state['w']
shared_filters(w)
settings(w)
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    assert at.session_state['global_squads'] == ['U-15']

    # Rename U-15 -> U-15A via Squads & Pathway
    at.radio(key='settings_section').set_value('Squads & Pathway').run()
    at.selectbox(key='set_sq_target').select('u15').run()
    at.text_input(key='sq_name_u15').set_value('U-15A')
    next(b for b in at.button if b.label == 'Save squad').click().run()
    assert not at.exception
    assert not at.error

    renamed = load_workspace(Path(db_file))
    assert renamed.squads['u15'].name == 'U-15A'
    assert renamed.athletes['U15-01'].team == 'U-15A'
    assert 'U-15' not in renamed.preferences.teams
    assert 'U-15A' in renamed.preferences.teams
    assert at.session_state['global_squads'] == ['U-15A']

    # Restore team name on fallback athlete to test removal team-fallback cleanup
    at.session_state['w'].athletes['U15-FB'] = replace(
        at.session_state['w'].athletes['U15-FB'], team='U-15A'
    )
    save_workspace(at.session_state['w'])
    linked_batteries = [bid for bid, bat in renamed.batteries.items() if bat.squad_id == 'u15']

    # Remove u15
    ack_cb = next(c for c in at.checkbox if c.key and c.key.startswith('sq_del_ack_u15_'))
    ack_cb.check().run()
    at.button(key='btn_del_sq_u15').click().run()
    assert not at.exception

    removed = load_workspace(Path(db_file))
    assert 'u15' not in removed.squads
    for bid in linked_batteries:
        assert removed.batteries[bid].squad_id == ''
    assert removed.athletes['U15-01'].squad_id == ''
    assert removed.athletes['U15-01'].team == ''
    assert removed.athletes['U15-FB'].team == ''
    assert 'U-15A' not in removed.preferences.teams
    assert at.session_state['global_squads'] == []


def test_athletes_page_renders_target_scorecard_and_workload_renders_borg_guide(tmp_path):
    w = create_local_workspace('Scorecard & Borg Club', preset='personal_training_wellness', root=tmp_path)
    w.athletes['PT-01'] = Athlete('PT-01', name='Alya Putri', sport='Fitness', team='General Fitness', squad_id='general-fitness')
    plank_key = ('Plank Hold', 's')
    fat_key = ('Body Fat', '%')
    w.catalog[plank_key] = replace(
        w.catalog[plank_key],
        protocol='Forearm plank on mat until form break',
        reference=120.0,
        reference_source='Club fitness target',
    )
    w.catalog[fat_key] = replace(
        w.catalog[fat_key],
        protocol='BIA scale morning fasted',
        reference=20.0,
        reference_source='Club fitness target',
    )
    w.add([
        Result(date(2026, 9, 10), 'PT-01', 'Plank Hold', 108.0, 's'),
        Result(date(2026, 9, 10), 'PT-01', 'Body Fat', 20.0, '%'),
    ])
    save_workspace(w)
    db_file = str(Path(w.db_path).resolve())

    script = f"""
from pathlib import Path
from core.storage import load_workspace
from ui.operations import athletes_page
from ui.workload import workload_page

w = load_workspace(Path(r"{db_file}"))
rows = list(w.rows.values())
athletes_page(w, rows)
workload_page(w, rows)
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    assert any(sh.value == 'Target scorecard' for sh in at.subheader)
    assert any('Borg RPE Scale Quick Guide' in exp.label for exp in at.expander)
    # Target scorecard dataframe must include both Plank Hold (90.0%) and Body Fat (100.0%)
    scorecard_dfs = [df.value for df in at.dataframe if '% of Target' in df.value.columns]
    assert len(scorecard_dfs) == 1
    sc = scorecard_dfs[0].set_index('Test')
    assert sc.loc['Plank Hold', '% of Target'] == 90.0
    assert sc.loc['Plank Hold', 'Status'] == 'Close (85–99%)'
    assert sc.loc['Body Fat', '% of Target'] == 100.0
    assert sc.loc['Body Fat', 'Status'] == 'On / Above Target'


def test_universal_starter_includes_sample_csv_and_simple_catalog_filter():
    from core.catalog import UNIVERSAL_CORE_TESTS
    from core.data import validate_csv
    from core.samples import load_universal_starter_workspace

    w = load_universal_starter_workspace()
    checked = validate_csv((ROOT / 'sample.csv').read_bytes(), w.catalog)
    assert not checked.fatal and checked.valid
    for row in checked.valid:
        assert row.key in w.rows
        assert w.rows[row.key].value == row.value
    assert set(w.confirmed) == set(UNIVERSAL_CORE_TESTS)
    assert {'u15', 'u17', 'u19', 'first-team'} == set(w.squads)

    script = """
from core.samples import load_universal_starter_workspace
from ui.operations import testing_page

w = load_universal_starter_workspace()
testing_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    # Default: simple universal catalog shows only the 6 universal tests
    catalog_df = next(df.value for df in at.dataframe if 'Target' in df.value.columns and 'Protocol' in df.value.columns)
    assert len(catalog_df) == len(UNIVERSAL_CORE_TESTS)
    # Unchecking reveals the full test catalog
    next(c for c in at.checkbox if c.key == 'testing_catalog_simple').uncheck().run()
    assert not at.exception
    full_df = next(df.value for df in at.dataframe if 'Target' in df.value.columns and 'Protocol' in df.value.columns)
    assert len(full_df) > len(UNIVERSAL_CORE_TESTS)






