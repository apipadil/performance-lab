"""Descriptive training load, wellness, availability, injury, and bilateral asymmetry calculations."""
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite
from statistics import mean

from core.catalog import BilateralPair, LoadThresholds
from core.data import AvailabilityEntry, InjuryEpisode, LoadEntry, Result, WellnessEntry
from core.statistics import describe, finite, limb_symmetry_index

_LAMBDA_ACUTE = 2.0 / (7.0 + 1.0)
_LAMBDA_CHRONIC = 2.0 / (28.0 + 1.0)
_INACTIVE_DAYS_THRESHOLD = 42

WORKLOAD_METRICS = (
    'srpe_au',
    'total_distance_m',
    'hsr_distance_m',
    'sprint_distance_m',
    'accelerations',
    'decelerations',
    'duration_min',
)
WELLNESS_SUBSCALES = ('sleep_quality', 'fatigue', 'soreness', 'stress', 'mood')

WORKLOAD_METHODOLOGY = (
    'Daily load sums all sessions per athlete across a gapless calendar from the first logged session through as_of. '
    'Calendar dates with zero sessions are rest days (0.0). Dates where sessions exist but the selected metric is '
    'missing (e.g., GPS-only without sRPE) are NOT coerced to zero; they increment missing_metric_days, carry prior '
    'EWMA forward without rest decay, and are excluded from rolling window calculations.',
    'Coupled EWMA ACWR (Williams et al., 2017) uses λ_a = 2/(7+1) = 0.25 and λ_c = 2/(28+1) ≈ 0.06897, initialized at '
    'the first non-missing day load. Warm-up is flagged until 28 calendar days have elapsed; ACWR threshold flags are '
    'suppressed during warm-up.',
    'Uncoupled ACWR (Lolli et al., 2019) computes mean(t−6..t) / mean(t−27..t−7) once 28 calendar days have elapsed, '
    'excluding missing-metric days from both window means and returning None if either window is empty or chronic mean ≤ 0.',
    'Foster Monotony (mean / sample SD, n−1) and Strain (weekly load × monotony) require 7 non-missing days in [t−6..t]; '
    'zero-variance weeks return None to avoid division by zero or infinite values. Week-over-week deltas require 7 '
    'non-missing days in both [t−6..t] and [t−13..t−7] to avoid missing-data ramp artifacts.',
    'Wellness intra-individual z-scores compare each 1–5 subscale (5 = best recovery/lowest fatigue/lowest soreness) '
    'against the athlete’s prior rolling window [t−28..t−1] excluding the current day, requiring ≥ 7 prior entries and '
    'positive SD. No composite readiness score is produced.',
    'Availability is exception-based: explicit daily entries override derived injury episode status '
    '(Unavailable - Injury from onset until RTT, Modified from RTT until RTP, or Unavailable - Injury until RTP when RTT '
    'is absent), which overrides assumed Available. Explicit overrides never mutate episode records.',
    'Bilateral asymmetry pairs same-date positive left and right results using LSI (%) = 100 × min(L, R) / max(L, R) and '
    'asymmetry (%) = 100 × |R − L| / max(L, R). Pooled interpretation requires both sides to be protocol-confirmed.',
    'All workload ratios, monotony/strain values, wellness z-scores, asymmetries, and review flags are strictly '
    'descriptive monitoring indicators. They do NOT predict injury, establish causality, or constitute medical diagnosis.',
)


@dataclass(frozen=True)
class DailyWorkloadPoint:
    obs_date: date
    daily_load: float | None
    sessions_count: int
    missing_metric: bool
    ewma_acute: float | None
    ewma_chronic: float | None
    ewma_acwr: float | None
    uncoupled_acwr: float | None
    weekly_load: float | None
    prev_weekly_load: float | None
    wow_delta_au: float | None
    wow_delta_pct: float | None
    monotony: float | None
    strain: float | None
    warm_up: bool
    flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class WorkloadSummary:
    athlete_id: str
    metric: str
    as_of: date | None
    series: tuple[DailyWorkloadPoint, ...]
    missing_metric_days: int
    inactive_over_42d: bool
    latest: DailyWorkloadPoint | None


@dataclass(frozen=True)
class WellnessZPoint:
    obs_date: date
    subscale: str
    value: float
    prior_n: int
    prior_mean: float | None
    prior_sd: float | None
    z_score: float | None
    drop_flag: bool


@dataclass(frozen=True)
class ResolvedAvailability:
    athlete_id: str
    obs_date: date
    status: str
    source: str


