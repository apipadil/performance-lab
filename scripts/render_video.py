"""CLI to render automated editorial broadcast videos, Blender 3D composites, and Canva/Design kits.

Examples:
    python scripts/render_video.py --csv sample.csv --athlete ATH-01 --test "Countermovement Jump" --unit cm \\
        --out output/cmj-broadcast.mp4 --aspect 16:9 --theme obsidian

    python scripts/render_video.py --csv sample.csv --athlete ATH-01 --test "Countermovement Jump" --unit cm \\
        --out output/cmj-blender-3d.mp4 --blender --save-blend output/cmj-studio.blend \\
        --design-kit output/canva-design-kit.zip
"""
from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.catalog import Athlete
from core.data import Workspace, select, validate_csv
from reports.model import KINDS, make_report
from reports.video import ASPECTS, THEMES, VideoSpec, render_video_bytes
from video_studio.design_bridge import build_studio_spec_json, export_design_kit_zip


def _build_workspace_from_csv(csv_path: Path, *, demo: bool, sem: float | None = None) -> Workspace:
    w = Workspace(demo=demo)
    checked = validate_csv(csv_path.read_bytes(), w.catalog, filename=csv_path.name)
    if checked.fatal or not checked.valid:
        messages = '; '.join(issue.message for issue in checked.issues[:5])
        raise ValueError(f'CSV validation failed: {messages}')
    w.add(checked.valid)
    for key in {row.series for row in checked.valid}:
        defn = w.catalog[key]
        w.catalog[key] = replace(
            defn,
            protocol=defn.protocol or 'Documented protocol confirmed via CLI render pipeline.',
            sem=sem if sem is not None else defn.sem,
            reliability_source='CLI supplied test-retest SEM' if sem is not None else defn.reliability_source,
        )
        w.confirmed.add(key)
    for aid in w.ids():
        w.athletes[aid] = Athlete(aid, sport='Performance Lab', team='Squad A')
    return w


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Render automated editorial videos and design kits from Performance Lab data.')
    parser.add_argument('--csv', type=Path, default=ROOT / 'sample.csv', help='Input observations CSV')
    parser.add_argument('--kind', choices=KINDS, default='Individual athlete', help='Report type')
    parser.add_argument('--athlete', type=str, default=None, help='Filter single athlete ID')
    parser.add_argument('--test', type=str, default=None, help='Filter test name')
    parser.add_argument('--unit', type=str, default=None, help='Filter measurement unit')
    parser.add_argument('--sem', type=float, default=None, help='Optional SEM to render MDC95 band')
    parser.add_argument('--brand', type=str, default='Performance Lab', help='Editorial brand header')
    parser.add_argument('--aspect', choices=tuple(ASPECTS), default='16:9')
    parser.add_argument('--theme', choices=tuple(THEMES), default='obsidian')
    parser.add_argument('--fps', type=int, default=30)
    parser.add_argument('--duration', type=float, default=12.0)
    parser.add_argument('--scale', type=float, default=1.0, help='Resolution scale (0.5 for fast preview)')
    parser.add_argument('--no-audio', action='store_true', help='Disable procedural studio audio bed')
    parser.add_argument('--no-grain', action='store_true', help='Disable subtle organic film grain')
    parser.add_argument('--demo', action='store_true', help='Mark render as demo fixture')
    parser.add_argument('--out', type=Path, required=True, help='Output MP4 path')
    parser.add_argument('--design-kit', type=Path, default=None, help='Optional Canva/Blender/Remotion ZIP kit path')
    parser.add_argument('--blender', action='store_true', help='Render Blender 4.0 3D studio pass and composite under editorial HUD')
    parser.add_argument('--blender-frames', type=int, default=90, help='Blender 3D animation frame count')
    parser.add_argument('--blender-samples', type=int, default=20, help='Cycles samples per pixel')
    parser.add_argument('--save-blend', type=Path, default=None, help='Save editable .blend project file')
    args = parser.parse_args(argv)

    is_demo = args.demo or (args.csv.resolve() == (ROOT / 'sample.csv').resolve())
    w = _build_workspace_from_csv(args.csv, demo=is_demo, sem=args.sem)
    w.preferences = replace(w.preferences, brand=args.brand)

    athletes = [args.athlete] if args.athlete else ()
    tests = [args.test] if args.test else ()
    units = [args.unit] if args.unit else ()
    rows = select(w.rows.values(), athletes=athletes, tests=tests, units=units, catalog=w.catalog)
    if args.kind == 'Individual athlete' and not athletes and rows:
        first_athlete = rows[0].athlete_id
        rows = [r for r in rows if r.athlete_id == first_athlete]

    report = make_report(rows, w, args.kind)

    if args.design_kit is not None:
        args.design_kit.parent.mkdir(parents=True, exist_ok=True)
        args.design_kit.write_bytes(export_design_kit_zip(report, theme=args.theme))
        print(f'Design kit written: {args.design_kit.resolve()}')

    spec = VideoSpec(
        aspect=args.aspect,
        theme=args.theme,
        fps=args.fps,
        duration_s=args.duration,
        include_audio=not args.no_audio,
        film_grain=not args.no_grain,
        scale=args.scale,
    )

    bg_video: Path | None = None
    with tempfile.TemporaryDirectory(prefix='perflab_cli_') as tmpdir:
        tmp = Path(tmpdir)
        if args.blender:
            blender_bin = shutil.which('blender')
            if blender_bin is None:
                raise RuntimeError('Blender executable not found on PATH. Install Blender 4.0+ to use --blender.')
            spec_json = tmp / 'studio_spec.json'
            spec_json.write_bytes(build_studio_spec_json(report, theme=args.theme))
            bg_video = tmp / 'blender_3d_pass.mp4'
            cmd = [
                blender_bin, '--background', '--python', str(ROOT / 'video_studio' / 'blender_scene.py'), '--',
                '--spec', str(spec_json),
                '--out', str(bg_video),
                '--aspect', args.aspect,
                '--frames', str(args.blender_frames),
                '--fps', str(args.fps),
                '--samples', str(args.blender_samples),
            ]
            if args.save_blend is not None:
                cmd.extend(['--save-blend', str(args.save_blend.resolve())])
            print('Rendering Blender 3D studio pass...')
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0 or not bg_video.is_file():
                raise RuntimeError(f'Blender render failed (code {res.returncode}):\n{res.stderr[-1200:]}')
            print(f'Blender 3D pass complete ({bg_video.stat().st_size:,} bytes).')

        print('Rendering editorial broadcast video...')
        mp4_bytes = render_video_bytes(report, spec, background_video=bg_video)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(mp4_bytes)
        print(f'Video written: {args.out.resolve()} ({len(mp4_bytes):,} bytes)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
