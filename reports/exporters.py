"""Render in-memory reports. No downloads are written by the app."""
from io import BytesIO
from xml.sax.saxutils import escape

from docx import Document
from docx.shared import Inches as DocInches
from openpyxl import Workbook
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image, LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from core.data import FIELDS
from reports.model import PROTOCOL, ROSTER, SUMMARY, Report

NAVY = '#10213B'
BLUE = '#1556CA'
FORMATS = {
    'pdf': 'application/pdf',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
}


def text(value) -> str:
    if value is None:
        return '—'
    return f'{value:.6g}' if isinstance(value, float) else str(value)


def _blocks(report: Report):
    return (
        ('Observation excerpt', FIELDS, [row.cells() for row in report.rows[:24]]),
        ('Statistics excerpt', SUMMARY, report.summaries[:12]),
        ('Test methodology excerpt', PROTOCOL, report.protocols[:12]),
        ('Athlete identification excerpt', ROSTER, report.roster[:24]),
    )


def _pdf(report: Report, target: BytesIO):
    styles = getSampleStyleSheet()
    styles['Title'].textColor = colors.HexColor(NAVY)
    styles['Title'].alignment = TA_LEFT
    styles['Heading2'].textColor = colors.HexColor(BLUE)
    styles['BodyText'].fontSize = 9
    styles['BodyText'].leading = 12

    def para(value, style='BodyText'):
        return Paragraph(escape(text(value)), styles[style])

    def footer(canvas, doc):
        canvas.setFillColor(colors.HexColor(NAVY))
        canvas.setFont('Helvetica', 9)
        canvas.drawRightString(doc.pagesize[0] - 36, 22, f'Performance report · {doc.page}')

    doc = SimpleDocTemplate(target, title=report.title, author=report.brand, leftMargin=32, rightMargin=32, topMargin=43)
    story = [para(report.brand, 'Heading2'), para(report.title, 'Title'), *[para(line) for line in report.intro],
             Spacer(1, 10), para(report.chart_context, 'Heading2'), Image(BytesIO(report.chart), width=500, height=195)]
    weights = ((1.25, 1.25, 2.5, 1, .85), (1.35, 2, .65, .45, .85, .9, .85, .85, .85, 2.3),
               (1.55, .65, 1.7, 2, .8, 1.05, .65, .7, 1.55), (1, 1.5, 1, 1, 1))
    for (heading, headers, rows), ratios in zip(_blocks(report), weights):
        cells = [[para(heading, 'Heading2'), *['']*(len(headers)-1)], [para(header) for header in headers],
                 *[[para(val) for val in row] for row in rows]]
        table = LongTable(cells, colWidths=[doc.width * weight / sum(ratios) for weight in ratios],
                          repeatRows=2, splitInRow=1)
        table.setStyle(TableStyle([('SPAN', (0, 0), (-1, 0)),
                                  ('BACKGROUND', (0, 1), (-1, 1), colors.HexColor('#dbeafe')),
                                  ('ROWBACKGROUNDS', (0, 2), (-1, -1), (colors.white, colors.HexColor('#f5f8fc'))),
                                  ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
        story.extend([Spacer(1, 8), table])
    story.extend([para('Interpretation & limitations', 'Heading2'), *[para(line) for line in report.notes]])
    doc.build(story, onFirstPage=footer, onLaterPages=footer)


def _docx(report: Report, target: BytesIO):
    doc = Document()
    doc.core_properties.title = report.title
    doc.sections[0].header.paragraphs[0].text = report.brand
    doc.add_heading(report.title, 0)
    for line in report.intro:
        doc.add_paragraph(line, style='Subtitle')
    doc.add_heading(report.chart_context, 1)
    doc.add_picture(BytesIO(report.chart), width=DocInches(6.2))
    for heading, headers, rows in _blocks(report):
        doc.add_heading(heading, 1)
        table = doc.add_table(rows=1, cols=len(headers), style='Light Shading Accent 1')
        for cell, val in zip(table.rows[0].cells, headers):
            cell.text = val
        for row in rows:
            for cell, val in zip(table.add_row().cells, row):
                cell.text = text(val)
    doc.add_heading('Interpretation & limitations', 1)
    for line in report.notes:
        doc.add_paragraph(line, style='List Bullet')
    doc.save(target)


def _pptx(report: Report, target: BytesIO):
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.33), Inches(7.5)
    deck.core_properties.title = report.title

    def slide(title: str):
        page = deck.slides.add_slide(deck.slide_layouts[6])
        page.background.fill.solid()
        page.background.fill.fore_color.rgb = RGBColor.from_string('F5F8FC')
        box = page.shapes.add_textbox(Inches(.65), Inches(.6), Inches(12), Inches(1.1))
        p = box.text_frame.paragraphs[0]
        p.text, p.font.size, p.font.bold, p.font.color.rgb = title, Pt(30), True, RGBColor.from_string('10213B')
        foot = page.shapes.add_textbox(Inches(.65), Inches(7), Inches(12), Inches(.35))
        foot.text_frame.text = (('FICTIONAL DEMO DATA | ' if report.demo else '') + report.brand)[:130]
        return page

    def body(page, lines):
        box = page.shapes.add_textbox(Inches(.75), Inches(1.65), Inches(11.8), Inches(5.2))
        box.text_frame.word_wrap = True
        for i, line in enumerate(lines):
            p = box.text_frame.add_paragraph() if i else box.text_frame.paragraphs[0]
            p.text, p.font.size, p.space_after = line, Pt(18), Pt(13)

    body(slide(report.title), report.intro + ['Athlete IDs (excerpt): ' + ', '.join(row[0] for row in report.roster[:5])])
    page = slide('Performance chart')
    page.shapes.add_picture(BytesIO(report.chart), Inches(.83), Inches(2.05), width=Inches(10.95))
    chart_caption = page.shapes.add_textbox(Inches(.83), Inches(1.55), Inches(11.4), Inches(.45))
    chart_caption.text_frame.text = report.chart_context
    page = slide('Observations · excerpt')
    grid = page.shapes.add_table(min(len(report.rows), 8)+1, len(FIELDS), Inches(.75), Inches(1.65), Inches(11.8), Inches(4.7)).table
    for i, row in enumerate([FIELDS, *[item.cells() for item in report.rows[:8]]]):
        for j, value in enumerate(row):
            cell = grid.cell(i, j)
            cell.text = text(value)
            cell.text_frame.paragraphs[0].font.size = Pt(12)
    body(slide('Methodology · excerpt'), [f'{r[0]} ({r[1]}): {r[3][:220]} | {r[5]}' for r in report.protocols[:3]])
    body(slide('Statistics · excerpt'), [f'{r[0]} · {r[1]} ({r[2]}): n={r[3]}, mean={text(r[4])}, change={text(r[8])}. {r[9]}'
                                        for r in report.summaries[:4]])
    body(slide('Interpretation & limitations'), report.notes)
    deck.save(target)


def _xlsx(report: Report, target: BytesIO):
    workbook = Workbook()
    workbook.remove(workbook.active)

    def add(name, headers, rows):
        sheet = workbook.create_sheet(name)
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
            for cell, val in zip(sheet[sheet.max_row], row):
                # User labels must be literal strings, never Excel formulas or error tokens.
                if isinstance(val, str):
                    cell.data_type = 's'
                elif isinstance(val, float):
                    cell.number_format = '0.######'
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.fill = PatternFill('solid', fgColor='10213B')
            cell.font = Font(bold=True, color='FFFFFF')
            cell.alignment = Alignment(wrap_text=True, vertical='center')
            sheet.column_dimensions[get_column_letter(cell.column)].width = max(20, min(44, len(cell.value)+3))
        sheet.row_dimensions[1].height = 30
        return sheet

    sheet = add('Overview', ('Section', 'Details'), [('Report', report.title), ('Brand', report.brand),
                *[('Scope', line) for line in report.intro], ('Chart', report.chart_context),
                *[('Notes', line) for line in report.notes]])
    sheet.column_dimensions['B'].width = 100
    for cells in sheet.iter_rows(min_row=2, max_col=2):
        cells[1].alignment = Alignment(wrap_text=True, vertical='center')
        sheet.row_dimensions[cells[1].row].height = 31
    image = ExcelImage(BytesIO(report.chart))
    image.width, image.height = 750, 293
    sheet.add_image(image, f'A{sheet.max_row + 3}')
    add('Results', FIELDS, (row.cells() for row in report.rows))
    add('Statistics', SUMMARY, report.summaries)
    protocols = add('Test methodology', PROTOCOL, report.protocols)
    for col in ('C', 'D', 'I'):
        protocols.column_dimensions[col].width = 48
        for cell in protocols[col][1:]:
            cell.alignment = Alignment(wrap_text=True, vertical='top')
    add('Athletes', ROSTER, report.roster)
    workbook.save(target)


def export(report: Report, fmt: str) -> bytes:
    renderers = {'pdf': _pdf, 'docx': _docx, 'pptx': _pptx, 'xlsx': _xlsx}
    if fmt not in renderers:
        raise ValueError('Unknown export format.')
    target = BytesIO()
    renderers[fmt](report, target)
    return target.getvalue()