@dataclass(frozen=True)
class BilateralPoint:
    obs_date: date
    athlete_id: str
    left_value: float
    right_value: float
    unit: str
    lsi_pct: float
    asymmetry_pct: float
    signed_pct: float
    dominant: str
    review_flag: bool
    protocol_confirmed: bool


def _validate_nonneg_metric(raw: float | int | None, label: str) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError(f'Invalid {label}: boolean values are not numeric.')
    val = float(raw)
    if not isfinite(val) or val < 0.0:
        raise ValueError(f'Invalid {label}: expected a finite non-negative number.')
    return val


def compute_workload_series(
    load_entries: Iterable[LoadEntry],
    athlete_id: str,
    *,
    metric: str = 'srpe_au',
    as_of: date | None = None,
    thresholds: LoadThresholds | None = None,
    open_injury_active: bool = False,
) -> WorkloadSummary:
    """Compute a gapless daily workload series with coupled EWMA, uncoupled ACWR, and Foster Monotony/Strain."""
    if metric not in WORKLOAD_METRICS:
        raise ValueError(f'Unsupported workload metric: {metric!r}.')
    cfg = thresholds or LoadThresholds()
    all_entries = list(load_entries)
    resolved_as_of = as_of if as_of is not None else (max(e.obs_date for e in all_entries) if all_entries else None)
    if resolved_as_of is None:
        return WorkloadSummary(athlete_id, metric, None, (), 0, False, None)

    by_date: dict[date, list[LoadEntry]] = defaultdict(list)
    for entry in all_entries:
        if entry.athlete_id == athlete_id and entry.obs_date <= resolved_as_of:
            by_date[entry.obs_date].append(entry)

    if not by_date:
        return WorkloadSummary(athlete_id, metric, resolved_as_of, (), 0, False, None)

    first_date = min(by_date)
    total_days = (resolved_as_of - first_date).days + 1
    daily_loads: list[float | None] = []
    points: list[DailyWorkloadPoint] = []
    missing_metric_days = 0
    ewma_acute: float | None = None
    ewma_chronic: float | None = None

    for day_idx in range(total_days):
        obs_date = first_date + timedelta(days=day_idx)
        day_entries = by_date.get(obs_date, [])
        sessions_count = len(day_entries)

        if sessions_count == 0:
            daily_load: float | None = 0.0
            missing_metric = False
        else:
            valid_vals = []
            for entry in day_entries:
                val = _validate_nonneg_metric(getattr(entry, metric), metric)
                if val is not None:
                    valid_vals.append(val)
            if not valid_vals:
                daily_load = None
                missing_metric = True
                missing_metric_days += 1
            else:
                daily_load = float(sum(valid_vals))
                missing_metric = False

        daily_loads.append(daily_load)

        # Coupled EWMA (Williams et al., 2017): carry prior state forward on missing-metric days.
        if not missing_metric and daily_load is not None:
            if ewma_acute is None or ewma_chronic is None:
                ewma_acute = daily_load
                ewma_chronic = daily_load
            else:
                ewma_acute = _LAMBDA_ACUTE * daily_load + (1.0 - _LAMBDA_ACUTE) * ewma_acute
                ewma_chronic = _LAMBDA_CHRONIC * daily_load + (1.0 - _LAMBDA_CHRONIC) * ewma_chronic

        ewma_acwr = (
            ewma_acute / ewma_chronic
            if ewma_acute is not None and ewma_chronic is not None and ewma_chronic > 0.0
            else None
        )
        warm_up = (day_idx + 1) < 28

        # Uncoupled ACWR (Lolli et al., 2019): mean(t-6..t) / mean(t-27..t-7).
        uncoupled_acwr: float | None = None
        if day_idx >= 27:
            acute_vals = [v for v in daily_loads[day_idx - 6 : day_idx + 1] if v is not None]
            chronic_vals = [v for v in daily_loads[day_idx - 27 : day_idx - 6] if v is not None]
            if acute_vals and chronic_vals:
                chronic_mean = mean(chronic_vals)
                if chronic_mean > 0.0:
                    uncoupled_acwr = mean(acute_vals) / chronic_mean

        weekly_load: float | None = None
        prev_weekly_load: float | None = None
        wow_delta_au: float | None = None
        wow_delta_pct: float | None = None
        monotony: float | None = None
        strain: float | None = None

        week_window: list[float] = []
        prev_window: list[float] = []
        if day_idx >= 6:
            week_window = [v for v in daily_loads[day_idx - 6 : day_idx + 1] if v is not None]
            if week_window:
                weekly_load = float(sum(week_window))
            if len(week_window) == 7:
                stats_7d = describe(week_window)
                if stats_7d.mean is not None and stats_7d.sd is not None and stats_7d.sd > 0.0:
                    mon = stats_7d.mean / stats_7d.sd
                    if isfinite(mon):
                        monotony = mon
                        strain = weekly_load * mon if weekly_load is not None else None

        if day_idx >= 13:
            prev_window = [v for v in daily_loads[day_idx - 13 : day_idx - 6] if v is not None]
            if prev_window:
                prev_weekly_load = float(sum(prev_window))

        if len(week_window) == 7 and len(prev_window) == 7 and weekly_load is not None and prev_weekly_load is not None:
            wow_delta_au = weekly_load - prev_weekly_load
            if prev_weekly_load > 0.0:
                wow_delta_pct = 100.0 * wow_delta_au / prev_weekly_load

        flags: list[str] = []
        if missing_metric:
            flags.append('Missing Metric')
        else:
            if not warm_up and ewma_acwr is not None:
                if ewma_acwr > cfg.acwr_high:
                    flags.append(f'High Acute Spike (> {cfg.acwr_high:.2f})')
                elif ewma_acwr > cfg.acwr_elevated:
                    flags.append(f'Elevated Ratio (> {cfg.acwr_elevated:.2f})')
                elif ewma_acwr < cfg.acwr_low:
                    flags.append(f'Under-Loaded (< {cfg.acwr_low:.2f})')
            if wow_delta_pct is not None and wow_delta_pct > cfg.wow_ramp_pct:
                flags.append(f'Rapid Weekly Ramp (> {cfg.wow_ramp_pct:g}%)')
            if monotony is not None and monotony > cfg.monotony_high:
                flags.append(f'High Monotony (> {cfg.monotony_high:.1f})')

        points.append(
            DailyWorkloadPoint(
                obs_date=obs_date,
                daily_load=daily_load,
                sessions_count=sessions_count,
                missing_metric=missing_metric,
                ewma_acute=ewma_acute,
                ewma_chronic=ewma_chronic,
                ewma_acwr=ewma_acwr,
                uncoupled_acwr=uncoupled_acwr,
                weekly_load=weekly_load,
                prev_weekly_load=prev_weekly_load,
                wow_delta_au=wow_delta_au,
                wow_delta_pct=wow_delta_pct,
                monotony=monotony,
                strain=strain,
                warm_up=warm_up,
                flags=tuple(flags),
            )
        )

    trailing_zero_days = 0
    for pt in reversed(points):
        if not pt.missing_metric and pt.daily_load == 0.0:
            trailing_zero_days += 1
        else:
            break
    inactive_over_42d = trailing_zero_days > _INACTIVE_DAYS_THRESHOLD and not open_injury_active

    series = tuple(points)
    return WorkloadSummary(
        athlete_id=athlete_id,
        metric=metric,
        as_of=resolved_as_of,
        series=series,
        missing_metric_days=missing_metric_days,
        inactive_over_42d=inactive_over_42d,
        latest=series[-1] if series else None,
    )


