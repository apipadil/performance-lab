import io
import json
import re
import sys
import urllib.request
import zipfile
from datetime import date
from pathlib import Path

import pytest

from core.samples import SAMPLES_DIR, load_real_sample_workspace, load_sample_provenance
from core.workload import compute_wellness_zscores, compute_workload_series


def test_real_sample_provenance_and_workspace_loads_genuine_open_data():
    prov = load_sample_provenance()
    assert prov['license'] and 'CC BY' in prov['license']
    assert prov['sources'] and any('SoccerMon' in s['name'] for s in prov['sources'])
    assert Path('data/samples/real_sample_workspace.json').stat().st_size < 2_000_000

    w = load_real_sample_workspace()
    assert w.mode == 'real_sample' and not w.demo and w.db_path is None
    assert len(w.load_entries) >= 300
    assert len(w.wellness_entries) >= 300
    soccermon_athletes = [a for a in w.athletes.values() if a.athlete_id.startswith('SM-')]
    assert len(soccermon_athletes) >= 10
    assert all(a.dob is None and a.father_height_cm is None for a in soccermon_athletes)

    aid = soccermon_athletes[0].athlete_id
    wl = compute_workload_series(w.load_entries.values(), aid)
    assert wl.latest is not None and wl.latest.ewma_chronic is not None and wl.latest.ewma_chronic > 0
    wz = compute_wellness_zscores(w.wellness_entries.values(), aid)
    assert len(wz) > 0
    assert len(Path('sample.csv').read_text(encoding='utf-8').splitlines()) == 12


def test_real_sample_no_fabricated_demographics_and_separated_skillcorner_squad():
    w = load_real_sample_workspace()
    assert len(w.athletes) >= 30
    for athlete in w.athletes.values():
        assert athlete.dob is None
        assert athlete.sex == ''
        assert athlete.height_cm is None
        assert athlete.sitting_height_cm is None
        assert athlete.anthro_measured_date is None
        assert athlete.body_mass_kg is None
        assert athlete.father_height_cm is None
        assert athlete.mother_height_cm is None

    sm_squads = [s for s in w.squads.values() if s.squad_id.startswith('SM-')]
    sc_squads = [s for s in w.squads.values() if s.squad_id.startswith('SC-')]
    assert len(sm_squads) == 1 and sm_squads[0].tier == 'Elite'
    assert len(sc_squads) == 1 and sc_squads[0].tier == 'Elite'
    assert 'SkillCorner Open Data' in sc_squads[0].name
    assert sm_squads[0].squad_id != sc_squads[0].squad_id

    sm_athletes = [a for a in w.athletes.values() if a.athlete_id.startswith('SM-')]
    sc_athletes = [a for a in w.athletes.values() if a.athlete_id.startswith('SC-')]
    assert 16 <= len(sm_athletes) <= 20
    assert 20 <= len(sc_athletes) <= 24
    assert all(a.squad_id == sm_squads[0].squad_id for a in sm_athletes)
    assert all(a.squad_id == sc_squads[0].squad_id for a in sc_athletes)

    psv_key = ('Peak Sprint Velocity (PSV99)', 'km/h')
    hsr_key = ('HSR Distance / Match', 'm')
    assert psv_key in w.confirmed and w.catalog[psv_key].protocol.strip()
    assert hsr_key in w.confirmed and w.catalog[hsr_key].protocol.strip()
    assert any(r.series == psv_key and r.athlete_id.startswith('SC-') for r in w.rows.values())
    assert any(r.series == hsr_key and r.athlete_id.startswith('SC-') for r in w.rows.values())
    assert all(r.athlete_id.startswith('SC-') for r in w.rows.values())


def test_real_sample_provenance_matches_workspace_counts_and_documents_caveats():
    prov = load_sample_provenance()
    w = load_real_sample_workspace()

    assert prov['schema_version'] == 1
    assert '10.5281/zenodo.10033832' in json.dumps(prov['sources'])
    assert 'Midoglu' in json.dumps(prov['sources'])
    assert 'SimulaMet' in json.dumps(prov['sources'])
    assert 'SkillCorner Open Data' in json.dumps(prov['sources'])
    assert 'CC BY 4.0' in prov['license']

    sm_window = prov['soccermon_window']
    start = date.fromisoformat(sm_window['start_date'])
    end = date.fromisoformat(sm_window['end_date'])
    span_days = (end - start).days + 1
    assert 98 <= span_days <= 112

    counts = prov['counts']
    assert counts['soccermon_athletes'] == sum(1 for a in w.athletes.values() if a.athlete_id.startswith('SM-'))
    assert counts['skillcorner_athletes'] == sum(1 for a in w.athletes.values() if a.athlete_id.startswith('SC-'))
    assert counts['load_entries'] == len(w.load_entries)
    assert counts['wellness_entries'] == len(w.wellness_entries)
    assert counts['injury_episodes'] == len(w.injury_episodes)
    assert counts['availability_entries'] == len(w.availability_entries)
    assert counts['observations'] == len(w.rows)

    omitted = set(prov['intentionally_omitted_fields'])
    for field_name in ('dob', 'sex', 'height_cm', 'sitting_height_cm', 'body_mass_kg', 'father_height_cm', 'mother_height_cm'):
        assert field_name in omitted
    assert prov['wellness_polarity']['scale'] == '1-5'
    assert prov['wellness_polarity']['higher_is_better'] is True
    assert w.sample_provenance == prov


