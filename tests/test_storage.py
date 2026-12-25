from datetime import date
from pathlib import Path
import sqlite3

import pytest

from core.catalog import Athlete, LoadThresholds, Preferences, Squad
from core.data import AvailabilityEntry, InjuryEpisode, LoadEntry, Result, WellnessEntry
from core.storage import (
    DEFAULT_WORKSPACES_DIR,
    PRESETS,
    _connect,
    create_local_workspace,
    delete_workspace,
    list_workspaces,
    load_workspace,
    sanitize_slug,
    save_workspace,
)

EXPECTED_TABLES = {
    'meta',
    'squads',
    'athletes',
    'catalog',
    'confirmed_protocols',
    'observations',
    'testing_windows',
    'batteries',
    'battery_tests',
    'bilateral_pairs',
    'load_entries',
    'wellness_entries',
    'availability_entries',
    'injury_episodes',
}


def test_slug_sanitization_blocks_path_traversal():
    assert sanitize_slug('Persib Academy 2026!') == 'persib-academy-2026'
    for bad in ('../evil', 'a/b', 'a\\b', '..', '.', 'club.db', '   ', '', '!!!', 'CON', 'aux', 'a\x00b'):
        with pytest.raises(ValueError):
            sanitize_slug(bad)


def test_slug_truncation_stays_clean():
    long_name = 'Academy ' * 20
    slug = sanitize_slug(long_name)
    assert 1 <= len(slug) <= 64
    assert not slug.startswith('-') and not slug.endswith('-')


