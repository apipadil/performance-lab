from datetime import date
import math

import pytest

from core.academy import (
    ACADEMY_METHODOLOGY,
    GrowthVelocityPoint,
    MaturationPoint,
    battery_completion_matrix,
    birth_quarter,
    chronological_age,
    growth_velocity_series,
    khamis_roche_pah,
    longitudinal_maturation_history,
    mirwald_maturity_offset,
    moore_maturity_offset,
    pathway_benchmarks,
    rae_distribution,
)
from core.catalog import Athlete, Squad, TestBattery as Battery, TestingWindow as Window
from core.data import Result


def test_academy_methodology_caveats_present():
    joined = ' '.join(ACADEMY_METHODOLOGY)
    assert 'SEE' in joined
    assert '0.54' in joined and '0.52' in joined
    assert '0.59' in joined and '0.57' in joined
    assert 'Khamis' in joined and '1995' in joined
    assert 'diagnostic' in joined.lower()
    assert 'predict injury' in joined.lower()
    assert '60 days' in joined


def test_chronological_age_and_birth_quarter():
    assert chronological_age(date(2012, 3, 10), date(2026, 3, 10)) == pytest.approx((date(2026, 3, 10) - date(2012, 3, 10)).days / 365.25)
    assert chronological_age(date(2026, 3, 10), date(2026, 3, 10)) == 0.0
    assert chronological_age(date(2026, 3, 11), date(2026, 3, 10)) is None

    assert birth_quarter(None) is None
    assert [birth_quarter(date(2012, m, 15)) for m in range(1, 13)] == [
        'Q1', 'Q1', 'Q1', 'Q2', 'Q2', 'Q2', 'Q3', 'Q3', 'Q3', 'Q4', 'Q4', 'Q4',
    ]


