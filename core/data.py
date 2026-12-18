"""In-memory CSV validation, observation selection and explicitly guarded edits."""
import csv
import io
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Mapping

import pandas as pd

from core.catalog import Athlete, ID_PATTERN, Preferences, TestDefinition, safe_label, starter_catalog

FIELDS = ('date', 'athlete_id', 'test', 'value', 'unit')
LIMIT = 2_000_000


@dataclass(frozen=True)
class Result:
    date: date
    athlete_id: str
    test: str
    value: float
    unit: str

    @property
    def series(self) -> tuple[str, str]:
        return self.test, self.unit

    @property
    def key(self) -> tuple[str, str, str, date]:
        return self.athlete_id, self.test, self.unit, self.date

    def cells(self) -> tuple[str, str, str, float, str]:
        return self.date.isoformat(), self.athlete_id, self.test, self.value, self.unit


@dataclass(frozen=True)
class Issue:
    row: int | None
    severity: str
    message: str


@dataclass
class Validation:
    valid: list[Result] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    rejected: int = 0
    fatal: bool = False

    @property
    def warnings(self) -> int:
        return sum(issue.severity == 'Review' for issue in self.issues)


@dataclass
class Workspace:
    rows: dict[tuple[str, str, str, date], Result] = field(default_factory=dict)
    catalog: dict[tuple[str, str], TestDefinition] = field(default_factory=starter_catalog)
    athletes: dict[str, Athlete] = field(default_factory=dict)
    confirmed: set[tuple[str, str]] = field(default_factory=set)
    preferences: Preferences = field(default_factory=Preferences)
    demo: bool = False
    revision: int = 0

    def changed(self) -> None:
        self.revision += 1

    def add(self, records: Iterable[Result], replace: tuple[str, str, str, date] | None = None) -> None:
        incoming = list(records)
        keys = {row.key for row in incoming}
        existing = self.rows.keys() - {replace}
        if len(keys) != len(incoming) or keys & existing:
            raise ValueError('Duplicate observations were not saved.')
        if replace is not None:
            del self.rows[replace]
        for row in incoming:
            self.rows[row.key] = row
        # A new or edited observation may come from another procedure. Reconfirm explicitly.
        affected = {row.series for row in incoming}
        if replace is not None:
            affected.add((replace[1], replace[2]))
        self.confirmed.difference_update(affected)
        self.changed()

    def ids(self) -> list[str]:
        return sorted(set(self.athletes) | {row.athlete_id for row in self.rows.values()})

    def save_definition(self, definition: TestDefinition) -> None:
        definition.validate()
        if any((name.casefold(), unit.casefold()) == (definition.name.casefold(), definition.unit.casefold())
               and (name, unit) != definition.key for name, unit in self.catalog):
            raise ValueError('A definition with different letter case already exists.')
        old = self.catalog.get(definition.key)
        has_results = any(row.series == definition.key for row in self.rows.values())
        if old and has_results and old.protocol and old.protocol != definition.protocol:
            raise ValueError('A protocol with recorded results is locked. Register a new test name for a revised protocol.')
        self.catalog[definition.key] = definition
        self.confirmed.discard(definition.key)
        self.changed()


