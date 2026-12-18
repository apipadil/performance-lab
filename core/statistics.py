"""Descriptive sports-science calculations; undefined estimates return None."""
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from math import isfinite, sqrt
from statistics import correlation, mean, median, quantiles, stdev

from core.catalog import TestDefinition
from core.data import Result, by_athlete

METHODOLOGY = (
    'Change: latest minus baseline; signed values retain their units. Percentage is shown only for a positive baseline and is descriptive (use on ratio-scale metrics).',
    'Mean and median omit missing/non-finite values; sample SD uses n−1. CV = 100 × sample SD / mean; only shown for nonnegative ratio-scale data with positive mean.',
    'Cohort z-score = (value − mean) / sample SD. Modified z-score = 0.6745 × (value − median) / MAD. Percentile = 100 × (count below + 0.5 × count equal) / n. Lower-is-better metrics reverse the percentile for profiling only.',
    'Paired effect size is Cohen’s dz = mean(post − pre) / sample SD of differences, with small-sample bias-corrected Hedges’ gz = dz × (1 − 3 / (4·df − 1)) for n ≥ 3; no p-values or significance labels.',
    'Pearson r and Spearman rank ρ require at least three complete independent athlete pairs and nonconstant variables. Each pair uses that athlete’s latest common testing date in scope.',
    'SEM is externally supplied in measurement units for the documented method/population. MDC95 = 1.96 × √2 × SEM; assumes comparable independent measurement errors on two occasions.',
    'Empirical test–retest Typical Error TE = SD(trial 2 − trial 1) / √2, with two-way mixed consistency ICC(3,1) and Smallest Worthwhile Change SWC = 0.2 × between-athlete SD (Hopkins).',
    'A change beyond MDC95 or SWC is not automatically practically important. Cohort summaries, slopes, EWMA curves, and flags are descriptive, not normative, diagnostic or readiness scores.',
)


def finite(values: Iterable[float | None]) -> list[float]:
    clean = []
    for value in values:
        if value is None or isinstance(value, bool):
            continue
        try:
            x = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if isfinite(x):
            clean.append(x)
    return clean


@dataclass(frozen=True)
class Descriptive:
    n: int
    mean: float | None = None
    median: float | None = None
    sd: float | None = None
    cv_pct: float | None = None
    minimum: float | None = None
    maximum: float | None = None


@dataclass(frozen=True)
class ReliabilityEstimate:
    n: int
    mean_diff: float
    te: float
    te_pct: float | None
    mdc95: float
    icc_3_1: float | None


@dataclass(frozen=True)
class TrendFit:
    n: int
    slope_per_day: float
    slope_per_week: float
    r_squared: float | None


def describe(values: Iterable[float | None], *, ratio_scale: bool = False) -> Descriptive:
    obs = finite(values)
    if not obs:
        return Descriptive(0)
    avg = mean(obs)
    sd = stdev(obs) if len(obs) >= 2 else None
    cv = 100 * (sd / avg) if ratio_scale and sd is not None and min(obs) >= 0 and avg > 0 else None
    return Descriptive(len(obs), avg, median(obs), sd, cv if cv is None or isfinite(cv) else None, min(obs), max(obs))


def absolute_change(baseline: float, latest: float) -> float | None:
    obs = finite((baseline, latest))
    return obs[1] - obs[0] if len(obs) == 2 else None


def percent_change(baseline: float, latest: float) -> float | None:
    change = absolute_change(baseline, latest)
    if change is None or baseline <= 0 or latest < 0:
        return None
    value = 100 * (change / baseline)
    return value if isfinite(value) else None


def z_score(value: float, group: Iterable[float | None]) -> float | None:
    stats = describe(group)
    if not stats.sd or not finite((value,)):
        return None
    return (value - stats.mean) / stats.sd


def modified_z_score(value: float, group: Iterable[float | None], minimum: int = 4) -> float | None:
    """Iglewicz–Hoaglin MAD-based robust z-score; returns None when MAD is zero or cohort is too small."""
    obs = finite(group)
    clean_val = finite((value,))
    if len(obs) < max(3, minimum) or not clean_val:
        return None
    med = median(obs)
    mad = median(abs(x - med) for x in obs)
    if not mad:
        return None
    return 0.6745 * (clean_val[0] - med) / mad


