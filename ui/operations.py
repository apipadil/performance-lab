"""Observation entry, roster editing, and data operations."""
import math
from datetime import date

import pandas as pd
import streamlit as st

from core.catalog import Athlete, ID_PATTERN
from core.data import (FIELDS, Workspace, csv_bytes, frame, parse_row, validate_csv,
                       workspace_from_json, workspace_to_json)
from ui.common import hero, issue_table, label, page_link, records, table


def _announce(w, message):
    w.changed()
    st.toast(message, icon=':material/check_circle:')


def athletes_page(w: Workspace, rows):
    hero('Athlete directory', 'ROSTER', 'Find a profile, view testing history or open a side-by-side comparison.')
    ids = w.ids()
    sport = st.selectbox('Sport filter', ['All', *sorted({item.sport for item in w.athletes.values() if item.sport})])
    query = st.text_input('Search by ID or name', placeholder='e.g. ATH-01').strip().casefold()
    visible = [athlete for athlete in ids if (sport == 'All' or w.athletes.get(athlete, Athlete(athlete)).sport == sport)
               and (query in athlete.casefold() or query in w.athletes.get(athlete, Athlete(athlete)).name.casefold())]
    st.caption(f'{len(visible)} of {len(ids)} athlete profiles shown')
    if visible:
        athletes = [w.athletes.get(athlete, Athlete(athlete)) for athlete in visible]
        table(pd.DataFrame([(p.athlete_id, p.name, p.sport, p.team, p.position) for p in athletes],
                           columns=['Athlete ID', 'Name', 'Sport', 'Team', 'Position']))
        athlete_id = st.selectbox('Athlete profile', visible)
        profile = w.athletes.get(athlete_id, Athlete(athlete_id))
        if profile.name or profile.team or profile.position or profile.notes:
            st.text(' · '.join(item for item in (profile.name, profile.team, profile.position) if item))
        optional = [('Date of birth', profile.dob), ('Sex', profile.sex), ('Height (cm)', profile.height_cm),
                    ('Body mass (kg)', profile.body_mass_kg), ('Notes', profile.notes)]
        for key, value in optional:
            if value not in ('', None):
                st.text(f'{key}: {value}')
        st.subheader('Testing history')
        records(row for row in rows if row.athlete_id == athlete_id)
        page_link('analytics', label='Compare athletes in Performance Analytics', icon=':material/compare_arrows:')
    else:
        st.info('No athletes match. Clear your directory filters or add an athlete.')
    if w.demo:
        st.caption('Open an empty workspace in Data Management to add or edit athlete profiles.')
        return
    with st.expander('Add or edit athlete', expanded=not ids):
        target = st.selectbox('Profile to edit', ['', *ids], format_func=lambda value: value or 'New athlete')
        p = w.athletes.get(target, Athlete(target))
        with st.form(f'athlete_form_{target or "new"}'):
            athlete_id = st.text_input('Athlete ID (required)', value=p.athlete_id, max_chars=48, disabled=bool(target), key=f'a_id_{target}')
            name = st.text_input('Name (optional)', p.name, max_chars=96, key=f'a_name_{target}')
            c1, c2 = st.columns(2)
            sport_options = ['', *sorted(set(w.preferences.sports) | {a.sport for a in w.athletes.values() if a.sport})]
            team_options = ['', *sorted(set(w.preferences.teams) | {a.team for a in w.athletes.values() if a.team})]
            sport_value = c1.text_input('Sport', p.sport, max_chars=60, key=f'a_sport_{target}') if len(sport_options) == 1 else c1.selectbox('Sport', sport_options, index=sport_options.index(p.sport), key=f'a_sport_{target}')
            team = c2.text_input('Team', p.team, max_chars=60, key=f'a_team_{target}') if len(team_options) == 1 else c2.selectbox('Team', team_options, index=team_options.index(p.team), key=f'a_team_{target}')
            position = c1.text_input('Position', p.position, max_chars=60, key=f'a_position_{target}')
            sex = c2.text_input('Sex (optional)', p.sex, max_chars=40, key=f'a_sex_{target}')
            dob = c1.date_input('Date of birth (optional)', p.dob, min_value=date(1900, 1, 1), max_value=date.today(),
                                format='YYYY-MM-DD', key=f'a_dob_{target}')
            height = c1.text_input('Height in cm (optional)', '' if p.height_cm is None else str(p.height_cm), key=f'a_height_{target}')
            mass = c2.text_input('Body mass in kg (optional)', '' if p.body_mass_kg is None else str(p.body_mass_kg), key=f'a_mass_{target}')
            notes = st.text_area('Notes (optional)', p.notes, max_chars=800, key=f'a_notes_{target}')
            submit = st.form_submit_button('Save athlete', type='primary')
        if submit:
            try:
                athlete_id = athlete_id.strip()
                if not ID_PATTERN.fullmatch(athlete_id):
                    raise ValueError('Use a valid alphanumeric athlete ID; dots, underscores and hyphens are allowed after the first character.')
                if not target and athlete_id in ids:
                    raise ValueError('Athlete ID already exists. Select that profile to edit it.')
                if any(value.strip() and not value.strip().isprintable() for value in (name, sport_value, team, position, sex)):
                    raise ValueError('Profile labels must contain only printable text.')
                height_value, mass_value = [float(value) if value.strip() else None for value in (height, mass)]
                if any(value is not None and (not math.isfinite(value) or value <= 0) for value in (height_value, mass_value)):
                    raise ValueError('Height and mass must be positive, finite numbers.')
                w.athletes[athlete_id] = Athlete(athlete_id, name.strip(), sport_value.strip(), team.strip(), position.strip(),
                                                 dob, sex.strip(), height_value, mass_value, notes.strip())
            except ValueError as error:
                st.error(str(error))
            else:
                _announce(w, 'Athlete saved')
                st.rerun()