def parse_row(row: Mapping[str | None, str | list[str] | None],
              catalog: Mapping[tuple[str, str], TestDefinition]) -> tuple[Result, list[str]]:
    if set(row) != set(FIELDS) or any(not isinstance(v, str) or not v.strip() for v in row.values()):
        raise ValueError('Missing value or incorrect number of columns.')
    raw_date, athlete, test, value, unit = (str(row[key]) for key in FIELDS)
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', raw_date):
        raise ValueError('Invalid date: expected YYYY-MM-DD.')
    try:
        day = date.fromisoformat(raw_date)
    except ValueError:
        raise ValueError('Invalid calendar date.') from None
    athlete, test, unit = athlete.strip(), test.strip(), unit.strip()
    if not ID_PATTERN.fullmatch(athlete):
        raise ValueError('Invalid athlete ID: use 1–48 ASCII letters, digits, dots, underscores or hyphens; start alphanumeric.')
    if not safe_label(test, 64) or not safe_label(unit, 16):
        raise ValueError('Invalid test name or unit.')
    if (test, unit) not in catalog:
        known = [(name, u) for name, u in catalog if name.casefold() == test.casefold()]
        if not known:
            raise ValueError('Unknown test name. Match the catalog or register the test in Settings.')
        if not any(name == test for name, _ in known):
            raise ValueError('Inconsistent test name capitalization. Match the catalog exactly.')
        raise ValueError('Unexpected unit for this test. Match the catalog exactly; no automatic conversion.')
    if not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?', value.strip()):
        raise ValueError('Invalid numeric value: enter a finite decimal number.')
    number = float(value)
    if not math.isfinite(number) or abs(number) > 1e12:
        raise ValueError('Value is non-finite or exceeds the supported ±10¹² range.')
    definition = catalog[test, unit]
    if test == 'Body Composition' and not definition.protocol.strip():
        raise ValueError('Document the body-composition measurement methodology before entering results.')
    warnings = []
    if ((definition.review_min is not None and number < definition.review_min) or
            (definition.review_max is not None and number > definition.review_max)):
        warnings.append('Outside configured review range; verify the measurement and unit.')
    if not definition.protocol.strip():
        warnings.append('Protocol is undocumented; comparative interpretation is disabled.')
    return Result(day, athlete, test, number, unit), warnings


def validate_csv(data: bytes, catalog: Mapping[tuple[str, str], TestDefinition],
                 existing: Iterable[tuple[str, str, str, date]] = (), filename: str = 'upload.csv') -> Validation:
    def fatal(message: str) -> Validation:
        return Validation(issues=[Issue(None, 'Error', message)], fatal=True)

    if not filename.lower().endswith('.csv'):
        return fatal('Unsupported file type. Choose a .csv file.')
    if len(data) > LIMIT:
        return fatal('CSV exceeds the 2 MB limit (2,000,000 bytes).')
    try:
        reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=True)
        headers = reader.fieldnames or ()
        if len(headers) != len(FIELDS) or set(headers) != set(FIELDS):
            return fatal('Expected exactly these headers: ' + ', '.join(FIELDS))
        parsed, validation = [], Validation()
        for row in reader:
            line = reader.line_num
            try:
                result, warnings = parse_row(row, catalog)
            except ValueError as error:
                validation.issues.append(Issue(line, 'Error', str(error)))
                validation.rejected += 1
            else:
                parsed.append((line, result, warnings))
    except (UnicodeError, csv.Error):
        return fatal('Use a well-formed UTF-8 CSV file. No rows can be imported from this file.')
    if not parsed and not validation.rejected:
        return fatal('The CSV has no observations.')
    occurrences = Counter(result.key for _, result, _ in parsed)
    known = set(existing)
    for line, result, warnings in parsed:
        if occurrences[result.key] > 1 or result.key in known:
            validation.rejected += 1
            message = 'Duplicate observation within file; all occurrences rejected.' if occurrences[result.key] > 1 else 'Observation already exists in the workspace.'
            validation.issues.append(Issue(line, 'Error', message))
        else:
            validation.valid.append(result)
            validation.issues.extend(Issue(line, 'Review', message) for message in warnings)
    validation.issues.sort(key=lambda issue: issue.row or 0)
    return validation


def select(rows: Iterable[Result], *, athletes=(), dates=None, categories=(), tests=(), units=(), catalog=None) -> list[Result]:
    return sorted((row for row in rows if (not athletes or row.athlete_id in athletes)
                   and (not dates or dates[0] <= row.date <= dates[1])
                   and (not categories or (catalog and catalog[row.series].category in categories))
                   and (not tests or row.test in tests) and (not units or row.unit in units)),
                  key=lambda row: (row.date, row.athlete_id, row.test, row.unit))


