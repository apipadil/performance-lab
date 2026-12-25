"""Load, ACWR, Wellness, Bilateral Asymmetry, and Availability / Injury Hub."""
from dataclasses import replace
from datetime import date
import html

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from core.catalog import (
    AVAILABILITY_STATUSES,
    BODY_REGIONS,
    BORG_RPE_SCALE,
    INJURY_MECHANISMS,
    INJURY_SIDES,
    LoadThresholds,
    comparable,
)
from core.data import AvailabilityEntry, InjuryEpisode, Result, Workspace
from core.workload import (
    WELLNESS_SUBSCALES,
    WORKLOAD_METHODOLOGY,
    WorkloadSummary,
    active_workload_review_reasons,
    bilateral_asymmetry_series,
    compute_wellness_zscores,
    compute_workload_series,
    flagged_athlete_ids,
    injury_summary,
    squad_availability_summary,
)
from ui.common import COLORS, athlete_name, bar_figure, chart, hero, metrics, persist_if_local, pretty, table

_LOAD_METRIC_OPTIONS: dict[str, tuple[str, str]] = {
    'srpe_au': ('sRPE (AU)', 'AU'),
    'total_distance_m': ('Total Distance (m)', 'm'),
    'hsr_distance_m': ('HSR Distance (m)', 'm'),
    'sprint_distance_m': ('Sprint Distance (m)', 'm'),
}
_SUBSCALE_LABELS: dict[str, str] = {
    'sleep_quality': 'Sleep Quality',
    'fatigue': 'Fatigue',
    'soreness': 'Soreness',
    'stress': 'Stress',
    'mood': 'Mood',
}
_DESCRIPTIVE_CAVEAT = (
    'Descriptive monitoring only — ACWR ratios, monotony, wellness z-scores, and asymmetries '
    'do not predict injury, establish causality, or constitute medical diagnosis.'
)
_REAL_SAMPLE_INJURY_NOTE = (
    'Public sample note (SoccerMon CC BY 4.0): injury entries reflect self-reported pain/injury '
    'complaints without clinical diagnoses, Return-to-Training (RTT), or Return-to-Play (RTP) '
    'clearance dates. Elapsed days reflect days since report, not confirmed clinical time-loss.'
)


def _guidance_box(title: str, body: str, variant: str = '', caveat: str = _DESCRIPTIVE_CAVEAT) -> None:
    cls = f'lab-guidance lab-guidance--{variant}' if variant else 'lab-guidance'
    st.html(
        f'<div class="{cls}">'
        f'<div class="lab-guidance-title">{html.escape(title)}</div>'
        f'<div>{html.escape(body)}</div>'
        f'<div class="lab-guidance-caveat">{html.escape(caveat)}</div>'
        f'</div>'
    )


def _status_legend(cfg: LoadThresholds) -> None:
    st.html(
        '<div class="lab-badges">'
        f'<span class="lab-badge lab-badge--ok">Balanced ({cfg.acwr_low:.2f}–{cfg.acwr_elevated:.2f})</span>'
        f'<span class="lab-badge lab-badge--warn">Elevated ({cfg.acwr_elevated:.2f}–{cfg.acwr_high:.2f})</span>'
        f'<span class="lab-badge lab-badge--alert">Acute Spike (&gt;{cfg.acwr_high:.2f})</span>'
        f'<span class="lab-badge lab-badge--low">Under-Loaded (&lt;{cfg.acwr_low:.2f})</span>'
        '<span class="lab-badge">Warm-up (&lt;28d)</span>'
        '<span class="lab-badge">Inactive (&gt;42d)</span>'
        '</div>'
    )


def _transparent_layout(fig: go.Figure) -> None:
    fig.update_layout(
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
    )


def _safe_note_input(raw: str) -> str:
    text = raw.strip()
    if not text:
        return ''
    if (
        len(text) > 500
        or text[0] in '=+-@'
        or any(ch in text for ch in '<>')
        or any(not (ch.isprintable() or ch in '\n\r\t') for ch in text)
    ):
        raise ValueError('Avoid formula prefixes (=, +, -, @), angle brackets, and control characters in notes.')
    return text


def _squad_label(w: Workspace, athlete_id: str) -> str:
    athlete = w.athletes.get(athlete_id)
    if athlete is None:
        return 'Unassigned'
    if athlete.squad_id and athlete.squad_id in w.squads:
        return w.squads[athlete.squad_id].name
    return athlete.team or 'Unassigned'


def _monitoring_dates(w: Workspace) -> list[date]:
    dates: list[date] = []
    dates.extend(e.obs_date for e in w.load_entries.values())
    dates.extend(e.obs_date for e in w.wellness_entries.values())
    dates.extend(e.obs_date for e in w.availability_entries.values())
    for ep in w.injury_episodes.values():
        dates.append(ep.onset_date)
        if ep.rtt_date is not None:
            dates.append(ep.rtt_date)
        if ep.rtp_date is not None:
            dates.append(ep.rtp_date)
    return dates


def _has_open_episode(episodes: list[InjuryEpisode], athlete_id: str, as_of: date) -> bool:
    for ep in episodes:
        if ep.athlete_id != athlete_id or ep.onset_date > as_of:
            continue
        if ep.rtp_date is None or as_of < ep.rtp_date:
            return True
    return False


def _workload_status(summary: WorkloadSummary, cfg: LoadThresholds) -> tuple[str, str]:
    if summary.latest is None:
        return 'No Data', '#7586a6'
    if summary.inactive_over_42d:
        return 'Inactive (>42d)', '#7586a6'
    pt = summary.latest
    if pt.missing_metric:
        return 'Missing Metric', '#db8b27'
    if pt.warm_up:
        return 'Warm-up (<28d)', '#7586a6'
    if pt.ewma_acwr is None:
        return 'No Load Baseline', '#7586a6'
    if pt.ewma_acwr > cfg.acwr_high:
        return f'Acute Spike (>{cfg.acwr_high:.2f})', '#d84a6d'
    if pt.ewma_acwr > cfg.acwr_elevated:
        return f'Elevated ({cfg.acwr_elevated:.2f}–{cfg.acwr_high:.2f})', '#db8b27'
    if pt.ewma_acwr < cfg.acwr_low:
        return f'Under-Loaded (<{cfg.acwr_low:.2f})', '#15a2b6'
    return f'Balanced ({cfg.acwr_low:.2f}–{cfg.acwr_elevated:.2f})', '#0b9c7a'


