"""RGB565 framebuffer drawing for the Oz64 ST7796 display.

The panel is exposed as ``/dev/fb0`` at 320x480, 16 bits per pixel.  Drawing is
done into a ``Canvas`` first and only the changed rectangles are copied to the
framebuffer.  That matters here: the fbtft driver pushes the rows covered by
dirty framebuffer pages over a 4 MHz SPI bus, so avoiding a full-screen copy
every second keeps the clock update fast and flicker-free.
"""

from __future__ import annotations

import math
import mmap
import os
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from .font import (
    GLYPH_HEIGHT,
    GLYPH_WIDTH,
    GLYPH_SPACING,
    _render_mask,
    font_extra_pixels,
    glyph,
    glyph_advance,
    normalize_font,
    text_width,
)


class DisplayError(RuntimeError):
    """Raised when the framebuffer cannot be used."""


def rgb565(red: int, green: int, blue: int) -> int:
    """Pack 8-bit RGB components into a little-endian RGB565 value."""
    return ((red & 0xF8) << 8) | ((green & 0xFC) << 3) | (blue >> 3)


def swap_red_blue(color: int) -> int:
    """Swap the red and blue channels of a logical RGB565 pixel."""
    return ((color & 0x1F) << 11) | (color & 0x07E0) | (color >> 11)


def panel_color(red: int, green: int, blue: int) -> int:
    """Pack a logical RGB color for the panel's BGR channel order.

    The swap happens once when a color constant is defined rather than for
    every pixel during each framebuffer copy.
    """
    return swap_red_blue(rgb565(red, green, blue))


Rect = tuple[int, int, int, int]


def _intersects(a: Rect, b: Rect, margin: int = 1) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (
        ax + aw + margin < bx
        or bx + bw + margin < ax
        or ay + ah + margin < by
        or by + bh + margin < ay
    )


def _union(a: Rect, b: Rect) -> Rect:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    left = min(ax, bx)
    top = min(ay, by)
    right = max(ax + aw, bx + bw)
    bottom = max(ay + ah, by + bh)
    return (left, top, right - left, bottom - top)


def _merge_rects(rects: Iterable[Rect]) -> list[Rect]:
    merged: list[Rect] = []
    for rect in rects:
        if rect[2] <= 0 or rect[3] <= 0:
            continue
        for index, existing in enumerate(merged):
            if _intersects(rect, existing):
                merged[index] = _union(existing, rect)
                break
        else:
            merged.append(rect)

    # A union can grow into a rectangle that was previously separate.
    changed = True
    while changed:
        changed = False
        compact: list[Rect] = []
        for rect in merged:
            for index, existing in enumerate(compact):
                if _intersects(rect, existing):
                    compact[index] = _union(existing, rect)
                    changed = True
                    break
            else:
                compact.append(rect)
        merged = compact
    return merged


