from streamlit.testing.v1 import AppTest

# This explicitly fictional fixed fixture creates enough complete athletes for each analytic choice.
HARNESS = '''
from dataclasses import replace
from datetime import date
from core.catalog import Athlete
from core.data import Result, Workspace, select
from ui.analytics import analytics, team
from ui.admin import settings

w = Workspace()
for index, (test, unit) in enumerate([('10 m Sprint','s'), ('Countermovement Jump','cm'), ('Broad Jump','cm')]):
    key = test, unit
    w.save_definition(replace(w.catalog[key], protocol='Synthetic fixture only',
                              reference=index + 10, reference_source='Synthetic cohort for QA'))
    for i in range(5):
        athlete = f'QA-{i}'
        w.athletes[athlete] = Athlete(athlete, sport='QA Sport', team='QA Team', position='Wing' if i < 3 else 'Center')
        w.add([Result(date(2025,2,1), athlete, test, (index+1)*5 + (i+1)*.2 + i*i*.01, unit),
               Result(date(2025,2,2), athlete, test, (index+1)*5 + (i+1)*.3 + i*i*.02, unit)])
    w.confirmed.add(key)
rows = select(w.rows.values())
'''


def widget(items, label):
    return next(item for item in items if item.label == label)


def test_profile_three_compatible_metrics_renders_normalized_values():
    at = AppTest.from_string(HARNESS + '\nanalytics(w, rows)').run()
    widget(at.radio, 'Analysis view').set_value('Profile').run()
    at.multiselect[0].set_value([('10 m Sprint','s'), ('Broad Jump','cm'), ('Countermovement Jump','cm')]).run()
    at.checkbox[0].check().run()
    assert not at.exception and len(at.get('plotly_chart')) == 1
    result = at.dataframe[0].value
    assert set(result['Adjusted percentile']) == {10.0, 90.0}
    assert set(result['Raw value']) != set(result['Adjusted percentile'])


def test_association_renders_heatmap_and_matched_scatter():
    at = AppTest.from_string(HARNESS + '\nanalytics(w, rows)').run()
    widget(at.radio, 'Analysis view').set_value('Association').run()
    at.multiselect[0].set_value([('10 m Sprint','s'), ('Broad Jump','cm')]).run()
    at.checkbox[0].check().run()
    assert not at.exception and len(at.get('plotly_chart')) == 2
    assert at.dataframe[0].value.iloc[0,1] == 5


def test_confirmed_peer_and_reference_reads():
    at = AppTest.from_string(HARNESS + '\nanalytics(w, rows)').run()
    widget(at.radio, 'Analysis view').set_value('Compare').run()
    at.checkbox[0].check().run()
    at.checkbox[1].check().run()
    assert not at.exception
    assert at.dataframe[0].value['Peers'].tolist() == [4, 4]
    assert at.dataframe[0].value['Peer mean'].notna().all()
    assert any('Synthetic cohort for QA' in item.value for item in at.text)


def test_team_completion_and_distribution_with_confirmed_population():
    at = AppTest.from_string(HARNESS + '\nteam(w, rows)').run()
    at.checkbox[0].check().run()
    at.checkbox[1].check().run()
    assert not at.exception and len(at.get('plotly_chart')) == 5
    assert next(m.value for m in at.metric if m.label == 'Recorded completion') == '100%'
    assert set(at.dataframe[1].value['Position']) == {'Wing', 'Center'}


def test_unit_preview_does_not_change_observations():
    at = AppTest.from_string(HARNESS + '\nsettings(w)').run()
    widget(at.radio,'Settings section').set_value('Unit conversion').run()
    widget(at.selectbox,'From').set_value('cm').run()
    widget(at.selectbox,'To').set_value('m').run()
    at.number_input[0].set_value(250.0).run()
    at.button[0].click().run()
    assert not at.exception and at.text[0].value == '250 cm = 2.5 m'