def _entry(w, existing):
    options = sorted(w.catalog, key=lambda k: (k[1] != w.preferences.default_unit, k))
    series = st.selectbox('Entry test and unit', options, format_func=label, index=options.index(existing.series) if existing else 0,
                          key=f'entry_series_{existing.key if existing else "new"}')
    definition = w.catalog[series]
    st.text(f'{definition.category} · {definition.description}')
    st.text(f'Protocol: {definition.protocol or "not documented; comparisons disabled"}')
    tag = str(existing.key) if existing else 'new'
    with st.form(f'observation_{tag}'):
        c1, c2 = st.columns(2)
        athlete = c1.text_input('Athlete ID', existing.athlete_id if existing else '', max_chars=48, key=f'entry_id_{tag}')
        day = c2.date_input('Observation date', existing.date if existing else date.today(),
                            min_value=date(1, 1, 1), max_value=date(9999, 12, 31), format='YYYY-MM-DD', key=f'entry_date_{tag}')
        value = c1.text_input(f'Result in {series[1]}', str(existing.value) if existing else '', key=f'entry_value_{tag}_{series[1]}')
        acknowledged = st.checkbox('I reviewed the value if it falls outside the configured range.', key=f'entry_review_{tag}')
        save = st.form_submit_button('Save changes' if existing else 'Add observation', type='primary')
    if save:
        try:
            result, warnings = parse_row(dict(zip(FIELDS, (day.isoformat(), athlete, series[0], value, series[1]))), w.catalog)
            if not acknowledged and any(message.startswith('Outside') for message in warnings):
                raise ValueError('Outside configured review range. Check the entry and acknowledge the review before saving.')
            w.add([result], replace=existing.key if existing else None)
        except ValueError as error:
            st.error(str(error))
        else:
            st.toast('Observation saved', icon=':material/check_circle:')
            st.rerun()


def testing_page(w: Workspace, rows):
    hero('Testing & assessment', 'OPERATIONS', 'Manage observations without altering the original source file.')
    with st.container(border=True):
        st.subheader('Test catalog', anchor=False)
        table(pd.DataFrame([(d.name, d.category, d.unit, d.direction, 'Documented' if d.protocol else 'Not set')
                            for d in w.catalog.values()], columns=['Test', 'Category', 'Unit', 'Direction', 'Protocol']))
        page_link('settings', label='Manage test definitions and their comparison status', icon=':material/settings:')
    st.subheader('Observation history')
    records(rows)
    if w.demo:
        st.info('The demo is read-only. Start a real workspace in Data Management to enter or edit results.')
        return
    action = st.segmented_control('Observation action', ['Add', 'Edit', 'Delete', 'Batch'], default='Add')
    if action == 'Add':
        _entry(w, None)
    elif action == 'Batch':
        page_link('data-management', label='Validate and import a CSV as a batch', icon=':material/upload_file:')
    elif action in ('Edit', 'Delete'):
        if not rows:
            st.info('No observations in the current scope.')
            return
        row_key = st.selectbox('Choose an observation', [row.key for row in rows],
                               format_func=lambda k: f'{k[0]} · {k[1]} · {k[2]} · {k[3]}')
        row = w.rows[row_key]
        if action == 'Edit':
            _entry(w, row)
        else:
            st.text(f'Deletion target: {row.athlete_id} · {row.test} · {row.unit} · {row.date.isoformat()}')
            proceed = st.checkbox('I confirm deletion of this in-memory observation.', key=f'delete_{row.key}')
            if st.button('Delete observation', disabled=not proceed):
                del w.rows[row.key]
                _announce(w, 'Observation deleted')
                st.rerun()