def test_create_preset_save_and_reload_full_sqlite_workspace(tmp_path):
    assert 'football_academy_elite' in PRESETS
    assert 'multisport_blank' in PRESETS
    assert DEFAULT_WORKSPACES_DIR.parts[-2:] == ('data', 'workspaces')

    w = create_local_workspace('Club Academy 2026', preset='football_academy_elite', root=tmp_path)
    assert w.mode == 'local_db' and w.db_path is not None
    assert {'U-13', 'U-15', 'U-17', 'U-19', 'U-21', 'First Team'} <= {s.name for s in w.squads.values()}
    assert w.squads['u15'].tier == 'Academy' and w.squads['first-team'].tier == 'Elite'
    assert [w.squads[k].pathway_order for k in ('u13', 'u15', 'u17', 'u19', 'u21', 'first-team')] == [1, 2, 3, 4, 5, 6]
    assert len(w.batteries) == 2 and len(w.bilateral_pairs) == 2
    for battery in w.batteries.values():
        assert all(key in w.catalog for key in battery.tests)
    for pair in w.bilateral_pairs.values():
        assert (pair.left_test, pair.unit) in w.catalog
        assert (pair.right_test, pair.unit) in w.catalog

    w.preferences = Preferences(
        brand='Club Academy 2026',
        default_unit='cm',
        sports=('Football',),
        teams=('First Team', 'U-15'),
        minimum_cohort=5,
        decimals=1,
        load_thresholds=LoadThresholds(
            acwr_high=1.6, acwr_elevated=1.35, acwr_low=0.75,
            wow_ramp_pct=25.0, monotony_high=2.1, wellness_z_drop=-1.6, growth_spurt_cm_yr=8.0,
        ),
    )
    w.athletes['U15-01'] = Athlete(
        'U15-01', name='Raka', sport='Football', team='U-15', squad_id='u15',
        position='CM', dob=date(2012, 2, 10), sex='M',
        height_cm=162.5, sitting_height_cm=83.0, body_mass_kg=52.3,
        anthro_measured_date=date(2026, 9, 15),
        father_height_cm=175.0, mother_height_cm=162.0, notes='Growth check',
    )
    key = ('Countermovement Jump', 'cm')
    w.catalog[key] = w.catalog[key].__class__(**{
        **w.catalog[key].__dict__,
        'protocol': 'Dual force plate v1',
        'sem': 0.8,
        'reliability_source': 'Club reliability 2026',
    })
    w.add([Result(date(2026, 9, 15), 'U15-01', 'Countermovement Jump', 34.5, 'cm')])
    w.confirmed.add(key)
    from core.catalog import TestBattery, TestingWindow

    w.windows['pre-26'] = TestingWindow('pre-26', '2026 Pre-Season', date(2026, 9, 1), date(2026, 9, 30), 'Opening block')
    w.batteries['custom-bat'] = TestBattery('custom-bat', 'Sprint Micro Battery', 'u15', 'Football', (('10 m Sprint', 's'),))
    w.add_load_entries([
        LoadEntry(
            date(2026, 9, 15), 'U15-01', 'Training', 'Main',
            70.0, 6.0, 420.0, total_distance_m=5800.0, hsr_distance_m=420.0,
            sprint_distance_m=95.0, accelerations=34, decelerations=31, max_speed_kmh=28.4,
            notes='Full pitch',
        )
    ])
    w.wellness_entries[(date(2026, 9, 15), 'U15-01')] = WellnessEntry(
        date(2026, 9, 15), 'U15-01', 4.0, 4.0, 4.0, 5.0, 4.0, 8.5, 8.0, notes='Fresh'
    )
    w.availability_entries[(date(2026, 9, 15), 'U15-01')] = AvailabilityEntry(
        date(2026, 9, 15), 'U15-01', 'Available', notes='Cleared'
    )
    w.injury_episodes['EP-1'] = InjuryEpisode(
        'EP-1', 'U15-01', date(2026, 9, 20), date(2026, 9, 27), None,
        'Hamstring', 'Left', 'Non-Contact', 'Training', False, 'Tightness',
    )
    w.sample_provenance = {'source': 'Local test', 'version': 1}

    saved = save_workspace(w)
    reloaded = load_workspace(saved)
    assert reloaded.mode == 'local_db' and reloaded.db_path == str(saved)
    assert reloaded.demo is False
    assert reloaded.preferences == w.preferences
    assert reloaded.sample_provenance == {'source': 'Local test', 'version': 1}
    assert reloaded.athletes['U15-01'].father_height_cm == 175.0
    assert reloaded.athletes['U15-01'].anthro_measured_date == date(2026, 9, 15)
    assert reloaded.athletes['U15-01'].sitting_height_cm == 83.0
    assert reloaded.athletes['U15-01'].notes == 'Growth check'
    assert key in reloaded.confirmed
    assert reloaded.catalog[key].sem == 0.8
    assert len(reloaded.rows) == 1 and len(reloaded.load_entries) == 1
    le = reloaded.load_entries[(date(2026, 9, 15), 'U15-01', 'Training', 'Main')]
    assert le.accelerations == 34 and le.max_speed_kmh == 28.4
    assert len(reloaded.wellness_entries) == 1 and len(reloaded.availability_entries) == 1
    assert len(reloaded.injury_episodes) == 1
    assert reloaded.injury_episodes['EP-1'].rtt_date == date(2026, 9, 27)
    assert reloaded.injury_episodes['EP-1'].rtp_date is None
    assert reloaded.injury_episodes['EP-1'].clinical_clearance_noted is False
    assert reloaded.windows['pre-26'].start_date == date(2026, 9, 1)
    assert reloaded.batteries['custom-bat'].tests == (('10 m Sprint', 's'),)

    listed = list_workspaces(tmp_path)
    assert len(listed) == 1
    assert listed[0]['slug'] == 'club-academy-2026'
    assert listed[0]['brand'] == 'Club Academy 2026'
    assert listed[0]['athletes'] == 1
    assert listed[0]['observations'] == 1
    assert listed[0]['load_entries'] == 1
    assert listed[0]['path'] == str(saved)
    assert listed[0]['modified_iso']

    delete_workspace(saved)
    assert list_workspaces(tmp_path) == []
    assert not saved.exists()
    assert not saved.with_name(saved.name + '-wal').exists()
    assert not saved.with_name(saved.name + '-shm').exists()


