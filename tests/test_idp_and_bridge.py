from dataclasses import replace
from datetime import date, timedelta
from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from core.catalog import Athlete, BilateralPair, Squad
from core.data import AvailabilityEntry, InjuryEpisode, LoadEntry, Result, WellnessEntry, Workspace
from reports.idp import build_idp_pdf, build_squad_batch_zip, export_faselab_coach_lab_csv


def _academy_workspace() -> Workspace:
    w = Workspace()
    w.squads['u17'] = Squad('u17', 'U-17', 'Academy', 'Football', 3)
    w.squads['u19'] = Squad('u19', 'U-19', 'Academy', 'Football', 4)
    w.athletes['U17-01'] = Athlete(
        'U17-01',
        name='=2+2',
        sport='Football',
        team='U-17',
        squad_id='u17',
        position='CB',
        dob=date(2010, 2, 14),
        sex='M',
        father_height_cm=180.0,
        mother_height_cm=166.0,
        notes='PRIVATE_NOTE_NEVER_EXPORT',
    )
    w.bilateral_pairs['nb'] = BilateralPair(
        'nb', 'NordBord Hamstring', 'NordBord Hamstring Left', 'NordBord Hamstring Right', 'N', 15.0
    )
    for k in (
        ('Height', 'cm'),
        ('Body Mass', 'kg'),
        ('Countermovement Jump', 'cm'),
        ('NordBord Hamstring Left', 'N'),
        ('NordBord Hamstring Right', 'N'),
    ):
        sem = 0.8 if k == ('Countermovement Jump', 'cm') else None
        rel_src = 'Club reliability cohort' if sem is not None else ''
        w.catalog[k] = replace(w.catalog[k], protocol='Standard club v1', sem=sem, reliability_source=rel_src)
        w.confirmed.add(k)
    w.add([
        Result(date(2026, 6, 1), 'U17-01', 'Height', 171.0, 'cm'),
        Result(date(2026, 9, 1), 'U17-01', 'Height', 173.5, 'cm'),
        Result(date(2026, 9, 1), 'U17-01', 'Body Mass', 64.0, 'kg'),
        Result(date(2026, 6, 1), 'U17-01', 'Countermovement Jump', 35.0, 'cm'),
        Result(date(2026, 9, 1), 'U17-01', 'Countermovement Jump', 37.5, 'cm'),
        Result(date(2026, 9, 1), 'U17-01', 'NordBord Hamstring Left', 310.0, 'N'),
        Result(date(2026, 9, 1), 'U17-01', 'NordBord Hamstring Right', 360.0, 'N'),
    ], preserve_confirmed=True)
    w.add_load_entries([
        LoadEntry(
            date(2026, 8, 5) + timedelta(days=i),
            'U17-01',
            'Training',
            'Main',
            60.0,
            6.0,
            360.0,
            notes='LOAD_NOTE_SECRET',
        )
        for i in range(28)
    ])
    w.wellness_entries[(date(2026, 9, 1), 'U17-01')] = WellnessEntry(
        date(2026, 9, 1), 'U17-01', sleep_quality=4, fatigue=3, soreness=4, stress=4, mood=5, notes='WELLNESS_NOTE_SECRET'
    )
    w.availability_entries[(date(2026, 9, 1), 'U17-01')] = AvailabilityEntry(
        date(2026, 9, 1), 'U17-01', status='Available', notes='AVAIL_NOTE_SECRET'
    )
    w.injury_episodes['ep1'] = InjuryEpisode(
        'ep1', 'U17-01', onset_date=date(2026, 7, 1), rtp_date=date(2026, 7, 14),
        body_region='Hamstring', side='Left', mechanism='Non-Contact', notes='INJURY_NOTE_SECRET'
    )
    return w