def test_moore_mirwald_and_khamis_roche_bounds_and_values():
    mo_boy = moore_maturity_offset(14.0, 165.0, 'M')
    assert mo_boy is not None
    assert mo_boy[0] == pytest.approx(-7.999994 + 0.0036124 * 14.0 * 165.0, abs=1e-4)
    assert mo_boy[1] == pytest.approx(14.0 - mo_boy[0], abs=1e-6)
    assert mo_boy[2] == pytest.approx(0.54)

    mo_girl = moore_maturity_offset(12.5, 155.0, 'Female')
    assert mo_girl is not None
    assert mo_girl[0] == pytest.approx(-7.709133 + 0.0042232 * 12.5 * 155.0, abs=1e-4)
    assert mo_girl[1] == pytest.approx(12.5 - mo_girl[0], abs=1e-6)
    assert mo_girl[2] == pytest.approx(0.52)

    assert moore_maturity_offset(14.0, 165.0, 'Boy') == mo_boy
    assert moore_maturity_offset(12.5, 155.0, 'F') == mo_girl
    assert moore_maturity_offset(12.5, 155.0, 'Girl') == mo_girl

    assert moore_maturity_offset(7.99, 130.0, 'M') is None
    assert moore_maturity_offset(18.01, 180.0, 'M') is None
    assert moore_maturity_offset(20.0, 180.0, 'M') is None
    assert moore_maturity_offset(14.0, 165.0, '') is None
    assert moore_maturity_offset(14.0, 165.0, 'Unknown') is None
    assert moore_maturity_offset(14.0, 0.0, 'M') is None
    assert moore_maturity_offset(14.0, -165.0, 'M') is None
    assert moore_maturity_offset(14.0, math.nan, 'M') is None
    assert moore_maturity_offset(14.0, math.inf, 'M') is None
    assert moore_maturity_offset(True, 165.0, 'M') is None  # type: ignore[arg-type]

    # Boundary ages 8.0 and 18.0 are inclusive
    assert moore_maturity_offset(8.0, 128.0, 'M') is not None
    assert moore_maturity_offset(18.0, 178.0, 'F') is not None

    mw = mirwald_maturity_offset(14.0, 165.0, 85.0, 54.0, 'M')
    assert mw is not None and -2.0 < mw[0] < 2.0
    assert mw[0] == pytest.approx(
        -9.236 + 0.0002708 * (80.0 * 85.0) - 0.001663 * (14.0 * 80.0)
        + 0.007216 * (14.0 * 85.0) + 0.02292 * (54.0 / 165.0 * 100.0),
        abs=1e-6,
    )
    assert mw[1] == pytest.approx(14.0 - mw[0], abs=1e-6)
    assert mw[2] == pytest.approx(0.59)

    mw_girl = mirwald_maturity_offset(12.0, 151.0, 79.0, 42.0, 'female')
    assert mw_girl is not None
    assert mw_girl[0] == pytest.approx(
        -9.376 + 0.0001882 * (72.0 * 79.0) + 0.0022 * (12.0 * 72.0)
        + 0.005841 * (12.0 * 79.0) - 0.002658 * (12.0 * 42.0)
        + 0.07693 * (42.0 / 151.0 * 100.0),
        abs=1e-6,
    )
    assert mw_girl[2] == pytest.approx(0.57)

    assert mirwald_maturity_offset(7.9, 130.0, 68.0, 28.0, 'M') is None
    assert mirwald_maturity_offset(18.1, 180.0, 92.0, 72.0, 'M') is None
    assert mirwald_maturity_offset(14.0, 165.0, 165.0, 54.0, 'M') is None
    assert mirwald_maturity_offset(14.0, 165.0, 170.0, 54.0, 'M') is None
    assert mirwald_maturity_offset(14.0, 165.0, 0.0, 54.0, 'M') is None
    assert mirwald_maturity_offset(14.0, 165.0, 85.0, 0.0, 'M') is None
    assert mirwald_maturity_offset(14.0, 165.0, 85.0, math.nan, 'M') is None
    assert mirwald_maturity_offset(14.0, 165.0, 85.0, 54.0, 'X') is None

    kr = khamis_roche_pah(14.0, 165.0, 54.0, 178.0, 165.0, 'M')
    assert kr is not None
    assert 85.0 <= kr[0] <= 98.0
    assert 170.0 <= kr[1] <= 190.0
    assert kr[2] in ('Pre-PHV (<85% PAH)', 'Circa-PHV (85–95% PAH)', 'Post-PHV (>95% PAH)')

    # Exact Khamis-Roche half-year formula check (boy age 14.0)
    h_in = 165.0 / 2.54
    w_lb = 54.0 * 2.20462262185
    mph_in = ((178.0 + 165.0) / 2.0) / 2.54
    expected_cm = (-6.4299 + 0.59151 * h_in - 0.009776 * w_lb + 0.58762 * mph_in) * 2.54
    assert kr[1] == pytest.approx(expected_cm, abs=1e-4)
    assert kr[0] == pytest.approx(100.0 * 165.0 / expected_cm, abs=1e-4)

    # Linear interpolation between 14.0 and 14.5 lies strictly between endpoint predictions
    kr_mid = khamis_roche_pah(14.25, 165.0, 54.0, 178.0, 165.0, 'M')
    kr_hi = khamis_roche_pah(14.5, 165.0, 54.0, 178.0, 165.0, 'M')
    assert kr_mid is not None and kr_hi is not None
    assert kr_mid[1] == pytest.approx(0.5 * (kr[1] + kr_hi[1]), abs=1e-4)

    # Boundary ages 4.0 and 17.5 valid; outside returns None
    kr_young = khamis_roche_pah(4.0, 100.5, 15.7, 178.0, 165.0, 'F')
    assert kr_young is not None and kr_young[2] == 'Pre-PHV (<85% PAH)'
    assert 155.0 <= kr_young[1] <= 175.0

    kr_old = khamis_roche_pah(17.5, 163.0, 55.6, 178.0, 165.0, 'F')
    assert kr_old is not None and kr_old[2] == 'Post-PHV (>95% PAH)'

    # Male 17.5 clamps predicted adult height to >= current height so %PAH never exceeds 100%
    kr_m175 = khamis_roche_pah(17.5, 176.0, 66.0, 176.0, 163.0, 'M')
    assert kr_m175 is not None and kr_m175[1] >= 176.0 and kr_m175[0] <= 100.0

    assert khamis_roche_pah(3.99, 100.0, 15.0, 178.0, 165.0, 'M') is None
    assert khamis_roche_pah(17.51, 178.0, 70.0, 178.0, 165.0, 'M') is None
    assert khamis_roche_pah(18.5, 178.0, 70.0, 178.0, 165.0, 'M') is None
    assert khamis_roche_pah(14.0, 165.0, 54.0, 0.0, 165.0, 'M') is None
    assert khamis_roche_pah(14.0, 165.0, 54.0, 178.0, math.inf, 'M') is None
    assert khamis_roche_pah(14.0, 165.0, 54.0, 178.0, 165.0, '') is None