def test_multisport_blank_preset(tmp_path):
    w = create_local_workspace('Multi Sport Lab', preset='multisport_blank', root=tmp_path)
    assert w.mode == 'local_db' and w.db_path is not None
    assert w.squads == {}
    assert w.batteries == {}
    assert w.bilateral_pairs == {}
    assert w.athletes == {}
    assert w.rows == {}
    assert len(w.catalog) > 0
    reloaded = load_workspace(Path(w.db_path))
    assert reloaded.squads == {} and reloaded.mode == 'local_db'


def test_create_duplicate_slug_and_invalid_preset_raise(tmp_path):
    create_local_workspace('FC Alpha', preset='multisport_blank', root=tmp_path)
    with pytest.raises(ValueError):
        create_local_workspace('fc-alpha!', preset='multisport_blank', root=tmp_path)
    with pytest.raises(ValueError):
        create_local_workspace('FC Beta', preset='unknown_preset', root=tmp_path)


def test_load_corrupt_non_sqlite_and_missing_files(tmp_path):
    missing = tmp_path / 'does-not-exist.db'
    with pytest.raises(FileNotFoundError):
        load_workspace(missing)

    non_sqlite = tmp_path / 'not_db.db'
    non_sqlite.write_text('hello not a database', encoding='utf-8')
    with pytest.raises(ValueError):
        load_workspace(non_sqlite)
    assert not non_sqlite.with_name(non_sqlite.name + '-wal').exists()

    corrupt = tmp_path / 'corrupt.db'
    corrupt.write_bytes(b'SQLite format 3\x00' + b'\xff' * 128)
    with pytest.raises(ValueError):
        load_workspace(corrupt)

    empty_db = tmp_path / 'empty_schema.db'
    conn = sqlite3.connect(str(empty_db))
    try:
        conn.execute('CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)')
        conn.execute("INSERT INTO meta(key, value) VALUES('schema_version', '99')")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(ValueError):
        load_workspace(empty_db)

    w = create_local_workspace('Version Test', preset='multisport_blank', root=tmp_path)
    db_file = Path(w.db_path)
    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(ValueError):
        load_workspace(db_file)

    # list_workspaces skips invalid non-SQLite and wrong-version files gracefully
    assert list_workspaces(tmp_path) == []

    # delete_workspace can still remove a corrupt DB file cleanly
    delete_workspace(corrupt)
    assert not corrupt.exists()


def test_save_workspace_requires_db_path():
    from core.data import Workspace
    w = Workspace()
    with pytest.raises(ValueError):
        save_workspace(w)


def test_wal_mode_foreign_keys_exact_tables_and_clean_delete(tmp_path):
    w = create_local_workspace('WAL Check Club', preset='football_academy_elite', root=tmp_path)
    db_path = Path(w.db_path)
    conn = _connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert tables == EXPECTED_TABLES
        journal = conn.execute('PRAGMA journal_mode').fetchone()[0]
        fk = conn.execute('PRAGMA foreign_keys').fetchone()[0]
        assert str(journal).lower() == 'wal'
        assert fk == 1
    finally:
        conn.close()

    delete_workspace(db_path)
    assert not db_path.exists()
    assert not db_path.with_name(db_path.name + '-wal').exists()
    assert not db_path.with_name(db_path.name + '-shm').exists()


