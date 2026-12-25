"""Local-first SQLite workspace storage engine and club starter presets."""
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timezone
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Any

from core.catalog import (
    Athlete,
    BilateralPair,
    LoadThresholds,
    Preferences,
    Squad,
    TestBattery,
    TestDefinition,
    TestingWindow,
    starter_catalog,
)
from core.data import (
    AvailabilityEntry,
    InjuryEpisode,
    LoadEntry,
    Result,
    WellnessEntry,
    Workspace,
)

DEFAULT_WORKSPACES_DIR = Path(__file__).resolve().parents[1] / 'data' / 'workspaces'
PRESETS = (
    'football_academy_elite',
    'basketball_tpu_athlete',
    'personal_training_wellness',
    'multisport_blank',
)
SCHEMA_VERSION = 2

_SQLITE_HEADER = b'SQLite format 3\x00'
_SLUG_RE = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?', re.ASCII)
_RESERVED_SLUGS = frozenset({
    'con', 'prn', 'aux', 'nul',
    *(f'com{i}' for i in range(1, 10)),
    *(f'lpt{i}' for i in range(1, 10)),
})

_SCHEMA_SQL = (
    'CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)',
    """CREATE TABLE IF NOT EXISTS squads(
        squad_id TEXT PRIMARY KEY,
        name TEXT UNIQUE,
        tier TEXT CHECK(tier IN ('Academy','Elite')),
        sport TEXT,
        pathway_order INTEGER
    )""",
    """CREATE TABLE IF NOT EXISTS athletes(
        athlete_id TEXT PRIMARY KEY,
        name TEXT,
        sport TEXT,
        team TEXT,
        squad_id TEXT,
        position TEXT,
        dob TEXT,
        sex TEXT,
        height_cm REAL,
        sitting_height_cm REAL,
        body_mass_kg REAL,
        anthro_measured_date TEXT,
        father_height_cm REAL,
        mother_height_cm REAL,
        notes TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS catalog(
        test_name TEXT,
        unit TEXT,
        category TEXT,
        description TEXT,
        protocol TEXT,
        direction TEXT,
        review_min REAL,
        review_max REAL,
        reference REAL,
        reference_source TEXT,
        sem REAL,
        reliability_source TEXT,
        PRIMARY KEY(test_name, unit)
    )""",
    """CREATE TABLE IF NOT EXISTS confirmed_protocols(
        test_name TEXT,
        unit TEXT,
        PRIMARY KEY(test_name, unit)
    )""",
    """CREATE TABLE IF NOT EXISTS observations(
        athlete_id TEXT,
        test_name TEXT,
        unit TEXT,
        obs_date TEXT,
        value REAL,
        PRIMARY KEY(athlete_id, test_name, unit, obs_date)
    )""",
    """CREATE TABLE IF NOT EXISTS testing_windows(
        window_id TEXT PRIMARY KEY,
        name TEXT UNIQUE,
        start_date TEXT,
        end_date TEXT,
        notes TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS batteries(
        battery_id TEXT PRIMARY KEY,
        name TEXT UNIQUE,
        squad_id TEXT,
        sport TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS battery_tests(
        battery_id TEXT,
        test_name TEXT,
        unit TEXT,
        PRIMARY KEY(battery_id, test_name, unit)
    )""",
    """CREATE TABLE IF NOT EXISTS bilateral_pairs(
        pair_id TEXT PRIMARY KEY,
        label TEXT UNIQUE,
        left_test TEXT,
        right_test TEXT,
        unit TEXT,
        review_threshold_pct REAL DEFAULT 15.0
    )""",
    """CREATE TABLE IF NOT EXISTS load_entries(
        entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
        obs_date TEXT,
        athlete_id TEXT,
        session_type TEXT,
        session_label TEXT NOT NULL DEFAULT 'Main',
        duration_min REAL,
        rpe REAL,
        srpe_au REAL,
        total_distance_m REAL,
        hsr_distance_m REAL,
        sprint_distance_m REAL,
        accelerations INTEGER,
        decelerations INTEGER,
        max_speed_kmh REAL,
        notes TEXT,
        UNIQUE(obs_date, athlete_id, session_type, session_label)
    )""",
    """CREATE TABLE IF NOT EXISTS wellness_entries(
        obs_date TEXT,
        athlete_id TEXT,
        sleep_quality REAL,
        fatigue REAL,
        soreness REAL,
        stress REAL,
        mood REAL,
        sleep_hours REAL,
        readiness_1_10 REAL,
        notes TEXT,
        PRIMARY KEY(obs_date, athlete_id)
    )""",
    """CREATE TABLE IF NOT EXISTS availability_entries(
        obs_date TEXT,
        athlete_id TEXT,
        status TEXT CHECK(status IN ('Available','Modified','Unavailable - Injury','Unavailable - Illness/Other')),
        notes TEXT,
        PRIMARY KEY(obs_date, athlete_id)
    )""",
    """CREATE TABLE IF NOT EXISTS injury_episodes(
        episode_id TEXT PRIMARY KEY,
        athlete_id TEXT,
        onset_date TEXT,
        rtt_date TEXT,
        rtp_date TEXT,
        body_region TEXT,
        side TEXT,
        mechanism TEXT,
        context TEXT,
        clinical_clearance_noted INTEGER DEFAULT 0,
        notes TEXT
    )""",
)

