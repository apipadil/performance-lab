"""Performance and team views. Only confirmed, single-definition observations are pooled."""
from collections import Counter
from datetime import timedelta
import html
from itertools import combinations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from core.academy import battery_completion_matrix
from core.catalog import Athlete, comparable
from core.data import by_athlete, frame, split_series
from core.statistics import (METHODOLOGY, cohen_dz, common_date_pairs, describe, hedges_gz, iqr_fences,
                             latest_per_athlete, longitudinal, modified_z_score, pearson_r, percentile, reliability,
                             signal_to_noise, smallest_worthwhile_change, spearman_rho, test_retest_reliability,
                             z_score)
from core.workload import compute_workload_series, flagged_athlete_ids, injury_summary, squad_availability_summary
from ui.common import COLORS, athlete_name, bar_figure, chart, hero, label, metrics, page_link, pretty, records, series_selection, table, trend


def _activity(rows, key):
    counts = Counter(row.date - timedelta(days=row.date.weekday()) for row in rows)
    data = pd.DataFrame([(day.isoformat(), counts[day]) for day in sorted(counts)], columns=['Week beginning', 'Observations'])
    fig = bar_figure(data, x='Week beginning', y='Observations')
    fig.update_xaxes(type='date')
    chart(fig, key, 285)


def _status(w, series):
    definition = w.catalog[series]
    confirmed = comparable(definition, w.confirmed)
    if not confirmed:
        st.warning('Protocol not confirmed. Observations and arithmetic only; pooled comparisons are disabled.')
    return definition, confirmed


def _latest_frame(series):
    latest = latest_per_athlete(series)
    return latest, frame(latest.values())


def _distribution(series, key, mode='Histogram'):
    latest, data = _latest_frame(series)
    unit = series[0].unit
    if mode == 'Histogram':
        fig = px.histogram(data, x='value', color_discrete_sequence=COLORS, labels={'value': f'Result ({unit})'})
    elif mode == 'Box plot':
        fig = px.box(data, x='value', points='all', hover_name='athlete_id', color_discrete_sequence=COLORS,
                     labels={'value': f'Result ({unit})'})
    else:
        fig = bar_figure(data, x='athlete_id', y='value', hover_data=['date'], labels={'value': f'Result ({unit})', 'athlete_id': 'Athlete ID'})
    chart(fig, key)
    return latest


