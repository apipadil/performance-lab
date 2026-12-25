from datetime import date
import json
import pytest

from core.catalog import (
    AVAILABILITY_STATUSES,
    BODY_REGIONS,
    INJURY_MECHANISMS,
    INJURY_SIDES,
    SESSION_TYPES,
    SQUAD_TIERS,
    Athlete,
    BilateralPair,
    LoadThresholds,
    Squad,
    TestBattery as Battery,
    TestingWindow as Window,
    starter_catalog,
)
from core.data import (
    SNAPSHOT_VERSION,
    AvailabilityEntry,
    InjuryEpisode,
    LoadEntry,
    Result,
    WellnessEntry,
    Workspace,
    load_csv_bytes,
    roster_csv_bytes,
    validate_load_csv,
    validate_roster_csv,
    validate_wellness_csv,
    wellness_csv_bytes,
    workspace_from_json,
    workspace_to_json,
)


def test_starter_catalog_has_sitting_height_and_bilateral_templates():
    cat = starter_catalog()
    assert ('Sitting Height', 'cm') in cat
    assert ('NordBord Hamstring Left', 'N') in cat
    assert ('NordBord Hamstring Right', 'N') in cat
    assert ('Single-Leg CMJ Left', 'cm') in cat
    assert ('Single-Leg CMJ Right', 'cm') in cat
    assert ('Adductor Squeeze Left', 'N') in cat
    assert ('Adductor Squeeze Right', 'N') in cat
    assert SQUAD_TIERS == ('Academy', 'Elite')
    assert 'Training' in SESSION_TYPES and 'Match' in SESSION_TYPES
    assert 'Available' in AVAILABILITY_STATUSES
    assert 'Hamstring' in BODY_REGIONS
    assert 'Right' in INJURY_SIDES
    assert 'Non-Contact' in INJURY_MECHANISMS


def test_load_csv_rejects_duplicates_and_supports_gps_merge():
    raw = (
        'date,athlete_id,session_type,session_label,duration_min,rpe,total_distance_m,hsr_distance_m,sprint_distance_m\n'
        '2026-10-01,ATH-01,Training,AM,60,7,,,\n'
        '2026-10-01,ATH-01,Training,AM,60,7,,,\n'
    ).encode()
    res = validate_load_csv(raw)
    assert res.rejected == 2 and not res.valid

    w = Workspace()
    e1 = LoadEntry(date(2026, 10, 1), 'ATH-01', 'Training', 'AM', duration_min=60.0, rpe=7.0, srpe_au=420.0)
    w.add_load_entries([e1])
    gps = LoadEntry(date(2026, 10, 1), 'ATH-01', 'Training', 'AM', total_distance_m=6400.0, hsr_distance_m=520.0)
    with pytest.raises(ValueError, match='Duplicate'):
        w.add_load_entries([gps], merge_gps=False)
    w.add_load_entries([gps], merge_gps=True)
    merged = w.load_entries[(date(2026, 10, 1), 'ATH-01', 'Training', 'AM')]
    assert merged.srpe_au == 420.0 and merged.total_distance_m == 6400.0 and merged.hsr_distance_m == 520.0


def test_load_csv_optional_columns_srpe_auto_compute_and_bounds():
    raw = (
        'date,athlete_id,session_type,session_label,duration_min,rpe,total_distance_m,hsr_distance_m,sprint_distance_m,accelerations,decelerations,max_speed_kmh,notes\n'
        '2026-10-01,ATH-01,Training,Main,75,6,7200,480,120,42,38,31.4,Tactical\n'
        '2026-10-02,ATH-01,Training,Main,0,6,,,,,,,Bad duration\n'
        '2026-10-03,ATH-01,Training,Main,60,11,,,,,,,Bad RPE\n'
        '2026-10-04,ATH-01,Unknown,Main,60,5,,,,,,,Bad type\n'
    ).encode()
    res = validate_load_csv(raw)
    assert len(res.valid) == 1 and res.rejected == 3
    entry = res.valid[0]
    assert entry.srpe_au == pytest.approx(450.0)
    assert entry.accelerations == 42 and entry.decelerations == 38
    assert entry.max_speed_kmh == pytest.approx(31.4)
    assert validate_load_csv(load_csv_bytes(res.valid)).valid == res.valid

    existing_key = entry.key
    assert validate_load_csv(raw, existing_keys=[existing_key], merge_gps=False).rejected == 4
    merged_res = validate_load_csv(raw, existing_keys=[existing_key], merge_gps=True)
    assert len(merged_res.valid) == 1 and merged_res.rejected == 3


