"""Test definitions, athlete metadata and workspace settings; nothing is persisted."""
from dataclasses import dataclass, field
from datetime import date
import math
import re

CATEGORIES = ('Strength', 'Power', 'Speed', 'Agility', 'Endurance', 'Mobility & Flexibility', 'Anthropometry')
DIRECTIONS = ('higher', 'lower', 'neutral')
SQUAD_TIERS = ('Academy', 'Elite')
SESSION_TYPES = ('Training', 'Match', 'Gym/S&C', 'Rehab', 'Recovery')
AVAILABILITY_STATUSES = ('Available', 'Modified', 'Unavailable - Injury', 'Unavailable - Illness/Other')
BODY_REGIONS = ('Head/Neck', 'Shoulder', 'Upper Limb', 'Trunk/Core', 'Hip/Groin',
                'Quadriceps', 'Hamstring', 'Knee', 'Calf', 'Ankle/Foot', 'Other')
INJURY_SIDES = ('Left', 'Right', 'Bilateral', 'Central/NA')
INJURY_MECHANISMS = ('Non-Contact', 'Contact', 'Overuse', 'Unknown')
# Borg 6–20 rating of perceived exertion paired with Foster CR-10 (0–10) sRPE scale
BORG_RPE_SCALE: tuple[tuple[str, str, str, str], ...] = (
    ('6–7', '0–1', 'No / Very, Very Light', 'Rest or gentle warm-up; effortless breathing'),
    ('8–11', '2–3', 'Light', 'Easy recovery pace; full sentences comfortable'),
    ('12–13', '4–5', 'Somewhat Hard', 'Moderate aerobic work; steady breathing, manageable'),
    ('14–16', '6–7', 'Hard (Heavy)', 'Challenging conditioning or skill work; short phrases only'),
    ('17–18', '8–9', 'Very Hard', 'Near-maximal effort; hard to sustain for long'),
    ('19–20', '10', 'Maximal', 'All-out sprint or exhaustion; cannot continue'),
)
UNIVERSAL_CORE_TESTS: tuple[tuple[str, str], ...] = (
    ('10 m Sprint', 's'),
    ('20 m Sprint', 's'),
    ('Countermovement Jump', 'cm'),
    ('T-test', 's'),
    ('Sit and Reach', 'cm'),
    ('Yo-Yo Intermittent Recovery Test', 'm'),
)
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
class Squad:
    squad_id: str
    name: str
    tier: str
    sport: str = ''
    pathway_order: int = 0


@dataclass(frozen=True)
class TestingWindow:
    window_id: str
    name: str
    start_date: date
    end_date: date
    notes: str = ''


@dataclass(frozen=True)
class TestBattery:
    battery_id: str
    name: str
    squad_id: str = ''
    sport: str = ''
    tests: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class BilateralPair:
    pair_id: str
    label: str
    left_test: str
    right_test: str
    unit: str
    review_threshold_pct: float = 15.0


@dataclass(frozen=True)
class LoadThresholds:
    acwr_high: float = 1.50
    acwr_elevated: float = 1.30
    acwr_low: float = 0.80
    wow_ramp_pct: float = 20.0
    monotony_high: float = 2.0
    wellness_z_drop: float = -1.5
    growth_spurt_cm_yr: float = 7.5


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
    squad_id: str = ''
    sitting_height_cm: float | None = None
    anthro_measured_date: date | None = None
    father_height_cm: float | None = None
    mother_height_cm: float | None = None


@dataclass(frozen=True)
class Preferences:
    brand: str = 'Performance Lab'
    default_unit: str = ''
    sports: tuple[str, ...] = ()
    teams: tuple[str, ...] = ()
    minimum_cohort: int = 4
    decimals: int = 2
    load_thresholds: LoadThresholds = field(default_factory=LoadThresholds)


