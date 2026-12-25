"""Single-page Player IDP PDF, Squad Batch ZIP export, and FASE Lab Coach Lab CSV bridge."""
from collections import defaultdict
from collections.abc import Iterable
import csv
from datetime import date
from io import BytesIO, StringIO
from math import isfinite
import re
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.graphics.shapes import Drawing, Line, PolyLine, Rect, String as ShapeString
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from zipfile import ZIP_DEFLATED, ZipFile

from core.academy import (
    birth_quarter,
    growth_velocity_series,
    longitudinal_maturation_history,
    pathway_benchmarks,
)
from core.catalog import Athlete, Squad, comparable
from core.data import Result, Workspace
from core.statistics import limb_symmetry_index, longitudinal, reliability
from core.workload import (
    bilateral_asymmetry_series,
    compute_wellness_zscores,
    compute_workload_series,
    resolve_daily_availability,
    squad_availability_summary,
)

# Brand & semantic palette matching reports/exporters.py
NAVY = '#10213B'
NAVY_TINT = '#1B3459'
BLUE = '#1556CA'
BLUE_SOFT = '#EFF4FC'
BLUE_BAR = '#BFDBFE'
SLATE = '#475569'
MUTED = '#64748B'
INK = '#0F172A'
BORDER = '#D5E0EE'
ROW_ALT = '#F6F9FC'
GREEN_BG = '#ECFDF5'
GREEN_FG = '#065F46'
AMBER_BG = '#FFFBEB'
AMBER_FG = '#92400E'
RED_BG = '#FEF2F2'
RED_FG = '#991B1B'

_LEFT_HAMSTRING = ('NordBord Hamstring Left', 'N')
_RIGHT_HAMSTRING = ('NordBord Hamstring Right', 'N')
_CMJ = ('Countermovement Jump', 'cm')
_FASELAB_HEADER = ('player_name', 'date', 'left_hamstring_n', 'right_hamstring_n', 'asymmetry_pct', 'cmj_cm')

_FORMULA_PREFIXES = ('=', '+', '-', '@', '\t', '\r')
_MAX_TEST_ROWS = 8
_MAX_BILATERAL_ROWS = 3

_PAGE_W, _PAGE_H = A4
_MARGIN_L = 26.0
_MARGIN_R = 26.0
_MARGIN_T = 18.0
_MARGIN_B = 34.0
_CONTENT_W = _PAGE_W - _MARGIN_L - _MARGIN_R


def _fmt_num(value: float | None, *, decimals: int = 2) -> str:
    if value is None or isinstance(value, bool) or not isfinite(value):
        return '—'
    if abs(value) >= 1000:
        return f'{value:,.0f}'
    if float(value).is_integer() and abs(value) < 1e9:
        return str(int(value))
    return f'{value:.{decimals}f}'.rstrip('0').rstrip('.')


def _fmt_signed(value: float | None, *, decimals: int = 2) -> str:
    if value is None or isinstance(value, bool) or not isfinite(value):
        return '—'
    sign = '+' if value > 0 else ''
    return f'{sign}{_fmt_num(value, decimals=decimals)}'


def _fmt_csv_num(value: float | None, *, decimals: int | None = None) -> str:
    if value is None or isinstance(value, bool) or not isfinite(value):
        return ''
    if decimals is not None:
        return f'{value:.{decimals}f}'
    if float(value).is_integer() and abs(value) < 1e12:
        return str(int(value))
    return f'{value:.6g}'


def _csv_safe_text(value: str) -> str:
    if not value:
        return ''
    if value[0] in _FORMULA_PREFIXES or value.lstrip()[:1] in ('=', '+', '-', '@'):
        return "'" + value
    return value


def _safe_filename(raw_id: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9_.-]+', '_', raw_id).strip('._')
    return cleaned or 'athlete'


def _clip(value: str, limit: int) -> str:
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + '…'


def _known_athlete_ids(workspace: Workspace) -> set[str]:
    known = set(workspace.athletes)
    known.update(r.athlete_id for r in workspace.rows.values())
    known.update(e.athlete_id for e in workspace.load_entries.values())
    known.update(w.athlete_id for w in workspace.wellness_entries.values())
    known.update(a.athlete_id for a in workspace.availability_entries.values())
    known.update(ep.athlete_id for ep in workspace.injury_episodes.values())
    return known


def _resolve_as_of(workspace: Workspace, athlete_id: str, as_of: date | None) -> date:
    if as_of is not None:
        return as_of
    dates: list[date] = []
    dates.extend(r.date for r in workspace.rows.values() if r.athlete_id == athlete_id)
    dates.extend(e.obs_date for e in workspace.load_entries.values() if e.athlete_id == athlete_id)
    dates.extend(w.obs_date for w in workspace.wellness_entries.values() if w.athlete_id == athlete_id)
    dates.extend(a.obs_date for a in workspace.availability_entries.values() if a.athlete_id == athlete_id)
    for ep in workspace.injury_episodes.values():
        if ep.athlete_id == athlete_id:
            dates.append(ep.onset_date)
            if ep.rtt_date is not None:
                dates.append(ep.rtt_date)
            if ep.rtp_date is not None:
                dates.append(ep.rtp_date)
    return max(dates) if dates else date.today()


def _squad_info(workspace: Workspace, athlete: Athlete | None) -> tuple[Squad | None, str]:
    if athlete is None:
        return None, 'Unassigned'
    squad = workspace.squads.get(athlete.squad_id) if athlete.squad_id else None
    if squad is not None:
        return squad, squad.name
    return None, athlete.team or 'Unassigned'


def _squad_member_ids(workspace: Workspace, squad_name: str) -> tuple[Squad | None, list[str]]:
    if not isinstance(squad_name, str) or not squad_name.strip():
        raise ValueError('Provide a non-empty squad name.')
    matching_squads = [s for s in workspace.squads.values() if s.name == squad_name]
    matching_ids = {s.squad_id for s in matching_squads}
    members = sorted(
        aid
        for aid, athlete in workspace.athletes.items()
        if (athlete.squad_id and athlete.squad_id in matching_ids) or athlete.team == squad_name
    )
    if not members:
        raise ValueError(f'No athletes found for squad {squad_name!r}.')
    return (matching_squads[0] if matching_squads else None), members


def _short_bio_band(bio_band: str) -> str:
    if bio_band.startswith('Pre-PHV'):
        return 'Pre-PHV'
    if bio_band.startswith('Circa-PHV'):
        return 'Circa-PHV'
    if bio_band.startswith('Post-PHV'):
        return 'Post-PHV'
    return bio_band


def _short_status(info: dict, confirmed: bool, n_obs: int, mdc: float | None) -> tuple[str, str]:
    if not confirmed:
        return 'Protocol unconfirmed', AMBER_FG
    if n_obs < 2 or info['change'] is None:
        return 'Baseline logged', MUTED
    text = info['interpretation']
    if text.startswith('Favorable direction.'):
        if mdc is not None:
            return ('Favorable · > MDC95', GREEN_FG) if abs(info['change']) > mdc else ('Favorable · <= MDC95', SLATE)
        return 'Favorable direction', GREEN_FG
    if text.startswith('Unfavorable direction.'):
        if mdc is not None:
            return ('Unfavorable · > MDC95', RED_FG) if abs(info['change']) > mdc else ('Unfavorable · <= MDC95', AMBER_FG)
        return 'Unfavorable direction', RED_FG
    if text.startswith('Increase.'):
        if mdc is not None:
            return ('Increase · > MDC95', BLUE) if abs(info['change']) > mdc else ('Increase · <= MDC95', SLATE)
        return 'Increase', SLATE
    if text.startswith('Decrease.'):
        if mdc is not None:
            return ('Decrease · > MDC95', BLUE) if abs(info['change']) > mdc else ('Decrease · <= MDC95', SLATE)
        return 'Decrease', SLATE
    return 'No observed change', MUTED


