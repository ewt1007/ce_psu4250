import struct
import tempfile
import unittest
from pathlib import Path

from src.display import (
    Canvas,
    DisplayError,
    FramebufferDevice,
    FramebufferGeometry,
    draw_seven_segment,
    panel_color,
    rgb565,
    swap_red_blue,
)
from src.font import (
    FONT_TYPES,
    GLYPH_HEIGHT,
    GLYPH_WIDTH,
    glyph,
    text_width,
    truncate_text,
)

BLACK = rgb565(0, 0, 0)
WHITE = rgb565(255, 255, 255)
RED = rgb565(255, 0, 0)
GREEN = rgb565(0, 255, 0)
DIM = rgb565(20, 20, 20)


class CanvasTests(unittest.TestCase):
    def test_fill_and_read_pixels(self):
        canvas = Canvas(20, 10, BLACK)
        canvas.fill_rect(2, 3, 4, 2, RED)
        self.assertEqual(canvas.get_pixel(2, 3), RED)
        self.assertEqual(canvas.get_pixel(5, 4), RED)
        self.assertEqual(canvas.get_pixel(6, 4), BLACK)

    def test_fill_rect_clips_to_canvas(self):
        canvas = Canvas(10, 10, BLACK)
        canvas.fill_rect(-5, -5, 8, 8, GREEN)
        self.assertEqual(canvas.get_pixel(0, 0), GREEN)
        self.assertEqual(canvas.get_pixel(2, 2), GREEN)
        self.assertEqual(canvas.get_pixel(3, 3), BLACK)
        canvas.fill_rect(8, 8, 10, 10, RED)
        self.assertEqual(canvas.get_pixel(9, 9), RED)
        self.assertIsNone(canvas.get_pixel(10, 10))

    def test_dirty_regions_merge_and_clear(self):
        canvas = Canvas(20, 20, BLACK)
        canvas.clear_dirty()
        canvas.fill_rect(1, 1, 2, 2, RED)
        canvas.fill_rect(3, 1, 2, 2, RED)
        regions = canvas.dirty_regions()
        self.assertEqual(regions, [(1, 1, 4, 2)])
        canvas.clear_dirty()
        self.assertEqual(canvas.dirty_regions(), [])

    def test_only_changed_pixels_are_dirty(self):
        canvas = Canvas(20, 20, BLACK)
        canvas.clear_dirty()
        canvas.fill_rect(1, 1, 2, 2, RED)
        canvas.clear_dirty()
        canvas.fill_rect(1, 1, 2, 2, RED)
        self.assertEqual(canvas.dirty_regions(), [])
        canvas.fill_rect(1, 1, 2, 2, GREEN)
        self.assertEqual(canvas.dirty_regions(), [(1, 1, 2, 2)])

    def test_text_width_and_rendering(self):
        width1 = text_width("ABC", 1)
        width2 = text_width("ABC", 2)
        self.assertGreater(width1, 0)
        self.assertGreater(width2, width1)
        self.assertEqual(text_width("", 3), 0)

        canvas = Canvas(40, 20, BLACK)
        canvas.draw_text(2, 2, "A", 2, WHITE)
        pixels = struct.unpack_from(
            f"<{canvas.width * canvas.height}H", canvas.pixels
        )
        self.assertTrue(any(pixel == WHITE for pixel in pixels))

    def test_detailed_font_has_five_by_seven_glyphs(self):
        self.assertEqual(GLYPH_WIDTH, 5)
        self.assertEqual(GLYPH_HEIGHT, 7)
        for character in ("A", "M", "Z", "0", "9", ":", "&"):
            rows = glyph(character)
            self.assertEqual(len(rows), 7)
            self.assertTrue(all(len(row) == 5 for row in rows))
        self.assertNotEqual(glyph("&"), glyph("?"))

    def test_truncate_text_fits_and_ends_with_a_period(self):
        text = "ROBOTICS FOR EVERYONE"
        truncated = truncate_text(text, 210, 2)
        self.assertTrue(truncated.endswith("."))
        self.assertLessEqual(text_width(truncated, 2), 210)
        self.assertNotEqual(truncated, text)

    def test_truncate_text_leaves_short_text_unchanged(self):
        self.assertEqual(truncate_text("CLASS", 200, 2), "CLASS")

    def test_truncate_text_removes_a_space_before_the_period(self):
        truncated = truncate_text("ROBOTICS FOR EVERYONE", 190, 2)
        self.assertFalse(truncated[:-1].endswith(" "))
        self.assertTrue(truncated.endswith("."))

    def test_centered_text_stays_inside_canvas(self):
        canvas = Canvas(100, 20, BLACK)
        canvas.draw_text_centered(2, "TEST", 2, WHITE)
        pixels = struct.unpack_from(f"<{canvas.width * canvas.height}H", canvas.pixels)
        self.assertTrue(any(pixel == WHITE for pixel in pixels))

    def test_font_types_render_actual_fonts(self):
        widths = {font: text_width("ABC", 2, font) for font in FONT_TYPES}
        self.assertTrue(all(width > 0 for width in widths.values()))
        for font in FONT_TYPES:
            canvas = Canvas(80, 20, BLACK)
            canvas.draw_text(2, 2, "A", 2, WHITE, font=font)
            pixels = struct.unpack_from(
                f"<{canvas.width * canvas.height}H", canvas.pixels
            )
            self.assertTrue(any(pixel == WHITE for pixel in pixels))

    def test_swap_red_blue_channels(self):
        self.assertEqual(swap_red_blue(RED), rgb565(0, 0, 255))
        self.assertEqual(swap_red_blue(rgb565(0, 255, 0)), rgb565(0, 255, 0))

    def test_panel_color_swaps_red_and_blue_once(self):
        self.assertEqual(panel_color(255, 0, 0), rgb565(0, 0, 255))
        self.assertEqual(panel_color(0, 0, 255), rgb565(255, 0, 0))
        self.assertEqual(panel_color(0, 255, 0), rgb565(0, 255, 0))

    def test_seven_segment_digits(self):
        canvas = Canvas(80, 160, BLACK)
        draw_seven_segment(canvas, 8, 8, 64, 136, 1, WHITE, DIM, thickness=10)
        self.assertEqual(canvas.get_pixel(10, 30), DIM)  # upper-left is off
        self.assertEqual(canvas.get_pixel(70, 30), WHITE)  # upper-right is on
        self.assertEqual(canvas.get_pixel(40, 75), DIM)  # middle is off

        draw_seven_segment(canvas, 8, 8, 64, 136, 8, WHITE, DIM, thickness=10)
        self.assertEqual(canvas.get_pixel(10, 30), WHITE)  # upper-left is on
        self.assertEqual(canvas.get_pixel(40, 75), WHITE)  # middle is on

    def test_seven_segment_rejects_bad_digit(self):
        canvas = Canvas(80, 160, BLACK)
        with self.assertRaises(ValueError):
            draw_seven_segment(canvas, 8, 8, 64, 136, 10, WHITE)