def test_undated_static_stature_is_never_paired_with_today():
    a = Athlete('U15-1', dob=date(2012, 3, 10), sex='M', height_cm=165.0, body_mass_kg=54.0)
    assert longitudinal_maturation_history(a, [], set()) == []

    obs = [
        Result(date(2026, 3, 10), 'U15-1', 'Height', 162.0, 'cm'),
        Result(date(2026, 3, 10), 'U15-1', 'Body Mass', 51.0, 'kg'),
        Result(date(2026, 9, 10), 'U15-1', 'Height', 167.0, 'cm'),
        Result(date(2026, 9, 10), 'U15-1', 'Body Mass', 55.0, 'kg'),
    ]
    hist = longitudinal_maturation_history(a, obs, {('Height', 'cm')})
    assert len(hist) == 2
    assert isinstance(hist[0], MaturationPoint)
    assert hist[1].maturity_offset is not None and hist[0].maturity_offset is not None
    assert hist[1].maturity_offset > hist[0].maturity_offset
    assert hist[0].protocol_confirmed
    assert hist[0].bio_band.endswith('MO)')
    assert hist[0].pah_pct is None


def test_static_height_with_explicit_anthro_measured_date_fallback():
    a = Athlete(
        'U15-2',
        dob=date(2012, 3, 10),
        sex='M',
        height_cm=165.0,
        body_mass_kg=54.0,
        sitting_height_cm=85.0,
        anthro_measured_date=date(2026, 3, 10),
        father_height_cm=178.0,
        mother_height_cm=165.0,
    )
    hist = longitudinal_maturation_history(a, [], {('Height', 'cm'), ('Sitting Height', 'cm')})
    assert len(hist) == 1
    pt = hist[0]
    assert pt.obs_date == date(2026, 3, 10)
    assert 'Mirwald' in pt.method and 'Khamis-Roche' in pt.method
    assert pt.pah_pct is not None and pt.bio_band.endswith('PAH)')
    assert pt.see_years == pytest.approx(0.59)
    assert not pt.protocol_confirmed


def test_longitudinal_pairing_window_and_protocol_confirmation():
    a = Athlete(
        'U15-3',
        dob=date(2012, 3, 10),
        sex='M',
        father_height_cm=178.0,
        mother_height_cm=165.0,
    )
    obs = [
        # First height paired with mass (+10d) and sitting height (-14d) -> Mirwald + KR
        Result(date(2026, 3, 10), 'U15-3', 'Height', 162.0, 'cm'),
        Result(date(2026, 3, 20), 'U15-3', 'Body Mass', 51.0, 'kg'),
        Result(date(2026, 2, 24), 'U15-3', 'Sitting Height', 84.0, 'cm'),
        # Second height has mass & sitting height 15 days away (outside +/-14d) -> Moore only
        Result(date(2026, 9, 10), 'U15-3', 'Height', 167.0, 'cm'),
        Result(date(2026, 9, 25), 'U15-3', 'Body Mass', 55.0, 'kg'),
        Result(date(2026, 8, 26), 'U15-3', 'Sitting Height', 86.0, 'cm'),
        # Unrelated athlete ignored
        Result(date(2026, 3, 10), 'OTHER', 'Height', 170.0, 'cm'),
    ]
    # Only Height confirmed, NOT Sitting Height -> Mirwald point is unconfirmed; Moore point is confirmed
    hist = longitudinal_maturation_history(a, obs, {('Height', 'cm')})
    assert len(hist) == 2
    assert 'Mirwald' in hist[0].method and 'Khamis-Roche' in hist[0].method
    assert not hist[0].protocol_confirmed
    assert hist[0].pah_pct is not None and hist[0].bio_band.endswith('PAH)')
    assert hist[1].method == 'Moore 2015'
    assert hist[1].protocol_confirmed
    assert hist[1].pah_pct is None and hist[1].bio_band.endswith('MO)')


