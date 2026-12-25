"""In-memory CSV validation, observation selection and explicitly guarded edits."""
import csv
import io
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Iterable, Mapping

import pandas as pd

from core.catalog import (
    AVAILABILITY_STATUSES,
    ID_PATTERN,
    SESSION_TYPES,
    SQUAD_TIERS,
    Athlete,
    BilateralPair,
    LoadThresholds,
    Preferences,
    Squad,
    TestBattery,
    TestDefinition,
    TestingWindow,
    safe_label,
    starter_catalog,
)

FIELDS = ('date', 'athlete_id', 'test', 'value', 'unit')
ROSTER_FIELDS = (
    'athlete_id', 'name', 'sport', 'team', 'squad_id', 'position', 'dob', 'sex',
    'height_cm', 'sitting_height_cm', 'anthro_measured_date', 'body_mass_kg',
    'father_height_cm', 'mother_height_cm', 'notes',
)
LOAD_FIELDS = (
    'date', 'athlete_id', 'session_type', 'session_label', 'duration_min', 'rpe',
    'srpe_au', 'total_distance_m', 'hsr_distance_m', 'sprint_distance_m',
    'accelerations', 'decelerations', 'max_speed_kmh', 'notes',
)
WELLNESS_FIELDS = (
    'date', 'athlete_id', 'sleep_quality', 'fatigue', 'soreness', 'stress', 'mood',
    'sleep_hours', 'readiness_1_10', 'notes',
)
LIMIT = 2_000_000
_DATE_RE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
_NUM_RE = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
_INT_RE = re.compile(r'[0-9]+')
_MODES = ('memory', 'demo', 'real_sample', 'local_db')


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


@dataclass(frozen=True)
class LoadEntry:
    obs_date: date
    athlete_id: str
    session_type: str = 'Training'
    session_label: str = 'Main'
    duration_min: float | None = None
    rpe: float | None = None
    srpe_au: float | None = None
    total_distance_m: float | None = None
    hsr_distance_m: float | None = None
    sprint_distance_m: float | None = None
    accelerations: int | None = None
    decelerations: int | None = None
    max_speed_kmh: float | None = None
    notes: str = ''

    @property
    def key(self) -> tuple[date, str, str, str]:
        return self.obs_date, self.athlete_id, self.session_type, self.session_label


@dataclass(frozen=True)
class WellnessEntry:
    obs_date: date
    athlete_id: str
    sleep_quality: float | None = None
    fatigue: float | None = None
    soreness: float | None = None
    stress: float | None = None
    mood: float | None = None
    sleep_hours: float | None = None
    readiness_1_10: float | None = None
    notes: str = ''

    @property
    def key(self) -> tuple[date, str]:
        return self.obs_date, self.athlete_id


@dataclass(frozen=True)
class AvailabilityEntry:
    obs_date: date
    athlete_id: str
    status: str = 'Available'
    notes: str = ''

    @property
    def key(self) -> tuple[date, str]:
        return self.obs_date, self.athlete_id


@dataclass(frozen=True)
class InjuryEpisode:
    episode_id: str
    athlete_id: str
    onset_date: date
    rtt_date: date | None = None
    rtp_date: date | None = None
    body_region: str = 'Other'
    side: str = 'Central/NA'
    mechanism: str = 'Unknown'
    context: str = 'Training'
    clinical_clearance_noted: bool = False
    notes: str = ''


@dataclass
class TableValidation:
    valid: list[Any] = field(default_factory=list)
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
    squads: dict[str, Squad] = field(default_factory=dict)
    windows: dict[str, TestingWindow] = field(default_factory=dict)
    batteries: dict[str, TestBattery] = field(default_factory=dict)
    bilateral_pairs: dict[str, BilateralPair] = field(default_factory=dict)
    load_entries: dict[tuple[date, str, str, str], LoadEntry] = field(default_factory=dict)
    wellness_entries: dict[tuple[date, str], WellnessEntry] = field(default_factory=dict)
    availability_entries: dict[tuple[date, str], AvailabilityEntry] = field(default_factory=dict)
    injury_episodes: dict[str, InjuryEpisode] = field(default_factory=dict)
    mode: str = 'memory'
    db_path: str | None = None
    sample_provenance: dict[str, Any] | None = None

    def changed(self) -> None:
        self.revision += 1

    def add(self, records: Iterable[Result], replace: tuple[str, str, str, date] | None = None,
            preserve_confirmed: bool = False) -> None:
        incoming = list(records)
        keys = {row.key for row in incoming}
        existing = self.rows.keys() - {replace}
        if len(keys) != len(incoming) or keys & existing:
            raise ValueError('Duplicate observations were not saved.')
        if replace is not None:
            del self.rows[replace]
        for row in incoming:
            self.rows[row.key] = row
        # A new or edited observation may come from another procedure unless explicitly preserved.
        if not preserve_confirmed:
            affected = {row.series for row in incoming}
            if replace is not None:
                affected.add((replace[1], replace[2]))
            self.confirmed.difference_update(affected)
        self.changed()

    def upsert_observations(self, records: Iterable[Result], overwrite: bool = False,
                            preserve_confirmed: bool = False) -> None:
        incoming = list(records)
        keys = {row.key for row in incoming}
        if len(keys) != len(incoming):
            raise ValueError('Duplicate observations within batch were not saved.')
        conflicts = keys & self.rows.keys()
        if conflicts and not overwrite:
            raise ValueError(f'Overwrite confirmation required for {len(conflicts)} existing observation(s).')
        for row in incoming:
            self.rows[row.key] = row
        if not preserve_confirmed:
            self.confirmed.difference_update({row.series for row in incoming})
        self.changed()

    def add_load_entries(self, entries: Iterable[LoadEntry], merge_gps: bool = False) -> None:
        incoming = list(entries)
        keys = {entry.key for entry in incoming}
        if len(keys) != len(incoming):
            raise ValueError('Duplicate load entries within batch were not saved.')
        conflicts = keys & self.load_entries.keys()
        if conflicts and not merge_gps:
            raise ValueError(f'Duplicate load entries were not saved ({len(conflicts)} conflict(s)).')
        for entry in incoming:
            normalized = entry
            if normalized.srpe_au is None and normalized.rpe is not None and normalized.duration_min is not None:
                normalized = replace(normalized, srpe_au=normalized.rpe * normalized.duration_min)
            existing = self.load_entries.get(normalized.key)
            if existing is not None and merge_gps:
                self.load_entries[normalized.key] = replace(
                    existing,
                    total_distance_m=normalized.total_distance_m if normalized.total_distance_m is not None else existing.total_distance_m,
                    hsr_distance_m=normalized.hsr_distance_m if normalized.hsr_distance_m is not None else existing.hsr_distance_m,
                    sprint_distance_m=normalized.sprint_distance_m if normalized.sprint_distance_m is not None else existing.sprint_distance_m,
                    accelerations=normalized.accelerations if normalized.accelerations is not None else existing.accelerations,
                    decelerations=normalized.decelerations if normalized.decelerations is not None else existing.decelerations,
                    max_speed_kmh=normalized.max_speed_kmh if normalized.max_speed_kmh is not None else existing.max_speed_kmh,
                    notes=existing.notes or normalized.notes,
                )
            else:
                self.load_entries[normalized.key] = normalized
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