def _readiness_snapshot(w):
    if not w.load_entries:
        return
    latest_date = max(e.obs_date for e in w.load_entries.values())
    pool_ids = sorted(
        {e.athlete_id for e in w.load_entries.values() if e.obs_date <= latest_date}
        | {e.athlete_id for e in w.wellness_entries.values() if e.obs_date <= latest_date}
        | {e.athlete_id for e in w.availability_entries.values() if e.obs_date <= latest_date}
        | {ep.athlete_id for ep in w.injury_episodes.values() if ep.onset_date <= latest_date}
    )
    global_athletes = set(st.session_state.get('global_athletes', []))
    global_squads = set(st.session_state.get('global_squads', []))
    if global_athletes:
        pool_ids = [aid for aid in pool_ids if aid in global_athletes]
    if global_squads:
        pool_ids = [
            aid for aid in pool_ids
            if (p := w.athletes.get(aid)) is not None and (
                p.team in global_squads or (p.squad_id in w.squads and w.squads[p.squad_id].name in global_squads)
            )
        ]
    pool_set = set(pool_ids)
    scoped_load = [e for e in w.load_entries.values() if e.athlete_id in pool_set and e.obs_date <= latest_date]
    scoped_avail = [e for e in w.availability_entries.values() if e.athlete_id in pool_set]
    scoped_episodes = [ep for ep in w.injury_episodes.values() if ep.athlete_id in pool_set]
    avail = squad_availability_summary(pool_ids, latest_date, scoped_avail, scoped_episodes)
    inj = injury_summary(scoped_episodes, as_of=latest_date)
    if any(e.srpe_au is not None for e in scoped_load):
        metric = 'srpe_au'
    elif any(e.total_distance_m is not None for e in scoped_load):
        metric = 'total_distance_m'
    else:
        metric = 'duration_min'
    cfg = w.preferences.load_thresholds
    summaries = {}
    for aid in sorted({e.athlete_id for e in scoped_load}):
        open_inj = any(
            ep.athlete_id == aid and ep.onset_date <= latest_date and (ep.rtp_date is None or latest_date < ep.rtp_date)
            for ep in scoped_episodes
        )
        summaries[aid] = compute_workload_series(
            [e for e in scoped_load if e.athlete_id == aid],
            aid,
            metric=metric,
            as_of=latest_date,
            thresholds=cfg,
            open_injury_active=open_inj,
        )
    flagged_count = len(flagged_athlete_ids(summaries, cfg))
    is_real_sample = w.mode == 'real_sample'
    inj_kpi_label = 'Open Complaints' if is_real_sample else 'Active Injury Episodes'
    with st.container(border=True):
        st.subheader('Physical Readiness & Workload Snapshot', anchor=False)
        avail_pct = f"{avail['availability_pct']:.0f}%" if avail['availability_pct'] is not None else '—'
        metrics([
            ('Squad Availability', avail_pct),
            ('Flagged ACWR Count', flagged_count),
            (inj_kpi_label, inj['open_count']),
        ])
        if not pool_ids:
            summary_msg = (
                'No daily load, wellness, availability, or complaint/injury records exist for the '
                'currently filtered athlete/squad scope.'
            )
        else:
            inj_text = (
                f"{inj['open_count']} open self-reported complaint(s) (no clinical diagnoses, RTT, or RTP dates)"
                if is_real_sample
                else f"{inj['open_count']} open injury episode(s)"
            )
            summary_msg = (
                f"As of {latest_date.isoformat()}: {avail['available']}/{avail['roster']} monitored athletes available "
                f"({avail['explicit_available']} explicit, {avail['assumed_available']} assumed); "
                f"{flagged_count} athlete(s) flagged for workload review "
                f"(EWMA ACWR outside {cfg.acwr_low:.2f}–{cfg.acwr_elevated:.2f}, WoW ramp >{cfg.wow_ramp_pct:g}%, "
                f"or monotony >{cfg.monotony_high:.1f}); {inj_text}."
            )
        caveat = (
            'Descriptive monitoring snapshot only — SoccerMon complaint entries are self-reported without clinical '
            'diagnoses or RTP dates. ACWR ratios, monotony, and flags do not predict injury or constitute medical diagnosis.'
            if is_real_sample
            else 'Descriptive monitoring snapshot only — ACWR ratios and availability flags do not predict injury or constitute medical diagnosis.'
        )
        st.html(
            '<div class="lab-guidance">'
            '<div class="lab-guidance-title">Executive Readiness Brief</div>'
            f'<div>{html.escape(summary_msg)}</div>'
            f'<div class="lab-guidance-caveat">{html.escape(caveat)}</div>'
            '</div>'
        )
        qa1, qa2, qa3, qa4 = st.columns(4)
        with qa1:
            page_link('workload', label='Load & Readiness', icon=':material/monitoring:')
        with qa2:
            page_link('testing', label='Log Testing / Load', icon=':material/edit_note:')
        with qa3:
            page_link('athletes', label='Player Scorecards', icon=':material/groups:')
        with qa4:
            page_link('reports', label='1-Page Player PDF', icon=':material/picture_as_pdf:')


