from datetime import date, timedelta
import pytest

from core.catalog import BilateralPair, LoadThresholds
from core.data import AvailabilityEntry, InjuryEpisode, LoadEntry, Result, WellnessEntry
from core.workload import (
    WORKLOAD_METHODOLOGY,
    bilateral_asymmetry_series,
    compute_wellness_zscores,
    compute_workload_series,
    injury_summary,
    resolve_daily_availability,
    squad_availability_summary,
)


def test_gapless_ewma_acwr_uncoupled_and_rehab_decay():
    start = date(2026, 8, 1)
    entries = [LoadEntry(start + timedelta(days=i), 'A1', 'Training', 'Main', 60.0, 6.6667, 400.0) for i in range(28)]
    steady = compute_workload_series(entries, 'A1', as_of=start + timedelta(days=27))
    assert steady.latest is not None and not steady.latest.warm_up
    assert steady.latest.ewma_acwr == pytest.approx(1.0, abs=1e-4)
    assert steady.latest.uncoupled_acwr == pytest.approx(1.0, abs=1e-4)
    assert steady.latest.monotony is None and steady.latest.strain is None
    assert steady.series[26].warm_up is True
    assert steady.series[26].uncoupled_acwr is None

    rehab = compute_workload_series(entries, 'A1', as_of=start + timedelta(days=41), open_injury_active=True)
    assert len(rehab.series) == 42
    assert rehab.latest.ewma_chronic < 400.0 and rehab.latest.ewma_acwr < 0.5
    assert not rehab.inactive_over_42d

    spike_entries = entries + [LoadEntry(start + timedelta(days=28), 'A1', 'Match', 'Main', 90.0, 9.0, 1200.0)]
    spike = compute_workload_series(spike_entries, 'A1', as_of=start + timedelta(days=28))
    assert spike.latest.ewma_acwr > 1.30 and any('Elevated' in f or 'Spike' in f for f in spike.latest.flags)
    assert any('Rapid Weekly Ramp' in f for f in spike.latest.flags)

    high_spike_entries = entries + [LoadEntry(start + timedelta(days=28), 'A1', 'Match', 'Main', 120.0, 10.0, 1800.0)]
    high_spike = compute_workload_series(high_spike_entries, 'A1', as_of=start + timedelta(days=28))
    assert high_spike.latest.ewma_acwr > 1.50
    assert any('High Acute Spike' in f for f in high_spike.latest.flags)


def test_gps_only_session_missing_srpe_not_coerced_to_zero():
    d0 = date(2026, 9, 1)
    entries = [
        LoadEntry(d0, 'A1', 'Training', 'Main', 60.0, 6.0, 360.0),
        LoadEntry(d0 + timedelta(days=1), 'A1', 'Training', 'GPS', total_distance_m=6200.0),
    ]
    res = compute_workload_series(entries, 'A1', metric='srpe_au', as_of=d0 + timedelta(days=1))
    assert res.missing_metric_days == 1
    assert res.latest.missing_metric is True
    assert res.latest.daily_load is None
    assert res.latest.sessions_count == 1
    assert res.latest.ewma_acute == pytest.approx(360.0)
    assert res.latest.ewma_chronic == pytest.approx(360.0)
    assert res.latest.monotony is None


def test_missing_metric_excluded_from_uncoupled_and_monotony_and_first_day():
    start = date(2026, 8, 1)
    entries = [LoadEntry(start, 'A1', 'Training', 'GPS', total_distance_m=5000.0)]
    for i in range(1, 29):
        if i == 25:
            entries.append(LoadEntry(start + timedelta(days=i), 'A1', 'Training', 'GPS', total_distance_m=5500.0))
        else:
            entries.append(LoadEntry(start + timedelta(days=i), 'A1', 'Training', 'Main', 60.0, 6.0, 400.0))

    res = compute_workload_series(entries, 'A1', metric='srpe_au', as_of=start + timedelta(days=28))
    assert res.missing_metric_days == 2
    assert res.series[0].ewma_acute is None and res.series[0].ewma_chronic is None
    assert res.series[1].ewma_acute == pytest.approx(400.0)
    # Day 28 has only 6 valid days in [t-6..t] because day 25 was missing_metric
    assert res.latest.monotony is None and res.latest.strain is None
    # Week-over-week comparison requires complete 7-day windows to prevent missing-data ramp artifacts
    assert res.latest.wow_delta_au is None and res.latest.wow_delta_pct is None
    # Uncoupled ACWR excludes missing days rather than coercing to zero
    assert res.latest.uncoupled_acwr == pytest.approx(1.0, abs=1e-4)
    assert res.latest.ewma_acwr == pytest.approx(1.0, abs=1e-4)

    # When day 25 falls into the prior week [t-13..t-7], do not fire a false Rapid Weekly Ramp
    extended = entries + [LoadEntry(start + timedelta(days=i), 'A1', 'Training', 'Main', 60.0, 6.0, 400.0) for i in range(29, 33)]
    later = compute_workload_series(extended, 'A1', metric='srpe_au', as_of=start + timedelta(days=32))
    assert later.latest.wow_delta_pct is None
    assert not any('Rapid Weekly Ramp' in f for f in later.latest.flags)