def starter_catalog() -> dict[tuple[str, str], TestDefinition]:
    """Definition templates only. No protocol or normative data is assumed."""
    groups = {
        'Strength': [('Isometric Strength', 'N', 'higher'), ('Peak Force', 'N', 'higher'),
                     ('Relative Strength', 'N/kg', 'higher'), ('1RM', 'kg', 'higher'), ('Estimated 1RM', 'kg', 'higher'),
                     ('NordBord Hamstring Left', 'N', 'higher'), ('NordBord Hamstring Right', 'N', 'higher'),
                     ('Adductor Squeeze Left', 'N', 'higher'), ('Adductor Squeeze Right', 'N', 'higher'),
                     ('Handgrip Dynamometer', 'kg', 'higher'), ('Leg Press 1RM', 'kg', 'higher'),
                     ('Push-Ups', 'reps', 'higher'), ('Pull-Ups / Rows', 'reps', 'higher'),
                     ('Bodyweight Squats', 'reps', 'higher'), ('Plank Hold', 's', 'higher'),
                     ('12-Level Core Test', 'level', 'higher')],
        'Power': [('Countermovement Jump', 'cm', 'higher'), ('Squat Jump', 'cm', 'higher'),
                  ('Broad Jump', 'cm', 'higher'), ('Jump Height', 'cm', 'higher'), ('Peak Power', 'W', 'higher'),
                  ('Relative Power', 'W/kg', 'higher'), ('Reactive Strength Index', 'm/s', 'higher'),
                  ('Single-Leg CMJ Left', 'cm', 'higher'), ('Single-Leg CMJ Right', 'cm', 'higher'),
                  ('Medicine Ball Chest Pass', 'm', 'higher')],
        'Speed': [(name, 's', 'lower') for name in ('5 m Sprint', '10 m Sprint', '20 m Sprint', '30 m Sprint', 'Flying Sprint')],
        'Agility': [(name, 's', 'lower') for name in ('T-test', 'Illinois Agility', '505 Test', 'Lane Agility Drill', 'Whole Body Reaction')],
        'Endurance': [('Yo-Yo Intermittent Recovery Test', 'm', 'higher'), ('Beep Test', 'shuttle', 'higher'),
                      ('Cooper Test', 'm', 'higher'), ('VO2max Estimate', 'mL/kg/min', 'higher'),
                      ('Run / Treadmill Distance', 'km', 'higher')],
        'Mobility & Flexibility': [('Sit and Reach', 'cm', 'neutral'), ('Shoulder Mobility', 'deg', 'neutral'),
                                   ('Hip Mobility', 'deg', 'neutral'), ('Ankle Dorsiflexion', 'deg', 'neutral'),
                                   ('Range of Motion', 'deg', 'neutral'), ('Stork Stand Balance', 's', 'higher'),
                                   ('Star Pose Balance', 's', 'higher')],
        'Anthropometry': [('Body Mass', 'kg', 'neutral'), ('Height', 'cm', 'neutral'), ('Sitting Height', 'cm', 'neutral'),
                          ('BMI', 'kg/m²', 'neutral'), ('Body Composition', '%', 'neutral'),
                          ('Body Fat', '%', 'lower'), ('Visceral Fat', 'level', 'lower'),
                          ('Skeletal Muscle', '%', 'higher')],
    }
    result = {}
    for category, tests in groups.items():
        for name, unit, direction in tests:
            lower = None if (category == 'Mobility & Flexibility' and unit != 's') else 0.0
            upper = 100.0 if name in {'Body Composition', 'Body Fat', 'Skeletal Muscle'} else None
            test = TestDefinition(name, category, unit, f'{name} recorded in {unit}. Document the exact procedure.',
                                  direction=direction, review_min=lower, review_max=upper)
            result[test.key] = test
    return result


def comparable(definition: TestDefinition, confirmed: set[tuple[str, str]]) -> bool:
    return bool(definition.protocol.strip() and definition.key in confirmed)