def _format_avail_label(status: str, source: str) -> str:
    if status == 'Available' and source == 'assumed':
        return 'Available (assumed)'
    return status


def _next_episode_id(existing: dict[str, InjuryEpisode]) -> str:
    idx = 1
    while f'INJ-{idx:03d}' in existing:
        idx += 1
    return f'INJ-{idx:03d}'


def _render_squad_acwr(
    w: Workspace,
    summaries: dict[str, WorkloadSummary],
    avail_summary: dict,
    open_injuries: int,
    metric_label: str,
    metric_unit: str,
    cfg: LoadThresholds,
    as_of: date,
) -> None:
    d = w.preferences.decimals
    avail_map = {r.athlete_id: r for r in avail_summary['rows']}

    spike_ids: list[str] = []
    elevated_ids: list[str] = []
    under_ids: list[str] = []
    ramp_ids: list[str] = []
    monotony_ids: list[str] = []
    flagged_ids = flagged_athlete_ids(summaries, cfg)
    warmup_count = 0
    inactive_count = 0
    missing_day_athletes = 0
    weekly_loads: list[float] = []

    table_rows: list[dict] = []
    bar_rows: list[dict] = []

    for aid, summary in summaries.items():
        pt = summary.latest
        status_text, color = _workload_status(summary, cfg)
        avail_rec = avail_map.get(aid)
        avail_text = _format_avail_label(avail_rec.status, avail_rec.source) if avail_rec else '—'
        if summary.missing_metric_days > 0:
            missing_day_athletes += 1
        flags = list(pt.flags) if pt is not None else []
        if pt is not None:
            if pt.warm_up:
                warmup_count += 1
            if summary.inactive_over_42d:
                inactive_count += 1
            if pt.weekly_load is not None:
                weekly_loads.append(pt.weekly_load)
            reasons = active_workload_review_reasons(summary, cfg)
            if 'acwr_high' in reasons:
                spike_ids.append(aid)
            elif 'acwr_elevated' in reasons:
                elevated_ids.append(aid)
            elif 'acwr_low' in reasons:
                under_ids.append(aid)
            if 'wow_ramp' in reasons:
                ramp_ids.append(aid)
            if 'monotony_high' in reasons:
                monotony_ids.append(aid)
            if pt.ewma_acwr is not None:
                bar_rows.append(
                    {
                        'athlete_id': athlete_name(w, aid),
                        'squad': _squad_label(w, aid),
                        'ewma_acwr': pt.ewma_acwr,
                        'uncoupled_acwr': pt.uncoupled_acwr,
                        'weekly_load': pt.weekly_load,
                        'ewma_chronic': pt.ewma_chronic,
                        'status': status_text,
                        'color': color,
                    }
                )
        flag_parts = list(flags)
        if summary.missing_metric_days > 0:
            flag_parts.append(f'{summary.missing_metric_days} missing-metric day(s)')
        table_rows.append(
            {
                'Athlete': athlete_name(w, aid),
                'Squad': _squad_label(w, aid),
                'Status': status_text,
                'Availability': avail_text,
                f'7d Load ({metric_unit})': round(pt.weekly_load, 1) if pt and pt.weekly_load is not None else None,
                f'28d Chronic ({metric_unit}/d)': round(pt.ewma_chronic, 1) if pt and pt.ewma_chronic is not None else None,
                'EWMA ACWR': round(pt.ewma_acwr, d) if pt and pt.ewma_acwr is not None else None,
                'Uncoupled ACWR': round(pt.uncoupled_acwr, d) if pt and pt.uncoupled_acwr is not None else None,
                'WoW %': round(pt.wow_delta_pct, 1) if pt and pt.wow_delta_pct is not None else None,
                'Monotony': round(pt.monotony, d) if pt and pt.monotony is not None else None,
                'Review Flags': '; '.join(flag_parts) if flag_parts else '—',
            }
        )

    avail_pct = avail_summary['availability_pct']
    avg_7d = (sum(weekly_loads) / len(weekly_loads)) if weekly_loads else None
    inj_kpi_label = 'Open Complaints' if w.mode == 'real_sample' else 'Active Injuries'
    metrics(
        [
            ('Squad Availability', f'{avail_pct:.1f}%' if avail_pct is not None else '—'),
            ('Athletes Flagged', str(len(flagged_ids))),
            (inj_kpi_label, str(open_injuries)),
            ('Avg 7d Load', f'{avg_7d:,.0f} {metric_unit}' if avg_7d is not None else '—'),
        ]
    )

    if not summaries:
        st.info('No daily training load entries found for the selected squad and metric. Import a Load CSV in Data Management to populate ACWR monitoring.')
        _guidance_box(
            'Ready for daily load tracking',
            'Once daily sessions are imported, this panel summarizes acute/chronic workload ratios, weekly ramps, and monotony across your squad.',
            variant='',
        )
    else:
        pieces: list[str] = []
        variant = 'ok'
        if spike_ids:
            variant = 'alert'
            pieces.append(
                f'{len(spike_ids)} athlete(s) show acute workload spikes (>{cfg.acwr_high:.2f} EWMA ACWR) — '
                'review session volume and check wellness baselines before high-intensity or full-contact work.'
            )
        if elevated_ids:
            if variant == 'ok':
                variant = 'warn'
            pieces.append(f'{len(elevated_ids)} athlete(s) sit in the elevated zone ({cfg.acwr_elevated:.2f}–{cfg.acwr_high:.2f}).')
        if under_ids:
            if variant == 'ok':
                variant = 'warn'
            pieces.append(f'{len(under_ids)} athlete(s) are under-loaded (<{cfg.acwr_low:.2f}) relative to chronic load.')
        if ramp_ids:
            if variant == 'ok':
                variant = 'warn'
            pieces.append(f'{len(ramp_ids)} athlete(s) show rapid week-over-week load ramps (>{cfg.wow_ramp_pct:g}%).')
        if monotony_ids:
            if variant == 'ok':
                variant = 'warn'
            pieces.append(f'{len(monotony_ids)} athlete(s) exceed the monotony review threshold (>{cfg.monotony_high:.1f}).')
        if not pieces:
            pieces.append(f'No active ACWR or monotony flags among post-warm-up athletes as of {as_of.isoformat()}.')
        notes_tail: list[str] = []
        if warmup_count:
            notes_tail.append(f'{warmup_count} in warm-up (<28d; threshold flags suppressed)')
        if inactive_count:
            notes_tail.append(f'{inactive_count} inactive (>42d)')
        if missing_day_athletes:
            notes_tail.append(f'{missing_day_athletes} with missing-metric session day(s)')
        if notes_tail:
            pieces.append('Context: ' + '; '.join(notes_tail) + '.')
        title = 'Coach review priorities' if variant in ('alert', 'warn') else 'Squad load status: steady'
        _guidance_box(title, ' '.join(pieces), variant=variant)

    _status_legend(cfg)

    if w.mode == 'real_sample':
        st.caption(
            f'As of {as_of.isoformat()} · Availability counts reflect {avail_summary["available"]}/{avail_summary["roster"]} '
            f'athletes in scope ({avail_summary["explicit_available"]} explicit, {avail_summary["assumed_available"]} assumed). '
            'SkillCorner open-data players have seasonal tracking aggregates only and no daily load logs.'
        )

    if table_rows:
        table(pd.DataFrame(table_rows))

    if bar_rows:
        bdf = pd.DataFrame(bar_rows).sort_values('ewma_acwr', ascending=True)
        fig = go.Figure()
        fig.add_trace(
            go.Bar(
                x=bdf['ewma_acwr'],
                y=bdf['athlete_id'],
                orientation='h',
                marker_color=bdf['color'],
                customdata=list(
                    zip(
                        bdf['squad'],
                        bdf['status'],
                        [pretty(v, d) if pd.notna(v) else '—' for v in bdf['uncoupled_acwr']],
                        [f'{v:,.0f}' if pd.notna(v) else '—' for v in bdf['weekly_load']],
                        [f'{v:,.1f}' if pd.notna(v) else '—' for v in bdf['ewma_chronic']],
                    )
                ),
                hovertemplate=(
                    '<b>%{y}</b> (%{customdata[0]})<br>'
                    'EWMA ACWR: %{x:.2f}<br>'
                    'Uncoupled ACWR: %{customdata[2]}<br>'
                    f'7d Load: %{{customdata[3]}} {metric_unit}<br>'
                    f'28d Chronic: %{{customdata[4]}} {metric_unit}/d<br>'
                    'Status: %{customdata[1]}<extra></extra>'
                ),
            )
        )
        for val, color, text in (
            (cfg.acwr_low, '#15a2b6', f'{cfg.acwr_low:.2f}'),
            (cfg.acwr_elevated, '#db8b27', f'{cfg.acwr_elevated:.2f}'),
            (cfg.acwr_high, '#d84a6d', f'{cfg.acwr_high:.2f}'),
        ):
            fig.add_shape(
                type='line',
                xref='x',
                yref='paper',
                x0=val,
                x1=val,
                y0=0,
                y1=1,
                line=dict(color=color, width=1.4, dash='dash'),
            )
            fig.add_annotation(
                x=val,
                y=1.03,
                xref='x',
                yref='paper',
                text=text,
                showarrow=False,
                font=dict(size=11, color=color),
            )
        fig.update_xaxes(title_text=f'EWMA ACWR — {metric_label}', rangemode='tozero')
        fig.update_yaxes(title_text='')
        _transparent_layout(fig)
        chart(fig, 'wl_squad_acwr_bar', max(280, min(560, 110 + 26 * len(bdf))))

    with st.expander('Workload & monitoring methodology'):
        for line in WORKLOAD_METHODOLOGY:
            st.write(line)


