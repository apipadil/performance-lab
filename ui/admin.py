"""Administrative controls, report preparation and in-app methodology."""
import streamlit as st

from core.catalog import CATEGORIES, DIRECTIONS, Preferences, TestDefinition
from core.data import split_series
from core.statistics import METHODOLOGY, UNITS, convert
from reports.exporters import FORMATS, export
from reports.model import KINDS, make_report
from ui.common import hero, label, metrics, records


def _parse_float(value):
    return float(value) if value.strip() else None


def _catalog(w):
    values = sorted(w.catalog)
    choice = st.selectbox('Test definition', [None, *values], format_func=lambda k: label(k) if k else '+ Register a new definition')
    existing = w.catalog.get(choice)
    item = existing or TestDefinition('', CATEGORIES[0], '', '')
    tag = str(choice)
    has_records = any(row.series == choice for row in w.rows.values())
    if has_records and item.protocol:
        st.info('The protocol is locked while observations exist. Use a new, versioned test name for a different procedure.')
    with st.form(f'definition_{tag}'):
        a, b, c = st.columns([2, 1, 1])
        name = a.text_input('Test name', item.name, max_chars=64, disabled=bool(existing), key=f'def_name_{tag}')
        unit = b.text_input('Test unit', item.unit, max_chars=16, disabled=bool(existing), key=f'def_unit_{tag}')
        category = c.selectbox('Category', CATEGORIES, index=CATEGORIES.index(item.category), key=f'def_cat_{tag}')
        description = st.text_input('Measurement description', item.description, max_chars=160, key=f'def_desc_{tag}')
        protocol = st.text_area('Protocol, equipment and version', item.protocol, max_chars=720,
                                disabled=has_records and bool(item.protocol), key=f'def_proto_{tag}')
        direction = st.selectbox('Metric direction', DIRECTIONS, index=DIRECTIONS.index(item.direction), key=f'def_direction_{tag}')
        a, b, c = st.columns(3)
        low = a.text_input('Review minimum (optional)', str(item.review_min) if item.review_min is not None else '', key=f'def_min_{tag}')
        high = b.text_input('Review maximum (optional)', str(item.review_max) if item.review_max is not None else '', key=f'def_max_{tag}')
        ref = c.text_input('Reference value (optional)', str(item.reference) if item.reference is not None else '', key=f'def_ref_{tag}')
        ref_source = st.text_input('Reference source and compatible population', item.reference_source, max_chars=240, key=f'def_refsrc_{tag}')
        a, b = st.columns([1, 3])
        sem = a.text_input('SEM (optional)', str(item.sem) if item.sem is not None else '', key=f'def_sem_{tag}')
        rel_source = b.text_input('Reliability source, unit and population', item.reliability_source, max_chars=240, key=f'def_relsrc_{tag}')
        saved = st.form_submit_button('Save definition', type='primary')
    if saved:
        try:
            w.save_definition(TestDefinition(name.strip(), category, unit.strip(), description.strip(), protocol.strip(), direction,
                                             _parse_float(low), _parse_float(high), _parse_float(ref), ref_source.strip(),
                                             _parse_float(sem), rel_source.strip()))
        except ValueError as error:
            st.error(str(error))
        else:
            st.toast('Test definition saved', icon=':material/check_circle:')
            st.rerun()
    if existing and has_records:
        st.subheader('Protocol comparability')
        st.text(f'Current protocol: {existing.protocol or "Not documented"}')
        st.caption('Confirm only if every current observation in this definition shares equipment, procedure and measurement scale. CSV cannot provide that evidence.')
        if choice in w.confirmed:
            st.success('Protocol confirmed for current observations.')
            if st.button('Revoke comparability confirmation'):
                w.confirmed.discard(choice)
                w.changed()
                st.rerun()
        elif item.protocol:
            approve = st.checkbox('I verified that all current observations for this definition follow the documented protocol.', key=f'proto_ack_{tag}_{w.revision}')
            if st.button('Confirm protocol comparability', disabled=not approve):
                w.confirmed.add(choice)
                w.changed()
                st.toast('Protocol confirmed', icon=':material/check_circle:')
                st.rerun()


def _prefs(w):
    p = w.preferences
    with st.form('preferences'):
        st.caption('These preferences last for this workspace. A default unit only sorts selectors; no stored result changes.')
        brand = st.text_input('Report branding', p.brand, max_chars=64)
        units = ['', *sorted({key[1] for key in w.catalog})]
        unit = st.selectbox('Default unit', units, index=units.index(p.default_unit), format_func=lambda s: s or 'None')
        sports = st.text_input('Sport categories (comma-separated)', ', '.join(p.sports), max_chars=450)
        teams = st.text_input('Team names (comma-separated)', ', '.join(p.teams), max_chars=450)
        minimum = st.number_input('Minimum comparison cohort', 3, 50, p.minimum_cohort,
                                  help='Used for peer scores, radar, correlations and outlier flags (IQR also requires at least four observations).')
        decimals = st.slider('Dashboard decimal places', 0, 6, p.decimals)
        save = st.form_submit_button('Save preferences', type='primary')
    if save:
        clean = lambda text: tuple(sorted({item.strip() for item in text.split(',') if item.strip() and item.strip().isprintable()}))
        if brand.strip() and not brand.strip().isprintable():
            st.error('Branding must be printable text.')
            return
        w.preferences = Preferences(brand.strip() or 'Performance Lab', unit, clean(sports), clean(teams), int(minimum), decimals)
        w.changed()
        st.toast('Workspace preferences saved', icon=':material/check_circle:')
        st.rerun()


