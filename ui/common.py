"""Shared Streamlit framing, filter state and chart defaults."""
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from core.catalog import comparable
from core.data import Workspace, frame, select, split_series
from core.storage import save_workspace

ROOT = Path(__file__).resolve().parents[1]
COLORS = ['#397ff2', '#0b9c7a', '#db8b27', '#9764dd', '#d84a6d', '#15a2b6', '#7586a6']


def label(key: tuple[str, str]) -> str:
    return f'{key[0]} · {key[1]}'


def athlete_name(w: Workspace | None, athlete_id: str) -> str:
    """Return the athlete's real name when recorded, falling back to athlete_id."""
    if w is None:
        return athlete_id
    profile = w.athletes.get(athlete_id)
    if profile and profile.name.strip():
        return profile.name.strip()
    return athlete_id


def pretty(value, decimals=2):
    if value is None:
        return '—'
    return f'{value:.{decimals}f}' if value == 0 or abs(value) >= 10**(-decimals) else f'{value:.4g}'


def table(data, **kwargs):
    st.dataframe(data, hide_index=True, width='stretch', **kwargs)


def records(rows, w: Workspace | None = None):
    data = frame(rows)
    if w is not None and not data.empty:
        data['athlete_id'] = data['athlete_id'].map(lambda aid: athlete_name(w, aid))
    table(data, column_config={'date': 'Date', 'athlete_id': 'Athlete' if w is not None else 'Athlete ID', 'test': 'Test', 'value': 'Result', 'unit': 'Unit'})


def metrics(pairs):
    for col, (label_, value) in zip(st.columns(len(pairs)), pairs):
        col.metric(label_, value, border=True)


def hero(title: str, section: str, caption: str):
    st.html(f'<div class="lab-eyebrow">PERFORMANCE LAB <span> / </span> {section}</div>')
    st.title(title, anchor=False)
    st.caption(caption)


def style():
    st.html(ROOT / 'styles' / 'lab.css')


def page_link(path, **kwargs):
    nav = st.session_state.get('_navigation')
    if isinstance(nav, dict) and path in nav:
        st.page_link(nav[path], **kwargs)


def is_read_only(w: Workspace) -> bool:
    """Return True when the workspace is a read-only demo or real open-data sample."""
    return bool(w.demo or w.mode == 'real_sample')


def bar_figure(data, **kwargs):
    return px.bar(data, color_discrete_sequence=COLORS, **kwargs)


def chart(fig, key, height=340):
    fig.update_layout(
        height=height,
        margin=dict(l=15, r=18, t=24, b=20),
        legend_title_text='',
        font=dict(family='Inter, sans-serif'),
        hoverlabel=dict(namelength=-1),
    )
    st.plotly_chart(fig, key=key, width='stretch', config={'displaylogo': False, 'scrollZoom': False})


def trend(rows, key, *, confirmed=False, mdc: float | None = None, baseline: float | None = None, show_ewma: bool = False, w: Workspace | None = None):
    from core.statistics import ewma

    data = frame(rows)
    data['date'] = data['date'].astype(str)
    units = data['unit'].unique()
    if len(units) != 1 or data['test'].nunique() != 1:
        raise ValueError('Choose one test and unit per chart.')
    color_col = 'athlete_id'
    if w is not None:
        data['athlete_display'] = data['athlete_id'].map(lambda aid: athlete_name(w, aid))
        color_col = 'athlete_display'
    fig = (px.line(data, x='date', y='value', color=color_col, markers=True, color_discrete_sequence=COLORS)
           if confirmed else px.scatter(data, x='date', y='value', color=color_col, color_discrete_sequence=COLORS))
    if confirmed and mdc is not None and baseline is not None:
        fig.add_hrect(
            y0=baseline - mdc, y1=baseline + mdc,
            fillcolor='rgba(57, 127, 242, 0.11)', line_width=0,
            annotation_text='Baseline ± MDC95', annotation_position='top left',
            annotation_font_size=11,
        )
        fig.add_hline(y=baseline, line_dash='dot', line_color='rgba(117, 134, 166, 0.65)', line_width=1.2)
    if confirmed and show_ewma and data['athlete_id'].nunique() == 1 and len(data) >= 3:
        ordered = data.sort_values('date')
        smoothed = ewma(ordered['value'].tolist(), span=min(4, len(ordered)))
        fig.add_scatter(
            x=ordered['date'], y=smoothed, mode='lines',
            name='EWMA trend', line=dict(color='#0b9c7a', width=2.2, dash='dash'),
        )
    fig.update_xaxes(type='date', title_text='Testing date')
    fig.update_yaxes(title_text=f'Result ({units[0]})')
    chart(fig, key)