def test_mo_bio_band_classification():
    # Young boy (age 9.0, height 133) -> MO well below -1.0 -> Pre-PHV
    young = Athlete('U10', dob=date(2017, 1, 1), sex='M')
    # Mid boy (age 14.0, height 165) -> MO near +0.34 -> Circa-PHV
    mid = Athlete('U14', dob=date(2012, 1, 1), sex='M')
    # Older boy (age 16.5, height 178) -> MO well above +1.0 -> Post-PHV
    old = Athlete('U17', dob=date(2009, 7, 1), sex='M')
    ref = date(2026, 1, 1)
    assert longitudinal_maturation_history(young, [Result(ref, 'U10', 'Height', 133.0, 'cm')], set())[0].bio_band == 'Pre-PHV (< -1.0 yr MO)'
    assert longitudinal_maturation_history(mid, [Result(ref, 'U14', 'Height', 165.0, 'cm')], set())[0].bio_band == 'Circa-PHV (-1.0 to +1.0 yr MO)'
    assert longitudinal_maturation_history(old, [Result(ref, 'U17', 'Height', 178.0, 'cm')], set())[0].bio_band == 'Post-PHV (> +1.0 yr MO)'


def test_growth_velocity_min_interval_and_spurt_flag():
    short = [
        Result(date(2026, 9, 1), 'A1', 'Height', 160.0, 'cm'),
        Result(date(2026, 9, 25), 'A1', 'Height', 161.0, 'cm'),
    ]
    assert growth_velocity_series(short, confirmed=True) == []

    spurt = [
        Result(date(2026, 3, 1), 'A1', 'Height', 160.0, 'cm'),
        Result(date(2026, 3, 20), 'A1', 'Height', 160.5, 'cm'),  # skipped short interim
        Result(date(2026, 9, 1), 'A1', 'Height', 165.0, 'cm'),
    ]
    vel = growth_velocity_series(spurt, confirmed=True)
    assert len(vel) == 1
    assert isinstance(vel[0], GrowthVelocityPoint)
    assert vel[0].start_date == date(2026, 3, 1)
    assert vel[0].end_date == date(2026, 9, 1)
    assert vel[0].days == 184
    assert vel[0].delta_cm == pytest.approx(5.0)
    assert vel[0].cm_per_year > 9.0
    assert vel[0].rapid_growth_flag and vel[0].protocol_confirmed

    # Unconfirmed protocol suppresses rapid_growth_flag
    unconfirmed = growth_velocity_series(spurt, confirmed=False)
    assert len(unconfirmed) == 1 and not unconfirmed[0].protocol_confirmed and not unconfirmed[0].rapid_growth_flag

    # Mixing athletes raises ValueError
    with pytest.raises(ValueError):
        growth_velocity_series([
            Result(date(2026, 3, 1), 'A1', 'Height', 160.0, 'cm'),
            Result(date(2026, 9, 1), 'A2', 'Height', 165.0, 'cm'),
        ], confirmed=True)


