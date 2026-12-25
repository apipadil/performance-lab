"""Performance Lab: local-first Streamlit entry point."""
from dataclasses import replace
from pathlib import Path

import streamlit as st

from core.catalog import Athlete
from core.data import Workspace, validate_csv
from core.samples import PROVENANCE_PATH, WORKSPACE_PATH, load_real_sample_workspace
from ui.academy import academy_page
from ui.admin import about, reports_page, settings
from ui.analytics import analytics, overview, team
from ui.common import ROOT, page_link, shared_filters, style
from ui.operations import athletes_page, data_page, testing_page
from ui.workload import workload_page


def create_workspace(demo: bool) -> Workspace:
    """Create either the legacy fictional demo workspace or an empty in-memory workspace."""
    w = Workspace(demo=demo, mode='demo' if demo else 'memory')
    if demo:
        checked = validate_csv((ROOT / 'sample.csv').read_bytes(), w.catalog)
        if checked.fatal or checked.rejected:
            raise RuntimeError('The bundled fictional demo CSV did not pass validation.')
        w.add(checked.valid)
        for key in {row.series for row in checked.valid}:
            w.catalog[key] = replace(w.catalog[key], protocol='Fictional demonstration; a shared protocol is assumed for illustration only.')
            w.confirmed.add(key)
        w.athletes = {aid: Athlete(aid, sport='Demo sport', team='Demo squad') for aid in w.ids()}
    return w


def create_default_workspace() -> Workspace:
    """Load the bundled real open-data sample workspace, falling back to the fictional demo."""
    if WORKSPACE_PATH.exists() and PROVENANCE_PATH.exists():
        return load_real_sample_workspace()
    return create_workspace(demo=True)


def reset(demo: bool) -> None:
    """Reset session state to either the fictional demo or an empty in-memory workspace."""
    epoch = st.session_state.get('upload_epoch', 0) + 1
    for key in list(st.session_state.keys()):
        if key != '_navigation':
            del st.session_state[key]
    st.session_state['workspace'] = create_workspace(demo)
    st.session_state['upload_epoch'] = epoch


def _render_workspace_mode_chrome(w: Workspace, data_page_obj) -> None:
    """Render sidebar workspace mode badge, quick switcher link, and contextual top banner."""
    if w.mode == 'real_sample':
        st.sidebar.caption('PUBLIC OPEN DATASET · SOCCERMON CC BY 4.0')
        st.sidebar.page_link(data_page_obj, label='Switch / Create Club SQLite DB', icon=':material/database:')
        c_info, c_link = st.columns((4.3, 1.7), vertical_alignment='center')
        c_info.info(
            'Public Open Dataset · SoccerMon (CC BY 4.0, Zenodo DOI: 10.5281/zenodo.10033832) & '
            'SkillCorner Open Data (A-League Men 2024/25) · Read-only descriptive sample.',
            icon=':material/science:',
        )
        with c_link:
            page_link('data-management', label='Open Data & Workspaces', icon=':material/database:')
    elif w.demo:
        st.sidebar.caption('FICTIONAL DEMO')
        st.sidebar.page_link(data_page_obj, label='Switch / Create Club SQLite DB', icon=':material/database:')
        st.info('Fictional demo data · protocol equivalence is assumed for illustration only. Real data stays separate.', icon=':material/science:')
    elif w.mode == 'local_db':
        db_file = Path(w.db_path).name if w.db_path else 'unsaved'
        db_slug = Path(w.db_path).stem if w.db_path else 'unsaved'
        st.sidebar.caption(f'LOCAL CLUB DB · SQLITE · {db_file}')
        st.sidebar.page_link(data_page_obj, label='Switch / Manage Workspaces', icon=':material/database:')
        st.info(
            f'LOCAL CLUB DB · SQLITE · {w.preferences.brand} ({db_file} · slug: {db_slug}) · Changes persist locally.',
            icon=':material/database:',
        )
    else:
        st.sidebar.caption('LOCAL SESSION · IN MEMORY')
        st.sidebar.page_link(data_page_obj, label='Switch / Create Club SQLite DB', icon=':material/database:')
        st.info(
            'LOCAL SESSION · IN MEMORY (tab-only; not persisted to SQLite). Open Data & Workspaces to save or create a club database.',
            icon=':material/memory:',
        )


def main() -> None:
    st.set_page_config(
        page_title='Performance Lab',
        page_icon=':material/monitoring:',
        layout='wide',
        initial_sidebar_state='auto',
        menu_items={'Get Help': None, 'Report a bug': None, 'About': None},
    )
    style()
    if 'workspace' not in st.session_state:
        st.session_state['workspace'] = create_default_workspace()
    w = st.session_state['workspace']

    grouped_pages = {
        'Command': [
            ('Overview', '', lambda: overview(w, rows)),
            ('Load & Availability', 'workload', lambda: workload_page(w, rows)),
            ('Academy & Maturation', 'academy', lambda: academy_page(w, rows)),
        ],
        'Analysis': [
            ('Performance Analytics', 'analytics', lambda: analytics(w, rows)),
            ('Team Monitoring', 'team-monitoring', lambda: team(w, rows)),
        ],
        'Operations': [
            ('Athletes & Squads', 'athletes', lambda: athletes_page(w, rows)),
            ('Testing & Batch Entry', 'testing', lambda: testing_page(w, rows)),
            ('Reports & IDP', 'reports', lambda: reports_page(w, rows)),
            ('Data & Workspaces', 'data-management', lambda: data_page(w, rows, reset)),
        ],
        'System': [
            ('Settings', 'settings', lambda: settings(w)),
            ('About', 'about', about),
        ],
    }

    nav = {}
    nav_groups = {}
    for section, items in grouped_pages.items():
        section_pages = []
        for title, path, fn in items:
            page = st.Page(fn, title=title, url_path=path, default=not path)
            nav[path] = page
            section_pages.append(page)
        nav_groups[section] = section_pages

    current = st.navigation(nav_groups)
    st.session_state['_navigation'] = nav
    rows = shared_filters(w)
    _render_workspace_mode_chrome(w, nav['data-management'])
    current.run()


if __name__ == '__main__':
    main()
