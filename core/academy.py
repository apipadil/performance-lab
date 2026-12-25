"""Evidence-based youth growth, somatic maturation, bio-banding, battery, and pathway analytics."""
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from math import floor, isfinite
from statistics import quantiles

from core.catalog import DIRECTIONS, Athlete, Squad, TestBattery, TestingWindow
from core.data import Result
from core.statistics import describe, percentile

_CM_PER_IN = 2.54
_LB_PER_KG = 2.20462262185
_DAYS_PER_YEAR = 365.25
_PAIR_WINDOW_DAYS = 14

_MOORE_SEE = {'M': 0.54, 'F': 0.52}
_MIRWALD_SEE = {'M': 0.59, 'F': 0.57}

# Khamis & Roche (1994), Pediatrics 94(4):504-507; Erratum: Pediatrics 1995;95(3):457.
# Half-year coefficients (age 4.0 to 17.5): (intercept_in, stature_per_in, weight_per_lb, midparent_per_in).
_KR_MALE_TABLE: tuple[tuple[float, float, float, float], ...] = (
    (-10.2567, 1.23812, -0.087235, 0.50286),   # 4.0
    (-10.7190, 1.15964, -0.074454, 0.52887),   # 4.5
    (-11.0213, 1.10674, -0.064778, 0.53919),   # 5.0
    (-11.1556, 1.07480, -0.057760, 0.53691),   # 5.5
    (-11.1138, 1.05923, -0.052947, 0.52513),   # 6.0
    (-11.0221, 1.05542, -0.049892, 0.50692),   # 6.5
    (-10.9984, 1.05877, -0.048144, 0.48538),   # 7.0
    (-11.0214, 1.06467, -0.047256, 0.46361),   # 7.5
    (-11.0696, 1.06853, -0.046778, 0.44469),   # 8.0
    (-11.1220, 1.06572, -0.046261, 0.43171),   # 8.5
    (-11.1571, 1.05166, -0.045254, 0.42776),   # 9.0
    (-11.1405, 1.02174, -0.043311, 0.43593),   # 9.5
    (-11.0380, 0.97135, -0.039981, 0.45932),   # 10.0
    (-10.8286, 0.89589, -0.034814, 0.50101),   # 10.5
    (-10.4917, 0.81239, -0.029050, 0.54781),   # 11.0
    (-10.0065, 0.74134, -0.024167, 0.58409),   # 11.5
    (-9.3522,  0.68325, -0.020076, 0.60927),   # 12.0
    (-8.6055,  0.63869, -0.016681, 0.62279),   # 12.5
    (-7.8632,  0.60818, -0.013895, 0.62407),   # 13.0
    (-7.1348,  0.59228, -0.011624, 0.61253),   # 13.5
    (-6.4299,  0.59151, -0.009776, 0.58762),   # 14.0
    (-5.7578,  0.60643, -0.008261, 0.54875),   # 14.5
    (-5.1282,  0.63757, -0.006988, 0.49536),   # 15.0
    (-4.5092,  0.68548, -0.005863, 0.42687),   # 15.5
    (-3.9292,  0.75069, -0.004795, 0.34271),   # 16.0
    (-3.4873,  0.83375, -0.003695, 0.24231),   # 16.5
    (-3.2830,  0.93520, -0.002470, 0.12510),   # 17.0
    (-3.4156,  1.05558, -0.001027, -0.00950),  # 17.5
)