def overview(w, rows):
    hero('Performance overview', 'COMMAND CENTER', 'Review testing activity, coverage and changes within the current workspace scope.')
    if not rows:
        st.info('No observations in scope. Clear filters or import a CSV in Data Management.')
    grouped = split_series(rows)
    sessions = {(row.athlete_id, row.date) for row in rows}
    bests = []
    for key, values in grouped.items():
        definition = w.catalog[key]
        if not comparable(definition, w.confirmed) or definition.direction == 'neutral':
            continue
        for athlete, series in by_athlete(values).items():
            best = longitudinal(series, definition, True)['best']
            bests.append((athlete, best.test, best.unit, best.value, best.date.isoformat()))
    metrics([('Athletes tested', len({row.athlete_id for row in rows})), ('Testing records', len(rows)),
             ('Testing sessions', len(sessions)), ('Latest testing date', rows[-1].date.isoformat() if rows else '—')])
    metrics([('Tests in scope', len({row.test for row in rows})), ('Personal bests in scope', len(bests)),
             ('Unconfirmed definitions in scope', sum(not comparable(w.catalog[k], w.confirmed) for k in grouped))])
    st.caption('Sessions are distinct athlete-days. A personal best is the best recorded value within the current filters.')
    _readiness_snapshot(w)
    if not rows:
        return
    col1, col2 = st.columns((3, 2))
    with col1:
        with st.container(border=True):
            st.subheader('Testing activity', anchor=False)
            _activity(rows, 'overview_activity')
    with col2:
        with st.container(border=True):
            st.subheader('Observations by category', anchor=False)
            categories = Counter(w.catalog[row.series].category for row in rows)
            chart(bar_figure(pd.DataFrame(categories.items(), columns=['Category', 'Observations']),
                             x='Observations', y='Category', orientation='h'), 'overview_categories', 285)
    st.subheader('Progression & distribution', anchor=False)
    key, values = series_selection(rows, 'overview_series', w)
    definition, confirmed = _status(w, key)
    with st.container(border=True):
        trend(values, 'overview_trend', confirmed=confirmed, w=w)
    if confirmed and (w.demo or st.checkbox('The scoped athletes form a comparable distribution for this test and unit.')):
        st.caption('Distribution: one latest result per athlete. Confirm population comparability before interpreting.')
        _distribution(values, 'overview_distribution')
    with st.expander('Personal best records in scope', expanded=bool(bests)):
        if bests:
            table(pd.DataFrame([(athlete_name(w, a), t, u, v, d_) for a, t, u, v, d_ in bests], columns=['Athlete', 'Test', 'Unit', 'Best', 'Date']))
        else:
            st.caption('No confirmed directional definitions in scope.')
    c1, c2 = st.columns(2)
    with c1:
        st.subheader('Recent testing sessions', anchor=False)
        counts = Counter((row.date, row.athlete_id) for row in rows)
        view = [(day.isoformat(), athlete_name(w, athlete), counts[day, athlete]) for day, athlete in sorted(counts, reverse=True)[:12]]
        table(pd.DataFrame(view, columns=['Date', 'Athlete', 'Observations']))
    with c2:
        st.subheader('Recorded teams', anchor=False)
        teams = Counter((w.athletes.get(athlete) or Athlete(athlete)).team or 'Unassigned' for athlete in {r.athlete_id for r in rows})
        table(pd.DataFrame(sorted(teams.items()), columns=['Current team', 'Athletes tested']))
    flags = sum((w.catalog[row.series].review_min is not None and row.value < w.catalog[row.series].review_min)
                or (w.catalog[row.series].review_max is not None and row.value > w.catalog[row.series].review_max) for row in rows)
    st.caption(f'Data quality: {flags:,} observation(s) outside the configured review range. These remain in the workspace until reviewed.')