def _render_individual_timeline(
    w: Workspace,
    athlete_ids: list[str],
    summaries: dict[str, WorkloadSummary],
    metric_label: str,
    metric_unit: str,
    cfg: LoadThresholds,
    as_of: date,
) -> None:
    if not athlete_ids:
        st.info('No athletes in scope.')
        return
    ordered_ids = sorted(athlete_ids, key=lambda aid: (aid not in summaries, athlete_name(w, aid)))
    subject = st.selectbox('Player', ordered_ids, format_func=lambda aid: athlete_name(w, aid), key='wl_indiv_athlete')
    summary = summaries.get(subject)
    if summary is None or not summary.series:
        st.info(f'No daily load entries found for {subject} on or before {as_of.isoformat()} ({metric_label}).')
        return

    d = w.preferences.decimals
    pt = summary.latest
    status_text, _ = _workload_status(summary, cfg)
    mon_strain = (
        f'{pretty(pt.monotony, d)} / {pt.strain:,.0f}'
        if pt and pt.monotony is not None and pt.strain is not None
        else '—'
    )
    metrics(
        [
            ('EWMA ACWR', pretty(pt.ewma_acwr, d) if pt else '—'),
            ('Uncoupled ACWR', pretty(pt.uncoupled_acwr, d) if pt else '—'),
            ('Chronic Load (28d)', f'{pt.ewma_chronic:,.1f} {metric_unit}/d' if pt and pt.ewma_chronic is not None else '—'),
            ('Monotony / Strain', mon_strain),
            ('Missing-Metric Days', str(summary.missing_metric_days)),
        ]
    )
    st.caption(
        f'Status: {status_text} · Squad: {_squad_label(w, subject)} · '
        f'Series: {summary.series[0].obs_date.isoformat()} to {summary.series[-1].obs_date.isoformat()} '
        f'({len(summary.series)} calendar days). {_DESCRIPTIVE_CAVEAT}'
    )

    dates = [p.obs_date.isoformat() for p in summary.series]
    daily = [p.daily_load for p in summary.series]
    acute = [p.ewma_acute for p in summary.series]
    chronic = [p.ewma_chronic for p in summary.series]
    ewma_acwr = [p.ewma_acwr for p in summary.series]
    uncoupled = [p.uncoupled_acwr for p in summary.series]
    missing_dates = [p.obs_date.isoformat() for p in summary.series if p.missing_metric]

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.11,
        row_heights=[0.57, 0.43],
        subplot_titles=(f'Daily Load & EWMA ({metric_label})', 'Acute : Chronic Workload Ratio (ACWR)'),
    )
    fig.add_trace(
        go.Bar(
            x=dates,
            y=daily,
            name=f'Daily {metric_unit}',
            marker_color='rgba(57, 127, 242, 0.38)',
            hovertemplate=f'%{{x}}<br>Daily: %{{y:,.1f}} {metric_unit}<extra></extra>',
        ),
        row=1,
        col=1,
    )
    if missing_dates:
        fig.add_trace(
            go.Scatter(
                x=missing_dates,
                y=[0.0] * len(missing_dates),
                mode='markers',
                name='Missing metric day',
                marker=dict(symbol='diamond', size=7, color='#db8b27'),
                hovertemplate='%{x}<br>Session logged without selected metric<extra></extra>',
            ),
            row=1,
            col=1,
        )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=acute,
            mode='lines',
            name='Acute 7d EWMA',
            line=dict(color='#397ff2', width=2.2),
            hovertemplate=f'%{{x}}<br>Acute 7d: %{{y:,.1f}} {metric_unit}/d<extra></extra>',
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=chronic,
            mode='lines',
            name='Chronic 28d EWMA',
            line=dict(color='#db8b27', width=2.1, dash='dash'),
            hovertemplate=f'%{{x}}<br>Chronic 28d: %{{y:,.1f}} {metric_unit}/d<extra></extra>',
        ),
        row=1,
        col=1,
    )

    fig.add_hrect(
        y0=cfg.acwr_low,
        y1=cfg.acwr_elevated,
        fillcolor='rgba(11, 156, 122, 0.13)',
        line_width=0,
        row=2,
        col=1,
    )
    fig.add_hline(y=cfg.acwr_high, line_dash='dash', line_color='#d84a6d', line_width=1.2, row=2, col=1)
    fig.add_hline(y=cfg.acwr_elevated, line_dash='dot', line_color='#db8b27', line_width=1.1, row=2, col=1)
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=ewma_acwr,
            mode='lines',
            name='EWMA ACWR (coupled)',
            line=dict(color='#0b9c7a', width=2.2),
            hovertemplate='%{x}<br>EWMA ACWR: %{y:.2f}<extra></extra>',
        ),
        row=2,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=uncoupled,
            mode='lines',
            name='Uncoupled ACWR',
            line=dict(color='#9764dd', width=1.8, dash='dot'),
            hovertemplate='%{x}<br>Uncoupled ACWR: %{y:.2f}<extra></extra>',
        ),
        row=2,
        col=1,
    )

    first_day = summary.series[0].obs_date
    last_day = summary.series[-1].obs_date
    athlete_eps = sorted(
        (ep for ep in w.injury_episodes.values() if ep.athlete_id == subject and first_day <= ep.onset_date <= last_day),
        key=lambda ep: ep.onset_date,
    )
    label_prefix = 'Complaint' if w.mode == 'real_sample' else 'Injury'
    for idx, ep in enumerate(athlete_eps):
        iso = ep.onset_date.isoformat()
        fig.add_shape(
            type='line',
            xref='x',
            yref='paper',
            x0=iso,
            x1=iso,
            y0=0,
            y1=1,
            line=dict(color='#d84a6d', width=1.5, dash='dash'),
        )
        fig.add_annotation(
            x=iso,
            y=0.97 - (idx % 2) * 0.08,
            yanchor='top',
            xref='x',
            yref='paper',
            text=f'{label_prefix}: {ep.body_region} ({ep.side})',
            showarrow=False,
            font=dict(size=10, color='#d84a6d'),
            bgcolor='rgba(216, 74, 109, 0.12)',
            borderpad=2,
        )

    fig.update_yaxes(title_text=metric_unit, row=1, col=1)
    fig.update_yaxes(title_text='Ratio', rangemode='tozero', row=2, col=1)
    fig.update_xaxes(type='date', title_text='Date', row=2, col=1)
    _transparent_layout(fig)
    chart(fig, 'wl_indiv_timeline', 480)