def _safe_notes(value: str, label: str = 'notes', max_len: int = 500) -> str:
    text = value.strip()
    if not text:
        return ''
    if (len(text) > max_len or text[0] in '=+-@' or any(ch in text for ch in '<>')
            or any(not (ch.isprintable() or ch in '\n\r\t') for ch in text)):
        raise ValueError(f'Invalid {label}: avoid formula prefixes, angle brackets, and control characters.')
    return text


def _opt_safe_label(value: str, label: str, max_len: int = 64) -> str:
    text = value.strip()
    if not text:
        return ''
    if not safe_label(text, max_len):
        raise ValueError(f'Invalid {label}: use printable text up to {max_len} characters without formula prefixes.')
    return text


def _parse_iso_date(raw: str, label: str, required: bool = False) -> date | None:
    text = raw.strip()
    if not text:
        if required:
            raise ValueError(f'Missing {label}.')
        return None
    if not _DATE_RE.fullmatch(text):
        raise ValueError(f'Invalid {label}: expected YYYY-MM-DD.')
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f'Invalid calendar {label}.') from None


def _opt_float(raw: str, label: str, *, min_val: float | None = None, max_val: float | None = None,
               strict_gt: float | None = None) -> float | None:
    text = raw.strip()
    if not text:
        return None
    if not _NUM_RE.fullmatch(text):
        raise ValueError(f'Invalid {label}: enter a finite decimal number.')
    val = float(text)
    if not math.isfinite(val) or abs(val) > 1e12:
        raise ValueError(f'{label} must be finite and within ±10¹².')
    if strict_gt is not None and val <= strict_gt:
        raise ValueError(f'{label} must be greater than {strict_gt}.')
    if min_val is not None and val < min_val:
        raise ValueError(f'{label} must be at least {min_val}.')
    if max_val is not None and val > max_val:
        raise ValueError(f'{label} must be at most {max_val}.')
    return val


def _opt_int(raw: str, label: str) -> int | None:
    text = raw.strip()
    if not text:
        return None
    if not _INT_RE.fullmatch(text):
        raise ValueError(f'Invalid {label}: enter a non-negative integer.')
    val = int(text)
    if val > 1_000_000_000:
        raise ValueError(f'{label} exceeds the supported range.')
    return val


def _read_tabular_csv(data: bytes, filename: str, allowed_headers: tuple[str, ...],
                      required_headers: tuple[str, ...]) -> tuple[list[tuple[int, dict[str, str]]] | None, TableValidation]:
    def fatal(message: str) -> TableValidation:
        return TableValidation(issues=[Issue(None, 'Error', message)], fatal=True)

    if not filename.lower().endswith('.csv'):
        return None, fatal('Unsupported file type. Choose a .csv file.')
    if len(data) > LIMIT:
        return None, fatal('CSV exceeds the 2 MB limit (2,000,000 bytes).')
    try:
        reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=True)
        headers = list(reader.fieldnames or ())
        if not headers or len(headers) != len(set(headers)):
            return None, fatal('CSV headers are missing or duplicated.')
        unknown = [h for h in headers if h not in allowed_headers]
        missing = [h for h in required_headers if h not in headers]
        if unknown or missing:
            parts = []
            if missing:
                parts.append('missing required: ' + ', '.join(missing))
            if unknown:
                parts.append('unexpected: ' + ', '.join(unknown))
            return None, fatal('Invalid CSV headers (' + '; '.join(parts) + ').')
        rows: list[tuple[int, dict[str, str]]] = []
        validation = TableValidation()
        for row in reader:
            line = reader.line_num
            if None in row or any(not isinstance(v, str) for v in row.values()):
                validation.issues.append(Issue(line, 'Error', 'Malformed row: incorrect number of columns.'))
                validation.rejected += 1
                continue
            rows.append((line, {k: v for k, v in row.items() if k is not None}))
    except (UnicodeError, csv.Error):
        return None, fatal('Use a well-formed UTF-8 CSV file. No rows can be imported from this file.')
    if not rows and not validation.rejected:
        return None, fatal('The CSV has no data rows.')
    return rows, validation