_KR_FEMALE_TABLE: tuple[tuple[float, float, float, float], ...] = (
    (-8.13250, 1.24768, -0.19435, 0.44774),    # 4.0
    (-6.47656, 1.22177, -0.18519, 0.41381),    # 4.5
    (-5.13583, 1.19932, -0.17530, 0.38467),    # 5.0
    (-4.13791, 1.17880, -0.16484, 0.36039),    # 5.5
    (-3.51039, 1.15866, -0.15400, 0.34105),    # 6.0
    (-3.14322, 1.13737, -0.14294, 0.32672),    # 6.5
    (-2.87645, 1.11342, -0.13184, 0.31748),    # 7.0
    (-2.66291, 1.08525, -0.12086, 0.31340),    # 7.5
    (-2.45559, 1.05135, -0.11019, 0.31457),    # 8.0
    (-2.20728, 1.01018, -0.09999, 0.32105),    # 8.5
    (-1.87098, 0.96020, -0.09044, 0.33291),    # 9.0
    (-1.06330, 0.89989, -0.08171, 0.35025),    # 9.5
    (0.33468,  0.82771, -0.07397, 0.37312),    # 10.0
    (1.97366,  0.74213, -0.06739, 0.40161),    # 10.5
    (3.50436,  0.67173, -0.06136, 0.42042),    # 11.0
    (4.57747,  0.64150, -0.05518, 0.41686),    # 11.5
    (4.84365,  0.64452, -0.04894, 0.39490),    # 12.0
    (4.27869,  0.67386, -0.04272, 0.35850),    # 12.5
    (3.21417,  0.72260, -0.03661, 0.31163),    # 13.0
    (1.83456,  0.78383, -0.03067, 0.25826),    # 13.5
    (0.32425,  0.85062, -0.02500, 0.20235),    # 14.0
    (-1.13224, 0.91605, -0.01967, 0.14787),    # 14.5
    (-2.35055, 0.97319, -0.01477, 0.09880),    # 15.0
    (-3.10326, 1.01514, -0.01037, 0.05909),    # 15.5
    (-3.17885, 1.03496, -0.00655, 0.03272),    # 16.0
    (-2.41657, 1.02573, -0.00340, 0.02364),    # 16.5
    (-0.65579, 0.98054, -0.00100, 0.03584),    # 17.0
    (2.26429,  0.89246,  0.00057, 0.07327),    # 17.5
)

ACADEMY_METHODOLOGY = (
    'Chronological age uses decimal years: (reference date − date of birth) / 365.25. Relative Age Effect (RAE) '
    'groups birth months into Q1 (Jan–Mar), Q2 (Apr–Jun), Q3 (Jul–Sep), and Q4 (Oct–Dec).',
    'Moore et al. (2015) somatic maturity offset (years from PHV) requires chronological age 8.0–18.0 years and '
    'standing height (cm), with SEE ≈ ±0.54 yr (boys) and ±0.52 yr (girls). APHV = chronological age − maturity offset.',
    'Mirwald et al. (2002) somatic maturity offset uses age 8.0–18.0 years, standing height (cm), sitting height (cm) '
    '(0 < sitting height < height), derived leg length, and body mass (kg), with SEE ≈ ±0.59 yr (boys) and ±0.57 yr (girls).',
    'Khamis & Roche (1994; erratum 1995, Pediatrics 95(3):457) predicts adult stature across ages 4.0–17.5 years via '
    'linear interpolation of half-year Fels Longitudinal Study coefficients after converting cm → in and kg → lb. '
    'Raw predictions below current height are floored at current height so %PAH never exceeds 100%.',
    'Bio-banding uses %PAH thresholds when Khamis–Roche is available: Pre-PHV (<85% PAH), Circa-PHV (85–95% PAH), '
    'Post-PHV (>95% PAH). Otherwise, it transparently falls back to maturity-offset bands: Pre-PHV (< −1.0 yr MO), '
    'Circa-PHV (−1.0 to +1.0 yr MO), and Post-PHV (> +1.0 yr MO).',
    'Longitudinal maturation is derived strictly from dated Height (cm) observations paired with nearest Body Mass (kg) '
    'and Sitting Height (cm) within ±14 days. Undated static profile heights are never paired with today’s date; '
    'profile anthropometry is used only as a point-in-time fallback when anthro_measured_date is explicitly set.',
    'Growth velocity (cm/yr) requires ≥ 60 days between valid Height (cm) observations to limit short-interval noise. '
    'Velocities ≥ 7.5 cm/yr on confirmed protocols trigger a descriptive rapid-growth monitoring flag.',
    'Pathway benchmarks require protocol confirmation and summarize one latest value per athlete per squad. '
    'All maturation offsets, %PAH values, bio-bands, and growth-spurt flags are descriptive, non-diagnostic monitoring '
    'estimates (typical SEE ≈ ±0.5 yr; Khamis–Roche 90% error bounds ≈ ±5.3 cm boys / ±4.3 cm girls) derived primarily '
    'from healthy white youth cohorts; they do NOT predict injury or constitute medical diagnosis.',
)


