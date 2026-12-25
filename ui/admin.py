"""Administrative controls, academy/workload settings, report preparation, and IDP/FASE Lab exports."""
from dataclasses import replace
from datetime import date

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitAPIException

from core.catalog import (
    BilateralPair,
    CATEGORIES,
    DIRECTIONS,
    ID_PATTERN,
    LoadThresholds,
    Preferences,
    SQUAD_TIERS,
    Squad,
    TestBattery,
    TestDefinition,
    TestingWindow,
    safe_label,
)
from core.data import split_series
from core.statistics import (
    METHODOLOGY,
    UNITS,
    convert,
    eccentric_utilization_ratio,
    estimate_1rm,
    limb_symmetry_index,
    signal_to_noise,
)
from reports.exporters import FORMATS, export
from reports.idp import build_idp_pdf, build_squad_batch_zip, export_faselab_coach_lab_csv
from reports.model import KINDS, make_report
from ui.common import hero, is_read_only, label, metrics, page_link, persist_if_local, pretty, records, table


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
            persist_if_local(w)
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
                persist_if_local(w)
                st.rerun()
        elif item.protocol:
            approve = st.checkbox('I verified that all current observations for this definition follow the documented protocol.', key=f'proto_ack_{tag}_{w.revision}')
            if st.button('Confirm protocol comparability', disabled=not approve):
                w.confirmed.add(choice)
                w.changed()
                persist_if_local(w)
                st.toast('Protocol confirmed', icon=':material/check_circle:')
                st.rerun()


def _update_global_squads(transform) -> None:
    if 'global_squads' not in st.session_state:
        return
    current = list(st.session_state['global_squads'])
    updated = transform(current)
    if updated == current:
        return
    try:
        st.session_state['global_squads'] = updated
    except StreamlitAPIException:
        st.session_state['_pending_global_squads'] = updated


def _squads_settings(w):
    st.subheader('Squads & Pathway')
    st.caption('Define Academy and Elite squads with pathway order (0 = youngest academy group through senior/first team).')
    ordered = sorted(w.squads.values(), key=lambda s: (s.pathway_order, s.name, s.squad_id))
    if ordered:
        table(pd.DataFrame(
            [(s.squad_id, s.name, s.tier, s.sport, s.pathway_order) for s in ordered],
            columns=['Squad ID', 'Name', 'Tier', 'Sport', 'Pathway Order'],
        ))
    choice = st.selectbox(
        'Squad to edit',
        ['', *[s.squad_id for s in ordered]],
        format_func=lambda sid: f'{w.squads[sid].name} ({w.squads[sid].tier})' if sid in w.squads else '+ Register a new squad',
        key='set_sq_target',
    )
    existing = w.squads.get(choice)
    item = existing or Squad('', '', SQUAD_TIERS[0], '', len(ordered) + 1)
    tag = choice or 'new'
    with st.form(f'squad_form_{tag}'):
        c1, c2 = st.columns(2)
        sq_id = c1.text_input('Squad ID (slug, required)', item.squad_id, max_chars=48, disabled=bool(existing), key=f'sq_id_{tag}')
        sq_name = c2.text_input('Squad name (required)', item.name, max_chars=64, key=f'sq_name_{tag}')
        sq_tier = c1.selectbox('Tier', SQUAD_TIERS, index=SQUAD_TIERS.index(item.tier), key=f'sq_tier_{tag}')
        sq_sport = c2.text_input('Sport (optional)', item.sport, max_chars=64, key=f'sq_sport_{tag}')
        sq_order = st.number_input('Pathway order', min_value=0, max_value=100, value=int(item.pathway_order), step=1, key=f'sq_order_{tag}')
        saved = st.form_submit_button('Save squad', type='primary')
    if saved:
        try:
            sid = sq_id.strip()
            name = sq_name.strip()
            sport = sq_sport.strip()
            if not ID_PATTERN.fullmatch(sid):
                raise ValueError('Squad ID must start with an alphanumeric character and use up to 48 ASCII letters, digits, dots, underscores, or hyphens.')
            if not safe_label(name, 64):
                raise ValueError('Enter a valid squad name (up to 64 printable characters).')
            if sport and not safe_label(sport, 64):
                raise ValueError('Enter a valid sport label (up to 64 printable characters).')
            if not existing and sid in w.squads:
                raise ValueError('Squad ID already exists. Select it above to edit.')
            if any(s.name.casefold() == name.casefold() and s.squad_id != sid for s in w.squads.values()):
                raise ValueError('Another squad already uses that name.')
            old_name = existing.name if existing else ''
            w.squads[sid] = Squad(sid, name, sq_tier, sport, int(sq_order))
            for aid, ath in list(w.athletes.items()):
                if ath.squad_id == sid:
                    w.athletes[aid] = replace(ath, team=name)
            updated_teams = {
                (name if (old_name and t == old_name) else t)
                for t in w.preferences.teams
            } | {s.name for s in w.squads.values()}
            w.preferences = replace(w.preferences, teams=tuple(sorted(t for t in updated_teams if t)))
            if old_name and old_name != name:
                _update_global_squads(
                    lambda gs: list(dict.fromkeys((name if item == old_name else item) for item in gs))
                )
            w.changed()
            persist_if_local(w)
        except ValueError as error:
            st.error(str(error))
        else:
            st.toast('Squad saved', icon=':material/check_circle:')
            st.rerun()
    if existing:
        ack_del = st.checkbox(f'Confirm removing squad {existing.name} (athletes stay in roster as unassigned)', key=f'sq_del_ack_{tag}_{w.revision}')
        if st.button('Remove squad', disabled=not ack_del, key=f'btn_del_sq_{tag}'):
            old_name = existing.name
            del w.squads[choice]
            for bid, bat in list(w.batteries.items()):
                if bat.squad_id == choice:
                    w.batteries[bid] = replace(bat, squad_id='')
            for aid, ath in list(w.athletes.items()):
                if ath.squad_id == choice or ath.team == old_name:
                    w.athletes[aid] = replace(
                        ath,
                        squad_id='' if ath.squad_id == choice else ath.squad_id,
                        team='',
                    )
            w.preferences = replace(
                w.preferences,
                teams=tuple(sorted(t for t in w.preferences.teams if t != old_name)),
            )
            _update_global_squads(lambda gs: [item for item in gs if item != old_name])
            w.changed()
            persist_if_local(w)
            st.toast('Squad removed', icon=':material/delete:')
            st.rerun()


