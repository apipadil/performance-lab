"""Automated tests for upgraded sport-science statistics, calculators, and workspace JSON snapshots."""
from dataclasses import replace
from datetime import date
from math import sqrt
import json

import pytest
from streamlit.testing.v1 import AppTest

from core.catalog import Athlete, Preferences, TestDefinition as Definition
from core.data import Result, Workspace, workspace_from_json, workspace_to_json
from core.statistics import (
    cohen_dz,
    convert,
    eccentric_utilization_ratio,
    estimate_1rm,
    ewma,
    hedges_gz,
    limb_symmetry_index,
    longitudinal,
    modified_z_score,
    signal_to_noise,
    smallest_worthwhile_change,
    spearman_rho,
    test_retest_reliability as retest_reliability,
    trend_slope,
)


def test_hedges_gz_and_spearman_rho():
    pre = [10.0, 12.0, 14.0, 16.0]
    post = [11.5, 13.0, 16.0, 18.5]
    dz = cohen_dz(pre, post)
    gz = hedges_gz(pre, post)
    assert dz is not None and gz is not None
    expected_j = 1.0 - 3.0 / (4 * (4 - 1) - 1)
    assert gz == pytest.approx(dz * expected_j)
    assert abs(gz) < abs(dz)
    assert hedges_gz([1.0, 2.0], [2.0, 4.0]) is None

    # Monotone nonlinear relation -> Spearman rho = 1.0
    assert spearman_rho([1, 2, 3, 4, 5], [1, 4, 9, 16, 25]) == pytest.approx(1.0)
    # Ties handled cleanly
    assert spearman_rho([1, 2, 2, 4], [10, 20, 20, 40]) == pytest.approx(1.0)
    assert spearman_rho([1, 2], [2, 4]) is None


def test_swc_signal_to_noise_and_modified_z():
    values = [30.0, 32.0, 35.0, 38.0, 40.0]
    swc = smallest_worthwhile_change(values)
    assert swc is not None and swc > 0
    ratio, rating = signal_to_noise(swc, swc * 0.5)
    assert ratio == pytest.approx(2.0) and rating.startswith('Good')
    ratio_eq, rating_eq = signal_to_noise(1.0, 1.0)
    assert ratio_eq == pytest.approx(1.0) and rating_eq.startswith('OK')
    ratio_low, rating_low = signal_to_noise(0.5, 1.0)
    assert ratio_low == pytest.approx(0.5) and rating_low.startswith('Marginal')
    assert signal_to_noise(None, 1.0) == (None, 'Unavailable')

    mz = modified_z_score(100.0, [10.0, 11.0, 12.0, 13.0, 14.0])
    assert mz is not None and mz > 3.5
    assert modified_z_score(5.0, [5.0, 5.0, 5.0, 5.0]) is None


def test_empirical_test_retest_reliability():
    t1 = [32.0, 35.0, 38.0, 41.0, 44.0]
    t2 = [32.4, 34.7, 38.3, 41.2, 43.9]
    est = retest_reliability(t1, t2)
    assert est is not None
    assert est.n == 5
    assert est.te > 0
    assert est.mdc95 == pytest.approx(1.96 * sqrt(2.0) * est.te)
    assert est.te_pct is not None and 0 < est.te_pct < 2.0
    assert est.icc_3_1 is not None and est.icc_3_1 > 0.99
    assert retest_reliability([1.0, 2.0], [1.1, 2.1]) is None