def active_workload_review_reasons(summary: WorkloadSummary, thresholds: LoadThresholds) -> tuple[str, ...]:
    """Return active descriptive review flag codes, excluding inactive (>42d) and missing-metric days."""
    pt = summary.latest
    if pt is None or summary.inactive_over_42d or pt.missing_metric:
        return ()
    reasons: list[str] = []
    if not pt.warm_up and pt.ewma_acwr is not None:
        if pt.ewma_acwr > thresholds.acwr_high:
            reasons.append('acwr_high')
        elif pt.ewma_acwr > thresholds.acwr_elevated:
            reasons.append('acwr_elevated')
        elif pt.ewma_acwr < thresholds.acwr_low:
            reasons.append('acwr_low')
    if pt.wow_delta_pct is not None and pt.wow_delta_pct > thresholds.wow_ramp_pct:
        reasons.append('wow_ramp')
    if pt.monotony is not None and pt.monotony > thresholds.monotony_high:
        reasons.append('monotony_high')
    return tuple(reasons)


def flagged_athlete_ids(
    summaries: dict[str, WorkloadSummary],
    thresholds: LoadThresholds,
) -> set[str]:
    """Return athlete IDs with at least one active workload review flag (ACWR, WoW ramp, or monotony)."""
    return {
        aid
        for aid, summary in summaries.items()
        if active_workload_review_reasons(summary, thresholds)
    }


