"""A detailed 5x7 bitmap font for the framebuffer clock.

The font contains the characters the clock screens need.  Each glyph is seven
rows of five bits; a one means the pixel is on.  Compared with a 3x5 font, the
extra rows and columns give letters and digits readable shapes when the text is
scaled up for larger displays.  Keeping the font in source avoids a dependency
on system fonts or Pillow on the board.
"""

GLYPH_WIDTH = 5
GLYPH_HEIGHT = 7
GLYPH_SPACING = 1
FONT_TYPES = ("classic", "compact", "wide", "bold")
_FONT_STYLES = {
    "classic": (1, 0),
    "compact": (0, 0),
    "wide": (2, 0),
    "bold": (1, 1),
}


def normalize_font(value: object) -> str:
    """Return a known font style name, falling back to classic."""
    name = str(value).strip().lower() if value is not None else ""
    return name if name in _FONT_STYLES else "classic"


def validate_font(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Font must be one of: " + ", ".join(FONT_TYPES))
    name = value.strip().lower()
    if name not in _FONT_STYLES:
        raise ValueError("Font must be one of: " + ", ".join(FONT_TYPES))
    return name


def font_gap_units(font: str = "classic") -> int:
    return _FONT_STYLES[normalize_font(font)][0]


def font_extra_pixels(font: str = "classic") -> int:
    return _FONT_STYLES[normalize_font(font)][1]


def glyph_width(font: str = "classic", scale: int = 1) -> int:
    return GLYPH_WIDTH * scale + font_extra_pixels(font)


def glyph_advance(font: str = "classic", scale: int = 1) -> int:
    return glyph_width(font, scale) + font_gap_units(font) * scale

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


def text_width(text: str, scale: int = 1, font: str = "classic") -> int:
    """Return the drawn width of text in pixels."""
    if not text:
        return 0
    style = normalize_font(font)
    width = glyph_width(style, scale)
    return width + (len(text) - 1) * glyph_advance(style, scale)


def truncate_text(
    text: str, max_width: int, scale: int = 1, font: str = "classic"
) -> str:
    """Cut ``text`` to fit, ending the visible part with a period."""
    if text_width(text, scale, font) <= max_width:
        return text

    suffix = "."
    suffix_width = text_width(suffix, scale, font)
    if suffix_width > max_width:
        return ""

    available = max_width - suffix_width
    character_step = glyph_advance(font, scale)
    count = available // character_step
    count = max(0, min(len(text), count))
    return text[:count].rstrip() + suffix
