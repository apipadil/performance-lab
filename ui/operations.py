"""Observation entry, batch station entry, roster editing, and SQLite workspace operations."""
from dataclasses import replace
from datetime import date
import hashlib
import math
from pathlib import Path

import pandas as pd
import streamlit as st

from core.catalog import Athlete, ID_PATTERN, SESSION_TYPES, UNIVERSAL_CORE_TESTS, safe_label
from core.data import (
    FIELDS,
    LoadEntry,
    Result,
    WellnessEntry,
    Workspace,
    csv_bytes,
    frame,
    load_csv_bytes,
    parse_row,
    roster_csv_bytes,
    validate_csv,
    validate_load_csv,
    validate_roster_csv,
    validate_wellness_csv,
    wellness_csv_bytes,
    workspace_from_json,
    workspace_to_json,
)
from core.samples import load_real_sample_workspace, load_universal_starter_workspace
from core.storage import PRESETS, create_local_workspace, delete_workspace, list_workspaces, load_workspace
from ui.common import athlete_name, hero, is_read_only, issue_table, label, page_link, persist_if_local, pretty, records, table

_PRESET_LABELS = {
    'football_academy_elite': 'Football Academy & Elite (U-13 to First Team + NordBord/CMJ)',
    'basketball_tpu_athlete': 'Basketball & General Athlete — TPU Standard (U-13 to Senior)',
    'personal_training_wellness': 'Personal Training & General Fitness (Body Comp + Core/Fitness)',
    'multisport_blank': 'Multi-Sport Blank Starter',
}


def _announce(w: Workspace, message: str) -> None:
    w.changed()
    persist_if_local(w)
    st.toast(message, icon=':material/check_circle:')


def _read_only_notice(w: Workspace, action: str) -> None:
    if w.mode == 'real_sample':
        st.info(
            f'The Real Open-Data Sample (SoccerMon CC BY 4.0) is read-only. '
            f'Create or open a Local Club Workspace (SQLite) in Data & Workspaces to {action}.'
        )
    else:
        st.info(
            f'The fictional demo is read-only. '
            f'Open an empty workspace or create a Local Club Workspace (SQLite) in Data & Workspaces to {action}.'
        )
    page_link('data-management', label='Open Data & Workspaces', icon=':material/database:')


def _switch_workspace(new_workspace: Workspace, notice: str = '') -> None:
    epoch = st.session_state.get('upload_epoch', 0) + 1
    for key in list(st.session_state.keys()):
        if key != '_navigation':
            del st.session_state[key]
    st.session_state['workspace'] = new_workspace
    st.session_state['upload_epoch'] = epoch
    if notice:
        st.session_state['import_notice'] = notice


def _squad_label_for_athlete(w: Workspace, athlete: Athlete) -> str:
    if athlete.squad_id and athlete.squad_id in w.squads:
        return w.squads[athlete.squad_id].name
    return athlete.team


def _opt_cell_float(value) -> float | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if pd.isna(value):
        return None
    num = float(value)
    if not math.isfinite(num):
        raise ValueError('Numeric grid values must be finite.')
    return num


def _build_batch_load_entry(
    wl_date: date,
    aid: str,
    sess_type: str,
    sess_label: str,
    dur: float | None,
    rpe: float | None,
    dist: float | None,
    ex_load: LoadEntry | None,
) -> LoadEntry:
    if dur is not None and dur <= 0:
        raise ValueError(f'{aid}: Duration must be greater than 0.')
    if rpe is not None and not (0.0 <= rpe <= 10.0):
        raise ValueError(f'{aid}: RPE must be between 0 and 10.')
    if dist is not None and dist < 0.0:
        raise ValueError(f'{aid}: Total distance must be non-negative.')
    srpe = (dur * rpe) if (dur is not None and rpe is not None) else None
    if ex_load is not None:
        resolved_srpe = ex_load.srpe_au if (dur == ex_load.duration_min and rpe == ex_load.rpe) else srpe
        return replace(
            ex_load,
            duration_min=dur,
            rpe=rpe,
            srpe_au=resolved_srpe,
            total_distance_m=dist,
        )
    return LoadEntry(
        obs_date=wl_date,
        athlete_id=aid,
        session_type=sess_type,
        session_label=sess_label,
        duration_min=dur,
        rpe=rpe,
        srpe_au=srpe,
        total_distance_m=dist,
    )


