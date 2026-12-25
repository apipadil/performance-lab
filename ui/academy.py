"""Academy & Maturation Hub: PHV/%PAH, Bio-Banding/RAE, Testing Batteries, and Pathway Benchmarks."""
import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.academy import (
    ACADEMY_METHODOLOGY,
    battery_completion_matrix,
    growth_velocity_series,
    longitudinal_maturation_history,
    pathway_benchmarks,
    rae_distribution,
)
from core.catalog import Athlete, Squad, comparable
from core.data import Result, Workspace
from core.statistics import describe, latest_per_athlete, percentile
from ui.common import athlete_name, bar_figure, chart, hero, label, metrics, pretty, table

_NON_DIAGNOSTIC_CAVEAT = (
    'Descriptive monitoring only (typical somatic SEE ≈ ±0.5 yr; Khamis–Roche 90% bounds ≈ ±5.3 cm boys / ±4.3 cm girls). '
    'Growth-spurt flags and bio-bands do not predict injury or constitute medical diagnosis.'
)


def _guidance_box(title: str, body: str, variant: str = '', caveat: str = _NON_DIAGNOSTIC_CAVEAT) -> None:
    cls = f'lab-guidance lab-guidance--{variant}' if variant else 'lab-guidance'
    st.html(
        f'<div class="{cls}">'
        f'<div class="lab-guidance-title">{html.escape(title)}</div>'
        f'<div>{html.escape(body)}</div>'
        f'<div class="lab-guidance-caveat">{html.escape(caveat)}</div>'
        f'</div>'
    )


def _transparent_layout(fig: go.Figure) -> None:
    fig.update_layout(
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
    )


def _normalize_band(bio_band: str) -> str:
    if bio_band.startswith('Pre-PHV'):
        return 'Pre-PHV'
    if bio_band.startswith('Circa-PHV'):
        return 'Circa-PHV'
    if bio_band.startswith('Post-PHV'):
        return 'Post-PHV'
    return 'Not Estimated'


def _squad_athletes(w: Workspace, selected_squad: Squad | None, global_athletes: set[str]) -> list[Athlete]:
    pool = list(w.athletes.values())
    if selected_squad is not None:
        pool = [a for a in pool if a.squad_id == selected_squad.squad_id]
    if global_athletes:
        pool = [a for a in pool if a.athlete_id in global_athletes]
    return sorted(pool, key=lambda a: a.athlete_id)