def test_idp_pdf_privacy_and_opt_out_toggles():
    w = _academy_workspace()
    pdf_bytes = build_idp_pdf(
        w, 'U17-01', include_identity=False, include_maturation=True, include_workload=True, as_of=date(2026, 9, 1)
    )
    reader = PdfReader(BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    text = reader.pages[0].extract_text()
    assert 'U17-01' in text and 'Countermovement Jump' in text and 'ACWR' in text
    assert 'Bio-Band' in text and 'EWMA ACWR' in text and 'NordBord Hamstring' in text
    assert 'MDC95' in text and 'Available' in text
    for forbidden in (
        '2010-02-14',
        'PRIVATE_NOTE_NEVER_EXPORT',
        'LOAD_NOTE_SECRET',
        'WELLNESS_NOTE_SECRET',
        'AVAIL_NOTE_SECRET',
        'INJURY_NOTE_SECRET',
        '180.0',
        '166.0',
        '=2+2',
    ):
        assert forbidden not in text

    # Raw sex value must not be emitted anywhere as an athlete attribute
    assert 'Sex:' not in text and 'sex:' not in text

    stripped = PdfReader(
        BytesIO(build_idp_pdf(w, 'U17-01', include_maturation=False, include_workload=False, as_of=date(2026, 9, 1)))
    ).pages[0].extract_text()
    assert 'EWMA ACWR' not in stripped and 'Bio-Band' not in stripped
    assert 'ACWR' not in stripped and 'Growth Velocity' not in stripped


def test_idp_pdf_unknown_athlete_and_many_tests_stay_one_page():
    w = _academy_workspace()
    with pytest.raises(ValueError, match='athlete'):
        build_idp_pdf(w, 'UNKNOWN-99')

    extra_tests = [
        ('Squat Jump', 'cm'),
        ('Broad Jump', 'cm'),
        ('5 m Sprint', 's'),
        ('10 m Sprint', 's'),
        ('20 m Sprint', 's'),
        ('30 m Sprint', 's'),
        ('T-test', 's'),
        ('Illinois Agility', 's'),
        ('Yo-Yo Intermittent Recovery Test', 'm'),
        ('Sit and Reach', 'cm'),
    ]
    rows = []
    for idx, (name, unit) in enumerate(extra_tests):
        w.catalog[(name, unit)] = replace(w.catalog[(name, unit)], protocol='Club protocol v2')
        w.confirmed.add((name, unit))
        rows.append(Result(date(2026, 6, 1), 'U17-01', name, 10.0 + idx, unit))
        rows.append(Result(date(2026, 9, 1), 'U17-01', name, 10.5 + idx, unit))
    w.add(rows, preserve_confirmed=True)

    # Also add several extra bilateral pairs to stress vertical budget
    w.bilateral_pairs['slcmj'] = BilateralPair('slcmj', 'Single-Leg CMJ', 'Single-Leg CMJ Left', 'Single-Leg CMJ Right', 'cm', 10.0)
    w.bilateral_pairs['add'] = BilateralPair('add', 'Adductor Squeeze', 'Adductor Squeeze Left', 'Adductor Squeeze Right', 'N', 15.0)
    w.add([
        Result(date(2026, 9, 1), 'U17-01', 'Single-Leg CMJ Left', 18.0, 'cm'),
        Result(date(2026, 9, 1), 'U17-01', 'Single-Leg CMJ Right', 21.0, 'cm'),
        Result(date(2026, 9, 1), 'U17-01', 'Adductor Squeeze Left', 420.0, 'N'),
        Result(date(2026, 9, 1), 'U17-01', 'Adductor Squeeze Right', 440.0, 'N'),
    ], preserve_confirmed=True)

    pdf_bytes = build_idp_pdf(
        w, 'U17-01', include_identity=True, include_maturation=True, include_workload=True, as_of=date(2026, 9, 1)
    )
    reader = PdfReader(BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    text = reader.pages[0].extract_text()
    assert 'more tests in full export' in text
    assert '=2+2' in text
    assert 'PRIVATE_NOTE_NEVER_EXPORT' not in text


def test_idp_pdf_escapes_xml_and_handles_minimal_athlete():
    w = Workspace()
    w.athletes['MIN-01'] = Athlete('MIN-01', name='Alex <O&B>', team='Reserve', notes='SECRET')
    pdf_bytes = build_idp_pdf(w, 'MIN-01', include_identity=True, include_maturation=True, include_workload=True, as_of=date(2026, 9, 1))
    reader = PdfReader(BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    text = reader.pages[0].extract_text()
    assert 'MIN-01' in text and 'Alex <O&B>' in text
    assert 'SECRET' not in text


def test_idp_pdf_pathway_context_and_no_composite_readiness():
    w = _academy_workspace()
    w.athletes['U19-01'] = Athlete('U19-01', sport='Football', team='U-19', squad_id='u19', position='CB')
    w.add([Result(date(2026, 9, 1), 'U19-01', 'Countermovement Jump', 41.0, 'cm')], preserve_confirmed=True)
    text = PdfReader(
        BytesIO(build_idp_pdf(w, 'U17-01', include_maturation=True, include_workload=True, as_of=date(2026, 9, 1)))
    ).pages[0].extract_text()
    assert 'U-19' in text
    assert 'Readiness Score' not in text
    assert 'predicts injury' not in text.lower()
    assert 'does not predict injury' in text.lower()


def test_squad_batch_zip_and_faselab_bridge_anonymization():
    w = _academy_workspace()
    # Second member matched via team fallback (no squad_id)
    w.athletes['U17-02'] = Athlete('U17-02', name='Player Two', sport='Football', team='U-17', position='CM', notes='SECOND_SECRET')
    w.add([Result(date(2026, 9, 1), 'U17-02', 'Countermovement Jump', 39.0, 'cm')], preserve_confirmed=True)

    zbytes = build_squad_batch_zip(w, 'U-17', include_identity=True, as_of=date(2026, 9, 1))
    with ZipFile(BytesIO(zbytes)) as zf:
        names = zf.namelist()
        assert 'U17-01_IDP.pdf' in names and 'U17-02_IDP.pdf' in names and 'squad_summary.xlsx' in names
        assert len(PdfReader(BytesIO(zf.read('U17-01_IDP.pdf'))).pages) == 1
        wb = load_workbook(BytesIO(zf.read('squad_summary.xlsx')))
        assert 'Summary' in wb.sheetnames
        for secret in (
            'PRIVATE_NOTE_NEVER_EXPORT',
            'SECOND_SECRET',
            'LOAD_NOTE_SECRET',
            'WELLNESS_NOTE_SECRET',
            'AVAIL_NOTE_SECRET',
            'INJURY_NOTE_SECRET',
            '2010-02-14',
            '180.0',
            '166.0',
        ):
            assert all(secret not in str(v) for sh in wb for row in sh.values for v in row if v is not None)
        assert wb['Summary']['B2'].value == '=2+2' and wb['Summary']['B2'].data_type == 's'

    # Anonymized squad ZIP omits real names
    anon_zbytes = build_squad_batch_zip(w, 'U-17', include_identity=False, as_of=date(2026, 9, 1))
    with ZipFile(BytesIO(anon_zbytes)) as zf:
        wb = load_workbook(BytesIO(zf.read('squad_summary.xlsx')))
        assert wb['Summary']['B2'].value in (None, '')
        assert all('Player Two' not in str(v) for sh in wb for row in sh.values for v in row if v is not None)

    csv_data, warnings = export_faselab_coach_lab_csv(w, athlete_ids=['U17-01'])
    lines = csv_data.decode('utf-8').splitlines()
    assert lines[0] == 'player_name,date,left_hamstring_n,right_hamstring_n,asymmetry_pct,cmj_cm'
    assert lines[1].startswith('U17-01,2026-09-01,310,360,') and '=2+2' not in lines[1]
    assert lines[1].endswith(',37.5')
    assert not warnings


def test_squad_batch_zip_empty_or_unknown_raises():
    w = _academy_workspace()
    with pytest.raises(ValueError, match='squad'):
        build_squad_batch_zip(w, 'U-99')


def test_faselab_bridge_warnings_and_real_name_sanitization():
    w = _academy_workspace()
    w.confirmed.discard(('Countermovement Jump', 'cm'))
    w.confirmed.discard(('NordBord Hamstring Left', 'N'))
    csv_data, warnings = export_faselab_coach_lab_csv(w, use_real_names=True)
    lines = csv_data.decode('utf-8').splitlines()
    assert lines[0] == 'player_name,date,left_hamstring_n,right_hamstring_n,asymmetry_pct,cmj_cm'
    # Formula prefix must be neutralized when real names are exported to CSV
    assert lines[1].startswith("'=2+2,2026-09-01,310,360,")
    assert any('Countermovement Jump' in msg for msg in warnings)
    assert any('NordBord Hamstring Left' in msg for msg in warnings)
    assert all('NordBord Hamstring Right' not in msg for msg in warnings)
    assert 'PRIVATE_NOTE_NEVER_EXPORT' not in csv_data.decode('utf-8')


def test_faselab_bridge_keeps_row_dates_pure_and_exports_cmj_only_athletes():
    w = Workspace()
    w.athletes['A1'] = Athlete('A1', name='Alpha')
    w.athletes['A2'] = Athlete('A2', name='Beta')
    for k in (('Countermovement Jump', 'cm'), ('NordBord Hamstring Left', 'N'), ('NordBord Hamstring Right', 'N')):
        w.catalog[k] = replace(w.catalog[k], protocol='Standard')
        w.confirmed.add(k)
    w.add([
        Result(date(2026, 6, 1), 'A1', 'Countermovement Jump', 34.0, 'cm'),
        Result(date(2026, 9, 1), 'A1', 'NordBord Hamstring Left', 300.0, 'N'),
        Result(date(2026, 9, 1), 'A1', 'NordBord Hamstring Right', 300.0, 'N'),
        Result(date(2026, 8, 15), 'A2', 'Countermovement Jump', 40.25, 'cm'),
    ], preserve_confirmed=True)
    csv_data, warnings = export_faselab_coach_lab_csv(w)
    lines = csv_data.decode('utf-8').splitlines()
    assert lines == [
        'player_name,date,left_hamstring_n,right_hamstring_n,asymmetry_pct,cmj_cm',
        'A1,2026-09-01,300,300,0.00,',
        'A2,2026-08-15,,,,40.25',
    ]
    assert not warnings


def test_idp_pdf_blank_protocol_stays_unconfirmed_in_maturation_and_growth():
    w = _academy_workspace()
    # Keep Height in workspace.confirmed, but clear its protocol text to whitespace.
    w.catalog[('Height', 'cm')] = replace(w.catalog[('Height', 'cm')], protocol='   ')
    text = PdfReader(
        BytesIO(build_idp_pdf(w, 'U17-01', include_maturation=True, include_workload=True, as_of=date(2026, 9, 1)))
    ).pages[0].extract_text()
    assert 'KR 1994 · Unconfirmed' in text
    assert 'KR 1994 · Confirmed' not in text
    assert 'Rapid flag' not in text


def test_idp_pdf_squad_availability_includes_team_fallback_members():
    w = _academy_workspace()
    w.athletes['U17-02'] = Athlete('U17-02', sport='Football', team='U-17', position='CM')
    text = PdfReader(
        BytesIO(build_idp_pdf(w, 'U17-01', include_maturation=True, include_workload=True, as_of=date(2026, 9, 1)))
    ).pages[0].extract_text()
    assert 'Squad 2/2 avail.' in text
    assert 'Squad 1/1 avail.' not in text


def test_squad_summary_xlsx_gates_availability_on_include_workload():
    w = _academy_workspace()
    with_wl = build_squad_batch_zip(w, 'U-17', include_workload=True, as_of=date(2026, 9, 1))
    with ZipFile(BytesIO(with_wl)) as zf:
        headers_with = [cell.value for cell in load_workbook(BytesIO(zf.read('squad_summary.xlsx')))['Summary'][1]]
    assert 'Availability' in headers_with
    assert 'Availability Source' in headers_with
    assert 'EWMA ACWR' in headers_with

    without_wl = build_squad_batch_zip(w, 'U-17', include_workload=False, as_of=date(2026, 9, 1))
    with ZipFile(BytesIO(without_wl)) as zf:
        headers_without = [cell.value for cell in load_workbook(BytesIO(zf.read('squad_summary.xlsx')))['Summary'][1]]
    assert 'Availability' not in headers_without
    assert 'Availability Source' not in headers_without
    assert 'EWMA ACWR' not in headers_without
    assert '7d Load' not in headers_without