def athletes_page(w: Workspace, rows):
    hero('Athlete directory', 'ROSTER', 'Manage club squads, maturation anthropometry, and testing profiles.')
    ids = w.ids()
    sport = st.selectbox('Sport filter', ['All', *sorted({item.sport for item in w.athletes.values() if item.sport})])
    query = st.text_input('Search by ID or name', placeholder='e.g. ATH-01').strip().casefold()
    visible = [
        athlete for athlete in ids
        if (sport == 'All' or w.athletes.get(athlete, Athlete(athlete)).sport == sport)
        and (query in athlete.casefold() or query in w.athletes.get(athlete, Athlete(athlete)).name.casefold())
    ]
    st.caption(f'{len(visible)} of {len(ids)} athlete profiles shown')
    if visible:
        athletes = [w.athletes.get(athlete, Athlete(athlete)) for athlete in visible]
        table(pd.DataFrame(
            [(p.athlete_id, p.name, p.sport, _squad_label_for_athlete(w, p), p.position) for p in athletes],
            columns=['Athlete ID', 'Name', 'Sport', 'Squad / Team', 'Position'],
        ))
        athlete_id = st.selectbox('Player profile', visible, format_func=lambda aid: athlete_name(w, aid))
        profile = w.athletes.get(athlete_id, Athlete(athlete_id))
        squad_disp = _squad_label_for_athlete(w, profile)
        if profile.name or squad_disp or profile.position:
            st.markdown(f"**{' · '.join(item for item in (profile.name or athlete_id, squad_disp, profile.position) if item)}**")
        optional = [
            ('Date of birth', profile.dob),
            ('Sex', profile.sex),
            ('Height (cm)', profile.height_cm),
            ('Sitting height (cm)', profile.sitting_height_cm),
            ('Anthropometry measured date', profile.anthro_measured_date),
            ('Body mass (kg)', profile.body_mass_kg),
            ('Father height (cm)', profile.father_height_cm),
            ('Mother height (cm)', profile.mother_height_cm),
            ('Notes', profile.notes),
        ]
        meta_bits = [f'{k}: {v}' for k, v in optional if v not in ('', None)]
        if meta_bits:
            st.caption(' · '.join(meta_bits))

        # Simple visual Target Scorecard (% of Benchmark Target) — intuitive for athletes & coaches
        athlete_rows = [row for row in rows if row.athlete_id == athlete_id]
        latest_by_series = {}
        for row in sorted(athlete_rows, key=lambda r: r.date):
            latest_by_series[row.series] = row
        scorecard_rows = []
        for series_key, latest_row in sorted(latest_by_series.items()):
            defn = w.catalog.get(series_key)
            if defn is None or defn.reference is None or defn.reference <= 0:
                continue
            if defn.direction == 'lower':
                if latest_row.value <= 0:
                    continue
                pct = 100.0 * (defn.reference / latest_row.value)
            else:
                pct = 100.0 * (latest_row.value / defn.reference)
            if defn.direction == 'neutral':
                status = 'Near Target' if 95.0 <= pct <= 105.0 else 'vs Reference'
            else:
                status = 'On / Above Target' if pct >= 100.0 else ('Close (85–99%)' if pct >= 85.0 else 'Developing')
            scorecard_rows.append({
                'Test': series_key[0],
                'Latest': f'{pretty(latest_row.value, w.preferences.decimals)} {series_key[1]}',
                'Target': f'{pretty(defn.reference, w.preferences.decimals)} {series_key[1]}',
                '% of Target': max(0.0, round(pct, 1)),
                'Status': status,
            })
        if scorecard_rows:
            st.subheader('Target scorecard')
            table(
                pd.DataFrame(scorecard_rows),
                column_config={
                    '% of Target': st.column_config.ProgressColumn(
                        '% of Target', format='%.0f%%', min_value=0, max_value=120
                    )
                },
            )

        st.subheader('Testing history')
        records(athlete_rows, w=w)
        page_link('analytics', label='Compare athletes in Performance Analytics', icon=':material/compare_arrows:')
    else:
        st.info('No athletes match. Clear your directory filters or add an athlete.')

    if is_read_only(w):
        _read_only_notice(w, 'add, edit, or import athlete profiles')
        return

    with st.expander('Add or edit athlete', expanded=not ids):
        target = st.selectbox('Profile to edit', ['', *ids], format_func=lambda value: value or 'New athlete', key='ath_edit_target')
        p = w.athletes.get(target, Athlete(target))
        sorted_squads = sorted(w.squads.values(), key=lambda s: (s.pathway_order, s.name, s.squad_id))
        squad_choices = ['', *[s.squad_id for s in sorted_squads]]
        with st.form(f'athlete_form_{target or "new"}'):
            athlete_id = st.text_input('Athlete ID (required)', value=p.athlete_id, max_chars=48, disabled=bool(target), key=f'a_id_{target}')
            name = st.text_input('Name (optional)', p.name, max_chars=96, key=f'a_name_{target}')
            c1, c2 = st.columns(2)
            sport_options = ['', *sorted(set(w.preferences.sports) | {a.sport for a in w.athletes.values() if a.sport})]
            sport_idx = sport_options.index(p.sport) if p.sport in sport_options else 0
            sport_value = (
                c1.text_input('Sport', p.sport, max_chars=60, key=f'a_sport_{target}')
                if len(sport_options) == 1
                else c1.selectbox('Sport', sport_options, index=sport_idx, key=f'a_sport_{target}')
            )
            if sorted_squads:
                default_sq = p.squad_id if p.squad_id in squad_choices else next(
                    (s.squad_id for s in sorted_squads if s.name == p.team), ''
                )
                selected_squad_id = c2.selectbox(
                    'Squad (syncs team)',
                    squad_choices,
                    index=squad_choices.index(default_sq),
                    format_func=lambda sid: f'{w.squads[sid].name} ({w.squads[sid].tier})' if sid in w.squads else 'Unassigned / Custom team',
                    key=f'a_squad_{target}',
                )
                custom_team = c2.text_input('Custom team (if no squad selected)', '' if selected_squad_id else p.team, max_chars=60, key=f'a_team_{target}')
            else:
                selected_squad_id = ''
                team_options = ['', *sorted(set(w.preferences.teams) | {a.team for a in w.athletes.values() if a.team})]
                team_idx = team_options.index(p.team) if p.team in team_options else 0
                custom_team = (
                    c2.text_input('Team', p.team, max_chars=60, key=f'a_team_{target}')
                    if len(team_options) == 1
                    else c2.selectbox('Team', team_options, index=team_idx, key=f'a_team_{target}')
                )
            position = c1.text_input('Position', p.position, max_chars=60, key=f'a_position_{target}')
            sex = c2.text_input('Sex (M / F, optional)', p.sex, max_chars=40, key=f'a_sex_{target}')
            dob = c1.date_input('Date of birth (optional)', p.dob, min_value=date(1900, 1, 1), max_value=date.today(),
                                format='YYYY-MM-DD', key=f'a_dob_{target}')
            anthro_date = c2.date_input('Anthropometry measured date (optional)', p.anthro_measured_date,
                                        min_value=date(1900, 1, 1), max_value=date.today(),
                                        format='YYYY-MM-DD', key=f'a_anthro_date_{target}')
            height = c1.text_input('Standing height in cm (optional)', '' if p.height_cm is None else str(p.height_cm), key=f'a_height_{target}')
            sitting_height = c2.text_input('Sitting height in cm (optional)', '' if p.sitting_height_cm is None else str(p.sitting_height_cm), key=f'a_sit_{target}')
            mass = c1.text_input('Body mass in kg (optional)', '' if p.body_mass_kg is None else str(p.body_mass_kg), key=f'a_mass_{target}')
            father_height = c1.text_input('Father height in cm (optional, %PAH)', '' if p.father_height_cm is None else str(p.father_height_cm), key=f'a_fh_{target}')
            mother_height = c2.text_input('Mother height in cm (optional, %PAH)', '' if p.mother_height_cm is None else str(p.mother_height_cm), key=f'a_mh_{target}')
            notes = st.text_area('Notes (optional)', p.notes, max_chars=800, key=f'a_notes_{target}')
            submit = st.form_submit_button('Save athlete', type='primary')
        if submit:
            try:
                athlete_id = athlete_id.strip()
                if not ID_PATTERN.fullmatch(athlete_id):
                    raise ValueError('Use a valid alphanumeric athlete ID; dots, underscores and hyphens are allowed after the first character.')
                if not target and athlete_id in ids:
                    raise ValueError('Athlete ID already exists. Select that profile to edit it.')
                team_value = w.squads[selected_squad_id].name if selected_squad_id in w.squads else custom_team.strip()
                final_sport = sport_value.strip() or (w.squads[selected_squad_id].sport if selected_squad_id in w.squads else '')
                if any(value.strip() and not value.strip().isprintable() for value in (name, final_sport, team_value, position, sex)):
                    raise ValueError('Profile labels must contain only printable text.')
                height_value, sitting_value, mass_value, father_value, mother_value = [
                    float(value) if value.strip() else None
                    for value in (height, sitting_height, mass, father_height, mother_height)
                ]
                for val in (height_value, sitting_value, mass_value, father_value, mother_value):
                    if val is not None and (not math.isfinite(val) or val <= 0):
                        raise ValueError('Anthropometric measurements must be positive, finite numbers.')
                if height_value is not None and sitting_value is not None and sitting_value >= height_value:
                    raise ValueError('Sitting height must be less than standing height.')
                w.athletes[athlete_id] = Athlete(
                    athlete_id=athlete_id,
                    name=name.strip(),
                    sport=final_sport,
                    team=team_value,
                    position=position.strip(),
                    dob=dob,
                    sex=sex.strip(),
                    height_cm=height_value,
                    body_mass_kg=mass_value,
                    notes=notes.strip(),
                    squad_id=selected_squad_id,
                    sitting_height_cm=sitting_value,
                    anthro_measured_date=anthro_date,
                    father_height_cm=father_value,
                    mother_height_cm=mother_value,
                )
            except ValueError as error:
                st.error(str(error))
            else:
                _announce(w, 'Athlete saved')
                st.rerun()

    with st.expander('Bulk Roster CSV Import / Export', expanded=False):
        st.caption('Import or export athlete profiles including squad links, DOB, sex, and parental heights. Missing values stay blank.')
        b1, b2 = st.columns(2)
        b1.download_button('Download roster CSV template', roster_csv_bytes([]), 'roster-template.csv', 'text/csv', on_click='ignore', key='dl_roster_tpl')
        b2.download_button('Export current roster CSV', roster_csv_bytes(w.athletes.values()), 'club-roster.csv', 'text/csv', on_click='ignore', disabled=not w.athletes, key='dl_roster_exp')
        uploaded_roster = st.file_uploader(
            'Upload a UTF-8 Roster CSV',
            type=['csv'],
            max_upload_size=2,
            key=f'roster_upload_{st.session_state.get("upload_epoch", 0)}',
        )
        if uploaded_roster is not None:
            validation = validate_roster_csv(uploaded_roster.getvalue(), uploaded_roster.name)
            issue_table(validation)
            if validation.valid:
                preview_df = pd.DataFrame(
                    [(a.athlete_id, a.name, a.squad_id, a.team, a.position, a.dob.isoformat() if a.dob else '', a.sex)
                     for a in validation.valid[:100]],
                    columns=['Athlete ID', 'Name', 'Squad ID', 'Team', 'Position', 'DOB', 'Sex'],
                )
                table(preview_df)
                conflicts = [a for a in validation.valid if a.athlete_id in w.athletes]
                overwrite_roster = True
                if conflicts:
                    overwrite_roster = st.checkbox(
                        f'Overwrite {len(conflicts)} existing athlete profile(s) with matching athlete_id',
                        value=False,
                        key=f'roster_overwrite_{uploaded_roster.file_id}_{w.revision}',
                    )
                review_ok = (
                    st.checkbox('I reviewed the validation issues; import valid roster rows.', value=False,
                                key=f'roster_ack_{uploaded_roster.file_id}_{w.revision}')
                    if validation.issues else True
                )
                if st.button('Import roster athletes', type='primary', disabled=not (overwrite_roster and review_ok), key='btn_import_roster'):
                    squad_by_name = {s.name: s.squad_id for s in w.squads.values()}
                    for incoming in validation.valid:
                        sq_id = incoming.squad_id
                        team_val = incoming.team
                        if sq_id and sq_id in w.squads:
                            team_val = w.squads[sq_id].name
                        elif not sq_id and team_val in squad_by_name:
                            sq_id = squad_by_name[team_val]
                        w.athletes[incoming.athlete_id] = replace(incoming, squad_id=sq_id, team=team_val)
                    st.session_state['upload_epoch'] = st.session_state.get('upload_epoch', 0) + 1
                    _announce(w, f'Imported {len(validation.valid)} athlete profile(s)')
                    st.rerun()


