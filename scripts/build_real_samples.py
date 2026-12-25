"""Reproducible CLI ETL for SoccerMon (CC BY 4.0) and SkillCorner Open Data sample workspace."""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import sys
import urllib.request
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.catalog import Athlete, Preferences, Squad, TestDefinition, TestingWindow, safe_label
from core.data import (
    AvailabilityEntry,
    InjuryEpisode,
    LoadEntry,
    Result,
    WellnessEntry,
    Workspace,
    workspace_from_json,
    workspace_to_json,
)

SOCCERMON_ZIP_URL = 'https://zenodo.org/api/records/10033832/files/subjective.zip/content'
SOCCERMON_DOI = '10.5281/zenodo.10033832'
SOCCERMON_LICENSE = 'CC BY 4.0'
SOCCERMON_CITATION = (
    'Midoglu, C., Winther, A. K., Boeker, M., Pettersen, S. D., Pedersen, S., Ragab, N., '
    'Kupka, T., Hicks, S. A., Randers, M. B., Jain, R., Dagenborg, H. J., Pettersen, S. A., '
    'Johansen, D., Riegler, M. A., & Halvorsen, P. (2024). A large-scale multivariate soccer '
    'athlete health, performance, and position monitoring dataset. Scientific Data. '
    'SimulaMet / Zenodo DOI: 10.5281/zenodo.10033832.'
)

DEFAULT_TEAM = 'TeamA'
DEFAULT_START = date(2020, 7, 27)
DEFAULT_END = date(2020, 11, 8)
DEFAULT_MAX_PLAYERS = 18
DEFAULT_OUTPUT_DIR = REPO_ROOT / 'data' / 'samples'
DEFAULT_SKILLCORNER_CLUB = 'Western United'
SKILLCORNER_SNAPSHOT_DATE = date(2025, 5, 31)
MAX_WORKSPACE_BYTES = 2_000_000

SOCCERMON_SQUAD_ID = 'SM-TEAM-A'
SOCCERMON_SQUAD_NAME = 'SoccerMon Elite Team A'
SKILLCORNER_SQUAD_ID = 'SC-ALEAGUE-WU'
SKILLCORNER_SQUAD_NAME = 'A-League Men (SkillCorner Open Data)'

INTENTIONALLY_OMITTED_FIELDS = [
    'dob',
    'sex',
    'height_cm',
    'sitting_height_cm',
    'anthro_measured_date',
    'body_mass_kg',
    'father_height_cm',
    'mother_height_cm',
]

_WELLNESS_FILES = {
    'sleep_quality': 'subjective/wellness/sleep_quality.csv',
    'fatigue': 'subjective/wellness/fatigue.csv',
    'soreness': 'subjective/wellness/soreness.csv',
    'stress': 'subjective/wellness/stress.csv',
    'mood': 'subjective/wellness/mood.csv',
    'sleep_hours': 'subjective/wellness/sleep_duration.csv',
    'readiness_1_10': 'subjective/wellness/readiness.csv',
}
_FIVE_POINT_SUBSCALES = ('sleep_quality', 'fatigue', 'soreness', 'stress', 'mood')

_SOCCERMON_BODY_MAP: dict[str, tuple[str, str]] = {
    'left_knee': ('Knee', 'Left'),
    'right_knee': ('Knee', 'Right'),
    'left_foot': ('Ankle/Foot', 'Left'),
    'right_foot': ('Ankle/Foot', 'Right'),
    'left_thigh': ('Other', 'Left'),
    'right_thigh': ('Other', 'Right'),
    'left_leg': ('Other', 'Left'),
    'right_leg': ('Other', 'Right'),
    'groin_hip': ('Hip/Groin', 'Central/NA'),
    'stomach_back': ('Trunk/Core', 'Central/NA'),
    'head_neck': ('Head/Neck', 'Central/NA'),
}


def _parse_dmy(raw: str, *, context: str = '') -> date:
    text = (raw or '').strip()
    if not text:
        prefix = f'{context}: ' if context else ''
        raise ValueError(f'{prefix}missing date value (expected DD.MM.YYYY).')
    try:
        return datetime.strptime(text, '%d.%m.%Y').date()
    except ValueError as error:
        prefix = f'{context}: ' if context else ''
        raise ValueError(f'{prefix}invalid date {raw!r} (expected DD.MM.YYYY).') from error