def _select_workload_metric(workspace: Workspace, athlete_id: str, ref_date: date) -> tuple[str, str, str]:
    athlete_loads = [e for e in workspace.load_entries.values() if e.athlete_id == athlete_id and e.obs_date <= ref_date]
    if any(e.srpe_au is not None for e in athlete_loads):
        return 'srpe_au', 'sRPE', 'AU'
    if any(e.total_distance_m is not None for e in athlete_loads):
        return 'total_distance_m', 'Distance', 'm'
    if any(e.duration_min is not None for e in athlete_loads):
        return 'duration_min', 'Duration', 'min'
    return 'srpe_au', 'sRPE', 'AU'


def _build_athlete_snapshot(
    workspace: Workspace,
    athlete_id: str,
    *,
    include_maturation: bool,
    include_workload: bool,
    as_of: date | None,
) -> dict:
    ref_date = _resolve_as_of(workspace, athlete_id, as_of)
    athlete = workspace.athletes.get(athlete_id)
    squad, squad_label = _squad_info(workspace, athlete)
    athlete_rows = [r for r in workspace.rows.values() if r.athlete_id == athlete_id and r.date <= ref_date]

    series_map: dict[tuple[str, str], list[Result]] = defaultdict(list)
    for row in athlete_rows:
        series_map[row.series].append(row)

    test_summaries: list[dict] = []
    confirmed_count = 0
    for key in sorted(series_map, key=lambda k: (k[0].casefold(), k[1])):
        obs = sorted(series_map[key], key=lambda r: r.date)
        definition = workspace.catalog.get(key)
        is_confirmed = bool(definition is not None and comparable(definition, workspace.confirmed))
        if is_confirmed:
            confirmed_count += 1
        sem, mdc = reliability(definition, is_confirmed) if definition is not None else (None, None)
        if definition is not None:
            info = longitudinal(obs, definition, is_confirmed)
        else:
            info = {
                'baseline': obs[0],
                'latest': obs[-1],
                'change': (obs[-1].value - obs[0].value) if len(obs) > 1 else None,
                'interpretation': 'Arithmetic only; protocol not confirmed.',
            }
        status_label, status_color = _short_status(info, is_confirmed, len(obs), mdc)
        test_summaries.append({
            'key': key,
            'test': key[0],
            'unit': key[1],
            'n': len(obs),
            'confirmed': is_confirmed,
            'baseline': info['baseline'] if len(obs) > 1 else None,
            'latest': info['latest'],
            'change': info['change'],
            'sem': sem,
            'mdc': mdc,
            'beyond_mdc': bool(mdc is not None and info['change'] is not None and abs(info['change']) > mdc),
            'status': status_label,
            'status_color': status_color,
        })

    bilateral_rows: list[dict] = []
    for pair in sorted(workspace.bilateral_pairs.values(), key=lambda p: (p.label.casefold(), p.pair_id)):
        left_def = workspace.catalog.get((pair.left_test, pair.unit))
        right_def = workspace.catalog.get((pair.right_test, pair.unit))
        left_ok = bool(left_def is not None and comparable(left_def, workspace.confirmed))
        right_ok = bool(right_def is not None and comparable(right_def, workspace.confirmed))
        pts = bilateral_asymmetry_series(athlete_rows, pair, left_confirmed=left_ok, right_confirmed=right_ok)
        if pts:
            bilateral_rows.append({'pair': pair, 'latest': pts[-1]})

    # Availability is always computed internally for summary XLSX, only rendered in PDF when include_workload=True
    avail = resolve_daily_availability(
        [athlete_id],
        ref_date,
        workspace.availability_entries.values(),
        workspace.injury_episodes.values(),
    )[0]

    maturation = None
    growth_vel = None
    rae = None
    pathway_line = None
    if include_maturation:
        if athlete is not None:
            rae = birth_quarter(athlete.dob)
            mat_points = longitudinal_maturation_history(athlete, athlete_rows, workspace.confirmed)
            if mat_points:
                maturation = mat_points[-1]
        height_obs = series_map.get(('Height', 'cm'), [])
        if height_obs:
            vels = growth_velocity_series(
                height_obs,
                confirmed=('Height', 'cm') in workspace.confirmed,
                spurt_threshold=workspace.preferences.load_thresholds.growth_spurt_cm_yr,
            )
            if vels:
                growth_vel = vels[-1]
        if squad is not None and workspace.squads:
            candidate_keys = [t['key'] for t in test_summaries if t['confirmed']]
            bench_key = None
            if _CMJ in candidate_keys:
                bench_key = _CMJ
            else:
                non_anthro = [
                    k for k in candidate_keys
                    if workspace.catalog.get(k) is not None and workspace.catalog[k].category != 'Anthropometry'
                ]
                bench_key = non_anthro[0] if non_anthro else None
            if bench_key is not None:
                defn = workspace.catalog[bench_key]
                all_up_to = [r for r in workspace.rows.values() if r.date <= ref_date and r.series == bench_key]
                bench = pathway_benchmarks(
                    workspace.squads,
                    workspace.athletes,
                    all_up_to,
                    bench_key,
                    workspace.confirmed,
                    direction=defn.direction,
                )
                own_row = next((b for b in bench if b['squad_id'] == squad.squad_id), None)
                if own_row is not None and own_row['next_squad'] and own_row['next_tier_median'] is not None:
                    own_latest = next(t['latest'].value for t in test_summaries if t['key'] == bench_key)
                    gap = own_row['next_tier_median'] - own_latest
                    pathway_line = (
                        f"Pathway benchmark ({bench_key[0]}): Latest {_fmt_num(own_latest)} {bench_key[1]} "
                        f"vs {own_row['next_squad']} median {_fmt_num(own_row['next_tier_median'])} {bench_key[1]} "
                        f"(gap {_fmt_signed(gap)} {bench_key[1]})"
                    )

    workload = None
    workload_metric = ('srpe_au', 'sRPE', 'AU')
    squad_avail = None
    wellness_summary = None
    if include_workload:
        workload_metric = _select_workload_metric(workspace, athlete_id, ref_date)
        open_injury = any(
            ep.athlete_id == athlete_id and ep.onset_date <= ref_date and (ep.rtp_date is None or ep.rtp_date > ref_date)
            for ep in workspace.injury_episodes.values()
        )
        workload = compute_workload_series(
            workspace.load_entries.values(),
            athlete_id,
            metric=workload_metric[0],
            as_of=ref_date,
            thresholds=workspace.preferences.load_thresholds,
            open_injury_active=open_injury,
        )
        if squad is not None:
            member_ids = [
                aid for aid, a in workspace.athletes.items()
                if a.squad_id == squad.squad_id
            ]
            if member_ids:
                squad_avail = squad_availability_summary(
                    member_ids,
                    ref_date,
                    workspace.availability_entries.values(),
                    workspace.injury_episodes.values(),
                )
        athlete_wellness = [
            w for w in workspace.wellness_entries.values()
            if w.athlete_id == athlete_id and w.obs_date <= ref_date
        ]
        if athlete_wellness:
            z_pts = compute_wellness_zscores(
                athlete_wellness,
                athlete_id,
                drop_threshold=workspace.preferences.load_thresholds.wellness_z_drop,
            )
            latest_w_date = max(w.obs_date for w in athlete_wellness)
            latest_z = [z for z in z_pts if z.obs_date == latest_w_date]
            drops = [z for z in latest_z if z.drop_flag and z.z_score is not None]
            has_prior = any(z.z_score is not None for z in latest_z)
            if drops:
                drop_txt = ', '.join(f"{z.subscale.replace('_', ' ').title()} z={z.z_score:+.2f}" for z in drops[:2])
                wellness_summary = f'{latest_w_date.isoformat()} · Drop: {drop_txt}'
            elif has_prior:
                wellness_summary = f'{latest_w_date.isoformat()} · No drops vs 28d'
            else:
                wellness_summary = f'{latest_w_date.isoformat()} · <7 prior days for z'

    return {
        'athlete_id': athlete_id,
        'athlete': athlete,
        'squad': squad,
        'squad_label': squad_label,
        'as_of': ref_date,
        'obs_count': len(athlete_rows),
        'tests': test_summaries,
        'confirmed_count': confirmed_count,
        'bilateral': bilateral_rows,
        'availability': avail,
        'maturation': maturation,
        'growth_velocity': growth_vel,
        'rae': rae,
        'pathway_line': pathway_line,
        'workload': workload,
        'workload_metric': workload_metric,
        'squad_availability': squad_avail,
        'wellness_summary': wellness_summary,
    }