def _windows_batteries_settings(w):
    st.subheader('Testing Windows')
    windows = sorted(w.windows.values(), key=lambda win: (win.start_date, win.window_id))
    if windows:
        table(pd.DataFrame(
            [(win.window_id, win.name, win.start_date.isoformat(), win.end_date.isoformat(), win.notes) for win in windows],
            columns=['Window ID', 'Name', 'Start Date', 'End Date', 'Notes'],
        ))
    win_choice = st.selectbox(
        'Testing window to edit',
        ['', *[win.window_id for win in windows]],
        format_func=lambda wid: w.windows[wid].name if wid in w.windows else '+ Register a new testing window',
        key='set_win_target',
    )
    ex_win = w.windows.get(win_choice)
    win_item = ex_win or TestingWindow('', '', date.today(), date.today(), '')
    w_tag = win_choice or 'new'
    with st.form(f'win_form_{w_tag}'):
        c1, c2 = st.columns(2)
        wid = c1.text_input('Window ID (required)', win_item.window_id, max_chars=48, disabled=bool(ex_win), key=f'win_id_{w_tag}')
        wname = c2.text_input('Window name (required)', win_item.name, max_chars=64, key=f'win_name_{w_tag}')
        wstart = c1.date_input('Start date', win_item.start_date, format='YYYY-MM-DD', key=f'win_start_{w_tag}')
        wend = c2.date_input('End date', win_item.end_date, format='YYYY-MM-DD', key=f'win_end_{w_tag}')
        wnotes = st.text_input('Notes (optional)', win_item.notes, max_chars=240, key=f'win_notes_{w_tag}')
        win_saved = st.form_submit_button('Save testing window', type='primary')
    if win_saved:
        try:
            wid_s = wid.strip()
            wname_s = wname.strip()
            if not ID_PATTERN.fullmatch(wid_s):
                raise ValueError('Invalid window ID.')
            if not safe_label(wname_s, 64):
                raise ValueError('Enter a valid testing window name.')
            if not ex_win and wid_s in w.windows:
                raise ValueError('Window ID already exists.')
            if any(win.name.casefold() == wname_s.casefold() and win.window_id != wid_s for win in w.windows.values()):
                raise ValueError('Another testing window already uses that name.')
            if wend < wstart:
                raise ValueError('Window end date must be on or after start date.')
            w.windows[wid_s] = TestingWindow(wid_s, wname_s, wstart, wend, wnotes.strip())
            w.changed()
            persist_if_local(w)
        except ValueError as error:
            st.error(str(error))
        else:
            st.toast('Testing window saved', icon=':material/check_circle:')
            st.rerun()

    st.divider()
    st.subheader('Testing Batteries')
    batteries = sorted(w.batteries.values(), key=lambda b: (b.name, b.battery_id))
    if batteries:
        table(pd.DataFrame(
            [(b.battery_id, b.name, w.squads[b.squad_id].name if b.squad_id in w.squads else (b.squad_id or 'All'), b.sport, len(b.tests))
             for b in batteries],
            columns=['Battery ID', 'Name', 'Squad', 'Sport', 'Tests Required'],
        ))
    bat_choice = st.selectbox(
        'Testing battery to edit',
        ['', *[b.battery_id for b in batteries]],
        format_func=lambda bid: w.batteries[bid].name if bid in w.batteries else '+ Register a new testing battery',
        key='set_bat_target',
    )
    ex_bat = w.batteries.get(bat_choice)
    bat_item = ex_bat or TestBattery('', '', '', '', ())
    b_tag = bat_choice or 'new'
    sorted_sq_ids = [s.squad_id for s in sorted(w.squads.values(), key=lambda s: (s.pathway_order, s.name, s.squad_id))]
    sq_choices = ['', *sorted_sq_ids]
    catalog_keys = sorted(w.catalog)
    with st.form(f'bat_form_{b_tag}'):
        c1, c2 = st.columns(2)
        bid = c1.text_input('Battery ID (required)', bat_item.battery_id, max_chars=48, disabled=bool(ex_bat), key=f'bat_id_{b_tag}')
        bname = c2.text_input('Battery name (required)', bat_item.name, max_chars=64, key=f'bat_name_{b_tag}')
        sq_idx = sq_choices.index(bat_item.squad_id) if bat_item.squad_id in sq_choices else 0
        bsquad = c1.selectbox(
            'Linked squad (optional)',
            sq_choices,
            index=sq_idx,
            format_func=lambda sid: w.squads[sid].name if sid in w.squads else 'Any squad (by sport)',
            key=f'bat_sq_{b_tag}',
        )
        bsport = c2.text_input('Sport (optional)', bat_item.sport, max_chars=64, key=f'bat_sport_{b_tag}')
        btests = st.multiselect(
            'Required tests',
            catalog_keys,
            default=[t for t in bat_item.tests if t in w.catalog],
            format_func=label,
            key=f'bat_tests_{b_tag}',
        )
        bat_saved = st.form_submit_button('Save testing battery', type='primary')
    if bat_saved:
        try:
            bid_s = bid.strip()
            bname_s = bname.strip()
            bsport_s = bsport.strip()
            if not ID_PATTERN.fullmatch(bid_s):
                raise ValueError('Invalid battery ID.')
            if not safe_label(bname_s, 64):
                raise ValueError('Enter a valid battery name.')
            if bsport_s and not safe_label(bsport_s, 64):
                raise ValueError('Enter a valid sport label.')
            if not ex_bat and bid_s in w.batteries:
                raise ValueError('Battery ID already exists.')
            if any(b.name.casefold() == bname_s.casefold() and b.battery_id != bid_s for b in w.batteries.values()):
                raise ValueError('Another testing battery already uses that name.')
            if not btests:
                raise ValueError('Select at least one required test for the battery.')
            w.batteries[bid_s] = TestBattery(bid_s, bname_s, bsquad, bsport_s, tuple(btests))
            w.changed()
            persist_if_local(w)
        except ValueError as error:
            st.error(str(error))
        else:
            st.toast('Testing battery saved', icon=':material/check_circle:')
            st.rerun()