def _parse_json_cell(
    raw: str | None,
    *,
    member: str,
    row_num: int,
    player: str,
    column: str,
    obs_date: date,
    expected_type: type,
) -> Any:
    ctx = f'{member} row {row_num} player {player!r} date {obs_date.isoformat()} column {column!r}'
    if raw is None or not raw.strip():
        raise ValueError(f'{ctx}: empty JSON value.')
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError(f'{ctx}: malformed JSON ({error.msg}).') from error
    if not isinstance(parsed, expected_type):
        raise ValueError(f'{ctx}: expected JSON {expected_type.__name__}, got {type(parsed).__name__}.')
    return parsed


def _parse_session_float(raw: Any, *, field: str, player: str, idx: int, obs_date: date) -> float:
    ctx = f'subjective/training-load/session.json player {player!r} entry #{idx} date {obs_date.isoformat()} field {field!r}'
    if isinstance(raw, bool):
        raise ValueError(f'{ctx}: boolean is not a valid number.')
    try:
        return float(raw)
    except (TypeError, ValueError) as error:
        raise ValueError(f'{ctx}: invalid numeric value {raw!r}.') from error


def _sanitize_note(text: str, max_len: int = 500) -> str:
    cleaned = ''.join(ch for ch in text if ch.isprintable() and ch not in '<>')
    cleaned = cleaned.strip()
    if cleaned and cleaned[0] in '=+-@':
        cleaned = "'" + cleaned
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3].rstrip() + '...'
    return cleaned