@dataclass(frozen=True)
class MaturationPoint:
    obs_date: date
    athlete_id: str
    chronological_age: float
    method: str
    maturity_offset: float | None
    aphv: float | None
    pah_pct: float | None
    predicted_adult_height_cm: float | None
    bio_band: str
    see_years: float | None
    protocol_confirmed: bool
    notes: str = ''


@dataclass(frozen=True)
class GrowthVelocityPoint:
    start_date: date
    end_date: date
    days: int
    delta_cm: float
    cm_per_year: float
    rapid_growth_flag: bool
    protocol_confirmed: bool


def _normalize_sex(sex: str) -> str | None:
    if not isinstance(sex, str):
        return None
    token = sex.strip().casefold()
    if token in ('m', 'male', 'boy', 'boys'):
        return 'M'
    if token in ('f', 'female', 'girl', 'girls'):
        return 'F'
    return None


def _finite_float(value: float | int | None) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return num if isfinite(num) else None


def _positive_float(value: float | int | None) -> float | None:
    num = _finite_float(value)
    return num if num is not None and num > 0.0 else None


def chronological_age(dob: date, ref_date: date) -> float | None:
    """Decimal chronological age in years (ref_date - dob).days / 365.25; None if invalid or inverted."""
    if not isinstance(dob, date) or not isinstance(ref_date, date) or ref_date < dob:
        return None
    return (ref_date - dob).days / _DAYS_PER_YEAR


def birth_quarter(dob: date | None) -> str | None:
    """Calendar birth quarter ('Q1'..'Q4') for Relative Age Effect tracking."""
    if dob is None or not isinstance(dob, date):
        return None
    return f'Q{(dob.month - 1) // 3 + 1}'


def rae_distribution(athletes: Iterable[Athlete]) -> dict[str, int]:
    """Count athletes per birth quarter Q1–Q4; include 'Unknown' only when missing DOBs occur."""
    counts = Counter(birth_quarter(athlete.dob) for athlete in athletes)
    out = {q: counts.get(q, 0) for q in ('Q1', 'Q2', 'Q3', 'Q4')}
    unknown = counts.get(None, 0)
    if unknown:
        out['Unknown'] = unknown
    return out


def moore_maturity_offset(age: float, height_cm: float, sex: str) -> tuple[float, float, float] | None:
    """Moore et al. (2015) maturity offset -> (mo_years, aphv_years, see_years) for age 8.0–18.0."""
    norm_sex = _normalize_sex(sex)
    age_f = _finite_float(age)
    height_f = _positive_float(height_cm)
    if norm_sex is None or age_f is None or height_f is None or not (8.0 <= age_f <= 18.0):
        return None
    if norm_sex == 'M':
        mo = -7.999994 + 0.0036124 * age_f * height_f
    else:
        mo = -7.709133 + 0.0042232 * age_f * height_f
    aphv = age_f - mo
    if not (isfinite(mo) and isfinite(aphv)):
        return None
    return mo, aphv, _MOORE_SEE[norm_sex]


def mirwald_maturity_offset(
    age: float,
    height_cm: float,
    sitting_height_cm: float,
    body_mass_kg: float,
    sex: str,
) -> tuple[float, float, float] | None:
    """Mirwald et al. (2002) maturity offset -> (mo_years, aphv_years, see_years) for age 8.0–18.0."""
    norm_sex = _normalize_sex(sex)
    age_f = _finite_float(age)
    height_f = _positive_float(height_cm)
    sitting_f = _positive_float(sitting_height_cm)
    mass_f = _positive_float(body_mass_kg)
    if (
        norm_sex is None
        or age_f is None
        or height_f is None
        or sitting_f is None
        or mass_f is None
        or not (8.0 <= age_f <= 18.0)
        or sitting_f >= height_f
    ):
        return None
    leg_length = height_f - sitting_f
    wh_ratio = (mass_f / height_f) * 100.0
    if norm_sex == 'M':
        mo = (
            -9.236
            + 0.0002708 * (leg_length * sitting_f)
            - 0.001663 * (age_f * leg_length)
            + 0.007216 * (age_f * sitting_f)
            + 0.02292 * wh_ratio
        )
    else:
        mo = (
            -9.376
            + 0.0001882 * (leg_length * sitting_f)
            + 0.0022 * (age_f * leg_length)
            + 0.005841 * (age_f * sitting_f)
            - 0.002658 * (age_f * mass_f)
            + 0.07693 * wh_ratio
        )
    aphv = age_f - mo
    if not (isfinite(mo) and isfinite(aphv)):
        return None
    return mo, aphv, _MIRWALD_SEE[norm_sex]


