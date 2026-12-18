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
    styles['Title'].fontSize = 20
    styles['Title'].leading = 24
    styles['Heading2'].textColor = colors.HexColor(BLUE)
    styles['Heading2'].fontSize = 11
    styles['Heading2'].leading = 14
    styles['BodyText'].fontSize = 8.8
    styles['BodyText'].leading = 12
    header_style = styles['BodyText'].clone('TableHeader')
    header_style.textColor = colors.white
    header_style.fontName = 'Helvetica-Bold'

    def para(value, style='BodyText'):
        target_style = header_style if style == 'TableHeader' else styles[style]
        return Paragraph(escape(text(value)), target_style)

    def chrome(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(BLUE))
        canvas.rect(32, doc.pagesize[1] - 24, doc.pagesize[0] - 64, 3, stroke=0, fill=1)
        canvas.setStrokeColor(colors.HexColor('#D5E0EE'))
        canvas.setLineWidth(0.6)
        canvas.line(32, 34, doc.pagesize[0] - 32, 34)
        canvas.setFillColor(colors.HexColor('#475569'))
        canvas.setFont('Helvetica', 8.5)
        canvas.drawString(32, 20, report.brand[:60])
        canvas.drawRightString(doc.pagesize[0] - 32, 20, f'Performance report · Page {doc.page}')
        canvas.restoreState()

    doc = SimpleDocTemplate(target, title=report.title, author=report.brand, leftMargin=32, rightMargin=32, topMargin=40, bottomMargin=44)
    story = [para(report.brand.upper(), 'Heading2'), para(report.title, 'Title'), *[para(line) for line in report.intro],
             Spacer(1, 10), para(report.chart_context, 'Heading2'), Image(BytesIO(report.chart), width=525, height=205)]
    weights = ((1.25, 1.25, 2.5, 1, .85), (1.35, 2, .65, .45, .85, .9, .85, .85, .85, 2.3),
               (1.55, .65, 1.7, 2, .8, 1.05, .65, .7, 1.55), (1, 1.5, 1, 1, 1))
    for (heading, headers, rows), ratios in zip(_blocks(report), weights):
        cells = [[para(heading, 'Heading2'), *['']*(len(headers)-1)], [para(header, 'TableHeader') for header in headers],
                 *[[para(val) for val in row] for row in rows]]
        table = LongTable(cells, colWidths=[doc.width * weight / sum(ratios) for weight in ratios],
                          repeatRows=2, splitInRow=1)
        table.setStyle(TableStyle([
            ('SPAN', (0, 0), (-1, 0)),
            ('BACKGROUND', (0, 1), (-1, 1), colors.HexColor(NAVY)),
            ('ROWBACKGROUNDS', (0, 2), (-1, -1), (colors.white, colors.HexColor('#F5F8FC'))),
            ('LINEBELOW', (0, 1), (-1, -1), 0.35, colors.HexColor('#DCE5F1')),
            ('TOPPADDING', (0, 1), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 1), (-1, -1), 5),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ]))
        story.extend([Spacer(1, 10), table])
    story.extend([Spacer(1, 10), para('Interpretation & limitations', 'Heading2'), *[para(line) for line in report.notes]])
    doc.build(story, onFirstPage=chrome, onLaterPages=chrome)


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
    from pptx.enum.shapes import MSO_SHAPE

    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.33), Inches(7.5)
    deck.core_properties.title = report.title

    def slide(title: str):
        page = deck.slides.add_slide(deck.slide_layouts[6])
        page.background.fill.solid()
        page.background.fill.fore_color.rgb = RGBColor.from_string('F7FAFD')
        # Keep title textbox as shapes[0] for deterministic structure
        box = page.shapes.add_textbox(Inches(.7), Inches(.52), Inches(11.9), Inches(.95))
        p = box.text_frame.paragraphs[0]
        p.text, p.font.size, p.font.bold, p.font.color.rgb = title, Pt(28), True, RGBColor.from_string('10213B')
        bar = page.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(.7), Inches(.34), Inches(1.4), Inches(.06))
        bar.fill.solid()
        bar.fill.fore_color.rgb = RGBColor.from_string('1556CA')
        bar.line.fill.background()
        foot = page.shapes.add_textbox(Inches(.7), Inches(7.0), Inches(11.9), Inches(.32))
        fp = foot.text_frame.paragraphs[0]
        fp.text = (('FICTIONAL DEMO DATA  |  ' if report.demo else '') + report.brand)[:130]
        fp.font.size = Pt(10)
        fp.font.color.rgb = RGBColor.from_string('64748B')
        return page

    def body(page, lines):
        box = page.shapes.add_textbox(Inches(.75), Inches(1.65), Inches(11.8), Inches(5.1))
        box.text_frame.word_wrap = True
        for i, line in enumerate(lines):
            p = box.text_frame.add_paragraph() if i else box.text_frame.paragraphs[0]
            p.text, p.font.size, p.space_after = line, Pt(17), Pt(12)
            p.font.color.rgb = RGBColor.from_string('1E293B')

    cover = slide(report.title)
    body(cover, report.intro + ['Athlete IDs (excerpt): ' + ', '.join(row[0] for row in report.roster[:5])])
    kpis = [
        ('ATHLETES', str(len(report.roster))),
        ('OBSERVATIONS', str(len(report.rows))),
        ('SESSIONS', str(report.session_count)),
    ]
    for idx, (lbl, val) in enumerate(kpis):
        card = cover.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(.75 + idx * 3.95), Inches(4.85), Inches(3.65), Inches(1.45))
        card.fill.solid()
        card.fill.fore_color.rgb = RGBColor.from_string('FFFFFF')
        card.line.color.rgb = RGBColor.from_string('D5E0EE')
        tf = card.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text, p0.font.size, p0.font.bold = lbl, Pt(11), True
        p0.font.color.rgb = RGBColor.from_string('64748B')
        p1 = tf.add_paragraph()
        p1.text, p1.font.size, p1.font.bold = val, Pt(30), True
        p1.font.color.rgb = RGBColor.from_string('10213B')

    page = slide('Performance chart')
    page.shapes.add_picture(BytesIO(report.chart), Inches(.75), Inches(2.05), width=Inches(11.8))
    chart_caption = page.shapes.add_textbox(Inches(.75), Inches(1.48), Inches(11.8), Inches(.45))
    cp = chart_caption.text_frame.paragraphs[0]
    cp.text, cp.font.size = report.chart_context, Pt(14)
    cp.font.color.rgb = RGBColor.from_string('334155')

    page = slide('Observations · excerpt')
    grid = page.shapes.add_table(min(len(report.rows), 8)+1, len(FIELDS), Inches(.75), Inches(1.65), Inches(11.8), Inches(4.7)).table
    for i, row in enumerate([FIELDS, *[item.cells() for item in report.rows[:8]]]):
        for j, value in enumerate(row):
            cell = grid.cell(i, j)
            cell.text = text(value)
            p = cell.text_frame.paragraphs[0]
            p.font.size = Pt(12)
            if i == 0:
                cell.fill.solid()
                cell.fill.fore_color.rgb = RGBColor.from_string('10213B')
                p.font.bold = True
                p.font.color.rgb = RGBColor.from_string('FFFFFF')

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