def test_save_replaces_deleted_rows_and_rolls_back_on_error(tmp_path):
    w = create_local_workspace('Atomic Club', preset='football_academy_elite', root=tmp_path)
    w.athletes['A1'] = Athlete('A1', name='Alex', sport='Football', team='U-15', squad_id='u15')
    w.add([Result(date(2026, 9, 10), 'A1', '10 m Sprint', 1.85, 's')])
    save_workspace(w)

    # Deleting rows and saving must remove stale DB rows
    del w.athletes['A1']
    w.rows.clear()
    save_workspace(w)
    reloaded = load_workspace(Path(w.db_path))
    assert reloaded.athletes == {}
    assert reloaded.rows == {}

    # Seed valid state, then trigger CHECK constraint error mid-save; old DB stays intact
    reloaded.athletes['A2'] = Athlete('A2', name='Budi', sport='Football', team='U-17', squad_id='u17')
    save_workspace(reloaded)

    broken = load_workspace(Path(reloaded.db_path))
    broken.squads['bad'] = Squad('bad', 'Bad Squad', 'InvalidTier', 'Football', 99)
    with pytest.raises(sqlite3.IntegrityError):
        save_workspace(broken)

    still_good = load_workspace(Path(reloaded.db_path))
    assert 'A2' in still_good.athletes
    assert 'bad' not in still_good.squads


def test_blank_protocol_not_saved_as_confirmed(tmp_path):
    w = create_local_workspace('Protocol Guard', preset='multisport_blank', root=tmp_path)
    key = ('Countermovement Jump', 'cm')
    assert not w.catalog[key].protocol.strip()
    w.confirmed.add(key)
    save_workspace(w)
    reloaded = load_workspace(Path(w.db_path))
    assert key not in reloaded.confirmed


def test_save_rollback_guard_preserves_original_exception(tmp_path, monkeypatch):
    import core.storage as storage

    w = create_local_workspace('Rollback Guard Club', preset='multisport_blank', root=tmp_path)
    real_connect = storage._connect

    class _AutoAbortOnCommit:
        def __init__(self, conn):
            self._conn = conn

        @property
        def in_transaction(self):
            return self._conn.in_transaction

        def execute(self, sql, *args, **kwargs):
            if sql == 'COMMIT':
                self._conn.execute('ROLLBACK')
                raise sqlite3.OperationalError('simulated auto-abort failure')
            return self._conn.execute(sql, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._conn, name)

    monkeypatch.setattr(storage, '_connect', lambda *a, **kw: _AutoAbortOnCommit(real_connect(*a, **kw)))

    with pytest.raises(sqlite3.OperationalError, match='simulated auto-abort failure'):
        save_workspace(w)


def test_basketball_tpu_and_personal_training_presets_roundtrip(tmp_path):
    assert 'basketball_tpu_athlete' in PRESETS
    assert 'personal_training_wellness' in PRESETS

    tpu = create_local_workspace('Basketball TPU Club', preset='basketball_tpu_athlete', root=tmp_path)
    assert {'U-13', 'U-15', 'U-18', 'Senior Squad'} == {s.name for s in tpu.squads.values()}
    assert 'tpu-general-athlete' in tpu.batteries
    for battery in tpu.batteries.values():
        assert len(battery.tests) >= 10
        assert all(key in tpu.catalog for key in battery.tests)
    for pair in tpu.bilateral_pairs.values():
        assert (pair.left_test, pair.unit) in tpu.catalog
        assert (pair.right_test, pair.unit) in tpu.catalog
    tpu_reloaded = load_workspace(Path(tpu.db_path))
    assert set(tpu_reloaded.batteries['tpu-general-athlete'].tests) == set(tpu.batteries['tpu-general-athlete'].tests)

    pt = create_local_workspace('Fitness Studio', preset='personal_training_wellness', root=tmp_path)
    assert {'General Fitness', 'Body Recomposition', 'Athletic Longevity'} == {s.name for s in pt.squads.values()}
    assert 'general-fitness-assessment' in pt.batteries
    for battery in pt.batteries.values():
        assert len(battery.tests) >= 8
        assert all(key in pt.catalog for key in battery.tests)
    pt_reloaded = load_workspace(Path(pt.db_path))
    assert set(pt_reloaded.batteries['general-fitness-assessment'].tests) == set(pt.batteries['general-fitness-assessment'].tests)