class Canvas:
    """An independent RGB565 drawing surface."""

    def __init__(self, width: int, height: int, background: int = 0):
        if width <= 0 or height <= 0:
            raise ValueError("Canvas dimensions must be positive")
        self.width = width
        self.height = height
        self.stride = width * 2
        self.pixels = bytearray(self.stride * height)
        self._dirty: list[Rect] = []
        self.clear(background)

    def _mark_dirty(self, x: int, y: int, width: int, height: int) -> None:
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(self.width, x + width)
        y1 = min(self.height, y + height)
        if x1 > x0 and y1 > y0:
            self._dirty.append((x0, y0, x1 - x0, y1 - y0))

    def clear(self, color: int = 0) -> None:
        """Fill the whole canvas and mark it for a full refresh."""
        pixel = struct.pack("<H", color)
        self.pixels[:] = pixel * (self.width * self.height)
        self._dirty = [(0, 0, self.width, self.height)]

    def fill_rect(self, x: int, y: int, width: int, height: int, color: int) -> None:
        """Fill a rectangle, marking only pixels that actually change."""
        if width <= 0 or height <= 0:
            return

        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(self.width, x + width)
        y1 = min(self.height, y + height)
        if x1 <= x0 or y1 <= y0:
            return

        row = struct.pack("<H", color) * (x1 - x0)
        row_length = len(row)
        changed = False
        for yy in range(y0, y1):
            start = yy * self.stride + x0 * 2
            if self.pixels[start : start + row_length] != row:
                self.pixels[start : start + row_length] = row
                changed = True

        if changed:
            self._mark_dirty(x0, y0, x1 - x0, y1 - y0)

    def set_pixel(self, x: int, y: int, color: int) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            offset = y * self.stride + x * 2
            packed = struct.pack("<H", color)
            if self.pixels[offset : offset + 2] != packed:
                self.pixels[offset : offset + 2] = packed
                self._mark_dirty(x, y, 1, 1)

    def get_pixel(self, x: int, y: int) -> int | None:
        if 0 <= x < self.width and 0 <= y < self.height:
            return struct.unpack_from("<H", self.pixels, y * self.stride + x * 2)[0]
        return None

    def fill_circle(self, center_x: int, center_y: int, radius: int, color: int) -> None:
        if radius <= 0:
            return
        radius_squared = radius * radius
        for dy in range(-radius, radius + 1):
            dx = math.isqrt(radius_squared - dy * dy)
            self.fill_rect(center_x - dx, center_y + dy, 2 * dx + 1, 1, color)

    def draw_text(
        self,
        x: int,
        y: int,
        text: str,
        scale: int,
        color: int,
        font: str = "classic",
    ) -> None:
        """Draw text with the built-in 5x7 bitmap font."""
        if scale <= 0:
            raise ValueError("Text scale must be positive")
        style = normalize_font(font)
        mask = _render_mask(text, scale, style)
        if mask is not None:
            width, height, pixels = mask
            packed = struct.pack("<H", color)
            changed = False
            for row_index in range(height):
                yy = y + row_index
                if yy < 0 or yy >= self.height:
                    continue
                source = row_index * width
                column = max(0, -x)
                limit = min(width, self.width - x)
                while column < limit:
                    while (
                        column < limit
                        and pixels[source + column] < 96
                    ):
                        column += 1
                    run_start = column
                    while (
                        column < limit
                        and pixels[source + column] >= 96
                    ):
                        column += 1
                    if column > run_start:
                        start = (
                            yy * self.stride + (x + run_start) * 2
                        )
                        end = yy * self.stride + (x + column) * 2
                        replacement = packed * (column - run_start)
                        if self.pixels[start:end] != replacement:
                            self.pixels[start:end] = replacement
                            changed = True
            if changed:
                self._mark_dirty(x, y, width, height)
            return
        extra = font_extra_pixels(style)
        advance = glyph_advance(style, scale)
        cursor = x
        for character in text:
            rows = glyph(character)
            for row_index, row in enumerate(rows):
                for column_index, bit in enumerate(row):
                    if bit == "1":
                        self.fill_rect(
                            cursor + column_index * scale,
                            y + row_index * scale,
                            scale,
                            scale,
                            color,
                        )
                        if extra:
                            self.fill_rect(
                                cursor + column_index * scale + scale,
                                y + row_index * scale,
                                1,
                                scale,
                                color,
                            )
            cursor += advance

    def draw_text_centered(
        self,
        y: int,
        text: str,
        scale: int,
        color: int,
        font: str = "classic",
    ) -> None:
        x = (self.width - text_width(text, scale, font)) // 2
        self.draw_text(x, y, text, scale, color, font=font)

    def dirty_regions(self) -> list[Rect]:
        """Return merged, clipped regions changed since the last refresh."""
        clipped: list[Rect] = []
        for x, y, width, height in self._dirty:
            x0 = max(0, x)
            y0 = max(0, y)
            x1 = min(self.width, x + width)
            y1 = min(self.height, y + height)
            if x1 > x0 and y1 > y0:
                clipped.append((x0, y0, x1 - x0, y1 - y0))
        return _merge_rects(clipped)

    def clear_dirty(self) -> None:
        self._dirty.clear()