def _catalog_options(w: Workspace, simple_only: bool, include_key: tuple[str, str] | None = None) -> list[tuple[str, str]]:
    if simple_only:
        core_set = set(UNIVERSAL_CORE_TESTS) | {r.series for r in w.rows.values()}
        if include_key is not None:
            core_set.add(include_key)
        filtered = [k for k in w.catalog if k in core_set]
        if filtered:
            return sorted(filtered, key=lambda k: (k not in UNIVERSAL_CORE_TESTS, k[1] != w.preferences.default_unit, k))
    return sorted(w.catalog, key=lambda k: (k not in UNIVERSAL_CORE_TESTS, k[1] != w.preferences.default_unit, k))


def _entry(w, existing):
    simple_only = st.checkbox(
        'Show simple universal tests only (recommended)',
        value=True,
        key=f'entry_simple_{existing.key if existing else "new"}',
    )
    options = _catalog_options(w, simple_only, include_key=existing.series if existing else None)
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
            persist_if_local(w)
        except ValueError as error:
            st.error(str(error))
        else:
            st.toast('Observation saved', icon=':material/check_circle:')
            st.rerun()


def _squad_athletes_for_batch(w: Workspace) -> tuple[str, list[str]]:
    if w.squads:
        sorted_squads = sorted(w.squads.values(), key=lambda s: (s.pathway_order, s.name, s.squad_id))
        choices = ['__all__', *[s.squad_id for s in sorted_squads]]
        selected = st.selectbox(
            'Squad',
            choices,
            format_func=lambda sid: 'All Workspace Athletes' if sid == '__all__' else f'{w.squads[sid].name} ({w.squads[sid].tier})',
            key='batch_squad_select',
        )
        if selected == '__all__':
            return 'all', w.ids()
        squad_name = w.squads[selected].name
        return selected, sorted(
            aid for aid, a in w.athletes.items()
            if a.squad_id == selected or a.team == squad_name
        )
    teams = sorted({a.team for a in w.athletes.values() if a.team})
    if teams:
        selected_team = st.selectbox('Team', ['__all__', *teams],
                                     format_func=lambda t: 'All Workspace Athletes' if t == '__all__' else t,
                                     key='batch_team_select')
        if selected_team == '__all__':
            return 'all', w.ids()
        return f'team:{selected_team}', sorted(aid for aid, a in w.athletes.items() if a.team == selected_team)
    return 'all', w.ids()