def test_soccermon_numerical_bounds_and_no_fabricated_clinical_dates():
    w = load_real_sample_workspace()
    for entry in w.load_entries.values():
        assert entry.athlete_id.startswith('SM-')
        assert entry.session_type == 'Training'
        assert entry.duration_min is not None and entry.duration_min > 0
        assert entry.rpe is not None and 0.0 <= entry.rpe <= 10.0
        assert entry.srpe_au is not None
        assert abs(entry.srpe_au - (entry.rpe * entry.duration_min)) < 1e-6

    for entry in w.wellness_entries.values():
        assert entry.athlete_id.startswith('SM-')
        for field_name in ('sleep_quality', 'fatigue', 'soreness', 'stress', 'mood'):
            val = getattr(entry, field_name)
            if val is not None:
                assert 1.0 <= val <= 5.0 and val == int(val)
        if entry.sleep_hours is not None:
            assert 0.0 <= entry.sleep_hours <= 24.0
        if entry.readiness_1_10 is not None:
            assert 1.0 <= entry.readiness_1_10 <= 10.0 and entry.readiness_1_10 == int(entry.readiness_1_10)

    for episode in w.injury_episodes.values():
        assert episode.athlete_id.startswith('SM-')
        assert episode.rtt_date is None
        assert episode.rtp_date is None
        assert episode.clinical_clearance_noted is False
        assert episode.mechanism == 'Unknown'


def test_loader_is_offline_and_returns_fresh_workspace_instances(monkeypatch):
    def _forbid_network(*args, **kwargs):
        raise AssertionError('Runtime sample loader must never perform network calls.')

    monkeypatch.setattr(urllib.request, 'urlopen', _forbid_network)
    assert SAMPLES_DIR == Path(__file__).resolve().parents[1] / 'data' / 'samples'
    w1 = load_real_sample_workspace()
    w2 = load_real_sample_workspace()
    assert w1 is not w2
    assert w1.sample_provenance == w2.sample_provenance