def test_multiple_sessions_same_day_sum_cleanly():
    d0 = date(2026, 9, 1)
    entries = [
        LoadEntry(d0, 'A1', 'Training', 'AM', 60.0, 5.0, 300.0, total_distance_m=4500.0),
        LoadEntry(d0, 'A1', 'Gym/S&C', 'PM', 45.0, 6.0, 270.0),
    ]
    srpe = compute_workload_series(entries, 'A1', metric='srpe_au', as_of=d0)
    assert srpe.latest.sessions_count == 2
    assert srpe.latest.daily_load == pytest.approx(570.0)
    dist = compute_workload_series(entries, 'A1', metric='total_distance_m', as_of=d0)
    assert dist.latest.daily_load == pytest.approx(4500.0)
    assert dist.missing_metric_days == 0


def test_inactive_over_42d_flag():
    d0 = date(2026, 7, 1)
    entries = [LoadEntry(d0, 'A1', 'Training', 'Main', 60.0, 6.0, 360.0)]
    at_42 = compute_workload_series(entries, 'A1', as_of=d0 + timedelta(days=42), open_injury_active=False)
    assert len(at_42.series) == 43
    assert at_42.inactive_over_42d is False

    at_43 = compute_workload_series(entries, 'A1', as_of=d0 + timedelta(days=43), open_injury_active=False)
    assert len(at_43.series) == 44
    assert at_43.inactive_over_42d is True

    rehab_43 = compute_workload_series(entries, 'A1', as_of=d0 + timedelta(days=43), open_injury_active=True)
    assert rehab_43.inactive_over_42d is False


def test_variable_7d_load_monotony_and_strain_flag():
    start = date(2026, 9, 1)
    # 6 days at 400 and 1 day at 450 -> mean=407.14, sample sd=18.90 -> monotony ~21.54 > 2.0
    loads = [400.0, 400.0, 400.0, 400.0, 400.0, 400.0, 450.0]
    entries = [LoadEntry(start + timedelta(days=i), 'A1', 'Training', 'Main', 60.0, 6.5, val) for i, val in enumerate(loads)]
    res = compute_workload_series(entries, 'A1', as_of=start + timedelta(days=6), thresholds=LoadThresholds())
    assert res.latest.monotony is not None and res.latest.monotony > 2.0
    assert res.latest.strain == pytest.approx(sum(loads) * res.latest.monotony)
    assert 'High Monotony (> 2.0)' in res.latest.flags

    # Rest week -> zero variance -> None/None
    rest_res = compute_workload_series([LoadEntry(start, 'A1', 'Training', 'Main', 60.0, 5.0, 300.0)], 'A1', as_of=start + timedelta(days=7))
    assert rest_res.latest.monotony is None and rest_res.latest.strain is None


def test_as_of_defaults_to_latest_across_entries_and_excludes_future():
    start = date(2026, 9, 1)
    entries = [
        LoadEntry(start, 'A1', 'Training', 'Main', 60.0, 6.0, 360.0),
        LoadEntry(start + timedelta(days=5), 'A2', 'Training', 'Main', 60.0, 6.0, 360.0),
    ]
    a1_default = compute_workload_series(entries, 'A1')
    assert a1_default.as_of == start + timedelta(days=5)
    assert len(a1_default.series) == 6
    assert a1_default.latest.daily_load == 0.0

    a1_cutoff = compute_workload_series(entries, 'A1', as_of=start + timedelta(days=2))
    assert len(a1_cutoff.series) == 3

    empty = compute_workload_series(entries, 'MISSING', as_of=start + timedelta(days=2))
    assert empty.series == () and empty.latest is None and empty.missing_metric_days == 0 and not empty.inactive_over_42d

    with pytest.raises(ValueError):
        compute_workload_series(entries, 'A1', metric='invalid_metric')


def test_under_loaded_flag_on_rehab_decay():
    start = date(2026, 8, 1)
    entries = [LoadEntry(start + timedelta(days=i), 'A1', 'Training', 'Main', 60.0, 6.0, 360.0) for i in range(28)]
    res = compute_workload_series(entries, 'A1', as_of=start + timedelta(days=34), open_injury_active=True)
    assert res.latest.ewma_acwr < 0.80
    assert any('Under-Loaded' in f for f in res.latest.flags)


