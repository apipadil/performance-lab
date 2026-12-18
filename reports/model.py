"""Build a filtered report model and high-DPI offline chart shared by every format."""
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from math import ceil

from PIL import Image, ImageDraw

from core.catalog import comparable
from core.data import Result, Workspace, by_athlete, split_series
from core.statistics import cohen_dz, describe, hedges_gz, latest_per_athlete, longitudinal, reliability
from reports.typography import load_font

KINDS = ('Individual athlete', 'Team snapshot', 'Testing summary', 'Longitudinal performance', 'Pre/post comparison')
LIM = 'Descriptive results only. Testing sessions are athlete-days. No readiness scores, p-values or causal claims.'


@dataclass(frozen=True)
class Report:
    title: str
    brand: str
    generated: date
    period: str
    demo: bool
    rows: list[Result]
    summaries: list[tuple]
    protocols: list[tuple]
    roster: list[tuple]
    notes: list[str]
    chart: bytes
    chart_context: str
    session_count: int
    chart_points: tuple[tuple[str, float], ...] = ()
    chart_unit: str = ''
    chart_metric: str = ''
    chart_direction: str = 'neutral'
    chart_mdc: float | None = None
    chart_confirmed: bool = False
    chart_is_bar: bool = False

    @property
    def intro(self) -> list[str]:
        def count(n, label):
            return f'{n} {label}{"" if n == 1 else "s"}'

        lines = [f'Generated {self.generated.isoformat()} · Period {self.period}',
                 ' · '.join((count(len(self.roster), 'athlete'), count(len(self.rows), 'observation'),
                             count(self.session_count, 'athlete-day')))]
        return ['FICTIONAL DEMO DATA', *lines] if self.demo else lines


SUMMARY = ('Athlete / scope', 'Test', 'Unit', 'n', 'Mean', 'SD', 'First', 'Latest', 'Change', 'Interpretation')
PROTOCOL = ('Test', 'Unit', 'Description', 'Procedure', 'Direction', 'Status', 'SEM', 'MDC95', 'Reliability source')
ROSTER = ('Athlete ID', 'Name', 'Sport', 'Team', 'Position')