def _snapshot_controls(w: Workspace):
    with st.expander('Workspace snapshot (local JSON save / restore)', expanded=False):
        st.caption('Save or restore your complete in-memory session (observations, roster, custom definitions, SEM, confirmations, and preferences) as a local JSON file. Nothing is written to disk automatically.')
        snap_name = 'fictional-demo-snapshot.json' if w.demo else 'performance-lab-snapshot.json'
        st.download_button('Download workspace snapshot (.json)', workspace_to_json(w), snap_name, 'application/json', on_click='ignore')
        uploaded_snap = st.file_uploader('Restore a saved snapshot (.json)', type=['json'], max_upload_size=5,
                                         key=f'snap_upload_{st.session_state.get("upload_epoch", 0)}')
        if uploaded_snap is not None:
            confirm_restore = st.checkbox('Replace the current in-memory workspace with this snapshot.', key=f'snap_ack_{uploaded_snap.file_id}')
            if st.button('Restore snapshot', type='primary', disabled=not confirm_restore):
                try:
                    restored = workspace_from_json(uploaded_snap.getvalue())
                except ValueError as error:
                    st.error(str(error))
                else:
                    epoch = st.session_state.get('upload_epoch', 0) + 1
                    for key in list(st.session_state.keys()):
                        if key != '_navigation':
                            del st.session_state[key]
                    st.session_state['workspace'] = restored
                    st.session_state['upload_epoch'] = epoch
                    st.session_state['import_notice'] = f'Restored workspace snapshot · {len(restored.rows):,} observation(s) and {len(restored.athletes):,} athlete profile(s).'
                    st.toast('Workspace restored', icon=':material/check_circle:')
                    st.rerun()


def data_page(w: Workspace, rows, reset):
    hero('Data management', 'OPERATIONS', 'Validate, review and download records without writing uploaded data to disk.')
    st.download_button('Download empty CSV template', csv_bytes([]), 'testing-template.csv', 'text/csv', on_click='ignore')
    st.download_button('Export filtered observations', csv_bytes(rows), 'filtered-observations.csv', 'text/csv',
                       on_click='ignore', disabled=not rows)
    with st.expander('Preview current selection'):
        records(rows)
    _snapshot_controls(w)
    if w.demo:
        st.info('Demo observations are fictional. Starting a real workspace removes only the in-memory demo data.')
        if st.button('Start empty workspace', type='primary'):
            reset(demo=False)
            st.rerun()
        return
    st.subheader('Import observations')
    st.caption('UTF-8 · 2,000,000 bytes max · date, athlete_id, test, value, unit · one result per athlete/test/unit/day.')
    uploaded = st.file_uploader('Upload a UTF-8 CSV', type=['csv'], max_upload_size=2, key=f'upload_{st.session_state.get("upload_epoch", 0)}')
    if uploaded is not None:
        validation = validate_csv(uploaded.getvalue(), w.catalog, w.rows, uploaded.name)
        issue_table(validation)
        if validation.valid:
            with st.expander('Valid rows preview', expanded=True):
                table(frame(validation.valid[:100]))
                st.caption('Preview: up to 100 valid rows. Accepted records will be appended, not written over existing results.')
            review = st.checkbox('I reviewed the rejected rows and warnings; import only the valid records.',
                                 value=False, key=f'import_ack_{uploaded.file_id}_{w.revision}') if validation.issues else True
            if st.button('Import valid records', type='primary', disabled=not review):
                try:
                    w.add(validation.valid)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.session_state['upload_epoch'] = st.session_state.get('upload_epoch', 0) + 1
                    st.session_state['import_notice'] = f'Imported {len(validation.valid)} observation(s); {validation.rejected} rejected and not saved.'
                    st.toast('CSV import completed', icon=':material/check_circle:')
                    st.rerun()
        if validation.rejected:
            st.caption('Correct rejected rows in your local source CSV and upload again. To correct an accepted row, use Testing → Edit.')
    if st.session_state.get('import_notice'):
        st.success(st.session_state['import_notice'])
    page_link('testing', label='Correct an observation', icon=':material/edit:')
    with st.expander('Clear workspace / return to demo'):
        confirm = st.checkbox('I understand this clears observations, athlete profiles and settings from this tab.')
        c1, c2 = st.columns(2)
        if c1.button('Clear workspace', disabled=not confirm):
            reset(demo=False)
            st.rerun()
        if c2.button('Return to fictional demo', disabled=not confirm):
            reset(demo=True)
            st.rerun()