def _render_growth_tab(
    w: Workspace,
    rows: list[Result],
    squad_athletes: list[Athlete],
    comparable_confirmed: set[tuple[str, str]],
) -> None:
    if not squad_athletes:
        st.info('No athletes in scope for this squad. Assign athletes in Athletes or clear sidebar filters.')
        return

    subject_id = st.selectbox(
        'Player',
        [a.athlete_id for a in squad_athletes],
        format_func=lambda aid: athlete_name(w, aid),
        key='acad_growth_athlete',
    )
    athlete = w.athletes[subject_id]
    athlete_obs = [r for r in rows if r.athlete_id == subject_id]
    has_unfiltered_height = any(
        r.athlete_id == subject_id and r.series == ('Height', 'cm') for r in w.rows.values()
    )
    has_filtered_height = any(r.series == ('Height', 'cm') for r in athlete_obs)

    missing_items: list[str] = []
    if athlete.dob is None:
        missing_items.append('date of birth (DOB)')
    if not athlete.sex:
        missing_items.append('biological sex')
    if not has_filtered_height and athlete.anthro_measured_date is None:
        missing_items.append('dated Height (cm) observations (or static anthro_measured_date)')

    if missing_items:
        _guidance_box(
            'Growth & maturation inputs unavailable',
            f'Missing for {subject_id}: {", ".join(missing_items)}. '
            'Missing maturation inputs are never fabricated or inferred from age-group labels.',
            variant='',
        )
        if has_unfiltered_height and not has_filtered_height:
            st.caption('Hint: Height (cm) observations exist in the workspace but are excluded by current sidebar category/test/date filters.')
        with st.expander('Growth & maturation methodology'):
            for line in ACADEMY_METHODOLOGY:
                st.write(line)
        return

    history = longitudinal_maturation_history(athlete, athlete_obs, comparable_confirmed)
    height_obs = [r for r in athlete_obs if r.series == ('Height', 'cm')]
    height_confirmed = ('Height', 'cm') in comparable_confirmed
    spurt_threshold = w.preferences.load_thresholds.growth_spurt_cm_yr
    velocities = growth_velocity_series(height_obs, confirmed=height_confirmed, spurt_threshold=spurt_threshold)

    if not history:
        st.info(
            f'No valid maturation estimate could be computed for {subject_id} '
            '(check chronological age range: Moore/Mirwald 8.0–18.0 yr; Khamis–Roche 4.0–17.5 yr with parental heights).'
        )
        with st.expander('Growth & maturation methodology'):
            for line in ACADEMY_METHODOLOGY:
                st.write(line)
        return

    latest = history[-1]
    peak_vel = max((v.cm_per_year for v in velocities), default=None)
    all_confirmed = all(p.protocol_confirmed for p in history)
    d = w.preferences.decimals
    metrics(
        [
            ('Chronological Age', f'{latest.chronological_age:.2f} yr'),
            ('Maturity Offset', f'{latest.maturity_offset:+.2f} yr' if latest.maturity_offset is not None else '—'),
            ('Est. APHV / %PAH', f'{latest.pah_pct:.1f}% PAH' if latest.pah_pct is not None else (f'{latest.aphv:.2f} yr' if latest.aphv is not None else '—')),
            ('Peak Growth Velocity', f'{peak_vel:.1f} cm/yr' if peak_vel is not None else '—'),
        ]
    )

    if not all_confirmed:
        if not height_confirmed:
            st.warning(
                'One or more anthropometric protocols (Height, Sitting Height, Body Mass) are unconfirmed or using a static profile fallback. '
                'Maturation trend lines and rapid-growth velocity alerts are disabled until dated protocols are confirmed in Settings.'
            )
        else:
            st.warning(
                'One or more anthropometric protocols (Sitting Height or Body Mass) are unconfirmed or using a static profile fallback. '
                'Maturation trend lines are disabled until all required dated protocols are confirmed in Settings.'
            )

    rapid_alerts = [v for v in velocities if v.rapid_growth_flag]
    if rapid_alerts:
        _guidance_box(
            f'Rapid growth phase flagged (≥ {spurt_threshold:.1f} cm/yr)',
            f'Latest band: {latest.bio_band}. Consider monitoring high-volume sprinting, jumping density, and coordination quality during periods of rapid longitudinal growth.',
            variant='warn',
        )
    elif latest.bio_band.startswith('Circa-PHV'):
        _guidance_box(
            f'Circa-PHV monitoring window ({latest.bio_band})',
            'Athlete is near peak height velocity; balance technical development with progressive tendon/hamstring loading and regular anthropometric re-checks.',
            variant='warn',
        )
    else:
        _guidance_box(
            f'Current maturation status: {latest.bio_band}',
            f'Estimated using {latest.method} as of {latest.obs_date.isoformat()}. Re-measure standing height, sitting height, and body mass every 8–12 weeks.',
            variant='ok',
        )

    table(
        pd.DataFrame(
            [
                {
                    'Date': p.obs_date.isoformat(),
                    'Age (yr)': round(p.chronological_age, 2),
                    'Method': p.method,
                    'Maturity Offset (yr)': round(p.maturity_offset, d) if p.maturity_offset is not None else None,
                    'APHV (yr)': round(p.aphv, d) if p.aphv is not None else None,
                    '%PAH': round(p.pah_pct, 1) if p.pah_pct is not None else None,
                    'Pred. Adult Ht (cm)': round(p.predicted_adult_height_cm, 1) if p.predicted_adult_height_cm is not None else None,
                    'Bio-Band': p.bio_band,
                    'SEE (yr)': round(p.see_years, 2) if p.see_years is not None else None,
                    'Status': 'Confirmed' if p.protocol_confirmed else 'Unconfirmed',
                }
                for p in history
            ]
        )
    )

    mo_pts = [p for p in history if p.maturity_offset is not None]
    if mo_pts:
        fig = go.Figure()
        fig.add_hrect(
            y0=-1.0,
            y1=1.0,
            fillcolor='rgba(219, 139, 39, 0.12)',
            line_width=0,
            annotation_text='Circa-PHV (−1.0 to +1.0 yr)',
            annotation_position='top left',
        )
        fig.add_hline(y=0.0, line_dash='dash', line_color='#db8b27', line_width=1.2)
        fig.add_trace(
            go.Scatter(
                x=[p.obs_date.isoformat() for p in mo_pts],
                y=[p.maturity_offset for p in mo_pts],
                mode='lines+markers' if all_confirmed else 'markers',
                name='Maturity Offset (yr)',
                line=dict(color='#397ff2', width=2.3),
                marker=dict(size=8, color='#397ff2'),
                customdata=[[p.method, p.bio_band, p.aphv] for p in mo_pts],
                hovertemplate=(
                    '%{x}<br>Maturity Offset: %{y:+.2f} yr<br>'
                    'Method: %{customdata[0]}<br>Band: %{customdata[1]}<extra></extra>'
                ),
            )
        )
        fig.update_yaxes(title_text='Years from PHV')
        fig.update_xaxes(type='date', title_text='Measurement date')
        _transparent_layout(fig)
        chart(fig, 'acad_mo_trajectory', 330)

    pah_pts = [p for p in history if p.pah_pct is not None]
    if pah_pts:
        pfig = go.Figure()
        pfig.add_hrect(
            y0=85.0,
            y1=95.0,
            fillcolor='rgba(219, 139, 39, 0.12)',
            line_width=0,
            annotation_text='Circa-PHV (85–95% PAH)',
            annotation_position='top left',
        )
        pfig.add_trace(
            go.Scatter(
                x=[p.obs_date.isoformat() for p in pah_pts],
                y=[p.pah_pct for p in pah_pts],
                mode='lines+markers' if all_confirmed else 'markers',
                name='% Predicted Adult Height',
                line=dict(color='#0b9c7a', width=2.3),
                marker=dict(size=8, color='#0b9c7a'),
                hovertemplate='%{x}<br>%PAH: %{y:.1f}%<extra></extra>',
            )
        )
        pfig.update_yaxes(title_text='% Predicted Adult Height')
        pfig.update_xaxes(type='date', title_text='Measurement date')
        _transparent_layout(pfig)
        chart(pfig, 'acad_pah_trajectory', 300)

    st.subheader('Growth velocity intervals (≥ 60 days)', anchor=False)
    if velocities:
        table(
            pd.DataFrame(
                [
                    {
                        'Start': v.start_date.isoformat(),
                        'End': v.end_date.isoformat(),
                        'Days': v.days,
                        'Δ Height (cm)': round(v.delta_cm, 2),
                        'Velocity (cm/yr)': round(v.cm_per_year, 2),
                        'Monitoring Flag': (
                            'Unconfirmed protocol'
                            if not v.protocol_confirmed
                            else (f'Rapid Growth (≥ {spurt_threshold:.1f} cm/yr)' if v.rapid_growth_flag else 'Normal')
                        ),
                    }
                    for v in velocities
                ]
            )
        )
        vfig = go.Figure(
            go.Bar(
                x=[f'{v.start_date.isoformat()} → {v.end_date.isoformat()}' for v in velocities],
                y=[v.cm_per_year for v in velocities],
                marker_color=['#db8b27' if v.rapid_growth_flag else '#397ff2' for v in velocities],
                hovertemplate='%{x}<br>Velocity: %{y:.2f} cm/yr<extra></extra>',
            )
        )
        vfig.add_hline(
            y=spurt_threshold,
            line_dash='dash',
            line_color='#d84a6d',
            line_width=1.2,
            annotation_text=f'Spurt review ({spurt_threshold:.1f} cm/yr)',
            annotation_position='top left',
        )
        vfig.update_yaxes(title_text='cm / year', rangemode='tozero')
        _transparent_layout(vfig)
        chart(vfig, 'acad_growth_velocity', 280)
    else:
        st.caption('At least two valid Height (cm) observations separated by ≥ 60 days are needed to calculate annualized growth velocity.')

    with st.expander('Growth & maturation methodology'):
        for line in ACADEMY_METHODOLOGY:
            st.write(line)