def validate_roster_csv(data: bytes, filename: str = 'roster.csv') -> TableValidation:
    rows, validation = _read_tabular_csv(data, filename, ROSTER_FIELDS, ('athlete_id',))
    if rows is None:
        return validation
    parsed: list[tuple[int, Athlete]] = []
    for line, row in rows:
        try:
            aid = row.get('athlete_id', '').strip()
            if not ID_PATTERN.fullmatch(aid):
                raise ValueError('Invalid athlete ID: use 1–48 ASCII letters, digits, dots, underscores or hyphens.')
            squad_id = row.get('squad_id', '').strip()
            if squad_id and not ID_PATTERN.fullmatch(squad_id):
                raise ValueError('Invalid squad_id: use 1–48 ASCII letters, digits, dots, underscores or hyphens.')
            athlete = Athlete(
                athlete_id=aid,
                name=_opt_safe_label(row.get('name', ''), 'name', 64),
                sport=_opt_safe_label(row.get('sport', ''), 'sport', 64),
                team=_opt_safe_label(row.get('team', ''), 'team', 64),
                squad_id=squad_id,
                position=_opt_safe_label(row.get('position', ''), 'position', 64),
                dob=_parse_iso_date(row.get('dob', ''), 'dob'),
                sex=_opt_safe_label(row.get('sex', ''), 'sex', 16),
                height_cm=_opt_float(row.get('height_cm', ''), 'height_cm', strict_gt=0.0),
                sitting_height_cm=_opt_float(row.get('sitting_height_cm', ''), 'sitting_height_cm', strict_gt=0.0),
                anthro_measured_date=_parse_iso_date(row.get('anthro_measured_date', ''), 'anthro_measured_date'),
                body_mass_kg=_opt_float(row.get('body_mass_kg', ''), 'body_mass_kg', strict_gt=0.0),
                father_height_cm=_opt_float(row.get('father_height_cm', ''), 'father_height_cm', strict_gt=0.0),
                mother_height_cm=_opt_float(row.get('mother_height_cm', ''), 'mother_height_cm', strict_gt=0.0),
                notes=_safe_notes(row.get('notes', '')),
            )
        except ValueError as error:
            validation.issues.append(Issue(line, 'Error', str(error)))
            validation.rejected += 1
        else:
            parsed.append((line, athlete))
    occurrences = Counter(a.athlete_id for _, a in parsed)
    for line, athlete in parsed:
        if occurrences[athlete.athlete_id] > 1:
            validation.rejected += 1
            validation.issues.append(Issue(line, 'Error', 'Duplicate athlete_id within file; all occurrences rejected.'))
        else:
            validation.valid.append(athlete)
    validation.issues.sort(key=lambda issue: issue.row or 0)
    return validation


def validate_load_csv(data: bytes, existing_keys: Iterable[tuple[date, str, str, str]] = (),
                      filename: str = 'load.csv', merge_gps: bool = False) -> TableValidation:
    rows, validation = _read_tabular_csv(data, filename, LOAD_FIELDS, ('date', 'athlete_id', 'session_type'))
    if rows is None:
        return validation
    parsed: list[tuple[int, LoadEntry]] = []
    for line, row in rows:
        try:
            obs_date = _parse_iso_date(row.get('date', ''), 'date', required=True)
            assert obs_date is not None
            aid = row.get('athlete_id', '').strip()
            if not ID_PATTERN.fullmatch(aid):
                raise ValueError('Invalid athlete ID: use 1–48 ASCII letters, digits, dots, underscores or hyphens.')
            session_type = row.get('session_type', '').strip()
            if session_type not in SESSION_TYPES:
                raise ValueError(f'Invalid session_type: expected one of {", ".join(SESSION_TYPES)}.')
            session_label = row.get('session_label', '').strip() or 'Main'
            if not safe_label(session_label, 48):
                raise ValueError('Invalid session_label.')
            duration_min = _opt_float(row.get('duration_min', ''), 'duration_min', strict_gt=0.0)
            rpe = _opt_float(row.get('rpe', ''), 'rpe', min_val=0.0, max_val=10.0)
            srpe_au = _opt_float(row.get('srpe_au', ''), 'srpe_au', min_val=0.0)
            if srpe_au is None and rpe is not None and duration_min is not None:
                srpe_au = rpe * duration_min
            total_distance_m = _opt_float(row.get('total_distance_m', ''), 'total_distance_m', min_val=0.0)
            hsr_distance_m = _opt_float(row.get('hsr_distance_m', ''), 'hsr_distance_m', min_val=0.0)
            sprint_distance_m = _opt_float(row.get('sprint_distance_m', ''), 'sprint_distance_m', min_val=0.0)
            accelerations = _opt_int(row.get('accelerations', ''), 'accelerations')
            decelerations = _opt_int(row.get('decelerations', ''), 'decelerations')
            max_speed_kmh = _opt_float(row.get('max_speed_kmh', ''), 'max_speed_kmh', min_val=0.0)
            if all(v is None for v in (duration_min, rpe, srpe_au, total_distance_m, hsr_distance_m,
                                       sprint_distance_m, accelerations, decelerations, max_speed_kmh)):
                raise ValueError('Row contains no load metrics.')
            entry = LoadEntry(
                obs_date=obs_date, athlete_id=aid, session_type=session_type, session_label=session_label,
                duration_min=duration_min, rpe=rpe, srpe_au=srpe_au, total_distance_m=total_distance_m,
                hsr_distance_m=hsr_distance_m, sprint_distance_m=sprint_distance_m,
                accelerations=accelerations, decelerations=decelerations, max_speed_kmh=max_speed_kmh,
                notes=_safe_notes(row.get('notes', '')),
            )
        except ValueError as error:
            validation.issues.append(Issue(line, 'Error', str(error)))
            validation.rejected += 1
        else:
            parsed.append((line, entry))
    occurrences = Counter(e.key for _, e in parsed)
    known = set(existing_keys)
    for line, entry in parsed:
        if occurrences[entry.key] > 1:
            validation.rejected += 1
            validation.issues.append(Issue(line, 'Error', 'Duplicate session within file; all occurrences rejected.'))
        elif entry.key in known and not merge_gps:
            validation.rejected += 1
            validation.issues.append(Issue(line, 'Error', 'Duplicate session already exists in workspace.'))
        else:
            validation.valid.append(entry)
            if entry.key in known and merge_gps:
                validation.issues.append(Issue(line, 'Review', 'Matches existing session; external GPS columns will merge without overwriting sRPE.'))
    validation.issues.sort(key=lambda issue: issue.row or 0)
    return validation