def split_series(rows: Iterable[Result]) -> dict[tuple[str, str], list[Result]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.series].append(row)
    return dict(sorted(grouped.items()))


def by_athlete(rows: Iterable[Result]) -> dict[str, list[Result]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.athlete_id].append(row)
    return {key: sorted(values, key=lambda row: row.date) for key, values in sorted(grouped.items())}


def frame(rows: Iterable[Result]) -> pd.DataFrame:
    return pd.DataFrame([row.cells() for row in rows], columns=FIELDS)


def csv_bytes(rows: Iterable[Result]) -> bytes:
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(FIELDS)
    writer.writerows(row.cells() for row in rows)
    return stream.getvalue().encode('utf-8')


SNAPSHOT_VERSION = 1
SNAPSHOT_LIMIT = 5_000_000


def workspace_to_json(workspace: Workspace) -> bytes:
    """Serialize an entire in-memory workspace to a portable UTF-8 JSON snapshot."""
    import json

    payload = {
        'schema_version': SNAPSHOT_VERSION,
        'demo': workspace.demo,
        'preferences': {
            'brand': workspace.preferences.brand,
            'default_unit': workspace.preferences.default_unit,
            'sports': list(workspace.preferences.sports),
            'teams': list(workspace.preferences.teams),
            'minimum_cohort': workspace.preferences.minimum_cohort,
            'decimals': workspace.preferences.decimals,
        },
        'catalog': [
            {
                'name': d.name, 'category': d.category, 'unit': d.unit, 'description': d.description,
                'protocol': d.protocol, 'direction': d.direction, 'review_min': d.review_min,
                'review_max': d.review_max, 'reference': d.reference, 'reference_source': d.reference_source,
                'sem': d.sem, 'reliability_source': d.reliability_source,
            }
            for _, d in sorted(workspace.catalog.items())
        ],
        'confirmed': [list(key) for key in sorted(workspace.confirmed)],
        'athletes': [
            {
                'athlete_id': a.athlete_id, 'name': a.name, 'sport': a.sport, 'team': a.team,
                'position': a.position, 'dob': a.dob.isoformat() if a.dob else None, 'sex': a.sex,
                'height_cm': a.height_cm, 'body_mass_kg': a.body_mass_kg, 'notes': a.notes,
            }
            for _, a in sorted(workspace.athletes.items())
        ],
        'observations': [
            {'date': r.date.isoformat(), 'athlete_id': r.athlete_id, 'test': r.test, 'value': r.value, 'unit': r.unit}
            for r in sorted(workspace.rows.values(), key=lambda row: (row.date, row.athlete_id, row.test, row.unit))
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False).encode('utf-8')


def workspace_from_json(data: bytes) -> Workspace:
    """Strictly validate and restore a local JSON snapshot into an editable in-memory workspace."""
    import json

    if len(data) > SNAPSHOT_LIMIT:
        raise ValueError('Workspace snapshot exceeds the 5 MB limit.')
    try:
        raw = json.loads(data.decode('utf-8-sig'))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError('Snapshot is not valid UTF-8 JSON.') from error
    if not isinstance(raw, dict) or raw.get('schema_version') != SNAPSHOT_VERSION:
        raise ValueError(f'Unsupported workspace snapshot schema version (expected {SNAPSHOT_VERSION}).')

    w = Workspace(demo=False)
    # Restore catalog definitions
    raw_catalog = raw.get('catalog')
    if not isinstance(raw_catalog, list):
        raise ValueError('Snapshot catalog must be a list of test definitions.')
    for item in raw_catalog:
        if not isinstance(item, dict):
            raise ValueError('Each catalog entry must be an object.')
        definition = TestDefinition(
            name=str(item.get('name', '')).strip(),
            category=str(item.get('category', '')).strip(),
            unit=str(item.get('unit', '')).strip(),
            description=str(item.get('description', '')).strip(),
            protocol=str(item.get('protocol', '')).strip(),
            direction=str(item.get('direction', 'neutral')).strip(),
            review_min=item.get('review_min'),
            review_max=item.get('review_max'),
            reference=item.get('reference'),
            reference_source=str(item.get('reference_source', '')).strip(),
            sem=item.get('sem'),
            reliability_source=str(item.get('reliability_source', '')).strip(),
        )
        definition.validate()
        w.catalog[definition.key] = definition

    # Restore preferences
    raw_prefs = raw.get('preferences', {})
    if not isinstance(raw_prefs, dict):
        raise ValueError('Snapshot preferences must be an object.')
    brand = str(raw_prefs.get('brand', 'Performance Lab')).strip() or 'Performance Lab'
    if not brand.isprintable() or len(brand) > 64:
        raise ValueError('Invalid brand in snapshot preferences.')
    default_unit = str(raw_prefs.get('default_unit', '')).strip()
    sports = tuple(sorted({str(s).strip() for s in raw_prefs.get('sports', []) if str(s).strip().isprintable()}))
    teams = tuple(sorted({str(t).strip() for t in raw_prefs.get('teams', []) if str(t).strip().isprintable()}))
    min_cohort = int(raw_prefs.get('minimum_cohort', 4))
    decimals = int(raw_prefs.get('decimals', 2))
    if not 3 <= min_cohort <= 50 or not 0 <= decimals <= 6:
        raise ValueError('Invalid cohort minimum or decimal precision in snapshot preferences.')
    w.preferences = Preferences(brand, default_unit, sports, teams, min_cohort, decimals)

    # Restore athletes
    raw_athletes = raw.get('athletes', [])
    if not isinstance(raw_athletes, list):
        raise ValueError('Snapshot athletes must be a list.')
    for item in raw_athletes:
        if not isinstance(item, dict):
            raise ValueError('Each athlete entry must be an object.')
        aid = str(item.get('athlete_id', '')).strip()
        if not ID_PATTERN.fullmatch(aid):
            raise ValueError(f'Invalid athlete ID in snapshot: {aid!r}')
        dob_raw = item.get('dob')
        dob = date.fromisoformat(dob_raw) if dob_raw else None
        h = item.get('height_cm')
        m = item.get('body_mass_kg')
        for val in (h, m):
            if val is not None and (isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val <= 0):
                raise ValueError(f'Invalid anthropometric value for athlete {aid}.')
        w.athletes[aid] = Athlete(
            athlete_id=aid,
            name=str(item.get('name', '')).strip(),
            sport=str(item.get('sport', '')).strip(),
            team=str(item.get('team', '')).strip(),
            position=str(item.get('position', '')).strip(),
            dob=dob,
            sex=str(item.get('sex', '')).strip(),
            height_cm=float(h) if h is not None else None,
            body_mass_kg=float(m) if m is not None else None,
            notes=str(item.get('notes', '')).strip(),
        )

    # Restore observations via parse_row for identical strict validation
    raw_obs = raw.get('observations', [])
    if not isinstance(raw_obs, list):
        raise ValueError('Snapshot observations must be a list.')
    parsed_rows = []
    for idx, item in enumerate(raw_obs, start=1):
        if not isinstance(item, dict):
            raise ValueError(f'Observation #{idx} must be an object.')
        row_map = {
            'date': str(item.get('date', '')),
            'athlete_id': str(item.get('athlete_id', '')),
            'test': str(item.get('test', '')),
            'value': str(item.get('value', '')),
            'unit': str(item.get('unit', '')),
        }
        result, _ = parse_row(row_map, w.catalog)
        parsed_rows.append(result)
    if parsed_rows:
        w.add(parsed_rows)

    # Restore confirmed protocols (only when documented)
    raw_confirmed = raw.get('confirmed', [])
    if not isinstance(raw_confirmed, list):
        raise ValueError('Snapshot confirmed protocols must be a list.')
    for pair in raw_confirmed:
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            key = (str(pair[0]), str(pair[1]))
            if key in w.catalog and w.catalog[key].protocol.strip():
                w.confirmed.add(key)

    w.changed()
    return w