def test_roster_and_wellness_csv_validation_and_roundtrip():
    roster_raw = (
        'athlete_id,name,sport,team,squad_id,position,dob,sex,height_cm,sitting_height_cm,anthro_measured_date,body_mass_kg,father_height_cm,mother_height_cm,notes\n'
        'U15-01,Budi,Football,U-15,u15,CM,2012-03-14,M,164.5,84.0,2026-09-01,53.2,174.0,161.0,Academy\n'
    ).encode()
    r = validate_roster_csv(roster_raw)
    assert len(r.valid) == 1 and r.rejected == 0
    assert r.valid[0].sitting_height_cm == 84.0 and r.valid[0].anthro_measured_date == date(2026, 9, 1)
    assert validate_roster_csv(roster_csv_bytes(r.valid)).valid == r.valid

    well_raw = (
        'date,athlete_id,sleep_quality,fatigue,soreness,stress,mood,sleep_hours,readiness_1_10,notes\n'
        '2026-10-01,U15-01,4,4,3,5,4,8.5,8,Good\n'
        '2026-10-02,U15-01,6,4,3,5,4,8.0,8,Out of range\n'
    ).encode()
    wr = validate_wellness_csv(well_raw)
    assert len(wr.valid) == 1 and wr.rejected == 1
    assert validate_wellness_csv(wellness_csv_bytes(wr.valid)).valid == wr.valid


def test_roster_and_wellness_csv_reject_unsafe_text_and_out_of_bounds():
    bad_roster = (
        'athlete_id,name,sport,team,squad_id,position,dob,sex,height_cm,sitting_height_cm,anthro_measured_date,body_mass_kg,father_height_cm,mother_height_cm,notes\n'
        'U15-01,=HYPERLINK("x"),Football,U-15,u15,CM,2012-03-14,M,164.5,84.0,2026-09-01,53.2,174.0,161.0,OK\n'
        'U15-02,Adi,Football,U-15,u15,CM,2012-03-14,M,-164.5,84.0,2026-09-01,53.2,174.0,161.0,OK\n'
    ).encode()
    rr = validate_roster_csv(bad_roster)
    assert not rr.valid and rr.rejected == 2

    bad_well = (
        'date,athlete_id,sleep_quality,fatigue,soreness,stress,mood,sleep_hours,readiness_1_10,notes\n'
        '2026-10-01,U15-01,4,4,3,5,4,25.0,8,Too many hours\n'
        '2026-10-02,U15-01,4,4,3,5,4,8.0,11,Bad readiness\n'
    ).encode()
    wr = validate_wellness_csv(bad_well)
    assert not wr.valid and wr.rejected == 2


def test_upsert_observations_guards_overwrite_and_protocol_confirmation():
    w = Workspace()
    key = ('Countermovement Jump', 'cm')
    w.catalog[key] = w.catalog[key].__class__(**{**w.catalog[key].__dict__, 'protocol': 'Force plate v1'})
    r1 = Result(date(2026, 10, 1), 'ATH-01', 'Countermovement Jump', 38.0, 'cm')
    w.add([r1])
    w.confirmed.add(key)
    r2 = Result(date(2026, 10, 1), 'ATH-01', 'Countermovement Jump', 39.2, 'cm')
    with pytest.raises(ValueError, match='Overwrite'):
        w.upsert_observations([r2], overwrite=False)
    w.upsert_observations([r2], overwrite=True, preserve_confirmed=True)
    assert w.rows[r1.key].value == 39.2 and key in w.confirmed
    w.upsert_observations([Result(date(2026, 10, 8), 'ATH-01', 'Countermovement Jump', 40.0, 'cm')],
                          overwrite=False, preserve_confirmed=False)
    assert key not in w.confirmed

    w.confirmed.add(key)
    w.add([Result(date(2026, 10, 15), 'ATH-01', 'Countermovement Jump', 41.0, 'cm')], preserve_confirmed=True)
    assert key in w.confirmed


