"""A detailed 5x7 bitmap font for the framebuffer clock.

The font contains the characters the clock screens need.  Each glyph is seven
rows of five bits; a one means the pixel is on.  Compared with a 3x5 font, the
extra rows and columns give letters and digits readable shapes when the text is
scaled up for larger displays.  Keeping the font in source avoids a dependency
on system fonts or Pillow on the board.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:  # pragma: no cover - Pillow is optional off the clock
    Image = ImageDraw = ImageFont = None

GLYPH_WIDTH = 5
GLYPH_HEIGHT = 7
GLYPH_SPACING = 1
FONT_TYPES = (
    "dejavu_sans",
    "dejavu_serif",
    "dejavu_mono",
    "dejavu_bold",
)
FONT_LABELS = {
    "dejavu_sans": "DejaVu Sans",
    "dejavu_serif": "DejaVu Serif",
    "dejavu_mono": "DejaVu Sans Mono",
    "dejavu_bold": "DejaVu Sans Bold",
}
_LEGACY_FONTS = {
    "classic": "dejavu_sans",
    "compact": "dejavu_mono",
    "wide": "dejavu_serif",
    "bold": "dejavu_bold",
}
_FONT_PATHS = {
    "dejavu_sans": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ),
    "dejavu_serif": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
    ),
    "dejavu_mono": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/System/Library/Fonts/Supplemental/Courier New.ttf",
    ),
    "dejavu_bold": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ),
}


def normalize_font(value: object) -> str:
    """Return a known font name, falling back to DejaVu Sans."""
    try:
        return validate_font(value)
    except ValueError:
        return FONT_TYPES[0]


def validate_font(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Font must be one of: " + ", ".join(FONT_TYPES))
    name = value.strip().lower()
    name = _LEGACY_FONTS.get(name, name)
    if name not in FONT_TYPES:
        raise ValueError("Font must be one of: " + ", ".join(FONT_TYPES))
    return name


def font_gap_units(font: str = "dejavu_sans") -> int:
    return GLYPH_SPACING


def font_extra_pixels(font: str = "dejavu_sans") -> int:
    return 0


def glyph_width(font: str = "dejavu_sans", scale: int = 1) -> int:
    return GLYPH_WIDTH * scale


def glyph_advance(font: str = "dejavu_sans", scale: int = 1) -> int:
    return (GLYPH_WIDTH + GLYPH_SPACING) * scale


def _pixel_size(scale: int) -> int:
    # Keep the visible capital height close to the old 7*scale bitmap glyphs.
    return max(6, int(round(scale * 9.5)))


@lru_cache(maxsize=64)
def _truetype_font(font: str, scale: int):
    if ImageFont is None:
        return None
    style = normalize_font(font)
    size = _pixel_size(scale)
    for candidate in _FONT_PATHS.get(style, ()):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except Exception:
                continue
    return None


@lru_cache(maxsize=512)
def _render_mask(text: str, scale: int, font: str) -> Optional[tuple[int, int, bytes]]:
    pil_font = _truetype_font(font, scale)
    if pil_font is None or not text:
        return None
    try:
        bbox = pil_font.getbbox(text)
        width = max(1, bbox[2] - bbox[0])
        height = max(1, bbox[3] - bbox[1])
        image = Image.new("L", (width, height), 0)
        draw = ImageDraw.Draw(image)
        draw.text((-bbox[0], -bbox[1]), text, font=pil_font, fill=255)
        return width, height, image.tobytes()
    except Exception:
        return None


@lru_cache(maxsize=256)
def _ttf_width(text: str, scale: int, font: str) -> int:
    mask = _render_mask(text, scale, font)
    if mask is None:
        return 0
    return mask[0]


@lru_cache(maxsize=128)
def _ttf_height(scale: int, font: str) -> int:
    mask = _render_mask("Ag", scale, font)
    if mask is None:
        return GLYPH_HEIGHT * scale
    return max(GLYPH_HEIGHT * scale, mask[1])

GLYPHS = {
    " ": (
        "00000",
        "00000",
        "00000",
        "00000",
        "00000",
        "00000",
        "00000",
    ),
    "A": (
        "01110",
        "10001",
        "10001",
        "11111",
        "10001",
        "10001",
        "10001",
    ),
    "B": (
        "11110",
        "10001",
        "10001",
        "11110",
        "10001",
        "10001",
        "11110",
    ),
    "C": (
        "01110",
        "10001",
        "10000",
        "10000",
        "10000",
        "10001",
        "01110",
    ),
    "D": (
        "11110",
        "10001",
        "10001",
        "10001",
        "10001",
        "10001",
        "11110",
    ),
    "E": (
        "11111",
        "10000",
        "10000",
        "11110",
        "10000",
        "10000",
        "11111",
    ),
    "F": (
        "11111",
        "10000",
        "10000",
        "11110",
        "10000",
        "10000",
        "10000",
    ),
    "G": (
        "01110",
        "10001",
        "10000",
        "10111",
        "10001",
        "10001",
        "01111",
    ),
    "H": (
        "10001",
        "10001",
        "10001",
        "11111",
        "10001",
        "10001",
        "10001",
    ),
    "I": (
        "11111",
        "00100",
        "00100",
        "00100",
        "00100",
        "00100",
        "11111",
    ),
    "J": (
        "00111",
        "00010",
        "00010",
        "00010",
        "00010",
        "10010",
        "01100",
    ),
    "K": (
        "10001",
        "10010",
        "10100",
        "11000",
        "10100",
        "10010",
        "10001",
    ),
    "L": (
        "10000",
        "10000",
        "10000",
        "10000",
        "10000",
        "10000",
        "11111",
    ),
    "M": (
        "10001",
        "11011",
        "10101",
        "10101",
        "10001",
        "10001",
        "10001",
    ),
    "N": (
        "10001",
        "11001",
        "10101",
        "10011",
        "10001",
        "10001",
        "10001",
    ),
    "O": (
        "01110",
        "10001",
        "10001",
        "10001",
        "10001",
        "10001",
        "01110",
    ),
    "P": (
        "11110",
        "10001",
        "10001",
        "11110",
        "10000",
        "10000",
        "10000",
    ),
    "Q": (
        "01110",
        "10001",
        "10001",
        "10001",
        "10101",
        "10010",
        "01101",
    ),
    "R": (
        "11110",
        "10001",
        "10001",
        "11110",
        "10100",
        "10010",
        "10001",
    ),
    "S": (
        "01111",
        "10000",
        "10000",
        "01110",
        "00001",
        "00001",
        "11110",
    ),
    "T": (
        "11111",
        "00100",
        "00100",
        "00100",
        "00100",
        "00100",
        "00100",
    ),
    "U": (
        "10001",
        "10001",
        "10001",
        "10001",
        "10001",
        "10001",
        "01110",
    ),
    "V": (
        "10001",
        "10001",
        "10001",
        "10001",
        "10001",
        "01010",
        "00100",
    ),
    "W": (
        "10001",
        "10001",
        "10001",
        "10101",
        "10101",
        "10101",
        "01010",
    ),
    "X": (
        "10001",
        "10001",
        "01010",
        "00100",
        "01010",
        "10001",
        "10001",
    ),
    "Y": (
        "10001",
        "10001",
        "01010",
        "00100",
        "00100",
        "00100",
        "00100",
    ),
    "Z": (
        "11111",
        "00001",
        "00010",
        "00100",
        "01000",
        "10000",
        "11111",
    ),
    "0": (
        "01110",
        "10001",
        "10011",
        "10101",
        "11001",
        "10001",
        "01110",
    ),
    "1": (
        "00100",
        "01100",
        "00100",
        "00100",
        "00100",
        "00100",
        "01110",
    ),
    "2": (
        "01110",
        "10001",
        "00001",
        "00010",
        "00100",
        "01000",
        "11111",
    ),
    "3": (
        "11111",
        "00010",
        "00100",
        "00010",
        "00001",
        "10001",
        "01110",
    ),
    "4": (
        "00010",
        "00110",
        "01010",
        "10010",
        "11111",
        "00010",
        "00010",
    ),
    "5": (
        "11111",
        "10000",
        "11110",
        "00001",
        "00001",
        "10001",
        "01110",
    ),
    "6": (
        "00110",
        "01000",
        "10000",
        "11110",
        "10001",
        "10001",
        "01110",
    ),
    "7": (
        "11111",
        "00001",
        "00010",
        "00100",
        "01000",
        "01000",
        "01000",
    ),
    "8": (
        "01110",
        "10001",
        "10001",
        "01110",
        "10001",
        "10001",
        "01110",
    ),
    "9": (
        "01110",
        "10001",
        "10001",
        "01111",
        "00001",
        "00010",
        "01100",
    ),
    ":": (
        "00000",
        "00100",
        "00100",
        "00000",
        "00100",
        "00100",
        "00000",
    ),
    "-": (
        "00000",
        "00000",
        "00000",
        "11111",
        "00000",
        "00000",
        "00000",
    ),
    ".": (
        "00000",
        "00000",
        "00000",
        "00000",
        "00000",
        "00100",
        "00100",
    ),
    "/": (
        "00001",
        "00001",
        "00010",
        "00100",
        "01000",
        "10000",
        "10000",
    ),
    "+": (
        "00000",
        "00100",
        "00100",
        "11111",
        "00100",
        "00100",
        "00000",
    ),
    ",": (
        "00000",
        "00000",
        "00000",
        "00000",
        "00100",
        "00100",
        "01000",
    ),
    "'": (
        "00100",
        "00100",
        "01000",
        "00000",
        "00000",
        "00000",
        "00000",
    ),
    "?": (
        "01110",
        "10001",
        "00001",
        "00010",
        "00100",
        "00000",
        "00100",
    ),
    "%": (
        "11001",
        "11010",
        "00100",
        "00100",
        "01000",
        "01011",
        "10011",
    ),
    "&": (
        "01100",
        "10010",
        "10010",
        "01100",
        "10101",
        "10010",
        "01101",
    ),
    "<": (
        "00001",
        "00010",
        "00100",
        "01000",
        "00100",
        "00010",
        "00001",
    ),
    ">": (
        "10000",
        "01000",
        "00100",
        "00010",
        "00100",
        "01000",
        "10000",
    ),
}


def glyph(character: str) -> tuple[str, str, str, str, str, str, str]:
    """Return the seven bitmap rows for a character."""
    return GLYPHS.get(character.upper(), GLYPHS["?"])


def text_width(text: str, scale: int = 1, font: str = "dejavu_sans") -> int:
    """Return the drawn width of text in pixels."""
    if not text:
        return 0
    width = _ttf_width(text, scale, normalize_font(font))
    if width:
        return width
    style = normalize_font(font)
    base = glyph_width(style, scale)
    return base + (len(text) - 1) * glyph_advance(style, scale)


def text_height(scale: int = 1, font: str = "dejavu_sans") -> int:
    """Return the drawn height of text in pixels."""
    return _ttf_height(scale, normalize_font(font))


def truncate_text(
    text: str, max_width: int, scale: int = 1, font: str = "dejavu_sans"
) -> str:
    """Cut ``text`` to fit, ending the visible part with a period."""
    if text_width(text, scale, font) <= max_width:
        return text

    suffix = "."
    if text_width(suffix, scale, font) > max_width:
        return ""
    low, high = 0, len(text)
    best = ""
    while low <= high:
        middle = (low + high) // 2
        candidate = text[:middle].rstrip() + suffix
        if text_width(candidate, scale, font) <= max_width:
            best = candidate
            low = middle + 1
        else:
            high = middle - 1
    return best