def _bilateral_thresholds_settings(w):
    st.subheader('Bilateral Asymmetry Pairs')
    pairs = sorted(w.bilateral_pairs.values(), key=lambda p: (p.label, p.pair_id))
    if pairs:
        table(pd.DataFrame(
            [(p.pair_id, p.label, p.left_test, p.right_test, p.unit, p.review_threshold_pct) for p in pairs],
            columns=['Pair ID', 'Label', 'Left Test', 'Right Test', 'Unit', 'Review Threshold (%)'],
        ))
    pair_choice = st.selectbox(
        'Bilateral pair to edit',
        ['', *[p.pair_id for p in pairs]],
        format_func=lambda pid: w.bilateral_pairs[pid].label if pid in w.bilateral_pairs else '+ Register a new bilateral pair',
        key='set_pair_target',
    )
    ex_pair = w.bilateral_pairs.get(pair_choice)
    p_tag = pair_choice or 'new'
    catalog_keys = sorted(w.catalog)
    with st.form(f'pair_form_{p_tag}'):
        c1, c2 = st.columns(2)
        pid = c1.text_input('Pair ID (required)', ex_pair.pair_id if ex_pair else '', max_chars=48, disabled=bool(ex_pair), key=f'pair_id_{p_tag}')
        plabel = c2.text_input('Display label (required)', ex_pair.label if ex_pair else '', max_chars=64, key=f'pair_label_{p_tag}')
        left_default = (ex_pair.left_test, ex_pair.unit) if ex_pair and (ex_pair.left_test, ex_pair.unit) in w.catalog else catalog_keys[0]
        right_default = (ex_pair.right_test, ex_pair.unit) if ex_pair and (ex_pair.right_test, ex_pair.unit) in w.catalog else catalog_keys[min(1, len(catalog_keys) - 1)]
        left_sel = c1.selectbox('Left limb test', catalog_keys, index=catalog_keys.index(left_default), format_func=label, key=f'pair_left_{p_tag}')
        right_sel = c2.selectbox('Right limb test', catalog_keys, index=catalog_keys.index(right_default), format_func=label, key=f'pair_right_{p_tag}')
        thresh = st.number_input('Asymmetry review threshold (%)', min_value=1.0, max_value=100.0,
                                 value=float(ex_pair.review_threshold_pct) if ex_pair else 15.0, step=1.0, key=f'pair_thresh_{p_tag}')
        pair_saved = st.form_submit_button('Save bilateral pair', type='primary')
    if pair_saved:
        try:
            pid_s = pid.strip()
            plabel_s = plabel.strip()
            if not ID_PATTERN.fullmatch(pid_s):
                raise ValueError('Invalid pair ID.')
            if not safe_label(plabel_s, 64):
                raise ValueError('Enter a valid bilateral pair label.')
            if not ex_pair and pid_s in w.bilateral_pairs:
                raise ValueError('Pair ID already exists.')
            if left_sel == right_sel:
                raise ValueError('Left and right tests must be distinct definitions.')
            if left_sel[1] != right_sel[1]:
                raise ValueError('Left and right tests must use the exact same unit.')
            w.bilateral_pairs[pid_s] = BilateralPair(pid_s, plabel_s, left_sel[0], right_sel[0], left_sel[1], float(thresh))
            w.changed()
            persist_if_local(w)
        except ValueError as error:
            st.error(str(error))
        else:
            st.toast('Bilateral pair saved', icon=':material/check_circle:')
            st.rerun()

    st.divider()
    st.subheader('Load, ACWR & Growth Thresholds')
    st.caption('Descriptive review thresholds only. Ratios and z-scores never predict injury or provide clinical clearance.')
    lt = w.preferences.load_thresholds
    with st.form('load_thresholds_form'):
        c1, c2, c3 = st.columns(3)
        acwr_low = c1.number_input('ACWR low bound', min_value=0.1, max_value=2.0, value=float(lt.acwr_low), step=0.05)
        acwr_elev = c2.number_input('ACWR elevated bound', min_value=0.2, max_value=3.0, value=float(lt.acwr_elevated), step=0.05)
        acwr_high = c3.number_input('ACWR high spike bound', min_value=0.3, max_value=4.0, value=float(lt.acwr_high), step=0.05)
        c4, c5 = st.columns(2)
        wow_ramp = c4.number_input('Week-over-week ramp flag (%)', min_value=1.0, max_value=200.0, value=float(lt.wow_ramp_pct), step=1.0)
        monotony_hi = c5.number_input('High monotony flag', min_value=0.5, max_value=10.0, value=float(lt.monotony_high), step=0.1)
        c6, c7 = st.columns(2)
        well_z = c6.number_input('Wellness z-score drop flag (<= 0)', min_value=-5.0, max_value=0.0, value=float(lt.wellness_z_drop), step=0.1)
        growth_spurt = c7.number_input('Rapid growth flag (cm/yr)', min_value=1.0, max_value=30.0, value=float(lt.growth_spurt_cm_yr), step=0.5)
        lt_saved = st.form_submit_button('Save load & growth thresholds', type='primary')
    if lt_saved:
        if not (0.0 < acwr_low <= acwr_elev <= acwr_high):
            st.error('ACWR thresholds must satisfy 0 < low <= elevated <= high.')
        else:
            w.preferences = replace(
                w.preferences,
                load_thresholds=LoadThresholds(
                    acwr_high=float(acwr_high),
                    acwr_elevated=float(acwr_elev),
                    acwr_low=float(acwr_low),
                    wow_ramp_pct=float(wow_ramp),
                    monotony_high=float(monotony_hi),
                    wellness_z_drop=float(well_z),
                    growth_spurt_cm_yr=float(growth_spurt),
                ),
            )
            w.changed()
            persist_if_local(w)
            st.toast('Thresholds saved', icon=':material/check_circle:')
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
        w.preferences = Preferences(
            brand.strip() or 'Performance Lab',
            unit,
            clean(sports),
            clean(teams),
            int(minimum),
            decimals,
            load_thresholds=p.load_thresholds,
        )
        w.changed()
        persist_if_local(w)
        st.toast('Workspace preferences saved', icon=':material/check_circle:')
        st.rerun()


