"""Export clean, zero-emoji design assets for Canva Bulk Create, Blender 3D, DaVinci Resolve, CapCut, and Remotion."""
from __future__ import annotations

import csv
from io import BytesIO, StringIO
import json
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from reports.model import Report, _chart
from reports.video import THEMES, _extract_kpis


def _fmt(val) -> str:
    if val is None:
        return ''
    return f'{val:.6g}' if isinstance(val, float) else str(val)


def build_canva_bulk_csv(report: Report) -> bytes:
    """Create a structured CSV compatible with Canva Bulk Create and Canva Autofill REST API."""
    headers = (
        'athlete_or_scope', 'test', 'unit', 'observations', 'mean', 'sd',
        'first_value', 'latest_value', 'net_change', 'interpretation',
        'report_title', 'period', 'brand', 'data_status',
    )
    status = 'DEMO FIXTURE' if report.demo else 'VERIFIED TELEMETRY'
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(headers)
    for rec in report.summaries:
        writer.writerow([
            rec[0], rec[1], rec[2], rec[3], _fmt(rec[4]), _fmt(rec[5]),
            _fmt(rec[6]), _fmt(rec[7]), _fmt(rec[8]), rec[9],
            report.title, report.period, report.brand, status,
        ])
    return stream.getvalue().encode('utf-8')


