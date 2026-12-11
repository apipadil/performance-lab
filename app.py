"""Performance Lab: local-first Streamlit entry point."""
from dataclasses import replace

import streamlit as st

from core.catalog import Athlete
from core.data import Workspace, validate_csv
from ui.admin import about, reports_page, settings
from ui.analytics import analytics, overview, team
from ui.common import ROOT, shared_filters, style
from ui.operations import athletes_page, data_page, testing_page


def create_workspace(demo: bool) -> Workspace:
    w = Workspace(demo=demo)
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


def reset(demo: bool):
    epoch = st.session_state.get('upload_epoch', 0) + 1
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    st.session_state['workspace'] = create_workspace(demo)
    st.session_state['upload_epoch'] = epoch


def main():
    st.set_page_config(page_title='Performance Lab', page_icon=':material/monitoring:', layout='wide',
                       initial_sidebar_state='auto', menu_items={'Get Help': None, 'Report a bug': None, 'About': None})
    style()
    if 'workspace' not in st.session_state:
        st.session_state['workspace'] = create_workspace(demo=True)
    w = st.session_state['workspace']
    pages = [
        ('Overview', '', lambda: overview(w, rows)),
        ('Athletes', 'athletes', lambda: athletes_page(w, rows)),
        ('Testing', 'testing', lambda: testing_page(w, rows)),
        ('Performance Analytics', 'analytics', lambda: analytics(w, rows)),
        ('Team Monitoring', 'team-monitoring', lambda: team(w, rows)),
        ('Reports', 'reports', lambda: reports_page(w, rows)),
        ('Data Management', 'data-management', lambda: data_page(w, rows, reset)),
        ('Settings', 'settings', lambda: settings(w)),
        ('About', 'about', about),
    ]
    nav = {path: st.Page(fn, title=title, url_path=path, default=not path) for title, path, fn in pages}
    current = st.navigation(list(nav.values()))
    st.session_state['_navigation'] = nav
    rows = shared_filters(w)
    st.sidebar.caption('FICTIONAL DEMO' if w.demo else 'LOCAL SESSION · IN MEMORY')
    if w.demo:
        st.info('Fictional demo data · protocol equivalence is assumed for illustration only. Real data stays separate.', icon=':material/science:')
    current.run()


if __name__ == '__main__':
    main()