def _longitudinal(w, rows):
    ids = sorted({r.athlete_id for r in rows}, key=lambda aid: athlete_name(w, aid))
    subject = st.selectbox('Player', ids, format_func=lambda aid: athlete_name(w, aid))
    key, selected = series_selection([r for r in rows if r.athlete_id == subject], 'long_series', w)
    definition, confirmed = _status(w, key)
    c_opt1, c_opt2 = st.columns(2)
    ratio = c_opt1.checkbox('Ratio-scale metric: show percentage change and CV', value=False, key='long_ratio',
                            help='Use only when zero is meaningful and values are nonnegative.')
    show_ewma = c_opt2.checkbox('Overlay EWMA smoothed curve', value=False, key='long_ewma',
                                help='Descriptive exponential smoothing (span = 4); requires a confirmed protocol and 3+ observations.')
    summary = longitudinal(selected, definition, confirmed, ratio_scale=ratio and confirmed)
    d, unit = w.preferences.decimals, key[1]
    def amount(value):
        return f'{pretty(value, d)} {unit}' if value is not None else '—'
    metrics([('Latest result', amount(summary['latest'].value)), ('Baseline', amount(summary['baseline'].value)),
             ('Personal best in scope', amount(summary['best'].value if summary['best'] else None))])
    slope = summary.get('trend')
    slope_label = f'{slope.slope_per_week:+.{d}f} {unit}/wk' if slope is not None else '—'
    metrics([('Change vs baseline', amount(summary['change'])), ('Change vs previous', amount(summary['previous_change'])),
             ('Change (%)', pretty(summary['percent'], d)), ('Linear rate', slope_label)])
    st.caption(f'Baseline: {summary["baseline"].date.isoformat()} · Latest: {summary["latest"].date.isoformat()} · {summary["interpretation"]}')
    sem, mdc = reliability(definition, confirmed)
    if sem is not None:
        st.text(f'SEM {amount(sem)} · MDC95 {amount(mdc)} · Source: {definition.reliability_source}')
    else:
        st.caption('SEM/MDC95 unavailable: supply applicable reliability evidence for a confirmed protocol in Settings.')
    trend(selected, 'long_trend', confirmed=confirmed, mdc=mdc, baseline=summary['baseline'].value, show_ewma=show_ewma)
    if confirmed:
        stats = describe((row.value for row in selected), ratio_scale=ratio)
        table(pd.DataFrame([{'Observations': stats.n, 'Mean': stats.mean, 'Median': stats.median, 'SD': stats.sd,
                             'CV (%)': stats.cv_pct, 'Min': stats.minimum, 'Max': stats.maximum}]))
    records(selected)


