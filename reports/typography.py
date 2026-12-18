"""Cross-platform editorial font resolution for charts, reports, and motion graphics."""
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'static'

_CANDIDATES = {
    'bold': (
        STATIC / 'Inter-Bold.otf',
        Path('/usr/share/fonts/opentype/inter/Inter-Bold.otf'),
        Path('/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf'),
        Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
        Path('C:/Windows/Fonts/segoeuib.ttf'),
        Path('C:/Windows/Fonts/arialbd.ttf'),
        Path('/System/Library/Fonts/Supplemental/Arial Bold.ttf'),
    ),
    'semibold': (
        Path('/usr/share/fonts/opentype/inter/Inter-SemiBold.otf'),
        STATIC / 'Inter-Bold.otf',
        Path('/usr/share/fonts/opentype/inter/Inter-Bold.otf'),
        Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
        Path('C:/Windows/Fonts/seguisb.ttf'),
        Path('C:/Windows/Fonts/arialbd.ttf'),
    ),
    'medium': (
        Path('/usr/share/fonts/opentype/inter/Inter-Medium.otf'),
        STATIC / 'Inter-Regular.otf',
        Path('/usr/share/fonts/opentype/inter/Inter-Regular.otf'),
        Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
        Path('C:/Windows/Fonts/segoeui.ttf'),
        Path('C:/Windows/Fonts/arial.ttf'),
    ),
    'regular': (
        STATIC / 'Inter-Regular.otf',
        Path('/usr/share/fonts/opentype/inter/Inter-Regular.otf'),
        Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
        Path('C:/Windows/Fonts/segoeui.ttf'),
        Path('C:/Windows/Fonts/arial.ttf'),
        Path('/System/Library/Fonts/Supplemental/Arial.ttf'),
    ),
}


@lru_cache(maxsize=64)
def font_path(weight: str = 'regular') -> str | None:
    """Return the first existing TrueType/OpenType font file path for the requested weight."""
    for candidate in _CANDIDATES.get(weight, _CANDIDATES['regular']):
        if candidate.is_file():
            return str(candidate)
    return None


@lru_cache(maxsize=128)
def load_font(size: int, weight: str = 'regular') -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load an anti-aliased editorial sans-serif font with safe fallback."""
    path = font_path(weight)
    if path is not None:
        try:
            return ImageFont.truetype(path, size=max(8, int(size)))
        except OSError:
            pass
    return ImageFont.load_default(size=max(8, int(size)))