def _render_biobanding_rae_tab(
    w: Workspace,
    rows: list[Result],
    squad_athletes: list[Athlete],
    comparable_confirmed: set[tuple[str, str]],
) -> None:
    if not squad_athletes:
        st.info('No athletes in scope for this squad.')
        return

    rae = rae_distribution(squad_athletes)
    known_dob_n = sum(v for k, v in rae.items() if k != 'Unknown')
    q1_pct = f'{100.0 * rae["Q1"] / known_dob_n:.0f}%' if known_dob_n else '—'
    q4_pct = f'{100.0 * rae["Q4"] / known_dob_n:.0f}%' if known_dob_n else '—'

    latest_bands: dict[str, tuple[str, str, bool]] = {}
    for athlete in squad_athletes:
        hist = longitudinal_maturation_history(athlete, [r for r in rows if r.athlete_id == athlete.athlete_id], comparable_confirmed)
        if hist:
            latest_bands[athlete.athlete_id] = (_normalize_band(hist[-1].bio_band), hist[-1].method, hist[-1].protocol_confirmed)

    unconfirmed_band_ids = sorted(aid for aid, (_, _, ok) in latest_bands.items() if not ok)

    metrics(
        [
            ('Squad Size', str(len(squad_athletes))),
            ('Q1 Share (Jan–Mar)', q1_pct),
            ('Q4 Share (Oct–Dec)', q4_pct),
            ('Bio-Banded Athletes', str(len(latest_bands))),
        ]
    )

    if unconfirmed_band_ids:
        st.warning(
            f'Unconfirmed anthropometric protocol or static anthro_measured_date fallback for {len(unconfirmed_band_ids)} '
            f'athlete(s) ({", ".join(unconfirmed_band_ids[:6])}{"…" if len(unconfirmed_band_ids) > 6 else ""}). '
            'Their bio-band estimates are labeled Unconfirmed and excluded from pooled peer statistics until protocols are confirmed in Settings.'
        )

    c1, c2 = st.columns(2)
    with c1:
        st.subheader('Relative Age Effect (birth quarters)', anchor=False)
        rae_df = pd.DataFrame(list(rae.items()), columns=['Quarter', 'Athletes'])
        rfig = bar_figure(rae_df, x='Quarter', y='Athletes')
        _transparent_layout(rfig)
        chart(rfig, 'acad_rae_chart', 290)
        if rae.get('Unknown'):
            st.caption(f'{rae["Unknown"]} athlete(s) have no DOB recorded (never fabricated or assigned to a quarter).')
    with c2:
        st.subheader('Bio-band distribution', anchor=False)
        band_counts = {
            band: sum(1 for b, _, _ in latest_bands.values() if b == band)
            for band in ('Pre-PHV', 'Circa-PHV', 'Post-PHV')
        }
        not_est = len(squad_athletes) - len(latest_bands)
        if not_est:
            band_counts['Not Estimated'] = not_est
        bdf = pd.DataFrame(list(band_counts.items()), columns=['Bio-Band', 'Athletes'])
        bfig = bar_figure(bdf, x='Bio-Band', y='Athletes')
        _transparent_layout(bfig)
        chart(bfig, 'acad_bioband_chart', 290)
        if unconfirmed_band_ids:
            st.caption(f'Includes {len(unconfirmed_band_ids)} unconfirmed estimate(s) pending protocol confirmation.')

    st.subheader('Bio-banded peer benchmark (optional)', anchor=False)
    confirmed_series = sorted(
        {
            r.series
            for r in rows
            if r.series in comparable_confirmed and r.athlete_id in {a.athlete_id for a in squad_athletes}
        }
    )
    if not latest_bands:
        st.info('No athletes in this squad have bio-band estimates yet. Add DOB, sex, and dated Height (cm) observations to enable bio-banded peer comparisons.')
        return
    if not confirmed_series:
        st.info('No protocol-confirmed test observations exist in scope for this squad.')
        return

    chosen = st.selectbox('Confirmed test for bio-band comparison', confirmed_series, format_func=label, key='acad_bb_test')
    if not st.checkbox('Compare peers within the same bio-band (descriptive only)', value=False, key='acad_bb_confirm'):
        return

    test_rows = [r for r in rows if r.series == chosen and r.athlete_id in latest_bands]
    latest_test = latest_per_athlete(test_rows)
    by_band: dict[str, list[tuple[str, Result]]] = {}
    for aid, row in latest_test.items():
        band, _, _ = latest_bands[aid]
        by_band.setdefault(band, []).append((aid, row))

    d = w.preferences.decimals
    direction = w.catalog[chosen].direction
    out = []
    for band in ('Pre-PHV', 'Circa-PHV', 'Post-PHV'):
        members = by_band.get(band, [])
        for aid, row in sorted(members, key=lambda item: item[0]):
            _, method, band_ok = latest_bands[aid]
            peers = [other.value for oid, other in members if oid != aid and latest_bands[oid][2]]
            valid = band_ok and len(peers) >= w.preferences.minimum_cohort
            stats = describe(peers) if valid else None
            pct = percentile(row.value, peers) if valid else None
            if pct is not None and direction == 'lower':
                pct = 100.0 - pct
            out.append(
                {
                    'Athlete': athlete_name(w, aid),
                    'Bio-Band': band,
                    'Method': method,
                    'Maturation Status': 'Confirmed' if band_ok else 'Unconfirmed',
                    'Date': row.date.isoformat(),
                    f'Result ({chosen[1]})': round(row.value, d),
                    'Band Peers': len(peers) if band_ok else 0,
                    'Band Mean': round(stats.mean, d) if stats and stats.mean is not None else None,
                    'Band Median': round(stats.median, d) if stats and stats.median is not None else None,
                    'Within-Band Pct': round(pct, 1) if pct is not None else None,
                }
            )
    if out:
        table(pd.DataFrame(out))
        st.caption(
            f'Peer statistics include confirmed bio-band estimates only, exclude the focal athlete, and require ≥ {w.preferences.minimum_cohort} confirmed peers inside the same bio-band. '
            'Percentile reflects direction-adjusted standing (raw percentile for neutral tests; 0–100, descriptive only).'
        )


