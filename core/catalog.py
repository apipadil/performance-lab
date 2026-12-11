"""Test definitions, athlete metadata and workspace settings; nothing is persisted."""
from dataclasses import dataclass
from datetime import date
import math
import re

CATEGORIES = ('Strength', 'Power', 'Speed', 'Agility', 'Endurance', 'Mobility & Flexibility', 'Anthropometry')
DIRECTIONS = ('higher', 'lower', 'neutral')
ID_PATTERN = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,47}', re.ASCII)


def safe_label(value: str, length: int) -> bool:
    """Disallow control characters and spreadsheet formula prefixes in CSV text."""
    return bool(value and len(value) <= length and value.isprintable() and value[0] not in '=+-@'
                and not any(character in value for character in '<>'))


@dataclass(frozen=True)
class TestDefinition:
    name: str
    category: str
    unit: str
    description: str
    protocol: str = ''
    direction: str = 'neutral'
    review_min: float | None = None
    review_max: float | None = None
    reference: float | None = None
    reference_source: str = ''
    sem: float | None = None
    reliability_source: str = ''

    @property
    def key(self) -> tuple[str, str]:
        return self.name, self.unit

    def validate(self) -> None:
        if not safe_label(self.name, 64) or not safe_label(self.unit, 16):
            raise ValueError('Enter a safe test name (up to 64 characters) and unit (up to 16).')
        if self.category not in CATEGORIES or self.direction not in DIRECTIONS:
            raise ValueError('Select a known category and metric direction.')
        if any(not (ch.isprintable() or ch in '\n\r\t') for field in
               (self.description, self.protocol, self.reference_source, self.reliability_source) for ch in field):
            raise ValueError('Use only printable text and line breaks in definition details.')
        for value in (self.review_min, self.review_max, self.reference, self.sem):
            if value is not None and (not math.isfinite(value) or abs(value) > 1e12):
                raise ValueError('Optional numeric inputs must be finite and within ±10¹².')
        if self.review_min is not None and self.review_max is not None and self.review_min > self.review_max:
            raise ValueError('Review minimum must not exceed the maximum.')
        if self.reference is not None and (not self.protocol.strip() or not self.reference_source.strip()):
            raise ValueError('A reference value requires a protocol and a compatible population/source.')
        if self.sem is not None and (self.sem <= 0 or not self.protocol.strip() or not self.reliability_source.strip()):
            raise ValueError('Enter a positive SEM, its reliability source/population and the matching protocol.')


@dataclass(frozen=True)
class Athlete:
    athlete_id: str
    name: str = ''
    sport: str = ''
    team: str = ''
    position: str = ''
    dob: date | None = None
    sex: str = ''
    height_cm: float | None = None
    body_mass_kg: float | None = None
    notes: str = ''


@dataclass(frozen=True)
class Preferences:
    brand: str = 'Performance Lab'
    default_unit: str = ''
    sports: tuple[str, ...] = ()
    teams: tuple[str, ...] = ()
    minimum_cohort: int = 4
    decimals: int = 2


def starter_catalog() -> dict[tuple[str, str], TestDefinition]:
    """Definition templates only. No protocol or normative data is assumed."""
    groups = {
        'Strength': [('Isometric Strength', 'N', 'higher'), ('Peak Force', 'N', 'higher'),
                     ('Relative Strength', 'N/kg', 'higher'), ('1RM', 'kg', 'higher'), ('Estimated 1RM', 'kg', 'higher')],
        'Power': [('Countermovement Jump', 'cm', 'higher'), ('Squat Jump', 'cm', 'higher'),
                  ('Broad Jump', 'cm', 'higher'), ('Jump Height', 'cm', 'higher'), ('Peak Power', 'W', 'higher'),
                  ('Relative Power', 'W/kg', 'higher'), ('Reactive Strength Index', 'm/s', 'higher')],
        'Speed': [(name, 's', 'lower') for name in ('5 m Sprint', '10 m Sprint', '20 m Sprint', '30 m Sprint', 'Flying Sprint')],
        'Agility': [(name, 's', 'lower') for name in ('T-test', 'Illinois Agility', '505 Test')],
        'Endurance': [('Yo-Yo Intermittent Recovery Test', 'm', 'higher'), ('Beep Test', 'shuttle', 'higher'),
                      ('Cooper Test', 'm', 'higher'), ('VO2max Estimate', 'mL/kg/min', 'higher')],
        'Mobility & Flexibility': [('Sit and Reach', 'cm', 'neutral'), ('Shoulder Mobility', 'deg', 'neutral'),
                                   ('Hip Mobility', 'deg', 'neutral'), ('Ankle Dorsiflexion', 'deg', 'neutral'),
                                   ('Range of Motion', 'deg', 'neutral')],
        'Anthropometry': [('Body Mass', 'kg', 'neutral'), ('Height', 'cm', 'neutral'), ('BMI', 'kg/m²', 'neutral'),
                          ('Body Composition', '%', 'neutral')],
    }
    result = {}
    for category, tests in groups.items():
        for name, unit, direction in tests:
            lower = None if category == 'Mobility & Flexibility' else 0.0
            upper = 100.0 if name == 'Body Composition' else None
            test = TestDefinition(name, category, unit, f'{name} recorded in {unit}. Document the exact procedure.',
                                  direction=direction, review_min=lower, review_max=upper)
            result[test.key] = test
    return result


def comparable(definition: TestDefinition, confirmed: set[tuple[str, str]]) -> bool:
    return bool(definition.protocol.strip() and definition.key in confirmed)
