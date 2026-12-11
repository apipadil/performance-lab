"""Build a filtered report model and a small, offline chart shared by every format."""
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from math import ceil

from PIL import Image, ImageDraw, ImageFont

from core.catalog import comparable
from core.data import Result, Workspace, by_athlete, split_series
from core.statistics import cohen_dz, describe, latest_per_athlete, longitudinal, reliability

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
            dz = cohen_dz([pair[0].value for pair in pairs], [pair[1].value for pair in pairs])
            dz_text = f'{dz:.{workspace.preferences.decimals}f}' if dz is not None else 'undefined (insufficient pairs or no variation in differences)'
            notes.append(f'Paired Cohen’s dz (mean post−pre / sample SD of differences): {dz_text}; n={len(pairs)} paired athletes.')
    if any(row[5] == 'Unconfirmed' for row in protocols):
        notes.append('Unconfirmed protocol: individual observations and arithmetic changes are shown without pooling or directional interpretation.')
    if any(row[6] is not None for row in protocols):
        notes.append('MDC95 = 1.96 × √2 × externally supplied SEM. Beyond MDC95 does not imply practical importance.')
    if len(rows) > 24 or len(summaries) > 12 or len(protocols) > 12:
        notes.append('Document and slide tables may show excerpts. Use XLSX for all filtered data and definitions.')
    first_key = chart_series or next(iter(groups))
    first_series = groups[first_key]
    confirmed = comparable(workspace.catalog[first_key], workspace.confirmed)
    if kind == 'Team snapshot' and confirmed:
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
    return Report(kind, workspace.preferences.brand, generated or date.today(),
                  f'{rows[0].date.isoformat()} to {rows[-1].date.isoformat()}', workspace.demo, rows, summaries, protocols,
                  roster, notes, _chart(points, x_values, connected=confirmed and x_values is not None), title,
                  len({(row.athlete_id, row.date) for row in rows}))


def _chart(points: list[tuple[str, float]], dates: list[int] | None, *, connected: bool) -> bytes:
    image = Image.new('RGB', (1050, 410), '#f6f9fd')
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=17)
    x0, x1, y0, y1 = 158, 1005, 32, 320
    low, high = min(v for _, v in points), max(v for _, v in points)
    pad = (high - low) * .10 if low != high else max(abs(low) * .08, .001)
    low, high = low - pad, high + pad
    for tick in range(5):
        y = y1 - (y1-y0) * tick / 4
        draw.line((x0, y, x1, y), fill='#d5e0ee', width=1)
        draw.text((x0-12, y), f'{low+(high-low)*tick/4:.5g}', font=font, anchor='rm', fill='#334155')
    x_axis = dates or list(range(len(points)))
    xmin, xmax = min(x_axis), max(x_axis)
    coords = [(x0 + (x1-x0) * (.5 if xmin == xmax else (x-xmin)/(xmax-xmin)),
               y1 - (y1-y0) * (v-low)/(high-low)) for x, (_, v) in zip(x_axis, points)]
    if connected and len(coords) > 1:
        draw.line(coords, fill='#1d5dd8', width=4)
    stride = max(1, ceil(len(points)/6))
    last_label_x = -1000
    for i, ((x, y), (name, _)) in enumerate(zip(coords, points)):
        draw.ellipse((x-5, y-5, x+5, y+5), fill='#1355ca')
        if (i % stride == 0 or i == len(points)-1) and x - last_label_x > 140:
            draw.text((min(x, 970), y1+20), name[:16], font=font, anchor='mt', fill='#334155')
            last_label_x = x
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()