def _render_wellness_tab(w: Workspace, athlete_ids: list[str], cfg: LoadThresholds, as_of: date) -> None:
    st.caption(
        '1–5 subscale polarity: 5 = best recovery (restful sleep, fresh/low fatigue, minimal soreness, low stress, positive mood). '
        f'Intra-individual z-scores compare each day against the athlete’s prior 28-day window (minimum 7 prior entries, excluding today; '
        f'drop flag at z ≤ {cfg.wellness_z_drop:.1f}). No composite readiness score is generated.'
    )
    wellness_entries = [e for e in w.wellness_entries.values() if e.athlete_id in athlete_ids and e.obs_date <= as_of]
    if not wellness_entries:
        st.info('No subjective wellness entries found in scope. Import a Wellness CSV in Data Management to view baseline z-scores.')
        return

    by_athlete_z = {
        aid: compute_wellness_zscores(
            wellness_entries,
            aid,
            window_days=28,
            min_prior=7,
            drop_threshold=cfg.wellness_z_drop,
        )
        for aid in sorted({e.athlete_id for e in wellness_entries})
    }

    rows_data: list[dict] = []
    drop_flags_matrix: list[dict[str, bool]] = []
    total_drop_athletes = 0
    for aid, pts in by_athlete_z.items():
        if not pts:
            continue
        latest_date = max(p.obs_date for p in pts)
        latest_map = {p.subscale: p for p in pts if p.obs_date == latest_date}
        drops = sum(1 for p in latest_map.values() if p.drop_flag)
        has_baseline = any(p.z_score is not None for p in latest_map.values())
        if drops > 0:
            total_drop_athletes += 1
        row_dict: dict = {
            'Athlete': athlete_name(w, aid),
            'Squad': _squad_label(w, aid),
            'Latest Date': latest_date.isoformat(),
        }
        flag_dict: dict[str, bool] = {'Athlete': False, 'Squad': False, 'Latest Date': False, 'Drops': drops > 0, 'Status': drops > 0}
        for sub in WELLNESS_SUBSCALES:
            col = _SUBSCALE_LABELS[sub]
            pt = latest_map.get(sub)
            if pt is None:
                row_dict[col] = '—'
                flag_dict[col] = False
            elif pt.z_score is None:
                row_dict[col] = f'{pt.value:.1f} (<7d)'
                flag_dict[col] = False
            else:
                marker = '⚠ ' if pt.drop_flag else ''
                row_dict[col] = f'{marker}{pt.value:.1f} (z {pt.z_score:+.2f})'
                flag_dict[col] = pt.drop_flag
        row_dict['Drops'] = drops
        row_dict['Status'] = 'Review Drop' if drops > 0 else ('Within Baseline' if has_baseline else 'Baseline Building (<7d)')
        rows_data.append(row_dict)
        drop_flags_matrix.append(flag_dict)

    if total_drop_athletes:
        _guidance_box(
            f'{total_drop_athletes} athlete(s) show wellness subscale drops (z ≤ {cfg.wellness_z_drop:.1f})',
            'Check in individually before assuming load tolerance — sudden drops in sleep, soreness, or mood relative to an athlete’s own baseline merit a conversation with coaching/medical staff.',
            variant='warn',
        )

    if rows_data:
        df = pd.DataFrame(rows_data)
        flag_df = pd.DataFrame(drop_flags_matrix, index=df.index, columns=df.columns)

        def _highlight_drops(_: pd.DataFrame) -> pd.DataFrame:
            styles = pd.DataFrame('', index=df.index, columns=df.columns)
            for col in df.columns:
                mask = flag_df[col]
                styles.loc[mask, col] = 'background-color: rgba(216, 74, 109, 0.22); font-weight: 600;'
            return styles

        table(df.style.apply(_highlight_drops, axis=None))

    well_ids = sorted(by_athlete_z, key=lambda aid: athlete_name(w, aid))
    subject = st.selectbox('Player wellness trend', well_ids, format_func=lambda aid: athlete_name(w, aid), key='wl_well_athlete')
    chosen_subs = st.multiselect(
        'Subscales',
        list(WELLNESS_SUBSCALES),
        default=list(WELLNESS_SUBSCALES),
        format_func=lambda s: _SUBSCALE_LABELS[s],
        key='wl_well_subs',
    )
    pts = [p for p in by_athlete_z[subject] if p.subscale in chosen_subs]
    z_pts = [p for p in pts if p.z_score is not None]
    if not chosen_subs:
        st.info('Select one or more wellness subscales to plot.')
        return
    if not z_pts:
        st.info(
            f'{subject} does not yet have ≥ 7 prior wellness entries inside a 28-day baseline window with nonzero variance. '
            'Raw 1–5 ratings are plotted below until baseline z-scores become available.'
        )
        raw_fig = go.Figure()
        for idx, sub in enumerate(chosen_subs):
            sub_pts = [p for p in pts if p.subscale == sub]
            if sub_pts:
                raw_fig.add_trace(
                    go.Scatter(
                        x=[p.obs_date.isoformat() for p in sub_pts],
                        y=[p.value for p in sub_pts],
                        mode='lines+markers',
                        name=_SUBSCALE_LABELS[sub],
                        line=dict(color=COLORS[idx % len(COLORS)], width=2.0),
                    )
                )
        raw_fig.update_yaxes(title_text='Rating (1–5, 5 = best)', range=[0.8, 5.2])
        raw_fig.update_xaxes(type='date', title_text='Date')
        _transparent_layout(raw_fig)
        chart(raw_fig, 'wl_well_raw_trend', 320)
        return

    fig = go.Figure()
    for idx, sub in enumerate(chosen_subs):
        sub_pts = [p for p in z_pts if p.subscale == sub]
        if sub_pts:
            fig.add_trace(
                go.Scatter(
                    x=[p.obs_date.isoformat() for p in sub_pts],
                    y=[p.z_score for p in sub_pts],
                    mode='lines+markers',
                    name=_SUBSCALE_LABELS[sub],
                    line=dict(color=COLORS[idx % len(COLORS)], width=2.0),
                    marker=dict(size=5),
                    customdata=[[p.value, p.prior_n] for p in sub_pts],
                    hovertemplate=(
                        f'<b>{_SUBSCALE_LABELS[sub]}</b><br>%{{x}}<br>'
                        'z-score: %{y:+.2f}<br>Raw (1–5): %{customdata[0]:.1f}<br>'
                        'Prior n: %{customdata[1]}<extra></extra>'
                    ),
                )
            )
    fig.add_hline(y=0.0, line_dash='dot', line_color='rgba(117, 134, 166, 0.70)', line_width=1.1)
    fig.add_hline(
        y=cfg.wellness_z_drop,
        line_dash='dash',
        line_color='#d84a6d',
        line_width=1.3,
        annotation_text=f'Drop review ({cfg.wellness_z_drop:.1f})',
        annotation_position='bottom left',
    )
    fig.update_yaxes(title_text='Intra-individual z-score')
    fig.update_xaxes(type='date', title_text='Date')
    _transparent_layout(fig)
    chart(fig, 'wl_well_z_trend', 360)