def _render_batteries_tab(
    w: Workspace,
    rows: list[Result],
    squad_athletes: list[Athlete],
    selected_squad: Squad | None,
) -> None:
    if not w.batteries:
        win_note = (
            f' Existing testing windows: {", ".join(win.name for win in w.windows.values())}.'
            if w.windows
            else ''
        )
        st.info(
            'No testing batteries are configured in this workspace. '
            'Create or load a club preset workspace (e.g., Football Academy & Elite) to track battery completion matrices.'
            + win_note
        )
        return
    if not squad_athletes:
        st.info('No athletes in scope for the selected squad.')
        return

    battery_ids = sorted(w.batteries, key=lambda bid: w.batteries[bid].name)
    default_bat_idx = 0
    if selected_squad is not None:
        for idx, bid in enumerate(battery_ids):
            if w.batteries[bid].squad_id == selected_squad.squad_id:
                default_bat_idx = idx
                break

    ordered_windows = sorted(w.windows.values(), key=lambda win: (win.start_date, win.name))
    win_options = ['__ALL__', *[win.window_id for win in ordered_windows]]

    c1, c2 = st.columns(2)
    bat_id = c1.selectbox(
        'Test battery',
        battery_ids,
        index=default_bat_idx,
        format_func=lambda bid: w.batteries[bid].name,
        key='acad_bat_select',
    )
    win_id = c2.selectbox(
        'Testing window',
        win_options,
        format_func=lambda wid: 'All dates (no window)' if wid == '__ALL__' else f'{w.windows[wid].name} ({w.windows[wid].start_date.isoformat()} – {w.windows[wid].end_date.isoformat()})',
        key='acad_win_select',
    )

    battery = w.batteries[bat_id]
    window = None if win_id == '__ALL__' else w.windows[win_id]
    matrix = battery_completion_matrix(squad_athletes, rows, battery, window)

    metrics(
        [
            ('Squad Completion', f'{matrix["overall_pct"]:.1f}%'),
            ('Complete Athletes', f'{matrix["complete_athletes"]} / {matrix["total_athletes"]}'),
            ('Required Tests', str(len(matrix['required_tests']))),
            ('Window', window.name if window else 'All dates'),
        ]
    )

    d = w.preferences.decimals
    col_names = {tkey: f'{tkey[0]} ({tkey[1]})' for tkey in matrix['required_tests']}
    data_rows = []
    for rec in matrix['rows']:
        row_out = {
            'Athlete': athlete_name(w, rec['athlete_id']),
            'Completion': f'{rec["completed"]}/{rec["required"]} ({rec["completion_pct"]:.0f}%)',
        }
        for tkey in matrix['required_tests']:
            val = rec['values'][tkey]
            row_out[col_names[tkey]] = pretty(val, d) if val is not None else 'Missing'
        data_rows.append(row_out)

    df = pd.DataFrame(data_rows)
    test_cols = set(col_names.values())

    def _style_matrix(_: pd.DataFrame) -> pd.DataFrame:
        styles = pd.DataFrame('', index=df.index, columns=df.columns)
        for col in test_cols:
            is_missing = df[col] == 'Missing'
            styles.loc[is_missing, col] = 'background-color: rgba(216, 74, 109, 0.18); font-weight: 600;'
            styles.loc[~is_missing, col] = 'background-color: rgba(11, 156, 122, 0.18);'
        return styles

    table(df.style.apply(_style_matrix, axis=None))
    st.caption('Each cell shows the athlete’s latest recorded result within the selected testing window (or Missing).')