def test_rae_battery_matrix_and_pathway_benchmarks():
    assert birth_quarter(date(2012, 2, 15)) == 'Q1' and birth_quarter(date(2012, 11, 1)) == 'Q4'
    squads = {
        'u17': Squad('u17', 'U-17', 'Academy', 'Football', 3),
        'u15': Squad('u15', 'U-15', 'Academy', 'Football', 2),
    }
    athletes = {
        'A1': Athlete('A1', name='Alex', team='U-15', squad_id='u15', dob=date(2012, 1, 10)),
        'A2': Athlete('A2', name='Ben', team='U-15', squad_id='u15', dob=date(2012, 10, 10)),
        'B1': Athlete('B1', name='Carl', team='U-17', squad_id='u17', dob=date(2010, 2, 10)),
        'B2': Athlete('B2', name='Dan', team='U-17', squad_id='u17', dob=date(2010, 4, 10)),
    }
    assert rae_distribution(athletes.values()) == {'Q1': 2, 'Q2': 1, 'Q3': 0, 'Q4': 1}
    assert rae_distribution([*athletes.values(), Athlete('X1')])['Unknown'] == 1

    obs = [
        Result(date(2026, 9, 10), 'A1', 'Countermovement Jump', 32.0, 'cm'),
        Result(date(2026, 9, 10), 'A1', '10 m Sprint', 1.95, 's'),
        Result(date(2026, 9, 10), 'A2', 'Countermovement Jump', 30.0, 'cm'),
        Result(date(2026, 10, 5), 'A2', '10 m Sprint', 1.90, 's'),  # outside window
        Result(date(2026, 9, 10), 'B1', 'Countermovement Jump', 39.0, 'cm'),
        Result(date(2026, 9, 10), 'B2', 'Countermovement Jump', 41.0, 'cm'),
    ]
    bat = Battery('b1', 'Academy Std', 'u15', 'Football', (('Countermovement Jump', 'cm'), ('10 m Sprint', 's')))
    win = Window('w1', 'Pre-Season', date(2026, 9, 1), date(2026, 9, 30))
    mat = battery_completion_matrix([athletes['A1'], athletes['A2']], obs, bat, win)
    assert mat['complete_athletes'] == 1
    assert mat['total_athletes'] == 2
    assert mat['overall_pct'] == pytest.approx(75.0)
    assert mat['required_tests'] == (('Countermovement Jump', 'cm'), ('10 m Sprint', 's'))

    # Empty battery never reports misleading 100% completion
    empty_mat = battery_completion_matrix([athletes['A1']], obs, Battery('b0', 'Empty', 'u15', 'Football', ()), win)
    assert empty_mat['overall_pct'] == 0.0 and empty_mat['complete_athletes'] == 0

    # Unconfirmed protocol never pools in pathway_benchmarks
    assert pathway_benchmarks(squads, athletes, obs, ('Countermovement Jump', 'cm'), set()) == []

    pw = pathway_benchmarks(squads, athletes, obs, ('Countermovement Jump', 'cm'), {('Countermovement Jump', 'cm')})
    assert [row['squad'] for row in pw] == ['U-15', 'U-17']
    assert pw[1]['median'] > pw[0]['median']
    assert pw[0]['next_squad'] == 'U-17'
    assert pw[0]['gap_to_next'] == pytest.approx(40.0 - 31.0)
    assert pw[1]['next_squad'] is None and pw[1]['gap_to_next'] is None

    # Lower-is-better directionCheck
    sprint_obs = [
        Result(date(2026, 9, 10), 'A1', '10 m Sprint', 1.95, 's'),
        Result(date(2026, 9, 10), 'A2', '10 m Sprint', 2.05, 's'),
        Result(date(2026, 9, 10), 'B1', '10 m Sprint', 1.75, 's'),
        Result(date(2026, 9, 10), 'B2', '10 m Sprint', 1.85, 's'),
    ]
    pw_sprint = pathway_benchmarks(squads, athletes, sprint_obs, ('10 m Sprint', 's'), {('10 m Sprint', 's')}, direction='lower')
    assert [row['squad'] for row in pw_sprint] == ['U-15', 'U-17']
    assert pw_sprint[0]['gap_to_next'] == pytest.approx(1.80 - 2.00)
    assert pw_sprint[0]['median_percentile_in_next'] == 0.0  # slower than all U-17

    with pytest.raises(ValueError):
        pathway_benchmarks(squads, athletes, obs, ('Countermovement Jump', 'cm'), {('Countermovement Jump', 'cm')}, direction='invalid')


def test_khamis_roche_only_point_and_velocity_param_guards():
    child = Athlete('U7', dob=date(2020, 1, 1), sex='F', father_height_cm=178.0, mother_height_cm=165.0)
    obs = [
        Result(date(2026, 1, 1), 'U7', 'Height', 114.4, 'cm'),
        Result(date(2026, 1, 1), 'U7', 'Body Mass', 20.1, 'kg'),
    ]
    hist = longitudinal_maturation_history(child, obs, {('Height', 'cm')})
    assert len(hist) == 1
    assert hist[0].method == 'Khamis-Roche 1994'
    assert hist[0].maturity_offset is None and hist[0].see_years is None
    assert hist[0].pah_pct is not None and hist[0].bio_band == 'Pre-PHV (<85% PAH)'
    assert not hist[0].protocol_confirmed
    assert 'Body Mass protocol unconfirmed.' in hist[0].notes

    with pytest.raises(ValueError):
        growth_velocity_series(obs, min_days=0)
    with pytest.raises(ValueError):
        growth_velocity_series(obs, spurt_threshold=-1.0)