def test_build_real_samples_etl_is_deterministic_and_excludes_zero_duration(tmp_path):
    scripts_dir = str(Path(__file__).resolve().parents[1] / 'scripts')
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import build_real_samples as etl

    zip_path = tmp_path / 'subjective.zip'
    players = [f'TeamA-00000000-0000-0000-0000-{i:012d}' for i in range(1, 3)]
    session_payload = {
        players[0]: [
            {'date': '27.07.2020', 'duration': 60, 'rpe': 5, 'srpe': 300},
            {'date': '27.07.2020', 'duration': 40, 'rpe': 4, 'srpe': 160},
            {'date': '28.07.2020', 'duration': 0, 'rpe': 7, 'srpe': 0},
        ],
        players[1]: [
            {'date': '27.07.2020', 'duration': 75, 'rpe': 6, 'srpe': 450},
        ],
    }

    def _csv_bytes(header: list[str], rows: list[list[str]]) -> bytes:
        buf = io.StringIO()
        buf.write(','.join(header) + '\n')
        for row in rows:
            buf.write(','.join(row) + '\n')
        return buf.getvalue().encode('utf-8')

    with zipfile.ZipFile(zip_path, 'w') as zf:
        zf.writestr('subjective/training-load/session.json', json.dumps(session_payload))
        zf.writestr(
            'subjective/training-load/daily_load.csv',
            _csv_bytes(['Date', *players], [['27.07.2020', '460.0', '450.0'], ['28.07.2020', '0.0', '0.0']]),
        )
        for name, first_col in (
            ('fatigue', 'Fatigue Data'),
            ('soreness', 'Soreness Data'),
            ('sleep_quality', 'SleepQuality Data'),
            ('stress', 'Date'),
            ('mood', 'Mood Data'),
            ('sleep_duration', 'SleepDurH Data'),
            ('readiness', 'Readiness Data'),
        ):
            val_a = '7.5' if name == 'sleep_duration' else ('7' if name == 'readiness' else '4')
            val_b = '8.0' if name == 'sleep_duration' else ('8' if name == 'readiness' else '3')
            zf.writestr(
                f'subjective/wellness/{name}.csv',
                _csv_bytes([first_col, *players], [['27.07.2020', val_a, val_b]]),
            )
        zf.writestr(
            'subjective/injury/injury.csv',
            _csv_bytes(
                ['player_name', 'type', 'timestamp'],
                [[players[0], '"{""left_knee"":""minor""}"', '27.07.2020']],
            ),
        )
        zf.writestr(
            'subjective/illness/illness.csv',
            _csv_bytes(['player_name', 'problems', 'timestamp'], []),
        )

    sc_path = tmp_path / 'skillcorner.json'
    sc_path.write_text(
        json.dumps({
            'metadata': {
                'source': 'SkillCorner Open Data',
                'competition': 'Australia A-League Men',
                'season': '2024/2025',
                'repositoryUrl': 'https://github.com/SkillCorner/opendata',
                'licenseNote': 'Non-commercial research & portfolio use with attribution.',
                'physicalUnitNote': 'Physical metrics are per-full-match averages (PSV99 in km/h, distances in meters).',
                'generatedAt': '2026-12-20T00:00:00+00:00',
            },
            'players': [
                {
                    'id': 'SC-100-1-CM',
                    'shortName': 'A. Test',
                    'team': 'Sample FC',
                    'position': 'CM',
                    'matches': 12,
                    'avgMinutes': 90.0,
                    'physical': {'psv99': 28.5, 'hsrDistM': 610.0, 'sprintDistM': 140.0, 'totalDistM': 10800.0},
                }
            ],
        }),
        encoding='utf-8',
    )

    out_dir = tmp_path / 'out'
    ws_path, prov_path = etl.build_sample_artifacts(
        soccermon_zip=zip_path,
        skillcorner_json=sc_path,
        output_dir=out_dir,
        team='TeamA',
        start_date=date(2020, 7, 27),
        end_date=date(2020, 7, 28),
        max_players=2,
        skillcorner_club='Sample FC',
    )
    assert ws_path.stat().st_size < 2_000_000
    prov = json.loads(prov_path.read_text(encoding='utf-8'))
    assert prov['counts']['load_entries'] == 3
    assert prov['counts']['excluded_zero_or_invalid_sessions'] == 1
    assert prov['counts']['wellness_entries'] == 2
    assert prov['counts']['injury_episodes'] == 1
    assert prov['counts']['skillcorner_athletes'] == 1
    assert prov['counts']['observations'] == 4

    w = json.loads(ws_path.read_text(encoding='utf-8'))
    assert w['mode'] == 'real_sample'
    assert [a['athlete_id'] for a in w['athletes'] if a['athlete_id'].startswith('SM-')] == ['SM-A01', 'SM-A02']
    assert all(a['dob'] is None for a in w['athletes'])


def _import_etl():
    scripts_dir = str(Path(__file__).resolve().parents[1] / 'scripts')
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import build_real_samples as etl
    return etl


def _write_mini_soccermon_zip(
    zip_path: Path,
    *,
    session_payload: dict | str,
    daily_load_rows: list[list[str]],
    injury_rows: list[list[str]] | None = None,
    illness_rows: list[list[str]] | None = None,
) -> str:
    player = 'TeamA-00000000-0000-0000-0000-000000000001'

    def _csv_bytes(header: list[str], rows: list[list[str]]) -> bytes:
        buf = io.StringIO()
        buf.write(','.join(header) + '\n')
        for row in rows:
            buf.write(','.join(row) + '\n')
        return buf.getvalue().encode('utf-8')

    with zipfile.ZipFile(zip_path, 'w') as zf:
        zf.writestr(
            'subjective/training-load/session.json',
            session_payload if isinstance(session_payload, str) else json.dumps(session_payload),
        )
        zf.writestr('subjective/training-load/daily_load.csv', _csv_bytes(['Date', player], daily_load_rows))
        for name, first_col in (
            ('fatigue', 'Fatigue Data'),
            ('soreness', 'Soreness Data'),
            ('sleep_quality', 'SleepQuality Data'),
            ('stress', 'Date'),
            ('mood', 'Mood Data'),
            ('sleep_duration', 'SleepDurH Data'),
            ('readiness', 'Readiness Data'),
        ):
            val = '8.0' if name == 'sleep_duration' else ('8' if name == 'readiness' else '4')
            zf.writestr(f'subjective/wellness/{name}.csv', _csv_bytes([first_col, player], [['27.07.2020', val]]))
        zf.writestr(
            'subjective/injury/injury.csv',
            _csv_bytes(['player_name', 'type', 'timestamp'], injury_rows or []),
        )
        zf.writestr(
            'subjective/illness/illness.csv',
            _csv_bytes(['player_name', 'problems', 'timestamp'], illness_rows or []),
        )
    return player