def _coach_guidance_text(snap: dict, *, include_maturation: bool, include_workload: bool) -> str:
    parts: list[str] = []
    tests = snap['tests']
    beyond = [t for t in tests if t['confirmed'] and t['beyond_mdc']]
    unconfirmed = [t for t in tests if not t['confirmed']]
    if beyond:
        noun = 'test' if len(beyond) == 1 else 'tests'
        parts.append(f'{len(beyond)} confirmed {noun} moved beyond MDC95.')
    elif any(t['confirmed'] and t['n'] >= 2 for t in tests):
        parts.append('Confirmed changes remain within MDC95 noise floor.')
    elif tests:
        parts.append('Baseline testing logged; repeat tests needed for longitudinal change.')
    else:
        parts.append('No physical testing logged yet for this athlete.')
    if unconfirmed:
        noun = 'protocol requires' if len(unconfirmed) == 1 else 'protocols require'
        parts.append(f'{len(unconfirmed)} unconfirmed {noun} verification before pooling.')
    if include_maturation and snap['growth_velocity'] is not None and snap['growth_velocity'].rapid_growth_flag:
        parts.append('Rapid growth rate flagged — review training tolerance descriptively.')
    if include_workload and snap['workload'] is not None and snap['workload'].latest is not None:
        latest_pt = snap['workload'].latest
        if latest_pt.warm_up:
            parts.append('Load history is in <28d warm-up; ratio flags suppressed.')
        elif latest_pt.flags:
            non_missing = [f for f in latest_pt.flags if f != 'Missing Metric']
            if non_missing:
                parts.append(f"Latest load note: {non_missing[0]}.")
    return _clip(' '.join(parts), 215)


def _asymmetry_bar(asymmetry_pct: float, threshold_pct: float, dominant: str, review_flag: bool) -> Drawing:
    w, h = 68.0, 11.0
    d = Drawing(w, h)
    mid = w / 2.0
    max_scale = max(25.0, threshold_pct * 1.4)
    d.add(Rect(0, 2.0, w, 7.0, fillColor=colors.HexColor('#E2E8F0'), strokeColor=None))
    # Threshold markers
    t_off = min(mid - 1.0, (threshold_pct / max_scale) * mid)
    d.add(Line(mid - t_off, 1.0, mid - t_off, 10.0, strokeColor=colors.HexColor('#94A3B8'), strokeWidth=0.6))
    d.add(Line(mid + t_off, 1.0, mid + t_off, 10.0, strokeColor=colors.HexColor('#94A3B8'), strokeWidth=0.6))
    bar_len = min(mid - 0.5, (min(asymmetry_pct, max_scale) / max_scale) * mid)
    bar_col = colors.HexColor('#DC2626' if review_flag else BLUE)
    if dominant == 'Left':
        d.add(Rect(mid - bar_len, 2.0, bar_len, 7.0, fillColor=bar_col, strokeColor=None))
    elif dominant == 'Right':
        d.add(Rect(mid, 2.0, bar_len, 7.0, fillColor=bar_col, strokeColor=None))
    d.add(Line(mid, 0.5, mid, 10.5, strokeColor=colors.HexColor(NAVY), strokeWidth=0.9))
    return d


def _workload_sparkline(workload, metric_label: str, metric_unit: str) -> Drawing:
    w, h = 304.0, 72.0
    d = Drawing(w, h)
    d.add(Rect(0, 0, w, h, rx=4, ry=4, fillColor=colors.HexColor('#F8FAFC'), strokeColor=colors.HexColor(BORDER), strokeWidth=0.6))
    d.add(ShapeString(8, h - 10, f'Last 28 days · {metric_label} ({metric_unit})', fontName='Helvetica-Bold', fontSize=6.2, fillColor=colors.HexColor(NAVY)))
    # Inline legend
    d.add(Rect(178, h - 9.5, 6, 4.5, fillColor=colors.HexColor(BLUE_BAR), strokeColor=None))
    d.add(ShapeString(186, h - 9.5, 'Daily', fontName='Helvetica', fontSize=5.8, fillColor=colors.HexColor(SLATE)))
    d.add(Line(208, h - 7.3, 217, h - 7.3, strokeColor=colors.HexColor(NAVY), strokeWidth=1.4))
    d.add(ShapeString(220, h - 9.5, 'Acute 7d', fontName='Helvetica', fontSize=5.8, fillColor=colors.HexColor(SLATE)))
    d.add(Line(250, h - 7.3, 259, h - 7.3, strokeColor=colors.HexColor('#D97706'), strokeWidth=1.2, strokeDashArray=[2, 1.5]))
    d.add(ShapeString(262, h - 9.5, 'Chron 28d', fontName='Helvetica', fontSize=5.8, fillColor=colors.HexColor(SLATE)))

    tail = list(workload.series[-28:]) if workload is not None and workload.series else []
    x0, x1, y0, y1 = 26.0, w - 8.0, 14.0, h - 17.0
    d.add(Line(x0, y0, x1, y0, strokeColor=colors.HexColor('#CBD5E1'), strokeWidth=0.6))
    if not tail:
        d.add(ShapeString(w / 2.0, (y0 + y1) / 2.0, 'No load entries in window', fontName='Helvetica-Oblique', fontSize=7, textAnchor='middle', fillColor=colors.HexColor(MUTED)))
        return d

    max_vals = [1.0]
    for pt in tail:
        for val in (pt.daily_load, pt.ewma_acute, pt.ewma_chronic):
            if val is not None and isfinite(val):
                max_vals.append(val)
    y_max = max(max_vals) * 1.12
    d.add(ShapeString(x0 - 3, y1 - 3, _fmt_num(y_max, decimals=0), fontName='Helvetica', fontSize=5.6, textAnchor='end', fillColor=colors.HexColor(MUTED)))
    d.add(ShapeString(x0 - 3, y0, '0', fontName='Helvetica', fontSize=5.6, textAnchor='end', fillColor=colors.HexColor(MUTED)))
    d.add(Line(x0, y1, x1, y1, strokeColor=colors.HexColor('#E2E8F0'), strokeWidth=0.4))

    slots = 28
    offset = slots - len(tail)
    slot_w = (x1 - x0) / slots
    bar_w = max(3.5, slot_w * 0.68)

    def to_y(val: float) -> float:
        return y0 + (y1 - y0) * max(0.0, val) / y_max

    acute_coords: list[float] = []
    chronic_coords: list[float] = []
    for idx, pt in enumerate(tail):
        cx = x0 + (offset + idx + 0.5) * slot_w
        if pt.missing_metric:
            d.add(Rect(cx - bar_w / 2, y0, bar_w, 4.0, fillColor=colors.HexColor(AMBER_BG), strokeColor=colors.HexColor('#D97706'), strokeWidth=0.5))
        elif pt.daily_load is not None and pt.daily_load > 0:
            top = to_y(pt.daily_load)
            fill_col = colors.HexColor(BLUE if idx == len(tail) - 1 else BLUE_BAR)
            d.add(Rect(cx - bar_w / 2, y0, bar_w, max(0.8, top - y0), fillColor=fill_col, strokeColor=None))
        if pt.ewma_acute is not None:
            acute_coords.extend((cx, to_y(pt.ewma_acute)))
        if pt.ewma_chronic is not None:
            chronic_coords.extend((cx, to_y(pt.ewma_chronic)))

    if len(chronic_coords) >= 4:
        d.add(PolyLine(chronic_coords, strokeColor=colors.HexColor('#D97706'), strokeWidth=1.1, strokeDashArray=[2.5, 1.8]))
    if len(acute_coords) >= 4:
        d.add(PolyLine(acute_coords, strokeColor=colors.HexColor(NAVY), strokeWidth=1.3))

    d.add(ShapeString(x0, 5.0, tail[0].obs_date.isoformat(), fontName='Helvetica', fontSize=5.6, fillColor=colors.HexColor(MUTED)))
    d.add(ShapeString(x1, 5.0, tail[-1].obs_date.isoformat(), fontName='Helvetica', fontSize=5.6, textAnchor='end', fillColor=colors.HexColor(MUTED)))
    return d