def settings(w):
    hero('Workspace settings', 'CONFIGURATION', 'Manage test procedures, comparability, and display preferences.')
    with st.container(border=True):
        st.subheader('Appearance', anchor=False)
        st.markdown('Open the **⋮** menu at the top right. Under **Theme**, choose **Light**, **Dark**, or **System**. The choice affects the interface and interactive charts.')
    if w.demo:
        st.info('Demo definitions are read-only. Start an empty workspace to register tests and preferences.')
    else:
        control = st.radio('Settings section', ['Test definitions', 'Workspace preferences', 'Unit conversion'], horizontal=True)
        if control == 'Test definitions':
            _catalog(w)
        if control == 'Workspace preferences':
            _prefs(w)
        if control == 'Unit conversion':
            st.subheader('Explicit unit conversion')
            st.caption('Preview only. It does not change a definition or existing measurements. Verify the original protocol before entering a converted result.')
            a, b, c = st.columns(3)
            value = a.number_input('Value to convert', value=1.0, format='%g')
            source = b.selectbox('From', list(UNITS))
            target = c.selectbox('To', list(UNITS))
            if st.button('Calculate conversion'):
                try:
                    result = convert(value, source, target)
                    st.text(f'{value:g} {source} = {result:.8g} {target}')
                except ValueError as error:
                    st.error(str(error))


def reports_page(w, rows):
    hero('Reporting center', 'DELIVERABLES', 'Build an in-memory report from the current filters, then download it explicitly.')
    if not rows:
        st.info('No observations available for a report. Adjust filters or add data.')
        return
    kind = st.selectbox('Report type', KINDS)
    pairs = None
    if kind == 'Individual athlete':
        athlete = st.selectbox('Report athlete ID', sorted({r.athlete_id for r in rows}))
        rows = [row for row in rows if row.athlete_id == athlete]
    elif kind == 'Team snapshot':
        teams = sorted({p.team for p in w.athletes.values() if p.team})
        if not teams:
            st.info('Assign at least one team in the athlete directory.')
            return
        team = st.selectbox('Report team', teams)
        rows = [row for row in rows if (profile := w.athletes.get(row.athlete_id)) and profile.team == team]
        if not st.checkbox('I confirm these athletes form a comparable team population.', value=w.demo):
            st.info('Confirm the team population to prepare pooled statistics.')
            return
    if not rows:
        st.info('No records match the report scope.')
        return
    groups = split_series(rows)
    if kind in ('Pre/post comparison', 'Longitudinal performance'):
        key = st.selectbox('Report test and unit', list(groups), format_func=label)
        rows = groups[key]
        groups = {key: rows}
        if kind == 'Pre/post comparison':
            items = sorted({row.date for row in rows})
            if len(items) < 2:
                st.info('At least two dates in scope are required to select a pre/post pair.')
                return
            a, b = st.columns(2)
            pre = a.selectbox('Report pre date', items)
            post = b.selectbox('Report post date', items, index=len(items)-1)
            pairs = pre, post
    chart_key = st.selectbox('Report chart metric', list(groups), format_func=label, help='The printable chart uses exactly one test and unit.')
    include = st.checkbox('Include optional name, sport, team and position', help='Date of birth, sex, body size and notes are never included.')
    format_label = st.selectbox('Export format', [fmt.upper() for fmt in FORMATS])
    fmt = format_label.lower()
    metrics([('Rows in scope', len(rows)), ('Athlete IDs in scope', len({row.athlete_id for row in rows}))])
    st.caption('PDF, DOCX and PPTX show excerpts when tables are large. XLSX retains all filtered observations. Pre/post retains only athletes measured on both selected days.')
    with st.expander('Preview observation scope'):
        records(rows[:100])
    key = (w.revision, kind, pairs, chart_key, include, fmt, tuple(row.key for row in rows))
    last = st.session_state.get('rendered_report')
    if last is not None and last[0] != key:
        del st.session_state['rendered_report']
    if st.button(f'Prepare {format_label}', type='primary'):
        with st.spinner(f'Preparing {format_label} locally…'):
            try:
                report = make_report(rows, w, kind, include_metadata=include, pre_post=pairs, chart_series=chart_key)
                st.session_state['rendered_report'] = key, export(report, fmt), len(report.rows)
            except ValueError as error:
                st.error(str(error))
    generated = st.session_state.get('rendered_report')
    if generated and generated[0] == key:
        st.success(f'Report ready · {generated[2]:,} filtered observations.')
        prefix = 'fictional-demo-' if w.demo else ''
        st.download_button(f'Download {format_label}', generated[1], f'{prefix}performance-report.{fmt}', FORMATS[fmt], on_click='ignore')


def about():
    hero('About Performance Lab', 'REFERENCE', 'A local-first sports science workspace for reviewing test data.')
    st.subheader('Privacy and scope')
    st.write('Run on your own computer with the loopback binding. This application has no cloud account, database, telemetry or automatic persistence. A browser tab owns its own in-memory state. Downloads create files only when you explicitly save them. Do not put real athlete data into a remotely hosted preview.')
    st.write('Built-in results are fictional and isolated from real workspaces. Athlete IDs are preferable to names. Protect the source files and downloads; this application does not encrypt them or enforce access controls across local computer users.')
    st.subheader('Statistical methodology')
    for line in METHODOLOGY:
        st.write(line)
    st.subheader('Measurement comparability')
    st.write('Keep different procedures separate using distinct test names. The original CSV format cannot store protocol identity or repeat trials on the same date; confirm equivalence only after verifying the records. Team assignments are current metadata, not historical affiliations.')