def _compare(w, rows):
    key, selected = series_selection(rows, 'compare_series', w)
    definition, confirmed = _status(w, key)
    if not confirmed:
        return
    cohort_choices = sorted({p.team for p in w.athletes.values() if p.team})
    source = st.selectbox('Comparison cohort', ['Filtered athletes', *cohort_choices])
    selected = [row for row in selected if source == 'Filtered athletes' or
                (w.athletes.get(row.athlete_id) and w.athletes[row.athlete_id].team == source)]
    if not selected:
        st.info('Selected cohort has no matching observations.')
        return
    latest, _ = _latest_frame(selected)
    athlete_ids = st.multiselect('Athletes to show', list(latest), default=list(latest)[:2], format_func=lambda aid: athlete_name(w, aid))
    if not athlete_ids:
        st.info('Select one or more athletes.')
        return
    st.caption('Latest in scope per athlete (dates can differ). Peer mean, z-score, modified z (MAD) and percentile exclude the focal athlete. No rankings are generated.')
    pooled = st.checkbox('I confirm the selected peers are a relevant comparison population.', value=w.demo)
    result = []
    for athlete in athlete_ids:
        row = latest[athlete]
        peers = [other.value for aid, other in latest.items() if aid != athlete]
        valid = pooled and len(peers) >= w.preferences.minimum_cohort
        result.append((athlete, row.date.isoformat(), row.value, row.unit, len(peers), describe(peers).mean if valid else None,
                       z_score(row.value, peers) if valid else None,
                       modified_z_score(row.value, peers, w.preferences.minimum_cohort) if valid else None,
                       percentile(row.value, peers) if valid else None))
    table(pd.DataFrame(result, columns=['Athlete ID', 'Date', 'Result', 'Unit', 'Peers', 'Peer mean', 'Raw z', 'Mod z (MAD)', 'Raw percentile']))
    if pooled and len(latest) >= w.preferences.minimum_cohort:
        swc = smallest_worthwhile_change(row.value for row in latest.values())
        sem, _ = reliability(definition, confirmed)
        snr, snr_label = signal_to_noise(swc, sem)
        d = w.preferences.decimals
        swc_txt = f'{pretty(swc, d)} {key[1]}' if swc is not None else '—'
        snr_txt = f' · Signal-to-noise (SWC/SEM): {pretty(snr, d)} ({snr_label})' if snr is not None else ''
        st.caption(f'Cohort Smallest Worthwhile Change (0.2 × SD): {swc_txt}{snr_txt}')
    if definition.reference is not None and st.checkbox('The configured reference population is applicable to these athletes.'):
        for athlete in athlete_ids:
            value = latest[athlete].value
            st.text(f'{athlete}: {value:g} {key[1]} vs reference {definition.reference:g} {key[1]} · {definition.reference_source}')
    kind = st.selectbox('Chart type', ['Athlete bars', 'Histogram', 'Box plot'])
    if pooled:
        _distribution(selected if kind != 'Athlete bars' else [r for r in selected if r.athlete_id in athlete_ids], 'compare_chart', kind)
    elif kind == 'Athlete bars':
        _distribution([r for r in selected if r.athlete_id in athlete_ids], 'compare_chart', kind)
    else:
        st.info('Confirm the comparison population to show pooled distributions.')


def _profile(w, rows):
    groups = {k: v for k, v in split_series(rows).items() if comparable(w.catalog[k], w.confirmed) and w.catalog[k].direction != 'neutral'}
    keys = st.multiselect('Profile metrics', list(groups), format_func=label, max_selections=8)
    st.caption('Each axis is a direction-adjusted midrank percentile among the same complete-case athletes; the scale is 0–100, not a readiness score.')
    if len(keys) < 3 or len({key[0] for key in keys}) != len(keys):
        st.info('Choose at least three distinct directional tests with confirmed protocols (one unit per test).')
        return
    latest = {key: latest_per_athlete(groups[key]) for key in keys}
    ids = sorted(set.intersection(*(set(values) for values in latest.values())))
    if len(ids) < w.preferences.minimum_cohort:
        st.info(f'Only {len(ids)} complete athletes. The configured minimum is {w.preferences.minimum_cohort}.')
        return
    if not st.checkbox('I confirm the complete-case cohort is comparable for all chosen tests.'):
        return
    subjects = st.multiselect('Athletes on radar', ids, default=ids[:1], max_selections=6, format_func=lambda aid: athlete_name(w, aid))
    labels, result, fig = [label(key) for key in keys], [], go.Figure()
    for athlete in subjects:
        scores = []
        for key in keys:
            row = latest[key][athlete]
            raw = percentile(row.value, (latest[key][aid].value for aid in ids))
            score = 100 - raw if w.catalog[key].direction == 'lower' else raw
            result.append((athlete, key[0], row.date.isoformat(), row.value, key[1], score))
            scores.append(score)
        fig.add_trace(go.Scatterpolar(r=scores + scores[:1], theta=labels + labels[:1], name=athlete, mode='lines+markers'))
    if subjects:
        fig.update_layout(polar={'radialaxis': {'range': [0, 100]}})
        chart(fig, 'radar', 420)
        table(pd.DataFrame(result, columns=['Athlete ID', 'Test', 'Date', 'Raw value', 'Unit', 'Adjusted percentile']))