def test_build_real_samples_catches_nan_and_empty_session_discrepancies(tmp_path):
    etl = _import_etl()
    player = 'TeamA-00000000-0000-0000-0000-000000000001'
    zip_path = tmp_path / 'subjective_nan_gap.zip'
    _write_mini_soccermon_zip(
        zip_path,
        session_payload=(
            '{"' + player + '": ['
            '{"date": "27.07.2020", "duration": 60, "rpe": 5, "srpe": NaN}'
            ']}'
        ),
        daily_load_rows=[
            ['27.07.2020', '300.0'],  # NaN session must NOT poison raw_sum and hide this 300 AU discrepancy
            ['28.07.2020', '420.0'],  # zero session.json entries with non-zero daily_load.csv
            ['29.07.2020', '0.0'],    # normal rest day -> NOT a discrepancy
        ],
    )
    _, prov_path = etl.build_sample_artifacts(
        soccermon_zip=zip_path,
        output_dir=tmp_path / 'out',
        team='TeamA',
        start_date=date(2020, 7, 27),
        end_date=date(2020, 7, 29),
        max_players=1,
    )
    prov = json.loads(prov_path.read_text(encoding='utf-8'))
    assert prov['counts']['load_entries'] == 0
    assert prov['counts']['excluded_zero_or_invalid_sessions'] == 1
    assert prov['counts']['session_vs_daily_load_discrepancies'] == 2


def test_build_real_samples_cleans_temp_dir_on_download_failure(monkeypatch, tmp_path):
    etl = _import_etl()
    captured: list[Path] = []

    def _fail_download(dest_path: Path, url: str = etl.SOCCERMON_ZIP_URL) -> Path:
        captured.append(dest_path.parent)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b'partial')
        raise RuntimeError('simulated download failure')

    monkeypatch.setattr(etl, '_download_soccermon_zip', _fail_download)
    with pytest.raises(RuntimeError, match='simulated download failure'):
        etl.main(['--output-dir', str(tmp_path / 'out')])
    assert len(captured) == 1
    assert not captured[0].exists()


@pytest.mark.parametrize(
    ('session_payload', 'injury_rows', 'illness_rows', 'expected_fragments'),
    [
        (
            {'TeamA-00000000-0000-0000-0000-000000000001': []},
            [['TeamA-00000000-0000-0000-0000-000000000001', '', '27.07.2020']],
            None,
            ('injury.csv', 'row 2', 'empty JSON value'),
        ),
        (
            {'TeamA-00000000-0000-0000-0000-000000000001': []},
            [['TeamA-00000000-0000-0000-0000-000000000001', '"{not-json}"', '27.07.2020']],
            None,
            ('injury.csv', 'row 2', 'malformed JSON'),
        ),
        (
            {'TeamA-00000000-0000-0000-0000-000000000001': []},
            None,
            [['TeamA-00000000-0000-0000-0000-000000000001', '"{""fever"":true}"', '27.07.2020']],
            ('illness.csv', 'row 2', 'expected JSON list'),
        ),
        (
            {'TeamA-00000000-0000-0000-0000-000000000001': [{'date': '99.99.2020', 'duration': 60, 'rpe': 5, 'srpe': 300}]},
            None,
            None,
            ('session.json', 'TeamA-00000000-0000-0000-0000-000000000001', 'invalid date'),
        ),
    ],
)
def test_build_real_samples_reports_contextual_error_on_malformed_inputs(
    tmp_path, session_payload, injury_rows, illness_rows, expected_fragments
):
    etl = _import_etl()
    zip_path = tmp_path / 'malformed.zip'
    _write_mini_soccermon_zip(
        zip_path,
        session_payload=session_payload,
        daily_load_rows=[['27.07.2020', '0.0']],
        injury_rows=injury_rows,
        illness_rows=illness_rows,
    )
    with pytest.raises(ValueError) as exc_info:
        etl.build_sample_artifacts(
            soccermon_zip=zip_path,
            output_dir=tmp_path / 'out',
            team='TeamA',
            start_date=date(2020, 7, 27),
            end_date=date(2020, 7, 27),
            max_players=1,
        )
    message = str(exc_info.value)
    for fragment in expected_fragments:
        assert fragment in message


def test_real_sample_workspace_contains_no_raw_soccermon_uuids():
    uuid_re = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', re.IGNORECASE)
    for path in (SAMPLES_DIR / 'real_sample_workspace.json', SAMPLES_DIR / 'PROVENANCE.json'):
        text = path.read_text(encoding='utf-8')
        assert 'TeamA-' not in text
        assert 'TeamB-' not in text
        assert uuid_re.findall(text) == []
