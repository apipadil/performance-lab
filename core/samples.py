"""Offline loader for bundled real open-data sample workspace and provenance metadata."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.data import Workspace, workspace_from_json

SAMPLES_DIR = Path(__file__).resolve().parents[1] / 'data' / 'samples'
WORKSPACE_PATH = SAMPLES_DIR / 'real_sample_workspace.json'
PROVENANCE_PATH = SAMPLES_DIR / 'PROVENANCE.json'


def load_sample_provenance() -> dict[str, Any]:
    """Read bundled open-data sample provenance JSON strictly from local disk."""
    data = json.loads(PROVENANCE_PATH.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('Sample provenance file must contain a JSON object.')
    return data


def load_real_sample_workspace() -> Workspace:
    """Restore bundled SoccerMon/SkillCorner sample workspace strictly offline."""
    prov = load_sample_provenance()
    workspace = workspace_from_json(WORKSPACE_PATH.read_bytes())
    workspace.mode = 'real_sample'
    workspace.demo = False
    workspace.db_path = None
    workspace.sample_provenance = prov
    return workspace