def _section_heading(title: str, subtitle: str = '') -> Table:
    title_p = Paragraph(
        f'<font color="{NAVY}"><b>{escape(title)}</b></font>',
        ParagraphStyle('SecH', fontName='Helvetica-Bold', fontSize=8.0, leading=10.0, textColor=colors.HexColor(NAVY)),
    )
    sub_p = Paragraph(
        escape(subtitle),
        ParagraphStyle('SecS', fontName='Helvetica', fontSize=6.6, leading=8.5, alignment=TA_RIGHT, textColor=colors.HexColor(MUTED)),
    )
    tbl = Table([['', title_p, sub_p]], colWidths=[5.0, 290.0, _CONTENT_W - 295.0])
    tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, 0), colors.HexColor(BLUE)),
        ('LEFTPADDING', (0, 0), (0, 0), 0),
        ('RIGHTPADDING', (0, 0), (0, 0), 0),
        ('LEFTPADDING', (1, 0), (1, 0), 6),
        ('RIGHTPADDING', (1, 0), (-1, 0), 0),
        ('TOPPADDING', (0, 0), (-1, 0), 1),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 1),
        ('VALIGN', (0, 0), (-1, 0), 'MIDDLE'),
        ('LINEBELOW', (0, 0), (-1, 0), 0.6, colors.HexColor(BORDER)),
    ]))
    return tbl


