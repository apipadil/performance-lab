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
    # Submit availability form
    avail_btn = next(b for b in at.button if 'Save availability' in b.label)
    avail_sel = next(s for s in at.selectbox if s.key == 'wl_avail_status')
    avail_sel.select('Modified')
    avail_btn.click().run()
    assert not at.exception

    # Submit new injury episode form
    inj_btn = next(b for b in at.button if 'Log injury episode' in b.label)
    inj_btn.click().run()
    assert not at.exception

    reloaded = load_workspace(Path(db_file))
    assert any(e.status == 'Modified' for e in reloaded.availability_entries.values())
    assert len(reloaded.injury_episodes) == 3


def test_lab_css_contains_workload_and_academy_nav_icons():
    css = (ROOT / 'styles' / 'lab.css').read_text(encoding='utf-8')
    assert '[href$="/workload"]' in css
    assert '[href$="/academy"]' in css
    assert '/app/static/' in css