def _interpolate_kr_coeffs(age: float, norm_sex: str) -> tuple[float, float, float, float]:
    table = _KR_MALE_TABLE if norm_sex == 'M' else _KR_FEMALE_TABLE
    pos = (age - 4.0) * 2.0
    lo_idx = int(floor(pos))
    if lo_idx >= len(table) - 1:
        return table[-1]
    frac = pos - lo_idx
    lo = table[lo_idx]
    hi = table[lo_idx + 1]
    return (
        lo[0] + frac * (hi[0] - lo[0]),
        lo[1] + frac * (hi[1] - lo[1]),
        lo[2] + frac * (hi[2] - lo[2]),
        lo[3] + frac * (hi[3] - lo[3]),
    )


def _bio_band_from_pah(pah_pct: float) -> str:
    if pah_pct < 85.0:
        return 'Pre-PHV (<85% PAH)'
    if pah_pct <= 95.0:
        return 'Circa-PHV (85–95% PAH)'
    return 'Post-PHV (>95% PAH)'


def _bio_band_from_mo(maturity_offset: float) -> str:
    if maturity_offset < -1.0:
        return 'Pre-PHV (< -1.0 yr MO)'
    if maturity_offset <= 1.0:
        return 'Circa-PHV (-1.0 to +1.0 yr MO)'
    return 'Post-PHV (> +1.0 yr MO)'


def khamis_roche_pah(
    age: float,
    height_cm: float,
    body_mass_kg: float,
    father_height_cm: float,
    mother_height_cm: float,
    sex: str,
) -> tuple[float, float, str] | None:
    """Khamis & Roche (1994; erratum 1995) %PAH -> (pah_pct, predicted_adult_cm, bio_band) for age 4.0–17.5."""
    norm_sex = _normalize_sex(sex)
    age_f = _finite_float(age)
    height_f = _positive_float(height_cm)
    mass_f = _positive_float(body_mass_kg)
    father_f = _positive_float(father_height_cm)
    mother_f = _positive_float(mother_height_cm)
    if (
        norm_sex is None
        or age_f is None
        or height_f is None
        or mass_f is None
        or father_f is None
        or mother_f is None
        or not (4.0 <= age_f <= 17.5)
    ):
        return None
    h_in = height_f / _CM_PER_IN
    w_lb = mass_f * _LB_PER_KG
    midparent_in = (0.5 * (father_f + mother_f)) / _CM_PER_IN
    b0, bh, bw, bm = _interpolate_kr_coeffs(age_f, norm_sex)
    pred_in = b0 + bh * h_in + bw * w_lb + bm * midparent_in
    if not isfinite(pred_in) or pred_in <= 0.0:
        return None
    pred_cm = max(pred_in * _CM_PER_IN, height_f)
    pah_pct = 100.0 * height_f / pred_cm
    if not isfinite(pah_pct):
        return None
    return pah_pct, pred_cm, _bio_band_from_pah(pah_pct)


def _nearest_within(records: Sequence[Result], target_date: date, max_days: int = _PAIR_WINDOW_DAYS) -> Result | None:
    best: Result | None = None
    best_key: tuple[int, date] | None = None
    for row in records:
        dist = abs((row.date - target_date).days)
        if dist <= max_days:
            key = (dist, row.date)
            if best_key is None or key < best_key:
                best = row
                best_key = key
    return best