def make_report(rows: list[Result], workspace: Workspace, kind: str, *, include_metadata: bool = False,
                pre_post: tuple[date, date] | None = None, generated: date | None = None,
                chart_series: tuple[str, str] | None = None) -> Report:
    if kind not in KINDS or not rows:
        raise ValueError('Choose a supported report type and a nonempty selection.')
    if kind == 'Individual athlete' and len({row.athlete_id for row in rows}) != 1:
        raise ValueError('An individual report requires one athlete.')
    groups = split_series(rows)
    if chart_series is not None and chart_series not in groups:
        raise ValueError('Choose a chart series present in the filtered observations.')
    if kind == 'Pre/post comparison':
        if (len(groups) != 1 or not pre_post or pre_post[0] >= pre_post[1]
                or not comparable(workspace.catalog[next(iter(groups))], workspace.confirmed)):
            raise ValueError('Choose one confirmed protocol and two ordered dates.')
        pairs = {athlete: [row for row in items if row.date in pre_post] for athlete, items in by_athlete(rows).items()}
        rows = [row for pair in pairs.values() if {x.date for x in pair} == set(pre_post) for row in pair]
        if not rows:
            raise ValueError('No athletes have observations on both selected dates.')
        groups = split_series(rows)
    rows = sorted(rows, key=lambda row: (row.date, row.athlete_id, row.test, row.unit))
    grouped = by_athlete(rows)
    roster = []
    for athlete in grouped:
        profile = workspace.athletes.get(athlete) if include_metadata else None
        roster.append((athlete, profile.name, profile.sport, profile.team, profile.position) if profile else (athlete, '', '', '', ''))
    notes = [LIM, 'Means and sample standard deviations describe the observations indicated; missing SD indicates fewer than two values.',
             'First/latest refer to the selected reporting period. Different test/unit definitions are not pooled.']
    if kind == 'Team snapshot':
        notes.append('Cohort rows use one latest result per athlete; testing dates may differ in the selected period.')
    summaries, protocols = [], []
    for key, observations in groups.items():
        definition = workspace.catalog[key]
        confirmed = comparable(definition, workspace.confirmed)
        sem, mdc = reliability(definition, confirmed)
        protocols.append((*key, definition.description, definition.protocol or 'Not documented', definition.direction,
                          'Confirmed' if confirmed else 'Unconfirmed', sem, mdc,
                          definition.reliability_source if sem is not None else ''))
        if kind == 'Team snapshot' and confirmed:
            latest = latest_per_athlete(observations)
            stats = describe(row.value for row in latest.values())
            summaries.append(('Selected cohort', *key, stats.n, stats.mean, stats.sd, None, None, None, 'One latest result per athlete.'))
        for athlete, series in by_athlete(observations).items():
            info = longitudinal(series, definition, confirmed)
            stats = describe(row.value for row in series) if confirmed else None
            summaries.append((athlete, *key, len(series), stats.mean if stats else None, stats.sd if stats else None,
                              info['baseline'].value, info['latest'].value, info['change'], info['interpretation']))
        if kind == 'Pre/post comparison':
            pairs = list(by_athlete(observations).values())
            pre_vals = [pair[0].value for pair in pairs]
            post_vals = [pair[1].value for pair in pairs]
            dz = cohen_dz(pre_vals, post_vals)
            gz = hedges_gz(pre_vals, post_vals)
            d = workspace.preferences.decimals
            dz_text = f'{dz:.{d}f}' if dz is not None else 'undefined (insufficient pairs or no variation in differences)'
            gz_part = f' · Hedges’ gz: {gz:.{d}f}' if gz is not None else ''
            notes.append(f'Paired Cohen’s dz (mean post−pre / sample SD of differences): {dz_text}{gz_part}; n={len(pairs)} paired athletes.')
    if any(row[5] == 'Unconfirmed' for row in protocols):
        notes.append('Unconfirmed protocol: individual observations and arithmetic changes are shown without pooling or directional interpretation.')
    if any(row[6] is not None for row in protocols):
        notes.append('MDC95 = 1.96 × √2 × externally supplied SEM. Beyond MDC95 does not imply practical importance.')
    if len(rows) > 24 or len(summaries) > 12 or len(protocols) > 12:
        notes.append('Document and slide tables may show excerpts. Use XLSX for all filtered data and definitions.')
    first_key = chart_series or next(iter(groups))
    first_series = groups[first_key]
    first_def = workspace.catalog[first_key]
    confirmed = comparable(first_def, workspace.confirmed)
    _, chart_mdc = reliability(first_def, confirmed)
    is_bar = kind == 'Team snapshot' and confirmed
    if is_bar:
        chart_items = list(latest_per_athlete(first_series).values())[:12]
        points = [(row.athlete_id, row.value) for row in chart_items]
        label = 'Latest per athlete (up to 12; ID order)'
        x_values = None
    else:
        athlete, series = next(iter(by_athlete(first_series).items()))
        step = max(1, ceil(len(series) / 90))
        sampled = series[::step]
        if sampled[-1] != series[-1]:
            sampled.append(series[-1])
        points = [(row.date.isoformat(), row.value) for row in sampled]
        x_values = [row.date.toordinal() for row in sampled]
        label = f'{athlete} · observations' + (f' (every {step}th + final)' if step > 1 else '')
    title = f'{first_key[0]} ({first_key[1]}) — {label}'
    chart_png = _chart(
        points, x_values, connected=confirmed and x_values is not None,
        unit=first_key[1], mdc=chart_mdc if not is_bar else None, bar_mode=is_bar,
    )
    return Report(
        kind, workspace.preferences.brand, generated or date.today(),
        f'{rows[0].date.isoformat()} to {rows[-1].date.isoformat()}', workspace.demo, rows, summaries, protocols,
        roster, notes, chart_png, title, len({(row.athlete_id, row.date) for row in rows}),
        chart_points=tuple(points), chart_unit=first_key[1], chart_metric=first_key[0],
        chart_direction=first_def.direction, chart_mdc=chart_mdc, chart_confirmed=confirmed, chart_is_bar=is_bar,
    )