def percentile(value: float, group: Iterable[float | None]) -> float | None:
    obs = finite(group)
    if not obs or not finite((value,)):
        return None
    return 100 * (sum(x < value for x in obs) + 0.5 * sum(x == value for x in obs)) / len(obs)


def _pairs(left: Sequence[float | None], right: Sequence[float | None]) -> list[tuple[float, float]]:
    if len(left) != len(right):
        raise ValueError('Paired inputs must have the same length.')
    return [tuple(pair) for a, b in zip(left, right) if len(pair := finite((a, b))) == 2]


def _midranks(values: Sequence[float]) -> list[float]:
    indexed = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def cohen_dz(pre: Sequence[float | None], post: Sequence[float | None]) -> float | None:
    differences = [b - a for a, b in _pairs(pre, post)]
    stats = describe(differences)
    return stats.mean / stats.sd if stats.sd else None


def hedges_gz(pre: Sequence[float | None], post: Sequence[float | None]) -> float | None:
    """Small-sample bias-corrected paired effect size (Hedges' gz = dz * J)."""
    pairs = _pairs(pre, post)
    if len(pairs) < 3:
        return None
    dz = cohen_dz([a for a, _ in pairs], [b for _, b in pairs])
    if dz is None:
        return None
    df = len(pairs) - 1
    correction = 1.0 - 3.0 / (4.0 * df - 1.0)
    return dz * correction


def pearson_r(left: Sequence[float | None], right: Sequence[float | None]) -> float | None:
    pairs = _pairs(left, right)
    if len(pairs) < 3:
        return None
    try:
        return correlation(*zip(*pairs))
    except (ValueError, ZeroDivisionError):
        return None


def spearman_rho(left: Sequence[float | None], right: Sequence[float | None]) -> float | None:
    """Tie-adjusted Spearman rank correlation for >= 3 nonconstant pairs."""
    pairs = _pairs(left, right)
    if len(pairs) < 3:
        return None
    xs, ys = zip(*pairs)
    return pearson_r(_midranks(xs), _midranks(ys))


def smallest_worthwhile_change(values: Iterable[float | None], factor: float = 0.2) -> float | None:
    """Hopkins Smallest Worthwhile Change (default 0.2 x between-athlete sample SD)."""
    if not isfinite(factor) or factor <= 0:
        raise ValueError('SWC factor must be a positive finite number.')
    stats = describe(values)
    return factor * stats.sd if stats.sd else None


def signal_to_noise(swc: float | None, error: float | None) -> tuple[float | None, str]:
    """Compare Smallest Worthwhile Change against SEM or Typical Error."""
    if swc is None or error is None or not (isfinite(swc) and isfinite(error)) or error <= 0 or swc <= 0:
        return None, 'Unavailable'
    ratio = swc / error
    if ratio > 1.0:
        return ratio, 'Good (SWC > error)'
    if abs(ratio - 1.0) < 1e-9:
        return ratio, 'OK (SWC = error)'
    return ratio, 'Marginal (error > SWC)'


def test_retest_reliability(trial1: Sequence[float | None], trial2: Sequence[float | None]) -> ReliabilityEstimate | None:
    """Compute empirical Typical Error (TE), TE CV%, MDC95, and consistency ICC(3,1) from paired trials."""
    pairs = _pairs(trial1, trial2)
    n = len(pairs)
    if n < 3:
        return None
    diffs = [b - a for a, b in pairs]
    diff_stats = describe(diffs)
    if diff_stats.sd is None:
        return None
    te = diff_stats.sd / sqrt(2.0)
    mdc95 = 1.96 * sqrt(2.0) * te
    flat = [x for pair in pairs for x in pair]
    grand = mean(flat)
    te_pct = (100.0 * te / grand) if min(flat) >= 0 and grand > 0 else None
    # Two-way mixed consistency ICC(3,1) for k = 2 trials
    subject_means = [0.5 * (a + b) for a, b in pairs]
    col1_mean = mean(a for a, _ in pairs)
    col2_mean = mean(b for _, b in pairs)
    ss_between = 2.0 * sum((m - grand) ** 2 for m in subject_means)
    ss_error = sum(((a - m - col1_mean + grand) ** 2 + (b - m - col2_mean + grand) ** 2)
                   for (a, b), m in zip(pairs, subject_means))
    bms = ss_between / (n - 1)
    ems = ss_error / (n - 1)
    denom = bms + ems
    icc = (bms - ems) / denom if denom > 0 else None
    return ReliabilityEstimate(n=n, mean_diff=diff_stats.mean, te=te, te_pct=te_pct, mdc95=mdc95, icc_3_1=icc)