def _build_maturation_point(
    obs_date: date,
    athlete: Athlete,
    height_cm: float,
    body_mass_kg: float | None,
    sitting_height_cm: float | None,
    confirmed: set[tuple[str, str]],
    *,
    is_static_fallback: bool = False,
) -> MaturationPoint | None:
    if athlete.dob is None:
        return None
    age = chronological_age(athlete.dob, obs_date)
    if age is None:
        return None

    notes: list[str] = []
    mo_res: tuple[float, float, float] | None = None
    mo_method = ''
    used_mirwald = False

    if sitting_height_cm is not None and body_mass_kg is not None:
        mo_res = mirwald_maturity_offset(age, height_cm, sitting_height_cm, body_mass_kg, athlete.sex)
        if mo_res is not None:
            mo_method = 'Mirwald 2002'
            used_mirwald = True
        elif sitting_height_cm >= height_cm:
            notes.append('Sitting height ignored (>= standing height).')

    if mo_res is None:
        mo_res = moore_maturity_offset(age, height_cm, athlete.sex)
        if mo_res is not None:
            mo_method = 'Moore 2015'

    kr_res: tuple[float, float, str] | None = None
    if (
        body_mass_kg is not None
        and athlete.father_height_cm is not None
        and athlete.mother_height_cm is not None
    ):
        kr_res = khamis_roche_pah(
            age, height_cm, body_mass_kg, athlete.father_height_cm, athlete.mother_height_cm, athlete.sex
        )

    if mo_res is None and kr_res is None:
        return None

    methods = [m for m in (mo_method, 'Khamis-Roche 1994' if kr_res is not None else '') if m]
    mo_val, aphv_val, see_val = mo_res if mo_res is not None else (None, None, None)
    pah_pct, pred_cm, kr_band = kr_res if kr_res is not None else (None, None, '')
    bio_band = kr_band if kr_res is not None else _bio_band_from_mo(mo_val)  # type: ignore[arg-type]

    if is_static_fallback:
        protocol_confirmed = False
        notes.append('Static profile baseline (anthro_measured_date); record dated observations for longitudinal tracking.')
    else:
        height_ok = ('Height', 'cm') in confirmed
        sitting_ok = (not used_mirwald) or (('Sitting Height', 'cm') in confirmed)
        needs_mass = used_mirwald or (kr_res is not None)
        mass_ok = (not needs_mass) or (('Body Mass', 'kg') in confirmed)
        protocol_confirmed = height_ok and sitting_ok and mass_ok
        if not height_ok:
            notes.append('Height protocol unconfirmed.')
        if used_mirwald and not sitting_ok:
            notes.append('Sitting Height protocol unconfirmed.')
        if needs_mass and not mass_ok:
            notes.append('Body Mass protocol unconfirmed.')

    return MaturationPoint(
        obs_date=obs_date,
        athlete_id=athlete.athlete_id,
        chronological_age=age,
        method=' + '.join(methods),
        maturity_offset=mo_val,
        aphv=aphv_val,
        pah_pct=pah_pct,
        predicted_adult_height_cm=pred_cm,
        bio_band=bio_band,
        see_years=see_val,
        protocol_confirmed=protocol_confirmed,
        notes=' '.join(notes),
    )