def _render_idp_pdf(
    workspace: Workspace,
    snap: dict,
    *,
    include_identity: bool,
    include_maturation: bool,
    include_workload: bool,
) -> bytes:
    athlete_id: str = snap['athlete_id']
    athlete: Athlete | None = snap['athlete']
    squad: Squad | None = snap['squad']
    ref_date: date = snap['as_of']
    brand = _clip(workspace.preferences.brand or 'Performance Lab', 48)

    # Typography styles
    st_eyebrow = ParagraphStyle('Eyebrow', fontName='Helvetica-Bold', fontSize=6.5, leading=8.0, textColor=colors.HexColor('#93C5FD'))
    st_title = ParagraphStyle('Title', fontName='Helvetica-Bold', fontSize=16.5, leading=19.0, textColor=colors.white)
    st_sub = ParagraphStyle('Sub', fontName='Helvetica', fontSize=7.4, leading=9.5, textColor=colors.HexColor('#CBD5E1'))
    st_meta_r = ParagraphStyle('MetaR', fontName='Helvetica-Bold', fontSize=7.2, leading=9.5, alignment=TA_RIGHT, textColor=colors.white)
    st_meta_sub = ParagraphStyle('MetaSub', fontName='Helvetica', fontSize=6.5, leading=8.5, alignment=TA_RIGHT, textColor=colors.HexColor('#CBD5E1'))
    st_kpi_lbl = ParagraphStyle('KpiLbl', fontName='Helvetica-Bold', fontSize=6.0, leading=7.5, textColor=colors.HexColor(MUTED))
    st_kpi_val = ParagraphStyle('KpiVal', fontName='Helvetica-Bold', fontSize=12.5, leading=14.5, textColor=colors.HexColor(NAVY))
    st_kpi_sub = ParagraphStyle('KpiSub', fontName='Helvetica', fontSize=6.2, leading=7.8, textColor=colors.HexColor(SLATE))
    st_guide = ParagraphStyle('Guide', fontName='Helvetica', fontSize=7.0, leading=9.2, textColor=colors.HexColor(INK))
    st_th = ParagraphStyle('TH', fontName='Helvetica-Bold', fontSize=6.6, leading=8.0, textColor=colors.white)
    st_td = ParagraphStyle('TD', fontName='Helvetica', fontSize=6.7, leading=8.2, textColor=colors.HexColor(INK))
    st_td_b = ParagraphStyle('TDB', fontName='Helvetica-Bold', fontSize=6.7, leading=8.2, textColor=colors.HexColor(NAVY))
    st_td_m = ParagraphStyle('TDM', fontName='Helvetica', fontSize=6.3, leading=7.8, textColor=colors.HexColor(MUTED))
    st_note = ParagraphStyle('Note', fontName='Helvetica-Oblique', fontSize=6.2, leading=7.6, textColor=colors.HexColor(MUTED))
    st_small = ParagraphStyle('Small', fontName='Helvetica', fontSize=6.6, leading=8.4, textColor=colors.HexColor(SLATE))

    # Build Masthead (strictly no DOB, sex, parental heights, or notes)
    display_title = escape(_clip(athlete_id, 48))
    if include_identity and athlete is not None and athlete.name.strip():
        display_title += f" <font size='11' color='#CBD5E1'>· {escape(_clip(athlete.name.strip(), 38))}</font>"

    meta_bits: list[str] = []
    if snap['squad_label']:
        meta_bits.append(snap['squad_label'])
    if squad is not None and squad.tier:
        meta_bits.append(squad.tier)
    if athlete is not None and athlete.position.strip():
        meta_bits.append(athlete.position.strip())
    if athlete is not None and athlete.sport.strip():
        meta_bits.append(athlete.sport.strip())
    meta_line = ' · '.join(meta_bits) if meta_bits else 'Club Athlete Profile'

    right_lines = [f'As of {ref_date.isoformat()}']
    if workspace.demo:
        right_sub = "<font color='#FCD34D'><b>FICTIONAL DEMO DATA</b></font>"
    else:
        right_sub = 'Internal Club Brief'
    if include_maturation and snap['rae']:
        right_sub += f" · RAE {escape(snap['rae'])}"

    masthead = Table(
        [[
            [
                Paragraph(escape(f'{brand.upper()} · INDIVIDUAL DEVELOPMENT PLAN'), st_eyebrow),
                Paragraph(display_title, st_title),
                Paragraph(escape(_clip(meta_line, 82)), st_sub),
            ],
            [
                Paragraph(escape(right_lines[0]), st_meta_r),
                Paragraph(right_sub, st_meta_sub),
            ],
        ]],
        colWidths=[_CONTENT_W * 0.72, _CONTENT_W * 0.28],
    )
    masthead.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(NAVY)),
        ('LINEABOVE', (0, 0), (-1, 0), 3.0, colors.HexColor(BLUE)),
        ('LEFTPADDING', (0, 0), (0, 0), 12),
        ('RIGHTPADDING', (1, 0), (1, 0), 12),
        ('TOPPADDING', (0, 0), (-1, -1), 9),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 9),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))

    story: list = [masthead, Spacer(1, 6)]

    # 4 Executive KPI Cards (respect opt-out toggles!)
    kpis: list[tuple[str, str, str, str]] = [
        (
            'TESTS TRACKED',
            str(len(snap['tests'])),
            f"{snap['confirmed_count']} confirmed · {snap['obs_count']} obs",
            BLUE,
        )
    ]
    if include_workload:
        av = snap['availability']
        av_color = GREEN_FG if av.status == 'Available' else (AMBER_FG if av.status == 'Modified' else RED_FG)
        av_short = 'Available' if av.status == 'Available' else ('Modified' if av.status == 'Modified' else 'Unavailable')
        av_src = {'explicit': 'Explicit entry', 'derived_episode': 'Active episode', 'assumed': 'Assumed available'}.get(av.source, av.source)
        kpis.append(('AVAILABILITY', av_short, av_src, av_color))

        wl = snap['workload']
        if wl is not None and wl.latest is not None:
            if wl.latest.warm_up:
                acwr_val, acwr_sub, acwr_col = 'Warm-up', '<28 calendar days', AMBER_FG
            elif wl.latest.ewma_acwr is not None:
                acwr_val = f'{wl.latest.ewma_acwr:.2f}'
                acwr_sub = f"7d {_fmt_num(wl.latest.weekly_load, decimals=0)} {snap['workload_metric'][2]}"
                acwr_col = RED_FG if wl.latest.ewma_acwr > workspace.preferences.load_thresholds.acwr_high else (
                    AMBER_FG if wl.latest.ewma_acwr > workspace.preferences.load_thresholds.acwr_elevated else NAVY
                )
            else:
                acwr_val, acwr_sub, acwr_col = '—', 'No chronic load yet', MUTED
        else:
            acwr_val, acwr_sub, acwr_col = '—', 'No load logged', MUTED
        kpis.append(('EWMA ACWR', acwr_val, acwr_sub, acwr_col))
    else:
        kpis.append(('CONFIRMED PROTOCOLS', f"{snap['confirmed_count']}/{len(snap['tests'])}", 'Confirmed for comparison', BLUE))
        latest_test_date = max((t['latest'].date for t in snap['tests']), default=None)
        kpis.append(('LATEST TEST DATE', latest_test_date.isoformat() if latest_test_date else '—', 'On or before report date', NAVY))

    if include_maturation:
        mat = snap['maturation']
        if mat is not None:
            band_short = _short_bio_band(mat.bio_band)
            sub_txt = f'{mat.pah_pct:.1f}% PAH' if mat.pah_pct is not None else (
                f'MO {mat.maturity_offset:+.2f} yr' if mat.maturity_offset is not None else mat.method
            )
            kpis.append(('BIO-BAND', band_short, sub_txt, AMBER_FG if band_short == 'Circa-PHV' else BLUE))
        else:
            kpis.append(('BIO-BAND', 'No data', 'Needs dated Height (cm)', MUTED))
    else:
        if snap['bilateral']:
            max_asym = max(b['latest'].asymmetry_pct for b in snap['bilateral'])
            kpis.append(('MAX ASYMMETRY', f'{max_asym:.1f}%', f"{len(snap['bilateral'])} bilateral pair(s)", BLUE))
        else:
            kpis.append(('BILATERAL PAIRS', '0', 'No paired dates logged', MUTED))

    kpi_cells = []
    kpi_styles = [
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('BACKGROUND', (0, 0), (-1, -1), colors.white),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor(BORDER)),
        ('INNERGRID', (0, 0), (-1, -1), 0.6, colors.HexColor(BORDER)),
    ]
    for idx, (lbl, val, sub, accent) in enumerate(kpis):
        kpi_cells.append([
            Paragraph(escape(lbl), st_kpi_lbl),
            Paragraph(f'<font color="{accent}">{escape(val)}</font>', st_kpi_val),
            Paragraph(escape(_clip(sub, 28)), st_kpi_sub),
        ])
        kpi_styles.append(('LINEABOVE', (idx, 0), (idx, 0), 2.0, colors.HexColor(accent)))

    kpi_tbl = Table([kpi_cells], colWidths=[_CONTENT_W / 4.0] * 4)
    kpi_tbl.setStyle(TableStyle(kpi_styles))
    story.extend([kpi_tbl, Spacer(1, 5)])

    # Plain-English Coach Guidance Line
    guidance_text = _coach_guidance_text(snap, include_maturation=include_maturation, include_workload=include_workload)
    guide_tbl = Table(
        [[Paragraph(f'<b><font color="{BLUE}">COACH SUMMARY:</font></b> {escape(guidance_text)}', st_guide)]],
        colWidths=[_CONTENT_W],
    )
    guide_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(BLUE_SOFT)),
        ('LINEBEFORE', (0, 0), (0, -1), 2.6, colors.HexColor(BLUE)),
        ('LEFTPADDING', (0, 0), (-1, -1), 9),
        ('RIGHTPADDING', (0, 0), (-1, -1), 9),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.extend([guide_tbl, Spacer(1, 8)])

    # Section 1: Testing Summary Table (strictly capped to guarantee 1-page A4!)
    story.append(_section_heading('TESTING SUMMARY', 'Baseline to Latest · Change vs MDC95'))
    story.append(Spacer(1, 3))

    t_headers = ['Test (Unit)', 'n', 'Baseline', 'Latest', 'Change', 'vs MDC95', 'Status']
    t_widths = [150.0, 22.0, 64.0, 64.0, 54.0, 72.0, _CONTENT_W - 426.0]
    t_rows = [[Paragraph(escape(h), st_th) for h in t_headers]]

    all_tests = snap['tests']
    visible_tests = all_tests[:_MAX_TEST_ROWS]
    overflow_tests = len(all_tests) - len(visible_tests)

    if not visible_tests:
        t_rows.append([
            Paragraph(f'No testing observations recorded on or before {ref_date.isoformat()}.', st_note),
            '', '', '', '', '', '',
        ])
    else:
        for item in visible_tests:
            test_label = f"<b>{escape(_clip(item['test'], 30))}</b> <font color='{MUTED}'>({escape(item['unit'])})</font>"
            base_txt = (
                f"{_fmt_num(item['baseline'].value)}<br/><font size='5.5' color='{MUTED}'>{item['baseline'].date.isoformat()}</font>"
                if item['baseline'] is not None else '—'
            )
            lat_txt = f"<b>{_fmt_num(item['latest'].value)}</b><br/><font size='5.5' color='{MUTED}'>{item['latest'].date.isoformat()}</font>"
            chg_txt = _fmt_signed(item['change']) if item['change'] is not None else '—'
            if not item['confirmed']:
                mdc_txt = 'Unconfirmed'
            elif item['n'] < 2:
                mdc_txt = '—'
            elif item['mdc'] is None:
                mdc_txt = 'No SEM'
            elif item['beyond_mdc']:
                mdc_txt = f"&gt; MDC95 (±{_fmt_num(item['mdc'])})"
            else:
                mdc_txt = f"&lt;= MDC95 (±{_fmt_num(item['mdc'])})"
            status_txt = f"<font color='{item['status_color']}'><b>{escape(item['status'])}</b></font>"
            t_rows.append([
                Paragraph(test_label, st_td),
                Paragraph(str(item['n']), st_td),
                Paragraph(base_txt, st_td),
                Paragraph(lat_txt, st_td),
                Paragraph(chg_txt, st_td_b),
                Paragraph(mdc_txt, st_td_m),
                Paragraph(status_txt, st_td),
            ])
        if overflow_tests > 0:
            t_rows.append([
                Paragraph(f'+ {overflow_tests} more tests in full export', st_note),
                '', '', '', '', '', '',
            ])

    t_style = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(NAVY)),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), (colors.white, colors.HexColor(ROW_ALT))),
        ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor(BORDER)),
        ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor(BORDER)),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, 0), 4),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 4),
        ('TOPPADDING', (0, 1), (-1, -1), 3.0),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 3.0),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (1, 0), (1, -1), 'CENTER'),
    ]
    if not visible_tests or overflow_tests > 0:
        t_style.append(('SPAN', (0, len(t_rows) - 1), (-1, len(t_rows) - 1)))
        t_style.append(('BACKGROUND', (0, len(t_rows) - 1), (-1, len(t_rows) - 1), colors.HexColor('#F8FAFC')))

    test_tbl = Table(t_rows, colWidths=t_widths)
    test_tbl.setStyle(TableStyle(t_style))
    story.extend([test_tbl, Spacer(1, 8)])

    # Section 2: Bilateral Asymmetry Strip
    story.append(_section_heading('BILATERAL ASYMMETRY', 'Same-date paired L/R · LSI & inter-limb asymmetry'))
    story.append(Spacer(1, 3))

    b_headers = ['Pair', 'Date', 'Left', 'Right', 'LSI / Asym', 'Balance', 'Status']
    b_widths = [122.0, 56.0, 52.0, 52.0, 86.0, 74.0, _CONTENT_W - 442.0]
    b_rows = [[Paragraph(escape(h), st_th) for h in b_headers]]

    visible_bil = snap['bilateral'][:_MAX_BILATERAL_ROWS]
    overflow_bil = len(snap['bilateral']) - len(visible_bil)
    if not visible_bil:
        b_rows.append([Paragraph('No paired same-date bilateral observations available.', st_note), '', '', '', '', '', ''])
    else:
        for entry in visible_bil:
            pair = entry['pair']
            pt = entry['latest']
            if not pt.protocol_confirmed:
                flag_txt = f"<font color='{AMBER_FG}'><b>Unconfirmed</b></font>"
            elif pt.review_flag:
                flag_txt = f"<font color='{RED_FG}'><b>Review (&gt;={pair.review_threshold_pct:g}%)</b></font>"
            else:
                flag_txt = f"<font color='{GREEN_FG}'><b>Within &lt;{pair.review_threshold_pct:g}%</b></font>"
            dom_short = {'Left': 'L dom.', 'Right': 'R dom.', 'Balanced': 'Bal.'}.get(pt.dominant, pt.dominant)
            b_rows.append([
                Paragraph(f"<b>{escape(_clip(pair.label, 24))}</b>", st_td),
                Paragraph(pt.obs_date.isoformat(), st_td_m),
                Paragraph(f'{_fmt_num(pt.left_value)} {escape(pt.unit)}', st_td),
                Paragraph(f'{_fmt_num(pt.right_value)} {escape(pt.unit)}', st_td),
                Paragraph(f'{pt.lsi_pct:.1f}% / <b>{pt.asymmetry_pct:.1f}%</b> <font size="5.5" color="{MUTED}">{dom_short}</font>', st_td),
                _asymmetry_bar(pt.asymmetry_pct, pair.review_threshold_pct, pt.dominant, pt.review_flag),
                Paragraph(flag_txt, st_td),
            ])
        if overflow_bil > 0:
            b_rows.append([Paragraph(f'+ {overflow_bil} more bilateral pair(s) in full export', st_note), '', '', '', '', '', ''])

    b_style = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(NAVY)),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), (colors.white, colors.HexColor(ROW_ALT))),
        ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor(BORDER)),
        ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor(BORDER)),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, 0), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 3.5),
        ('TOPPADDING', (0, 1), (-1, -1), 3.0),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 3.0),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]
    if not visible_bil or overflow_bil > 0:
        b_style.append(('SPAN', (0, len(b_rows) - 1), (-1, len(b_rows) - 1)))
        b_style.append(('BACKGROUND', (0, len(b_rows) - 1), (-1, len(b_rows) - 1), colors.HexColor('#F8FAFC')))
    bil_tbl = Table(b_rows, colWidths=b_widths)
    bil_tbl.setStyle(TableStyle(b_style))
    story.extend([bil_tbl, Spacer(1, 8)])

    # Section 3 (Optional): Academy Maturation & Bio-Band
    if include_maturation:
        story.append(_section_heading('ACADEMY MATURATION & BIO-BAND', 'Dated anthropometry · Bio-Band estimate'))
        story.append(Spacer(1, 3))
        mat = snap['maturation']
        gv = snap['growth_velocity']
        if mat is not None:
            mo_txt = f'{mat.maturity_offset:+.2f} yr' if mat.maturity_offset is not None else '—'
            aphv_txt = f'APHV {mat.aphv:.1f} yr' if mat.aphv is not None else 'APHV —'
            if mat.see_years is not None:
                aphv_txt += f' (SEE ±{mat.see_years:.2f})'
            pah_txt = f'{mat.pah_pct:.1f}%' if mat.pah_pct is not None else '—'
            gv_txt = (
                f'{gv.cm_per_year:.1f} cm/yr' + (' · Rapid flag' if gv.rapid_growth_flag else '')
                if gv is not None else 'Needs >=60d Height span'
            )
            method_short = mat.method.replace('Khamis-Roche 1994', 'KR 1994').replace('Moore 2015', 'Moore 2015').replace('Mirwald 2002', 'Mirwald 2002')
            proto_tag = 'Confirmed' if mat.protocol_confirmed else 'Unconfirmed'
            m_cards = [
                ('BIO-BAND', _short_bio_band(mat.bio_band), f'{method_short} · {proto_tag}'),
                ('MATURITY OFFSET', mo_txt, aphv_txt),
                ('%PAH & VELOCITY', pah_txt, gv_txt),
                ('RELATIVE AGE (RAE)', snap['rae'] or '—', f'Obs {mat.obs_date.isoformat()}'),
            ]
            m_tbl = Table(
                [[
                    [
                        Paragraph(escape(lbl), st_kpi_lbl),
                        Paragraph(escape(val), ParagraphStyle('MV', fontName='Helvetica-Bold', fontSize=10.5, leading=12.5, textColor=colors.HexColor(NAVY))),
                        Paragraph(escape(_clip(sub, 42)), st_kpi_sub),
                    ]
                    for lbl, val, sub in m_cards
                ]],
                colWidths=[_CONTENT_W / 4.0] * 4,
            )
            m_tbl.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
                ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor(BORDER)),
                ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor(BORDER)),
                ('LEFTPADDING', (0, 0), (-1, -1), 7),
                ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                ('TOPPADDING', (0, 0), (-1, -1), 5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ]))
            story.append(m_tbl)
            if snap['pathway_line']:
                story.append(Spacer(1, 2.5))
                story.append(Paragraph(escape(_clip(snap['pathway_line'], 120)), st_small))
            story.append(Spacer(1, 1.5))
            story.append(Paragraph(
                'Descriptive somatic estimate (typical SEE ~ ±0.5 yr); does not diagnose maturity disorders or predict injury.',
                st_note,
            ))
        else:
            empty_m = Table(
                [[Paragraph('Insufficient dated Height (cm) or required profile attributes for Bio-Band estimate (undated profile heights are not plotted).', st_note)]],
                colWidths=[_CONTENT_W],
            )
            empty_m.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
                ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor(BORDER)),
                ('LEFTPADDING', (0, 0), (-1, -1), 8),
                ('TOPPADDING', (0, 0), (-1, -1), 5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ]))
            story.append(empty_m)
        story.append(Spacer(1, 8))

    # Section 4 (Optional): 28-Day Load, EWMA ACWR & Availability
    if include_workload:
        m_key, m_label, m_unit = snap['workload_metric']
        story.append(_section_heading('28-DAY LOAD, EWMA ACWR & AVAILABILITY', f'Gapless calendar · {m_label} ({m_unit})'))
        story.append(Spacer(1, 3))
        wl = snap['workload']
        pt = wl.latest if wl is not None else None
        av = snap['availability']
        sq_av = snap['squad_availability']

        av_line = av.status
        if sq_av is not None and sq_av['roster'] > 0:
            av_line += f" (Squad {sq_av['available']}/{sq_av['roster']} avail.)"

        if pt is not None:
            wk_txt = f"{_fmt_num(pt.weekly_load, decimals=0)} {m_unit}"
            if pt.wow_delta_pct is not None:
                wk_txt += f" ({pt.wow_delta_pct:+.0f}% WoW)"
            ratio_txt = 'Warm-up (<28d)' if pt.warm_up else (f'{pt.ewma_acwr:.2f}' if pt.ewma_acwr is not None else '—')
            unc_txt = f'{pt.uncoupled_acwr:.2f}' if pt.uncoupled_acwr is not None else '—'
            mon_txt = (
                f'{pt.monotony:.2f} / {_fmt_num(pt.strain, decimals=0)}'
                if pt.monotony is not None and pt.strain is not None else '—'
            )
            miss_txt = str(wl.missing_metric_days) + (' · Inactive >42d' if wl.inactive_over_42d else '')
            flags_txt = ', '.join(pt.flags) if pt.flags else 'None'
        else:
            wk_txt = ratio_txt = unc_txt = mon_txt = '—'
            miss_txt = '0'
            flags_txt = 'No load logged'

        metrics_rows = [
            [Paragraph('<b>7d Load</b>', st_td_m), Paragraph(escape(wk_txt), st_td_b)],
            [Paragraph('<b>EWMA ACWR / Uncoupled</b>', st_td_m), Paragraph(escape(f'{ratio_txt} / {unc_txt}'), st_td)],
            [Paragraph('<b>Monotony / Strain</b>', st_td_m), Paragraph(escape(mon_txt), st_td)],
            [Paragraph('<b>Missing Metric Days</b>', st_td_m), Paragraph(escape(miss_txt), st_td)],
            [Paragraph('<b>Availability</b>', st_td_m), Paragraph(escape(_clip(av_line, 34)), st_td)],
            [Paragraph('<b>Wellness (prior z)</b>', st_td_m), Paragraph(escape(_clip(snap['wellness_summary'] or 'No wellness logged', 44)), st_td)],
        ]
        m_right = Table(metrics_rows, colWidths=[88.0, _CONTENT_W - 308.0 - 88.0 - 6.0])
        m_right.setStyle(TableStyle([
            ('ROWBACKGROUNDS', (0, 0), (-1, -1), (colors.white, colors.HexColor(ROW_ALT))),
            ('LINEBELOW', (0, 0), (-1, -1), 0.35, colors.HexColor(BORDER)),
            ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor(BORDER)),
            ('LEFTPADDING', (0, 0), (-1, -1), 5),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ('TOPPADDING', (0, 0), (-1, -1), 2.1),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2.1),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ]))

        wl_grid = Table(
            [[_workload_sparkline(wl, m_label, m_unit), '', m_right]],
            colWidths=[308.0, 6.0, _CONTENT_W - 314.0],
        )
        wl_grid.setStyle(TableStyle([
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ]))
        story.append(wl_grid)
        if pt is not None and pt.flags:
            story.append(Spacer(1, 2.5))
            flag_bar = Table(
                [[Paragraph(f'<b><font color="{AMBER_FG}">Active descriptive flags:</font></b> {escape(_clip(flags_txt, 110))}', st_guide)]],
                colWidths=[_CONTENT_W],
            )
            flag_bar.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(AMBER_BG)),
                ('LINEBEFORE', (0, 0), (0, -1), 2.0, colors.HexColor('#D97706')),
                ('LEFTPADDING', (0, 0), (-1, -1), 7),
                ('TOPPADDING', (0, 0), (-1, -1), 2.5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
            ]))
            story.append(flag_bar)
        story.append(Spacer(1, 1.5))
        story.append(Paragraph(
            'Descriptive workload and wellness indicators only; ratios and z-scores do not predict injury or indicate medical clearance.',
            st_note,
        ))

    def draw_footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor(BORDER))
        canvas.setLineWidth(0.6)
        canvas.line(_MARGIN_L, 28, _PAGE_W - _MARGIN_R, 28)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.setFont('Helvetica', 6.1)
        canvas.drawString(
            _MARGIN_L,
            19,
            'Descriptive monitoring only — does not predict injury or constitute medical diagnosis. No composite readiness score. MDC95 = 1.96 × sqrt(2) × supplied SEM.',
        )
        canvas.drawString(
            _MARGIN_L,
            11,
            f'{brand} · Individual Development Plan · Raw DOB, sex, parental heights, and free-text notes are excluded.',
        )
        canvas.drawRightString(_PAGE_W - _MARGIN_R, 11, f'As of {ref_date.isoformat()} · Page {doc.page}')
        canvas.restoreState()

    buf = BytesIO()
    frame = Frame(
        _MARGIN_L,
        _MARGIN_B,
        _CONTENT_W,
        _PAGE_H - _MARGIN_T - _MARGIN_B,
        leftPadding=0,
        rightPadding=0,
        topPadding=0,
        bottomPadding=0,
        id='idp_main',
    )
    doc = BaseDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=_MARGIN_L,
        rightMargin=_MARGIN_R,
        topMargin=_MARGIN_T,
        bottomMargin=_MARGIN_B,
        title=f'Player IDP - {athlete_id}',
        author=brand,
    )
    doc.addPageTemplates([PageTemplate(id='idp_page', frames=[frame], onPage=draw_footer)])
    doc.build(story)
    return buf.getvalue()