def _render_bilateral_tab(w: Workspace, rows: list[Result], athlete_ids: list[str]) -> None:
    if not w.bilateral_pairs:
        st.info(
            'No bilateral asymmetry pairs are configured in this workspace. '
            'In a club workspace, configure paired left/right tests (e.g., NordBord Hamstring or Single-Leg CMJ) to monitor LSI % longitudinally.'
        )
        return

    pair_keys = sorted(w.bilateral_pairs, key=lambda k: w.bilateral_pairs[k].label)
    selected_id = st.selectbox(
        'Bilateral pair',
        pair_keys,
        format_func=lambda k: f'{w.bilateral_pairs[k].label} ({w.bilateral_pairs[k].unit})',
        key='wl_bilat_pair',
    )
    pair = w.bilateral_pairs[selected_id]
    comparable_confirmed = {k for k, d in w.catalog.items() if comparable(d, w.confirmed)}
    left_ok = (pair.left_test, pair.unit) in comparable_confirmed
    right_ok = (pair.right_test, pair.unit) in comparable_confirmed
    both_ok = left_ok and right_ok

    if not both_ok:
        missing_sides = []
        if not left_ok:
            missing_sides.append(f'{pair.left_test} ({pair.unit})')
        if not right_ok:
            missing_sides.append(f'{pair.right_test} ({pair.unit})')
        st.warning(
            f'Protocol not confirmed for: {", ".join(missing_sides)}. '
            'Observations and raw arithmetic only; pooled interpretation and trend lines are disabled until both sides are confirmed in Settings.'
        )

    scoped_rows = [r for r in rows if r.athlete_id in athlete_ids]
    points = bilateral_asymmetry_series(scoped_rows, pair, left_confirmed=left_ok, right_confirmed=right_ok)
    if not points:
        st.info(f'No matching same-date positive observations found for {pair.left_test} and {pair.right_test} ({pair.unit}) in scope.')
        return

    latest_by_athlete: dict[str, object] = {}
    for pt in points:
        latest_by_athlete[pt.athlete_id] = pt

    d = w.preferences.decimals
    flagged_n = sum(1 for pt in latest_by_athlete.values() if pt.review_flag)
    if both_ok and flagged_n:
        _guidance_box(
            f'{flagged_n} athlete(s) exceed {pair.review_threshold_pct:g}% {pair.label} asymmetry',
            'Review limb-specific strength/power exposure and test re-test quality. Bilateral asymmetry is a descriptive profiling metric and does not diagnose or predict injury.',
            variant='warn',
        )

    table_rows = []
    for aid in sorted(latest_by_athlete):
        pt = latest_by_athlete[aid]
        flag_text = (
            'Unconfirmed protocol'
            if not both_ok
            else (f'Review (≥{pair.review_threshold_pct:g}%)' if pt.review_flag else 'Within threshold')
        )
        table_rows.append(
            {
                'Athlete': athlete_name(w, aid),
                'Squad': _squad_label(w, aid),
                'Date': pt.obs_date.isoformat(),
                f'Left ({pair.unit})': round(pt.left_value, d),
                f'Right ({pair.unit})': round(pt.right_value, d),
                'LSI %': round(pt.lsi_pct, 1),
                'Asymmetry %': round(pt.asymmetry_pct, 1),
                'Stronger Side': pt.dominant,
                'Review Flag': flag_text,
            }
        )
    table(pd.DataFrame(table_rows))

    bilat_ids = sorted(latest_by_athlete, key=lambda aid: athlete_name(w, aid))
    subject = st.selectbox('Player asymmetry trend', bilat_ids, format_func=lambda aid: athlete_name(w, aid), key='wl_bilat_athlete')
    sub_pts = [p for p in points if p.athlete_id == subject]
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=[p.obs_date.isoformat() for p in sub_pts],
            y=[p.asymmetry_pct for p in sub_pts],
            mode='lines+markers' if both_ok else 'markers',
            name=f'{pair.label} Asymmetry %',
            line=dict(color='#397ff2', width=2.2),
            marker=dict(size=8, color=['#d84a6d' if (both_ok and p.review_flag) else '#397ff2' for p in sub_pts]),
            customdata=[[p.left_value, p.right_value, p.lsi_pct, p.dominant] for p in sub_pts],
            hovertemplate=(
                '%{x}<br>Asymmetry: %{y:.1f}%<br>'
                f'Left: %{{customdata[0]:.{d}f}} {pair.unit}<br>'
                f'Right: %{{customdata[1]:.{d}f}} {pair.unit}<br>'
                'LSI: %{customdata[2]:.1f}%<br>Stronger: %{customdata[3]}<extra></extra>'
            ),
        )
    )
    fig.add_hline(
        y=pair.review_threshold_pct,
        line_dash='dash',
        line_color='#d84a6d',
        line_width=1.3,
        annotation_text=f'Review threshold ({pair.review_threshold_pct:g}%)',
        annotation_position='top left',
    )
    fig.update_yaxes(title_text='Asymmetry (%)', rangemode='tozero')
    fig.update_xaxes(type='date', title_text='Testing date')
    _transparent_layout(fig)
    chart(fig, 'wl_bilat_trend', 340)