def validate_wellness_csv(data: bytes, existing_keys: Iterable[tuple[date, str]] = (),
                          filename: str = 'wellness.csv') -> TableValidation:
    rows, validation = _read_tabular_csv(data, filename, WELLNESS_FIELDS, ('date', 'athlete_id'))
    if rows is None:
        return validation
    parsed: list[tuple[int, WellnessEntry]] = []
    for line, row in rows:
        try:
            obs_date = _parse_iso_date(row.get('date', ''), 'date', required=True)
            assert obs_date is not None
            aid = row.get('athlete_id', '').strip()
            if not ID_PATTERN.fullmatch(aid):
                raise ValueError('Invalid athlete ID: use 1–48 ASCII letters, digits, dots, underscores or hyphens.')
            entry = WellnessEntry(
                obs_date=obs_date,
                athlete_id=aid,
                sleep_quality=_opt_float(row.get('sleep_quality', ''), 'sleep_quality', min_val=1.0, max_val=5.0),
                fatigue=_opt_float(row.get('fatigue', ''), 'fatigue', min_val=1.0, max_val=5.0),
                soreness=_opt_float(row.get('soreness', ''), 'soreness', min_val=1.0, max_val=5.0),
                stress=_opt_float(row.get('stress', ''), 'stress', min_val=1.0, max_val=5.0),
                mood=_opt_float(row.get('mood', ''), 'mood', min_val=1.0, max_val=5.0),
                sleep_hours=_opt_float(row.get('sleep_hours', ''), 'sleep_hours', min_val=0.0, max_val=24.0),
                readiness_1_10=_opt_float(row.get('readiness_1_10', ''), 'readiness_1_10', min_val=1.0, max_val=10.0),
                notes=_safe_notes(row.get('notes', '')),
            )
        except ValueError as error:
            validation.issues.append(Issue(line, 'Error', str(error)))
            validation.rejected += 1
        else:
            parsed.append((line, entry))
    occurrences = Counter(e.key for _, e in parsed)
    known = set(existing_keys)
    for line, entry in parsed:
        if occurrences[entry.key] > 1:
            validation.rejected += 1
            validation.issues.append(Issue(line, 'Error', 'Duplicate wellness entry within file; all occurrences rejected.'))
        elif entry.key in known:
            validation.rejected += 1
            validation.issues.append(Issue(line, 'Error', 'Wellness entry already exists for this athlete and date.'))
        else:
            validation.valid.append(entry)
    validation.issues.sort(key=lambda issue: issue.row or 0)
    return validation


def csv_bytes(rows: Iterable[Result]) -> bytes:
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(FIELDS)
    writer.writerows(row.cells() for row in rows)
    return stream.getvalue().encode('utf-8')


def roster_csv_bytes(athletes: Iterable[Athlete]) -> bytes:
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(ROSTER_FIELDS)
    for a in athletes:
        writer.writerow([
            a.athlete_id, a.name, a.sport, a.team, a.squad_id, a.position,
            a.dob.isoformat() if a.dob else '', a.sex,
            '' if a.height_cm is None else a.height_cm,
            '' if a.sitting_height_cm is None else a.sitting_height_cm,
            a.anthro_measured_date.isoformat() if a.anthro_measured_date else '',
            '' if a.body_mass_kg is None else a.body_mass_kg,
            '' if a.father_height_cm is None else a.father_height_cm,
            '' if a.mother_height_cm is None else a.mother_height_cm,
            a.notes,
        ])
    return stream.getvalue().encode('utf-8')


def load_csv_bytes(entries: Iterable[LoadEntry]) -> bytes:
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(LOAD_FIELDS)
    for e in entries:
        writer.writerow([
            e.obs_date.isoformat(), e.athlete_id, e.session_type, e.session_label,
            '' if e.duration_min is None else e.duration_min,
            '' if e.rpe is None else e.rpe,
            '' if e.srpe_au is None else e.srpe_au,
            '' if e.total_distance_m is None else e.total_distance_m,
            '' if e.hsr_distance_m is None else e.hsr_distance_m,
            '' if e.sprint_distance_m is None else e.sprint_distance_m,
            '' if e.accelerations is None else e.accelerations,
            '' if e.decelerations is None else e.decelerations,
            '' if e.max_speed_kmh is None else e.max_speed_kmh,
            e.notes,
        ])
    return stream.getvalue().encode('utf-8')


def wellness_csv_bytes(entries: Iterable[WellnessEntry]) -> bytes:
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(WELLNESS_FIELDS)
    for e in entries:
        writer.writerow([
            e.obs_date.isoformat(), e.athlete_id,
            '' if e.sleep_quality is None else e.sleep_quality,
            '' if e.fatigue is None else e.fatigue,
            '' if e.soreness is None else e.soreness,
            '' if e.stress is None else e.stress,
            '' if e.mood is None else e.mood,
            '' if e.sleep_hours is None else e.sleep_hours,
            '' if e.readiness_1_10 is None else e.readiness_1_10,
            e.notes,
        ])
    return stream.getvalue().encode('utf-8')


SNAPSHOT_VERSION = 2
SNAPSHOT_LIMIT = 5_000_000


def _parse_req_date(raw: str, label: str) -> date:
    parsed = _parse_iso_date(raw, label, required=True)
    if parsed is None:
        raise ValueError(f'Missing {label}.')
    return parsed


def _json_str(item: Mapping[str, Any], key: str, default: str = '') -> str:
    val = item.get(key)
    if val is None:
        return default
    if not isinstance(val, str):
        raise ValueError(f'Invalid {key} in snapshot: expected string or null.')
    return val.strip()


def _json_req_float(raw_dict: Mapping[str, Any], key: str, default: float, *,
                    min_val: float | None = None, max_val: float | None = None,
                    strict_gt: float | None = None) -> float:
    if key not in raw_dict:
        return default
    val = _json_opt_float(raw_dict[key], key, min_val=min_val, max_val=max_val, strict_gt=strict_gt)
    if val is None:
        raise ValueError(f'Invalid {key} in snapshot: must not be null.')
    return val


def _json_opt_float(val: Any, label: str, *, min_val: float | None = None, max_val: float | None = None,
                    strict_gt: float | None = None) -> float | None:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or abs(val) > 1e12:
        raise ValueError(f'Invalid {label} in snapshot.')
    num = float(val)
    if strict_gt is not None and num <= strict_gt:
        raise ValueError(f'Invalid {label} in snapshot.')
    if min_val is not None and num < min_val:
        raise ValueError(f'Invalid {label} in snapshot.')
    if max_val is not None and num > max_val:
        raise ValueError(f'Invalid {label} in snapshot.')
    return num


def _json_opt_int(val: Any, label: str) -> int | None:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ValueError(f'Invalid {label} in snapshot.')
    return val