def _render_pathway_tab(
    w: Workspace,
    rows: list[Result],
    comparable_confirmed: set[tuple[str, str]],
) -> None:
    if not w.squads:
        st.info('No squads are configured in this workspace. Add ordered squads (e.g., U-13 → First Team) in a club workspace to view pathway benchmarks.')
        return

    directional_confirmed = sorted(
        {
            r.series
            for r in rows
            if r.series in comparable_confirmed and w.catalog[r.series].direction != 'neutral'
        }
    )
    if not directional_confirmed:
        st.info('No confirmed directional test observations are available in scope. Confirm test protocols in Settings to enable pathway benchmarking.')
        return

    c1, c2 = st.columns((2, 1.5))
    selected_series = c1.selectbox(
        'Confirmed directional test',
        directional_confirmed,
        format_func=label,
        key='acad_pathway_test',
    )
    direction = w.catalog[selected_series].direction
    test_rows = [r for r in rows if r.series == selected_series and r.athlete_id in w.athletes]
    latest_athletes = latest_per_athlete(test_rows)
    focal_choice = c2.selectbox(
        'Overlay focal player (optional)',
        ['__NONE__', *sorted(latest_athletes, key=lambda aid: athlete_name(w, aid))],
        format_func=lambda aid: 'None' if aid == '__NONE__' else f'{athlete_name(w, aid)} ({w.squads[w.athletes[aid].squad_id].name if w.athletes[aid].squad_id in w.squads else "Unassigned"})',
        key='acad_pathway_focal',
    )

    benchmarks = pathway_benchmarks(
        w.squads,
        w.athletes,
        rows,
        selected_series,
        comparable_confirmed,
        direction=direction,
    )
    if not benchmarks:
        st.info('No squad-mapped observations found for the selected test.')
        return

    d = w.preferences.decimals
    unit = selected_series[1]
    dir_text = 'Higher is better' if direction == 'higher' else 'Lower is better'
    total_n = sum(b['n'] for b in benchmarks)
    top_med = benchmarks[-1]['median']
    metrics(
        [
            ('Squads Benchmarked', str(len(benchmarks))),
            ('Metric Direction', dir_text),
            ('Athletes Included', str(total_n)),
            (f'Top Tier ({benchmarks[-1]["squad"]})', f'{pretty(top_med, d)} {unit}'),
        ]
    )

    focal_rec = None if focal_choice == '__NONE__' else latest_athletes.get(focal_choice)
    focal_squad_id = w.athletes[focal_choice].squad_id if focal_rec is not None else None
    guidance_parts: list[str] = []
    if len(benchmarks) >= 2:
        low_b, top_b = benchmarks[0], benchmarks[-1]
        guidance_parts.append(
            f'Median progression from {low_b["squad"]} ({pretty(low_b["median"], d)} {unit}) '
            f'to {top_b["squad"]} ({pretty(top_b["median"], d)} {unit}) spans '
            f'{top_b["median"] - low_b["median"]:+.{d}f} {unit}.'
        )
    else:
        guidance_parts.append(
            f'Only {benchmarks[0]["squad"]} currently has observations for this test; cross-tier progression gaps require 2+ squads.'
        )

    if focal_rec is not None and focal_squad_id:
        matching_idx = next((i for i, b in enumerate(benchmarks) if b['squad_id'] == focal_squad_id), None)
        if matching_idx is not None and matching_idx < len(benchmarks) - 1:
            nxt = benchmarks[matching_idx + 1]
            diff = focal_rec.value - nxt['median']
            needed = nxt['median'] - focal_rec.value
            if abs(diff) < 1e-12:
                relation = f'matches {nxt["squad"]} median ({pretty(nxt["median"], d)} {unit})'
            elif direction == 'lower':
                if diff < 0:
                    relation = f'{abs(diff):.{d}f} {unit} faster than {nxt["squad"]} median ({pretty(nxt["median"], d)} {unit})'
                else:
                    relation = f'{abs(diff):.{d}f} {unit} slower than {nxt["squad"]} median ({pretty(nxt["median"], d)} {unit}; needs {needed:+.{d}f} {unit} to match)'
            else:
                if diff > 0:
                    relation = f'{abs(diff):.{d}f} {unit} above {nxt["squad"]} median ({pretty(nxt["median"], d)} {unit})'
                else:
                    relation = f'{abs(diff):.{d}f} {unit} below {nxt["squad"]} median ({pretty(nxt["median"], d)} {unit}; needs {needed:+.{d}f} {unit} to match)'
            guidance_parts.append(
                f'Focal athlete {focal_choice} ({pretty(focal_rec.value, d)} {unit}) is {relation}.'
            )
        elif matching_idx is not None:
            guidance_parts.append(f'Focal athlete {focal_choice} ({pretty(focal_rec.value, d)} {unit}) is in the top benchmarked squad ({benchmarks[matching_idx]["squad"]}).')

    _guidance_box(
        'Pathway benchmark takeaway',
        ' '.join(guidance_parts),
        variant='',
        caveat='Descriptive snapshot using one latest confirmed observation per athlete per squad. Cross-sectional tier gaps do not guarantee individual progression trajectories.',
    )

    fig = go.Figure()
    squad_names = [b['squad'] for b in benchmarks]
    for b in benchmarks:
        # Min-max whisker line
        fig.add_trace(
            go.Scatter(
                x=[b['squad'], b['squad']],
                y=[b['minimum'], b['maximum']],
                mode='lines',
                line=dict(color='rgba(117, 134, 166, 0.50)', width=2.0),
                showlegend=False,
                hoverinfo='skip',
            )
        )
        # IQR shaded bar (Q25-Q75)
        if b['q25'] is not None and b['q75'] is not None:
            fig.add_trace(
                go.Scatter(
                    x=[b['squad'], b['squad']],
                    y=[b['q25'], b['q75']],
                    mode='lines',
                    line=dict(color='rgba(57, 127, 242, 0.34)', width=14),
                    showlegend=False,
                    hoverinfo='skip',
                )
            )

    fig.add_trace(
        go.Scatter(
            x=squad_names,
            y=[b['median'] for b in benchmarks],
            mode='lines+markers',
            name='Squad Median (IQR bar, min–max whisker)',
            line=dict(color='#397ff2', width=2.4),
            marker=dict(size=10, color='#397ff2'),
            customdata=[
                [
                    b['n'],
                    pretty(b['q25'], d),
                    pretty(b['q75'], d),
                    b['next_squad'] or '—',
                    f'{b["gap_to_next"]:+.{d}f} {unit}' if b['gap_to_next'] is not None else '—',
                ]
                for b in benchmarks
            ],
            hovertemplate=(
                f'<b>%{{x}}</b><br>Median: %{{y:.{d}f}} {unit}<br>'
                'IQR: %{customdata[1]} – %{customdata[2]}<br>'
                'n = %{customdata[0]}<br>'
                'Gap to %{customdata[3]}: %{customdata[4]}<extra></extra>'
            ),
        )
    )

    if focal_rec is not None and focal_squad_id in {b['squad_id'] for b in benchmarks}:
        focal_squad_name = w.squads[focal_squad_id].name
        fig.add_trace(
            go.Scatter(
                x=[focal_squad_name],
                y=[focal_rec.value],
                mode='markers',
                name=f'Focal: {focal_choice}',
                marker=dict(symbol='diamond', size=13, color='#0b9c7a', line=dict(width=1.5, color='#ffffff')),
                hovertemplate=f'<b>{focal_choice}</b><br>%{{x}}: %{{y:.{d}f}} {unit}<extra></extra>',
            )
        )

    fig.update_xaxes(title_text='Pathway Squad', categoryorder='array', categoryarray=squad_names)
    fig.update_yaxes(title_text=f'{selected_series[0]} ({unit})')
    _transparent_layout(fig)
    chart(fig, 'acad_pathway_ladder', 390)

    table(
        pd.DataFrame(
            [
                {
                    'Squad': b['squad'],
                    'Tier': b['tier'],
                    'n': b['n'],
                    'Median': round(b['median'], d) if b['median'] is not None else None,
                    'IQR (Q25–Q75)': f'{pretty(b["q25"], d)} – {pretty(b["q75"], d)}' if b['q25'] is not None and b['q75'] is not None else '—',
                    'Mean': round(b['mean'], d) if b['mean'] is not None else None,
                    'SD': round(b['sd'], d) if b['sd'] is not None else None,
                    'Next Tier': b['next_squad'] or '—',
                    'Next Median': round(b['next_tier_median'], d) if b['next_tier_median'] is not None else None,
                    f'Gap to Next ({unit})': round(b['gap_to_next'], d) if b['gap_to_next'] is not None else None,
                    'Median Pct in Next': round(b['median_percentile_in_next'], 1) if b['median_percentile_in_next'] is not None else None,
                }
                for b in benchmarks
            ]
        )
    )