def _render_availability_and_injury_tab(
    w: Workspace,
    athlete_ids: list[str],
    avail_summary: dict,
    as_of: date,
) -> None:
    if w.mode == 'real_sample':
        st.info(_REAL_SAMPLE_INJURY_NOTE, icon=':material/info:')

    st.subheader(f'Daily squad availability ({as_of.isoformat()})', anchor=False)
    metrics(
        [
            ('Explicit Available', str(avail_summary['explicit_available'])),
            ('Assumed Available', str(avail_summary['assumed_available'])),
            ('Modified', str(avail_summary['modified'])),
            ('Unavailable - Injury', str(avail_summary['unavailable_injury'])),
            ('Unavailable - Illness/Other', str(avail_summary['unavailable_other'])),
        ]
    )

    breakdown_df = pd.DataFrame(
        [
            ('Explicit Available', avail_summary['explicit_available']),
            ('Assumed Available', avail_summary['assumed_available']),
            ('Modified', avail_summary['modified']),
            ('Unavailable - Injury', avail_summary['unavailable_injury']),
            ('Unavailable - Illness/Other', avail_summary['unavailable_other']),
        ],
        columns=['Status', 'Athletes'],
    )
    if avail_summary['roster'] > 0:
        bfig = bar_figure(breakdown_df, x='Status', y='Athletes')
        _transparent_layout(bfig)
        chart(bfig, 'wl_avail_breakdown', 260)

    with st.expander('Daily roster availability breakdown', expanded=False):
        if avail_summary['rows']:
            table(
                pd.DataFrame(
                    [
                        {
                            'Athlete': athlete_name(w, r.athlete_id),
                            'Squad': _squad_label(w, r.athlete_id),
                            'Status': r.status,
                            'Source': r.source,
                        }
                        for r in avail_summary['rows']
                    ]
                )
            )
        else:
            st.caption('No athletes in the selected scope.')

    section_title = 'Self-reported complaints log (public sample)' if w.mode == 'real_sample' else 'Injury & RTP episode log'
    st.subheader(section_title, anchor=False)
    scoped_eps = [ep for ep in w.injury_episodes.values() if ep.athlete_id in athlete_ids]
    inj_sum = injury_summary(scoped_eps, as_of=as_of)
    if inj_sum['rows']:
        days_col = 'Days Elapsed' if w.mode == 'real_sample' else 'Days Lost'
        table(
            pd.DataFrame(
                [
                    {
                        'Episode ID': r['episode_id'],
                        'Athlete': athlete_name(w, r['athlete_id']),
                        'Status': r['status'],
                        'Onset': r['onset_date'].isoformat(),
                        'RTT': r['rtt_date'].isoformat() if r['rtt_date'] else '—',
                        'RTP': r['rtp_date'].isoformat() if r['rtp_date'] else '—',
                        days_col: r['days_lost'],
                        'Body Region': r['body_region'],
                        'Side': r['side'],
                        'Mechanism': r['mechanism'],
                        'Context': r['context'],
                        'Clearance Noted': 'Yes' if r['clinical_clearance_noted'] else 'No',
                    }
                    for r in inj_sum['rows']
                ]
            )
        )
        c1, c2 = st.columns(2)
        with c1:
            reg_df = pd.DataFrame(list(inj_sum['by_region'].items()), columns=['Body Region', 'Episodes'])
            rfig = bar_figure(reg_df, x='Episodes', y='Body Region', orientation='h')
            _transparent_layout(rfig)
            chart(rfig, 'wl_inj_region_chart', 260)
        with c2:
            mech_df = pd.DataFrame(list(inj_sum['by_mechanism'].items()), columns=['Mechanism', 'Episodes'])
            mfig = bar_figure(mech_df, x='Mechanism', y='Episodes')
            _transparent_layout(mfig)
            chart(mfig, 'wl_inj_mechanism_chart', 260)
    else:
        st.info('No injury or complaint episodes logged on or before the selected as-of date.')

    st.subheader('Update availability & injury records', anchor=False)
    if w.mode == 'local_db' and w.db_path:
        form_athletes = sorted(set(athlete_ids) | set(w.ids()))
        if not form_athletes:
            st.caption('Add an athlete in Athletes before logging daily availability or injury episodes.')
            return
        col_a, col_b = st.columns(2)
        with col_a:
            with st.container(border=True):
                st.markdown('**Add / Update Daily Availability**')
                with st.form('wl_avail_form', clear_on_submit=False):
                    a_id = st.selectbox('Player', form_athletes, format_func=lambda aid: athlete_name(w, aid), key='wl_avail_athlete')
                    a_date = st.date_input('Date', value=as_of, key='wl_avail_date')
                    a_status = st.selectbox('Status', list(AVAILABILITY_STATUSES), key='wl_avail_status')
                    a_notes = st.text_input('Internal note (excluded from exports)', key='wl_avail_notes')
                    if st.form_submit_button('Save availability', type='primary'):
                        try:
                            clean_note = _safe_note_input(a_notes)
                        except ValueError as exc:
                            st.error(str(exc))
                        else:
                            entry = AvailabilityEntry(a_date, a_id, a_status, clean_note)
                            w.availability_entries[entry.key] = entry
                            w.changed()
                            persist_if_local(w)
                            st.session_state['wl_flash_notice'] = f'Saved availability for {a_id} on {a_date.isoformat()}: {a_status}.'
                            st.rerun()
        with col_b:
            with st.container(border=True):
                st.markdown('**Log New Injury Episode**')
                with st.form('wl_inj_new_form', clear_on_submit=False):
                    i_id = st.selectbox('Player', form_athletes, format_func=lambda aid: athlete_name(w, aid), key='wl_inj_athlete')
                    i_onset = st.date_input('Onset date', value=as_of, key='wl_inj_onset')
                    c_r1, c_r2 = st.columns(2)
                    has_rtt = c_r1.checkbox('Set RTT date', value=False, key='wl_inj_has_rtt')
                    i_rtt = c_r1.date_input('RTT date', value=as_of, key='wl_inj_rtt')
                    has_rtp = c_r2.checkbox('Set RTP date', value=False, key='wl_inj_has_rtp')
                    i_rtp = c_r2.date_input('RTP date', value=as_of, key='wl_inj_rtp')
                    i_region = st.selectbox('Body region', list(BODY_REGIONS), key='wl_inj_region')
                    c_s1, c_s2 = st.columns(2)
                    i_side = c_s1.selectbox('Side', list(INJURY_SIDES), key='wl_inj_side')
                    i_mech = c_s2.selectbox('Mechanism', list(INJURY_MECHANISMS), key='wl_inj_mech')
                    i_ctx = st.selectbox('Context', ['Training', 'Match', 'Gym/S&C', 'Rehab', 'Other', 'Unknown'], key='wl_inj_ctx')
                    i_clear = st.checkbox('Clinical clearance noted', value=False, key='wl_inj_clearance')
                    i_notes = st.text_input('Internal note (excluded from exports)', key='wl_inj_notes')
                    if st.form_submit_button('Log injury episode', type='primary'):
                        rtt_val = i_rtt if has_rtt else None
                        rtp_val = i_rtp if has_rtp else None
                        if rtt_val is not None and rtt_val < i_onset:
                            st.error('RTT date must be on or after the onset date.')
                        elif rtp_val is not None and rtp_val < (rtt_val or i_onset):
                            st.error('RTP date must be on or after the RTT/onset date.')
                        else:
                            try:
                                clean_note = _safe_note_input(i_notes)
                            except ValueError as exc:
                                st.error(str(exc))
                            else:
                                ep_id = _next_episode_id(w.injury_episodes)
                                w.injury_episodes[ep_id] = InjuryEpisode(
                                    episode_id=ep_id,
                                    athlete_id=i_id,
                                    onset_date=i_onset,
                                    rtt_date=rtt_val,
                                    rtp_date=rtp_val,
                                    body_region=i_region,
                                    side=i_side,
                                    mechanism=i_mech,
                                    context=i_ctx,
                                    clinical_clearance_noted=i_clear,
                                    notes=clean_note,
                                )
                                w.changed()
                                persist_if_local(w)
                                st.session_state['wl_flash_notice'] = f'Logged episode {ep_id} for {i_id}.'
                                st.rerun()

        if w.injury_episodes:
            with st.expander('Update / close existing injury episode', expanded=False):
                ep_ids = sorted(w.injury_episodes)
                edit_id = st.selectbox(
                    'Episode',
                    ep_ids,
                    format_func=lambda k: f'{k} · {athlete_name(w, w.injury_episodes[k].athlete_id)} ({w.injury_episodes[k].onset_date.isoformat()})',
                    key='wl_inj_edit_id',
                )
                ep = w.injury_episodes[edit_id]
                with st.form(f'wl_inj_update_form_{edit_id}', clear_on_submit=False):
                    e_c1, e_c2 = st.columns(2)
                    set_rtt = e_c1.checkbox('Update/set RTT date', value=ep.rtt_date is not None, key=f'wl_edit_has_rtt_{edit_id}')
                    edit_rtt = e_c1.date_input('RTT date', value=ep.rtt_date or ep.onset_date, key=f'wl_edit_rtt_{edit_id}')
                    set_rtp = e_c2.checkbox('Close with RTP date', value=ep.rtp_date is not None, key=f'wl_edit_has_rtp_{edit_id}')
                    edit_rtp = e_c2.date_input('RTP date', value=ep.rtp_date or as_of, key=f'wl_edit_rtp_{edit_id}')
                    edit_clear = st.checkbox('Clinical clearance noted', value=ep.clinical_clearance_noted, key=f'wl_edit_clear_{edit_id}')
                    if st.form_submit_button('Update injury episode'):
                        rtt_val = edit_rtt if set_rtt else None
                        rtp_val = edit_rtp if set_rtp else None
                        if rtt_val is not None and rtt_val < ep.onset_date:
                            st.error('RTT date must be on or after the onset date.')
                        elif rtp_val is not None and rtp_val < (rtt_val or ep.onset_date):
                            st.error('RTP date must be on or after the RTT/onset date.')
                        else:
                            w.injury_episodes[edit_id] = replace(
                                ep,
                                rtt_date=rtt_val,
                                rtp_date=rtp_val,
                                clinical_clearance_noted=edit_clear,
                            )
                            w.changed()
                            persist_if_local(w)
                            st.session_state['wl_flash_notice'] = f'Updated episode {edit_id}.'
                            st.rerun()
    else:
        st.caption(
            'Read-only in this workspace mode. Open or create a Local Club Database workspace in Data Management '
            'to add or close availability and injury records.'
        )