def _associations(w, rows):
    groups = {k: v for k, v in split_series(rows).items() if comparable(w.catalog[k], w.confirmed)}
    keys = st.multiselect('Correlation and scatter metrics', list(groups), format_func=label, max_selections=8)
    st.caption('Each pair uses each athlete’s latest common date. Cohort size can differ across metric pairs. Association does not establish causality.')
    if len(keys) < 2 or len({key[0] for key in keys}) != len(keys):
        st.info('Select at least two different confirmed tests, one unit per test.')
        return
    if not st.checkbox('I confirm the athletes are comparable for association analysis.', value=w.demo):
        return
    method = st.radio('Correlation coefficient', ['Pearson r', 'Spearman ρ (rank)'], horizontal=True, key='assoc_method')
    corr_fn = pearson_r if method.startswith('Pearson') else spearman_rho
    corr_sym = 'r' if method.startswith('Pearson') else 'ρ'
    candidates = dict.fromkeys(combinations(keys, 2))
    labels = [label(k) for k in keys]
    matrix = pd.DataFrame(None, index=labels, columns=labels, dtype=float)
    counts = matrix.copy()
    for a, b in candidates:
        pairs = common_date_pairs(groups[a], groups[b])
        candidates[a, b] = pairs
        r = corr_fn([x.value for x, _ in pairs], [y.value for _, y in pairs]) if len(pairs) >= w.preferences.minimum_cohort else None
        matrix.loc[label(a), label(b)] = matrix.loc[label(b), label(a)] = r
        counts.loc[label(a), label(b)] = counts.loc[label(b), label(a)] = len(pairs)
    chart(go.Figure(data=go.Heatmap(z=matrix.values, x=labels, y=labels, customdata=counts.values, zmin=-1, zmax=1,
                                    colorscale='RdBu', hovertemplate=f'%{{y}} × %{{x}}<br>{corr_sym}=%{{z:.2f}}<br>n=%{{customdata:.0f}}<extra></extra>')),
          'correlations')
    st.dataframe(counts, width='stretch')
    a, b = st.selectbox('Scatter pair', list(candidates), format_func=lambda pair: f'{label(pair[0])} × {label(pair[1])}')
    data = pd.DataFrame([(x.athlete_id, x.date.isoformat(), x.value, y.value) for x, y in candidates[a, b]],
                        columns=['Athlete ID', 'Date', label(a), label(b)])
    if data.empty:
        st.info('No same-date pairs for these two tests.')
    else:
        chart(px.scatter(data, x=label(a), y=label(b), hover_name='Athlete ID', hover_data=['Date'],
                         color_discrete_sequence=COLORS), 'scatter')


def _paired(w, rows):
    key, selected = series_selection(rows, 'pair_series', w, confirmed_only=True)
    if key is None:
        return
    dates = sorted({r.date for r in selected})
    if len(dates) < 2:
        st.info('At least two testing dates are required.')
        return
    c1, c2 = st.columns(2)
    pre = c1.selectbox('Pre date', dates)
    post = c2.selectbox('Post date', dates, index=len(dates)-1)
    if pre >= post:
        st.error('Post must be after pre.')
        return
    matched = [(athlete, pair[0].value, pair[-1].value) for athlete, pair in
               by_athlete(r for r in selected if r.date in (pre, post)).items() if len(pair) == 2]
    pre_vals = [r[1] for r in matched]
    post_vals = [r[2] for r in matched]
    dz = cohen_dz(pre_vals, post_vals)
    gz = hedges_gz(pre_vals, post_vals)
    rel = test_retest_reliability(pre_vals, post_vals)
    d = w.preferences.decimals
    table(pd.DataFrame([(a, b, c, c-b) for a, b, c in matched], columns=['Athlete ID', 'Pre', 'Post', 'Change']))
    metrics([('Paired athletes', len(matched)), ('Cohen’s dz', pretty(dz, d)), ('Hedges’ gz', pretty(gz, d))])
    if rel is not None:
        metrics([
            ('Empirical TE', f'{pretty(rel.te, d)} {key[1]}'),
            ('Empirical MDC95', f'{pretty(rel.mdc95, d)} {key[1]}'),
            ('Consistency ICC(3,1)', pretty(rel.icc_3_1, d)),
            ('TE CV (%)', pretty(rel.te_pct, d)),
        ])
        st.caption('Empirical TE/ICC assumes these two dates represent test–retest trials without true intervention change. Interpret accordingly.')
    if matched:
        slope_fig = go.Figure()
        for idx, (aid, v_pre, v_post) in enumerate(matched):
            slope_fig.add_trace(go.Scatter(
                x=[pre.isoformat(), post.isoformat()], y=[v_pre, v_post],
                mode='lines+markers', name=aid,
                line=dict(color=COLORS[idx % len(COLORS)], width=2.2),
                marker=dict(size=8),
            ))
        slope_fig.update_yaxes(title_text=f'Result ({key[1]})')
        slope_fig.update_xaxes(title_text='Comparison dates', type='category')
        chart(slope_fig, 'paired_slope', 320)
    st.caption(f'Unit: {key[1]}. dz and Hedges’ gz standardize post minus pre by the sample SD of paired differences. No statistical significance is inferred.')