def _calculators(w):
    st.subheader('Sport science calculators')
    st.caption('Transparent reference calculators. Results are preview-only and never overwrite stored observations.')
    d = w.preferences.decimals
    c1, c2 = st.columns(2)
    with c1.container(border=True):
        st.markdown('**Eccentric Utilization Ratio (EUR)**')
        cmj = st.number_input('CMJ height (same unit)', min_value=0.01, value=38.0, format='%g', key='calc_cmj')
        sj = st.number_input('Squat Jump height (same unit)', min_value=0.01, value=34.0, format='%g', key='calc_sj')
        eur = eccentric_utilization_ratio(cmj, sj)
        st.metric('EUR (CMJ / SJ)', pretty(eur, d))
    with c2.container(border=True):
        st.markdown('**Limb Symmetry Index (LSI)**')
        left = st.number_input('Left limb value', min_value=0.01, value=285.0, format='%g', key='calc_left')
        right = st.number_input('Right limb value', min_value=0.01, value=300.0, format='%g', key='calc_right')
        lsi = limb_symmetry_index(left, right)
        st.metric('LSI (%)', f"{pretty(lsi['lsi_pct'], d)}%")
        st.caption(f"Asymmetry: {pretty(lsi['asymmetry_pct'], d)}% · Stronger side: {lsi['dominant']}")
    c3, c4 = st.columns(2)
    with c3.container(border=True):
        st.markdown('**1RM Estimator (Epley & Brzycki)**')
        load = st.number_input('Load lifted (kg or lb)', min_value=0.1, value=100.0, format='%g', key='calc_load')
        reps = int(st.number_input('Repetitions (1–15)', min_value=1, max_value=15, value=5, step=1, key='calc_reps'))
        est = estimate_1rm(load, reps)
        st.text(f"Epley: {pretty(est['epley'], d)} · Brzycki: {pretty(est['brzycki'], d)}")
    with c4.container(border=True):
        st.markdown('**Signal-to-Noise (SWC / SEM)**')
        swc_in = st.number_input('SWC (0.2 × between-athlete SD)', min_value=0.001, value=1.2, format='%g', key='calc_swc')
        err_in = st.number_input('SEM or Typical Error', min_value=0.001, value=0.8, format='%g', key='calc_sem')
        ratio, rating = signal_to_noise(swc_in, err_in)
        st.metric('SWC / Error', pretty(ratio, d))
        st.caption(rating)