def build_idp_pdf(
    workspace: Workspace,
    athlete_id: str,
    *,
    include_identity: bool = False,
    include_maturation: bool = True,
    include_workload: bool = True,
    as_of: date | None = None,
) -> bytes:
    """Render a strictly single-page A4 Player Individual Development Plan (IDP) PDF."""
    if not isinstance(athlete_id, str) or athlete_id not in _known_athlete_ids(workspace):
        raise ValueError(f'Unknown athlete_id: {athlete_id!r}.')
    snap = _build_athlete_snapshot(
        workspace,
        athlete_id,
        include_maturation=include_maturation,
        include_workload=include_workload,
        as_of=as_of,
    )
    return _render_idp_pdf(
        workspace,
        snap,
        include_identity=include_identity,
        include_maturation=include_maturation,
        include_workload=include_workload,
    )


def _write_summary_workbook(
    snapshots: list[dict],
    squad_name: str,
    *,
    include_identity: bool,
    include_maturation: bool,
    include_workload: bool,
) -> bytes:
    wb = Workbook()
    sheet = wb.active
    sheet.title = 'Summary'

    headers = [
        'Athlete ID',
        'Name',
        'Squad',
        'Position',
        'Tests Tracked',
        'Confirmed Tests',
        'Latest Test Date',
        'Availability',
        'Availability Source',
    ]
    if include_maturation:
        headers.extend([
            'RAE Quarter',
            'Bio-Band',
            'Maturity Offset (yr)',
            'APHV (yr)',
            '%PAH',
            'Growth Velocity (cm/yr)',
            'Rapid Growth Flag',
        ])
    if include_workload:
        headers.extend([
            '7d Load',
            'EWMA ACWR',
            'Uncoupled ACWR',
            'Monotony',
            'Strain',
            'Load Warm-up',
            'Missing Metric Days',
            'Workload Flags',
        ])
    headers.extend(['Bilateral Max Asymmetry (%)', 'Bilateral Review Flag'])
    sheet.append(headers)

    for snap in snapshots:
        athlete: Athlete | None = snap['athlete']
        name_val = athlete.name if (include_identity and athlete is not None) else ''
        pos_val = athlete.position if athlete is not None else ''
        latest_test_date = max((t['latest'].date.isoformat() for t in snap['tests']), default='')
        row: list = [
            snap['athlete_id'],
            name_val,
            snap['squad_label'],
            pos_val,
            len(snap['tests']),
            snap['confirmed_count'],
            latest_test_date,
            snap['availability'].status,
            snap['availability'].source,
        ]
        if include_maturation:
            mat = snap['maturation']
            gv = snap['growth_velocity']
            row.extend([
                snap['rae'] or '',
                mat.bio_band if mat is not None else '',
                round(mat.maturity_offset, 2) if (mat is not None and mat.maturity_offset is not None) else None,
                round(mat.aphv, 2) if (mat is not None and mat.aphv is not None) else None,
                round(mat.pah_pct, 1) if (mat is not None and mat.pah_pct is not None) else None,
                round(gv.cm_per_year, 2) if gv is not None else None,
                'Yes' if (gv is not None and gv.rapid_growth_flag) else 'No',
            ])
        if include_workload:
            wl = snap['workload']
            pt = wl.latest if wl is not None else None
            row.extend([
                round(pt.weekly_load, 1) if (pt is not None and pt.weekly_load is not None) else None,
                round(pt.ewma_acwr, 2) if (pt is not None and pt.ewma_acwr is not None and not pt.warm_up) else None,
                round(pt.uncoupled_acwr, 2) if (pt is not None and pt.uncoupled_acwr is not None) else None,
                round(pt.monotony, 2) if (pt is not None and pt.monotony is not None) else None,
                round(pt.strain, 1) if (pt is not None and pt.strain is not None) else None,
                'Yes' if (pt is not None and pt.warm_up) else 'No',
                wl.missing_metric_days if wl is not None else 0,
                '; '.join(pt.flags) if (pt is not None and pt.flags) else '',
            ])
        if snap['bilateral']:
            max_asym = max(b['latest'].asymmetry_pct for b in snap['bilateral'])
            any_review = any(b['latest'].review_flag and b['latest'].protocol_confirmed for b in snap['bilateral'])
            row.extend([round(max_asym, 2), 'Yes' if any_review else 'No'])
        else:
            row.extend([None, ''])

        sheet.append(row)
        for cell, val in zip(sheet[sheet.max_row], row):
            # Store all strings literally so Excel never evaluates formula-like text.
            if isinstance(val, str):
                cell.data_type = 's'
                if val and val[0] in _FORMULA_PREFIXES:
                    cell.quotePrefix = True
            elif isinstance(val, float):
                cell.number_format = '0.00'

    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
    for cell in sheet[1]:
        cell.fill = PatternFill('solid', fgColor='10213B')
        cell.font = Font(bold=True, color='FFFFFF')
        cell.alignment = Alignment(wrap_text=True, vertical='center')
        sheet.column_dimensions[get_column_letter(cell.column)].width = max(14, min(36, len(str(cell.value)) + 4))
    sheet.row_dimensions[1].height = 28

    notes = wb.create_sheet('Notes')
    notes.append(('Item', 'Detail'))
    note_rows = [
        ('Squad', squad_name),
        ('Identity', 'Athlete names included (literal text only).' if include_identity else 'Anonymized (athlete IDs only).'),
        ('Privacy', 'Raw DOB, sex, parental heights, and free-text notes are excluded from all exports.'),
        ('Interpretation', 'Descriptive monitoring summary only. Does not predict injury or constitute medical diagnosis. No composite readiness score.'),
    ]
    for label, detail in note_rows:
        notes.append((label, detail))
        for cell, val in zip(notes[notes.max_row], (label, detail)):
            if isinstance(val, str):
                cell.data_type = 's'
                if val and val[0] in _FORMULA_PREFIXES:
                    cell.quotePrefix = True
    notes.column_dimensions['A'].width = 20
    notes.column_dimensions['B'].width = 96
    for cell in notes[1]:
        cell.fill = PatternFill('solid', fgColor='10213B')
        cell.font = Font(bold=True, color='FFFFFF')

    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def build_squad_batch_zip(
    workspace: Workspace,
    squad_name: str,
    *,
    include_identity: bool = False,
    include_maturation: bool = True,
    include_workload: bool = True,
    as_of: date | None = None,
) -> bytes:
    """Bundle one 1-page IDP PDF per squad member plus squad_summary.xlsx into a ZIP archive."""
    _, members = _squad_member_ids(workspace, squad_name)
    snapshots: list[dict] = []
    used_names: set[str] = set()

    buf = BytesIO()
    with ZipFile(buf, 'w', compression=ZIP_DEFLATED) as zf:
        for aid in members:
            snap = _build_athlete_snapshot(
                workspace,
                aid,
                include_maturation=include_maturation,
                include_workload=include_workload,
                as_of=as_of,
            )
            snapshots.append(snap)
            pdf_bytes = _render_idp_pdf(
                workspace,
                snap,
                include_identity=include_identity,
                include_maturation=include_maturation,
                include_workload=include_workload,
            )
            stem = _safe_filename(aid)
            fname = f'{stem}_IDP.pdf'
            counter = 2
            while fname in used_names:
                fname = f'{stem}_{counter}_IDP.pdf'
                counter += 1
            used_names.add(fname)
            zf.writestr(fname, pdf_bytes)

        xlsx_bytes = _write_summary_workbook(
            snapshots,
            squad_name,
            include_identity=include_identity,
            include_maturation=include_maturation,
            include_workload=include_workload,
        )
        zf.writestr('squad_summary.xlsx', xlsx_bytes)
    return buf.getvalue()