def test_wellness_intraindividual_zscore_excludes_current_day():
    start = date(2026, 9, 1)
    entries = []
    for i in range(10):
        sq = 4.0 if i % 2 == 0 else 5.0
        entries.append(WellnessEntry(start + timedelta(days=i), 'A1', sq, 4.0, 4.0, 4.0, 4.0))
    entries.append(WellnessEntry(start + timedelta(days=10), 'A1', 1.0, 4.0, 4.0, 4.0, 4.0))
    pts = [p for p in compute_wellness_zscores(entries, 'A1') if p.obs_date == start + timedelta(days=10) and p.subscale == 'sleep_quality']
    assert len(pts) == 1 and pts[0].prior_n == 10 and pts[0].z_score < -1.5 and pts[0].drop_flag


def test_wellness_zscore_insufficient_prior_zero_sd_and_window_boundary():
    start = date(2026, 9, 1)
    # 6 prior days -> insufficient; constant fatigue -> zero SD
    entries = [WellnessEntry(start + timedelta(days=i), 'A1', 4.0 if i % 2 == 0 else 5.0, 4.0, 3.0, 3.0, 4.0) for i in range(8)]
    all_pts = compute_wellness_zscores(entries, 'A1')
    day6_sq = [p for p in all_pts if p.obs_date == start + timedelta(days=6) and p.subscale == 'sleep_quality'][0]
    assert day6_sq.prior_n == 6 and day6_sq.z_score is None and not day6_sq.drop_flag
    day7_fat = [p for p in all_pts if p.obs_date == start + timedelta(days=7) and p.subscale == 'fatigue'][0]
    assert day7_fat.prior_n == 7 and day7_fat.prior_sd == 0.0 and day7_fat.z_score is None and not day7_fat.drop_flag

    # Verify exact 28-day window boundary: t-29 excluded, t-28 included
    target = start + timedelta(days=30)
    boundary_entries = [
        WellnessEntry(target - timedelta(days=29), 'A1', 1.0),
        *[WellnessEntry(target - timedelta(days=d), 'A1', 4.0 if d % 2 == 0 else 5.0) for d in range(1, 29)],
        WellnessEntry(target, 'A1', 3.0),
    ]
    target_pt = [p for p in compute_wellness_zscores(boundary_entries, 'A1') if p.obs_date == target][0]
    assert target_pt.prior_n == 28


def test_exception_based_availability_and_episode_derivation():
    roster = ['A1', 'A2', 'A3', 'A4']
    episodes = [InjuryEpisode('E1', 'A2', date(2026, 9, 1), date(2026, 9, 10), date(2026, 9, 18), 'Hamstring', 'Right', 'Non-Contact', 'Match')]
    avail = [AvailabilityEntry(date(2026, 9, 5), 'A3', 'Modified', 'Load manage')]
    s1 = squad_availability_summary(roster, date(2026, 9, 5), avail, episodes)
    assert s1['available'] == 2 and s1['assumed_available'] == 2 and s1['unavailable_injury'] == 1 and s1['modified'] == 1
    assert s1['availability_pct'] == pytest.approx(50.0)
    r2 = {x.athlete_id: x for x in resolve_daily_availability(roster, date(2026, 9, 12), [], episodes)}
    assert r2['A2'].status == 'Modified' and r2['A2'].source == 'derived_episode'
    r3 = {x.athlete_id: x for x in resolve_daily_availability(roster, date(2026, 9, 18), [], episodes)}
    assert r3['A2'].status == 'Available' and r3['A2'].source == 'assumed'
    inj = injury_summary(episodes, as_of=date(2026, 9, 20))
    assert inj['closed_count'] == 1 and inj['total_days_lost'] == 17


def test_explicit_availability_overrides_episode_without_mutation():
    ep = InjuryEpisode('E1', 'A2', date(2026, 9, 1), date(2026, 9, 10), date(2026, 9, 18), 'Hamstring', 'Right', 'Non-Contact', 'Match', notes='Private note')
    episodes = [ep]
    avail = [AvailabilityEntry(date(2026, 9, 5), 'A2', 'Available', 'Manual override')]
    resolved = {x.athlete_id: x for x in resolve_daily_availability(['A2'], date(2026, 9, 5), avail, episodes)}
    assert resolved['A2'].status == 'Available' and resolved['A2'].source == 'explicit'
    # Episode remains unmodified and still derives Unavailable - Injury on another date
    next_day = {x.athlete_id: x for x in resolve_daily_availability(['A2'], date(2026, 9, 6), avail, episodes)}
    assert next_day['A2'].status == 'Unavailable - Injury' and next_day['A2'].source == 'derived_episode'
    summary = squad_availability_summary(['A2'], date(2026, 9, 5), avail, episodes)
    assert summary['explicit_available'] == 1 and summary['assumed_available'] == 0 and summary['availability_pct'] == pytest.approx(100.0)