def series_selection(rows, key, workspace: Workspace, *, confirmed_only=False):
    groups = split_series(rows)
    if confirmed_only:
        groups = {series: values for series, values in groups.items()
                  if comparable(workspace.catalog[series], workspace.confirmed)}
    if not groups:
        st.info('No matching observations. Adjust the workspace filters or add data.')
        return None, []
    options = sorted(groups, key=lambda k: (k[1] != workspace.preferences.default_unit, k))
    selected = st.selectbox('Test and unit', options, format_func=label, key=key)
    return selected, groups[selected]


def shared_filters(w: Workspace):
    data = list(w.rows.values())
    with st.sidebar.expander('Workspace filters', expanded=False):
        def options(values):
            return sorted(set(values))
        st.caption('Empty selections mean all. Applies to dashboards, history and report scope.')
        squad_names = [s.name for s in sorted(w.squads.values(), key=lambda s: (s.pathway_order, s.name))]
        extra_teams = sorted({a.team for a in w.athletes.values() if a.team and a.team not in squad_names})
        squad_options = [*squad_names, *extra_teams]
        pending_gs = st.session_state.pop('_pending_global_squads', None)
        if pending_gs is not None:
            st.session_state['global_squads'] = [item for item in pending_gs if item in squad_options]
        elif 'global_squads' in st.session_state:
            cleaned_gs = [item for item in st.session_state['global_squads'] if item in squad_options]
            if cleaned_gs != list(st.session_state['global_squads']):
                st.session_state['global_squads'] = cleaned_gs
        squads = st.multiselect('Filter squads / teams', squad_options, key='global_squads')
        athletes = st.multiselect('Filter athletes', w.ids(), format_func=lambda aid: athlete_name(w, aid), key='global_athletes')
        categories = st.multiselect('Filter categories', options(w.catalog[row.series].category for row in data), key='global_categories')
        tests = st.multiselect('Filter tests', options(row.test for row in data), key='global_tests')
        units = st.multiselect('Filter units', options(row.unit for row in data), key='global_units')
        dates = None
        if data and st.checkbox('Limit by date', key='global_use_dates'):
            start, end = min(row.date for row in data), max(row.date for row in data)
            selection = st.date_input('Testing date range', (start, end), min_value=start, max_value=end,
                                      format='YYYY-MM-DD', key='global_dates')
            if len(selection) == 2:
                dates = selection
            else:
                st.caption('Choose an end date to apply the date filter.')
        filtered = select(data, athletes=athletes, dates=dates, categories=categories, tests=tests, units=units, catalog=w.catalog)
        if squads:
            squad_set = set(squads)
            allowed_ids = {
                aid for aid, profile in w.athletes.items()
                if profile.team in squad_set or (profile.squad_id in w.squads and w.squads[profile.squad_id].name in squad_set)
            }
            filtered = [row for row in filtered if row.athlete_id in allowed_ids]
        st.caption(f'{len(filtered):,} of {len(data):,} observations in scope')
    return filtered


def persist_if_local(w: Workspace) -> None:
    """Persist workspace changes to SQLite only when operating in local_db mode with a file path."""
    if w.mode == 'local_db' and w.db_path:
        save_workspace(w)


def issue_table(result):
    metrics((('Valid records', len(result.valid)), ('Rejected records', result.rejected), ('Review flags', result.warnings)))
    if result.issues:
        table(pd.DataFrame([asdict(issue) for issue in result.issues]))