def export_faselab_coach_lab_csv(
    workspace: Workspace,
    *,
    athlete_ids: Iterable[str] | None = None,
    use_real_names: bool = False,
) -> tuple[bytes, list[str]]:
    """Export latest same-date NordBord hamstring and CMJ rows in FASE Lab Coach Lab CSV schema."""
    selected = None if athlete_ids is None else set(athlete_ids)
    by_ath_date: dict[str, dict[date, dict[tuple[str, str], float]]] = defaultdict(lambda: defaultdict(dict))
    targets = (_LEFT_HAMSTRING, _RIGHT_HAMSTRING, _CMJ)
    for row in workspace.rows.values():
        if row.series not in targets:
            continue
        if selected is not None and row.athlete_id not in selected:
            continue
        if not isfinite(row.value):
            continue
        by_ath_date[row.athlete_id][row.date][row.series] = row.value

    stream = StringIO(newline='')
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerow(_FASELAB_HEADER)

    exported_series: set[tuple[str, str]] = set()
    for aid in sorted(by_ath_date):
        dated = by_ath_date[aid]
        paired_dates = [
            d for d, vals in dated.items()
            if _LEFT_HAMSTRING in vals and _RIGHT_HAMSTRING in vals
            and vals[_LEFT_HAMSTRING] > 0 and vals[_RIGHT_HAMSTRING] > 0
        ]
        chosen_date = max(paired_dates) if paired_dates else max(dated)
        vals = dated[chosen_date]
        left_val = vals.get(_LEFT_HAMSTRING)
        right_val = vals.get(_RIGHT_HAMSTRING)
        cmj_val = vals.get(_CMJ)

        asym_str = ''
        if left_val is not None and right_val is not None and left_val > 0 and right_val > 0:
            asym = float(limb_symmetry_index(left_val, right_val)['asymmetry_pct'])
            asym_str = _fmt_csv_num(asym, decimals=2)
        if left_val is not None:
            exported_series.add(_LEFT_HAMSTRING)
        if right_val is not None:
            exported_series.add(_RIGHT_HAMSTRING)
        if cmj_val is not None:
            exported_series.add(_CMJ)

        athlete = workspace.athletes.get(aid)
        raw_name = athlete.name.strip() if (use_real_names and athlete is not None and athlete.name.strip()) else aid
        writer.writerow([
            _csv_safe_text(raw_name),
            chosen_date.isoformat(),
            _fmt_csv_num(left_val),
            _fmt_csv_num(right_val),
            asym_str,
            _fmt_csv_num(cmj_val),
        ])

    warnings: list[str] = []
    for key in targets:
        if key not in exported_series:
            continue
        definition = workspace.catalog.get(key)
        if definition is None or not comparable(definition, workspace.confirmed):
            warnings.append(
                f'Protocol unconfirmed for {key[0]} ({key[1]}): confirm the measurement procedure before interpreting exported values.'
            )

    return stream.getvalue().encode('utf-8'), warnings