def settings(w):
    hero('Workspace settings', 'CONFIGURATION', 'Manage test procedures, squads, batteries, thresholds, and display preferences.')
    with st.container(border=True):
        st.subheader('Appearance', anchor=False)
        st.markdown('Open the **⋮** menu at the top right. Under **Theme**, choose **Light**, **Dark**, or **System**. The choice affects the interface and interactive charts.')
    if is_read_only(w):
        if w.demo:
            st.info('Demo definitions are read-only. Start an empty workspace or create a Local Club Workspace (SQLite) in Data & Workspaces to register tests and preferences.')
        else:
            st.info('Real Open-Data Sample definitions are read-only. Create or open a Local Club Workspace (SQLite) in Data & Workspaces to configure squads, batteries, tests, and thresholds.')
        page_link('data-management', label='Open Data & Workspaces', icon=':material/database:')
        return

    sections = [
        'Test definitions',
        'Squads & Pathway',
        'Testing Windows & Batteries',
        'Bilateral Pairs & Thresholds',
        'Workspace preferences',
        'Unit conversion',
        'Sport science calculators',
    ]
    control = st.radio('Settings section', sections, horizontal=True, key='settings_section')
    if control == 'Test definitions':
        _catalog(w)
    elif control == 'Squads & Pathway':
        _squads_settings(w)
    elif control == 'Testing Windows & Batteries':
        _windows_batteries_settings(w)
    elif control == 'Bilateral Pairs & Thresholds':
        _bilateral_thresholds_settings(w)
    elif control == 'Workspace preferences':
        _prefs(w)
    elif control == 'Unit conversion':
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
    elif control == 'Sport science calculators':
        _calculators(w)


def _known_athlete_ids(w) -> list[str]:
    ids = set(w.athletes)
    ids.update(r.athlete_id for r in w.rows.values())
    ids.update(e.athlete_id for e in w.load_entries.values())
    ids.update(e.athlete_id for e in w.wellness_entries.values())
    ids.update(e.athlete_id for e in w.availability_entries.values())
    ids.update(ep.athlete_id for ep in w.injury_episodes.values())
    return sorted(ids)