class FramebufferTests(unittest.TestCase):
    def _make_sysfs(self, root: Path, width=320, height=480, stride=640, bpp=16):
        root.mkdir(parents=True, exist_ok=True)
        (root / "virtual_size").write_text(f"{width},{height}\n")
        (root / "stride").write_text(f"{stride}\n")
        (root / "bits_per_pixel").write_text(f"{bpp}\n")

    def test_geometry_from_sysfs(self):
        with tempfile.TemporaryDirectory() as directory:
            sysfs = Path(directory)
            self._make_sysfs(sysfs)
            geometry = FramebufferGeometry.from_sysfs(sysfs)
            self.assertEqual(geometry.width, 320)
            self.assertEqual(geometry.height, 480)
            self.assertEqual(geometry.stride, 640)
            self.assertEqual(geometry.bits_per_pixel, 16)

    def test_geometry_rejects_non_rgb565(self):
        with tempfile.TemporaryDirectory() as directory:
            sysfs = Path(directory)
            self._make_sysfs(sysfs, bpp=32, stride=1280)
            with self.assertRaises(DisplayError):
                FramebufferGeometry.from_sysfs(sysfs)

    def test_logical_size_swaps_for_landscape_rotation(self):
        geometry = FramebufferGeometry(320, 480, 640, 16)
        self.assertEqual(geometry.logical_size(0), (320, 480))
        self.assertEqual(geometry.logical_size(90), (480, 320))
        self.assertEqual(geometry.logical_size(180), (320, 480))
        self.assertEqual(geometry.logical_size(270), (480, 320))

    def test_present_copies_changed_region(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sysfs = root / "sysfs"
            self._make_sysfs(sysfs)
            fb_path = root / "fb0"
            with fb_path.open("wb") as framebuffer:
                framebuffer.truncate(640 * 480)

            canvas = Canvas(320, 480, BLACK)
            canvas.fill_rect(10, 20, 4, 3, RED)

            device = FramebufferDevice(fb_path, sysfs)
            try:
                device.present(canvas)
            finally:
                device.close()

            data = fb_path.read_bytes()
            offset = 20 * 640 + 10 * 2
            self.assertEqual(struct.unpack_from("<H", data, offset)[0], RED)
            self.assertEqual(struct.unpack_from("<H", data, 0)[0], BLACK)

    def test_present_rotates_landscape_canvas(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sysfs = root / "sysfs"
            self._make_sysfs(sysfs)
            fb_path = root / "fb0"
            with fb_path.open("wb") as framebuffer:
                framebuffer.truncate(640 * 480)

            canvas = Canvas(480, 320, BLACK)
            canvas.fill_rect(10, 20, 4, 3, RED)

            device = FramebufferDevice(fb_path, sysfs, rotation=90)
            try:
                self.assertEqual((device.logical_width, device.logical_height), (480, 320))
                device.present(canvas)
            finally:
                device.close()

            data = fb_path.read_bytes()
            # Canvas (10..13, 20..22) maps to native (20..22, 466..469).
            red_offset = 466 * 640 + 20 * 2
            self.assertEqual(struct.unpack_from("<H", data, red_offset)[0], RED)
            self.assertEqual(struct.unpack_from("<H", data, 0)[0], BLACK)

    def test_present_rotates_the_other_way(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sysfs = root / "sysfs"
            self._make_sysfs(sysfs)
            fb_path = root / "fb0"
            with fb_path.open("wb") as framebuffer:
                framebuffer.truncate(640 * 480)

            canvas = Canvas(480, 320, BLACK)
            canvas.fill_rect(10, 20, 4, 3, RED)

            device = FramebufferDevice(fb_path, sysfs, rotation=270)
            try:
                device.present(canvas)
            finally:
                device.close()

            data = fb_path.read_bytes()
            # Canvas (10..13, 20..22) maps to native (297..299, 10..13).
            red_offset = 10 * 640 + 297 * 2
            self.assertEqual(struct.unpack_from("<H", data, red_offset)[0], RED)
            self.assertEqual(struct.unpack_from("<H", data, 0)[0], BLACK)


if __name__ == "__main__":
    unittest.main()