def _station_batch_entry(w: Workspace) -> None:
    st.subheader('Station Batch Entry Grid', anchor=False)
    st.caption('Log a whole squad testing station or daily load/wellness check-in in one grid and save atomically.')
    mode = st.radio(
        'Station workflow',
        ['Physical Testing (Squad × Date × Test)', 'Daily Load / Wellness Quick Entry (Squad × Date)'],
        horizontal=True,
        key='batch_station_mode',
    )
    squad_tag, athlete_ids = _squad_athletes_for_batch(w)
    if not athlete_ids:
        st.info('No athletes in this squad yet. Add athletes in Athletes & Squads first.')
        return

    if mode.startswith('Physical Testing'):
        simple_batch = st.checkbox('Show simple universal tests only (recommended)', value=True, key='batch_simple_only')
        c1, c2 = st.columns([1, 2])
        batch_date = c1.date_input('Testing date', value=date.today(), min_value=date(1900, 1, 1),
                                   max_value=date(2100, 12, 31), format='YYYY-MM-DD', key='batch_phys_date')
        options = _catalog_options(w, simple_batch)
        batch_series = c2.selectbox('Test and unit', options, format_func=label, key='batch_phys_series')
        definition = w.catalog[batch_series]
        proto_text = definition.protocol.strip()
        if proto_text:
            st.caption(f'Documented protocol: {proto_text}')
        else:
            st.warning('Protocol is not documented for this test; saved entries remain unconfirmed for comparison.')

        grid_rows = []
        for aid in athlete_ids:
            profile = w.athletes.get(aid, Athlete(aid))
            existing = w.rows.get((aid, batch_series[0], batch_series[1], batch_date))
            grid_rows.append({
                'Athlete ID': aid,
                'Name': profile.name,
                'Existing Result': existing.value if existing else None,
                'New / Edited Result': None,
            })
        grid_df = pd.DataFrame(grid_rows)
        guard_sig = hashlib.sha1(
            f'{squad_tag}\0{batch_date.isoformat()}\0{batch_series[0]}\0{batch_series[1]}'.encode('utf-8')
        ).hexdigest()[:10]
        guard_suffix = f'{squad_tag}_{batch_date.isoformat()}_{guard_sig}_{w.revision}'
        editor_key = f'batch_phys_grid_{guard_suffix}'
        edited = st.data_editor(
            grid_df,
            hide_index=True,
            width='stretch',
            disabled=['Athlete ID', 'Name', 'Existing Result'],
            column_config={
                'Existing Result': st.column_config.NumberColumn(f'Existing ({batch_series[1]})', format='%.4g'),
                'New / Edited Result': st.column_config.NumberColumn(f'New / Edited ({batch_series[1]})', format='%.4g'),
            },
            key=editor_key,
        )

        pending_results: list[Result] = []
        parse_errors: list[str] = []
        range_warnings: list[str] = []
        for _, rec in edited.iterrows():
            aid = str(rec['Athlete ID'])
            try:
                val = _opt_cell_float(rec['New / Edited Result'])
            except ValueError as err:
                parse_errors.append(f'{aid}: {err}')
                continue
            if val is None:
                continue
            try:
                parsed, warnings = parse_row(
                    dict(zip(FIELDS, (batch_date.isoformat(), aid, batch_series[0], str(val), batch_series[1]))),
                    w.catalog,
                )
            except ValueError as err:
                parse_errors.append(f'{aid}: {err}')
            else:
                pending_results.append(parsed)
                for msg in warnings:
                    if msg.startswith('Outside'):
                        range_warnings.append(f'{aid}: {msg}')

        for err in parse_errors:
            st.error(err)

        conflicts = [r for r in pending_results if r.key in w.rows]
        preserve_confirmed = False
        if proto_text:
            preserve_confirmed = st.checkbox(
                'All entries in this session follow the documented protocol',
                value=False,
                key=f'batch_phys_proto_{guard_suffix}',
                help='Required to preserve confirmed comparability status; leaving unchecked revokes confirmation until reviewed.',
            )
        overwrite = True
        if conflicts:
            st.warning(f'{len(conflicts)} cell(s) match existing observations on {batch_date.isoformat()}.')
            overwrite = st.checkbox(
                f'Confirm overwrite of {len(conflicts)} existing observation(s)',
                value=False,
                key=f'batch_phys_overwrite_{guard_suffix}',
            )
        ack_range = True
        if range_warnings:
            st.warning('Review range flag(s): ' + '; '.join(range_warnings[:5]))
            ack_range = st.checkbox(
                'I reviewed entries outside the configured review range.',
                value=False,
                key=f'batch_phys_range_{guard_suffix}',
            )

        save_disabled = bool(parse_errors or not pending_results or not overwrite or not ack_range)
        if st.button('Save station testing session', type='primary', disabled=save_disabled, key='btn_save_batch_phys'):
            try:
                had_prior = any(r.series == batch_series for r in w.rows.values())
                w.upsert_observations(pending_results, overwrite=overwrite, preserve_confirmed=preserve_confirmed)
                if preserve_confirmed and proto_text and not had_prior:
                    w.confirmed.add(batch_series)
                persist_if_local(w)
            except ValueError as error:
                st.error(str(error))
            else:
                st.toast(f'Saved {len(pending_results)} observation(s)', icon=':material/check_circle:')
                st.rerun()
        return

    # Daily Load / Wellness Quick Entry
    c1, c2, c3 = st.columns(3)
    wl_date = c1.date_input('Session date', value=date.today(), min_value=date(1900, 1, 1),
                            max_value=date(2100, 12, 31), format='YYYY-MM-DD', key='batch_wl_date')
    sess_type = c2.selectbox('Session type', SESSION_TYPES, key='batch_wl_type')
    sess_label = c3.text_input('Session label', value='Main', max_chars=48, key='batch_wl_label').strip() or 'Main'

    wl_rows = []
    for aid in athlete_ids:
        profile = w.athletes.get(aid, Athlete(aid))
        ex_load = w.load_entries.get((wl_date, aid, sess_type, sess_label))
        ex_well = w.wellness_entries.get((wl_date, aid))
        wl_rows.append({
            'Athlete ID': aid,
            'Name': profile.name,
            'Duration (min)': ex_load.duration_min if ex_load else None,
            'RPE (0-10)': ex_load.rpe if ex_load else None,
            'Total Dist (m)': ex_load.total_distance_m if ex_load else None,
            'Sleep (1-5)': ex_well.sleep_quality if ex_well else None,
            'Fatigue (1-5)': ex_well.fatigue if ex_well else None,
            'Soreness (1-5)': ex_well.soreness if ex_well else None,
            'Stress (1-5)': ex_well.stress if ex_well else None,
            'Mood (1-5)': ex_well.mood if ex_well else None,
        })
    wl_df = pd.DataFrame(wl_rows)
    wl_editor_key = f'batch_wl_grid_{squad_tag}_{wl_date.isoformat()}_{sess_type}_{sess_label}_{w.revision}'
    edited_wl = st.data_editor(
        wl_df,
        hide_index=True,
        width='stretch',
        disabled=['Athlete ID', 'Name'],
        column_config={
            'Duration (min)': st.column_config.NumberColumn('Duration (min)', min_value=0.1, format='%.1f'),
            'RPE (0-10)': st.column_config.NumberColumn('RPE (0-10)', min_value=0.0, max_value=10.0, format='%.1f'),
            'Total Dist (m)': st.column_config.NumberColumn('Total Dist (m)', min_value=0.0, format='%.0f'),
            'Sleep (1-5)': st.column_config.NumberColumn('Sleep (1-5)', min_value=1.0, max_value=5.0, format='%.1f'),
            'Fatigue (1-5)': st.column_config.NumberColumn('Fatigue (1-5)', min_value=1.0, max_value=5.0, format='%.1f'),
            'Soreness (1-5)': st.column_config.NumberColumn('Soreness (1-5)', min_value=1.0, max_value=5.0, format='%.1f'),
            'Stress (1-5)': st.column_config.NumberColumn('Stress (1-5)', min_value=1.0, max_value=5.0, format='%.1f'),
            'Mood (1-5)': st.column_config.NumberColumn('Mood (1-5)', min_value=1.0, max_value=5.0, format='%.1f'),
        },
        key=wl_editor_key,
    )
    if st.button('Save daily load & wellness session', type='primary', key='btn_save_batch_wl'):
        try:
            if not safe_label(sess_label, 48):
                raise ValueError('Invalid session label.')
            new_loads: list[LoadEntry] = []
            new_wellness: list[WellnessEntry] = []
            for _, rec in edited_wl.iterrows():
                aid = str(rec['Athlete ID'])
                dur = _opt_cell_float(rec['Duration (min)'])
                rpe = _opt_cell_float(rec['RPE (0-10)'])
                dist = _opt_cell_float(rec['Total Dist (m)'])
                if any(v is not None for v in (dur, rpe, dist)):
                    ex_load = w.load_entries.get((wl_date, aid, sess_type, sess_label))
                    new_loads.append(_build_batch_load_entry(wl_date, aid, sess_type, sess_label, dur, rpe, dist, ex_load))

                sleep_q = _opt_cell_float(rec['Sleep (1-5)'])
                fatigue = _opt_cell_float(rec['Fatigue (1-5)'])
                soreness = _opt_cell_float(rec['Soreness (1-5)'])
                stress = _opt_cell_float(rec['Stress (1-5)'])
                mood = _opt_cell_float(rec['Mood (1-5)'])
                well_vals = (sleep_q, fatigue, soreness, stress, mood)
                if any(v is not None for v in well_vals):
                    for sub_val in well_vals:
                        if sub_val is not None and not (1.0 <= sub_val <= 5.0):
                            raise ValueError(f'{aid}: Wellness subscales must be between 1 and 5.')
                    ex_well = w.wellness_entries.get((wl_date, aid))
                    if ex_well is not None:
                        new_wellness.append(replace(
                            ex_well,
                            sleep_quality=sleep_q,
                            fatigue=fatigue,
                            soreness=soreness,
                            stress=stress,
                            mood=mood,
                        ))
                    else:
                        new_wellness.append(WellnessEntry(
                            obs_date=wl_date,
                            athlete_id=aid,
                            sleep_quality=sleep_q,
                            fatigue=fatigue,
                            soreness=soreness,
                            stress=stress,
                            mood=mood,
                        ))

            if not new_loads and not new_wellness:
                raise ValueError('Enter at least one load or wellness metric before saving.')
            for entry in new_loads:
                w.load_entries[entry.key] = entry
            for entry in new_wellness:
                w.wellness_entries[entry.key] = entry
            _announce(w, f'Saved {len(new_loads)} load and {len(new_wellness)} wellness entries')
        except ValueError as error:
            st.error(str(error))
        else:
            st.rerun()