def _squads_with_members(w) -> list[str]:
    names: list[str] = []
    for s in sorted(w.squads.values(), key=lambda item: (item.pathway_order, item.name)):
        if any(a.squad_id == s.squad_id or a.team == s.name for a in w.athletes.values()):
            if s.name not in names:
                names.append(s.name)
    for team_name in sorted({a.team for a in w.athletes.values() if a.team}):
        if team_name not in names:
            names.append(team_name)
    return names


def _idp_and_bridge_section(w, rows) -> None:
    known_ids = _known_athlete_ids(w)
    if not known_ids:
        return
    prefix = 'fictional-demo-' if w.demo else ''
    st.divider()
    st.subheader('Club Deliverables: Player IDP, Squad Batch (.zip) & FASE Lab Bridge', anchor=False)
    st.info(
        'Privacy boundary: raw date of birth, biological sex, parental heights, and free-text notes are NEVER '
        'included in 1-Page Player IDP PDFs, Squad Batch ZIP archives, or FASE Lab CSV exports.'
    )

    with st.container(border=True):
        st.markdown('**1-Page Player IDP (PDF)**')
        st.caption('Single-page A4 report covering testing progression vs MDC95, bilateral asymmetry, optional maturation/bio-band, and optional 28-day load & availability.')
        idp_aid = st.selectbox('IDP athlete ID', known_ids, key='idp_athlete_id')
        c1, c2, c3 = st.columns(3)
        inc_id = c1.checkbox('Include athlete identity', value=False, key='idp_inc_identity')
        inc_mat = c2.checkbox('Include maturation summary', value=True, key='idp_inc_maturation')
        inc_wl = c3.checkbox('Include 28-day load & availability', value=True, key='idp_inc_workload')
        idp_key = (w.revision, idp_aid, inc_id, inc_mat, inc_wl)
        if st.button('Prepare 1-Page Player IDP PDF', type='primary', key='btn_prep_idp'):
            with st.spinner('Rendering 1-page Player IDP PDF locally…'):
                try:
                    pdf_bytes = build_idp_pdf(
                        w,
                        idp_aid,
                        include_identity=inc_id,
                        include_maturation=inc_mat,
                        include_workload=inc_wl,
                    )
                    st.session_state['rendered_idp'] = (idp_key, pdf_bytes)
                except ValueError as error:
                    st.error(str(error))
        idp_ready = st.session_state.get('rendered_idp')
        if idp_ready and idp_ready[0] == idp_key:
            st.download_button(
                'Download 1-Page Player IDP PDF',
                idp_ready[1],
                f'{prefix}{idp_aid}_IDP.pdf',
                'application/pdf',
                on_click='ignore',
                key='dl_idp_pdf',
            )

    with st.container(border=True):
        st.markdown('**Squad Batch IDP (.zip)**')
        st.caption('Bundles one 1-page Player IDP PDF per athlete in the selected squad plus a squad_summary.xlsx workbook.')
        squad_names = _squads_with_members(w)
        if squad_names:
            batch_squad = st.selectbox('Squad for batch IDP', squad_names, key='batch_idp_squad')
            b1, b2, b3 = st.columns(3)
            b_id = b1.checkbox('Include athlete identity', value=False, key='batch_idp_identity')
            b_mat = b2.checkbox('Include maturation summary', value=True, key='batch_idp_maturation')
            b_wl = b3.checkbox('Include 28-day load & availability', value=True, key='batch_idp_workload')
            batch_key = (w.revision, batch_squad, b_id, b_mat, b_wl)
            if st.button('Prepare Squad Batch IDP (.zip)', type='primary', key='btn_prep_batch_idp'):
                with st.spinner('Generating Squad Batch IDP archive locally…'):
                    try:
                        zip_bytes = build_squad_batch_zip(
                            w,
                            batch_squad,
                            include_identity=b_id,
                            include_maturation=b_mat,
                            include_workload=b_wl,
                        )
                        st.session_state['rendered_batch_idp'] = (batch_key, zip_bytes)
                    except ValueError as error:
                        st.error(str(error))
            batch_ready = st.session_state.get('rendered_batch_idp')
            if batch_ready and batch_ready[0] == batch_key:
                slug = batch_squad.lower().replace(' ', '-')
                st.download_button(
                    'Download Squad Batch IDP (.zip)',
                    batch_ready[1],
                    f'{prefix}{slug}_IDP_Batch.zip',
                    'application/zip',
                    on_click='ignore',
                    key='dl_batch_idp_zip',
                )
        else:
            st.caption('Assign athletes to a squad or team in Athletes & Squads to generate a Squad Batch IDP archive.')

    with st.container(border=True):
        st.markdown('**FASE Lab Coach Lab Bridge (.csv)**')
        st.caption('Exports latest paired NordBord Hamstring (Left/Right N, asymmetry %) and Countermovement Jump (cm) in FASE Lab Coach Lab schema. Defaults to anonymized athlete_id.')
        use_real_names = st.checkbox(
            'Export real athlete names instead of anonymized athlete_id (opt-in)',
            value=False,
            key='faselab_real_names',
        )
        if use_real_names:
            st.warning('Real athlete names will be written to the player_name column. Keep this export strictly local and private.')
        scoped_ids = {r.athlete_id for r in rows}
        faselab_bytes, proto_warnings = export_faselab_coach_lab_csv(
            w,
            athlete_ids=scoped_ids,
            use_real_names=use_real_names,
        )
        for warn_msg in proto_warnings:
            st.warning(warn_msg)
        has_faselab_rows = len(faselab_bytes.strip().splitlines()) > 1
        if not rows:
            st.caption('No testing observations in the current filter scope. Adjust sidebar filters to export FASE Lab rows.')
        elif not has_faselab_rows:
            st.caption('No NordBord Hamstring or Countermovement Jump observations found in the current filter scope.')
        st.download_button(
            'Download FASE Lab Coach Lab Bridge (.csv)',
            faselab_bytes,
            f'{prefix}faselab-coach-lab-bridge.csv',
            'text/csv',
            on_click='ignore',
            disabled=not (rows and has_faselab_rows),
            key='dl_faselab_csv',
        )