def workload_page(w: Workspace, rows: list[Result]) -> None:
    """Render the 5-tab Load, ACWR, Wellness, Bilateral Asymmetry, and Availability Hub."""
    hero(
        'Load, readiness & availability',
        'MONITORING HUB',
        'Track daily workload ratios, subjective wellness baselines, bilateral asymmetry, and squad availability.',
    )
    flash_notice = st.session_state.pop('wl_flash_notice', None)
    if flash_notice:
        st.success(flash_notice)
    if w.mode == 'real_sample':
        st.info(
            'SoccerMon open-data sample (CC BY 4.0) · Daily sRPE training load, 1–5 wellness (higher = better), '
            'and self-reported complaints without clinical diagnoses or RTT/RTP clearance dates.',
            icon=':material/science:',
        )

    cfg = w.preferences.load_thresholds
    mon_dates = _monitoring_dates(w)
    default_as_of = max(mon_dates) if mon_dates else date.today()
    if st.session_state.get('global_use_dates'):
        g_dates = st.session_state.get('global_dates')
        if g_dates and len(g_dates) == 2:
            default_as_of = min(default_as_of, g_dates[1]) if mon_dates else g_dates[1]

    ordered_squads = sorted(w.squads.values(), key=lambda s: (s.pathway_order, s.name, s.squad_id))
    c_sq, c_dt, c_mt = st.columns((2, 1.3, 1.7))
    squad_options = ['__ALL__', *[s.squad_id for s in ordered_squads]]
    selected_squad_id = c_sq.selectbox(
        'Squad scope',
        squad_options,
        format_func=lambda sid: 'All squads' if sid == '__ALL__' else w.squads[sid].name,
        key='wl_squad_scope',
    )
    as_of = c_dt.date_input('Monitoring as-of date', value=default_as_of, key='wl_as_of_date')
    metric_key = c_mt.selectbox(
        'Workload metric',
        list(_LOAD_METRIC_OPTIONS),
        format_func=lambda k: _LOAD_METRIC_OPTIONS[k][0],
        key='wl_metric',
    )
    metric_label, metric_unit = _LOAD_METRIC_OPTIONS[metric_key]

    global_athletes = set(st.session_state.get('global_athletes', []))
    universe_ids = sorted(
        set(w.athletes)
        | {e.athlete_id for e in w.load_entries.values()}
        | {e.athlete_id for e in w.wellness_entries.values()}
        | {e.athlete_id for e in w.availability_entries.values()}
        | {ep.athlete_id for ep in w.injury_episodes.values()}
        | {r.athlete_id for r in rows}
    )
    scoped_ids = [
        aid
        for aid in universe_ids
        if (not global_athletes or aid in global_athletes)
        and (
            selected_squad_id == '__ALL__'
            or (w.athletes.get(aid) is not None and w.athletes[aid].squad_id == selected_squad_id)
        )
    ]

    load_in_scope = [e for e in w.load_entries.values() if e.athlete_id in scoped_ids and e.obs_date <= as_of]
    eps_in_scope = [ep for ep in w.injury_episodes.values() if ep.athlete_id in scoped_ids]
    avail_in_scope = [e for e in w.availability_entries.values() if e.athlete_id in scoped_ids]
    avail_summary = squad_availability_summary(scoped_ids, as_of, avail_in_scope, eps_in_scope)
    open_injuries = injury_summary(eps_in_scope, as_of=as_of)['open_count']

    load_athlete_ids = sorted({e.athlete_id for e in load_in_scope})
    summaries: dict[str, WorkloadSummary] = {}
    for aid in load_athlete_ids:
        athlete_entries = [e for e in load_in_scope if e.athlete_id == aid]
        summaries[aid] = compute_workload_series(
            athlete_entries,
            aid,
            metric=metric_key,
            as_of=as_of,
            thresholds=cfg,
            open_injury_active=_has_open_episode(eps_in_scope, aid, as_of),
        )

    with st.expander('Borg RPE Scale Quick Guide (6–20 & CR-10 for athletes & coaches)', expanded=False):
        st.caption('Use CR-10 (0–10) when logging sRPE (RPE × minutes). Borg 6–20 reference (Borg, 1982) helps athletes match how hard the session felt.')
        table(pd.DataFrame(BORG_RPE_SCALE, columns=['Borg 6–20', 'CR-10 (sRPE)', 'Exertion Level', 'Practical Cue']))

    tabs = st.tabs(
        [
            'Squad Readiness',
            'Player Load Trend',
            'Daily Wellness',
            'Left/Right Balance',
            'Availability & Injury',
        ]
    )
    with tabs[0]:
        _render_squad_acwr(w, summaries, avail_summary, open_injuries, metric_label, metric_unit, cfg, as_of)
    with tabs[1]:
        _render_individual_timeline(w, scoped_ids, summaries, metric_label, metric_unit, cfg, as_of)
    with tabs[2]:
        _render_wellness_tab(w, scoped_ids, cfg, as_of)
    with tabs[3]:
        _render_bilateral_tab(w, rows, scoped_ids)
    with tabs[4]:
        _render_availability_and_injury_tab(w, scoped_ids, avail_summary, as_of)
