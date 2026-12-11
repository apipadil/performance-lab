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
