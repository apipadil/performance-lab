"""Countermovement Jump (CMJ) force-time curve analyzer (pure stdlib, zero extra deps).

Implements standard vertical force-time phase detection and impulse-momentum
calculations following Owen et al. (2014) and McMahon et al. (2018):
- Quiet-stance weighing window for body weight (N) and body mass (kg).
- Movement onset threshold at BW - 5 * SD_quiet (unweighting onset).
- Takeoff and landing detection using flight force threshold (default 10 N).
- Trapezoidal integration of net acceleration (F - BW) / m to compute takeoff
  velocity, impulse-momentum jump height (cm), flight-time jump height (cm),
  time to takeoff, RSI-modified, braking/propulsive impulse, peak force,
  relative peak force, peak RFD, and optional dual-plate L/R asymmetry (%).

Descriptive neuromuscular monitoring only; never medical or injury diagnosis.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from math import isfinite, sqrt
from statistics import mean, stdev
from typing import Sequence

GRAVITY_MPS2 = 9.80665

FORCEPLATE_METHODOLOGY = (
    'Quiet-stance body weight (BW) is estimated as the mean vertical force across the initial weighing window '
    '(default 1.0 s). Movement onset is detected when vertical force deviates by >= 5 x quiet-stance SD from BW '
    '(Owen et al., 2014; McMahon et al., 2018).',
    'Takeoff velocity is obtained via trapezoidal integration of net vertical acceleration (F(t) - BW) / m from '
    'movement onset to takeoff. Impulse-momentum jump height = v_takeoff^2 / (2g); flight-time jump height = '
    'g * t_flight^2 / 8 (cross-check).',
    'RSI-modified = jump height (m) / time to takeoff (s). Dual-plate asymmetry (%) = 100 * |L - R| / max(L, R) '
    'with dominant side reported explicitly. All outputs are descriptive kinetics, not medical diagnosis.',
)


@dataclass(frozen=True)
class ForcePlateTrial:
    sample_rate_hz: float
    total_force_n: tuple[float, ...]
    left_force_n: tuple[float, ...] | None = None
    right_force_n: tuple[float, ...] | None = None


@dataclass(frozen=True)
class CmjAnalysis:
    sample_rate_hz: float
    body_weight_n: float
    body_mass_kg: float
    quiet_sd_n: float
    onset_time_s: float
    takeoff_time_s: float
    landing_time_s: float | None
    time_to_takeoff_s: float
    flight_time_s: float | None
    takeoff_velocity_mps: float
    jump_height_impulse_cm: float
    jump_height_flight_cm: float | None
    rsi_modified: float | None
    peak_force_n: float
    relative_peak_force_n_per_kg: float
    net_impulse_ns: float
    braking_impulse_ns: float
    propulsive_impulse_ns: float
    peak_rfd_n_per_s: float
    propulsive_asymmetry_pct: float | None = None
    propulsive_dominant_side: str | None = None
    warnings: tuple[str, ...] = ()


def parse_forceplate_csv(
    csv_text: str,
    *,
    sample_rate_hz: float | None = None,
) -> ForcePlateTrial:
    """Parse vertical force-time CSV supporting single-plate or dual-plate headers.

    Accepted headers (case-insensitive):
    - Single plate: `time_s,force_n` (or `force_n` alone when `sample_rate_hz` is given)
    - Dual plate: `time_s,left_n,right_n` (optional `force_n`)
    """
    text = (csv_text or '').strip()
    if not text:
        raise ValueError('Force-plate CSV is empty.')

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError('Force-plate CSV has no header row.')

    norm_map = {h.strip().lower(): h for h in reader.fieldnames if h and h.strip()}
    time_col = norm_map.get('time_s') or norm_map.get('time')
    total_col = norm_map.get('force_n') or norm_map.get('fz_n') or norm_map.get('total_force_n')
    left_col = norm_map.get('left_n') or norm_map.get('left_force_n') or norm_map.get('fz_left_n')
    right_col = norm_map.get('right_n') or norm_map.get('right_force_n') or norm_map.get('fz_right_n')

    has_dual = bool(left_col and right_col)
    if not total_col and not has_dual:
        raise ValueError('CSV must include `force_n` or both `left_n` and `right_n` columns.')

    times: list[float] = []
    totals: list[float] = []
    lefts: list[float] = []
    rights: list[float] = []

    for row_idx, row in enumerate(reader, start=2):
        try:
            if time_col:
                t_val = float(row[time_col])
                if not isfinite(t_val):
                    raise ValueError('non-finite time')
                times.append(t_val)
            if has_dual:
                lv = float(row[left_col])
                rv = float(row[right_col])
                if not (isfinite(lv) and isfinite(rv)):
                    raise ValueError('non-finite left/right force')
                lefts.append(lv)
                rights.append(rv)
                tv = float(row[total_col]) if total_col and row.get(total_col, '').strip() else (lv + rv)
                if not isfinite(tv):
                    raise ValueError('non-finite total force')
                totals.append(tv)
            else:
                tv = float(row[total_col])
                if not isfinite(tv):
                    raise ValueError('non-finite force')
                totals.append(tv)
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError(f'Invalid numeric entry on CSV row {row_idx}: {exc}') from exc

    if len(totals) < 50:
        raise ValueError('Force-plate trial must contain at least 50 samples.')

    inferred_hz = sample_rate_hz
    if inferred_hz is None:
        if len(times) < 2:
            raise ValueError('Provide `time_s` column or explicit `sample_rate_hz`.')
        dts = [times[i] - times[i - 1] for i in range(1, len(times))]
        if any(dt <= 0 for dt in dts):
            raise ValueError('`time_s` column must be strictly increasing.')
        inferred_hz = 1.0 / mean(dts)

    if not isfinite(inferred_hz) or inferred_hz < 50.0 or inferred_hz > 10000.0:
        raise ValueError(f'Sample rate {inferred_hz} Hz is outside supported range (50–10000 Hz).')

    return ForcePlateTrial(
        sample_rate_hz=float(inferred_hz),
        total_force_n=tuple(totals),
        left_force_n=tuple(lefts) if has_dual else None,
        right_force_n=tuple(rights) if has_dual else None,
    )


def analyze_cmj(
    trial: ForcePlateTrial,
    *,
    quiet_window_s: float = 1.0,
    flight_threshold_n: float = 10.0,
    min_flight_s: float = 0.12,
    rfd_window_s: float = 0.05,
) -> CmjAnalysis:
    """Analyze a vertical Countermovement Jump force-time trial."""
    fs = trial.sample_rate_hz
    if not isfinite(fs) or fs < 50.0:
        raise ValueError('Sample rate must be >= 50 Hz.')

    forces = trial.total_force_n
    n = len(forces)
    quiet_n = int(round(quiet_window_s * fs))
    if quiet_n < 10 or n <= quiet_n + int(round(0.2 * fs)):
        raise ValueError('Trial is too short for the requested quiet-stance weighing window.')

    if any(not isfinite(x) for x in forces):
        raise ValueError('Force signal contains non-finite values.')

    dt = 1.0 / fs
    warnings: list[str] = []

    # 1. Quiet-stance body weight & stability check
    quiet_slice = forces[:quiet_n]
    bw_n = mean(quiet_slice)
    if bw_n <= 100.0:
        raise ValueError(f'Estimated body weight ({bw_n:.1f} N) is implausibly low.')
    quiet_sd = stdev(quiet_slice)
    if quiet_sd > 0.03 * bw_n:
        warnings.append(f'High quiet-stance variability (SD={quiet_sd:.1f} N); check weighing stillness.')
    mass_kg = bw_n / GRAVITY_MPS2

    # 2. Takeoff & landing detection (first sustained flight segment < flight_threshold_n)
    min_flight_samples = max(3, int(round(min_flight_s * fs)))
    takeoff_idx: int | None = None
    landing_idx: int | None = None

    idx = quiet_n
    while idx < n:
        if forces[idx] < flight_threshold_n:
            run_start = idx
            while idx < n and forces[idx] < flight_threshold_n:
                idx += 1
            if (idx - run_start) >= min_flight_samples:
                takeoff_idx = run_start
                landing_idx = idx if idx < n else None
                break
        else:
            idx += 1

    if takeoff_idx is None:
        raise ValueError('No valid takeoff/flight phase detected below flight threshold.')

    # 3. Movement onset: first sustained drop below BW - max(5 * quiet_sd, 15 N) after quiet window
    onset_thresh = bw_n - max(5.0 * quiet_sd, 15.0)
    onset_idx: int | None = None
    # Search from end of quiet window (or allow onset slightly inside tail if weighing was shorter)
    search_start = max(1, quiet_n - int(round(0.05 * fs)))
    for i in range(search_start, takeoff_idx):
        if forces[i] <= onset_thresh:
            # Backtrack ~30 ms to capture the start of unloading per Owen et al. (2014)
            onset_idx = max(0, i - int(round(0.03 * fs)))
            break

    if onset_idx is None or onset_idx >= takeoff_idx - 5:
        raise ValueError('Could not detect countermovement unweighting onset before takeoff.')

    # 4. Trapezoidal integration of net acceleration from onset to takeoff
    vel = 0.0
    velocities = [0.0]
    net_impulse = 0.0
    braking_impulse = 0.0
    propulsive_impulse = 0.0
    min_vel_idx = onset_idx
    min_vel = 0.0

    for i in range(onset_idx + 1, takeoff_idx + 1):
        net_f_prev = forces[i - 1] - bw_n
        net_f_curr = forces[i] - bw_n
        seg_imp = 0.5 * (net_f_prev + net_f_curr) * dt
        net_impulse += seg_imp
        vel += seg_imp / mass_kg
        velocities.append(vel)
        if vel < min_vel:
            min_vel = vel
            min_vel_idx = i

    takeoff_vel = velocities[-1]
    if takeoff_vel <= 0.1:
        raise ValueError(f'Computed takeoff velocity ({takeoff_vel:.3f} m/s) is non-positive; verify weighing baseline.')

    # Separate braking (from min_vel_idx where velocity is negative -> 0) and propulsive (velocity >= 0 -> takeoff)
    zero_cross_idx = takeoff_idx
    for offset in range(min_vel_idx - onset_idx, len(velocities)):
        if velocities[offset] >= 0.0:
            zero_cross_idx = onset_idx + offset
            break

    for i in range(min_vel_idx + 1, zero_cross_idx + 1):
        net_f = 0.5 * ((forces[i - 1] - bw_n) + (forces[i] - bw_n))
        if net_f > 0:
            braking_impulse += net_f * dt

    for i in range(zero_cross_idx + 1, takeoff_idx + 1):
        net_f = 0.5 * ((forces[i - 1] - bw_n) + (forces[i] - bw_n))
        propulsive_impulse += net_f * dt

    # 5. Jump height (Impulse-Momentum & Flight-Time), RSI-modified, Peak Force, Peak RFD
    jh_imp_m = (takeoff_vel ** 2) / (2.0 * GRAVITY_MPS2)
    jh_imp_cm = jh_imp_m * 100.0
    ttt_s = (takeoff_idx - onset_idx) * dt
    rsi_mod = (jh_imp_m / ttt_s) if ttt_s > 0 else None

    flight_s: float | None = None
    jh_ft_cm: float | None = None
    if landing_idx is not None:
        flight_s = (landing_idx - takeoff_idx) * dt
        jh_ft_cm = (GRAVITY_MPS2 * (flight_s ** 2) / 8.0) * 100.0
        if abs(jh_imp_cm - jh_ft_cm) > 6.0:
            warnings.append(
                f'Impulse-momentum ({jh_imp_cm:.1f} cm) and flight-time ({jh_ft_cm:.1f} cm) heights diverge by >6 cm; '
                'check landing posture or quiet-stance calibration.'
            )

    active_forces = forces[onset_idx:takeoff_idx + 1]
    peak_force_n = max(active_forces)
    rel_peak_force = peak_force_n / mass_kg

    # Sliding-window peak RFD across active contraction (default 50 ms window)
    w_samples = max(1, int(round(rfd_window_s * fs)))
    peak_rfd = 0.0
    for i in range(onset_idx, takeoff_idx - w_samples + 1):
        rfd = (forces[i + w_samples] - forces[i]) / (w_samples * dt)
        if rfd > peak_rfd:
            peak_rfd = rfd

    # 6. Dual-plate propulsive impulse asymmetry (when left & right channels exist)
    asym_pct: float | None = None
    dom_side: str | None = None
    if trial.left_force_n is not None and trial.right_force_n is not None:
        l_imp = 0.0
        r_imp = 0.0
        for i in range(zero_cross_idx + 1, takeoff_idx + 1):
            l_imp += 0.5 * (trial.left_force_n[i - 1] + trial.left_force_n[i]) * dt
            r_imp += 0.5 * (trial.right_force_n[i - 1] + trial.right_force_n[i]) * dt
        denom = max(l_imp, r_imp)
        if denom > 0:
            asym_pct = 100.0 * abs(l_imp - r_imp) / denom
            if abs(l_imp - r_imp) < 1e-9:
                dom_side = 'Balanced'
            else:
                dom_side = 'Left' if l_imp > r_imp else 'Right'

    return CmjAnalysis(
        sample_rate_hz=fs,
        body_weight_n=round(bw_n, 2),
        body_mass_kg=round(mass_kg, 2),
        quiet_sd_n=round(quiet_sd, 3),
        onset_time_s=round(onset_idx * dt, 4),
        takeoff_time_s=round(takeoff_idx * dt, 4),
        landing_time_s=round(landing_idx * dt, 4) if landing_idx is not None else None,
        time_to_takeoff_s=round(ttt_s, 4),
        flight_time_s=round(flight_s, 4) if flight_s is not None else None,
        takeoff_velocity_mps=round(takeoff_vel, 4),
        jump_height_impulse_cm=round(jh_imp_cm, 2),
        jump_height_flight_cm=round(jh_ft_cm, 2) if jh_ft_cm is not None else None,
        rsi_modified=round(rsi_mod, 3) if rsi_mod is not None else None,
        peak_force_n=round(peak_force_n, 2),
        relative_peak_force_n_per_kg=round(rel_peak_force, 2),
        net_impulse_ns=round(net_impulse, 2),
        braking_impulse_ns=round(braking_impulse, 2),
        propulsive_impulse_ns=round(propulsive_impulse, 2),
        peak_rfd_n_per_s=round(peak_rfd, 1),
        propulsive_asymmetry_pct=round(asym_pct, 2) if asym_pct is not None else None,
        propulsive_dominant_side=dom_side,
        warnings=tuple(warnings),
    )


def summarize_cmj_trials(trials: Sequence[CmjAnalysis]) -> dict[str, float | int | None]:
    """Summarize multi-trial CMJ session (mean, best, and CV% of impulse jump height)."""
    if not trials:
        return {'n': 0, 'mean_cm': None, 'best_cm': None, 'cv_pct': None, 'mean_rsi_mod': None}
    heights = [t.jump_height_impulse_cm for t in trials]
    rsis = [t.rsi_modified for t in trials if t.rsi_modified is not None]
    avg_h = mean(heights)
    cv = (100.0 * stdev(heights) / avg_h) if len(heights) >= 2 and avg_h > 0 else None
    return {
        'n': len(trials),
        'mean_cm': round(avg_h, 2),
        'best_cm': round(max(heights), 2),
        'cv_pct': round(cv, 2) if cv is not None else None,
        'mean_rsi_mod': round(mean(rsis), 3) if rsis else None,
    }