def compute_wellness_zscores(
    wellness_entries: Iterable[WellnessEntry],
    athlete_id: str,
    *,
    window_days: int = 28,
    min_prior: int = 7,
    drop_threshold: float = -1.5,
) -> list[WellnessZPoint]:
    """Compute intra-individual rolling prior-window z-scores for wellness subscales (excluding current day)."""
    if window_days < 1:
        raise ValueError('window_days must be at least 1.')
    if min_prior < 2:
        raise ValueError('min_prior must be at least 2 to compute sample SD.')

    filtered = sorted((e for e in wellness_entries if e.athlete_id == athlete_id), key=lambda e: e.obs_date)
    seen_dates: set[date] = set()
    for entry in filtered:
        if entry.obs_date in seen_dates:
            raise ValueError(f'Duplicate wellness entry for {athlete_id} on {entry.obs_date.isoformat()}.')
        seen_dates.add(entry.obs_date)

    results: list[WellnessZPoint] = []
    for idx, entry in enumerate(filtered):
        window_start = entry.obs_date - timedelta(days=window_days)
        prior_entries = [
            prev for prev in filtered[:idx] if window_start <= prev.obs_date < entry.obs_date
        ]
        for subscale in WELLNESS_SUBSCALES:
            raw_val = getattr(entry, subscale)
            if raw_val is None or isinstance(raw_val, bool):
                continue
            val = float(raw_val)
            if not isfinite(val):
                continue
            prior_vals = [getattr(prev, subscale) for prev in prior_entries]
            stats = describe(prior_vals)
            z_val: float | None = None
            if stats.n >= min_prior and stats.mean is not None and stats.sd is not None and stats.sd > 0.0:
                candidate = (val - stats.mean) / stats.sd
                if isfinite(candidate):
                    z_val = candidate
            results.append(
                WellnessZPoint(
                    obs_date=entry.obs_date,
                    subscale=subscale,
                    value=val,
                    prior_n=stats.n,
                    prior_mean=stats.mean,
                    prior_sd=stats.sd,
                    z_score=z_val,
                    drop_flag=z_val is not None and z_val <= drop_threshold,
                )
            )
    return results


def _episode_status_on(episode: InjuryEpisode, target_date: date) -> str | None:
    if target_date < episode.onset_date:
        return None
    if episode.rtp_date is not None and target_date >= episode.rtp_date:
        return None
    if episode.rtt_date is not None and target_date >= episode.rtt_date:
        return 'Modified'
    return 'Unavailable - Injury'


def resolve_daily_availability(
    roster_ids: Iterable[str],
    target_date: date,
    availability_entries: Iterable[AvailabilityEntry],
    injury_episodes: Iterable[InjuryEpisode],
) -> list[ResolvedAvailability]:
    """Resolve exception-based availability: explicit entry > derived injury episode > assumed Available."""
    explicit_by_athlete: dict[str, AvailabilityEntry] = {}
    for entry in availability_entries:
        if entry.obs_date != target_date:
            continue
        if entry.athlete_id in explicit_by_athlete:
            raise ValueError(f'Duplicate availability entry for {entry.athlete_id} on {target_date.isoformat()}.')
        explicit_by_athlete[entry.athlete_id] = entry

    episodes_by_athlete: dict[str, list[InjuryEpisode]] = defaultdict(list)
    for ep in injury_episodes:
        episodes_by_athlete[ep.athlete_id].append(ep)

    resolved: list[ResolvedAvailability] = []
    for athlete_id in sorted(dict.fromkeys(roster_ids)):
        explicit = explicit_by_athlete.get(athlete_id)
        if explicit is not None:
            resolved.append(ResolvedAvailability(athlete_id, target_date, explicit.status, 'explicit'))
            continue

        derived: str | None = None
        for ep in episodes_by_athlete.get(athlete_id, ()):
            status = _episode_status_on(ep, target_date)
            if status == 'Unavailable - Injury':
                derived = status
                break
            if status == 'Modified':
                derived = status
        if derived is not None:
            resolved.append(ResolvedAvailability(athlete_id, target_date, derived, 'derived_episode'))
        else:
            resolved.append(ResolvedAvailability(athlete_id, target_date, 'Available', 'assumed'))
    return resolved


