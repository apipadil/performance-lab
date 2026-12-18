"""Blender 4.0+ Headless 3D Architectural Data Studio Renderer.

Generates a physically-lit, matte-obsidian 3D sports-analytics data sculpture
directly from `studio_spec.json` (exported by Performance Lab), saves an editable
`.blend` project file, and renders an H.264 MP4 studio background pass ready to
stand alone or composite under the editorial typography HUD (`reports/video.py`).

Usage:
    blender --background --python video_studio/blender_scene.py -- \\
        --spec studio_spec.json --out studio_3d.mp4 --save-blend studio.blend \\
        --aspect 16:9 --frames 96 --fps 24 --samples 20
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys


def _parse_args(argv: list[str]) -> argparse.Namespace:
    if '--' in argv:
        argv = argv[argv.index('--') + 1:]
    else:
        argv = []
    parser = argparse.ArgumentParser(description='Render Performance Lab 3D studio scene in Blender.')
    parser.add_argument('--spec', type=Path, required=True, help='Path to studio_spec.json')
    parser.add_argument('--out', type=Path, required=True, help='Output MP4 path')
    parser.add_argument('--save-blend', type=Path, default=None, help='Optional editable .blend output path')
    parser.add_argument('--aspect', choices=('16:9', '9:16'), default='16:9')
    parser.add_argument('--width', type=int, default=None, help='Override render width')
    parser.add_argument('--height', type=int, default=None, help='Override render height')
    parser.add_argument('--frames', type=int, default=90, help='Total animation frames')
    parser.add_argument('--fps', type=int, default=30, help='Frame rate')
    parser.add_argument('--samples', type=int, default=20, help='Cycles raytracing samples per pixel')
    return parser.parse_args(argv)


def _hex_to_rgba(hex_code: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    h = hex_code.lstrip('#')
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    # Convert sRGB to linear light for accurate physically-based Cycles shading
    lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return lin(r), lin(g), lin(b), alpha


def _make_pbr_material(bpy, name: str, color_hex: str, *, metallic: float = 0.15,
                       roughness: float = 0.35, emission_strength: float = 0.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = nodes.get('Principled BSDF')
    rgba = _hex_to_rgba(color_hex)
    bsdf.inputs['Base Color'].default_value = rgba
    bsdf.inputs['Metallic'].default_value = metallic
    bsdf.inputs['Roughness'].default_value = roughness
    if emission_strength > 0.0:
        if 'Emission Color' in bsdf.inputs:
            bsdf.inputs['Emission Color'].default_value = rgba
        if 'Emission Strength' in bsdf.inputs:
            bsdf.inputs['Emission Strength'].default_value = emission_strength
    return mat


def build_and_render(args: argparse.Namespace) -> None:
    import bpy  # type: ignore
    from mathutils import Vector  # type: ignore

    spec = json.loads(args.spec.read_text(encoding='utf-8'))
    points = spec.get('points') or [{'label': 'T1', 'value': 34.0}, {'label': 'T2', 'value': 36.5}, {'label': 'T3', 'value': 37.8}]
    tokens = spec.get('tokens') or {}
    theme = spec.get('theme', 'obsidian')

    bg_hex = tokens.get('bg', '#0B1017' if theme == 'obsidian' else '#EEF2F7')
    accent_hex = tokens.get('accent', '#3B82F6')
    pillar_hex = '#1D283A' if theme == 'obsidian' else '#CBD5E1'
    floor_hex = '#0D131C' if theme == 'obsidian' else '#E2E8F0'

    # Reset scene cleanly
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = max(4, args.samples)
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.05
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.cycles.use_denoising = False

    default_w, default_h = (1280, 720) if args.aspect == '16:9' else (720, 1280)
    scene.render.resolution_x = args.width or default_w
    scene.render.resolution_y = args.height or default_h
    scene.render.resolution_percentage = 100
    scene.render.fps = args.fps
    scene.frame_start = 1
    scene.frame_end = max(2, args.frames)

    # Filmic / AgX neutral editorial color management
    try:
        scene.view_settings.view_transform = 'AgX'
    except Exception:
        scene.view_settings.view_transform = 'Filmic'
    scene.view_settings.exposure = 0.1

    # World background
    world = bpy.data.worlds.new('LabStudioWorld')
    scene.world = world
    world.use_nodes = True
    bg_node = world.node_tree.nodes.get('Background')
    bg_node.inputs[0].default_value = _hex_to_rgba(bg_hex)
    bg_node.inputs[1].default_value = 0.45 if theme == 'obsidian' else 0.85

    # Studio materials
    mat_floor = _make_pbr_material(bpy, 'MatFloor', floor_hex, metallic=0.12, roughness=0.42)
    mat_pillar = _make_pbr_material(bpy, 'MatPillar', pillar_hex, metallic=0.38, roughness=0.26)
    mat_cap = _make_pbr_material(bpy, 'MatAccentCap', accent_hex, metallic=0.20, roughness=0.18, emission_strength=2.2)
    mat_curve = _make_pbr_material(bpy, 'MatSpline', accent_hex, metallic=0.10, roughness=0.15, emission_strength=3.4)
    mat_grid = _make_pbr_material(bpy, 'MatGrid', '#243247' if theme == 'obsidian' else '#94A3B8', metallic=0.4, roughness=0.35)

    # Architectural studio floor
    bpy.ops.mesh.primitive_plane_add(size=44.0, location=(0.0, 0.0, 0.0))
    floor = bpy.context.active_object
    floor.name = 'StudioFloor'
    floor.data.materials.append(mat_floor)

    # Subtle architectural baseline rails on the studio floor
    for rail_y in (-2.4, 0.0, 2.4):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, rail_y, 0.008))
        rail = bpy.context.active_object
        rail.scale = (14.0, 0.015, 0.012)
        rail.data.materials.append(mat_grid)

    # Normalize values -> sculpted 3D monolith heights
    vals = [float(p['value']) for p in points]
    vmin, vmax = min(vals), max(vals)
    span = vmax - vmin if vmax != vmin else max(abs(vmax) * 0.2, 1.0)
    n = len(points)
    spacing = min(1.45, 9.6 / max(1, n))
    start_x = -0.5 * (n - 1) * spacing
    bar_w = min(0.62, spacing * 0.52)

    spline_pts: list[tuple[float, float, float]] = []
    rise_end_base = max(14, int(args.frames * 0.45))

    for i, item in enumerate(points):
        val = float(item['value'])
        norm = (val - vmin) / span
        target_h = 0.9 + norm * 2.9
        px = start_x + i * spacing
        spline_pts.append((px, -bar_w * 0.72, target_h + 0.42))

        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(px, 0.0, 0.05))
        pillar = bpy.context.active_object
        pillar.name = f'Monolith_{i:02d}'
        bpy.ops.object.modifier_add(type='BEVEL')
        pillar.modifiers['Bevel'].width = 0.045
        pillar.modifiers['Bevel'].segments = 3
        pillar.data.materials.append(mat_pillar)

        # Glowing top accent cap
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(px, 0.0, 0.11))
        cap = bpy.context.active_object
        cap.name = f'Cap_{i:02d}'
        cap.scale = (bar_w * 0.94, bar_w * 0.94, 0.05)
        cap.data.materials.append(mat_cap)

        # Animate smooth staggered architectural rise
        f0 = 1 + i * max(2, int(args.frames * 0.04))
        f1 = min(args.frames - 8, f0 + rise_end_base)
        pillar.scale = (bar_w, bar_w, 0.08)
        pillar.location = (px, 0.0, 0.04)
        pillar.keyframe_insert(data_path='scale', frame=max(1, f0))
        pillar.keyframe_insert(data_path='location', frame=max(1, f0))

        pillar.scale = (bar_w, bar_w, target_h)
        pillar.location = (px, 0.0, target_h * 0.5)
        pillar.keyframe_insert(data_path='scale', frame=max(f0 + 2, f1))
        pillar.keyframe_insert(data_path='location', frame=max(f0 + 2, f1))

        cap.location = (px, 0.0, 0.10)
        cap.keyframe_insert(data_path='location', frame=max(1, f0))
        cap.location = (px, 0.0, target_h + 0.03)
        cap.keyframe_insert(data_path='location', frame=max(f0 + 2, f1))

    # 3D Floating Trajectory Ribbon connecting monolith peaks
    if len(spline_pts) >= 2:
        curve_data = bpy.data.curves.new('TrajectoryCurve', type='CURVE')
        curve_data.dimensions = '3D'
        curve_data.bevel_depth = 0.045
        curve_data.bevel_resolution = 6
        curve_data.resolution_u = 16
        spline = curve_data.splines.new('NURBS')
        spline.points.add(len(spline_pts) - 1)
        for idx, (x, y, z) in enumerate(spline_pts):
            spline.points[idx].co = (x, y, z, 1.0)
        spline.use_endpoint_u = True
        curve_obj = bpy.data.objects.new('TrajectoryRibbon', curve_data)
        scene.collection.objects.link(curve_obj)
        curve_obj.data.materials.append(mat_curve)

        # Reveal curve smoothly via bevel_factor_end animation
        curve_data.bevel_factor_end = 0.0
        curve_data.keyframe_insert(data_path='bevel_factor_end', frame=max(1, int(args.frames * 0.18)))
        curve_data.bevel_factor_end = 1.0
        curve_data.keyframe_insert(data_path='bevel_factor_end', frame=max(4, int(args.frames * 0.68)))

    # Three-point studio softbox lighting
    def add_area_light(name: str, loc: tuple[float, float, float], rot_deg: tuple[float, float, float],
                       energy: float, size: float, color: tuple[float, float, float]):
        light_data = bpy.data.lights.new(name=name, type='AREA')
        light_data.energy = energy
        light_data.size = size
        light_data.color = color
        light_obj = bpy.data.objects.new(name=name, object_data=light_data)
        scene.collection.objects.link(light_obj)
        light_obj.location = loc
        light_obj.rotation_euler = tuple(math.radians(a) for a in rot_deg)
        return light_obj

    add_area_light('KeySoftbox', (3.5, -6.5, 7.5), (42, 0, 26), 950.0, 5.5, (0.96, 0.98, 1.0))
    add_area_light('RimCobalt', (-6.5, 5.5, 5.2), (118, 0, -42), 780.0, 4.2, (0.45, 0.68, 1.0))
    add_area_light('FillLow', (-4.2, -5.8, 2.8), (68, 0, -34), 260.0, 6.0, (0.88, 0.92, 0.98))

    # Camera tracking target + cinema lens dolly animation
    target = bpy.data.objects.new('CameraTarget', None)
    scene.collection.objects.link(target)
    target.location = (0.0, 0.0, 1.65)

    cam_data = bpy.data.cameras.new('StudioCamera')
    cam_data.lens = 42.0 if args.aspect == '16:9' else 32.0
    cam_data.dof.use_dof = True
    cam_data.dof.focus_object = target
    cam_data.dof.aperture_fstop = 4.0
    cam = bpy.data.objects.new('StudioCamera', cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    track = cam.constraints.new(type='TRACK_TO')
    track.target = target
    track.track_axis = 'TRACK_NEGATIVE_Z'
    track.up_axis = 'UP_Y'

    dist = 10.6 if args.aspect == '16:9' else 13.8
    cam.location = (-4.2, -dist, 4.4)
    cam.keyframe_insert(data_path='location', frame=1)
    cam.location = (0.4, -(dist - 0.8), 3.7)
    cam.keyframe_insert(data_path='location', frame=max(2, args.frames // 2))
    cam.location = (4.0, -dist * 0.96, 4.1)
    cam.keyframe_insert(data_path='location', frame=args.frames)

    # Save editable .blend file if requested
    if args.save_blend is not None:
        args.save_blend.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(args.save_blend.resolve()))

    # Configure MP4 H.264 render output
    args.out.parent.mkdir(parents=True, exist_ok=True)
    scene.render.image_settings.file_format = 'FFMPEG'
    scene.render.ffmpeg.format = 'MPEG4'
    scene.render.ffmpeg.codec = 'H264'
    scene.render.ffmpeg.constant_rate_factor = 'HIGH'
    scene.render.ffmpeg.ffmpeg_preset = 'GOOD'
    scene.render.filepath = str(args.out.resolve())

    bpy.ops.render.render(animation=True)


if __name__ == '__main__':
    build_and_render(_parse_args(sys.argv))