def analytics(w, rows):
    hero('Performance analytics', 'ANALYSIS', 'Examine within-athlete change, peers, and matched observations.')
    if not rows:
        st.info('No observations in scope. Adjust filters or import data.')
        return
    views = {'Longitudinal': _longitudinal, 'Compare': _compare, 'Profile': _profile, 'Association': _associations, 'Pre/post': _paired}
    active = st.radio('Analysis view', list(views), horizontal=True, label_visibility='collapsed')
    views[active](w, rows)
    with st.expander('Statistical methodology'):
        for line in METHODOLOGY:
            st.write(line)


def team(w, rows):
    hero('Team monitoring', 'ANALYSIS', 'Track exposure and completion for a defined roster; compare one verified test at a time.')
    labels = sorted({a.team for a in w.athletes.values() if a.team})
    if not labels:
        st.info('Assign athletes to a team in the athlete directory. Unassigned records are not pooled into a team.')
        return
    selected_team = st.selectbox('Team', labels)
    team_roster = {p.athlete_id: p for p in w.athletes.values() if p.team == selected_team}
    sports = sorted({p.sport for p in team_roster.values() if p.sport})
    sport = st.selectbox('Team sport', ['All roster sports', *sports])
    if sport != 'All roster sports':
        team_roster = {key: p for key, p in team_roster.items() if p.sport == sport}
    globally_selected = set(st.session_state.get('global_athletes', []))
    if globally_selected:
        team_roster = {key: p for key, p in team_roster.items() if key in globally_selected}
    team_rows = [r for r in rows if r.athlete_id in team_roster]
    metrics([('Roster in scope', len(team_roster)), ('Athletes with data', len({r.athlete_id for r in team_rows})),
             ('Athlete-days', len({(r.date, r.athlete_id) for r in team_rows}))])
    st.caption('Team membership and positions describe the current roster, not historical assignments.')
    matched_squad = next((s for s in w.squads.values() if s.name == selected_team), None)
    linked_battery = next((b for b in w.batteries.values() if matched_squad and b.squad_id == matched_squad.squad_id), None)
    if linked_battery is None and team_roster:
        roster_sports = {p.sport for p in team_roster.values() if p.sport}
        linked_battery = next((b for b in w.batteries.values() if not b.squad_id and b.sport in roster_sports), None)
    if linked_battery is not None and team_roster:
        mat = battery_completion_matrix(list(team_roster.values()), team_rows, linked_battery)
        with st.container(border=True):
            st.subheader(f'Squad Battery Completion · {linked_battery.name}', anchor=False)
            metrics([
                ('Battery completion', f"{mat['overall_pct']:.0f}%"),
                ('Complete athletes', f"{mat['complete_athletes']}/{mat['total_athletes']}"),
                ('Required tests', len(mat['required_tests'])),
            ])
            page_link('academy', label='Open Academy & Maturation Hub', icon=':material/school:')
    if team_rows:
        _activity(team_rows, 'team_activity')
    days = Counter(aid for aid, _ in {(r.athlete_id, r.date) for r in team_rows})
    table(pd.DataFrame([(aid, p.position or 'Unassigned', days[aid]) for aid, p in sorted(team_roster.items())],
                       columns=['Athlete ID', 'Position', 'Testing days in scope']))
    completion_tests = sorted(w.catalog, key=lambda k: (k not in {r.series for r in team_rows}, k))
    completion = st.selectbox('Required test for completion', completion_tests, format_func=label)
    definition_in_scope = not (
        (st.session_state.get('global_categories') and w.catalog[completion].category not in st.session_state['global_categories'])
        or (st.session_state.get('global_tests') and completion[0] not in st.session_state['global_tests'])
        or (st.session_state.get('global_units') and completion[1] not in st.session_state['global_units'])
    )
    if not definition_in_scope:
        st.info('This completion test is excluded by a workspace filter. Include it before calculating completion.')
    if definition_in_scope and team_roster and st.checkbox('This test was required once for each scoped roster member during the filtered period.'):
        recipients = {r.athlete_id for r in team_rows if r.series == completion}
        sizes = pd.DataFrame([('Recorded', len(recipients)), ('No record', len(team_roster) - len(recipients))], columns=['Status', 'Athletes'])
        chart(bar_figure(sizes, x='Status', y='Athletes'), 'completion', 250)
        st.metric('Recorded completion', f'{len(recipients)/len(team_roster):.0%}')
    key, values = series_selection(team_rows, 'team_test', w)
    if key is None:
        return
    definition, confirmed = _status(w, key)
    if not confirmed:
        return
    trend(values, 'team_trend', confirmed=True)
    if not st.checkbox('I confirm the scoped roster is a comparable population for this test.', value=w.demo):
        return
    cohort = _distribution(values, 'team_box', 'Box plot')
    stats = describe(r.value for r in cohort.values())
    metrics([('Latest-result mean', f'{pretty(stats.mean, w.preferences.decimals)} {key[1]}'),
             ('Sample SD', f'{pretty(stats.sd, w.preferences.decimals)} {key[1]}' if stats.sd is not None else '—')])
    positions = {}
    for athlete, row in cohort.items():
        positions.setdefault(team_roster[athlete].position or 'Unassigned', []).append(row.value)
    table(pd.DataFrame([(p, d.n, d.mean if d.n >= 2 else None, d.sd) for p, v in sorted(positions.items()) if (d := describe(v)).n],
                       columns=['Position', 'Athletes', f'Mean ({key[1]})', f'SD ({key[1]})']))
    fences = iqr_fences((r.value for r in cohort.values()), w.preferences.minimum_cohort)
    table(pd.DataFrame([(aid, row.date.isoformat(), row.value, row.unit,
                         'Review' if fences and not fences[0] <= row.value <= fences[1] else '—') for aid, row in cohort.items()],
                       columns=['Athlete ID', 'Latest date', 'Result', 'Unit', 'IQR flag']))
    st.caption('Unranked snapshot: latest per athlete. IQR flag = outside Q1/Q3 ±1.5 IQR; requires enough athletes and nonzero IQR.')
    matrix = frame(values).pivot(index='athlete_id', columns='date', values='value')
    matrix = matrix.iloc[:40, -26:]
    chart(go.Figure(go.Heatmap(z=matrix.values, x=list(matrix.columns), y=list(matrix.index), colorscale='Blues',
                              colorbar={'title': key[1]}, hoverongaps=False)), 'team_heatmap', 395)
    st.caption('Heatmap: up to 40 athlete IDs and 26 latest dates. Blank cells mean no observation.')