def squad_availability_summary(
    roster_ids: Iterable[str],
    target_date: date,
    availability_entries: Iterable[AvailabilityEntry],
    injury_episodes: Iterable[InjuryEpisode],
) -> dict:
    """Summarize daily squad availability counts and percentage with explicit vs assumed breakdown."""
    rows = resolve_daily_availability(roster_ids, target_date, availability_entries, injury_episodes)
    roster = len(rows)
    explicit_available = sum(1 for r in rows if r.status == 'Available' and r.source == 'explicit')
    assumed_available = sum(1 for r in rows if r.status == 'Available' and r.source == 'assumed')
    available = explicit_available + assumed_available
    modified = sum(1 for r in rows if r.status == 'Modified')
    unavailable_injury = sum(1 for r in rows if r.status == 'Unavailable - Injury')
    unavailable_other = sum(1 for r in rows if r.status == 'Unavailable - Illness/Other')
    availability_pct = (100.0 * available / roster) if roster > 0 else None
    return {
        'roster': roster,
        'available': available,
        'explicit_available': explicit_available,
        'assumed_available': assumed_available,
        'modified': modified,
        'unavailable_injury': unavailable_injury,
        'unavailable_other': unavailable_other,
        'availability_pct': availability_pct,
        'rows': rows,
    }


def injury_summary(episodes: Iterable[InjuryEpisode], *, as_of: date | None = None) -> dict:
    """Summarize time-loss injury episodes without exposing free-text notes."""
    selected = sorted(
        (ep for ep in episodes if as_of is None or ep.onset_date <= as_of),
        key=lambda ep: (ep.onset_date, ep.athlete_id, ep.episode_id),
    )
    by_region: Counter[str] = Counter()
    by_mechanism: Counter[str] = Counter()
    rows: list[dict] = []
    open_count = 0
    closed_count = 0
    total_days_lost = 0

    for ep in selected:
        is_closed = ep.rtp_date is not None and (as_of is None or ep.rtp_date <= as_of)
        if is_closed and ep.rtp_date is not None:
            closed_count += 1
            days_lost: int | None = max(0, (ep.rtp_date - ep.onset_date).days)
        else:
            open_count += 1
            days_lost = max(0, (as_of - ep.onset_date).days) if as_of is not None else None
        if days_lost is not None:
            total_days_lost += days_lost
        by_region[ep.body_region] += 1
        by_mechanism[ep.mechanism] += 1
        rows.append(
            {
                'episode_id': ep.episode_id,
                'athlete_id': ep.athlete_id,
                'onset_date': ep.onset_date,
                'rtt_date': ep.rtt_date,
                'rtp_date': ep.rtp_date,
                'body_region': ep.body_region,
                'side': ep.side,
                'mechanism': ep.mechanism,
                'context': ep.context,
                'status': 'Closed' if is_closed else 'Open',
                'days_lost': days_lost,
                'clinical_clearance_noted': ep.clinical_clearance_noted,
            }
        )

    return {
        'total': len(selected),
        'open_count': open_count,
        'closed_count': closed_count,
        'total_days_lost': total_days_lost,
        'by_region': dict(sorted(by_region.items())),
        'by_mechanism': dict(sorted(by_mechanism.items())),
        'rows': rows,
    }


def bilateral_asymmetry_series(
    rows: Iterable[Result],
    pair: BilateralPair,
    *,
    left_confirmed: bool = False,
    right_confirmed: bool = False,
) -> list[BilateralPoint]:
    """Pair matching-date positive left/right observations for longitudinal LSI and asymmetry tracking."""
    left_by_key: dict[tuple[str, date], Result] = {}
    right_by_key: dict[tuple[str, date], Result] = {}
    left_series = (pair.left_test, pair.unit)
    right_series = (pair.right_test, pair.unit)

    for row in rows:
        key = (row.athlete_id, row.date)
        if row.series == left_series:
            left_by_key[key] = row
        elif row.series == right_series:
            right_by_key[key] = row

    protocol_confirmed = bool(left_confirmed and right_confirmed)
    out: list[BilateralPoint] = []
    common_keys = sorted(left_by_key.keys() & right_by_key.keys(), key=lambda k: (k[1], k[0]))
    for athlete_id, obs_date in common_keys:
        left_val = left_by_key[(athlete_id, obs_date)].value
        right_val = right_by_key[(athlete_id, obs_date)].value
        if len(finite((left_val, right_val))) != 2 or left_val <= 0.0 or right_val <= 0.0:
            continue
        metrics = limb_symmetry_index(left_val, right_val)
        asym_pct = float(metrics['asymmetry_pct'])
        out.append(
            BilateralPoint(
                obs_date=obs_date,
                athlete_id=athlete_id,
                left_value=left_val,
                right_value=right_val,
                unit=pair.unit,
                lsi_pct=float(metrics['lsi_pct']),
                asymmetry_pct=asym_pct,
                signed_pct=float(metrics['signed_pct']),
                dominant=str(metrics['dominant']),
                review_flag=asym_pct >= pair.review_threshold_pct,
                protocol_confirmed=protocol_confirmed,
            )
        )
    return out