def draw_seven_segment(
    canvas: Canvas,
    x: int,
    y: int,
    width: int,
    height: int,
    digit: int,
    on_color: int,
    off_color: int | None = None,
    thickness: int | None = None,
    gap: int = 3,
) -> None:
    """Draw one seven-segment digit.

    ``off_color`` draws the unlit segments in a dim colour, which gives the
    clock a proper LED-display look.  Pass ``None`` to leave them blank.
    """
    if digit not in SEGMENTS:
        raise ValueError("digit must be between 0 and 9")
    if width < 12 or height < 20:
        raise ValueError("digit box is too small")

    segment_thickness = thickness or max(4, min(width, height) // 8)
    segment_thickness = min(segment_thickness, width // 3, height // 5)
    mid_top = (height - segment_thickness) // 2
    upper_height = mid_top - segment_thickness - 2 * gap
    lower_height = height - mid_top - 2 * segment_thickness - 2 * gap
    horizontal_x = segment_thickness
    horizontal_width = width - 2 * segment_thickness
    right_x = width - segment_thickness

    segment_rects = {
        "a": (horizontal_x, 0, horizontal_width, segment_thickness),
        "b": (right_x, segment_thickness + gap, segment_thickness, upper_height),
        "c": (
            right_x,
            mid_top + segment_thickness + gap,
            segment_thickness,
            lower_height,
        ),
        "d": (horizontal_x, height - segment_thickness, horizontal_width, segment_thickness),
        "e": (
            0,
            mid_top + segment_thickness + gap,
            segment_thickness,
            lower_height,
        ),
        "f": (0, segment_thickness + gap, segment_thickness, upper_height),
        "g": (horizontal_x, mid_top, horizontal_width, segment_thickness),
    }

    lit = SEGMENTS[digit]
    for name, (dx, dy, dw, dh) in segment_rects.items():
        color = on_color if name in lit else off_color
        if color is not None:
            canvas.fill_rect(x + dx, y + dy, dw, dh, color)


SEGMENTS = {
    0: frozenset("abcdef"),
    1: frozenset("bc"),
    2: frozenset("abdeg"),
    3: frozenset("abcdg"),
    4: frozenset("bcfg"),
    5: frozenset("acdfg"),
    6: frozenset("acdefg"),
    7: frozenset("abc"),
    8: frozenset("abcdefg"),
    9: frozenset("abcdfg"),
}


@dataclass(frozen=True)
class FramebufferGeometry:
    width: int
    height: int
    stride: int
    bits_per_pixel: int

    def logical_size(self, rotation: int) -> tuple[int, int]:
        """Return the drawing size after rotating the panel."""
        if rotation in (90, 270):
            return self.height, self.width
        return self.width, self.height

    @classmethod
    def from_sysfs(cls, path: str | os.PathLike[str] = "/sys/class/graphics/fb0") -> "FramebufferGeometry":
        root = Path(path)
        try:
            virtual_size = (root / "virtual_size").read_text().strip()
            width_text, height_text = virtual_size.split(",")
            stride = int((root / "stride").read_text().strip())
            bits_per_pixel = int((root / "bits_per_pixel").read_text().strip())
        except (OSError, ValueError) as error:
            raise DisplayError(f"Could not read framebuffer geometry from {root}: {error}") from error

        width = int(width_text)
        height = int(height_text)
        minimum_stride = width * bits_per_pixel // 8
        if width <= 0 or height <= 0 or stride < minimum_stride:
            raise DisplayError(f"Invalid framebuffer geometry: {virtual_size}, stride={stride}")
        if bits_per_pixel != 16:
            raise DisplayError(
                f"Expected a 16-bit RGB565 framebuffer, found {bits_per_pixel} bpp"
            )
        return cls(width, height, stride, bits_per_pixel)


class FramebufferDevice:
    """Memory-mapped access to ``/dev/fb0``."""

    def __init__(
        self,
        path: str | os.PathLike[str] = "/dev/fb0",
        sysfs_path: str | os.PathLike[str] = "/sys/class/graphics/fb0",
        rotation: int = 0,
    ):
        if rotation not in (0, 90, 180, 270):
            raise DisplayError("Rotation must be 0, 90, 180, or 270 degrees")
        self.path = Path(path)
        self.rotation = rotation
        self.geometry = FramebufferGeometry.from_sysfs(sysfs_path)
        self.logical_width, self.logical_height = self.geometry.logical_size(rotation)
        self.size = self.geometry.stride * self.geometry.height
        try:
            self._file = open(self.path, "r+b", buffering=0)
        except OSError as error:
            raise DisplayError(f"Could not open {self.path}: {error}") from error

        try:
            self._mapping = mmap.mmap(
                self._file.fileno(),
                self.size,
                flags=mmap.MAP_SHARED,
                prot=mmap.PROT_READ | mmap.PROT_WRITE,
            )
        except (OSError, ValueError) as error:
            self._file.close()
            raise DisplayError(f"Could not map {self.path}: {error}") from error

    def _native_rect(self, rect: Rect) -> Rect:
        """Map a canvas rectangle into native panel coordinates."""
        x, y, width, height = rect
        if self.rotation == 90:
            return (y, self.geometry.height - (x + width), height, width)
        if self.rotation == 180:
            return (
                self.geometry.width - (x + width),
                self.geometry.height - (y + height),
                width,
                height,
            )
        if self.rotation == 270:
            return (self.geometry.width - (y + height), x, height, width)
        return rect

    def _canvas_pixel(self, native_x: int, native_y: int) -> tuple[int, int]:
        """Map a native panel pixel back to canvas coordinates."""
        if self.rotation == 90:
            return (self.geometry.height - 1 - native_y, native_x)
        if self.rotation == 180:
            return (
                self.geometry.width - 1 - native_x,
                self.geometry.height - 1 - native_y,
            )
        if self.rotation == 270:
            return (native_y, self.geometry.width - 1 - native_x)
        return (native_x, native_y)

    def _blit_rect(self, canvas: Canvas, rect: Rect) -> None:
        x, y, width, height = rect
        if self.rotation == 0:
            row_length = width * 2
            for row in range(y, y + height):
                source = row * canvas.stride + x * 2
                destination = row * self.geometry.stride + x * 2
                self._mapping[destination : destination + row_length] = canvas.pixels[
                    source : source + row_length
                ]
            return

        native_x, native_y, native_width, native_height = self._native_rect(rect)
        native_x = max(0, native_x)
        native_y = max(0, native_y)
        native_width = min(native_width, self.geometry.width - native_x)
        native_height = min(native_height, self.geometry.height - native_y)
        if native_width <= 0 or native_height <= 0:
            return

        # A rotated row is a strided slice through the canvas, so let the C
        # layer gather the pixels instead of looping over every one in Python.
        pixels = memoryview(canvas.pixels).cast("H")
        canvas_width = canvas.width
        canvas_height = canvas.height
        for row_index in range(native_height):
            native_row = native_y + row_index
            if self.rotation == 90:
                column = canvas_width - 1 - native_row
                start = column + native_x * canvas_width
                end = column + (native_x + native_width) * canvas_width
                row = pixels[start:end:canvas_width].tobytes()
            elif self.rotation == 180:
                canvas_row = canvas_height - 1 - native_row
                start = (
                    canvas_row * canvas_width
                    + canvas_width
                    - native_x
                    - native_width
                )
                end = canvas_row * canvas_width + canvas_width - native_x
                row = pixels[start:end][::-1].tobytes()
            else:  # 270
                column = native_row
                start = column + (canvas_height - native_x - native_width) * canvas_width
                end = column + (canvas_height - native_x) * canvas_width
                row = pixels[start:end:canvas_width][::-1].tobytes()
            destination = native_row * self.geometry.stride + native_x * 2
            self._mapping[destination : destination + len(row)] = row

    def present(self, canvas: Canvas) -> None:
        """Copy changed canvas regions to the display, applying rotation."""
        if canvas.width != self.logical_width or canvas.height != self.logical_height:
            raise DisplayError(
                "Canvas size does not match the rotated framebuffer: "
                f"{canvas.width}x{canvas.height} vs "
                f"{self.logical_width}x{self.logical_height}"
            )

        for rect in canvas.dirty_regions():
            self._blit_rect(canvas, rect)
        canvas.clear_dirty()

    def close(self) -> None:
        mapping = getattr(self, "_mapping", None)
        if mapping is not None:
            mapping.close()
            self._mapping = None
        file = getattr(self, "_file", None)
        if file is not None:
            file.close()
            self._file = None

    def __enter__(self) -> "FramebufferDevice":
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()