def reports_page(w, rows):
    hero('Reporting center', 'DELIVERABLES', 'Build in-memory testing reports, 1-page Player IDPs, Squad Batch archives, and FASE Lab exports.')
    if not rows:
        st.info('No observations available for a report. Adjust filters or add data.')
    else:
        kind = st.selectbox('Report type', KINDS)
        pairs = None
        scoped_rows = list(rows)
        if kind == 'Individual athlete':
            athlete = st.selectbox('Report athlete ID', sorted({r.athlete_id for r in scoped_rows}))
            scoped_rows = [row for row in scoped_rows if row.athlete_id == athlete]
        elif kind == 'Team snapshot':
            teams = sorted({p.team for p in w.athletes.values() if p.team})
            if not teams:
                st.info('Assign at least one team in the athlete directory.')
                scoped_rows = []
            else:
                team = st.selectbox('Report team', teams)
                scoped_rows = [row for row in scoped_rows if (profile := w.athletes.get(row.athlete_id)) and profile.team == team]
                if not st.checkbox('I confirm these athletes form a comparable team population.', value=w.demo):
                    st.info('Confirm the team population to prepare pooled statistics.')
                    scoped_rows = []
        if scoped_rows:
            groups = split_series(scoped_rows)
            can_render = True
            if kind in ('Pre/post comparison', 'Longitudinal performance'):
                key = st.selectbox('Report test and unit', list(groups), format_func=label)
                scoped_rows = groups[key]
                groups = {key: scoped_rows}
                if kind == 'Pre/post comparison':
                    items = sorted({row.date for row in scoped_rows})
                    if len(items) < 2:
                        st.info('At least two dates in scope are required to select a pre/post pair.')
                        can_render = False
                    else:
                        a, b = st.columns(2)
                        pre = a.selectbox('Report pre date', items)
                        post = b.selectbox('Report post date', items, index=len(items) - 1)
                        pairs = pre, post
            if can_render:
                chart_key = st.selectbox('Report chart metric', list(groups), format_func=label, help='The printable chart uses exactly one test and unit.')
                include = st.checkbox('Include optional name, sport, team and position', help='Date of birth, sex, body size and notes are never included.')
                format_label = st.selectbox('Export format', [fmt.upper() for fmt in FORMATS])
                fmt = format_label.lower()
                metrics([('Rows in scope', len(scoped_rows)), ('Athlete IDs in scope', len({row.athlete_id for row in scoped_rows}))])
                st.caption('PDF, DOCX and PPTX show excerpts when tables are large. XLSX retains all filtered observations. Pre/post retains only athletes measured on both selected days.')
                with st.expander('Preview observation scope'):
                    records(scoped_rows[:100])
                key = (w.revision, kind, pairs, chart_key, include, fmt, tuple(row.key for row in scoped_rows))
                last = st.session_state.get('rendered_report')
                if last is not None and last[0] != key:
                    del st.session_state['rendered_report']
                if st.button(f'Prepare {format_label}', type='primary'):
                    with st.spinner(f'Preparing {format_label} locally…'):
                        try:
                            report = make_report(scoped_rows, w, kind, include_metadata=include, pre_post=pairs, chart_series=chart_key)
                            st.session_state['rendered_report'] = key, export(report, fmt), len(report.rows)
                        except ValueError as error:
                            st.error(str(error))
                generated = st.session_state.get('rendered_report')
                if generated and generated[0] == key:
                    st.success(f'Report ready · {generated[2]:,} filtered observations.')
                    prefix = 'fictional-demo-' if w.demo else ''
                    st.download_button(f'Download {format_label}', generated[1], f'{prefix}performance-report.{fmt}', FORMATS[fmt], on_click='ignore')

                st.divider()
                with st.expander('Editorial motion video & design kit (MP4 · Blender 3D · Canva)', expanded=False):
                    from reports.video import ASPECTS, THEMES, VideoSpec, render_video_bytes
                    from video_studio.design_bridge import export_design_kit_zip

                    st.caption('Generate a broadcast-style motion-graphics MP4 (zero AI artifacts, zero emoji clutter) or export a Canva Bulk Create / Blender 3D / DaVinci / Remotion Design Kit (.zip).')
                    vc1, vc2, vc3 = st.columns(3)
                    aspect = vc1.selectbox('Video aspect', list(ASPECTS), format_func=lambda a: '16:9 Broadcast (1920×1080)' if a == '16:9' else '9:16 Vertical (1080×1920)', key='vid_aspect')
                    theme = vc2.selectbox('Editorial theme', list(THEMES), format_func=str.title, key='vid_theme')
                    include_audio = vc3.checkbox('Subtle studio audio bed', value=True, key='vid_audio')
                    b1, b2 = st.columns(2)
                    v_key = (w.revision, kind, pairs, chart_key, include, aspect, theme, include_audio, tuple(row.key for row in scoped_rows))
                    if b1.button('Render editorial MP4', type='primary', key='btn_render_mp4'):
                        with st.spinner('Rendering broadcast frames and encoding H.264 MP4 locally…'):
                            try:
                                report = make_report(scoped_rows, w, kind, include_metadata=include, pre_post=pairs, chart_series=chart_key)
                                mp4 = render_video_bytes(report, VideoSpec(aspect=aspect, theme=theme, include_audio=include_audio))
                                st.session_state['rendered_video'] = v_key, mp4
                            except (ValueError, RuntimeError) as error:
                                st.error(str(error))
                    if b2.button('Prepare Canva / Blender Design Kit (.zip)', key='btn_design_kit'):
                        with st.spinner('Packaging Canva Bulk Create CSV, transparent 2× PNG, SVG, and Blender/Remotion spec…'):
                            try:
                                report = make_report(scoped_rows, w, kind, include_metadata=include, pre_post=pairs, chart_series=chart_key)
                                kit = export_design_kit_zip(report, theme=theme)
                                st.session_state['rendered_kit'] = v_key, kit
                            except ValueError as error:
                                st.error(str(error))

                    vid_ready = st.session_state.get('rendered_video')
                    if vid_ready and vid_ready[0] == v_key:
                        prefix = 'fictional-demo-' if w.demo else ''
                        st.video(vid_ready[1])
                        st.download_button('Download Broadcast MP4', vid_ready[1], f'{prefix}performance-video-{aspect.replace(":", "x")}.mp4', 'video/mp4', on_click='ignore')
                    kit_ready = st.session_state.get('rendered_kit')
                    if kit_ready and kit_ready[0] == v_key:
                        prefix = 'fictional-demo-' if w.demo else ''
                        st.download_button('Download Design Kit (.zip)', kit_ready[1], f'{prefix}performance-design-kit.zip', 'application/zip', on_click='ignore')
        else:
            st.info('No records match the report scope.')

    _idp_and_bridge_section(w, rows)


def about():
    hero('About Performance Lab', 'REFERENCE', 'A local-first sports science workspace for reviewing test data.')
    st.subheader('Privacy and scope')
    st.write('Run on your own computer with the loopback binding. This application has no cloud account, telemetry or automatic persistence outside explicitly opened Local Club SQLite Workspaces. A browser tab owns its session state. Downloads create files only when you explicitly save them. Do not put real athlete data into a remotely hosted preview.')
    st.write('Built-in results (SoccerMon CC BY 4.0 real open-data sample and legacy fictional demo) are isolated from real local SQLite club workspaces. Athlete IDs are preferable to names. Protect the local workspace files and downloads; this application does not encrypt them or enforce access controls across local computer users.')
    st.subheader('Statistical methodology')
    for line in METHODOLOGY:
        st.write(line)
    st.subheader('Measurement comparability')
    st.write('Keep different procedures separate using distinct test names. The original CSV format cannot store protocol identity or repeat trials on the same date; confirm equivalence only after verifying the records. Team assignments are current metadata, not historical affiliations.')