def test_body_mass_protocol_confirmation_and_nonfinite_battery_values():
    # Moore-only remains confirmed without Body Mass confirmed
    moore_athlete = Athlete('M1', dob=date(2012, 3, 10), sex='M')
    moore_obs = [
        Result(date(2026, 3, 10), 'M1', 'Height', 165.0, 'cm'),
        Result(date(2026, 3, 10), 'M1', 'Body Mass', 54.0, 'kg'),
    ]
    moore_pt = longitudinal_maturation_history(moore_athlete, moore_obs, {('Height', 'cm')})[0]
    assert moore_pt.method == 'Moore 2015'
    assert moore_pt.protocol_confirmed

    # Mirwald requires Height, Sitting Height, and Body Mass confirmed
    mirwald_athlete = Athlete('MW1', dob=date(2012, 3, 10), sex='M')
    mirwald_obs = [
        Result(date(2026, 3, 10), 'MW1', 'Height', 165.0, 'cm'),
        Result(date(2026, 3, 10), 'MW1', 'Sitting Height', 85.0, 'cm'),
        Result(date(2026, 3, 10), 'MW1', 'Body Mass', 54.0, 'kg'),
    ]
    mw_no_mass = longitudinal_maturation_history(mirwald_athlete, mirwald_obs, {('Height', 'cm'), ('Sitting Height', 'cm')})[0]
    assert mw_no_mass.method == 'Mirwald 2002'
    assert not mw_no_mass.protocol_confirmed
    assert 'Body Mass protocol unconfirmed.' in mw_no_mass.notes
    mw_all = longitudinal_maturation_history(
        mirwald_athlete, mirwald_obs, {('Height', 'cm'), ('Sitting Height', 'cm'), ('Body Mass', 'kg')}
    )[0]
    assert mw_all.protocol_confirmed

    # Moore + Khamis-Roche requires Height and Body Mass confirmed
    kr_athlete = Athlete('KR1', dob=date(2012, 3, 10), sex='M', father_height_cm=178.0, mother_height_cm=165.0)
    kr_obs = [
        Result(date(2026, 3, 10), 'KR1', 'Height', 165.0, 'cm'),
        Result(date(2026, 3, 10), 'KR1', 'Body Mass', 54.0, 'kg'),
    ]
    kr_no_mass = longitudinal_maturation_history(kr_athlete, kr_obs, {('Height', 'cm')})[0]
    assert kr_no_mass.method == 'Moore 2015 + Khamis-Roche 1994'
    assert not kr_no_mass.protocol_confirmed
    assert 'Body Mass protocol unconfirmed.' in kr_no_mass.notes
    kr_all = longitudinal_maturation_history(kr_athlete, kr_obs, {('Height', 'cm'), ('Body Mass', 'kg')})[0]
    assert kr_all.protocol_confirmed

    # battery_completion_matrix excludes non-finite values
    bat = Battery('b1', 'Academy Std', 'u15', 'Football', (('Countermovement Jump', 'cm'), ('10 m Sprint', 's')))
    win = Window('w1', 'Pre-Season', date(2026, 9, 1), date(2026, 9, 30))
    bat_obs = [
        Result(date(2026, 9, 10), 'M1', 'Countermovement Jump', 32.0, 'cm'),
        Result(date(2026, 9, 20), 'M1', 'Countermovement Jump', math.nan, 'cm'),  # ignored; keeps 32.0
        Result(date(2026, 9, 10), 'M1', '10 m Sprint', math.inf, 's'),  # excluded
        Result(date(2026, 9, 12), 'M1', '10 m Sprint', -math.inf, 's'),  # excluded
    ]
    mat = battery_completion_matrix([moore_athlete], bat_obs, bat, win)
    assert mat['complete_athletes'] == 0
    assert mat['overall_pct'] == pytest.approx(50.0)
    row = mat['rows'][0]
    assert row['values'][('Countermovement Jump', 'cm')] == pytest.approx(32.0)
    assert row['dates'][('Countermovement Jump', 'cm')] == date(2026, 9, 10)
    assert row['values'][('10 m Sprint', 's')] is None
    assert row['dates'][('10 m Sprint', 's')] is None