def longitudinal_maturation_history(
    athlete: Athlete,
    observations: Iterable[Result],
    confirmed: set[tuple[str, str]],
) -> list[MaturationPoint]:
    """Compute longitudinal maturation points from dated Height (cm) observations only.

    Pairs nearest Body Mass (kg) and Sitting Height (cm) within ±14 days. Static profile
    height_cm is never paired with today's date; it is used only when anthro_measured_date
    is explicitly set and no dated Height (cm) observations exist.
    """
    if athlete.dob is None or _normalize_sex(athlete.sex) is None:
        return []

    height_by_date: dict[date, Result] = {}
    masses: list[Result] = []
    sitting: list[Result] = []
    for row in observations:
        if row.athlete_id != athlete.athlete_id or _positive_float(row.value) is None:
            continue
        if row.series == ('Height', 'cm'):
            height_by_date[row.date] = row
        elif row.series == ('Body Mass', 'kg'):
            masses.append(row)
        elif row.series == ('Sitting Height', 'cm'):
            sitting.append(row)

    points: list[MaturationPoint] = []
    if height_by_date:
        for obs_date in sorted(height_by_date):
            h_row = height_by_date[obs_date]
            m_row = _nearest_within(masses, obs_date)
            s_row = _nearest_within(sitting, obs_date)
            pt = _build_maturation_point(
                obs_date=obs_date,
                athlete=athlete,
                height_cm=h_row.value,
                body_mass_kg=m_row.value if m_row is not None else None,
                sitting_height_cm=s_row.value if s_row is not None else None,
                confirmed=confirmed,
                is_static_fallback=False,
            )
            if pt is not None:
                points.append(pt)
        return points

    if athlete.anthro_measured_date is not None and _positive_float(athlete.height_cm) is not None:
        fallback = _build_maturation_point(
            obs_date=athlete.anthro_measured_date,
            athlete=athlete,
            height_cm=athlete.height_cm,  # type: ignore[arg-type]
            body_mass_kg=_positive_float(athlete.body_mass_kg),
            sitting_height_cm=_positive_float(athlete.sitting_height_cm),
            confirmed=confirmed,
            is_static_fallback=True,
        )
        return [fallback] if fallback is not None else []

    return []


def growth_velocity_series(
    height_observations: Iterable[Result],
    *,
    confirmed: bool = False,
    min_days: int = 60,
    spurt_threshold: float = 7.5,
) -> list[GrowthVelocityPoint]:
    """Compute annualized height velocity (cm/yr) across valid Height (cm) intervals >= min_days."""
    if isinstance(min_days, bool) or not isinstance(min_days, int) or min_days < 1:
        raise ValueError('min_days must be a positive integer.')
    threshold = _positive_float(spurt_threshold)
    if threshold is None:
        raise ValueError('spurt_threshold must be a positive finite number.')

    by_date: dict[date, Result] = {}
    athlete_ids: set[str] = set()
    for row in height_observations:
        if row.series != ('Height', 'cm') or _positive_float(row.value) is None:
            continue
        athlete_ids.add(row.athlete_id)
        by_date[row.date] = row

    if len(athlete_ids) > 1:
        raise ValueError('Growth velocity requires Height (cm) observations for a single athlete.')
    if len(by_date) < 2:
        return []

    ordered = [by_date[d] for d in sorted(by_date)]
    points: list[GrowthVelocityPoint] = []
    anchor = ordered[0]
    for current in ordered[1:]:
        days = (current.date - anchor.date).days
        if days < min_days:
            continue
        delta_cm = current.value - anchor.value
        cm_per_year = delta_cm / (days / _DAYS_PER_YEAR)
        points.append(
            GrowthVelocityPoint(
                start_date=anchor.date,
                end_date=current.date,
                days=days,
                delta_cm=delta_cm,
                cm_per_year=cm_per_year,
                rapid_growth_flag=bool(confirmed and cm_per_year >= threshold),
                protocol_confirmed=bool(confirmed),
            )
        )
        anchor = current
    return points


