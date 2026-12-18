"""Editorial broadcast motion-graphics video generator (zero AI clichés, zero emojis).

Renders deterministic, anti-aliased 16:9 (1920x1080) or 9:16 (1080x1920) MP4 videos
directly from any Performance Lab Report using Inter typography, cubic-bezier motion
choreography, subtle organic film grain, optional minimal studio audio, and FFmpeg H.264.
Also supports transparent RGBA HUD overlay export for compositing over Blender 3D passes.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import math
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import tempfile
import wave

from PIL import Image, ImageChops, ImageDraw

from reports.model import Report
from reports.typography import load_font


THEMES: dict[str, dict[str, tuple[int, int, int]]] = {
    'obsidian': {
        'bg': (11, 16, 23),
        'bg_alt': (16, 23, 33),
        'surface': (19, 27, 39),
        'surface_border': (37, 50, 70),
        'grid': (32, 44, 62),
        'axis': (78, 96, 122),
        'text': (241, 245, 249),
        'muted': (142, 159, 184),
        'accent': (59, 130, 246),
        'accent_soft': (30, 64, 130),
        'positive': (16, 185, 129),
        'negative': (245, 158, 11),
        'neutral': (148, 163, 184),
        'dot_core': (11, 16, 23),
    },
    'chalk': {
        'bg': (245, 247, 250),
        'bg_alt': (236, 240, 246),
        'surface': (255, 255, 255),
        'surface_border': (214, 223, 236),
        'grid': (220, 228, 239),
        'axis': (148, 163, 184),
        'text': (15, 23, 42),
        'muted': (91, 107, 131),
        'accent': (21, 86, 202),
        'accent_soft': (219, 234, 254),
        'positive': (5, 150, 105),
        'negative': (217, 119, 6),
        'neutral': (100, 116, 139),
        'dot_core': (255, 255, 255),
    },
}

ASPECTS: dict[str, tuple[int, int]] = {
    '16:9': (1920, 1080),
    '9:16': (1080, 1920),
}


@dataclass(frozen=True)
class VideoSpec:
    aspect: str = '16:9'
    theme: str = 'obsidian'
    fps: int = 30
    duration_s: float = 12.0
    include_audio: bool = True
    film_grain: bool = True
    scale: float = 1.0  # Use 0.5 for fast preview renders

    @property
    def size(self) -> tuple[int, int]:
        if self.aspect not in ASPECTS:
            raise ValueError(f'Unsupported aspect ratio: {self.aspect}. Choose from {list(ASPECTS)}.')
        if self.theme not in THEMES:
            raise ValueError(f'Unsupported video theme: {self.theme}. Choose from {list(THEMES)}.')
        if not 12 <= self.fps <= 60:
            raise ValueError('FPS must be between 12 and 60.')
        if not 4.0 <= self.duration_s <= 30.0:
            raise ValueError('Duration must be between 4 and 30 seconds.')
        w, h = ASPECTS[self.aspect]
        sw = max(320, int(round(w * self.scale / 2) * 2))
        sh = max(320, int(round(h * self.scale / 2) * 2))
        return sw, sh

    @property
    def total_frames(self) -> int:
        return max(1, int(round(self.duration_s * self.fps)))


def _clamp01(x: float) -> float:
    return 0.0 if x <= 0.0 else (1.0 if x >= 1.0 else x)


def _ease_out_expo(t: float) -> float:
    t = _clamp01(t)
    return 1.0 if t == 1.0 else 1.0 - math.pow(2.0, -10.0 * t)


def _ease_out_cubic(t: float) -> float:
    t = _clamp01(t)
    return 1.0 - (1.0 - t) ** 3


def _ease_in_out_cubic(t: float) -> float:
    t = _clamp01(t)
    return 4 * t * t * t if t < 0.5 else 1 - ((-2 * t + 2) ** 3) / 2


def _window(t: float, start: float, end: float) -> float:
    if end <= start:
        return 1.0 if t >= start else 0.0
    return _clamp01((t - start) / (end - start))


def _rgba(rgb: tuple[int, int, int], alpha: float = 1.0) -> tuple[int, int, int, int]:
    return rgb[0], rgb[1], rgb[2], max(0, min(255, int(round(255 * _clamp01(alpha)))))


def _mix(c1: tuple[int, int, int], c2: tuple[int, int, int], ratio: float) -> tuple[int, int, int]:
    r = _clamp01(ratio)
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * r)),
        int(round(c1[1] + (c2[1] - c1[1]) * r)),
        int(round(c1[2] + (c2[2] - c1[2]) * r)),
    )


def _make_grain_tile(size: int = 256, seed: int = 42, intensity: int = 6) -> Image.Image:
    """Create a subtle monochrome film-grain tile to eliminate synthetic flat digital banding."""
    rng = random.Random(seed)
    data = bytes(max(0, min(255, 128 + rng.randint(-intensity, intensity))) for _ in range(size * size))
    return Image.frombytes('L', (size, size), data)


def _apply_grain(frame: Image.Image, tile: Image.Image, frame_idx: int) -> Image.Image:
    w, h = frame.size
    tw, th = tile.size
    ox = (frame_idx * 37) % tw
    oy = (frame_idx * 53) % th
    shifted = ImageChops.offset(tile, ox, oy)
    grain_l = Image.new('L', (w, h))
    for y in range(0, h, th):
        for x in range(0, w, tw):
            grain_l.paste(shifted, (x, y))
    grain_rgb = Image.merge('RGB', (grain_l, grain_l, grain_l))
    return ImageChops.soft_light(frame, grain_rgb)


def _fmt_num(val: float | None, decimals: int = 2) -> str:
    if val is None:
        return '—'
    return f'{val:.{decimals}f}' if val == 0 or abs(val) >= 10 ** (-decimals) else f'{val:.4g}'


def _extract_kpis(report: Report) -> dict:
    pts = list(report.chart_points)
    unit = report.chart_unit or (report.rows[0].unit if report.rows else '')
    metric = report.chart_metric or (report.rows[0].test if report.rows else report.title)
    direction = report.chart_direction
    first_val = pts[0][1] if pts else 0.0
    latest_val = pts[-1][1] if pts else 0.0
    vals = [v for _, v in pts] or [0.0]
    if report.chart_is_bar:
        mean_val = sum(vals) / len(vals)
        best_val = min(vals) if direction == 'lower' else max(vals)
        spread = max(vals) - min(vals)
        return {
            'metric': metric, 'unit': unit, 'direction': direction, 'is_bar': True,
            'k1_label': 'COHORT MEAN', 'k1_val': mean_val, 'k1_unit': unit,
            'k2_label': 'COHORT BEST', 'k2_val': best_val, 'k2_unit': unit,
            'k3_label': 'RANGE SPREAD', 'k3_val': spread, 'k3_unit': unit,
            'delta': None, 'favorable': None, 'status_tag': 'COHORT SNAPSHOT',
        }
    delta = latest_val - first_val if len(pts) >= 2 else None
    favorable = None
    status_tag = 'OBSERVATION'
    if delta is not None and report.chart_confirmed:
        if abs(delta) < 1e-12:
            status_tag = 'NO CHANGE'
        elif direction == 'neutral':
            status_tag = 'INCREASE' if delta > 0 else 'DECREASE'
        else:
            favorable = (delta > 0) == (direction == 'higher')
            status_tag = 'FAVORABLE' if favorable else 'UNFAVORABLE'
        if report.chart_mdc is not None:
            status_tag += ' · >MDC95' if abs(delta) > report.chart_mdc else ' · ≤MDC95'
    elif not report.chart_confirmed:
        status_tag = 'UNCONFIRMED PROTOCOL'
    return {
        'metric': metric, 'unit': unit, 'direction': direction, 'is_bar': False,
        'k1_label': 'LATEST RESULT', 'k1_val': latest_val, 'k1_unit': unit,
        'k2_label': 'BASELINE', 'k2_val': first_val, 'k2_unit': unit,
        'k3_label': 'NET CHANGE', 'k3_val': delta if delta is not None else 0.0, 'k3_unit': unit,
        'delta': delta, 'favorable': favorable, 'status_tag': status_tag,
    }


def _draw_bg(img: Image.Image, draw: ImageDraw.ImageDraw, pal: dict[str, tuple[int, int, int]],
             w: int, h: int, u: float, progress: float) -> None:
    # Subtle architectural technical grid (ultra-low contrast, editorial Swiss style)
    step = max(48, int(round(96 * u)))
    grid_col = _rgba(pal['grid'], 0.28)
    for gx in range(step, w, step):
        draw.line((gx, 0, gx, h), fill=grid_col, width=1)
    for gy in range(step, h, step):
        draw.line((0, gy, w, gy), fill=grid_col, width=1)
    # Minimal top broadcast progress hairline
    bar_h = max(3, int(round(4 * u)))
    draw.rectangle((0, 0, w, bar_h), fill=_rgba(pal['grid'], 0.6))
    draw.rectangle((0, 0, int(w * _clamp01(progress)), bar_h), fill=_rgba(pal['accent'], 0.95))


def _draw_masked_text(canvas: Image.Image, text: str, xy: tuple[float, float], font,
                      fill: tuple[int, int, int, int], reveal: float, anchor: str = 'lt') -> None:
    """Kinetic typography reveal: text slides smoothly out of an invisible horizontal clip mask."""
    r = _ease_out_expo(reveal)
    if r <= 0.005:
        return
    dummy = ImageDraw.Draw(canvas)
    bbox = dummy.textbbox((0, 0), text, font=font, anchor='lt')
    tw = max(1, int(math.ceil(bbox[2] - bbox[0])) + 8)
    th = max(1, int(math.ceil(bbox[3] - bbox[1])) + 10)
    layer = Image.new('RGBA', (tw, th), (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer, 'RGBA')
    dy = (1.0 - r) * (th * 0.85)
    f_col = (fill[0], fill[1], fill[2], int(round(fill[3] * _clamp01(r * 1.3))))
    ldraw.text((-bbox[0] + 2, -bbox[1] + 2 + dy), text, font=font, fill=f_col, anchor='lt')
    px, py = int(round(xy[0])), int(round(xy[1]))
    if anchor.startswith('r'):
        px -= tw
    elif anchor.startswith('m'):
        px -= tw // 2
    if anchor.endswith('b'):
        py -= th
    elif anchor.endswith('m'):
        py -= th // 2
    canvas.alpha_composite(layer, (px, py))


def _sample_polyline(coords: list[tuple[float, float]], frac: float) -> list[tuple[float, float]]:
    """Return partial polyline up to normalized arc length frac in [0, 1]."""
    if not coords or frac <= 0.0:
        return []
    if len(coords) == 1 or frac >= 1.0:
        return list(coords)
    segs = []
    total = 0.0
    for i in range(len(coords) - 1):
        d = math.hypot(coords[i + 1][0] - coords[i][0], coords[i + 1][1] - coords[i][1])
        segs.append(d)
        total += d
    if total <= 1e-6:
        return list(coords)
    target = total * _clamp01(frac)
    out = [coords[0]]
    acc = 0.0
    for i, d in enumerate(segs):
        if acc + d <= target:
            out.append(coords[i + 1])
            acc += d
        else:
            rem = (target - acc) / max(d, 1e-6)
            x = coords[i][0] + (coords[i + 1][0] - coords[i][0]) * rem
            y = coords[i][1] + (coords[i + 1][1] - coords[i][1]) * rem
            out.append((x, y))
            break
    return out


def render_frame(report: Report, frame_idx: int, spec: VideoSpec, *,
                 grain_tile: Image.Image | None = None, transparent_bg: bool = False) -> Image.Image:
    """Render a single deterministic broadcast frame at `frame_idx`."""
    w, h = spec.size
    portrait = h > w
    u = (w / 1080.0) if portrait else (w / 1920.0)
    pal = THEMES[spec.theme]
    total = spec.total_frames
    t = frame_idx / float(spec.fps)
    dur = spec.duration_s
    progress = frame_idx / float(max(1, total - 1))

    # Act boundaries scaled cleanly to duration
    t_act1_end = dur * 0.22
    t_act2_end = dur * 0.74

    bg_rgba = (0, 0, 0, 0) if transparent_bg else (*pal['bg'], 255)
    canvas = Image.new('RGBA', (w, h), bg_rgba)
    draw = ImageDraw.Draw(canvas, 'RGBA')
    if not transparent_bg:
        _draw_bg(canvas, draw, pal, w, h, u, progress)

    kpi = _extract_kpis(report)
    margin = int(round((72 if portrait else 108) * u))

    # Typography ramp
    f_eyebrow = load_font(int(round(18 * u)), 'semibold')
    f_hero = load_font(int(round((64 if portrait else 74) * u)), 'bold')
    f_sub = load_font(int(round(26 * u)), 'regular')
    f_h2 = load_font(int(round((34 if portrait else 38) * u)), 'bold')
    f_kpi_lbl = load_font(int(round(16 * u)), 'semibold')
    f_kpi_val = load_font(int(round((40 if portrait else 44) * u)), 'bold')
    f_body = load_font(int(round(21 * u)), 'regular')
    f_small = load_font(int(round(17 * u)), 'medium')
    f_tick = load_font(int(round(18 * u)), 'regular')
    f_tick_b = load_font(int(round(19 * u)), 'bold')

    # Top persistent broadcast metadata bar
    top_y = int(round((54 if portrait else 46) * u))
    badge_txt = 'DEMO FIXTURE' if report.demo else 'VERIFIED TELEMETRY'
    badge_col = pal['negative'] if report.demo else pal['positive']
    draw.text((margin, top_y), f'{report.brand.upper()}  /  {report.title.upper()}',
              font=f_eyebrow, fill=_rgba(pal['muted'], 0.9), anchor='lm')
    # Status pill top-right
    pill_w = int(round(210 * u))
    pill_h = int(round(32 * u))
    px1 = w - margin
    px0 = px1 - pill_w
    py0 = top_y - pill_h // 2
    draw.rounded_rectangle((px0, py0, px1, py0 + pill_h), radius=int(round(6 * u)),
                           fill=_rgba(pal['surface'], 0.92), outline=_rgba(pal['surface_border'], 1.0), width=max(1, int(round(1.5 * u))))
    dot_r = max(3, int(round(4.5 * u)))
    draw.ellipse((px0 + int(round(14 * u)) - dot_r, top_y - dot_r, px0 + int(round(14 * u)) + dot_r, top_y + dot_r),
                 fill=_rgba(badge_col, 1.0))
    draw.text((px0 + int(round(28 * u)), top_y), badge_txt, font=load_font(int(round(13 * u)), 'bold'),
              fill=_rgba(pal['text'], 0.9), anchor='lm')

    # ── ACT I: EDITORIAL TITLE PLATE ─────────────────────────────────────────
    if t < t_act1_end + 0.45:
        fade_out = 1.0 - _ease_in_out_cubic(_window(t, t_act1_end - 0.15, t_act1_end + 0.35))
        if fade_out > 0.01:
            cy = int(round(h * (0.42 if portrait else 0.44)))
            line_p = _ease_out_expo(_window(t, 0.05, 0.75))
            accent_len = int(round((w - 2 * margin) * 0.28 * line_p))
            draw.rectangle((margin, cy - int(round(78 * u)), margin + accent_len, cy - int(round(72 * u))),
                           fill=_rgba(pal['accent'], fade_out))
            _draw_masked_text(canvas, f'PERFORMANCE ANALYTICS REPORT · {report.generated.isoformat()}',
                              (margin, cy - int(round(48 * u))), f_eyebrow,
                              _rgba(pal['accent'], fade_out), _window(t, 0.12, 0.75))
            _draw_masked_text(canvas, kpi['metric'][:36],
                              (margin, cy - int(round(10 * u))), f_hero,
                              _rgba(pal['text'], fade_out), _window(t, 0.22, 0.95))
            sub_line = f'Period {report.period}  ·  {len(report.roster)} Athlete(s)  ·  {len(report.rows)} Observation(s)'
            _draw_masked_text(canvas, sub_line,
                              (margin, cy + int(round((86 if portrait else 96) * u))), f_sub,
                              _rgba(pal['muted'], fade_out), _window(t, 0.40, 1.15))
            # Subtle bottom rule
            rule_len = int(round((w - 2 * margin) * _ease_out_expo(_window(t, 0.3, 1.1))))
            draw.line((margin, cy + int(round((148 if portrait else 156) * u)),
                       margin + rule_len, cy + int(round((148 if portrait else 156) * u))),
                      fill=_rgba(pal['surface_border'], fade_out), width=max(1, int(round(1.5 * u))))

    # ── ACT II: ANIMATED KPI CARDS + LIVE DATA TRAJECTORY ────────────────────
    if t >= t_act1_end - 0.15 and t < t_act2_end + 0.45:
        a_in = _ease_out_cubic(_window(t, t_act1_end, t_act1_end + 0.5))
        a_out = 1.0 - _ease_in_out_cubic(_window(t, t_act2_end - 0.1, t_act2_end + 0.4))
        alpha = a_in * a_out
        if alpha > 0.01:
            hdr_y = int(round((122 if portrait else 108) * u))
            _draw_masked_text(canvas, kpi['metric'][:42], (margin, hdr_y), f_h2,
                              _rgba(pal['text'], alpha), _window(t, t_act1_end, t_act1_end + 0.55))
            draw.text((margin, hdr_y + int(round(48 * u))), report.chart_context[:78],
                      font=f_small, fill=_rgba(pal['muted'], alpha), anchor='lt')

            # Three KPI Cards
            card_top = hdr_y + int(round((96 if portrait else 92) * u))
            gap = int(round(20 * u))
            card_h = int(round((148 if portrait else 132) * u))
            card_w = (w - 2 * margin - 2 * gap) // 3
            count_p = _ease_out_expo(_window(t, t_act1_end + 0.25, t_act1_end + 1.45))

            delta_col = pal['text']
            if kpi['favorable'] is True:
                delta_col = pal['positive']
            elif kpi['favorable'] is False:
                delta_col = pal['negative']

            k3_val = kpi['k3_val'] * count_p
            k3_str = (f'{k3_val:+.2f} {kpi["k3_unit"]}' if (not kpi['is_bar'] and kpi['delta'] is not None)
                      else (f'{_fmt_num(k3_val)} {kpi["k3_unit"]}' if kpi['is_bar'] else '—'))
            cards = [
                (kpi['k1_label'], f'{_fmt_num(kpi["k1_val"] * count_p)} {kpi["k1_unit"]}', pal['text']),
                (kpi['k2_label'], f'{_fmt_num(kpi["k2_val"] * count_p)} {kpi["k2_unit"]}', pal['text']),
                (kpi['k3_label'], k3_str, delta_col),
            ]
            card_alpha = 0.68 if transparent_bg else 0.94
            for idx, (clbl, cval, ccol) in enumerate(cards):
                c_enter = _ease_out_cubic(_window(t, t_act1_end + 0.10 * idx, t_act1_end + 0.55 + 0.10 * idx))
                dy = int(round((1.0 - c_enter) * 26 * u))
                cx0 = margin + idx * (card_w + gap)
                cy0 = card_top + dy
                draw.rounded_rectangle(
                    (cx0, cy0, cx0 + card_w, cy0 + card_h),
                    radius=int(round(12 * u)),
                    fill=_rgba(pal['surface'], card_alpha * alpha * c_enter),
                    outline=_rgba(pal['surface_border'], alpha * c_enter),
                    width=max(1, int(round(1.5 * u))),
                )
                draw.rectangle((cx0 + int(round(20 * u)), cy0, cx0 + int(round(72 * u)), cy0 + max(2, int(round(3 * u)))),
                               fill=_rgba(pal['accent'] if idx < 2 else delta_col, alpha * c_enter))
                draw.text((cx0 + int(round(22 * u)), cy0 + int(round(24 * u))), clbl,
                          font=f_kpi_lbl, fill=_rgba(pal['muted'], alpha * c_enter), anchor='lt')
                draw.text((cx0 + int(round(22 * u)), cy0 + int(round(62 * u))), cval,
                          font=f_kpi_val, fill=_rgba(ccol, alpha * c_enter), anchor='lt')
                if idx == 2:
                    draw.text((cx0 + int(round(22 * u)), cy0 + card_h - int(round(20 * u))), kpi['status_tag'],
                              font=load_font(int(round(13 * u)), 'semibold'),
                              fill=_rgba(pal['muted'], alpha * c_enter), anchor='lb')

            # Hero Animated Data Card
            panel_top = card_top + card_h + int(round((34 if portrait else 28) * u))
            panel_bot = h - int(round((140 if portrait else 96) * u))
            panel_alpha = 0.62 if transparent_bg else 0.92
            draw.rounded_rectangle(
                (margin, panel_top, w - margin, panel_bot),
                radius=int(round(14 * u)),
                fill=_rgba(pal['surface'], panel_alpha * alpha),
                outline=_rgba(pal['surface_border'], alpha),
                width=max(1, int(round(1.5 * u))),
            )

            points = list(report.chart_points)
            if points:
                px0 = margin + int(round((108 if portrait else 120) * u))
                px1 = w - margin - int(round(56 * u))
                py0 = panel_top + int(round(58 * u))
                py1 = panel_bot - int(round(72 * u))

                vals = [v for _, v in points]
                low, high = min(vals), max(vals)
                if report.chart_mdc is not None and not report.chart_is_bar:
                    base = points[0][1]
                    low = min(low, base - report.chart_mdc)
                    high = max(high, base + report.chart_mdc)
                if report.chart_is_bar and low > 0:
                    low = min(low * 0.85, 0.0 if low < high * 0.35 else low * 0.9)
                pad = (high - low) * 0.16 if low != high else max(abs(low) * 0.12, 0.01)
                low, high = low - pad, high + pad

                def to_y(v: float) -> float:
                    return py1 - (py1 - py0) * (v - low) / (high - low)

                # Animated gridlines drawing left -> right
                grid_p = _ease_out_expo(_window(t, t_act1_end + 0.15, t_act1_end + 0.85))
                gx_end = px0 + (px1 - px0) * grid_p
                for tick in range(5):
                    gy = py1 - (py1 - py0) * tick / 4
                    gcol = _rgba(pal['axis'] if tick == 0 else pal['grid'], alpha * 0.9)
                    draw.line((px0, gy, gx_end, gy), fill=gcol, width=max(1, int(round(1.5 * u))))
                    tval = low + (high - low) * tick / 4
                    draw.text((px0 - int(round(16 * u)), gy), f'{tval:.4g}',
                              font=f_tick, fill=_rgba(pal['muted'], alpha * grid_p), anchor='rm')

                draw.text((px0, panel_top + int(round(24 * u))), f'SERIES TELEMETRY  ·  UNIT: {kpi["unit"]}',
                          font=load_font(int(round(14 * u)), 'semibold'), fill=_rgba(pal['muted'], alpha), anchor='lm')

                # MDC95 noise-floor band reveal (alpha-composited cleanly)
                if report.chart_confirmed and not report.chart_is_bar and report.chart_mdc is not None:
                    band_p = _ease_out_cubic(_window(t, t_act1_end + 0.55, t_act1_end + 1.25))
                    base = points[0][1]
                    by_mid = to_y(base)
                    by_top = by_mid - (by_mid - to_y(base + report.chart_mdc)) * band_p
                    by_bot = by_mid + (to_y(base - report.chart_mdc) - by_mid) * band_p
                    ov = Image.new('RGBA', (w, h), (0, 0, 0, 0))
                    ImageDraw.Draw(ov, 'RGBA').rectangle((px0, by_top, px1, by_bot), fill=_rgba(pal['accent'], 0.12 * alpha * band_p))
                    canvas.alpha_composite(ov)
                    draw = ImageDraw.Draw(canvas, 'RGBA')
                    step_d = max(8, int(round(14 * u)))
                    for dx in range(int(px0), int(px1), step_d):
                        draw.line((dx, by_mid, min(dx + step_d // 2, int(px1)), by_mid),
                                  fill=_rgba(pal['axis'], 0.65 * alpha * band_p), width=max(1, int(round(1.2 * u))))
                    draw.text((px1, panel_top + int(round(24 * u))), f'BAND: BASELINE ± MDC95 ({report.chart_mdc:.3g} {kpi["unit"]})',
                              font=load_font(int(round(13 * u)), 'semibold'),
                              fill=_rgba(pal['accent'], 0.92 * alpha * band_p), anchor='rm')

                # Chart geometry animation
                draw_p = _ease_out_cubic(_window(t, t_act1_end + 0.45, t_act1_end + 2.65))
                if report.chart_is_bar:
                    n = len(points)
                    slot = (px1 - px0) / max(1, n)
                    bar_w = min(84 * u, max(24 * u, slot * 0.56))
                    for i, (name, val) in enumerate(points):
                        stagger = _ease_out_expo(_window(t, t_act1_end + 0.45 + i * 0.12, t_act1_end + 1.35 + i * 0.12))
                        cx = px0 + slot * (i + 0.5)
                        yt = py1 - (py1 - to_y(val)) * stagger
                        draw.rounded_rectangle(
                            (cx - bar_w / 2, yt, cx + bar_w / 2, py1),
                            radius=int(round(8 * u)),
                            fill=_rgba(pal['accent'], 0.92 * alpha),
                        )
                        if stagger > 0.15:
                            draw.text((cx, yt - int(round(12 * u))), f'{val * stagger:.4g}',
                                      font=f_tick_b, fill=_rgba(pal['text'], alpha * stagger), anchor='mb')
                        draw.text((cx, py1 + int(round(20 * u))), name[:12],
                                  font=f_tick, fill=_rgba(pal['muted'], alpha), anchor='mt')
                else:
                    n = len(points)
                    inset = int(round(36 * u))
                    plot_x0, plot_x1 = px0 + inset, px1 - inset
                    coords = [
                        (plot_x0 + (plot_x1 - plot_x0) * (0.5 if n == 1 else i / (n - 1)), to_y(v))
                        for i, (_, v) in enumerate(points)
                    ]
                    if report.chart_confirmed and len(coords) > 1:
                        partial = _sample_polyline(coords, draw_p)
                        if len(partial) >= 2:
                            poly = [(partial[0][0], py1), *partial, (partial[-1][0], py1)]
                            ov_area = Image.new('RGBA', (w, h), (0, 0, 0, 0))
                            ImageDraw.Draw(ov_area, 'RGBA').polygon(poly, fill=_rgba(pal['accent'], 0.11 * alpha))
                            canvas.alpha_composite(ov_area)
                            draw = ImageDraw.Draw(canvas, 'RGBA')
                            draw.line(partial, fill=_rgba(pal['accent'], alpha), width=max(3, int(round(4.5 * u))), joint='curve')
                            # Active playhead subtle halo while drawing
                            if draw_p < 0.995:
                                tx, ty = partial[-1]
                                gr = int(round(14 * u))
                                ov_glow = Image.new('RGBA', (w, h), (0, 0, 0, 0))
                                ImageDraw.Draw(ov_glow, 'RGBA').ellipse((tx - gr, ty - gr, tx + gr, ty + gr), fill=_rgba(pal['accent'], 0.28 * alpha))
                                canvas.alpha_composite(ov_glow)
                                draw = ImageDraw.Draw(canvas, 'RGBA')
                                cr = int(round(6 * u))
                                draw.ellipse((tx - cr, ty - cr, tx + cr, ty + cr), fill=_rgba(pal['text'], alpha))
                    stride = max(1, math.ceil(n / (5 if portrait else 7)))
                    for i, ((cx, cy), (lbl, val)) in enumerate(zip(coords, points)):
                        node_t = (i / max(1, n - 1)) if n > 1 else 0.0
                        if draw_p + 0.01 >= node_t:
                            pop = _ease_out_expo(_clamp01((draw_p - node_t) / 0.16))
                            ro = int(round(8.5 * u * pop))
                            ri = int(round(4.0 * u * pop))
                            if ro >= 2:
                                draw.ellipse((cx - ro, cy - ro, cx + ro, cy + ro), fill=_rgba(pal['accent'], alpha))
                                draw.ellipse((cx - ri, cy - ri, cx + ri, cy + ri), fill=_rgba(pal['dot_core'], alpha))
                            if n <= 8 or i in (0, n - 1):
                                y_off = int(round(-20 * u)) if cy > py0 + 36 * u else int(round(22 * u))
                                anc = 'mb' if y_off < 0 else 'mt'
                                draw.text((cx, cy + y_off), f'{val:.4g}',
                                          font=f_tick_b, fill=_rgba(pal['text'], alpha * pop), anchor=anc)
                        if i % stride == 0 or i == n - 1:
                            draw.text((cx, py1 + int(round(22 * u))), lbl[:12],
                                      font=f_tick, fill=_rgba(pal['muted'], alpha * grid_p), anchor='mt')

    # ── ACT III: SUMMARY VERIFICATION & SCIENTIFIC INTEGRITY OUTRO ───────────
    if t >= t_act2_end - 0.1:
        a_in = _ease_out_cubic(_window(t, t_act2_end, t_act2_end + 0.55))
        if a_in > 0.01:
            sy = int(round((140 if portrait else 128) * u))
            _draw_masked_text(canvas, 'SUMMARY & PROTOCOL VERIFICATION', (margin, sy), f_eyebrow,
                              _rgba(pal['accent'], a_in), _window(t, t_act2_end, t_act2_end + 0.55))
            _draw_masked_text(canvas, 'Key Findings in Scope', (margin, sy + int(round(32 * u))), f_h2,
                              _rgba(pal['text'], a_in), _window(t, t_act2_end + 0.1, t_act2_end + 0.7))

            row_top = sy + int(round(108 * u))
            row_h = int(round((118 if portrait else 96) * u))
            row_gap = int(round(16 * u))
            rows_show = report.summaries[:4]
            row_alpha = 0.68 if transparent_bg else 0.94
            for idx, rec in enumerate(rows_show):
                r_p = _ease_out_cubic(_window(t, t_act2_end + 0.15 + idx * 0.12, t_act2_end + 0.75 + idx * 0.12))
                ry = row_top + idx * (row_h + row_gap) + int(round((1.0 - r_p) * 20 * u))
                draw.rounded_rectangle(
                    (margin, ry, w - margin, ry + row_h),
                    radius=int(round(10 * u)),
                    fill=_rgba(pal['surface'], row_alpha * a_in * r_p),
                    outline=_rgba(pal['surface_border'], a_in * r_p),
                    width=max(1, int(round(1.5 * u))),
                )
                scope_lbl = f'{rec[0]}  ·  {rec[1]} ({rec[2]})'
                val_lbl = f'n={rec[3]}  |  First: {_fmt_num(rec[6])}  ->  Latest: {_fmt_num(rec[7])}  |  Change: {_fmt_num(rec[8])}'
                interp = str(rec[9])[:84]
                draw.text((margin + int(round(24 * u)), ry + int(round(18 * u))), scope_lbl,
                          font=f_tick_b, fill=_rgba(pal['text'], a_in * r_p), anchor='lt')
                draw.text((margin + int(round(24 * u)), ry + int(round(50 * u))), val_lbl,
                          font=f_small, fill=_rgba(pal['accent'], a_in * r_p), anchor='lt')
                if portrait:
                    draw.text((margin + int(round(24 * u)), ry + int(round(80 * u))), interp,
                              font=load_font(int(round(15 * u)), 'regular'), fill=_rgba(pal['muted'], a_in * r_p), anchor='lt')
                else:
                    draw.text((w - margin - int(round(24 * u)), ry + row_h // 2), interp,
                              font=f_small, fill=_rgba(pal['muted'], a_in * r_p), anchor='rm')

            # Scientific integrity note card at bottom
            foot_top = h - int(round((230 if portrait else 190) * u))
            draw.line((margin, foot_top, w - margin, foot_top), fill=_rgba(pal['surface_border'], a_in), width=max(1, int(round(1.5 * u))))
            note_txt = report.notes[0] if report.notes else 'Descriptive sport-science telemetry only.'
            draw.text((margin, foot_top + int(round(24 * u))), 'METHODOLOGY & SCOPE',
                      font=load_font(int(round(13 * u)), 'bold'), fill=_rgba(pal['muted'], a_in), anchor='lt')
            draw.text((margin, foot_top + int(round(48 * u))), note_txt,
                      font=f_small, fill=_rgba(pal['text'], 0.85 * a_in), anchor='lt')
            draw.text((margin, h - int(round(48 * u))), f'{report.brand}  ·  Period {report.period}',
                      font=f_eyebrow, fill=_rgba(pal['muted'], a_in), anchor='lb')

    # Subtle bottom progress timestamp (broadcast HUD feel)
    if not transparent_bg:
        tc = f'00:{int(t):02d}:{int((t - int(t)) * spec.fps):02d}'
        draw.text((w - margin, h - int(round(42 * u))), tc,
                  font=load_font(int(round(14 * u)), 'medium'), fill=_rgba(pal['muted'], 0.65), anchor='rb')

    if transparent_bg:
        return canvas

    rgb = canvas.convert('RGB')
    if spec.film_grain and grain_tile is not None:
        rgb = _apply_grain(rgb, grain_tile, frame_idx)
    return rgb


def synthesize_studio_audio(duration_s: float, sample_rate: int = 44100) -> bytes:
    """Synthesize an understated, royalty-free editorial broadcast audio bed (soft ambient pulse + cue ticks)."""
    total_samples = int(round(duration_s * sample_rate))
    cues = [0.08, duration_s * 0.22, duration_s * 0.30, duration_s * 0.74]
    cue_samples = [int(round(c * sample_rate)) for c in cues]

    buf = BytesIO()
    with wave.open(buf, 'wb') as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        chunk = bytearray()
        two_pi = 2.0 * math.pi
        for i in range(total_samples):
            t = i / sample_rate
            # Smooth fade in/out envelope
            env = _clamp01(t / 0.8) * _clamp01((duration_s - t) / 1.1)
            # Subtle warm fifth drone (C2 + G2) at very low broadcast-bed level
            lfo = 0.85 + 0.15 * math.sin(two_pi * 0.22 * t)
            pad_l = (0.045 * math.sin(two_pi * 65.41 * t) + 0.025 * math.sin(two_pi * 98.0 * t)) * lfo * env
            pad_r = (0.045 * math.sin(two_pi * 65.41 * t + 0.18) + 0.025 * math.sin(two_pi * 98.0 * t + 0.35)) * lfo * env
            tick = 0.0
            for cs in cue_samples:
                dt = i - cs
                if 0 <= dt < 1600:
                    x = dt / sample_rate
                    tick += 0.11 * math.exp(-x * 160.0) * math.sin(two_pi * 1180.0 * x)
            left = max(-32767, min(32767, int((pad_l + tick) * 32767)))
            right = max(-32767, min(32767, int((pad_r + tick) * 32767)))
            chunk.extend(struct.pack('<hh', left, right))
        wav.writeframes(bytes(chunk))
    return buf.getvalue()


def _find_ffmpeg() -> str | None:
    return shutil.which('ffmpeg')


def render_video_bytes(report: Report, spec: VideoSpec | None = None, *,
                       background_video: Path | None = None) -> bytes:
    """Render an editorial MP4 video from a Report and return MP4 bytes.

    If `background_video` is provided (for example, a Blender 3D studio render),
    renders a transparent RGBA editorial HUD overlay and composites it over the 3D pass.
    """
    spec = spec or VideoSpec()
    ffmpeg = _find_ffmpeg()
    w, h = spec.size
    total = spec.total_frames
    grain = _make_grain_tile() if (spec.film_grain and background_video is None) else None

    if ffmpeg is not None:
        with tempfile.TemporaryDirectory(prefix='perflab_video_') as tmpdir:
            tmp = Path(tmpdir)
            out_mp4 = tmp / 'report.mp4'
            audio_wav = None
            if spec.include_audio:
                audio_wav = tmp / 'bed.wav'
                audio_wav.write_bytes(synthesize_studio_audio(spec.duration_s))

            if background_video is not None and Path(background_video).is_file():
                cmd = [
                    ffmpeg, '-y', '-loglevel', 'error',
                    '-stream_loop', '-1', '-i', str(background_video),
                    '-f', 'rawvideo', '-vcodec', 'rawvideo', '-pix_fmt', 'rgba',
                    '-s', f'{w}x{h}', '-r', str(spec.fps), '-i', '-',
                ]
                if audio_wav is not None:
                    cmd.extend(['-i', str(audio_wav)])
                cmd.extend([
                    '-filter_complex',
                    f'[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},eq=brightness=-0.06:contrast=1.05[bg];'
                    f'[bg][1:v]overlay=0:0:shortest=1[v]',
                    '-map', '[v]',
                ])
                if audio_wav is not None:
                    cmd.extend(['-map', '2:a', '-c:a', 'aac', '-b:a', '192k'])
                cmd.extend([
                    '-t', f'{spec.duration_s:.3f}',
                    '-c:v', 'libx264', '-preset', 'medium', '-crf', '16',
                    '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(out_mp4),
                ])
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
                assert proc.stdin is not None
                for idx in range(total):
                    img = render_frame(report, idx, spec, transparent_bg=True)
                    proc.stdin.write(img.tobytes())
                proc.stdin.close()
                stderr = proc.stderr.read() if proc.stderr else b''
                proc.wait()
                if proc.returncode != 0:
                    raise RuntimeError(f'FFmpeg composite failed: {stderr.decode("utf-8", "replace")}')
                return out_mp4.read_bytes()

            cmd = [
                ffmpeg, '-y', '-loglevel', 'error',
                '-f', 'rawvideo', '-vcodec', 'rawvideo', '-pix_fmt', 'rgb24',
                '-s', f'{w}x{h}', '-r', str(spec.fps), '-i', '-',
            ]
            if audio_wav is not None:
                cmd.extend(['-i', str(audio_wav)])
            cmd.extend(['-map', '0:v'])
            if audio_wav is not None:
                cmd.extend(['-map', '1:a', '-c:a', 'aac', '-b:a', '192k', '-shortest'])
            cmd.extend([
                '-c:v', 'libx264', '-preset', 'medium', '-crf', '16',
                '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(out_mp4),
            ])
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            assert proc.stdin is not None
            for idx in range(total):
                img = render_frame(report, idx, spec, grain_tile=grain, transparent_bg=False)
                proc.stdin.write(img.tobytes())
            proc.stdin.close()
            stderr = proc.stderr.read() if proc.stderr else b''
            proc.wait()
            if proc.returncode != 0:
                raise RuntimeError(f'FFmpeg encoding failed: {stderr.decode("utf-8", "replace")}')
            return out_mp4.read_bytes()

    # Fallback via PyAV if installed and ffmpeg CLI is unavailable
    try:
        import av  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            'FFmpeg is required for MP4 export. Install FFmpeg (Windows: winget install Gyan.FFmpeg; '
            'macOS: brew install ffmpeg; Linux: sudo apt install ffmpeg).'
        ) from exc

    buf = BytesIO()
    container = av.open(buf, mode='w', format='mp4')
    stream = container.add_stream('h264', rate=spec.fps)
    stream.width, stream.height = w, h
    stream.pix_fmt = 'yuv420p'
    for idx in range(total):
        img = render_frame(report, idx, spec, grain_tile=grain, transparent_bg=False)
        frame = av.VideoFrame.from_image(img)
        for pkt in stream.encode(frame):
            container.mux(pkt)
    for pkt in stream.encode():
        container.mux(pkt)
    container.close()
    return buf.getvalue()