def testing_page(w: Workspace, rows):
    hero('Testing & assessment', 'OPERATIONS', 'Enter individual observations, run squad station grids, or review universal test definitions.')
    with st.container(border=True):
        st.subheader('Test catalog', anchor=False)
        show_simple = st.checkbox(
            'Simple universal tests only (6 core tests + active tests)',
            value=True,
            key='testing_catalog_simple',
        )
        visible_keys = _catalog_options(w, show_simple)
        table(pd.DataFrame(
            [
                (
                    w.catalog[k].name,
                    w.catalog[k].category,
                    w.catalog[k].unit,
                    w.catalog[k].direction,
                    f'{pretty(w.catalog[k].reference, w.preferences.decimals)} {w.catalog[k].unit}' if w.catalog[k].reference is not None else '—',
                    'Documented' if w.catalog[k].protocol else 'Not set',
                )
                for k in visible_keys
            ],
            columns=['Test', 'Category', 'Unit', 'Direction', 'Target', 'Protocol'],
        ))
        page_link('settings', label='Manage test definitions and their comparison status', icon=':material/settings:')
    st.subheader('Observation history')
    records(rows, w=w)
    if is_read_only(w):
        _read_only_notice(w, 'enter, batch-log, or edit results')
        return
    action = st.segmented_control(
        'Observation action',
        ['Add', 'Station Batch Entry', 'Edit', 'Delete', 'CSV Batch'],
        default='Add',
        key='testing_action',
    )
    if action == 'Add':
        _entry(w, None)
    elif action == 'Station Batch Entry':
        _station_batch_entry(w)
    elif action == 'CSV Batch':
        page_link('data-management', label='Validate and import CSV batches in Data & Workspaces', icon=':material/upload_file:')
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
            proceed = st.checkbox('I confirm deletion of this observation.', key=f'delete_{row.key}')
            if st.button('Delete observation', disabled=not proceed):
                del w.rows[row.key]
                _announce(w, 'Observation deleted')
                st.rerun()