def test_snapshot_v2_roundtrip_and_v1_backward_compatibility():
    assert SNAPSHOT_VERSION == 2
    w = Workspace(mode='local_db', db_path='C:/tmp/ignored.db', sample_provenance={'source': 'test'})
    w.squads['u17'] = Squad('u17', 'U-17', 'Academy', 'Football', 3)
    w.windows['pre'] = Window('pre', 'Pre-Season', date(2026, 8, 1), date(2026, 8, 21), 'Baseline')
    w.batteries['bat1'] = Battery('bat1', 'U-17 Core', 'u17', 'Football', (('Countermovement Jump', 'cm'),))
    w.athletes['A1'] = Athlete('A1', name='Player One', sport='Football', team='Old Team', squad_id='u17',
                               dob=date(2010, 5, 10), sex='M', sitting_height_cm=88.0,
                               anthro_measured_date=date(2026, 9, 1), father_height_cm=178.0, mother_height_cm=165.0)
    w.bilateral_pairs['nb'] = BilateralPair('nb', 'NordBord Hamstring', 'NordBord Hamstring Left', 'NordBord Hamstring Right', 'N', 15.0)
    w.add_load_entries([LoadEntry(date(2026, 10, 1), 'A1', 'Training', 'Main', 75.0, 6.0, 450.0)])
    w.wellness_entries[(date(2026, 10, 1), 'A1')] = WellnessEntry(date(2026, 10, 1), 'A1', 4.0, 4.0, 4.0, 4.0, 5.0, 8.0, 8.0)
    w.availability_entries[(date(2026, 10, 1), 'A1')] = AvailabilityEntry(date(2026, 10, 1), 'A1', 'Available')
    w.injury_episodes['EP1'] = InjuryEpisode('EP1', 'A1', date(2026, 9, 10), date(2026, 9, 20), date(2026, 9, 28),
                                             'Hamstring', 'Right', 'Non-Contact', 'Match', True, 'Cleared')
    raw = workspace_to_json(w)
    assert json.loads(raw)['schema_version'] == 2
    assert 'db_path' not in json.loads(raw)

    restored = workspace_from_json(raw)
    assert restored.db_path is None
    assert restored.squads['u17'].tier == 'Academy'
    assert restored.athletes['A1'].team == 'U-17'
    assert restored.athletes['A1'].father_height_cm == 178.0
    assert restored.windows['pre'].start_date == date(2026, 8, 1)
    assert restored.batteries['bat1'].tests == (('Countermovement Jump', 'cm'),)
    assert restored.bilateral_pairs['nb'].review_threshold_pct == 15.0
    assert isinstance(restored.preferences.load_thresholds, LoadThresholds)
    assert len(restored.load_entries) == 1 and len(restored.wellness_entries) == 1
    assert restored.availability_entries[(date(2026, 10, 1), 'A1')].status == 'Available'
    assert restored.injury_episodes['EP1'].rtp_date == date(2026, 9, 28)

    v1 = json.dumps({'schema_version': 1, 'catalog': [], 'athletes': [], 'observations': [], 'confirmed': []}).encode()
    w_v1 = workspace_from_json(v1)
    assert isinstance(w_v1, Workspace) and not w_v1.rows


def test_snapshot_rejects_null_required_floats_and_does_not_stringify_null():
    bad_lt = json.dumps({
        'schema_version': 2, 'catalog': [], 'confirmed': [],
        'preferences': {'load_thresholds': {'acwr_high': None}},
    }).encode()
    with pytest.raises(ValueError, match='acwr_high'):
        workspace_from_json(bad_lt)

    bad_pair = json.dumps({
        'schema_version': 2, 'catalog': [], 'confirmed': [],
        'bilateral_pairs': [{'pair_id': 'nb', 'label': 'NB', 'left_test': 'L', 'right_test': 'R', 'unit': 'N', 'review_threshold_pct': None}],
    }).encode()
    with pytest.raises(ValueError, match='review_threshold_pct'):
        workspace_from_json(bad_pair)

    null_strings = json.dumps({
        'schema_version': 2, 'mode': None, 'catalog': [], 'confirmed': [],
        'squads': [{'squad_id': 'u17', 'name': 'U-17', 'tier': 'Academy', 'sport': None, 'pathway_order': 1}],
        'windows': [{'window_id': 'w1', 'name': 'Pre', 'start_date': '2026-08-01', 'end_date': '2026-08-10', 'notes': None}],
        'batteries': [{'battery_id': 'b1', 'name': 'Core', 'squad_id': None, 'sport': None, 'tests': []}],
        'athletes': [{'athlete_id': 'A1', 'name': None, 'sport': None, 'team': None, 'squad_id': None,
                      'position': None, 'dob': None, 'sex': None, 'anthro_measured_date': None, 'notes': None}],
        'load_entries': [{'obs_date': '2026-10-01', 'athlete_id': 'A1', 'session_type': None,
                          'session_label': None, 'duration_min': 60, 'rpe': 5, 'notes': None}],
        'wellness_entries': [{'obs_date': '2026-10-01', 'athlete_id': 'A1', 'sleep_quality': 4, 'notes': None}],
        'availability_entries': [{'obs_date': '2026-10-01', 'athlete_id': 'A1', 'status': 'Available', 'notes': None}],
        'injury_episodes': [{'episode_id': 'E1', 'athlete_id': 'A1', 'onset_date': '2026-09-01',
                             'rtt_date': None, 'rtp_date': None, 'body_region': None, 'side': None,
                             'mechanism': None, 'context': None, 'notes': None}],
    }).encode()
    restored = workspace_from_json(null_strings)
    assert restored.mode == 'memory'
    assert restored.squads['u17'].sport == ''
    assert restored.windows['w1'].notes == ''
    assert restored.batteries['b1'].squad_id == '' and restored.batteries['b1'].sport == ''
    a = restored.athletes['A1']
    assert a.name == '' and a.sport == '' and a.team == '' and a.squad_id == '' and a.notes == ''
    le = restored.load_entries[(date(2026, 10, 1), 'A1', 'Training', 'Main')]
    assert le.session_label == 'Main' and le.notes == ''
    assert restored.wellness_entries[(date(2026, 10, 1), 'A1')].notes == ''
    assert restored.availability_entries[(date(2026, 10, 1), 'A1')].notes == ''
    ep = restored.injury_episodes['E1']
    assert ep.body_region == 'Other' and ep.side == 'Central/NA' and ep.mechanism == 'Unknown'
    assert ep.context == 'Training' and ep.notes == ''
