"""Tests for editorial broadcast video rendering and Canva/Blender/Remotion Design Kit exports."""
import csv
from dataclasses import replace
from datetime import date
from io import BytesIO, StringIO
import json
import shutil
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from PIL import Image
import pytest

from app import create_workspace
from core.data import select
from reports.model import make_report
from reports.video import VideoSpec, render_frame, render_video_bytes, synthesize_studio_audio
from video_studio.design_bridge import export_design_kit_zip


@pytest.fixture
def demo_report():
    w = create_workspace(demo=True)
    key = ('Countermovement Jump', 'cm')
    w.catalog[key] = replace(w.catalog[key], sem=0.45, reliability_source='Fixture SEM')
    rows = select(w.rows.values(), athletes=['ATH-01'], units=['cm'])
    return make_report(rows, w, 'Individual athlete', generated=date(2026, 12, 4))


def test_render_frame_aspects_themes_and_transparent_overlay(demo_report):
    for aspect, theme, expected_size in (
        ('16:9', 'obsidian', (960, 540)),
        ('9:16', 'chalk', (540, 960)),
    ):
        spec = VideoSpec(aspect=aspect, theme=theme, fps=15, duration_s=6.0, scale=0.5)
        frame = render_frame(demo_report, 45, spec)
        assert frame.size == expected_size
        assert frame.mode == 'RGB'

    # Transparent overlay pass for Blender 3D compositing
    overlay = render_frame(demo_report, 45, VideoSpec(aspect='16:9', theme='obsidian', fps=15, duration_s=6.0, scale=0.5),
                           transparent_bg=True)
    assert overlay.mode == 'RGBA'
    assert overlay.size == (960, 540)
    # Corner pixel should be transparent so 3D scene shows through
    assert overlay.getpixel((0, 0))[3] == 0


def test_synthesize_studio_audio_is_valid_wav():
    wav_bytes = synthesize_studio_audio(2.0)
    assert wav_bytes[:4] == b'RIFF'
    assert b'WAVE' in wav_bytes[:16]
    assert len(wav_bytes) > 100_000


def test_render_video_bytes_mp4(demo_report):
    if shutil.which('ffmpeg') is None:
        pytest.skip('ffmpeg binary not installed in this environment')
    spec = VideoSpec(aspect='16:9', theme='obsidian', fps=15, duration_s=4.0, scale=0.5, include_audio=True)
    mp4 = render_video_bytes(demo_report, spec)
    assert len(mp4) > 10_000
    assert b'ftyp' in mp4[:32]


def test_design_kit_zip_for_canva_blender_and_remotion(demo_report):
    kit_bytes = export_design_kit_zip(demo_report, theme='obsidian')
    with ZipFile(BytesIO(kit_bytes)) as zf:
        names = set(zf.namelist())
        assert names == {
            'canva_bulk_create.csv',
            'chart_transparent_2x.png',
            'chart_editorial.svg',
            'studio_spec.json',
            'README_WORKFLOW.txt',
        }
        # Canva Bulk Create CSV structure
        rows = list(csv.DictReader(StringIO(zf.read('canva_bulk_create.csv').decode('utf-8'))))
        assert len(rows) >= 1
        assert rows[0]['athlete_or_scope'] == 'ATH-01'
        assert rows[0]['test'] == 'Countermovement Jump'

        # Transparent 2x PNG
        img = Image.open(BytesIO(zf.read('chart_transparent_2x.png')))
        assert img.mode == 'RGBA'
        assert img.size == (1050, 410)
        assert img.getpixel((0, 0))[3] == 0

        # Valid vector SVG
        svg_root = ET.fromstring(zf.read('chart_editorial.svg'))
        assert svg_root.tag.endswith('svg')

        # Structured Blender/Remotion JSON
        spec = json.loads(zf.read('studio_spec.json').decode('utf-8'))
        assert spec['schema'] == 'performance-lab-studio-v1'
        assert spec['metric']['mdc95'] == pytest.approx(1.96 * (2 ** 0.5) * 0.45)
        assert len(spec['points']) == 4