def battery_completion_matrix(
    squad_athletes: Sequence[Athlete],
    observations: Iterable[Result],
    battery: TestBattery,
    window: TestingWindow | None = None,
) -> dict:
    """Build an athlete × required test completion matrix within an optional testing window."""
    required_tests = tuple(dict.fromkeys(battery.tests))
    required_set = set(required_tests)
    athlete_ids = {athlete.athlete_id for athlete in squad_athletes}

    latest: dict[tuple[str, tuple[str, str]], Result] = {}
    for row in observations:
        if row.athlete_id not in athlete_ids or row.series not in required_set:
            continue
        if window is not None and not (window.start_date <= row.date <= window.end_date):
            continue
        if _finite_float(row.value) is None:
            continue
        key = (row.athlete_id, row.series)
        prev = latest.get(key)
        if prev is None or row.date >= prev.date:
            latest[key] = row

    rows: list[dict] = []
    total_required = len(required_tests)
    completed_cells = 0
    complete_athletes = 0
    for athlete in sorted(squad_athletes, key=lambda a: a.athlete_id):
        values: dict[tuple[str, str], float | None] = {}
        dates: dict[tuple[str, str], date | None] = {}
        done = 0
        for test_key in required_tests:
            hit = latest.get((athlete.athlete_id, test_key))
            if hit is not None:
                values[test_key] = hit.value
                dates[test_key] = hit.date
                done += 1
            else:
                values[test_key] = None
                dates[test_key] = None
        completed_cells += done
        is_complete = total_required > 0 and done == total_required
        if is_complete:
            complete_athletes += 1
        pct = (100.0 * done / total_required) if total_required > 0 else 0.0
        rows.append(
            {
                'athlete_id': athlete.athlete_id,
                'name': athlete.name,
                'values': values,
                'dates': dates,
                'completed': done,
                'required': total_required,
                'completion_pct': pct,
                'complete': is_complete,
            }
        )

    total_athletes = len(squad_athletes)
    total_cells = total_athletes * total_required
    overall_pct = (100.0 * completed_cells / total_cells) if total_cells > 0 else 0.0
    return {
        'rows': rows,
        'required_tests': required_tests,
        'overall_pct': overall_pct,
        'complete_athletes': complete_athletes,
        'total_athletes': total_athletes,
    }


def pathway_benchmarks(
    squads: Mapping[str, Squad],
    athletes: Mapping[str, Athlete],
    observations: Iterable[Result],
    series_key: tuple[str, str],
    confirmed: set[tuple[str, str]],
    direction: str = 'higher',
) -> list[dict]:
    """Summarize confirmed latest-per-athlete benchmarks across squads ordered by pathway_order."""
    if direction not in DIRECTIONS:
        raise ValueError(f'Unknown direction: expected one of {", ".join(DIRECTIONS)}.')
    if series_key not in confirmed:
        return []

    latest_by_athlete: dict[str, Result] = {}
    for row in observations:
        if row.series != series_key or row.athlete_id not in athletes:
            continue
        if _finite_float(row.value) is None:
            continue
        prev = latest_by_athlete.get(row.athlete_id)
        if prev is None or row.date >= prev.date:
            latest_by_athlete[row.athlete_id] = row

    values_by_squad: dict[str, list[float]] = {sid: [] for sid in squads}
    for aid, row in latest_by_athlete.items():
        squad_id = athletes[aid].squad_id
        if squad_id in values_by_squad:
            values_by_squad[squad_id].append(row.value)

    ordered_squads = sorted(squads.values(), key=lambda s: (s.pathway_order, s.name, s.squad_id))
    rows: list[dict] = []
    squad_values: list[list[float]] = []
    for squad in ordered_squads:
        vals = values_by_squad.get(squad.squad_id, [])
        if not vals:
            continue
        stats = describe(vals)
        q25: float | None = None
        q75: float | None = None
        if len(vals) >= 2:
            q1, _, q3 = quantiles(vals, n=4, method='inclusive')
            q25, q75 = q1, q3
        rows.append(
            {
                'squad_id': squad.squad_id,
                'squad': squad.name,
                'tier': squad.tier,
                'pathway_order': squad.pathway_order,
                'n': stats.n,
                'mean': stats.mean,
                'median': stats.median,
                'sd': stats.sd,
                'q25': q25,
                'q75': q75,
                'minimum': stats.minimum,
                'maximum': stats.maximum,
                'next_squad': None,
                'next_tier_median': None,
                'gap_to_next': None,
                'median_percentile_in_next': None,
                'direction': direction,
            }
        )
        squad_values.append(vals)

    for idx in range(len(rows) - 1):
        cur = rows[idx]
        nxt = rows[idx + 1]
        cur['next_squad'] = nxt['squad']
        cur['next_tier_median'] = nxt['median']
        if cur['median'] is not None and nxt['median'] is not None:
            cur['gap_to_next'] = nxt['median'] - cur['median']
            pct = percentile(cur['median'], squad_values[idx + 1])
            if pct is not None:
                cur['median_percentile_in_next'] = (100.0 - pct) if direction == 'lower' else pct

    return rows