def test_episode_derivation_without_rtt_and_overlapping_priority():
    episodes = [
        InjuryEpisode('E_OPEN', 'A1', date(2026, 9, 1), None, None, 'Knee', 'Left', 'Contact', 'Match', notes='MRI pending'),
        InjuryEpisode('E_NO_RTT', 'A2', date(2026, 9, 1), None, date(2026, 9, 8), 'Calf', 'Right', 'Overuse', 'Training'),
        InjuryEpisode('E_MOD', 'A3', date(2026, 8, 20), date(2026, 9, 1), None, 'Ankle/Foot', 'Left', 'Non-Contact', 'Training'),
        InjuryEpisode('E_UNAV', 'A3', date(2026, 9, 3), None, None, 'Hamstring', 'Right', 'Non-Contact', 'Match'),
    ]
    r = {x.athlete_id: x for x in resolve_daily_availability(['A1', 'A2', 'A3'], date(2026, 9, 5), [], episodes)}
    assert r['A1'].status == 'Unavailable - Injury' and r['A1'].source == 'derived_episode'
    assert r['A2'].status == 'Unavailable - Injury' and r['A2'].source == 'derived_episode'
    assert r['A3'].status == 'Unavailable - Injury' and r['A3'].source == 'derived_episode'

    r_after = {x.athlete_id: x for x in resolve_daily_availability(['A2'], date(2026, 9, 8), [], episodes)}
    assert r_after['A2'].status == 'Available' and r_after['A2'].source == 'assumed'

    inj = injury_summary(episodes, as_of=date(2026, 9, 10))
    assert inj['total'] == 4 and inj['open_count'] == 3 and inj['closed_count'] == 1
    assert inj['by_region']['Hamstring'] == 1 and inj['by_mechanism']['Non-Contact'] == 2
    assert all('notes' not in row for row in inj['rows'])

    # Future episode after as_of is excluded
    inj_early = injury_summary(episodes, as_of=date(2026, 8, 25))
    assert inj_early['total'] == 1 and inj_early['open_count'] == 1


def test_longitudinal_bilateral_asymmetry_flags():
    pair = BilateralPair('nb', 'NordBord', 'NordBord Hamstring Left', 'NordBord Hamstring Right', 'N', 15.0)
    rows = [
        Result(date(2026, 9, 1), 'A1', 'NordBord Hamstring Left', 300.0, 'N'),
        Result(date(2026, 9, 1), 'A1', 'NordBord Hamstring Right', 375.0, 'N'),
    ]
    pts = bilateral_asymmetry_series(rows, pair, left_confirmed=True, right_confirmed=True)
    assert len(pts) == 1 and pts[0].asymmetry_pct == pytest.approx(20.0) and pts[0].review_flag and pts[0].protocol_confirmed
    assert pts[0].lsi_pct == pytest.approx(80.0) and pts[0].signed_pct == pytest.approx(20.0) and pts[0].dominant == 'Right'


def test_bilateral_asymmetry_unconfirmed_and_non_positive_skipped():
    pair = BilateralPair('nb', 'NordBord', 'NordBord Hamstring Left', 'NordBord Hamstring Right', 'N', 15.0)
    rows = [
        Result(date(2026, 9, 1), 'A1', 'NordBord Hamstring Left', 0.0, 'N'),
        Result(date(2026, 9, 1), 'A1', 'NordBord Hamstring Right', 300.0, 'N'),
        Result(date(2026, 9, 8), 'A1', 'NordBord Hamstring Left', 340.0, 'N'),
        Result(date(2026, 9, 8), 'A1', 'NordBord Hamstring Right', 400.0, 'N'),
        Result(date(2026, 9, 15), 'A1', 'NordBord Hamstring Left', 350.0, 'N'),  # unpaired
    ]
    pts = bilateral_asymmetry_series(rows, pair, left_confirmed=True, right_confirmed=False)
    assert len(pts) == 1
    assert pts[0].obs_date == date(2026, 9, 8)
    assert pts[0].asymmetry_pct == pytest.approx(15.0)
    assert pts[0].review_flag is True
    assert pts[0].protocol_confirmed is False


def test_workload_methodology_contains_non_predictive_caveats():
    text = ' '.join(WORKLOAD_METHODOLOGY).lower()
    assert 'does not predict' in text or 'not predict' in text
    assert 'medical diagnosis' in text or 'non-diagnostic' in text or 'diagnosis' in text
    assert 'williams' in text and 'lolli' in text and 'monotony' in text