def _snapshot_controls(w: Workspace):
    with st.expander('Workspace snapshot (JSON v2 backup / v1 & v2 restore)', expanded=False):
        st.caption(
            'Save or restore a complete portable JSON v2 snapshot (observations, roster, squads, batteries, '
            'training load, wellness, availability, injury episodes, definitions, and preferences).'
        )
        snap_name = 'fictional-demo-snapshot.json' if w.demo else 'performance-lab-snapshot.json'
        st.download_button('Download workspace snapshot (.json)', workspace_to_json(w), snap_name, 'application/json', on_click='ignore')
        uploaded_snap = st.file_uploader('Restore a saved snapshot (.json v1 or v2)', type=['json'], max_upload_size=5,
                                         key=f'snap_upload_{st.session_state.get("upload_epoch", 0)}')
        if uploaded_snap is not None:
            confirm_restore = st.checkbox('Replace the current session workspace with this snapshot.', key=f'snap_ack_{uploaded_snap.file_id}')
            if st.button('Restore snapshot', type='primary', disabled=not confirm_restore):
                try:
                    restored = workspace_from_json(uploaded_snap.getvalue())
                    if restored.mode == 'local_db' and not restored.db_path:
                        restored.mode = 'memory'
                except ValueError as error:
                    st.error(str(error))
                else:
                    _switch_workspace(
                        restored,
                        f'Restored workspace snapshot · {len(restored.rows):,} observation(s) and {len(restored.athletes):,} athlete profile(s).',
                    )
                    st.toast('Workspace restored', icon=':material/check_circle:')
                    st.rerun()