def reliability(definition: TestDefinition, confirmed: bool) -> tuple[float | None, float | None]:
    if not confirmed or definition.sem is None:
        return None, None
    definition.validate()
    return definition.sem, 1.96 * sqrt(2) * definition.sem


def interpretation(change: float | None, direction: str, confirmed: bool, mdc: float | None = None) -> str:
    if change is None:
        return 'Not enough observations for change.'
    if not confirmed:
        return 'Arithmetic only; protocol not confirmed.'
    if not change:
        label = 'No observed change.'
    elif direction == 'neutral':
        label = 'Increase.' if change > 0 else 'Decrease.'
    else:
        favorable = (change > 0) == (direction == 'higher')
        label = 'Favorable direction.' if favorable else 'Unfavorable direction.'
    if mdc is not None:
        label += ' Beyond MDC95.' if abs(change) > mdc else ' Does not exceed MDC95.'
    return label


def trend_slope(rows: Sequence[Result]) -> TrendFit | None:
    """Linear OLS trend across chronological observations (rate per day and per 7-day week)."""
    ordered = sorted(rows, key=lambda row: row.date)
    if len(ordered) < 2:
        return None
    t0 = ordered[0].date.toordinal()
    xs = [float(row.date.toordinal() - t0) for row in ordered]
    ys = [float(row.value) for row in ordered]
    if len(set(xs)) < 2:
        return None
    mx, my = mean(xs), mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if not sxx:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    syy = sum((y - my) ** 2 for y in ys)
    r2 = ((sxy ** 2) / (sxx * syy)) if syy > 0 else None
    return TrendFit(n=len(ordered), slope_per_day=slope, slope_per_week=slope * 7.0, r_squared=r2)


def ewma(values: Sequence[float], span: int = 4) -> list[float]:
    """Exponentially weighted moving average (alpha = 2 / (span + 1))."""
    if span < 1:
        raise ValueError('EWMA span must be at least 1.')
    if not values:
        return []
    alpha = 2.0 / (span + 1.0)
    out = [float(values[0])]
    for val in values[1:]:
        out.append(alpha * float(val) + (1.0 - alpha) * out[-1])
    return out


def eccentric_utilization_ratio(cmj: float, sj: float) -> float:
    """Eccentric Utilization Ratio (EUR = CMJ / SJ)."""
    if len(finite((cmj, sj))) != 2 or cmj <= 0 or sj <= 0:
        raise ValueError('Enter positive finite CMJ and Squat Jump values in the same unit.')
    return cmj / sj


def limb_symmetry_index(left: float, right: float) -> dict[str, float | str]:
    """Limb Symmetry Index (%) and signed inter-limb asymmetry."""
    if len(finite((left, right))) != 2 or left <= 0 or right <= 0:
        raise ValueError('Enter positive finite left and right limb values in the same unit.')
    high = max(left, right)
    low = min(left, right)
    lsi_pct = 100.0 * (low / high)
    asym_pct = 100.0 * ((right - left) / high)
    dominant = 'Balanced' if abs(right - left) < 1e-12 else ('Right' if right > left else 'Left')
    return {'lsi_pct': lsi_pct, 'asymmetry_pct': abs(asym_pct), 'signed_pct': asym_pct, 'dominant': dominant}