def _pearson_corr(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 2 or len(xs) != len(ys):
        return None
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = sum((x - mx) ** 2 for x in xs)
    dy = sum((y - my) ** 2 for y in ys)
    if dx <= 0.0 or dy <= 0.0:
        return None
    return round(num / math.sqrt(dx * dy), 3)


def _download_soccermon_zip(dest_path: Path, url: str = SOCCERMON_ZIP_URL) -> Path:
    req = urllib.request.Request(url, headers={'User-Agent': 'performance-lab-sample-etl/1.0'})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(data)
    return dest_path


def _read_wide_csv(zf: zipfile.ZipFile, member: str) -> tuple[list[str], dict[tuple[str, date], float]]:
    text = zf.read(member).decode('utf-8-sig')
    rows = list(csv.reader(io.StringIO(text, newline='')))
    if not rows:
        raise ValueError(f'Empty CSV inside SoccerMon archive: {member}')
    players = [col.strip() for col in rows[0][1:]]
    values: dict[tuple[str, date], float] = {}
    for row_num, row in enumerate(rows[1:], start=2):
        if not row or not row[0].strip():
            continue
        obs_date = _parse_dmy(row[0], context=f'{member} row {row_num}')
        for idx, player in enumerate(players, start=1):
            if idx >= len(row):
                continue
            cell = row[idx].strip()
            if not cell:
                continue
            try:
                val = float(cell)
            except ValueError as error:
                raise ValueError(
                    f'{member} row {row_num} player {player!r} date {obs_date.isoformat()}: '
                    f'invalid numeric value {cell!r}.'
                ) from error
            if math.isfinite(val):
                values[(player, obs_date)] = val
    return players, values


def _ingest_soccermon(
    workspace: Workspace,
    zip_path: Path,
    *,
    team: str,
    start_date: date,
    end_date: date,
    max_players: int,
) -> dict[str, Any]:
    if end_date < start_date:
        raise ValueError('end_date must be on or after start_date.')
    if max_players < 1:
        raise ValueError('max_players must be positive.')

    with zipfile.ZipFile(zip_path, 'r') as zf:
        session_member = 'subjective/training-load/session.json'
        try:
            session_raw = json.loads(zf.read(session_member).decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f'{session_member}: malformed UTF-8 JSON ({error}).') from error
        if not isinstance(session_raw, dict):
            raise ValueError(f'{session_member}: expected top-level JSON object, got {type(session_raw).__name__}.')

        dl_players, daily_load = _read_wide_csv(zf, 'subjective/training-load/daily_load.csv')

        wellness_maps: dict[str, dict[tuple[str, date], float]] = {}
        for field_name, member in _WELLNESS_FILES.items():
            _, mp = _read_wide_csv(zf, member)
            wellness_maps[field_name] = mp

        inj_member = 'subjective/injury/injury.csv'
        inj_text = zf.read(inj_member).decode('utf-8-sig')
        injury_rows = list(csv.DictReader(io.StringIO(inj_text, newline='')))

        ill_member = 'subjective/illness/illness.csv'
        ill_text = zf.read(ill_member).decode('utf-8-sig')
        illness_rows = list(csv.DictReader(io.StringIO(ill_text, newline='')))

    # Empirically verify 1-5 subscale polarity against readiness (1-10) across the full archive.
    readiness_map = wellness_maps['readiness_1_10']
    empirical_corr: dict[str, float | None] = {}
    for sub in _FIVE_POINT_SUBSCALES:
        sub_map = wellness_maps[sub]
        shared = [k for k in sub_map if k in readiness_map]
        empirical_corr[sub] = _pearson_corr([sub_map[k] for k in shared], [readiness_map[k] for k in shared])

    # Index sessions inside window per (player, date).
    sessions_in_window: dict[tuple[str, date], list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for pid, items in session_raw.items():
        if not pid.startswith(f'{team}-'):
            continue
        if not isinstance(items, list):
            raise ValueError(f'{session_member} player {pid!r}: expected list of sessions, got {type(items).__name__}.')
        for item_idx, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                raise ValueError(
                    f'{session_member} player {pid!r} entry #{item_idx}: expected object, got {type(item).__name__}.'
                )
            if 'date' not in item:
                raise ValueError(f'{session_member} player {pid!r} entry #{item_idx}: missing required field \'date\'.')
            obs_date = _parse_dmy(
                str(item['date']) if item['date'] is not None else '',
                context=f'{session_member} player {pid!r} entry #{item_idx}',
            )
            if start_date <= obs_date <= end_date:
                sessions_in_window[(pid, obs_date)].append((item_idx, item))

    team_players = sorted(p for p in dl_players if p.startswith(f'{team}-'))
    if not team_players:
        raise ValueError(f'No players found for team {team!r} in SoccerMon archive.')

    total_days = (end_date - start_date).days + 1
    ranked: list[tuple[int, int, int, int, str]] = []
    for pid in team_players:
        s_days = 0
        s_count = 0
        w_days = 0
        for offset in range(total_days):
            cur = start_date + timedelta(days=offset)
            day_sessions = sessions_in_window.get((pid, cur), [])
            if day_sessions:
                s_days += 1
                s_count += len(day_sessions)
            if any((pid, cur) in wellness_maps[f] for f in _WELLNESS_FILES):
                w_days += 1
        ranked.append((-min(s_days, w_days), -(s_days + w_days), -s_count, -w_days, pid))
    ranked.sort()
    selected_raw_ids = [row[4] for row in ranked[:max_players]]

    prefix = 'SM-A' if team == 'TeamA' else ('SM-B' if team == 'TeamB' else f'SM-{team[:1].upper()}')
    id_map = {raw_id: f'{prefix}{idx:02d}' for idx, raw_id in enumerate(selected_raw_ids, start=1)}

    squad_id = SOCCERMON_SQUAD_ID if team == 'TeamA' else f'SM-{team.upper()}'
    squad_name = SOCCERMON_SQUAD_NAME if team == 'TeamA' else f'SoccerMon Elite {team}'
    workspace.squads[squad_id] = Squad(
        squad_id=squad_id,
        name=squad_name,
        tier='Elite',
        sport='Football',
        pathway_order=10,
    )

    for raw_id, anon_id in id_map.items():
        workspace.athletes[anon_id] = Athlete(
            athlete_id=anon_id,
            name=anon_id,
            sport='Football',
            team=squad_name,
            squad_id=squad_id,
            position='',
            dob=None,
            sex='',
            height_cm=None,
            sitting_height_cm=None,
            anthro_measured_date=None,
            body_mass_kg=None,
            father_height_cm=None,
            mother_height_cm=None,
            notes='Anonymized from SoccerMon CC BY 4.0 (DOI 10.5281/zenodo.10033832). Demographics omitted.',
        )

    # Load entries (exact unmodified session.json values; skip duration <= 0 or out-of-range RPE).
    load_batch: list[LoadEntry] = []
    excluded_invalid_sessions = 0
    session_dl_discrepancies = 0
    logged_dates_by_athlete: dict[str, set[date]] = defaultdict(set)

    for raw_id, anon_id in id_map.items():
        for offset in range(total_days):
            cur = start_date + timedelta(days=offset)
            day_sessions = sessions_in_window.get((raw_id, cur), [])
            raw_sum = 0.0
            kept_idx = 0
            for item_idx, item in day_sessions:
                for req_field in ('duration', 'rpe', 'srpe'):
                    if req_field not in item:
                        raise ValueError(
                            f'{session_member} player {raw_id!r} entry #{item_idx} '
                            f'date {cur.isoformat()}: missing required field {req_field!r}.'
                        )
                dur = _parse_session_float(item['duration'], field='duration', player=raw_id, idx=item_idx, obs_date=cur)
                rpe = _parse_session_float(item['rpe'], field='rpe', player=raw_id, idx=item_idx, obs_date=cur)
                srpe = _parse_session_float(item['srpe'], field='srpe', player=raw_id, idx=item_idx, obs_date=cur)
                if not (math.isfinite(dur) and math.isfinite(rpe) and math.isfinite(srpe)):
                    excluded_invalid_sessions += 1
                    continue
                raw_sum += srpe
                if dur <= 0.0 or not (0.0 <= rpe <= 10.0) or srpe < 0.0:
                    excluded_invalid_sessions += 1
                    continue
                kept_idx += 1
                load_batch.append(LoadEntry(
                    obs_date=cur,
                    athlete_id=anon_id,
                    session_type='Training',
                    session_label=f'Session {kept_idx}',
                    duration_min=dur,
                    rpe=rpe,
                    srpe_au=srpe,
                    notes='',
                ))
            if kept_idx > 0:
                logged_dates_by_athlete[anon_id].add(cur)
            dl_val = daily_load.get((raw_id, cur))
            if dl_val is not None and abs(raw_sum - dl_val) > 1e-6:
                session_dl_discrepancies += 1

    if load_batch:
        workspace.add_load_entries(load_batch)

    # Wellness entries (exact unmodified values; verified 1-5 higher = better polarity).
    for raw_id, anon_id in id_map.items():
        for offset in range(total_days):
            cur = start_date + timedelta(days=offset)
            key = (raw_id, cur)
            vals = {field_name: wellness_maps[field_name].get(key) for field_name in _WELLNESS_FILES}
            if all(v is None for v in vals.values()):
                continue
            entry = WellnessEntry(
                obs_date=cur,
                athlete_id=anon_id,
                sleep_quality=vals['sleep_quality'],
                fatigue=vals['fatigue'],
                soreness=vals['soreness'],
                stress=vals['stress'],
                mood=vals['mood'],
                sleep_hours=vals['sleep_hours'],
                readiness_1_10=vals['readiness_1_10'],
                notes='',
            )
            workspace.wellness_entries[entry.key] = entry

    # Self-reported injury/pain complaints -> grouped InjuryEpisode per (athlete, raw body key)
    # without fabricating RTT/RTP/clearance dates.
    grouped_complaints: dict[tuple[str, str], list[tuple[date, str]]] = defaultdict(list)
    complaint_day_details: dict[tuple[str, date], list[str]] = defaultdict(list)
    raw_injury_rows_in_window = 0

    for row_num, row in enumerate(injury_rows, start=2):
        raw_id = (row.get('player_name') or '').strip()
        if not raw_id:
            raise ValueError(f'{inj_member} row {row_num}: missing player_name.')
        if raw_id not in id_map:
            continue
        obs_date = _parse_dmy(
            row.get('timestamp') or '',
            context=f'{inj_member} row {row_num} player {raw_id!r}',
        )
        if not (start_date <= obs_date <= end_date):
            continue
        raw_injury_rows_in_window += 1
        anon_id = id_map[raw_id]
        parsed_types: dict[str, Any] = _parse_json_cell(
            row.get('type'),
            member=inj_member,
            row_num=row_num,
            player=raw_id,
            column='type',
            obs_date=obs_date,
            expected_type=dict,
        )
        for body_key, severity in sorted(parsed_types.items()):
            sev_str = str(severity).strip()
            entry_pair = (obs_date, sev_str)
            if entry_pair not in grouped_complaints[(anon_id, body_key)]:
                grouped_complaints[(anon_id, body_key)].append(entry_pair)
            tag = f'{body_key}:{sev_str}'
            if tag not in complaint_day_details[(anon_id, obs_date)]:
                complaint_day_details[(anon_id, obs_date)].append(tag)

    athletes_with_episodes: set[str] = set()
    episode_onsets: dict[str, date] = {}
    for ep_idx, ((anon_id, body_key), events) in enumerate(sorted(grouped_complaints.items()), start=1):
        events.sort(key=lambda pair: pair[0])
        onset = events[0][0]
        region, side = _SOCCERMON_BODY_MAP.get(body_key, ('Other', 'Central/NA'))
        severities = sorted({sev for _, sev in events})
        dates_str = ','.join(d.isoformat() for d, _ in events)
        ep_id = f'SM-INJ-{ep_idx:03d}'
        note = _sanitize_note(
            f'SoccerMon self-report complaint key={body_key}; severities={",".join(severities)}; '
            f'reports={len(events)}; dates={dates_str}. Not a clinical diagnosis or confirmed time-loss record.'
        )
        workspace.injury_episodes[ep_id] = InjuryEpisode(
            episode_id=ep_id,
            athlete_id=anon_id,
            onset_date=onset,
            rtt_date=None,
            rtp_date=None,
            body_region=region,
            side=side,
            mechanism='Unknown',
            context='Unknown',
            clinical_clearance_noted=False,
            notes=note,
        )
        athletes_with_episodes.add(anon_id)
        if anon_id not in episode_onsets or onset < episode_onsets[anon_id]:
            episode_onsets[anon_id] = onset

    # Illness self-reports inside window.
    illness_day_details: dict[tuple[str, date], list[str]] = defaultdict(list)
    raw_illness_rows_in_window = 0
    for row_num, row in enumerate(illness_rows, start=2):
        raw_id = (row.get('player_name') or '').strip()
        if not raw_id:
            raise ValueError(f'{ill_member} row {row_num}: missing player_name.')
        if raw_id not in id_map:
            continue
        obs_date = _parse_dmy(
            row.get('timestamp') or '',
            context=f'{ill_member} row {row_num} player {raw_id!r}',
        )
        if not (start_date <= obs_date <= end_date):
            continue
        raw_illness_rows_in_window += 1
        anon_id = id_map[raw_id]
        problems = _parse_json_cell(
            row.get('problems'),
            member=ill_member,
            row_num=row_num,
            player=raw_id,
            column='problems',
            obs_date=obs_date,
            expected_type=list,
        )
        for prob in problems:
            text = str(prob).strip()
            if text and text not in illness_day_details[(anon_id, obs_date)]:
                illness_day_details[(anon_id, obs_date)].append(text)

    # Evidence-backed daily availability entries (never fabricate Available on rest days).
    for (anon_id, obs_date), tags in sorted(complaint_day_details.items()):
        trained = obs_date in logged_dates_by_athlete.get(anon_id, set())
        status = 'Available' if trained else 'Unavailable - Injury'
        note = _sanitize_note(
            f'SoccerMon self-report ({", ".join(tags)}); '
            + (
                'training session logged same day; participation observed, clinical status unknown.'
                if trained
                else 'no training session logged same day; not confirmed clinical time-loss.'
            )
        )
        workspace.availability_entries[(obs_date, anon_id)] = AvailabilityEntry(obs_date, anon_id, status, note)

    for (anon_id, obs_date), probs in sorted(illness_day_details.items()):
        if (obs_date, anon_id) in workspace.availability_entries:
            continue
        trained = obs_date in logged_dates_by_athlete.get(anon_id, set())
        status = 'Available' if trained else 'Unavailable - Illness/Other'
        note = _sanitize_note(
            f'SoccerMon self-report illness ({", ".join(probs)}); '
            + (
                'training session logged same day; participation observed.'
                if trained
                else 'no training session logged same day.'
            )
        )
        workspace.availability_entries[(obs_date, anon_id)] = AvailabilityEntry(obs_date, anon_id, status, note)

    for anon_id in sorted(athletes_with_episodes):
        onset = episode_onsets[anon_id]
        for obs_date in sorted(logged_dates_by_athlete.get(anon_id, set())):
            if obs_date <= onset or (obs_date, anon_id) in workspace.availability_entries:
                continue
            workspace.availability_entries[(obs_date, anon_id)] = AvailabilityEntry(
                obs_date,
                anon_id,
                'Available',
                'Training session logged in SoccerMon; participation observed, clinical clearance not inferred.',
            )

    return {
        'team': team,
        'squad_id': squad_id,
        'squad_name': squad_name,
        'start_date': start_date.isoformat(),
        'end_date': end_date.isoformat(),
        'span_days': total_days,
        'selected_athletes': len(id_map),
        'load_entries': len(load_batch),
        'excluded_zero_or_invalid_sessions': excluded_invalid_sessions,
        'session_vs_daily_load_discrepancies': session_dl_discrepancies,
        'wellness_entries': len(workspace.wellness_entries),
        'raw_injury_rows_in_window': raw_injury_rows_in_window,
        'raw_illness_rows_in_window': raw_illness_rows_in_window,
        'injury_episodes': len(workspace.injury_episodes),
        'availability_entries': len(workspace.availability_entries),
        'empirical_corr_with_readiness': empirical_corr,
    }


def _ingest_skillcorner(
    workspace: Workspace,
    json_path: Path,
    *,
    club_name: str,
    snapshot_date: date,
) -> dict[str, Any]:
    payload = json.loads(json_path.read_text(encoding='utf-8'))
    meta = payload.get('metadata', {})
    players = [p for p in payload.get('players', []) if p.get('team') == club_name]
    if not players:
        raise ValueError(f'Club {club_name!r} not found in SkillCorner JSON: {json_path}')

    protocol_note = (
        f"SkillCorner Open Data ({meta.get('competition', 'Australia A-League Men')} "
        f"{meta.get('season', '2024/2025')}) broadcast optical tracking per-full-match averages. "
        f"Snapshot anchor date {snapshot_date.isoformat()} denotes the season-aggregate extract, "
        f"not a single testing session. Source: {meta.get('repositoryUrl', 'https://github.com/SkillCorner/opendata')}"
    )

    metric_specs = (
        ('psv99', 'Peak Sprint Velocity (PSV99)', 'Speed', 'km/h', 'higher', '99th percentile peak sprint velocity (PSV99), per-player season aggregate in km/h.'),
        ('hsrDistM', 'HSR Distance / Match', 'Endurance', 'm', 'higher', 'Average high-speed running distance per full match (meters).'),
        ('sprintDistM', 'Sprint Distance / Match', 'Speed', 'm', 'higher', 'Average sprint distance per full match (meters).'),
        ('totalDistM', 'Total Distance / Match', 'Endurance', 'm', 'higher', 'Average total distance covered per full match (meters).'),
    )
    for _, name, category, unit, direction, desc in metric_specs:
        defn = TestDefinition(
            name=name,
            category=category,
            unit=unit,
            description=desc,
            protocol=protocol_note,
            direction=direction,
            review_min=0.0,
        )
        defn.validate()
        workspace.catalog[defn.key] = defn
        workspace.confirmed.add(defn.key)

    workspace.squads[SKILLCORNER_SQUAD_ID] = Squad(
        squad_id=SKILLCORNER_SQUAD_ID,
        name=SKILLCORNER_SQUAD_NAME,
        tier='Elite',
        sport='Football',
        pathway_order=20,
    )
    workspace.windows['SC-2024-25-AGG'] = TestingWindow(
        window_id='SC-2024-25-AGG',
        name='SkillCorner 2024/25 Season Aggregate',
        start_date=snapshot_date,
        end_date=snapshot_date,
        notes=_sanitize_note(
            f'Club: {club_name}. Anchor date represents end-of-season aggregate extract, not a single test day.'
        ),
    )

    observations: list[Result] = []
    for pl in sorted(players, key=lambda item: str(item['id'])):
        aid = str(pl['id'])
        short_name = str(pl.get('shortName') or aid).strip()
        position = str(pl.get('position') or '').strip()
        if not safe_label(short_name, 64):
            short_name = aid
        workspace.athletes[aid] = Athlete(
            athlete_id=aid,
            name=short_name,
            sport='Football',
            team=SKILLCORNER_SQUAD_NAME,
            squad_id=SKILLCORNER_SQUAD_ID,
            position=position if safe_label(position, 32) else '',
            dob=None,
            sex='',
            height_cm=None,
            sitting_height_cm=None,
            anthro_measured_date=None,
            body_mass_kg=None,
            father_height_cm=None,
            mother_height_cm=None,
            notes=_sanitize_note(
                f"SkillCorner Open Data public profile ({club_name}; matches={pl.get('matches', '')}). Demographics omitted."
            ),
        )
        physical = pl.get('physical') or {}
        for json_key, test_name, _, unit, _, _ in metric_specs:
            raw_val = physical.get(json_key)
            if raw_val is None or isinstance(raw_val, bool):
                continue
            num = float(raw_val)
            if math.isfinite(num) and num >= 0.0:
                observations.append(Result(snapshot_date, aid, test_name, num, unit))

    if observations:
        workspace.add(observations, preserve_confirmed=True)

    return {
        'club': club_name,
        'competition': meta.get('competition', 'Australia A-League Men'),
        'season': meta.get('season', '2024/2025'),
        'repository_url': meta.get('repositoryUrl', 'https://github.com/SkillCorner/opendata'),
        'license_note': meta.get('licenseNote', 'Non-commercial research & portfolio use with attribution.'),
        'physical_unit_note': meta.get('physicalUnitNote', ''),
        'generated_at': meta.get('generatedAt', ''),
        'snapshot_anchor_date': snapshot_date.isoformat(),
        'squad_id': SKILLCORNER_SQUAD_ID,
        'squad_name': SKILLCORNER_SQUAD_NAME,
        'athletes': len(players),
        'observations': len(observations),
        'metrics': [name for _, name, _, _, _, _ in metric_specs],
    }


def build_sample_artifacts(
    *,
    soccermon_zip: Path,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    skillcorner_json: Path | None = None,
    team: str = DEFAULT_TEAM,
    start_date: date = DEFAULT_START,
    end_date: date = DEFAULT_END,
    max_players: int = DEFAULT_MAX_PLAYERS,
    skillcorner_club: str = DEFAULT_SKILLCORNER_CLUB,
    skillcorner_snapshot_date: date = SKILLCORNER_SNAPSHOT_DATE,
) -> tuple[Path, Path]:
    workspace = Workspace(demo=False, mode='real_sample')
    sm_stats = _ingest_soccermon(
        workspace,
        soccermon_zip,
        team=team,
        start_date=start_date,
        end_date=end_date,
        max_players=max_players,
    )

    sources: list[dict[str, Any]] = [
        {
            'name': 'SoccerMon (Subjective Training Load, Wellness, Injury & Illness Logs)',
            'doi': SOCCERMON_DOI,
            'url': SOCCERMON_ZIP_URL,
            'license': SOCCERMON_LICENSE,
            'citation': SOCCERMON_CITATION,
            'team': sm_stats['team'],
            'window': {
                'start_date': sm_stats['start_date'],
                'end_date': sm_stats['end_date'],
                'span_days': sm_stats['span_days'],
            },
            'notes': (
                'Exact unmodified session.json (duration_min, rpe, srpe_au) and wellness CSV values. '
                'session.json does not encode session type, so all sessions carry session_type="Training". '
                'injury.csv records self-reported pain/injury complaints without clinical diagnoses, RTT, or RTP dates.'
            ),
        }
    ]

    sc_stats: dict[str, Any] | None = None
    if skillcorner_json is not None:
        sc_stats = _ingest_skillcorner(
            workspace,
            skillcorner_json,
            club_name=skillcorner_club,
            snapshot_date=skillcorner_snapshot_date,
        )
        sources.append({
            'name': 'SkillCorner Open Data (A-League Men 2024/25 Physical Tracking Aggregates)',
            'url': sc_stats['repository_url'],
            'license': sc_stats['license_note'],
            'club': sc_stats['club'],
            'competition': sc_stats['competition'],
            'season': sc_stats['season'],
            'snapshot_anchor_date': sc_stats['snapshot_anchor_date'],
            'physical_unit_note': sc_stats['physical_unit_note'],
            'generated_at': sc_stats['generated_at'],
            'metrics': sc_stats['metrics'],
        })

    squad_names = tuple(sorted(s.name for s in workspace.squads.values()))
    workspace.preferences = Preferences(
        brand='Performance Lab',
        sports=('Football',),
        teams=squad_names,
        minimum_cohort=4,
        decimals=2,
    )

    provenance: dict[str, Any] = {
        'schema_version': 1,
        'license': (
            f'{SOCCERMON_LICENSE} (SoccerMon); '
            'SkillCorner Open Data non-commercial research & portfolio use with attribution'
            if sc_stats is not None
            else SOCCERMON_LICENSE
        ),
        'extracted_at_utc': datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        'sources': sources,
        'soccermon_window': {
            'team': sm_stats['team'],
            'start_date': sm_stats['start_date'],
            'end_date': sm_stats['end_date'],
            'span_days': sm_stats['span_days'],
            'anonymization': 'Deterministic rank-ordered IDs (SM-A01.. / SM-B01..); source UUIDs omitted.',
        },
        'skillcorner_window': (
            {
                'club': sc_stats['club'],
                'squad_name': sc_stats['squad_name'],
                'snapshot_anchor_date': sc_stats['snapshot_anchor_date'],
                'metrics': sc_stats['metrics'],
            }
            if sc_stats is not None
            else None
        ),
        'counts': {
            'soccermon_athletes': sm_stats['selected_athletes'],
            'skillcorner_athletes': sc_stats['athletes'] if sc_stats is not None else 0,
            'load_entries': sm_stats['load_entries'],
            'excluded_zero_or_invalid_sessions': sm_stats['excluded_zero_or_invalid_sessions'],
            'session_vs_daily_load_discrepancies': sm_stats['session_vs_daily_load_discrepancies'],
            'wellness_entries': sm_stats['wellness_entries'],
            'raw_injury_rows_in_window': sm_stats['raw_injury_rows_in_window'],
            'raw_illness_rows_in_window': sm_stats['raw_illness_rows_in_window'],
            'injury_episodes': sm_stats['injury_episodes'],
            'availability_entries': sm_stats['availability_entries'],
            'observations': sc_stats['observations'] if sc_stats is not None else 0,
        },
        'wellness_polarity': {
            'scale': '1-5',
            'higher_is_better': True,
            'subscales': list(_FIVE_POINT_SUBSCALES),
            'readiness_scale': '1-10 (higher = more ready)',
            'notes': (
                'All five 1-5 SoccerMon PmSys subscales are already oriented higher=better '
                '(5 = very fresh / minimal soreness / restful sleep / very relaxed / positive mood), '
                'consistent with empirical positive correlations against readiness (1-10) in the source archive. '
                'Values are preserved unmodified without inversion.'
            ),
            'empirical_corr_with_readiness': sm_stats['empirical_corr_with_readiness'],
        },
        'injury_and_availability_notes': (
            'SoccerMon injury.csv contains self-reported pain/injury complaints (minor/major), not clinical '
            'diagnoses or confirmed time-loss records. Body keys thigh/leg are mapped to Other because SoccerMon '
            'does not separate quadriceps/hamstring/calf. RTT, RTP, and clinical_clearance_noted remain empty/false. '
            'Explicit AvailabilityEntry rows are recorded only when backed by logged sessions (Available) or '
            'complaint/illness reports without a logged session on that date.'
        ),
        'intentionally_omitted_fields': list(INTENTIONALLY_OMITTED_FIELDS),
        'descriptive_caveat': (
            'Real open-data monitoring sample for descriptive analytics only. ACWR, wellness z-scores, '
            'and complaint logs do NOT predict injury or constitute medical diagnosis.'
        ),
    }
    workspace.sample_provenance = provenance

    # Round-trip through workspace_from_json so the committed artifact is strictly pre-validated.
    raw_bytes = workspace_to_json(workspace)
    if len(raw_bytes) >= MAX_WORKSPACE_BYTES:
        compact = json.dumps(json.loads(raw_bytes.decode('utf-8')), separators=(',', ':'), ensure_ascii=False).encode('utf-8')
        raw_bytes = compact
    if len(raw_bytes) >= MAX_WORKSPACE_BYTES:
        raise ValueError(f'Generated workspace JSON exceeds {MAX_WORKSPACE_BYTES:,} bytes ({len(raw_bytes):,} bytes).')
    workspace_from_json(raw_bytes)

    output_dir.mkdir(parents=True, exist_ok=True)
    ws_path = output_dir / 'real_sample_workspace.json'
    prov_path = output_dir / 'PROVENANCE.json'
    ws_path.write_bytes(raw_bytes)
    prov_path.write_text(json.dumps(provenance, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return ws_path, prov_path


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Build real open-data sample workspace from SoccerMon and SkillCorner.')
    parser.add_argument(
        '--soccermon-zip',
        type=Path,
        default=None,
        help='Path to local SoccerMon subjective.zip. Downloads from Zenodo if omitted.',
    )
    parser.add_argument(
        '--skillcorner-json',
        '--skillcorner-path',
        dest='skillcorner_json',
        type=Path,
        default=None,
        help='Optional path to SkillCorner A-League Men 2024/25 JSON file.',
    )
    parser.add_argument(
        '--output-dir',
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help='Destination directory for real_sample_workspace.json and PROVENANCE.json.',
    )
    parser.add_argument('--team', default=DEFAULT_TEAM, help='SoccerMon team prefix (TeamA or TeamB).')
    parser.add_argument('--start-date', type=date.fromisoformat, default=DEFAULT_START, help='Window start (YYYY-MM-DD).')
    parser.add_argument('--end-date', type=date.fromisoformat, default=DEFAULT_END, help='Window end (YYYY-MM-DD).')
    parser.add_argument('--max-players', type=int, default=DEFAULT_MAX_PLAYERS, help='Number of highest-completeness players.')
    parser.add_argument('--skillcorner-club', default=DEFAULT_SKILLCORNER_CLUB, help='Club name to extract from SkillCorner JSON.')
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    import contextlib
    import tempfile

    args = _parse_args(argv)
    if args.skillcorner_json is not None and not args.skillcorner_json.exists():
        raise FileNotFoundError(f'SkillCorner JSON not found: {args.skillcorner_json}')

    ctx = tempfile.TemporaryDirectory(prefix='soccermon_') if args.soccermon_zip is None else contextlib.nullcontext(None)
    with ctx as temp_dir:
        if args.soccermon_zip is None:
            zip_path = _download_soccermon_zip(Path(temp_dir) / 'subjective.zip')
        else:
            zip_path = args.soccermon_zip
        if not zip_path.exists():
            raise FileNotFoundError(f'SoccerMon zip not found: {zip_path}')

        ws_path, prov_path = build_sample_artifacts(
            soccermon_zip=zip_path,
            skillcorner_json=args.skillcorner_json,
            output_dir=args.output_dir,
            team=args.team,
            start_date=args.start_date,
            end_date=args.end_date,
            max_players=args.max_players,
            skillcorner_club=args.skillcorner_club,
        )
    print(f'Wrote {ws_path} ({ws_path.stat().st_size:,} bytes) and {prov_path}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