def _workspace_manager(w: Workspace, reset) -> None:
    with st.container(border=True):
        st.subheader('Local Club Workspace Manager (SQLite)', anchor=False)
        mode_labels = {
            'local_db': f'Local Club Workspace (SQLite) · {w.db_path or "unsaved"}',
            'real_sample': 'Real Open-Data Sample (SoccerMon CC BY 4.0 · read-only)',
            'demo': 'Legacy Fictional Demo (sample.csv · read-only)',
            'memory': 'Empty / In-Memory Session (not persisted to SQLite)',
        }
        st.caption(f'Active workspace: **{mode_labels.get(w.mode, w.mode)}**')

        existing_dbs = list_workspaces()
        if existing_dbs:
            table(pd.DataFrame(
                [(item['slug'], item['brand'], item['athletes'], item['observations'], item['load_entries'], item['modified_iso'])
                 for item in existing_dbs],
                columns=['Slug', 'Club / Brand', 'Athletes', 'Tests', 'Load Entries', 'Modified (UTC)'],
            ))
            selected_path = st.selectbox(
                'Saved local SQLite workspaces',
                [item['path'] for item in existing_dbs],
                format_func=lambda p: next(
                    f"{i['brand']} ({i['slug']}.db · {i['athletes']} athletes)"
                    for i in existing_dbs if i['path'] == p
                ),
                key='ws_mgr_select',
            )
            c_open, c_del = st.columns(2)
            if c_open.button('Open selected SQLite workspace', type='primary', key='btn_open_sqlite_ws'):
                try:
                    loaded = load_workspace(Path(selected_path))
                except (FileNotFoundError, ValueError) as error:
                    st.error(str(error))
                else:
                    _switch_workspace(loaded, f'Opened Local Club Workspace: {loaded.preferences.brand}')
                    st.toast('Workspace opened', icon=':material/check_circle:')
                    st.rerun()
            chosen_slug = next(i['slug'] for i in existing_dbs if i['path'] == selected_path)
            confirm_del = c_del.checkbox(f'Confirm permanent deletion of {chosen_slug}.db', value=False, key=f'del_ws_ack_{chosen_slug}')
            if c_del.button('Delete selected workspace', disabled=not confirm_del, key='btn_del_sqlite_ws'):
                try:
                    deleting_active = w.db_path and Path(w.db_path).resolve() == Path(selected_path).resolve()
                    delete_workspace(Path(selected_path))
                    if deleting_active:
                        _switch_workspace(Workspace(mode='memory'), f'Deleted {chosen_slug}.db and switched to empty in-memory session.')
                    else:
                        st.session_state['import_notice'] = f'Deleted workspace {chosen_slug}.db.'
                except (FileNotFoundError, ValueError, OSError) as error:
                    st.error(str(error))
                else:
                    st.toast('SQLite workspace deleted', icon=':material/delete:')
                    st.rerun()
        else:
            st.caption('No saved local SQLite workspaces found yet. Create one below to persist club data locally.')

        st.markdown('**Create New Local Club Workspace (SQLite)**')
        nc1, nc2 = st.columns(2)
        new_name = nc1.text_input('Club / workspace name', placeholder='e.g. Northside FC Academy', max_chars=64, key='ws_create_name')
        preset = nc2.selectbox('Starter preset', list(PRESETS), format_func=lambda p: _PRESET_LABELS[p], key='ws_create_preset')
        if st.button('Create & open local SQLite workspace', type='primary', key='btn_create_sqlite_ws'):
            try:
                created = create_local_workspace(new_name, preset=preset)
            except ValueError as error:
                st.error(str(error))
            else:
                _switch_workspace(created, f'Created local SQLite workspace: {created.preferences.brand}')
                st.toast('Local workspace created', icon=':material/check_circle:')
                st.rerun()

        st.markdown('**Quick Sample & Mode Switchers**')
        s1, s2, s3, s4 = st.columns(4)
        if s1.button('Universal Multi-Date Starter', key='btn_mode_universal_demo'):
            _switch_workspace(load_universal_starter_workspace(), 'Switched to Universal Multi-Date Starter (6 universal tests across 4 weekly dates + sample.csv).')
            st.rerun()
        if s2.button('Real Open-Data (SoccerMon)', key='btn_mode_real_sample'):
            _switch_workspace(load_real_sample_workspace(), 'Switched to Real Open-Data Sample (SoccerMon CC BY 4.0).')
            st.rerun()
        if s3.button('Original sample.csv (11 rows)', key='btn_mode_legacy_demo'):
            reset(demo=True)
            st.rerun()
        if s4.button('Empty In-Memory Workspace', key='btn_mode_empty_mem'):
            reset(demo=False)
            st.rerun()


