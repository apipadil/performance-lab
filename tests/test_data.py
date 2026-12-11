from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from core.catalog import TestDefinition as Definition, comparable, starter_catalog
from core.data import FIELDS, LIMIT, Result, Workspace, csv_bytes, select, validate_csv

HEADER = ','.join(FIELDS) + '\n'


@pytest.mark.parametrize(('row', 'message'), [
    ('2025-12-01,A-1,Countermovement Jump,,cm', 'Missing'),
    ('2025-02-29,A-1,Countermovement Jump,34,cm', 'calendar'),
    ('2025-2-01,A-1,Countermovement Jump,34,cm', 'YYYY-MM-DD'),
    ('2025-12-01,=cmd,Countermovement Jump,34,cm', 'athlete ID'),
    ('2025-12-01,A-1,Countermovement Jump,34,m', 'Unexpected unit'),
    ('2025-12-01,A-1,Countermovement jump,34,cm', 'capitalization'),
    ('2025-12-01,A-1,Unregistered,34,cm', 'Unknown test'),
    ('2025-12-01,A-1,Countermovement Jump,NaN,cm', 'numeric'),
    ('2025-12-01,A-1,Countermovement Jump,1e999,cm', 'non-finite'),
    ('2025-12-01,A-1,Countermovement Jump,3_4,cm', 'numeric'),
    ('2025-12-01,A-1,Body Composition,22,%', 'measurement methodology'),
])
def test_csv_invalid_rows(row, message):
    result = validate_csv((HEADER + row +'\n').encode(), starter_catalog())
    assert not result.fatal and not result.valid and result.rejected == 1
    assert result.issues[0].row == 2 and message in result.issues[0].message


@pytest.mark.parametrize(('data', 'filename', 'message'), [
    (b'x' * (LIMIT + 1), 'x.csv', '2 MB'),
    (b'x', 'x.xlsx', 'Unsupported'),
    (b'\xff', 'x.csv', 'UTF-8'),
    (b'date,date,test,value,unit\n', 'x.csv', 'headers'),
    (HEADER.encode(), 'x.csv', 'no observations'),
    (HEADER.encode() + b'"unterminated\n', 'x.csv', 'well-formed'),
])
def test_fatal_csv(data, filename, message):
    result = validate_csv(data, starter_catalog(), filename=filename)
    assert result.fatal and not result.valid and message in result.issues[0].message


def test_duplicates_partial_and_bounds():
    data = (HEADER + '2025-12-01,A-1,Countermovement Jump,34,cm\n2025-12-01,A-1,Countermovement Jump,33,cm\n'
            '2025-12-02,A-1,Countermovement Jump,-3,cm\n2025-12-02,A-1,Sit and Reach,-3,cm\n').encode()
    result = validate_csv(data, starter_catalog())
    assert result.rejected == len(result.valid) == 2
    assert [issue.row for issue in result.issues if issue.severity == 'Error'] == [2, 3]
    assert any('Outside' in issue.message and issue.row == 4 for issue in result.issues)
    assert not any('Outside' in issue.message and issue.row == 5 for issue in result.issues)
    known = {r.key for r in result.valid}
    assert validate_csv(csv_bytes(result.valid), starter_catalog(), known).rejected == 2


def test_sample_roundtrip_and_filters():
    w = Workspace()
    original = validate_csv(Path('sample.csv').read_bytes(), w.catalog)
    assert len(original.valid) == 11 and original.rejected == 0
    rows = select(original.valid, athletes=['ATH-01'], dates=(date(2026,11,13), date(2026,11,27)),
                  categories=['Power'], units=['cm'], tests=['Countermovement Jump'], catalog=w.catalog)
    assert [row.value for row in rows] == [37.1, 37.8, 37.3]
    assert validate_csv(csv_bytes(rows), w.catalog).valid == rows


def test_workspace_atomic_edit_and_protocol_lock():
    w = Workspace()
    definition = Definition('Custom jump', 'Power', 'cm', 'Jump height', 'Same mat', 'higher')
    w.save_definition(definition)
    a = Result(date(2025,1,1), 'A', 'Custom jump', 20, 'cm')
    b = replace(a, value=30, date=date(2025,1,2))
    w.add([a,b]); w.confirmed.add(definition.key)
    with pytest.raises(ValueError, match='Duplicate'):
        w.add([replace(a, date=b.date)], replace=a.key)
    assert w.rows == {a.key:a, b.key:b}
    with pytest.raises(ValueError, match='locked'):
        w.save_definition(replace(definition, protocol='Different mat'))
    assert comparable(definition, w.confirmed)
    w.add([replace(a, value=40)], replace=a.key)
    assert w.rows[a.key].value == 40 and not comparable(definition, w.confirmed)
    w.save_definition(Definition('Custom jump', 'Power', 'm', 'Jump height, separate scale', 'Same mat'))
    assert w.rows[a.key].unit == 'cm'


def test_bom_and_header_order_compatibility():
    actual = validate_csv('\ufeffathlete_id,date,unit,value,test\nA,2024-02-29,cm,32,Countermovement Jump\n'.encode(), starter_catalog())
    assert actual.valid[0].cells() == ('2024-02-29', 'A', 'Countermovement Jump', 32, 'cm')