def _chart(points: list[tuple[str, float]], dates: list[int] | None, *, connected: bool,
           unit: str = '', mdc: float | None = None, bar_mode: bool = False, transparent: bool = False) -> bytes:
    """Render a 2x supersampled editorial chart PNG with Inter typography and optional MDC95 band."""
    scale = 2
    w, h = 1050 * scale, 410 * scale
    bg = (0, 0, 0, 0) if transparent else (247, 250, 253, 255)
    image = Image.new('RGBA', (w, h), bg)
    draw = ImageDraw.Draw(image, 'RGBA')
    font_tick = load_font(15 * scale, 'regular')
    font_bold = load_font(15 * scale, 'bold')
    font_small = load_font(13 * scale, 'medium')

    x0, x1, y0, y1 = 148 * scale, 1002 * scale, 46 * scale, 326 * scale
    if not transparent:
        draw.rounded_rectangle((4, 4, w - 5, h - 5), radius=14 * scale, fill=(247, 250, 253, 255),
                               outline=(216, 226, 240, 255), width=2)

    vals = [v for _, v in points]
    low, high = min(vals), max(vals)
    if mdc is not None and points:
        base = points[0][1]
        low = min(low, base - mdc)
        high = max(high, base + mdc)
    if bar_mode and low > 0:
        low = min(low * 0.85, 0.0 if low < high * 0.35 else low * 0.9)
    pad = (high - low) * 0.14 if low != high else max(abs(low) * 0.1, 0.01)
    low, high = low - pad, high + pad

    def to_y(val: float) -> float:
        return y1 - (y1 - y0) * (val - low) / (high - low)

    # Subtle gridlines & Y labels
    for tick in range(5):
        y = y1 - (y1 - y0) * tick / 4
        grid_color = (210, 222, 238, 175) if tick > 0 else (160, 176, 198, 220)
        draw.line((x0, y, x1, y), fill=grid_color, width=scale)
        val_lbl = f'{low + (high - low) * tick / 4:.5g}'
        draw.text((x0 - 16 * scale, y), val_lbl, font=font_tick, anchor='rm', fill=(51, 65, 85, 255))

    if unit:
        draw.text((x0, 18 * scale), f'UNIT · {unit}', font=font_small, anchor='lm', fill=(71, 85, 105, 255))

    # Optional MDC95 noise-floor band around baseline (composited on separate RGBA layer for true alpha blending)
    if connected and mdc is not None and points:
        base = points[0][1]
        by_top = to_y(base + mdc)
        by_bot = to_y(base - mdc)
        by_mid = to_y(base)
        band_layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        bdraw = ImageDraw.Draw(band_layer, 'RGBA')
        bdraw.rectangle((x0, by_top, x1, by_bot), fill=(29, 93, 216, 28))
        image.alpha_composite(band_layer)
        draw = ImageDraw.Draw(image, 'RGBA')
        for dash_x in range(x0, x1, 14 * scale):
            draw.line((dash_x, by_mid, min(dash_x + 7 * scale, x1), by_mid), fill=(100, 116, 139, 170), width=scale)
        draw.text((x1 - 8 * scale, by_top + 6 * scale), f'Baseline ± MDC95 ({mdc:.3g} {unit})',
                  font=font_small, anchor='rt', fill=(29, 93, 216, 230))

    if bar_mode:
        n = len(points)
        slot = (x1 - x0) / max(1, n)
        bar_w = min(64 * scale, max(18 * scale, slot * 0.56))
        for i, (name, v) in enumerate(points):
            cx = x0 + slot * (i + 0.5)
            yt = to_y(v)
            draw.rounded_rectangle((cx - bar_w / 2, yt, cx + bar_w / 2, y1), radius=6 * scale,
                                   fill=(29, 93, 216, 232))
            draw.text((cx, yt - 10 * scale), f'{v:.4g}', font=font_bold, anchor='mb', fill=(16, 33, 59, 255))
            draw.text((cx, y1 + 20 * scale), name[:12], font=font_tick, anchor='mt', fill=(51, 65, 85, 255))
    else:
        x_axis = dates or list(range(len(points)))
        xmin, xmax = min(x_axis), max(x_axis)
        plot_x0, plot_x1 = x0 + 20 * scale, x1 - 20 * scale
        coords = [(plot_x0 + (plot_x1 - plot_x0) * (0.5 if xmin == xmax else (x - xmin) / (xmax - xmin)), to_y(v))
                  for x, (_, v) in zip(x_axis, points)]
        if connected and len(coords) > 1:
            poly = [(coords[0][0], y1), *coords, (coords[-1][0], y1)]
            fill_layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
            ImageDraw.Draw(fill_layer, 'RGBA').polygon(poly, fill=(29, 93, 216, 26))
            image.alpha_composite(fill_layer)
            draw = ImageDraw.Draw(image, 'RGBA')
            draw.line(coords, fill=(21, 86, 202, 255), width=4 * scale, joint='curve')
        stride = max(1, ceil(len(points) / 6))
        last_label_x = -1000 * scale
        highlight = {0, len(points) - 1}
        if len(points) > 2:
            highlight.add(max(range(len(points)), key=lambda idx: points[idx][1]))
            highlight.add(min(range(len(points)), key=lambda idx: points[idx][1]))
        last_val_x = -1000 * scale
        for i, ((x, y), (name, v)) in enumerate(zip(coords, points)):
            r_outer = 6.5 * scale
            r_inner = 3.2 * scale
            draw.ellipse((x - r_outer, y - r_outer, x + r_outer, y + r_outer), fill=(21, 86, 202, 255))
            draw.ellipse((x - r_inner, y - r_inner, x + r_inner, y + r_inner), fill=(247, 250, 253, 255))
            if (len(points) <= 8 or i in highlight) and x - last_val_x > 64 * scale:
                y_off = -16 * scale if y > y0 + 28 * scale else 18 * scale
                anchor = 'mb' if y_off < 0 else 'mt'
                draw.text((x, y + y_off), f'{v:.4g}', font=font_bold, anchor=anchor, fill=(16, 33, 59, 255))
                last_val_x = x
            if (i % stride == 0 or i == len(points) - 1) and x - last_label_x > 130 * scale:
                draw.text((min(x, 965 * scale), y1 + 22 * scale), name[:16], font=font_tick, anchor='mt', fill=(51, 65, 85, 255))
                last_label_x = x

    final = image.resize((1050, 410), Image.Resampling.LANCZOS)
    if not transparent:
        final = final.convert('RGB')
    buffer = BytesIO()
    final.save(buffer, format='PNG', optimize=True)
    return buffer.getvalue()