def workspace_to_json(workspace: Workspace) -> bytes:
    """Serialize an entire workspace to a portable UTF-8 JSON snapshot (v2)."""
    import json

    lt = workspace.preferences.load_thresholds
    payload = {
        'schema_version': SNAPSHOT_VERSION,
        'demo': workspace.demo,
        'mode': workspace.mode,
        'sample_provenance': workspace.sample_provenance,
        'preferences': {
            'brand': workspace.preferences.brand,
            'default_unit': workspace.preferences.default_unit,
            'sports': list(workspace.preferences.sports),
            'teams': list(workspace.preferences.teams),
            'minimum_cohort': workspace.preferences.minimum_cohort,
            'decimals': workspace.preferences.decimals,
            'load_thresholds': {
                'acwr_high': lt.acwr_high,
                'acwr_elevated': lt.acwr_elevated,
                'acwr_low': lt.acwr_low,
                'wow_ramp_pct': lt.wow_ramp_pct,
                'monotony_high': lt.monotony_high,
                'wellness_z_drop': lt.wellness_z_drop,
                'growth_spurt_cm_yr': lt.growth_spurt_cm_yr,
            },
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
        'squads': [
            {'squad_id': s.squad_id, 'name': s.name, 'tier': s.tier, 'sport': s.sport, 'pathway_order': s.pathway_order}
            for _, s in sorted(workspace.squads.items())
        ],
        'windows': [
            {'window_id': win.window_id, 'name': win.name, 'start_date': win.start_date.isoformat(),
             'end_date': win.end_date.isoformat(), 'notes': win.notes}
            for _, win in sorted(workspace.windows.items())
        ],
        'batteries': [
            {'battery_id': b.battery_id, 'name': b.name, 'squad_id': b.squad_id, 'sport': b.sport,
             'tests': [list(pair) for pair in b.tests]}
            for _, b in sorted(workspace.batteries.items())
        ],
        'bilateral_pairs': [
            {'pair_id': p.pair_id, 'label': p.label, 'left_test': p.left_test, 'right_test': p.right_test,
             'unit': p.unit, 'review_threshold_pct': p.review_threshold_pct}
            for _, p in sorted(workspace.bilateral_pairs.items())
        ],
        'athletes': [
            {
                'athlete_id': a.athlete_id, 'name': a.name, 'sport': a.sport, 'team': a.team,
                'squad_id': a.squad_id, 'position': a.position,
                'dob': a.dob.isoformat() if a.dob else None, 'sex': a.sex,
                'height_cm': a.height_cm, 'sitting_height_cm': a.sitting_height_cm,
                'anthro_measured_date': a.anthro_measured_date.isoformat() if a.anthro_measured_date else None,
                'body_mass_kg': a.body_mass_kg, 'father_height_cm': a.father_height_cm,
                'mother_height_cm': a.mother_height_cm, 'notes': a.notes,
            }
            for _, a in sorted(workspace.athletes.items())
        ],
        'observations': [
            {'date': r.date.isoformat(), 'athlete_id': r.athlete_id, 'test': r.test, 'value': r.value, 'unit': r.unit}
            for r in sorted(workspace.rows.values(), key=lambda row: (row.date, row.athlete_id, row.test, row.unit))
        ],
        'load_entries': [
            {
                'obs_date': e.obs_date.isoformat(), 'athlete_id': e.athlete_id, 'session_type': e.session_type,
                'session_label': e.session_label, 'duration_min': e.duration_min, 'rpe': e.rpe, 'srpe_au': e.srpe_au,
                'total_distance_m': e.total_distance_m, 'hsr_distance_m': e.hsr_distance_m,
                'sprint_distance_m': e.sprint_distance_m, 'accelerations': e.accelerations,
                'decelerations': e.decelerations, 'max_speed_kmh': e.max_speed_kmh, 'notes': e.notes,
            }
            for e in sorted(workspace.load_entries.values(), key=lambda item: item.key)
        ],
        'wellness_entries': [
            {
                'obs_date': e.obs_date.isoformat(), 'athlete_id': e.athlete_id, 'sleep_quality': e.sleep_quality,
                'fatigue': e.fatigue, 'soreness': e.soreness, 'stress': e.stress, 'mood': e.mood,
                'sleep_hours': e.sleep_hours, 'readiness_1_10': e.readiness_1_10, 'notes': e.notes,
            }
            for e in sorted(workspace.wellness_entries.values(), key=lambda item: item.key)
        ],
        'availability_entries': [
            {'obs_date': e.obs_date.isoformat(), 'athlete_id': e.athlete_id, 'status': e.status, 'notes': e.notes}
            for e in sorted(workspace.availability_entries.values(), key=lambda item: item.key)
        ],
        'injury_episodes': [
            {
                'episode_id': ep.episode_id, 'athlete_id': ep.athlete_id,
                'onset_date': ep.onset_date.isoformat(),
                'rtt_date': ep.rtt_date.isoformat() if ep.rtt_date else None,
                'rtp_date': ep.rtp_date.isoformat() if ep.rtp_date else None,
                'body_region': ep.body_region, 'side': ep.side, 'mechanism': ep.mechanism,
                'context': ep.context, 'clinical_clearance_noted': ep.clinical_clearance_noted, 'notes': ep.notes,
            }
            for _, ep in sorted(workspace.injury_episodes.items())
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False).encode('utf-8')


def workspace_from_json(data: bytes) -> Workspace:
    """Strictly validate and restore a local JSON snapshot (v1 or v2) into a workspace."""
    import json

    if len(data) > SNAPSHOT_LIMIT:
        raise ValueError('Workspace snapshot exceeds the 5 MB limit.')
    try:
        raw = json.loads(data.decode('utf-8-sig'))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError('Snapshot is not valid UTF-8 JSON.') from error
    if not isinstance(raw, dict) or raw.get('schema_version') not in (1, 2):
        raise ValueError('Unsupported workspace snapshot schema version (expected 1 or 2).')

    mode = _json_str(raw, 'mode', 'memory') or 'memory'
    if mode not in _MODES:
        raise ValueError(f'Invalid workspace mode in snapshot: {mode!r}')
    provenance = raw.get('sample_provenance')
    if provenance is not None and not isinstance(provenance, dict):
        raise ValueError('Snapshot sample_provenance must be an object or null.')

    w = Workspace(demo=False, mode=mode, sample_provenance=provenance)
    # Restore catalog definitions
    raw_catalog = raw.get('catalog')
    if not isinstance(raw_catalog, list):
        raise ValueError('Snapshot catalog must be a list of test definitions.')
    for item in raw_catalog:
        if not isinstance(item, dict):
            raise ValueError('Each catalog entry must be an object.')
        definition = TestDefinition(
            name=_json_str(item, 'name'),
            category=_json_str(item, 'category'),
            unit=_json_str(item, 'unit'),
            description=_json_str(item, 'description'),
            protocol=_json_str(item, 'protocol'),
            direction=_json_str(item, 'direction', 'neutral') or 'neutral',
            review_min=item.get('review_min'),
            review_max=item.get('review_max'),
            reference=item.get('reference'),
            reference_source=_json_str(item, 'reference_source'),
            sem=item.get('sem'),
            reliability_source=_json_str(item, 'reliability_source'),
        )
        definition.validate()
        w.catalog[definition.key] = definition

    # Restore preferences
    raw_prefs = raw.get('preferences', {})
    if not isinstance(raw_prefs, dict):
        raise ValueError('Snapshot preferences must be an object.')
    brand = _json_str(raw_prefs, 'brand', 'Performance Lab') or 'Performance Lab'
    if not brand.isprintable() or len(brand) > 64:
        raise ValueError('Invalid brand in snapshot preferences.')
    default_unit = _json_str(raw_prefs, 'default_unit')
    raw_sports = raw_prefs.get('sports', [])
    raw_teams = raw_prefs.get('teams', [])
    if not isinstance(raw_sports, list) or not isinstance(raw_teams, list):
        raise ValueError('Snapshot sports and teams must be lists.')
    if any(not isinstance(s, str) for s in raw_sports) or any(not isinstance(t, str) for t in raw_teams):
        raise ValueError('Snapshot sports and teams entries must be strings.')
    sports = tuple(sorted({s.strip() for s in raw_sports if s.strip() and s.strip().isprintable()}))
    teams = tuple(sorted({t.strip() for t in raw_teams if t.strip() and t.strip().isprintable()}))
    min_cohort = int(raw_prefs.get('minimum_cohort', 4))
    decimals = int(raw_prefs.get('decimals', 2))
    if not 3 <= min_cohort <= 50 or not 0 <= decimals <= 6:
        raise ValueError('Invalid cohort minimum or decimal precision in snapshot preferences.')
    raw_lt = raw_prefs.get('load_thresholds')
    if raw_lt is None:
        thresholds = LoadThresholds()
    elif isinstance(raw_lt, dict):
        acwr_high = _json_req_float(raw_lt, 'acwr_high', 1.50, strict_gt=0.0)
        acwr_elevated = _json_req_float(raw_lt, 'acwr_elevated', 1.30, strict_gt=0.0)
        acwr_low = _json_req_float(raw_lt, 'acwr_low', 0.80, strict_gt=0.0)
        wow_ramp_pct = _json_req_float(raw_lt, 'wow_ramp_pct', 20.0, strict_gt=0.0)
        monotony_high = _json_req_float(raw_lt, 'monotony_high', 2.0, strict_gt=0.0)
        wellness_z_drop = _json_req_float(raw_lt, 'wellness_z_drop', -1.5, max_val=0.0)
        growth_spurt = _json_req_float(raw_lt, 'growth_spurt_cm_yr', 7.5, strict_gt=0.0)
        if not acwr_low <= acwr_elevated <= acwr_high:
            raise ValueError('Invalid ACWR threshold ordering in snapshot.')
        thresholds = LoadThresholds(acwr_high, acwr_elevated, acwr_low, wow_ramp_pct,
                                    monotony_high, wellness_z_drop, growth_spurt)
    else:
        raise ValueError('Snapshot load_thresholds must be an object.')
    w.preferences = Preferences(brand, default_unit, sports, teams, min_cohort, decimals, thresholds)

    # Restore squads before athletes so Athlete.team syncs with Squad.name
    raw_squads = raw.get('squads', [])
    if not isinstance(raw_squads, list):
        raise ValueError('Snapshot squads must be a list.')
    for item in raw_squads:
        if not isinstance(item, dict):
            raise ValueError('Each squad entry must be an object.')
        sid = _json_str(item, 'squad_id')
        if not ID_PATTERN.fullmatch(sid):
            raise ValueError(f'Invalid squad_id in snapshot: {sid!r}')
        name = _opt_safe_label(_json_str(item, 'name'), 'squad name', 64)
        if not name:
            raise ValueError('Squad name is required.')
        tier = _json_str(item, 'tier')
        if tier not in SQUAD_TIERS:
            raise ValueError(f'Invalid squad tier in snapshot: {tier!r}')
        order = item.get('pathway_order', 0)
        if isinstance(order, bool) or not isinstance(order, int):
            raise ValueError('Squad pathway_order must be an integer.')
        w.squads[sid] = Squad(sid, name, tier, _opt_safe_label(_json_str(item, 'sport'), 'sport', 64), order)

    # Restore testing windows
    raw_windows = raw.get('windows', [])
    if not isinstance(raw_windows, list):
        raise ValueError('Snapshot windows must be a list.')
    for item in raw_windows:
        if not isinstance(item, dict):
            raise ValueError('Each testing window must be an object.')
        wid = _json_str(item, 'window_id')
        if not ID_PATTERN.fullmatch(wid):
            raise ValueError(f'Invalid window_id in snapshot: {wid!r}')
        name = _opt_safe_label(_json_str(item, 'name'), 'window name', 64)
        start = _parse_req_date(_json_str(item, 'start_date'), 'start_date')
        end = _parse_req_date(_json_str(item, 'end_date'), 'end_date')
        if not name or end < start:
            raise ValueError('Invalid testing window name or date range.')
        w.windows[wid] = TestingWindow(wid, name, start, end, _safe_notes(_json_str(item, 'notes')))

    # Restore test batteries
    raw_batteries = raw.get('batteries', [])
    if not isinstance(raw_batteries, list):
        raise ValueError('Snapshot batteries must be a list.')
    for item in raw_batteries:
        if not isinstance(item, dict):
            raise ValueError('Each test battery must be an object.')
        bid = _json_str(item, 'battery_id')
        if not ID_PATTERN.fullmatch(bid):
            raise ValueError(f'Invalid battery_id in snapshot: {bid!r}')
        name = _opt_safe_label(_json_str(item, 'name'), 'battery name', 64)
        if not name:
            raise ValueError('Battery name is required.')
        raw_tests = item.get('tests', [])
        if not isinstance(raw_tests, list):
            raise ValueError('Battery tests must be a list.')
        tests = []
        for pair in raw_tests:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2 or not isinstance(pair[0], str) or not isinstance(pair[1], str):
                raise ValueError('Each battery test must be a [name, unit] string pair.')
            t_name = _opt_safe_label(pair[0], 'test name', 64)
            t_unit = _opt_safe_label(pair[1], 'unit', 16)
            if not t_name or not t_unit:
                raise ValueError('Battery test name and unit are required.')
            tests.append((t_name, t_unit))
        squad_id = _json_str(item, 'squad_id')
        if squad_id and not ID_PATTERN.fullmatch(squad_id):
            raise ValueError(f'Invalid battery squad_id: {squad_id!r}')
        w.batteries[bid] = TestBattery(bid, name, squad_id, _opt_safe_label(_json_str(item, 'sport'), 'sport', 64), tuple(tests))

    # Restore bilateral pairs
    raw_pairs = raw.get('bilateral_pairs', [])
    if not isinstance(raw_pairs, list):
        raise ValueError('Snapshot bilateral_pairs must be a list.')
    for item in raw_pairs:
        if not isinstance(item, dict):
            raise ValueError('Each bilateral pair must be an object.')
        pid = _json_str(item, 'pair_id')
        if not ID_PATTERN.fullmatch(pid):
            raise ValueError(f'Invalid pair_id in snapshot: {pid!r}')
        label = _opt_safe_label(_json_str(item, 'label'), 'label', 64)
        left_test = _opt_safe_label(_json_str(item, 'left_test'), 'left_test', 64)
        right_test = _opt_safe_label(_json_str(item, 'right_test'), 'right_test', 64)
        unit = _opt_safe_label(_json_str(item, 'unit'), 'unit', 16)
        threshold = _json_req_float(item, 'review_threshold_pct', 15.0, strict_gt=0.0, max_val=100.0)
        if not (label and left_test and right_test and unit):
            raise ValueError('Bilateral pair requires label, left_test, right_test, and unit.')
        w.bilateral_pairs[pid] = BilateralPair(pid, label, left_test, right_test, unit, threshold)

    # Restore athletes
    raw_athletes = raw.get('athletes', [])
    if not isinstance(raw_athletes, list):
        raise ValueError('Snapshot athletes must be a list.')
    for item in raw_athletes:
        if not isinstance(item, dict):
            raise ValueError('Each athlete entry must be an object.')
        aid = _json_str(item, 'athlete_id')
        if not ID_PATTERN.fullmatch(aid):
            raise ValueError(f'Invalid athlete ID in snapshot: {aid!r}')
        squad_id = _json_str(item, 'squad_id')
        if squad_id and not ID_PATTERN.fullmatch(squad_id):
            raise ValueError(f'Invalid athlete squad_id in snapshot: {squad_id!r}')
        team = _json_str(item, 'team')
        if squad_id and squad_id in w.squads:
            team = w.squads[squad_id].name
        dob = _parse_iso_date(_json_str(item, 'dob'), 'dob')
        anthro_date = _parse_iso_date(_json_str(item, 'anthro_measured_date'), 'anthro_measured_date')
        w.athletes[aid] = Athlete(
            athlete_id=aid,
            name=_json_str(item, 'name'),
            sport=_json_str(item, 'sport'),
            team=team,
            position=_json_str(item, 'position'),
            dob=dob,
            sex=_json_str(item, 'sex'),
            height_cm=_json_opt_float(item.get('height_cm'), f'height_cm for {aid}', strict_gt=0.0),
            body_mass_kg=_json_opt_float(item.get('body_mass_kg'), f'body_mass_kg for {aid}', strict_gt=0.0),
            notes=_json_str(item, 'notes'),
            squad_id=squad_id,
            sitting_height_cm=_json_opt_float(item.get('sitting_height_cm'), f'sitting_height_cm for {aid}', strict_gt=0.0),
            anthro_measured_date=anthro_date,
            father_height_cm=_json_opt_float(item.get('father_height_cm'), f'father_height_cm for {aid}', strict_gt=0.0),
            mother_height_cm=_json_opt_float(item.get('mother_height_cm'), f'mother_height_cm for {aid}', strict_gt=0.0),
        )

    # Restore observations via parse_row for identical strict validation
    raw_obs = raw.get('observations', [])
    if not isinstance(raw_obs, list):
        raise ValueError('Snapshot observations must be a list.')
    parsed_rows = []
    for idx, item in enumerate(raw_obs, start=1):
        if not isinstance(item, dict):
            raise ValueError(f'Observation #{idx} must be an object.')
        val = item.get('value')
        if val is None or isinstance(val, bool):
            raise ValueError(f'Observation #{idx} has invalid numeric value.')
        row_map = {
            'date': _json_str(item, 'date'),
            'athlete_id': _json_str(item, 'athlete_id'),
            'test': _json_str(item, 'test'),
            'value': str(val),
            'unit': _json_str(item, 'unit'),
        }
        result, _ = parse_row(row_map, w.catalog)
        parsed_rows.append(result)
    if parsed_rows:
        w.add(parsed_rows)

    # Restore load entries
    raw_loads = raw.get('load_entries', [])
    if not isinstance(raw_loads, list):
        raise ValueError('Snapshot load_entries must be a list.')
    parsed_loads = []
    for item in raw_loads:
        if not isinstance(item, dict):
            raise ValueError('Each load entry must be an object.')
        obs_date = _parse_req_date(_json_str(item, 'obs_date'), 'obs_date')
        aid = _json_str(item, 'athlete_id')
        if not ID_PATTERN.fullmatch(aid):
            raise ValueError(f'Invalid athlete_id in load_entries: {aid!r}')
        session_type = _json_str(item, 'session_type', 'Training') or 'Training'
        if session_type not in SESSION_TYPES:
            raise ValueError(f'Invalid session_type in load_entries: {session_type!r}')
        session_label = _json_str(item, 'session_label', 'Main') or 'Main'
        if not safe_label(session_label, 48):
            raise ValueError(f'Invalid session_label in load_entries: {session_label!r}')
        parsed_loads.append(LoadEntry(
            obs_date=obs_date,
            athlete_id=aid,
            session_type=session_type,
            session_label=session_label,
            duration_min=_json_opt_float(item.get('duration_min'), 'duration_min', strict_gt=0.0),
            rpe=_json_opt_float(item.get('rpe'), 'rpe', min_val=0.0, max_val=10.0),
            srpe_au=_json_opt_float(item.get('srpe_au'), 'srpe_au', min_val=0.0),
            total_distance_m=_json_opt_float(item.get('total_distance_m'), 'total_distance_m', min_val=0.0),
            hsr_distance_m=_json_opt_float(item.get('hsr_distance_m'), 'hsr_distance_m', min_val=0.0),
            sprint_distance_m=_json_opt_float(item.get('sprint_distance_m'), 'sprint_distance_m', min_val=0.0),
            accelerations=_json_opt_int(item.get('accelerations'), 'accelerations'),
            decelerations=_json_opt_int(item.get('decelerations'), 'decelerations'),
            max_speed_kmh=_json_opt_float(item.get('max_speed_kmh'), 'max_speed_kmh', min_val=0.0),
            notes=_safe_notes(_json_str(item, 'notes')),
        ))
    if parsed_loads:
        w.add_load_entries(parsed_loads)

    # Restore wellness entries
    raw_wellness = raw.get('wellness_entries', [])
    if not isinstance(raw_wellness, list):
        raise ValueError('Snapshot wellness_entries must be a list.')
    for item in raw_wellness:
        if not isinstance(item, dict):
            raise ValueError('Each wellness entry must be an object.')
        obs_date = _parse_req_date(_json_str(item, 'obs_date'), 'obs_date')
        aid = _json_str(item, 'athlete_id')
        if not ID_PATTERN.fullmatch(aid):
            raise ValueError(f'Invalid athlete_id in wellness_entries: {aid!r}')
        entry = WellnessEntry(
            obs_date=obs_date,
            athlete_id=aid,
            sleep_quality=_json_opt_float(item.get('sleep_quality'), 'sleep_quality', min_val=1.0, max_val=5.0),
            fatigue=_json_opt_float(item.get('fatigue'), 'fatigue', min_val=1.0, max_val=5.0),
            soreness=_json_opt_float(item.get('soreness'), 'soreness', min_val=1.0, max_val=5.0),
            stress=_json_opt_float(item.get('stress'), 'stress', min_val=1.0, max_val=5.0),
            mood=_json_opt_float(item.get('mood'), 'mood', min_val=1.0, max_val=5.0),
            sleep_hours=_json_opt_float(item.get('sleep_hours'), 'sleep_hours', min_val=0.0, max_val=24.0),
            readiness_1_10=_json_opt_float(item.get('readiness_1_10'), 'readiness_1_10', min_val=1.0, max_val=10.0),
            notes=_safe_notes(_json_str(item, 'notes')),
        )
        if entry.key in w.wellness_entries:
            raise ValueError('Duplicate wellness entry in snapshot.')
        w.wellness_entries[entry.key] = entry

    # Restore availability entries
    raw_avail = raw.get('availability_entries', [])
    if not isinstance(raw_avail, list):
        raise ValueError('Snapshot availability_entries must be a list.')
    for item in raw_avail:
        if not isinstance(item, dict):
            raise ValueError('Each availability entry must be an object.')
        obs_date = _parse_req_date(_json_str(item, 'obs_date'), 'obs_date')
        aid = _json_str(item, 'athlete_id')
        if not ID_PATTERN.fullmatch(aid):
            raise ValueError(f'Invalid athlete_id in availability_entries: {aid!r}')
        status = _json_str(item, 'status')
        if status not in AVAILABILITY_STATUSES:
            raise ValueError(f'Invalid availability status in snapshot: {status!r}')
        entry = AvailabilityEntry(obs_date, aid, status, _safe_notes(_json_str(item, 'notes')))
        if entry.key in w.availability_entries:
            raise ValueError('Duplicate availability entry in snapshot.')
        w.availability_entries[entry.key] = entry

    # Restore injury episodes
    raw_injuries = raw.get('injury_episodes', [])
    if not isinstance(raw_injuries, list):
        raise ValueError('Snapshot injury_episodes must be a list.')
    for item in raw_injuries:
        if not isinstance(item, dict):
            raise ValueError('Each injury episode must be an object.')
        eid = _json_str(item, 'episode_id')
        if not ID_PATTERN.fullmatch(eid):
            raise ValueError(f'Invalid episode_id in snapshot: {eid!r}')
        aid = _json_str(item, 'athlete_id')
        if not ID_PATTERN.fullmatch(aid):
            raise ValueError(f'Invalid athlete_id in injury_episodes: {aid!r}')
        onset = _parse_req_date(_json_str(item, 'onset_date'), 'onset_date')
        rtt = _parse_iso_date(_json_str(item, 'rtt_date'), 'rtt_date')
        rtp = _parse_iso_date(_json_str(item, 'rtp_date'), 'rtp_date')
        if (rtt and rtt < onset) or (rtp and rtp < onset) or (rtt and rtp and rtp < rtt):
            raise ValueError(f'Invalid injury episode date order for {eid}.')
        cleared = item.get('clinical_clearance_noted', False)
        if not isinstance(cleared, bool):
            raise ValueError(f'clinical_clearance_noted must be boolean for {eid}.')
        if eid in w.injury_episodes:
            raise ValueError(f'Duplicate injury episode_id in snapshot: {eid!r}')
        w.injury_episodes[eid] = InjuryEpisode(
            episode_id=eid, athlete_id=aid, onset_date=onset, rtt_date=rtt, rtp_date=rtp,
            body_region=_opt_safe_label(_json_str(item, 'body_region', 'Other'), 'body_region', 64) or 'Other',
            side=_opt_safe_label(_json_str(item, 'side', 'Central/NA'), 'side', 32) or 'Central/NA',
            mechanism=_opt_safe_label(_json_str(item, 'mechanism', 'Unknown'), 'mechanism', 32) or 'Unknown',
            context=_opt_safe_label(_json_str(item, 'context', 'Training'), 'context', 32) or 'Training',
            clinical_clearance_noted=cleared,
            notes=_safe_notes(_json_str(item, 'notes')),
        )

    # Restore confirmed protocols (only when documented)
    raw_confirmed = raw.get('confirmed', [])
    if not isinstance(raw_confirmed, list):
        raise ValueError('Snapshot confirmed protocols must be a list.')
    for pair in raw_confirmed:
        if isinstance(pair, (list, tuple)) and len(pair) == 2 and isinstance(pair[0], str) and isinstance(pair[1], str):
            key = (pair[0], pair[1])
            if key in w.catalog and w.catalog[key].protocol.strip():
                w.confirmed.add(key)

    w.changed()
    return w
