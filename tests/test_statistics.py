from dataclasses import replace
from datetime import date
from math import sqrt

import pytest

from core.catalog import TestDefinition as Definition
from core.data import Result
from core.statistics import (absolute_change, cohen_dz, common_date_pairs, convert, describe, iqr_fences, latest_per_athlete,
                             longitudinal, pearson_r, percent_change, percentile, reliability, z_score)


def test_descriptive_omits_missing_and_handles_small_samples():
    stats = describe([1, 2, None, 3, float('nan'), float('inf')], ratio_scale=True)
    assert (stats.n, stats.mean, stats.median, stats.sd, stats.cv_pct, stats.minimum, stats.maximum) == (3, 2, 2, 1, 50, 1, 3)
    assert describe([1]).sd is None and describe([]).mean is None
    assert describe([-1, 0, 1], ratio_scale=True).cv_pct is None
    assert describe([0, 0], ratio_scale=True).cv_pct is None
    assert describe([1, 2, 3]).cv_pct is None


@pytest.mark.parametrize(('base', 'last', 'difference', 'percent'), [(4,3,-1,-25), (0,4,4,None), (-4,2,6,None), (4,-1,-5,None), (None,1,None,None)])
def test_changes(base, last, difference, percent):
    assert absolute_change(base, last) == difference
    assert percent_change(base, last) == percent


def test_z_and_tie_percentile():
    assert z_score(3, [1, 2, 3]) == 1
    assert z_score(3, [3, 3]) is None
    assert percentile(2, [1,2,2,4]) == 50
    assert percentile(23, [1,2,3]) == 100
    assert percentile(3, []) is None


def test_paired_effect_and_correlation():
    assert cohen_dz([1,2,None,4], [2,4,900,7]) == pytest.approx(2)
    assert cohen_dz([1,2], [2,3]) is None
    assert pearson_r([1,2,3,9], [3,2,1,None]) == pytest.approx(-1)
    assert pearson_r([1,2], [2,4]) is None
    assert pearson_r([1,1,1], [2,4,9]) is None
    with pytest.raises(ValueError, match='same length'):
        pearson_r([0], [1,2])


def test_reliability_requires_applicable_evidence():
    d = Definition('Sprint', 'Speed', 's', 'Time', 'Gates', 'lower', sem=.03, reliability_source='External cohort/test–retest')
    assert reliability(d, False) == (None, None)
    expected = 1.96 * sqrt(2) * .03
    assert reliability(d, True) == pytest.approx((.03, expected))
    for invalid in (replace(d, reliability_source=''), replace(d, sem=-1), replace(d, protocol='')):
        with pytest.raises(ValueError, match='SEM'):
            reliability(invalid, True)


def test_longitudinal_lower_is_better_and_scope():
    d = Definition('Sprint', 'Speed', 's', 'Time', 'Gates', 'lower')
    a = Result(date(2025,1,1), 'A', 'Sprint', 2, 's')
    b = replace(a, date=date(2025,1,3), value=1.8)
    assert longitudinal([a], d, True)['change'] is None
    summary = longitudinal([b, a], d, True, ratio_scale=True)
    assert summary['best'] == b and summary['change'] == pytest.approx(-.2)
    assert summary['percent'] == pytest.approx(-10) and 'Favorable' in summary['interpretation']
    assert longitudinal([a,b], d, False)['best'] is None
    with pytest.raises(ValueError, match='one athlete'):
        longitudinal([a, replace(b, athlete_id='B')], d, True)
    with pytest.raises(ValueError, match='one test'):
        latest_per_athlete([a, replace(b, unit='ms')])


def test_pair_alignment_iqr_and_unit_conversion():
    a = Result(date(2025,1,1), 'A', 'Sprint', 2, 's')
    b = replace(a, test='Jump', unit='cm', value=30)
    b2 = replace(b, date=date(2025,1,3))
    assert common_date_pairs([a, replace(a,date=date(2025,1,2))], [b2,b]) == [(a,b)]
    assert iqr_fences([1,2,3]) is None
    assert iqr_fences([1,2,3,4,100]) == (-1, 7)
    assert convert(250,'cm','m') == pytest.approx(2.5)
    with pytest.raises(ValueError, match='same supported'):
        convert(250,'cm','s')
