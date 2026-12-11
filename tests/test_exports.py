from dataclasses import replace
from datetime import date
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
from pypdf import PdfReader

from app import create_workspace
from core.data import FIELDS, select
from reports.exporters import FORMATS, export
from reports.model import KINDS, make_report


@pytest.fixture
def demo():
    w = create_workspace(demo=True)
    return w, select(w.rows.values(), athletes=['ATH-01'], units=['cm'])


@pytest.mark.parametrize('fmt', FORMATS)
def test_export_readback(demo, fmt):
    w, rows = demo
    model = make_report(rows, w, 'Individual athlete', generated=date(2026,12,4))
    payload = export(model, fmt)
    stream = BytesIO(payload)
    if fmt == 'pdf':
        pdf = PdfReader(stream)
        extracted = ' '.join(page.extract_text() for page in pdf.pages)
        assert all(x in extracted for x in ('Individual athlete', 'ATH-01', 'FICTIONAL DEMO DATA', '37.8', '2026-12-04'))
        assert len(pdf.pages[0].images) >= 1
    elif fmt == 'docx':
        doc = Document(stream)
        assert doc.paragraphs[0].text == 'Individual athlete'
        assert any('FICTIONAL DEMO DATA' in p.text for p in doc.paragraphs)
        assert doc.tables[0].cell(1,1).text == 'ATH-01'
        assert len(doc.inline_shapes) == 1
    elif fmt == 'pptx':
        deck = Presentation(stream)
        assert len(deck.slides) == 6
        assert deck.slides[0].shapes[0].text == 'Individual athlete'
        assert any('FICTIONAL DEMO DATA' in shape.text for shape in deck.slides[0].shapes if shape.has_text_frame)
        assert any(shape.has_table and shape.table.cell(1,1).text == 'ATH-01' for shape in deck.slides[2].shapes)
    else:
        workbook = load_workbook(stream, read_only=True)
        assert workbook.sheetnames == ['Overview', 'Results', 'Statistics', 'Test methodology', 'Athletes']
        assert list(workbook['Results'].values) == [FIELDS, *[row.cells() for row in rows]]
        assert any('FICTIONAL DEMO DATA' in value for _, value in workbook['Overview'].values)
        workbook.close()
        assert 'xl/media/image1.png' in ZipFile(BytesIO(payload)).namelist()


@pytest.mark.parametrize('kind', KINDS)
def test_scoped_report_model(demo, kind):
    w, rows = demo
    model = make_report(rows, w, kind, pre_post=(date(2026,11,6), date(2026,11,20)))
    assert model.title == kind
    assert len(model.rows) == (2 if kind == 'Pre/post comparison' else len(rows))
    assert {row.series for row in model.rows} == {('Countermovement Jump','cm')}
    assert ('Selected cohort' in {row[0] for row in model.summaries}) == (kind == 'Team snapshot')


def test_xlsx_formula_like_metadata_is_literal_and_opt_in(demo):
    w, rows = demo
    w.athletes['ATH-01'] = replace(w.athletes['ATH-01'], name='=2+2', notes='exclude-me')
    without = make_report(rows, w, 'Testing summary')
    assert without.roster == [('ATH-01','','','','')]
    report = make_report(rows, w, 'Testing summary', include_metadata=True)
    wb = load_workbook(BytesIO(export(report, 'xlsx')))
    assert wb['Athletes']['B2'].value == '=2+2' and wb['Athletes']['B2'].data_type == 's'
    assert all('exclude-me' not in str(v) for sh in wb for row in sh.values for v in row)


def test_report_rejects_empty_and_unconfirmed_pair(demo):
    w, rows = demo
    with pytest.raises(ValueError, match='nonempty'):
        make_report([], w, 'Testing summary')
    w.confirmed.clear()
    with pytest.raises(ValueError, match='confirmed'):
        make_report(rows, w, 'Pre/post comparison', pre_post=(rows[0].date, rows[-1].date))