def build_vector_svg(report: Report, *, theme: str = 'obsidian') -> bytes:
    """Render an editable, infinitely scalable editorial SVG chart (Canva, Figma, Cavalry, DaVinci)."""
    pal = THEMES.get(theme, THEMES['obsidian'])
    rgb = lambda c: f'rgb({c[0]},{c[1]},{c[2]})'
    w, h = 1200, 520
    x0, x1, y0, y1 = 110, 1130, 86, 430
    points = list(report.chart_points)
    if not points:
        points = [('No data', 0.0)]
    vals = [v for _, v in points]
    low, high = min(vals), max(vals)
    if report.chart_mdc is not None and not report.chart_is_bar:
        base = points[0][1]
        low = min(low, base - report.chart_mdc)
        high = max(high, base + report.chart_mdc)
    if report.chart_is_bar and low > 0:
        low = min(low * 0.85, 0.0 if low < high * 0.35 else low * 0.9)
    pad = (high - low) * 0.15 if low != high else max(abs(low) * 0.1, 0.01)
    low, high = low - pad, high + pad

    def to_y(v: float) -> float:
        return y1 - (y1 - y0) * (v - low) / (high - low)

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
        '  <style>',
        '    text { font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; font-variant-numeric: tabular-nums; }',
        '  </style>',
        f'  <rect x="0" y="0" width="{w}" height="{h}" rx="16" fill="{rgb(pal["surface"])}" stroke="{rgb(pal["surface_border"])}" stroke-width="1.5"/>',
        f'  <rect x="40" y="28" width="56" height="4" rx="2" fill="{rgb(pal["accent"])}"/>',
        f'  <text x="40" y="58" font-size="22" font-weight="700" fill="{rgb(pal["text"])}">{escape(report.chart_context[:78])}</text>',
        f'  <text x="{x1}" y="58" text-anchor="end" font-size="13" font-weight="600" fill="{rgb(pal["muted"])}">UNIT · {escape(report.chart_unit)}</text>',
        '  <g id="grid">',
    ]
    for tick in range(5):
        gy = y1 - (y1 - y0) * tick / 4
        tval = low + (high - low) * tick / 4
        stroke = rgb(pal['axis']) if tick == 0 else rgb(pal['grid'])
        lines.append(f'    <line x1="{x0}" y1="{gy:.1f}" x2="{x1}" y2="{gy:.1f}" stroke="{stroke}" stroke-width="1"/>')
        lines.append(f'    <text x="{x0 - 14}" y="{gy + 5:.1f}" text-anchor="end" font-size="13" fill="{rgb(pal["muted"])}">{tval:.5g}</text>')
    lines.append('  </g>')

    if report.chart_confirmed and not report.chart_is_bar and report.chart_mdc is not None:
        base = points[0][1]
        yt, yb, ym = to_y(base + report.chart_mdc), to_y(base - report.chart_mdc), to_y(base)
        lines.append('  <g id="mdc95-band">')
        lines.append(f'    <rect x="{x0}" y="{yt:.1f}" width="{x1 - x0}" height="{max(1.0, yb - yt):.1f}" fill="{rgb(pal["accent"])}" fill-opacity="0.12"/>')
        lines.append(f'    <line x1="{x0}" y1="{ym:.1f}" x2="{x1}" y2="{ym:.1f}" stroke="{rgb(pal["axis"])}" stroke-dasharray="6 6" stroke-width="1.2"/>')
        lines.append(f'    <text x="{x1 - 8}" y="{yt + 18:.1f}" text-anchor="end" font-size="12" font-weight="600" fill="{rgb(pal["accent"])}">Baseline ± MDC95 ({report.chart_mdc:.3g} {escape(report.chart_unit)})</text>')
        lines.append('  </g>')

    lines.append('  <g id="series">')
    n = len(points)
    if report.chart_is_bar:
        slot = (x1 - x0) / max(1, n)
        bw = min(68.0, max(20.0, slot * 0.56))
        for i, (lbl, val) in enumerate(points):
            cx = x0 + slot * (i + 0.5)
            yt = to_y(val)
            lines.append(f'    <rect x="{cx - bw / 2:.1f}" y="{yt:.1f}" width="{bw:.1f}" height="{max(1.0, y1 - yt):.1f}" rx="6" fill="{rgb(pal["accent"])}"/>')
            lines.append(f'    <text x="{cx:.1f}" y="{yt - 10:.1f}" text-anchor="middle" font-size="14" font-weight="700" fill="{rgb(pal["text"])}">{val:.4g}</text>')
            lines.append(f'    <text x="{cx:.1f}" y="{y1 + 26}" text-anchor="middle" font-size="13" fill="{rgb(pal["muted"])}">{escape(lbl[:12])}</text>')
    else:
        coords = [(x0 + (x1 - x0) * (0.5 if n == 1 else i / (n - 1)), to_y(v)) for i, (_, v) in enumerate(points)]
        if report.chart_confirmed and len(coords) > 1:
            pts_str = ' '.join(f'{x:.1f},{y:.1f}' for x, y in coords)
            area_str = f'{coords[0][0]:.1f},{y1:.1f} {pts_str} {coords[-1][0]:.1f},{y1:.1f}'
            lines.append(f'    <polygon points="{area_str}" fill="{rgb(pal["accent"])}" fill-opacity="0.12"/>')
            lines.append(f'    <polyline points="{pts_str}" fill="none" stroke="{rgb(pal["accent"])}" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/>')
        for i, ((cx, cy), (lbl, val)) in enumerate(zip(coords, points)):
            lines.append(f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="6.5" fill="{rgb(pal["accent"])}"/>')
            lines.append(f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.0" fill="{rgb(pal["dot_core"])}"/>')
            lines.append(f'    <text x="{cx:.1f}" y="{cy - 14:.1f}" text-anchor="middle" font-size="13" font-weight="700" fill="{rgb(pal["text"])}">{val:.4g}</text>')
            lines.append(f'    <text x="{cx:.1f}" y="{y1 + 26}" text-anchor="middle" font-size="13" fill="{rgb(pal["muted"])}">{escape(lbl[:12])}</text>')
    lines.append('  </g>')
    lines.append(f'  <text x="40" y="{h - 22}" font-size="12" fill="{rgb(pal["muted"])}">{escape(report.brand)} · Period {escape(report.period)}</text>')
    lines.append('</svg>')
    return '\n'.join(lines).encode('utf-8')


def build_studio_spec_json(report: Report, *, theme: str = 'obsidian') -> bytes:
    """Export structured JSON props consumed by Blender 3D, Remotion, Cavalry, or After Effects."""
    kpi = _extract_kpis(report)
    pal = THEMES.get(theme, THEMES['obsidian'])
    spec = {
        'schema': 'performance-lab-studio-v1',
        'brand': report.brand,
        'title': report.title,
        'generated': report.generated.isoformat(),
        'period': report.period,
        'demo': report.demo,
        'theme': theme,
        'tokens': {k: '#{:02X}{:02X}{:02X}'.format(*v) for k, v in pal.items()},
        'metric': {
            'name': report.chart_metric,
            'unit': report.chart_unit,
            'direction': report.chart_direction,
            'confirmed': report.chart_confirmed,
            'mdc95': report.chart_mdc,
            'is_bar': report.chart_is_bar,
            'context': report.chart_context,
        },
        'kpis': {
            'primary': {'label': kpi['k1_label'], 'value': kpi['k1_val'], 'unit': kpi['k1_unit']},
            'baseline': {'label': kpi['k2_label'], 'value': kpi['k2_val'], 'unit': kpi['k2_unit']},
            'delta': {'label': kpi['k3_label'], 'value': kpi['k3_val'], 'unit': kpi['k3_unit'], 'status': kpi['status_tag']},
        },
        'points': [{'label': lbl, 'value': val} for lbl, val in report.chart_points],
        'summaries': [
            {
                'scope': r[0], 'test': r[1], 'unit': r[2], 'n': r[3],
                'mean': r[4], 'sd': r[5], 'first': r[6], 'latest': r[7],
                'change': r[8], 'interpretation': r[9],
            }
            for r in report.summaries
        ],
        'notes': list(report.notes),
    }
    return json.dumps(spec, indent=2, ensure_ascii=False).encode('utf-8')


def export_design_kit_zip(report: Report, *, theme: str = 'obsidian') -> bytes:
    """Package Canva Bulk Create CSV, transparent 2x PNG chart, vector SVG, and Blender/Remotion JSON into a ZIP."""
    pts = list(report.chart_points) or [('No data', 0.0)]
    transparent_png = _chart(
        pts, None, connected=report.chart_confirmed and not report.chart_is_bar,
        unit=report.chart_unit, mdc=report.chart_mdc if not report.chart_is_bar else None,
        bar_mode=report.chart_is_bar, transparent=True,
    )
    workflow_readme = (
        'PERFORMANCE LAB — EDITORIAL VIDEO & DESIGN KIT\n'
        '==============================================\n\n'
        '1. CANVA BULK CREATE / AUTOFILL API\n'
        '   - Upload `canva_bulk_create.csv` in Canva Apps -> Bulk Create.\n'
        '   - Bind text placeholders to athlete_or_scope, latest_value, net_change, and interpretation.\n'
        '   - Drop `chart_editorial.svg` (editable vector) or `chart_transparent_2x.png` onto your template.\n\n'
        '2. BLENDER 4.0 3D STUDIO RENDER (HEADLESS OR GUI)\n'
        '   blender --background --python video_studio/blender_scene.py -- \\\n'
        '     --spec studio_spec.json --out studio_3d.mp4 --save-blend performance_studio.blend\n\n'
        '3. DAVINCI RESOLVE / CAPCUT / AFTER EFFECTS / REMOTION\n'
        '   - Overlay `chart_transparent_2x.png` or `chart_editorial.svg` cleanly over footage.\n'
        '   - Load `studio_spec.json` directly as Remotion inputProps or Cavalry JSON data source.\n'
    ).encode('utf-8')

    buf = BytesIO()
    with ZipFile(buf, mode='w', compression=ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr('canva_bulk_create.csv', build_canva_bulk_csv(report))
        archive.writestr('chart_transparent_2x.png', transparent_png)
        archive.writestr('chart_editorial.svg', build_vector_svg(report, theme=theme))
        archive.writestr('studio_spec.json', build_studio_spec_json(report, theme=theme))
        archive.writestr('README_WORKFLOW.txt', workflow_readme)
    return buf.getvalue()
