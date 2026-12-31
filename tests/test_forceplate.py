"""Unit tests for Countermovement Jump (CMJ) force-time curve analysis."""

from __future__ import annotations

import math
import pytest

from core.forceplate import (
    GRAVITY_MPS2,
    ForcePlateTrial,
    analyze_cmj,
    parse_forceplate_csv,
    summarize_cmj_trials,
)


def _synthetic_cmj(
    *,
    mass_kg: float = 75.0,
    target_v_to: float = 2.8,  # ~40.0 cm jump height
    fs: float = 1000.0,
    left_share: float = 0.5,
    quiet_s: float = 1.0,
) -> ForcePlateTrial:
    """Build a physically exact synthetic CMJ curve whose net impulse equals mass * target_v_to."""
    bw = mass_kg * GRAVITY_MPS2
    dt = 1.0 / fs
    totals: list[float] = []
    lefts: list[float] = []
    rights: list[float] = []

    def push(total_val: float, l_frac: float = 0.5) -> None:
        totals.append(total_val)
        lefts.append(total_val * l_frac)
        rights.append(total_val * (1.0 - l_frac))

    # 1. Quiet stance (slight deterministic 0.4 N ripple)
    for i in range(int(quiet_s * fs)):
        push(bw + 0.4 * math.sin(i * 0.2), 0.5)

    # 2. Unweighting phase (0.25 s): smooth sine dip -> negative impulse
    t_unw = 0.25
    n_unw = int(t_unw * fs)
    dip_amp = 0.45 * bw
    unw_impulse = 0.0
    for i in range(n_unw):
        frac = math.sin(math.pi * i / n_unw)
        net_f = -dip_amp * frac
        unw_impulse += net_f * dt
        push(bw + net_f, 0.5)

    # 3. Braking + Propulsive phase (0.40 s): half-sine positive net force scaled so net_impulse == mass * target_v_to
    t_push = 0.40
    n_push = int(t_push * fs)
    required_pos_impulse = (mass_kg * target_v_to) - unw_impulse
    unit_area = sum(math.sin(math.pi * i / n_push) * dt for i in range(n_push))
    push_amp = required_pos_impulse / unit_area
    for i in range(n_push):
        net_f = push_amp * math.sin(math.pi * i / n_push)
        push(bw + net_f, left_share)

    # 4. Flight phase matching exact kinematic flight time t_flight = 2 * target_v_to / g
    t_flight = (2.0 * target_v_to) / GRAVITY_MPS2
    for _ in range(int(round(t_flight * fs))):
        push(0.0, 0.5)

    # 5. Landing impact + recovery (0.30 s)
    for i in range(int(0.30 * fs)):
        push(bw * (2.2 if i < 60 else 1.0), 0.5)

    return ForcePlateTrial(
        sample_rate_hz=fs,
        total_force_n=tuple(totals),
        left_force_n=tuple(lefts),
        right_force_n=tuple(rights),
    )


def test_cmj_impulse_and_flight_height_match_physics():
    trial = _synthetic_cmj(mass_kg=75.0, target_v_to=2.8, fs=1000.0)
    res = analyze_cmj(trial)

    expected_cm = ((2.8 ** 2) / (2.0 * GRAVITY_MPS2)) * 100.0  # ~39.97 cm
    assert abs(res.body_mass_kg - 75.0) < 0.05
    assert abs(res.takeoff_velocity_mps - 2.8) < 0.03
    assert abs(res.jump_height_impulse_cm - expected_cm) < 0.8
    assert res.jump_height_flight_cm is not None
    assert abs(res.jump_height_flight_cm - expected_cm) < 0.5
    assert res.rsi_modified is not None and res.rsi_modified > 0.4
    assert res.peak_force_n > res.body_weight_n * 1.8
    assert res.relative_peak_force_n_per_kg > 18.0
    assert res.braking_impulse_ns > 0
    assert res.propulsive_impulse_ns > 0
    assert res.peak_rfd_n_per_s > 1000.0
    assert res.propulsive_asymmetry_pct == 0.0
    assert res.propulsive_dominant_side == 'Balanced'
    assert res.warnings == ()


def test_cmj_dual_plate_asymmetry_detects_side_and_percentage():
    # 55% Left / 45% Right => |55 - 45| / 55 = 18.18% Left dominant
    trial = _synthetic_cmj(mass_kg=80.0, target_v_to=2.6, left_share=0.55)
    res = analyze_cmj(trial)

    assert res.propulsive_dominant_side == 'Left'
    assert res.propulsive_asymmetry_pct is not None
    assert abs(res.propulsive_asymmetry_pct - 18.18) < 0.25


def test_parse_forceplate_csv_single_and_dual_plate():
    trial = _synthetic_cmj(mass_kg=70.0, target_v_to=2.5, fs=500.0, left_share=0.46)
    lines = ['time_s,left_n,right_n']
    for i, (lv, rv) in enumerate(zip(trial.left_force_n, trial.right_force_n)):
        lines.append(f'{i / 500.0:.6f},{lv:.3f},{rv:.3f}')
    parsed = parse_forceplate_csv('\n'.join(lines))

    assert abs(parsed.sample_rate_hz - 500.0) < 0.5
    res = analyze_cmj(parsed)
    assert res.propulsive_dominant_side == 'Right'
    assert abs(res.body_mass_kg - 70.0) < 0.05


def test_parse_and_analyze_reject_invalid_inputs():
    with pytest.raises(ValueError, match='empty'):
        parse_forceplate_csv('')
    with pytest.raises(ValueError, match='force_n'):
        parse_forceplate_csv('time_s,other\n0.0,100\n')
    with pytest.raises(ValueError, match='takeoff'):
        # Flat standing signal with no jump
        flat = ForcePlateTrial(sample_rate_hz=100.0, total_force_n=tuple([735.0] * 250))
        analyze_cmj(flat)


def test_summarize_cmj_trials_computes_mean_best_and_cv():
    t1 = analyze_cmj(_synthetic_cmj(target_v_to=2.6))
    t2 = analyze_cmj(_synthetic_cmj(target_v_to=2.8))
    summary = summarize_cmj_trials([t1, t2])

    assert summary['n'] == 2
    assert summary['best_cm'] == t2.jump_height_impulse_cm
    assert summary['mean_cm'] is not None and summary['cv_pct'] is not None and summary['cv_pct'] > 0
    assert summarize_cmj_trials([])['n'] == 0