def data_page(w: Workspace, rows, reset):
    hero('Data & Workspaces', 'OPERATIONS', 'Open or create local SQLite club workspaces, import validated CSVs, and export backups.')
    _workspace_manager(w, reset)
    d1, d2 = st.columns(2)
    d1.download_button('Download empty CSV template', csv_bytes([]), 'testing-template.csv', 'text/csv', on_click='ignore')
    d2.download_button('Export filtered observations', csv_bytes(rows), 'filtered-observations.csv', 'text/csv',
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
    if w.mode == 'real_sample':
        st.info('The Real Open-Data Sample (SoccerMon CC BY 4.0) is read-only. Create or open a Local Club Workspace (SQLite) above to import your own CSVs.')
        return

    st.subheader('Import observations (5-column testing CSV)')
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
                    persist_if_local(w)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.session_state['upload_epoch'] = st.session_state.get('upload_epoch', 0) + 1
                    st.session_state['import_notice'] = f'Imported {len(validation.valid)} observation(s); {validation.rejected} rejected and not saved.'
                    st.toast('CSV import completed', icon=':material/check_circle:')
                    st.rerun()
        if validation.rejected:
            st.caption('Correct rejected rows in your local source CSV and upload again. To correct an accepted row, use Testing → Edit.')

    with st.expander('Training Load CSV Import / Export', expanded=False):
        st.caption('Import daily sRPE and/or GPS external load sessions. Matching keys can optionally merge GPS columns into existing sRPE sessions.')
        l1, l2 = st.columns(2)
        l1.download_button('Download training load CSV template', load_csv_bytes([]), 'training-load-template.csv', 'text/csv', on_click='ignore', key='dl_load_tpl')
        l2.download_button('Export training load CSV', load_csv_bytes(w.load_entries.values()), 'training-load.csv', 'text/csv', on_click='ignore', disabled=not w.load_entries, key='dl_load_exp')
        merge_gps = st.checkbox('Merge external GPS columns into matching existing sessions', value=False, key='load_merge_gps')
        uploaded_load = st.file_uploader('Upload a UTF-8 Training Load CSV', type=['csv'], max_upload_size=2, key=f'load_upload_{st.session_state.get("upload_epoch", 0)}')
        if uploaded_load is not None:
            load_val = validate_load_csv(uploaded_load.getvalue(), w.load_entries.keys(), uploaded_load.name, merge_gps=merge_gps)
            issue_table(load_val)
            if load_val.valid:
                load_ack = st.checkbox('I reviewed the load validation table; import valid sessions.', value=False,
                                       key=f'load_ack_{uploaded_load.file_id}_{int(merge_gps)}_{w.revision}') if load_val.issues else True
                if st.button('Import load entries', type='primary', disabled=not load_ack, key='btn_import_load'):
                    try:
                        w.add_load_entries(load_val.valid, merge_gps=merge_gps)
                        persist_if_local(w)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.session_state['upload_epoch'] = st.session_state.get('upload_epoch', 0) + 1
                        st.session_state['import_notice'] = f'Imported {len(load_val.valid)} training load session(s).'
                        st.toast('Training load CSV imported', icon=':material/check_circle:')
                        st.rerun()

    with st.expander('Wellness CSV Import / Export', expanded=False):
        st.caption('Import daily subjective wellness ratings (1–5 scales; 5 = best recovery/lowest fatigue/lowest soreness).')
        w1, w2 = st.columns(2)
        w1.download_button('Download wellness CSV template', wellness_csv_bytes([]), 'wellness-template.csv', 'text/csv', on_click='ignore', key='dl_well_tpl')
        w2.download_button('Export wellness CSV', wellness_csv_bytes(w.wellness_entries.values()), 'wellness.csv', 'text/csv', on_click='ignore', disabled=not w.wellness_entries, key='dl_well_exp')
        uploaded_well = st.file_uploader('Upload a UTF-8 Wellness CSV', type=['csv'], max_upload_size=2, key=f'well_upload_{st.session_state.get("upload_epoch", 0)}')
        if uploaded_well is not None:
            well_val = validate_wellness_csv(uploaded_well.getvalue(), w.wellness_entries.keys(), uploaded_well.name)
            issue_table(well_val)
            if well_val.valid:
                well_ack = st.checkbox('I reviewed the wellness validation table; import valid entries.', value=False,
                                       key=f'well_ack_{uploaded_well.file_id}_{w.revision}') if well_val.issues else True
                if st.button('Import wellness entries', type='primary', disabled=not well_ack, key='btn_import_well'):
                    for entry in well_val.valid:
                        w.wellness_entries[entry.key] = entry
                    st.session_state['upload_epoch'] = st.session_state.get('upload_epoch', 0) + 1
                    st.session_state['import_notice'] = f'Imported {len(well_val.valid)} wellness entries.'
                    _announce(w, 'Wellness CSV imported')
                    st.rerun()

    if st.session_state.get('import_notice'):
        st.success(st.session_state['import_notice'])
    page_link('testing', label='Correct an observation', icon=':material/edit:')
    with st.expander('Clear session / return to demo'):
        confirm = st.checkbox('I understand this clears the active tab session (saved SQLite files on disk remain intact).')
        c1, c2 = st.columns(2)
        if c1.button('Clear workspace', disabled=not confirm):
            reset(demo=False)
            st.rerun()
        if c2.button('Return to fictional demo', disabled=not confirm):
            reset(demo=True)
            st.rerun()
