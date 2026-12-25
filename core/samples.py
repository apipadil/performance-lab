"""Offline loaders for bundled real open-data and universal multi-date starter workspaces."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
import json
from pathlib import Path
from typing import Any

from core.catalog import (
    Athlete,
    Preferences,
    Squad,
    TestBattery,
    TestingWindow,
    UNIVERSAL_CORE_TESTS,
)
from core.data import (
    AvailabilityEntry,
    InjuryEpisode,
    LoadEntry,
    Result,
    WellnessEntry,
    Workspace,
    validate_csv,
    workspace_from_json,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = REPO_ROOT / 'data' / 'samples'
WORKSPACE_PATH = SAMPLES_DIR / 'real_sample_workspace.json'
PROVENANCE_PATH = SAMPLES_DIR / 'PROVENANCE.json'


def load_sample_provenance() -> dict[str, Any]:
    """Read bundled open-data sample provenance JSON strictly from local disk."""
    data = json.loads(PROVENANCE_PATH.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('Sample provenance file must contain a JSON object.')
    return data


def load_real_sample_workspace() -> Workspace:
    """Restore bundled SoccerMon/SkillCorner sample workspace strictly offline."""
    prov = load_sample_provenance()
    workspace = workspace_from_json(WORKSPACE_PATH.read_bytes())
    workspace.mode = 'real_sample'
    workspace.demo = False
    workspace.db_path = None
    workspace.sample_provenance = prov
    return workspace


def load_universal_starter_workspace() -> Workspace:
    """Build a simple, universal multi-date starter demo combining sample.csv with a 4-tier pathway.

    Uses every row from sample.csv verbatim (weekly CMJ & 10 m Sprint across 4 dates) alongside
    synthetic demo athletes across U-15, U-17, U-19, and First Team with 6 universal tests across
    multiple weekly dates (Nov 6, 13, 20, 27) plus 35 days of daily sRPE load and wellness.
    Contains zero real private client/athlete records.
    """
    w = Workspace(
        preferences=Preferences(
            brand='Performance Lab · Universal Starter',
            sports=('Multi-Sport',),
            teams=('First Team', 'U-15', 'U-17', 'U-19'),
        ),
        demo=True,
        mode='demo',
        db_path=None,
        sample_provenance={
            'kind': 'universal_starter_demo',
            'includes_sample_csv': True,
            'synthetic': True,
            'note': 'Fictional multi-date universal testing & load starter workspace (includes repo sample.csv).',
        },
    )

    squads = (
        Squad('u15', 'U-15', 'Academy', 'Multi-Sport', 1),
        Squad('u17', 'U-17', 'Academy', 'Multi-Sport', 2),
        Squad('u19', 'U-19', 'Academy', 'Multi-Sport', 3),
        Squad('first-team', 'First Team', 'Elite', 'Multi-Sport', 4),
    )
    for squad in squads:
        w.squads[squad.squad_id] = squad

    # Configure the 6 simple universal tests with documented protocols, targets, and SEM for MDC95
    universal_specs = {
        ('10 m Sprint', 's'): (
            'lower', 1.85, 0.03,
            'Standing split start 0.5 m behind gate; best of 2 trials on flat surface (s).',
        ),
        ('20 m Sprint', 's'): (
            'lower', 3.15, 0.04,
            'Standing split start 0.5 m behind gate; timing gate at 20 m; best of 2 trials (s).',
        ),
        ('Countermovement Jump', 'cm'): (
            'higher', 38.0, 1.1,
            'Hands on hips (akimbo), self-selected depth; best of 3 trials (cm).',
        ),
        ('T-test', 's'): (
            'lower', 10.2, 0.15,
            'Standard 10 yd × 10 yd four-cone T-test; best of 2 trials (s).',
        ),
        ('Sit and Reach', 'cm'): (
            'higher', 15.0, 1.0,
            'Seated box sit-and-reach with knees extended, 2 s hold; best of 2 trials (cm).',
        ),
        ('Yo-Yo Intermittent Recovery Test', 'm'): (
            'higher', 1600.0, 80.0,
            '20 m shuttle Yo-Yo IR1 to two consecutive audio misses; total distance (m).',
        ),
    }
    for key, (direction, target, sem, proto) in universal_specs.items():
        w.catalog[key] = replace(
            w.catalog[key],
            direction=direction,
            protocol=proto,
            reference=target,
            reference_source='Universal club starter benchmark (illustrative)',
            sem=sem,
            reliability_source='Starter test-retest estimate (illustrative)',
        )
        w.confirmed.add(key)

    w.windows['nov-2026'] = TestingWindow(
        window_id='nov-2026',
        name='Nov 2026 Universal Testing Block',
        start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 30),
        notes='4-week longitudinal testing block (Nov 6, 13, 20, 27).',
    )
    w.batteries['universal-core'] = TestBattery(
        battery_id='universal-core',
        name='Universal Core Testing Battery (6 Tests)',
        squad_id='',
        sport='Multi-Sport',
        tests=UNIVERSAL_CORE_TESTS,
    )

    # 8 fictional athletes across U-15 -> U-17 -> U-19 -> First Team (ATH-01 & ATH-02 carry sample.csv verbatim)
    athletes = (
        Athlete('ATH-01', 'Bima Santoso', 'Multi-Sport', 'First Team', 'Midfielder',
                dob=date(2003, 3, 14), sex='M', height_cm=177.0, body_mass_kg=72.0, squad_id='first-team'),
        Athlete('ATH-08', 'Arif Hidayat', 'Multi-Sport', 'First Team', 'Forward',
                dob=date(2002, 8, 22), sex='M', height_cm=180.0, body_mass_kg=75.0, squad_id='first-team'),
        Athlete('ATH-02', 'Ilham Kurniawan', 'Multi-Sport', 'U-19', 'Winger',
                dob=date(2008, 2, 10), sex='M', height_cm=173.0, body_mass_kg=65.5, squad_id='u19'),
        Athlete('ATH-07', 'Reza Alamsyah', 'Multi-Sport', 'U-19', 'Defender',
                dob=date(2008, 10, 5), sex='M', height_cm=176.0, body_mass_kg=68.0, squad_id='u19'),
        Athlete('ATH-05', 'Dimas Saputra', 'Multi-Sport', 'U-17', 'Midfielder',
                dob=date(2010, 4, 18), sex='M', height_cm=169.5, sitting_height_cm=87.0,
                body_mass_kg=59.0, anthro_measured_date=date(2026, 11, 6),
                father_height_cm=176.0, mother_height_cm=162.0, squad_id='u17'),
        Athlete('ATH-06', 'Fajar Nugroho', 'Multi-Sport', 'U-17', 'Forward',
                dob=date(2010, 9, 12), sex='M', height_cm=167.0, sitting_height_cm=85.5,
                body_mass_kg=56.5, anthro_measured_date=date(2026, 11, 6),
                father_height_cm=174.0, mother_height_cm=161.0, squad_id='u17'),
        Athlete('ATH-03', 'Raka Pratama', 'Multi-Sport', 'U-15', 'Midfielder',
                dob=date(2012, 1, 25), sex='M', height_cm=160.5, sitting_height_cm=82.0,
                body_mass_kg=49.5, anthro_measured_date=date(2026, 11, 6),
                father_height_cm=175.0, mother_height_cm=160.0, squad_id='u15'),
        Athlete('ATH-04', 'Bagas Mahendra', 'Multi-Sport', 'U-15', 'Defender',
                dob=date(2012, 11, 3), sex='M', height_cm=155.0, sitting_height_cm=79.5,
                body_mass_kg=45.0, anthro_measured_date=date(2026, 11, 6),
                father_height_cm=173.0, mother_height_cm=159.0, squad_id='u15'),
    )
    for athlete in athletes:
        w.athletes[athlete.athlete_id] = athlete

    # 1. Include every observation from sample.csv verbatim (weekly dates: Nov 6, 13, 20, 27)
    sample_csv_path = REPO_ROOT / 'sample.csv'
    sample_keys: set[tuple[str, str, str, date]] = set()
    if sample_csv_path.exists():
        checked = validate_csv(sample_csv_path.read_bytes(), w.catalog)
        if not checked.fatal and checked.valid:
            w.add(checked.valid, preserve_confirmed=True)
            sample_keys = {row.key for row in checked.valid}

    # 2. Multi-date longitudinal observations across 4 weekly dates (Nov 6, 13, 20, 27)
    d1, d2, d3, d4 = date(2026, 11, 6), date(2026, 11, 13), date(2026, 11, 20), date(2026, 11, 27)
    longitudinal_series: list[tuple[str, str, str, list[tuple[date, float]]]] = [
        # ATH-01 (First Team) — complements sample.csv CMJ & 10m Sprint with Nov 13 sprint + other core tests
        ('ATH-01', '10 m Sprint', 's', [(d2, 1.85)]),
        ('ATH-01', '20 m Sprint', 's', [(d1, 3.16), (d2, 3.13), (d3, 3.08), (d4, 3.09)]),
        ('ATH-01', 'T-test', 's', [(d1, 10.15), (d3, 9.92), (d4, 9.88)]),
        ('ATH-01', 'Sit and Reach', 'cm', [(d1, 14.5), (d3, 15.8), (d4, 16.5)]),
        ('ATH-01', 'Yo-Yo Intermittent Recovery Test', 'm', [(d1, 1720.0), (d4, 1880.0)]),
        # ATH-08 (First Team)
        ('ATH-08', '10 m Sprint', 's', [(d1, 1.82), (d2, 1.80), (d3, 1.78), (d4, 1.77)]),
        ('ATH-08', '20 m Sprint', 's', [(d1, 3.09), (d2, 3.06), (d3, 3.03), (d4, 3.01)]),
        ('ATH-08', 'Countermovement Jump', 'cm', [(d1, 39.2), (d2, 39.8), (d3, 40.6), (d4, 41.2)]),
        ('ATH-08', 'T-test', 's', [(d1, 9.95), (d3, 9.78), (d4, 9.72)]),
        ('ATH-08', 'Sit and Reach', 'cm', [(d1, 16.0), (d3, 17.0), (d4, 17.5)]),
        ('ATH-08', 'Yo-Yo Intermittent Recovery Test', 'm', [(d1, 1800.0), (d4, 1960.0)]),
        # ATH-02 (U-19) — complements sample.csv CMJ & 10m Sprint
        ('ATH-02', '10 m Sprint', 's', [(d2, 1.99), (d4, 1.94)]),
        ('ATH-02', 'Countermovement Jump', 'cm', [(d2, 32.1), (d4, 33.1)]),
        ('ATH-02', '20 m Sprint', 's', [(d1, 3.34), (d2, 3.31), (d3, 3.27), (d4, 3.24)]),
        ('ATH-02', 'T-test', 's', [(d1, 10.55), (d3, 10.35), (d4, 10.22)]),
        ('ATH-02', 'Sit and Reach', 'cm', [(d1, 13.0), (d3, 14.2), (d4, 15.0)]),
        ('ATH-02', 'Yo-Yo Intermittent Recovery Test', 'm', [(d1, 1520.0), (d4, 1680.0)]),
        # ATH-07 (U-19)
        ('ATH-07', '10 m Sprint', 's', [(d1, 1.91), (d2, 1.89), (d3, 1.87), (d4, 1.86)]),
        ('ATH-07', '20 m Sprint', 's', [(d1, 3.24), (d2, 3.21), (d3, 3.18), (d4, 3.16)]),
        ('ATH-07', 'Countermovement Jump', 'cm', [(d1, 35.0), (d2, 35.6), (d3, 36.2), (d4, 36.8)]),
        ('ATH-07', 'T-test', 's', [(d1, 10.30), (d3, 10.12), (d4, 10.05)]),
        ('ATH-07', 'Sit and Reach', 'cm', [(d1, 14.0), (d3, 15.0), (d4, 15.5)]),
        ('ATH-07', 'Yo-Yo Intermittent Recovery Test', 'm', [(d1, 1560.0), (d4, 1720.0)]),
        # ATH-05 (U-17)
        ('ATH-05', '10 m Sprint', 's', [(d1, 1.96), (d2, 1.95), (d3, 1.92), (d4, 1.90)]),
        ('ATH-05', '20 m Sprint', 's', [(d1, 3.32), (d2, 3.30), (d3, 3.26), (d4, 3.23)]),
        ('ATH-05', 'Countermovement Jump', 'cm', [(d1, 33.4), (d2, 34.0), (d3, 34.7), (d4, 35.2)]),
        ('ATH-05', 'T-test', 's', [(d1, 10.62), (d3, 10.44), (d4, 10.35)]),
        ('ATH-05', 'Sit and Reach', 'cm', [(d1, 12.5), (d3, 13.8), (d4, 14.6)]),
        ('ATH-05', 'Yo-Yo Intermittent Recovery Test', 'm', [(d1, 1360.0), (d4, 1520.0)]),
        # ATH-06 (U-17)
        ('ATH-06', '10 m Sprint', 's', [(d1, 2.02), (d2, 2.00), (d3, 1.97), (d4, 1.95)]),
        ('ATH-06', '20 m Sprint', 's', [(d1, 3.40), (d2, 3.38), (d3, 3.34), (d4, 3.31)]),
        ('ATH-06', 'Countermovement Jump', 'cm', [(d1, 31.8), (d2, 32.3), (d3, 32.9), (d4, 33.6)]),
        ('ATH-06', 'T-test', 's', [(d1, 10.80), (d3, 10.60), (d4, 10.48)]),
        ('ATH-06', 'Sit and Reach', 'cm', [(d1, 13.5), (d3, 14.5), (d4, 15.2)]),
        ('ATH-06', 'Yo-Yo Intermittent Recovery Test', 'm', [(d1, 1280.0), (d4, 1440.0)]),
        # ATH-03 (U-15)
        ('ATH-03', '10 m Sprint', 's', [(d1, 2.09), (d2, 2.07), (d3, 2.04), (d4, 2.02)]),
        ('ATH-03', '20 m Sprint', 's', [(d1, 3.55), (d2, 3.52), (d3, 3.48), (d4, 3.45)]),
        ('ATH-03', 'Countermovement Jump', 'cm', [(d1, 28.5), (d2, 29.1), (d3, 29.8), (d4, 30.4)]),
        ('ATH-03', 'T-test', 's', [(d1, 11.20), (d3, 11.02), (d4, 10.88)]),
        ('ATH-03', 'Sit and Reach', 'cm', [(d1, 11.0), (d3, 12.2), (d4, 13.0)]),
        ('ATH-03', 'Yo-Yo Intermittent Recovery Test', 'm', [(d1, 1080.0), (d4, 1240.0)]),
        # ATH-04 (U-15)
        ('ATH-04', '10 m Sprint', 's', [(d1, 2.15), (d2, 2.13), (d3, 2.10), (d4, 2.08)]),
        ('ATH-04', '20 m Sprint', 's', [(d1, 3.64), (d2, 3.61), (d3, 3.57), (d4, 3.54)]),
        ('ATH-04', 'Countermovement Jump', 'cm', [(d1, 26.8), (d2, 27.4), (d3, 28.0), (d4, 28.7)]),
        ('ATH-04', 'T-test', 's', [(d1, 11.45), (d3, 11.25), (d4, 11.12)]),
        ('ATH-04', 'Sit and Reach', 'cm', [(d1, 10.5), (d3, 11.8), (d4, 12.6)]),
        ('ATH-04', 'Yo-Yo Intermittent Recovery Test', 'm', [(d1, 1000.0), (d4, 1160.0)]),
    ]
    extra_rows: list[Result] = []
    for aid, test_name, unit, points in longitudinal_series:
        for obs_day, val in points:
            res = Result(obs_day, aid, test_name, val, unit)
            if res.key not in sample_keys:
                extra_rows.append(res)
    w.add(extra_rows, preserve_confirmed=True)

    # 3. 35 days of daily sRPE load & 1-5 wellness (Oct 24 -> Nov 27) so ACWR & IDP readiness work immediately
    start_day = date(2026, 10, 24)
    weekly_pattern = [
        ('Training', 70.0, 5.5),   # Sat
        ('Recovery', 35.0, 2.5),   # Sun
        ('Training', 75.0, 6.0),   # Mon
        ('Gym/S&C', 60.0, 6.5),    # Tue
        ('Training', 80.0, 7.0),   # Wed
        ('Training', 65.0, 5.0),   # Thu
        ('Match', 85.0, 8.0),      # Fri
    ]
    tier_scale = {'first-team': 1.08, 'u19': 1.0, 'u17': 0.90, 'u15': 0.80}
    for idx, athlete in enumerate(athletes):
        scale = tier_scale[athlete.squad_id]
        for offset in range(35):
            day = start_day + timedelta(days=offset)
            sess_type, base_dur, base_rpe = weekly_pattern[offset % 7]
            # Give ATH-07 an acute workload ramp in the final week to demonstrate elevated ACWR flag
            rpe_bump = 1.6 if (athlete.athlete_id == 'ATH-07' and offset >= 30) else 0.0
            dur = round(base_dur * scale, 1)
            rpe = min(10.0, round(base_rpe + ((idx % 3) - 1) * 0.25 + rpe_bump, 1))
            if athlete.athlete_id == 'ATH-04' and offset >= 32:
                # Modified load on final 3 days for minor hamstring tightness example
                dur = 35.0
                rpe = 3.0
                sess_type = 'Rehab'
            entry = LoadEntry(
                obs_date=day,
                athlete_id=athlete.athlete_id,
                session_type=sess_type,
                session_label='Main',
                duration_min=dur,
                rpe=rpe,
                srpe_au=round(dur * rpe, 1),
            )
            w.load_entries[entry.key] = entry

            # 1-5 wellness (5 = best recovery)
            fatigue_drop = -1.5 if (athlete.athlete_id == 'ATH-07' and offset >= 32) else 0.0
            base_w = 4.0 + (0.5 if offset % 7 == 1 else 0.0)
            w.wellness_entries[(day, athlete.athlete_id)] = WellnessEntry(
                obs_date=day,
                athlete_id=athlete.athlete_id,
                sleep_quality=max(1.0, min(5.0, round(base_w + fatigue_drop * 0.5, 1))),
                fatigue=max(1.0, min(5.0, round(base_w + fatigue_drop, 1))),
                soreness=max(1.0, min(5.0, round(base_w - 0.3 + fatigue_drop * 0.7, 1))),
                stress=4.0,
                mood=max(1.0, min(5.0, round(4.2 + fatigue_drop * 0.4, 1))),
                sleep_hours=round(7.8 + (0.4 if offset % 7 == 1 else 0.0) + fatigue_drop * 0.3, 1),
                readiness_1_10=max(1.0, min(10.0, round(7.8 + fatigue_drop * 1.2, 1))),
            )

    w.availability_entries[(date(2026, 11, 27), 'ATH-04')] = AvailabilityEntry(
        obs_date=date(2026, 11, 27),
        athlete_id='ATH-04',
        status='Modified',
        notes='Demo modified training (mild hamstring tightness).',
    )
    w.injury_episodes['INJ-001'] = InjuryEpisode(
        episode_id='INJ-001',
        athlete_id='ATH-04',
        onset_date=date(2026, 11, 25),
        rtt_date=date(2026, 11, 27),
        rtp_date=None,
        body_region='Hamstring',
        side='Left',
        mechanism='Non-Contact',
        context='Training',
        clinical_clearance_noted=False,
        notes='Illustrative demo episode (non-clinical).',
    )
    return w