_EXPECTED_TABLES = frozenset({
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
})

_CLEAR_ORDER = (
    'confirmed_protocols',
    'battery_tests',
    'observations',
    'load_entries',
    'wellness_entries',
    'availability_entries',
    'injury_episodes',
    'bilateral_pairs',
    'batteries',
    'testing_windows',
    'athletes',
    'squads',
    'catalog',
    'meta',
)


def sanitize_slug(name: str) -> str:
    """Convert a workspace name to a safe single-segment ASCII slug."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError('Workspace name must not be empty.')
    if any(ch in name for ch in ('/', '\\', '.', '\x00')) or any(not ch.isprintable() for ch in name):
        raise ValueError('Workspace name cannot contain path separators, dots, or control characters.')
    slug = re.sub(r'[^a-z0-9]+', '-', name.strip().lower()).strip('-')
    if len(slug) > 64:
        slug = slug[:64].strip('-')
    if not slug or not _SLUG_RE.fullmatch(slug) or slug in _RESERVED_SLUGS:
        raise ValueError('Workspace name must contain alphanumeric characters and not be a reserved name.')
    return slug


def _has_sqlite_header(path: Path) -> bool:
    try:
        with path.open('rb') as handle:
            return handle.read(len(_SQLITE_HEADER)) == _SQLITE_HEADER
    except OSError:
        return False


def _connect(db_path: Path, *, wal: bool = True, read_only: bool = False) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA foreign_keys = ON')
        if read_only:
            conn.execute('PRAGMA query_only = ON')
        elif wal:
            conn.execute('PRAGMA journal_mode = WAL')
    except BaseException:
        conn.close()
        raise
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    for statement in _SCHEMA_SQL:
        conn.execute(statement)


def _preferences_to_json(prefs: Preferences) -> str:
    lt = prefs.load_thresholds
    return json.dumps({
        'brand': prefs.brand,
        'default_unit': prefs.default_unit,
        'sports': list(prefs.sports),
        'teams': list(prefs.teams),
        'minimum_cohort': prefs.minimum_cohort,
        'decimals': prefs.decimals,
        'load_thresholds': {
            'acwr_high': lt.acwr_high,
            'acwr_elevated': lt.acwr_elevated,
            'acwr_low': lt.acwr_low,
            'wow_ramp_pct': lt.wow_ramp_pct,
            'monotony_high': lt.monotony_high,
            'wellness_z_drop': lt.wellness_z_drop,
            'growth_spurt_cm_yr': lt.growth_spurt_cm_yr,
        },
    }, ensure_ascii=False)


def _parse_req_float(raw: dict[str, Any], key: str, default: float, *,
                     strict_gt: float | None = None, max_val: float | None = None) -> float:
    if key not in raw:
        return default
    value = raw[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'Invalid {key} in workspace preferences.')
    num = float(value)
    if strict_gt is not None and num <= strict_gt:
        raise ValueError(f'Invalid {key} in workspace preferences.')
    if max_val is not None and num > max_val:
        raise ValueError(f'Invalid {key} in workspace preferences.')
    return num


def _preferences_from_meta(meta: dict[str, str]) -> Preferences:
    fallback_brand = meta.get('brand', 'Performance Lab') or 'Performance Lab'
    raw_json = meta.get('preferences')
    if not raw_json:
        return Preferences(brand=fallback_brand)
    raw = json.loads(raw_json)
    if not isinstance(raw, dict):
        raise ValueError('Workspace preferences metadata must be a JSON object.')
    brand = raw.get('brand', fallback_brand)
    if not isinstance(brand, str) or not brand.strip() or not brand.strip().isprintable() or len(brand.strip()) > 64:
        raise ValueError('Invalid brand in workspace preferences.')
    default_unit = raw.get('default_unit', '')
    if not isinstance(default_unit, str):
        raise ValueError('Invalid default_unit in workspace preferences.')
    sports = raw.get('sports', [])
    teams = raw.get('teams', [])
    if not isinstance(sports, list) or any(not isinstance(s, str) for s in sports):
        raise ValueError('Invalid sports list in workspace preferences.')
    if not isinstance(teams, list) or any(not isinstance(t, str) for t in teams):
        raise ValueError('Invalid teams list in workspace preferences.')
    min_cohort = raw.get('minimum_cohort', 4)
    decimals = raw.get('decimals', 2)
    if isinstance(min_cohort, bool) or not isinstance(min_cohort, int) or not 3 <= min_cohort <= 50:
        raise ValueError('Invalid minimum_cohort in workspace preferences.')
    if isinstance(decimals, bool) or not isinstance(decimals, int) or not 0 <= decimals <= 6:
        raise ValueError('Invalid decimals in workspace preferences.')
    raw_lt = raw.get('load_thresholds')
    if raw_lt is None:
        thresholds = LoadThresholds()
    elif isinstance(raw_lt, dict):
        acwr_high = _parse_req_float(raw_lt, 'acwr_high', 1.50, strict_gt=0.0)
        acwr_elevated = _parse_req_float(raw_lt, 'acwr_elevated', 1.30, strict_gt=0.0)
        acwr_low = _parse_req_float(raw_lt, 'acwr_low', 0.80, strict_gt=0.0)
        wow_ramp_pct = _parse_req_float(raw_lt, 'wow_ramp_pct', 20.0, strict_gt=0.0)
        monotony_high = _parse_req_float(raw_lt, 'monotony_high', 2.0, strict_gt=0.0)
        wellness_z_drop = _parse_req_float(raw_lt, 'wellness_z_drop', -1.5, max_val=0.0)
        growth_spurt = _parse_req_float(raw_lt, 'growth_spurt_cm_yr', 7.5, strict_gt=0.0)
        if not acwr_low <= acwr_elevated <= acwr_high:
            raise ValueError('Invalid ACWR threshold ordering in workspace preferences.')
        thresholds = LoadThresholds(
            acwr_high=acwr_high,
            acwr_elevated=acwr_elevated,
            acwr_low=acwr_low,
            wow_ramp_pct=wow_ramp_pct,
            monotony_high=monotony_high,
            wellness_z_drop=wellness_z_drop,
            growth_spurt_cm_yr=growth_spurt,
        )
    else:
        raise ValueError('Invalid load_thresholds in workspace preferences.')
    return Preferences(
        brand=brand.strip(),
        default_unit=default_unit.strip(),
        sports=tuple(sorted({s.strip() for s in sports if s.strip() and s.strip().isprintable()})),
        teams=tuple(sorted({t.strip() for t in teams if t.strip() and t.strip().isprintable()})),
        minimum_cohort=min_cohort,
        decimals=decimals,
        load_thresholds=thresholds,
    )


def _opt_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _seed_football_academy_elite(workspace: Workspace) -> None:
    squads = (
        Squad('u13', 'U-13', 'Academy', 'Football', 1),
        Squad('u15', 'U-15', 'Academy', 'Football', 2),
        Squad('u17', 'U-17', 'Academy', 'Football', 3),
        Squad('u19', 'U-19', 'Academy', 'Football', 4),
        Squad('u21', 'U-21', 'Academy', 'Football', 5),
        Squad('first-team', 'First Team', 'Elite', 'Football', 6),
    )
    for squad in squads:
        workspace.squads[squad.squad_id] = squad
    workspace.batteries['academy-standard'] = TestBattery(
        battery_id='academy-standard',
        name='Football Academy Standard Battery',
        squad_id='',
        sport='Football',
        tests=(
            ('Height', 'cm'),
            ('Sitting Height', 'cm'),
            ('Body Mass', 'kg'),
            ('Countermovement Jump', 'cm'),
            ('10 m Sprint', 's'),
            ('20 m Sprint', 's'),
            ('Illinois Agility', 's'),
            ('Yo-Yo Intermittent Recovery Test', 'm'),
        ),
    )
    workspace.batteries['elite-first-team'] = TestBattery(
        battery_id='elite-first-team',
        name='Elite First Team Battery',
        squad_id='first-team',
        sport='Football',
        tests=(
            ('Body Mass', 'kg'),
            ('Countermovement Jump', 'cm'),
            ('Single-Leg CMJ Left', 'cm'),
            ('Single-Leg CMJ Right', 'cm'),
            ('NordBord Hamstring Left', 'N'),
            ('NordBord Hamstring Right', 'N'),
            ('Adductor Squeeze Left', 'N'),
            ('Adductor Squeeze Right', 'N'),
            ('10 m Sprint', 's'),
            ('30 m Sprint', 's'),
            ('Yo-Yo Intermittent Recovery Test', 'm'),
        ),
    )
    workspace.bilateral_pairs['nordbord-hamstring'] = BilateralPair(
        pair_id='nordbord-hamstring',
        label='NordBord Hamstring',
        left_test='NordBord Hamstring Left',
        right_test='NordBord Hamstring Right',
        unit='N',
        review_threshold_pct=15.0,
    )
    workspace.bilateral_pairs['single-leg-cmj'] = BilateralPair(
        pair_id='single-leg-cmj',
        label='Single-Leg CMJ',
        left_test='Single-Leg CMJ Left',
        right_test='Single-Leg CMJ Right',
        unit='cm',
        review_threshold_pct=15.0,
    )
    workspace.preferences = Preferences(
        brand=workspace.preferences.brand,
        sports=('Football',),
        teams=tuple(sorted(s.name for s in squads)),
    )


def _seed_basketball_tpu_athlete(workspace: Workspace) -> None:
    """Seed Youth-to-Senior Basketball & General Athlete TPU testing preset."""
    squads = (
        Squad('u13', 'U-13', 'Academy', 'Basketball', 1),
        Squad('u15', 'U-15', 'Academy', 'Basketball', 2),
        Squad('u18', 'U-18', 'Academy', 'Basketball', 3),
        Squad('senior', 'Senior Squad', 'Elite', 'Basketball', 4),
    )
    for squad in squads:
        workspace.squads[squad.squad_id] = squad
    workspace.batteries['tpu-general-athlete'] = TestBattery(
        battery_id='tpu-general-athlete',
        name='TPU Physical Parameter Battery',
        squad_id='u18',
        sport='Basketball',
        tests=(
            ('Body Mass', 'kg'),
            ('Height', 'cm'),
            ('Sit and Reach', 'cm'),
            ('12-Level Core Test', 'level'),
            ('Stork Stand Balance', 's'),
            ('20 m Sprint', 's'),
            ('Lane Agility Drill', 's'),
            ('Whole Body Reaction', 's'),
            ('Handgrip Dynamometer', 'kg'),
            ('Countermovement Jump', 'cm'),
            ('Medicine Ball Chest Pass', 'm'),
            ('Beep Test', 'shuttle'),
        ),
    )
    workspace.bilateral_pairs['single-leg-cmj'] = BilateralPair(
        pair_id='single-leg-cmj',
        label='Single-Leg CMJ',
        left_test='Single-Leg CMJ Left',
        right_test='Single-Leg CMJ Right',
        unit='cm',
        review_threshold_pct=15.0,
    )
    workspace.preferences = Preferences(
        brand=workspace.preferences.brand,
        sports=('Basketball', 'Multi-Sport'),
        teams=tuple(sorted(s.name for s in squads)),
    )


def _seed_personal_training_wellness(workspace: Workspace) -> None:
    """Seed General Fitness, Body Composition & Personal Training preset."""
    squads = (
        Squad('general-fitness', 'General Fitness', 'Elite', 'Fitness', 1),
        Squad('body-recomp', 'Body Recomposition', 'Elite', 'Fitness', 2),
        Squad('athletic-longevity', 'Athletic Longevity', 'Elite', 'Fitness', 3),
    )
    for squad in squads:
        workspace.squads[squad.squad_id] = squad
    workspace.batteries['general-fitness-assessment'] = TestBattery(
        battery_id='general-fitness-assessment',
        name='General Fitness & Body Composition Battery',
        squad_id='general-fitness',
        sport='Fitness',
        tests=(
            ('Body Mass', 'kg'),
            ('Height', 'cm'),
            ('Body Fat', '%'),
            ('Visceral Fat', 'level'),
            ('Skeletal Muscle', '%'),
            ('Sit and Reach', 'cm'),
            ('Plank Hold', 's'),
            ('Star Pose Balance', 's'),
            ('Push-Ups', 'reps'),
            ('Run / Treadmill Distance', 'km'),
        ),
    )
    workspace.preferences = Preferences(
        brand=workspace.preferences.brand,
        sports=('Fitness', 'General Wellness'),
        teams=tuple(sorted(s.name for s in squads)),
    )


def create_local_workspace(
    name: str,
    preset: str = 'football_academy_elite',
    root: Path = DEFAULT_WORKSPACES_DIR,
) -> Workspace:
    """Create and persist a new local SQLite club workspace."""
    if preset not in PRESETS:
        raise ValueError(f'Unknown preset {preset!r}. Expected one of: {", ".join(PRESETS)}.')
    slug = sanitize_slug(name)
    root_resolved = Path(root).resolve()
    root_resolved.mkdir(parents=True, exist_ok=True)
    db_path = (root_resolved / f'{slug}.db').resolve()
    if db_path.parent != root_resolved:
        raise ValueError('Resolved workspace path escapes the configured workspaces directory.')
    if db_path.exists():
        raise ValueError(f'Workspace "{slug}" already exists. Choose a different name.')

    brand = name.strip()[:64].strip() or slug
    workspace = Workspace(
        catalog=starter_catalog(),
        preferences=Preferences(brand=brand),
        demo=False,
        mode='local_db',
        db_path=str(db_path),
    )
    if preset == 'football_academy_elite':
        _seed_football_academy_elite(workspace)
    elif preset == 'basketball_tpu_athlete':
        _seed_basketball_tpu_athlete(workspace)
    elif preset == 'personal_training_wellness':
        _seed_personal_training_wellness(workspace)
    save_workspace(workspace, db_path)
    return workspace


def save_workspace(workspace: Workspace, db_path: Path | None = None) -> Path:
    """Persist an entire workspace into SQLite inside a single atomic transaction."""
    target_raw = db_path if db_path is not None else workspace.db_path
    if not target_raw:
        raise ValueError('A target db_path is required to save this workspace.')
    target = Path(target_raw).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)

    for definition in workspace.catalog.values():
        definition.validate()

    with closing(_connect(target, wal=True)) as conn:
        _init_schema(conn)
        conn.execute('BEGIN IMMEDIATE')
        try:
            for table in _CLEAR_ORDER:
                conn.execute(f'DELETE FROM {table}')

            meta_rows = [
                ('schema_version', str(SCHEMA_VERSION)),
                ('brand', workspace.preferences.brand),
                ('preferences', _preferences_to_json(workspace.preferences)),
            ]
            if workspace.sample_provenance is not None:
                meta_rows.append(('sample_provenance', json.dumps(workspace.sample_provenance, ensure_ascii=False)))
            conn.executemany('INSERT INTO meta(key, value) VALUES (?, ?)', meta_rows)

            conn.executemany(
                'INSERT INTO squads(squad_id, name, tier, sport, pathway_order) VALUES (?, ?, ?, ?, ?)',
                [
                    (s.squad_id, s.name, s.tier, s.sport, s.pathway_order)
                    for _, s in sorted(workspace.squads.items())
                ],
            )
            conn.executemany(
                """INSERT INTO athletes(
                    athlete_id, name, sport, team, squad_id, position, dob, sex,
                    height_cm, sitting_height_cm, body_mass_kg, anthro_measured_date,
                    father_height_cm, mother_height_cm, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        a.athlete_id, a.name, a.sport, a.team, a.squad_id, a.position,
                        a.dob.isoformat() if a.dob else None, a.sex,
                        a.height_cm, a.sitting_height_cm, a.body_mass_kg,
                        a.anthro_measured_date.isoformat() if a.anthro_measured_date else None,
                        a.father_height_cm, a.mother_height_cm, a.notes,
                    )
                    for _, a in sorted(workspace.athletes.items())
                ],
            )
            conn.executemany(
                """INSERT INTO catalog(
                    test_name, unit, category, description, protocol, direction,
                    review_min, review_max, reference, reference_source, sem, reliability_source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        d.name, d.unit, d.category, d.description, d.protocol, d.direction,
                        d.review_min, d.review_max, d.reference, d.reference_source,
                        d.sem, d.reliability_source,
                    )
                    for _, d in sorted(workspace.catalog.items())
                ],
            )
            confirmed_rows = [
                key
                for key in sorted(workspace.confirmed)
                if key in workspace.catalog and workspace.catalog[key].protocol.strip()
            ]
            conn.executemany(
                'INSERT INTO confirmed_protocols(test_name, unit) VALUES (?, ?)',
                confirmed_rows,
            )
            conn.executemany(
                'INSERT INTO observations(athlete_id, test_name, unit, obs_date, value) VALUES (?, ?, ?, ?, ?)',
                [
                    (r.athlete_id, r.test, r.unit, r.date.isoformat(), r.value)
                    for r in sorted(workspace.rows.values(), key=lambda row: (row.date, row.athlete_id, row.test, row.unit))
                ],
            )
            conn.executemany(
                'INSERT INTO testing_windows(window_id, name, start_date, end_date, notes) VALUES (?, ?, ?, ?, ?)',
                [
                    (win.window_id, win.name, win.start_date.isoformat(), win.end_date.isoformat(), win.notes)
                    for _, win in sorted(workspace.windows.items())
                ],
            )
            conn.executemany(
                'INSERT INTO batteries(battery_id, name, squad_id, sport) VALUES (?, ?, ?, ?)',
                [
                    (b.battery_id, b.name, b.squad_id, b.sport)
                    for _, b in sorted(workspace.batteries.items())
                ],
            )
            battery_test_rows = [
                (b.battery_id, test_name, unit)
                for _, b in sorted(workspace.batteries.items())
                for test_name, unit in sorted(set(b.tests))
            ]
            conn.executemany(
                'INSERT INTO battery_tests(battery_id, test_name, unit) VALUES (?, ?, ?)',
                battery_test_rows,
            )
            conn.executemany(
                """INSERT INTO bilateral_pairs(
                    pair_id, label, left_test, right_test, unit, review_threshold_pct
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                [
                    (p.pair_id, p.label, p.left_test, p.right_test, p.unit, p.review_threshold_pct)
                    for _, p in sorted(workspace.bilateral_pairs.items())
                ],
            )
            conn.executemany(
                """INSERT INTO load_entries(
                    obs_date, athlete_id, session_type, session_label, duration_min, rpe, srpe_au,
                    total_distance_m, hsr_distance_m, sprint_distance_m,
                    accelerations, decelerations, max_speed_kmh, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        e.obs_date.isoformat(), e.athlete_id, e.session_type, e.session_label,
                        e.duration_min, e.rpe, e.srpe_au, e.total_distance_m, e.hsr_distance_m,
                        e.sprint_distance_m, e.accelerations, e.decelerations, e.max_speed_kmh, e.notes,
                    )
                    for e in sorted(workspace.load_entries.values(), key=lambda item: item.key)
                ],
            )
            conn.executemany(
                """INSERT INTO wellness_entries(
                    obs_date, athlete_id, sleep_quality, fatigue, soreness, stress, mood,
                    sleep_hours, readiness_1_10, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        e.obs_date.isoformat(), e.athlete_id, e.sleep_quality, e.fatigue,
                        e.soreness, e.stress, e.mood, e.sleep_hours, e.readiness_1_10, e.notes,
                    )
                    for e in sorted(workspace.wellness_entries.values(), key=lambda item: item.key)
                ],
            )
            conn.executemany(
                'INSERT INTO availability_entries(obs_date, athlete_id, status, notes) VALUES (?, ?, ?, ?)',
                [
                    (e.obs_date.isoformat(), e.athlete_id, e.status, e.notes)
                    for e in sorted(workspace.availability_entries.values(), key=lambda item: item.key)
                ],
            )
            conn.executemany(
                """INSERT INTO injury_episodes(
                    episode_id, athlete_id, onset_date, rtt_date, rtp_date,
                    body_region, side, mechanism, context, clinical_clearance_noted, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        ep.episode_id, ep.athlete_id, ep.onset_date.isoformat(),
                        ep.rtt_date.isoformat() if ep.rtt_date else None,
                        ep.rtp_date.isoformat() if ep.rtp_date else None,
                        ep.body_region, ep.side, ep.mechanism, ep.context,
                        1 if ep.clinical_clearance_noted else 0, ep.notes,
                    )
                    for _, ep in sorted(workspace.injury_episodes.items())
                ],
            )
            conn.execute('COMMIT')
        except BaseException:
            if conn.in_transaction:
                conn.execute('ROLLBACK')
            raise

    if workspace.db_path is None and workspace.mode == 'local_db':
        workspace.db_path = str(target)
    return target


def _verify_schema(conn: sqlite3.Connection) -> dict[str, str]:
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    missing = _EXPECTED_TABLES - tables
    if missing:
        raise ValueError(f'SQLite database is missing required tables: {", ".join(sorted(missing))}.')
    meta = {
        row['key']: row['value']
        for row in conn.execute('SELECT key, value FROM meta').fetchall()
    }
    version = meta.get('schema_version')
    if version != str(SCHEMA_VERSION):
        raise ValueError(f'Unsupported workspace schema version {version!r} (expected {SCHEMA_VERSION}).')
    return meta


def load_workspace(db_path: Path) -> Workspace:
    """Load and validate a local SQLite workspace database."""
    path = Path(db_path)
    if not path.is_file():
        raise FileNotFoundError(f'Workspace database not found: {path}')
    if not _has_sqlite_header(path):
        raise ValueError('Selected file is not a valid SQLite workspace database.')

    resolved = path.resolve()
    try:
        with closing(_connect(resolved, wal=False, read_only=True)) as conn:
            meta = _verify_schema(conn)
            preferences = _preferences_from_meta(meta)
            provenance_raw = meta.get('sample_provenance')
            provenance = json.loads(provenance_raw) if provenance_raw else None
            if provenance is not None and not isinstance(provenance, dict):
                raise ValueError('Workspace sample_provenance must be a JSON object.')

            workspace = Workspace(
                catalog={},
                preferences=preferences,
                demo=False,
                mode='local_db',
                db_path=str(resolved),
                sample_provenance=provenance,
            )

            for row in conn.execute('SELECT * FROM squads ORDER BY pathway_order, squad_id'):
                squad = Squad(
                    squad_id=row['squad_id'],
                    name=row['name'],
                    tier=row['tier'],
                    sport=row['sport'] or '',
                    pathway_order=int(row['pathway_order'] or 0),
                )
                workspace.squads[squad.squad_id] = squad

            for row in conn.execute('SELECT * FROM catalog ORDER BY test_name, unit'):
                definition = TestDefinition(
                    name=row['test_name'],
                    category=row['category'],
                    unit=row['unit'],
                    description=row['description'] or '',
                    protocol=row['protocol'] or '',
                    direction=row['direction'] or 'neutral',
                    review_min=row['review_min'],
                    review_max=row['review_max'],
                    reference=row['reference'],
                    reference_source=row['reference_source'] or '',
                    sem=row['sem'],
                    reliability_source=row['reliability_source'] or '',
                )
                definition.validate()
                workspace.catalog[definition.key] = definition

            for row in conn.execute('SELECT test_name, unit FROM confirmed_protocols'):
                key = (row['test_name'], row['unit'])
                if key in workspace.catalog and workspace.catalog[key].protocol.strip():
                    workspace.confirmed.add(key)

            for row in conn.execute('SELECT * FROM athletes ORDER BY athlete_id'):
                squad_id = row['squad_id'] or ''
                team = row['team'] or ''
                if squad_id and squad_id in workspace.squads:
                    team = workspace.squads[squad_id].name
                workspace.athletes[row['athlete_id']] = Athlete(
                    athlete_id=row['athlete_id'],
                    name=row['name'] or '',
                    sport=row['sport'] or '',
                    team=team,
                    position=row['position'] or '',
                    dob=_opt_date(row['dob']),
                    sex=row['sex'] or '',
                    height_cm=row['height_cm'],
                    body_mass_kg=row['body_mass_kg'],
                    notes=row['notes'] or '',
                    squad_id=squad_id,
                    sitting_height_cm=row['sitting_height_cm'],
                    anthro_measured_date=_opt_date(row['anthro_measured_date']),
                    father_height_cm=row['father_height_cm'],
                    mother_height_cm=row['mother_height_cm'],
                )

            for row in conn.execute(
                'SELECT athlete_id, test_name, unit, obs_date, value FROM observations ORDER BY obs_date, athlete_id, test_name, unit'
            ):
                result = Result(
                    date=date.fromisoformat(row['obs_date']),
                    athlete_id=row['athlete_id'],
                    test=row['test_name'],
                    value=float(row['value']),
                    unit=row['unit'],
                )
                workspace.rows[result.key] = result

            for row in conn.execute('SELECT * FROM testing_windows ORDER BY start_date, window_id'):
                window = TestingWindow(
                    window_id=row['window_id'],
                    name=row['name'],
                    start_date=date.fromisoformat(row['start_date']),
                    end_date=date.fromisoformat(row['end_date']),
                    notes=row['notes'] or '',
                )
                workspace.windows[window.window_id] = window

            battery_tests: dict[str, list[tuple[str, str]]] = defaultdict(list)
            for row in conn.execute('SELECT battery_id, test_name, unit FROM battery_tests ORDER BY battery_id, test_name, unit'):
                battery_tests[row['battery_id']].append((row['test_name'], row['unit']))

            for row in conn.execute('SELECT * FROM batteries ORDER BY battery_id'):
                bid = row['battery_id']
                workspace.batteries[bid] = TestBattery(
                    battery_id=bid,
                    name=row['name'],
                    squad_id=row['squad_id'] or '',
                    sport=row['sport'] or '',
                    tests=tuple(battery_tests.get(bid, ())),
                )

            for row in conn.execute('SELECT * FROM bilateral_pairs ORDER BY pair_id'):
                workspace.bilateral_pairs[row['pair_id']] = BilateralPair(
                    pair_id=row['pair_id'],
                    label=row['label'],
                    left_test=row['left_test'],
                    right_test=row['right_test'],
                    unit=row['unit'],
                    review_threshold_pct=float(row['review_threshold_pct']),
                )

            for row in conn.execute('SELECT * FROM load_entries ORDER BY obs_date, athlete_id, session_type, session_label'):
                entry = LoadEntry(
                    obs_date=date.fromisoformat(row['obs_date']),
                    athlete_id=row['athlete_id'],
                    session_type=row['session_type'],
                    session_label=row['session_label'],
                    duration_min=row['duration_min'],
                    rpe=row['rpe'],
                    srpe_au=row['srpe_au'],
                    total_distance_m=row['total_distance_m'],
                    hsr_distance_m=row['hsr_distance_m'],
                    sprint_distance_m=row['sprint_distance_m'],
                    accelerations=row['accelerations'],
                    decelerations=row['decelerations'],
                    max_speed_kmh=row['max_speed_kmh'],
                    notes=row['notes'] or '',
                )
                workspace.load_entries[entry.key] = entry

            for row in conn.execute('SELECT * FROM wellness_entries ORDER BY obs_date, athlete_id'):
                entry = WellnessEntry(
                    obs_date=date.fromisoformat(row['obs_date']),
                    athlete_id=row['athlete_id'],
                    sleep_quality=row['sleep_quality'],
                    fatigue=row['fatigue'],
                    soreness=row['soreness'],
                    stress=row['stress'],
                    mood=row['mood'],
                    sleep_hours=row['sleep_hours'],
                    readiness_1_10=row['readiness_1_10'],
                    notes=row['notes'] or '',
                )
                workspace.wellness_entries[entry.key] = entry

            for row in conn.execute('SELECT * FROM availability_entries ORDER BY obs_date, athlete_id'):
                entry = AvailabilityEntry(
                    obs_date=date.fromisoformat(row['obs_date']),
                    athlete_id=row['athlete_id'],
                    status=row['status'],
                    notes=row['notes'] or '',
                )
                workspace.availability_entries[entry.key] = entry

            for row in conn.execute('SELECT * FROM injury_episodes ORDER BY onset_date, episode_id'):
                workspace.injury_episodes[row['episode_id']] = InjuryEpisode(
                    episode_id=row['episode_id'],
                    athlete_id=row['athlete_id'],
                    onset_date=date.fromisoformat(row['onset_date']),
                    rtt_date=_opt_date(row['rtt_date']),
                    rtp_date=_opt_date(row['rtp_date']),
                    body_region=row['body_region'] or 'Other',
                    side=row['side'] or 'Central/NA',
                    mechanism=row['mechanism'] or 'Unknown',
                    context=row['context'] or 'Training',
                    clinical_clearance_noted=bool(row['clinical_clearance_noted']),
                    notes=row['notes'] or '',
                )
    except ValueError:
        raise
    except (sqlite3.DatabaseError, json.JSONDecodeError, TypeError, KeyError) as exc:
        raise ValueError(f'Workspace database is corrupt or unreadable: {exc}') from exc

    return workspace


def list_workspaces(root: Path = DEFAULT_WORKSPACES_DIR) -> list[dict[str, Any]]:
    """Return metadata summaries for valid v2 SQLite workspaces inside root."""
    root_path = Path(root)
    if not root_path.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for candidate in sorted(root_path.iterdir(), key=lambda p: p.name.lower()):
        if not candidate.is_file() or candidate.suffix.lower() != '.db':
            continue
        if not _has_sqlite_header(candidate):
            continue
        try:
            with closing(_connect(candidate, wal=False, read_only=True)) as conn:
                meta = _verify_schema(conn)
                athletes = int(conn.execute('SELECT COUNT(*) FROM athletes').fetchone()[0])
                observations = int(conn.execute('SELECT COUNT(*) FROM observations').fetchone()[0])
                load_entries = int(conn.execute('SELECT COUNT(*) FROM load_entries').fetchone()[0])
            modified_iso = datetime.fromtimestamp(candidate.stat().st_mtime, tz=timezone.utc).isoformat(timespec='seconds')
        except (ValueError, sqlite3.DatabaseError, OSError):
            continue
        items.append({
            'slug': candidate.stem,
            'path': str(candidate.resolve()),
            'brand': meta.get('brand') or candidate.stem,
            'athletes': athletes,
            'observations': observations,
            'load_entries': load_entries,
            'modified_iso': modified_iso,
        })
    return items


def delete_workspace(db_path: Path) -> None:
    """Checkpoint/close WAL sidecars cleanly and delete a SQLite workspace database."""
    path = Path(db_path)
    if not path.is_file():
        raise FileNotFoundError(f'Workspace database not found: {path}')
    if _has_sqlite_header(path):
        try:
            with closing(_connect(path, wal=False, read_only=False)) as conn:
                conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        except sqlite3.DatabaseError:
            pass
    path.unlink()
    for suffix in ('-wal', '-shm'):
        path.with_name(path.name + suffix).unlink(missing_ok=True)