def test_trend_slope_ewma_and_calculators():
    defn = Definition('Countermovement Jump', 'Power', 'cm', 'Jump', 'Mat v1', 'higher')
    rows = [
        Result(date(2026, 1, 1), 'A1', 'Countermovement Jump', 35.0, 'cm'),
        Result(date(2026, 1, 8), 'A1', 'Countermovement Jump', 36.0, 'cm'),
        Result(date(2026, 1, 15), 'A1', 'Countermovement Jump', 37.0, 'cm'),
    ]
    fit = trend_slope(rows)
    assert fit is not None
    assert fit.slope_per_week == pytest.approx(1.0)
    assert fit.r_squared == pytest.approx(1.0)
    summary = longitudinal(rows, defn, confirmed=True)
    assert summary['trend'].slope_per_week == pytest.approx(1.0)

    smooth = ewma([10.0, 20.0, 30.0], span=3)
    assert smooth == pytest.approx([10.0, 15.0, 22.5])

    assert eccentric_utilization_ratio(38.0, 34.0) == pytest.approx(38.0 / 34.0)
    lsi = limb_symmetry_index(270.0, 300.0)
    assert lsi['lsi_pct'] == pytest.approx(90.0)
    assert lsi['asymmetry_pct'] == pytest.approx(10.0)
    assert lsi['dominant'] == 'Right'

    est = estimate_1rm(100.0, 5)
    assert est['epley'] == pytest.approx(100.0 * (1 + 5 / 30))
    assert est['brzycki'] == pytest.approx(100.0 * 36 / 32)
    assert estimate_1rm(100.0, 15)['brzycki'] is None

    # Expanded units
    assert convert(36.0, 'km/h', 'm/s') == pytest.approx(10.0)
    assert convert(100.0, 'kg', 'lb') == pytest.approx(220.462262, rel=1e-4)
    assert convert(10.0, 'yd', 'm') == pytest.approx(9.144)
    assert convert(1.0, 'hp', 'W') == pytest.approx(745.69987158)


def test_workspace_json_snapshot_roundtrip_and_validation():
    w = Workspace(demo=False)
    w.preferences = Preferences(brand='Bandung Sports Lab', default_unit='cm', sports=('Rowing',), teams=('Jabar',), minimum_cohort=4, decimals=2)
    custom = Definition('CMJ Dual Plate', 'Power', 'cm', 'Dual force plate CMJ', 'Hawkin v2, hands on hips',
                            'higher', review_min=10.0, review_max=90.0, sem=0.6, reliability_source='Internal 2026 n=24')
    w.save_definition(custom)
    w.athletes['ATH-09'] = Athlete('ATH-09', name='Raka', sport='Rowing', team='Jabar', position='Stroke',
                                   dob=date(2002, 5, 14), sex='M', height_cm=182.0, body_mass_kg=76.5, notes='Note')
    w.add([
        Result(date(2026, 3, 1), 'ATH-09', 'CMJ Dual Plate', 41.2, 'cm'),
        Result(date(2026, 3, 15), 'ATH-09', 'CMJ Dual Plate', 43.0, 'cm'),
    ])
    w.confirmed.add(custom.key)

    raw = workspace_to_json(w)
    restored = workspace_from_json(raw)
    assert not restored.demo
    assert restored.preferences == w.preferences
    assert restored.athletes['ATH-09'] == w.athletes['ATH-09']
    assert restored.rows == w.rows
    assert custom.key in restored.confirmed

    # Corrupt version rejected
    bad = json.loads(raw)
    bad['schema_version'] = 99
    with pytest.raises(ValueError, match='schema version'):
        workspace_from_json(json.dumps(bad).encode('utf-8'))

    # Malformed JSON rejected
    with pytest.raises(ValueError, match='UTF-8 JSON'):
        workspace_from_json(b'{not json')


def test_settings_calculators_and_paired_view_ui():
    script = '''
from dataclasses import replace
from datetime import date
from core.catalog import Athlete
from core.data import Result, Workspace, select
from ui.admin import settings
from ui.analytics import analytics

w = Workspace(demo=False)
key = ('Countermovement Jump', 'cm')
w.save_definition(replace(w.catalog[key], protocol='Force plate v1', sem=0.5, reliability_source='Lab study'))
for i in range(4):
    aid = f'A-{i}'
    w.athletes[aid] = Athlete(aid, sport='Basketball', team='Elite')
    w.add([
        Result(date(2026, 1, 1), aid, 'Countermovement Jump', 34.0 + i, 'cm'),
        Result(date(2026, 1, 15), aid, 'Countermovement Jump', 35.5 + i * 1.1, 'cm'),
    ])
w.confirmed.add(key)
rows = select(w.rows.values())
settings(w)
analytics(w, rows)
'''
    at = AppTest.from_string(script, default_timeout=12).run()
    assert not at.exception
    next(r for r in at.radio if r.label == 'Settings section').set_value('Sport science calculators').run()
    assert not at.exception
    assert any(m.label == 'EUR (CMJ / SJ)' for m in at.metric)
    next(r for r in at.radio if r.label == 'Analysis view').set_value('Pre/post').run()
    assert not at.exception
    assert any(m.label == 'Hedges’ gz' for m in at.metric)
    assert any(m.label == 'Empirical TE' for m in at.metric)
