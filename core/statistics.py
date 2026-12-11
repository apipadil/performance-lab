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
    'Cohort z-score = (value − mean) / sample SD. Percentile = 100 × (count below + 0.5 × count equal) / n. Lower-is-better metrics reverse the percentile for profiling only.',
    'Paired effect size is Cohen’s dz = mean(post − pre) / sample SD of differences, for the same athletes on the selected days; no p-values or significance labels.',
    'Pearson r requires at least three complete independent athlete pairs and nonconstant variables. Each pair uses that athlete’s latest common testing date in scope.',
    'SEM is externally supplied in measurement units for the documented method/population. MDC95 = 1.96 × √2 × SEM; assumes comparable independent measurement errors on two occasions.',
    'A change beyond MDC95 is not necessarily practically important. Cohort summaries and flags are descriptive, not normative, diagnostic or readiness scores.',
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


def percentile(value: float, group: Iterable[float | None]) -> float | None:
    obs = finite(group)
    if not obs or not finite((value,)):
        return None
    return 100 * (sum(x < value for x in obs) + 0.5 * sum(x == value for x in obs)) / len(obs)


def _pairs(left: Sequence[float | None], right: Sequence[float | None]) -> list[tuple[float, float]]:
    if len(left) != len(right):
        raise ValueError('Paired inputs must have the same length.')
    return [tuple(pair) for a, b in zip(left, right) if len(pair := finite((a, b))) == 2]


def cohen_dz(pre: Sequence[float | None], post: Sequence[float | None]) -> float | None:
    differences = [b - a for a, b in _pairs(pre, post)]
    stats = describe(differences)
    return stats.mean / stats.sd if stats.sd else None


def pearson_r(left: Sequence[float | None], right: Sequence[float | None]) -> float | None:
    pairs = _pairs(left, right)
    if len(pairs) < 3:
        return None
    try:
        return correlation(*zip(*pairs))
    except (ValueError, ZeroDivisionError):
        return None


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
    return {'baseline': baseline, 'latest': latest, 'previous': previous, 'change': change,
            'percent': percent_change(baseline.value, latest.value) if previous and ratio_scale else None,
            'previous_change': absolute_change(previous.value, latest.value) if previous else None,
            'best': best, 'interpretation': interpretation(change, definition.direction, confirmed, mdc)}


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
UNITS = {'mm': ('length', .001), 'cm': ('length', .01), 'm': ('length', 1),
         'ms': ('time', .001), 's': ('time', 1), 'kg': ('mass', 1), 'g': ('mass', .001),
         'N': ('force', 1), 'kN': ('force', 1000), 'W': ('power', 1), 'kW': ('power', 1000)}


def convert(value: float, source: str, target: str) -> float:
    if not finite((value,)):
        raise ValueError('Enter a finite number.')
    if source not in UNITS or target not in UNITS or UNITS[source][0] != UNITS[target][0]:
        raise ValueError('Choose units of the same supported physical dimension.')
    result = value * (UNITS[source][1] / UNITS[target][1])
    if not isfinite(result):
        raise ValueError('Converted value exceeds the supported numeric range.')
    return result
