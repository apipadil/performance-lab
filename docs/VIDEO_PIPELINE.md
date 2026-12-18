# Automated Editorial Video & Design Studio Pipeline

Performance Lab includes a local-first, programmatic motion-graphics and design-export pipeline built specifically to avoid generic AI-video artifacts (garbled numbers, neon gradients, excessive emojis, baked uneditable text).

## Recommended Tool Stack & Sources (2026)

| Tool / Source | Role | Cost & Watermark | How Performance Lab Connects |
| :--- | :--- | :--- | :--- |
| **Built-in Broadcast Engine** (`reports/video.py` + **FFmpeg**) | Fast 16:9 & 9:16 H.264 MP4 motion graphics with Inter typography, MDC95 band reveal, organic film grain, and subtle studio audio | Free / Open Source, no watermark | Built into **Reports → Editorial motion video** and `scripts/render_video.py` |
| **Blender 4.0+ Headless** (`video_studio/blender_scene.py`) | Physically-lit 3D architectural data monoliths, 3D trajectory ribbons, camera dolly, and editable `.blend` files | Free / Open Source (GPL), no watermark | Run via `--blender` flag or directly via `blender --background --python ...` |
| **Canva Bulk Create / Autofill API** (`video_studio/design_bridge.py`) | Batch athlete cards & social templates from structured rows | Free / Canva Pro for Bulk Create | Exports `canva_bulk_create.csv`, editable `chart_editorial.svg`, and `chart_transparent_2x.png` |
| **DaVinci Resolve Fusion / CapCut** | NLE color grading & overlaying telemetry over real athlete footage | Free desktop tier, no watermark (Resolve up to 4K 60fps) | Drop `chart_transparent_2x.png`, `chart_editorial.svg`, or transparent HUD passes onto timeline |
| **Remotion / Cavalry / After Effects** | Advanced React/procedural 2D motion systems | Cavalry free for individuals; Remotion OSS | Consumes exported `studio_spec.json` (`inputProps` / JSON data layer) |

## Quick-Start CLI Commands

### 1. Broadcast 16:9 Landscape MP4 + Canva/Blender Design Kit
```bash
python scripts/render_video.py \
  --csv sample.csv \
  --athlete ATH-01 \
  --test "Countermovement Jump" \
  --unit cm \
  --sem 0.45 \
  --aspect 16:9 \
  --theme obsidian \
  --out local_data/cmj-broadcast-16x9.mp4 \
  --design-kit local_data/canva-design-kit.zip
```

### 2. Vertical 9:16 Reels / Shorts MP4 (Editorial Chalk Theme)
```bash
python scripts/render_video.py \
  --csv sample.csv \
  --athlete ATH-01 \
  --test "Countermovement Jump" \
  --unit cm \
  --sem 0.45 \
  --aspect 9:16 \
  --theme chalk \
  --out local_data/cmj-vertical-9x16.mp4
```

### 3. Blender 4.0 3D Studio Composite + Editable `.blend` Project
Requires `blender` and `ffmpeg` on `PATH`:
```bash
python scripts/render_video.py \
  --csv sample.csv \
  --athlete ATH-01 \
  --test "Countermovement Jump" \
  --unit cm \
  --sem 0.45 \
  --aspect 16:9 \
  --theme obsidian \
  --blender \
  --blender-frames 90 \
  --blender-samples 24 \
  --save-blend local_data/cmj-studio.blend \
  --out local_data/cmj-blender-3d-composite.mp4
```

## Design Principles (Anti-AI-Slop Standard)
- **Zero emoji clutter**: Technical status badges (`VERIFIED TELEMETRY`, `FAVORABLE · >MDC95`, `DEMO FIXTURE`) replace decorative icons.
- **Swiss typographic hierarchy**: Inter Regular/SemiBold/Bold with tabular numerals and kinetic mask reveals.
- **Restrained palettes**: Two studio-calibrated themes (`obsidian` dark broadcast and `chalk` archival editorial print).
- **Organic finish**: Subtle procedural monochrome film grain eliminates flat plastic digital gradients.
- **Understated studio sound**: Optional synthesized low-level ambient bed + frame-accurate subtle transition ticks (toggle off with `--no-audio`).