def academy_page(w: Workspace, rows: list[Result]) -> None:
    """Render the adaptive Academy / Elite Growth, Bio-Banding, Battery, and Pathway Hub."""
    hero(
        'Academy, maturation & pathway',
        'DEVELOPMENT HUB',
        'Longitudinal growth & somatic maturation, bio-banding/RAE, testing battery compliance, and pathway benchmarks.',
    )

    comparable_confirmed = {k for k, d in w.catalog.items() if comparable(d, w.confirmed)}
    ordered_squads = sorted(w.squads.values(), key=lambda s: (s.pathway_order, s.name, s.squad_id))
    global_athletes = set(st.session_state.get('global_athletes', []))

    selected_squad: Squad | None = None
    if ordered_squads:
        default_idx = next((i for i, s in enumerate(ordered_squads) if s.tier == 'Academy'), 0)
        squad_id = st.selectbox(
            'Active squad',
            [s.squad_id for s in ordered_squads],
            index=default_idx,
            format_func=lambda sid: f'{w.squads[sid].name} ({w.squads[sid].tier})',
            key='acad_squad_select',
        )
        selected_squad = w.squads[squad_id]
        if selected_squad.tier == 'Academy':
            st.html('<div class="lab-tier-banner">Academy Tier — Growth, Maturation &amp; Bio-Banding Active</div>')
        else:
            st.html('<div class="lab-tier-banner lab-tier-banner--elite">Elite / Senior Tier — Pathway &amp; Testing Batteries Primary; Maturation Optional</div>')
    else:
        st.info(
            'No squads are configured in this workspace. Create a Football Academy & Elite workspace in Data Management '
            'to enable adaptive Academy vs Elite tiers, testing batteries, and pathway benchmarks.'
        )

    sq_athletes = _squad_athletes(w, selected_squad, global_athletes)

    if selected_squad is not None and selected_squad.tier == 'Elite':
        tabs = st.tabs(
            [
                'Testing Batteries & Compliance',
                'Academy-to-Elite Pathway',
                'Growth & Maturation (Optional)',
                'Bio-Banding & RAE (Optional)',
            ]
        )
        with tabs[0]:
            _render_batteries_tab(w, rows, sq_athletes, selected_squad)
        with tabs[1]:
            _render_pathway_tab(w, rows, comparable_confirmed)
        with tabs[2]:
            _render_growth_tab(w, rows, sq_athletes, comparable_confirmed)
        with tabs[3]:
            _render_biobanding_rae_tab(w, rows, sq_athletes, comparable_confirmed)
    else:
        tabs = st.tabs(
            [
                'Growth & Maturation (PHV / %PAH)',
                'Bio-Banding & RAE (Q1–Q4)',
                'Testing Batteries & Compliance',
                'Academy-to-Elite Pathway',
            ]
        )
        with tabs[0]:
            _render_growth_tab(w, rows, sq_athletes, comparable_confirmed)
        with tabs[1]:
            _render_biobanding_rae_tab(w, rows, sq_athletes, comparable_confirmed)
        with tabs[2]:
            _render_batteries_tab(w, rows, sq_athletes, selected_squad)
        with tabs[3]:
            _render_pathway_tab(w, rows, comparable_confirmed)