def estimate_1rm(load: float, reps: int) -> dict[str, float | None]:
    """Estimate 1RM using Epley and Brzycki equations (1 to 15 reps)."""
    if not finite((load,)) or load <= 0:
        raise ValueError('Load must be a positive finite number.')
    if isinstance(reps, bool) or not isinstance(reps, int) or not 1 <= reps <= 15:
        raise ValueError('Repetitions must be an integer between 1 and 15.')
    epley = load if reps == 1 else load * (1.0 + reps / 30.0)
    brzycki = load if reps == 1 else (load * 36.0 / (37.0 - reps) if reps <= 12 else None)
    return {'epley': epley, 'brzycki': brzycki}


def longitudinal(rows: Sequence[Result], definition: TestDefinition, confirmed: bool,
                 *, ratio_scale: bool = False) -> dict:
    if not rows or len({(row.athlete_id, row.series) for row in rows}) != 1 or rows[0].series != definition.key:
        raise ValueError('Select one athlete, test, unit and protocol definition.')
    rows = sorted(rows, key=lambda row: row.date)
    baseline, latest = rows[0], rows[-1]
    previous = rows[-2] if len(rows) > 1 else None
    change = absolute_change(baseline.value, latest.value) if previous else None
    _, mdc = reliability(definition, confirmed)
    best = None
    if confirmed and definition.direction in ('higher', 'lower'):
        order = max if definition.direction == 'higher' else min
        best = order(rows, key=lambda item: item.value)
    fit = trend_slope(rows) if confirmed else None
    return {'baseline': baseline, 'latest': latest, 'previous': previous, 'change': change,
            'percent': percent_change(baseline.value, latest.value) if previous and ratio_scale else None,
            'previous_change': absolute_change(previous.value, latest.value) if previous else None,
            'best': best, 'trend': fit,
            'interpretation': interpretation(change, definition.direction, confirmed, mdc)}


def latest_per_athlete(rows: Iterable[Result]) -> dict[str, Result]:
    rows = list(rows)
    if len({row.series for row in rows}) > 1:
        raise ValueError('Cohort summaries require one test and unit.')
    return {athlete: results[-1] for athlete, results in by_athlete(rows).items()}


def iqr_fences(values: Iterable[float | None], minimum: int = 4) -> tuple[float, float] | None:
    obs = finite(values)
    if len(obs) < max(4, minimum):
        return None
    low, _, high = quantiles(obs, n=4, method='inclusive')
    spread = high - low
    return (low - 1.5 * spread, high + 1.5 * spread) if spread else None


def common_date_pairs(left: Iterable[Result], right: Iterable[Result]) -> list[tuple[Result, Result]]:
    lookup = {(row.athlete_id, row.date): row for row in right}
    pairs = {}
    for row in sorted(left, key=lambda r: r.date):
        key = row.athlete_id, row.date
        if key in lookup:
            pairs[row.athlete_id] = row, lookup[key]
    return [pairs[key] for key in sorted(pairs)]


# Explicitly allow only known scale factors, not relationships such as mass vs force.
UNITS = {
    'mm': ('length', .001), 'cm': ('length', .01), 'm': ('length', 1.0), 'km': ('length', 1000.0),
    'in': ('length', .0254), 'ft': ('length', .3048), 'yd': ('length', .9144),
    'ms': ('time', .001), 's': ('time', 1.0), 'min': ('time', 60.0),
    'g': ('mass', .001), 'kg': ('mass', 1.0), 'lb': ('mass', .45359237),
    'N': ('force', 1.0), 'kN': ('force', 1000.0), 'lbf': ('force', 4.4482216153),
    'W': ('power', 1.0), 'kW': ('power', 1000.0), 'hp': ('power', 745.69987158),
    'm/s': ('speed', 1.0), 'km/h': ('speed', 1.0 / 3.6), 'mph': ('speed', .44704),
}


def convert(value: float, source: str, target: str) -> float:
    if not finite((value,)):
        raise ValueError('Enter a finite number.')
    if source not in UNITS or target not in UNITS or UNITS[source][0] != UNITS[target][0]:
        raise ValueError('Choose units of the same supported physical dimension.')
    result = value * (UNITS[source][1] / UNITS[target][1])
    if not isfinite(result):
        raise ValueError('Converted value exceeds the supported numeric range.')
    return result
