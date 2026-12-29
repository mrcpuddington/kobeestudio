"""Checks for preview-identical Silk Studio vector artwork."""

from __future__ import annotations

import logging
import re
import unittest

from kobeestudio.core.composition import (
    DocumentStyle,
    IconObject,
    Point,
    Padding,
    ShapeStyle,
    ShapeObject,
    TextObject,
    TypographyStyle,
)
from kobeestudio.core.pin_header import PinHeaderSpec
from kobeestudio.core.icon_catalog import BUILTIN_ICONS, render_builtin_icon
from kobeestudio.core.studio_artwork import (
    _knockout_tiles,
    _point_in_polygon,
    TextVectorizer,
    render_header_artwork,
    render_label_artwork,
    render_multipart_label_artwork,
    serialize_artwork,
)
from kobeestudio.core.text_geometry import TextGeometry


class StudioArtworkTests(unittest.TestCase):
    def test_multiline_alignment_moves_short_lines_in_plain_and_formatted_text(self):
        from kobeestudio.core.shape_geometry import polygon_bounds

        for formatted, text in ((False, "HH\nHHHHHH"), (True, "~{HH}\nHHHHHH")):
            for alignment in ("left", "center", "right"):
                with self.subTest(formatted=formatted, alignment=alignment):
                    vectors = self.vectorizer.render(
                        text, TypographyStyle(height_mm=1.2, line_spacing=2.0, alignment=alignment),
                        inline_format=formatted, lineover_style="Square",
                    )
                    # These separated lines have identical cap-height letters;
                    # compare their actual exported geometry, not UI settings.
                    top = [polygon for polygon in vectors.polygons if max(p.y for p in polygon) < 0]
                    bottom = [polygon for polygon in vectors.polygons if min(p.y for p in polygon) > 0]
                    self.assertTrue(top)
                    self.assertTrue(bottom)
                    low_top, high_top = polygon_bounds(top)
                    low_bottom, high_bottom = polygon_bounds(bottom)
                    if alignment == "left":
                        self.assertAlmostEqual(low_top.x, low_bottom.x, places=5)
                    elif alignment == "right":
                        self.assertAlmostEqual(high_top.x, high_bottom.x, places=5)
                    else:
                        self.assertAlmostEqual(low_top.x + high_top.x, low_bottom.x + high_bottom.x, places=5)

    def test_tab_and_flag_leave_room_for_their_own_step_or_notch(self):
        from itertools import product
        from kobeestudio.core.shape_geometry import inset_polygon, polygon_bounds, shape_contour

        padding = Padding(top=0.5, right=0.8, bottom=0.5, left=0.8)
        for shape, feature, filled, border, alignment, text, minimum in product(
            ("flag-left", "flag-right", "tab"), (0.0, 0.75, 4.0), (True, False), (0.15, 0.6),
            ("left", "center", "right"), ("I", "ONE\nTWO\nTHREE"), (0.0, 9.0),
        ):
            with self.subTest(shape=shape, feature=feature, filled=filled, border=border,
                              alignment=alignment, text=text, minimum=minimum):
                kind, _, direction = shape.partition("-")
                style = DocumentStyle(
                    typography=TypographyStyle(height_mm=1.2, alignment=alignment),
                    shape=ShapeStyle(
                        padding=padding, feature_size_mm=feature, border_thickness_mm=border,
                        direction=direction or "right", filled=filled, inverted=False,
                    ),
                )
                artwork = render_label_artwork(
                    self.vectorizer, text, style, "F.SilkS", shape=kind, minimum_height_mm=minimum,
                )
                outline = next(item for item in artwork.document.objects if isinstance(item, ShapeObject))
                contour = shape_contour(kind, outline.size, style.shape)
                letters = artwork.filled_polygons
                if filled:
                    letters = letters[1:]
                else:
                    contour = inset_polygon(contour, border)
                # The text and its padding must fit inside the visible edge.
                low, high = polygon_bounds(letters)
                left, right = low.x - padding.left + 0.001, high.x + padding.right - 0.001
                top, bottom = low.y - padding.top + 0.001, high.y + padding.bottom - 0.001
                for step in range(21):
                    y = top + (bottom - top) * step / 20
                    self.assertTrue(_point_in_polygon(Point(left, y), contour))
                    self.assertTrue(_point_in_polygon(Point(right, y), contour))
                    x = left + (right - left) * step / 20
                    self.assertTrue(_point_in_polygon(Point(x, top), contour))
                    self.assertTrue(_point_in_polygon(Point(x, bottom), contour))

    def test_shapes_grow_only_when_they_would_cut_the_text(self):
        from itertools import product
        from kobeestudio.core.shape_geometry import inset_polygon, render_shape, shape_contour

        ends = ("rounded", "chamfered", "point", "notch", "skew_forward", "skew_back")
        shapes = ("circle", "rounded_rectangle", "pill", "pointer", "chamfer", "hexagon")
        shapes += tuple("custom_ends:" + end for end in ends)
        texts = {"LABEL": 0.75, "ONE\nTWO\nTHREE": 2.0, "I\nI\nI": 2.0}
        for shape, filled, alignment, text in product(
            shapes, (True, False), ("left", "center", "right"), texts
        ):
            with self.subTest(shape=shape, filled=filled, alignment=alignment, text=text):
                kind, _, end = shape.partition(":")
                style = DocumentStyle(
                    typography=TypographyStyle(height_mm=1.2, alignment=alignment),
                    shape=ShapeStyle(
                        padding=Padding(top=0.5, right=0.8, bottom=0.5, left=0.8),
                        feature_size_mm=texts[text], corner_radius_mm=texts[text],
                        border_thickness_mm=0.2, filled=filled, inverted=False,
                        start_cap=end or "square", end_cap=end or "square",
                    ),
                )
                artwork = render_label_artwork(self.vectorizer, text, style, "F.SilkS", shape=kind)
                plain = render_label_artwork(self.vectorizer, text, style, "F.SilkS", shape=None)
                outline = next(item for item in artwork.document.objects if isinstance(item, ShapeObject))
                contour = shape_contour(kind, outline.size, style.shape)
                letters = artwork.filled_polygons[1:] if filled else artwork.filled_polygons
                if not filled:
                    contour = inset_polygon(contour, 0.2)
                for polygon in letters:
                    for index, start in enumerate(polygon):
                        end_point = polygon[(index + 1) % len(polygon)]
                        middle = Point((start.x + end_point.x) / 2, (start.y + end_point.y) / 2)
                        self.assertTrue(_point_in_polygon(start, contour))
                        self.assertTrue(_point_in_polygon(middle, contour))
                if text == "LABEL" and alignment == "center":
                    usual = render_shape(ShapeObject("shape", kind), style.shape, plain.document.size)
                    self.assertEqual(usual.outer_size, outline.size)

    def test_zero_padding_does_not_stretch_a_label(self):
        # Text resting exactly on the edge is not cut by it.
        for shape, filled in (("rectangle", False), ("chamfer", False), ("tab", False), ("rectangle", True)):
            with self.subTest(shape=shape, filled=filled):
                style = DocumentStyle(shape=ShapeStyle(
                    padding=Padding(), feature_size_mm=0.0, border_thickness_mm=0.6, filled=filled,
                ))
                text = "WIDE LABEL TEXT\nI"
                artwork = render_label_artwork(self.vectorizer, text, style, "F.SilkS", shape=shape)
                plain = render_label_artwork(self.vectorizer, text, style, "F.SilkS", shape=None)
                border = 0.0 if filled else 1.2
                self.assertAlmostEqual(plain.document.size.width + border, artwork.document.size.width)

    def test_large_header_uses_compact_simple_regions(self):
        spec = PinHeaderSpec(
            32, tuple("PIN{:02}".format(i) for i in range(1, 33)),
            opening_mode="continuous", opening_shape="rectangle",
            style=self.style(filled=True, inverted=True),
        )
        artwork = render_header_artwork(self.vectorizer, spec)
        # Thousands of footprint children reproduce the native position-edit
        # freeze. Keep the same complete overlay within a practical budget.
        self.assertLess(len(artwork.filled_polygons), 500)

    def test_compacted_regions_preserve_union_across_splits_and_joins(self):
        outer = (Point(0, 0), Point(10, 0), Point(10, 10), Point(0, 10))
        holes = (
            (Point(1, 1), Point(6, 1), Point(6, 5), Point(1, 5)),
            (Point(4, 3), Point(9, 3), Point(9, 8), Point(4, 8)),
            (Point(1, 6), Point(3, 7), Point(2, 9)),
        )
        regions = _knockout_tiles(outer, holes)
        for ix in range(40):
            for iy in range(40):
                point = Point((ix + 0.37) / 4, (iy + 0.29) / 4)
                expected = not any(_point_in_polygon(point, hole) for hole in holes)
                self.assertEqual(expected, any(_point_in_polygon(point, region) for region in regions), point)

    @classmethod
    def setUpClass(cls):
        cls.vectorizer = TextVectorizer(TextGeometry().buzzard)

    def style(self, filled=False, inverted=False):
        return DocumentStyle(
            typography=TypographyStyle(height_mm=1.0),
            shape=ShapeStyle(
                padding=Padding.symmetric(0.4, 0.3),
                border_thickness_mm=0.2 if not filled else 0.0,
                corner_radius_mm=0.5,
                feature_size_mm=0.6,
                filled=filled,
                inverted=inverted,
            ),
        )

    def test_plain_text_and_every_shape_render(self):
        plain = render_label_artwork(self.vectorizer, "GND", self.style(), "F.SilkS")
        self.assertGreater(len(plain.filled_polygons), 0)
        self.assertEqual((), plain.strokes)

        for shape in (
            "rectangle",
            "rounded_rectangle",
            "pill",
            "custom_ends",
            "custom_long_edges",
            "pointer",
            "flag",
            "tab",
            "chamfer",
            "hexagon",
        ):
            with self.subTest(shape=shape):
                artwork = render_label_artwork(self.vectorizer, "GND", self.style(), "F.SilkS", shape)
                self.assertGreater(len(artwork.filled_polygons), 0)
                self.assertEqual(1, len(artwork.strokes))

    def test_multipart_label_renders_each_section_as_one_footprint_document(self):
        artwork = render_multipart_label_artwork(
            self.vectorizer,
            ("PCB-0001-B01", "Rev A", "v1.0"),
            self.style(filled=True, inverted=True),
            "F.SilkS",
            start_cap="rounded",
            end_cap="square",
            separator="/",
            gap_mm=0.35,
            separator_depth_mm=0.8,
        )
        self.assertEqual(3, len([item for item in artwork.document.objects if item.kind == "shape"]))
        self.assertEqual("group", artwork.document.objects[-1].kind)
        self.assertGreater(len(artwork.filled_polygons), 3)
        section_heights = [
            item.size.height for item in artwork.document.objects if item.kind == "shape"
        ]
        self.assertEqual(1, len({round(height, 9) for height in section_heights}))

    def test_multipart_sections_have_independent_horizontal_padding(self):
        base = render_multipart_label_artwork(
            self.vectorizer, ("Start", "Middle", "End"), self.style(), "F.SilkS"
        )
        adjusted = render_multipart_label_artwork(
            self.vectorizer,
            ("Start", "Middle", "End"),
            self.style(),
            "F.SilkS",
            start_padding_left_mm=1.4,
            start_padding_right_mm=0.1,
            middle_padding_left_mm=0.8,
            middle_padding_right_mm=1.1,
            end_padding_left_mm=0.2,
            end_padding_right_mm=1.6,
        )
        base_sections = [item for item in base.document.objects if item.kind == "shape"]
        adjusted_sections = [item for item in adjusted.document.objects if item.kind == "shape"]
        self.assertNotEqual(base_sections[0].size.width, adjusted_sections[0].size.width)
        self.assertNotEqual(base_sections[1].size.width, adjusted_sections[1].size.width)
        self.assertNotEqual(base_sections[2].size.width, adjusted_sections[2].size.width)

    def test_blank_multipart_sections_render_as_editable_containers(self):
        artwork = render_multipart_label_artwork(
            self.vectorizer, ("", ""), self.style(filled=True, inverted=True), "F.SilkS"
        )
        sections = [item for item in artwork.document.objects if item.kind == "shape"]
        self.assertEqual(2, len(sections))
        self.assertTrue(all(item.size.width > 0 and item.size.height > 0 for item in sections))

    def test_text_vectors_are_reused_when_only_container_geometry_changes(self):
        typography = TypographyStyle(font_name="FreddySpark-Regular", height_mm=1.2)
        first = self.vectorizer.render("RADIUS", typography)
        second = self.vectorizer.render("RADIUS", typography)
        self.assertIs(first, second)

        changed_type = self.vectorizer.render(
            "RADIUS",
            TypographyStyle(font_name="FreddySpark-Regular", height_mm=1.3),
        )
        self.assertIsNot(first, changed_type)

    def test_embedded_svg_converter_does_not_log_live_preview_progress(self):
        self.assertGreaterEqual(
            logging.getLogger("svg2mod").getEffectiveLevel(), logging.ERROR
        )
        self.assertGreaterEqual(
            logging.getLogger("svg2mod-unfiltered").getEffectiveLevel(),
            logging.ERROR,
        )

    def test_text_vectors_reuse_outlines_across_font_height_changes(self):
        typography = TypographyStyle(font_name="FreddySpark-Regular", height_mm=1.2)
        first = self.vectorizer.render("ARRAY", typography)
        original_generate = self.vectorizer.buzzard.generate
        try:
            self.vectorizer.buzzard.generate = lambda text: self.fail(
                "font outlines should be reused for a height-only change"
            )
            resized = self.vectorizer.render(
                "ARRAY",
                TypographyStyle(font_name="FreddySpark-Regular", height_mm=1.8),
            )
        finally:
            self.vectorizer.buzzard.generate = original_generate

        self.assertEqual(len(first.polygons), len(resized.polygons))
        self.assertAlmostEqual(first.size.height * 1.5, resized.size.height, places=6)

    def test_main_text_can_be_underlined_as_exported_geometry(self):
        plain = render_label_artwork(
            self.vectorizer,
            "RESET",
            self.style(),
            "F.SilkS",
        )
        underlined = render_label_artwork(
            self.vectorizer,
            "RESET",
            self.style(),
            "F.SilkS",
            underline=True,
            underline_thickness_mm=0.15,
            underline_gap_mm=0.12,
        )
        underline = next(
            item for item in underlined.document.objects
            if isinstance(item, ShapeObject) and item.object_id == "text.underline"
        )
        text = next(
            item for item in underlined.document.objects
            if isinstance(item, TextObject) and item.object_id == "text.primary"
        )
        self.assertGreater(underline.position.y, text.position.y)
        self.assertAlmostEqual(0.15, underline.size.height)
        self.assertGreater(
            underlined.document.size.height,
            plain.document.size.height,
        )
        self.assertGreater(
            len(underlined.filled_polygons),
            len(plain.filled_polygons),
        )

    def test_underlined_text_is_a_knockout_inside_inverted_labels(self):
        artwork = render_label_artwork(
            self.vectorizer,
            "POWER",
            self.style(filled=True, inverted=True),
            "F.SilkS",
            "rounded_rectangle",
            underline=True,
        )
        underline = next(
            item for item in artwork.document.objects
            if isinstance(item, ShapeObject) and item.object_id == "text.underline"
        )
        self.assertFalse(
            any(
                _point_in_polygon(underline.position, polygon)
                for polygon in artwork.filled_polygons
            )
        )

    def test_requested_cap_height_and_padding_are_physical_millimetres(self):
        style = DocumentStyle(
            typography=TypographyStyle(font_name="FreddySpark-Regular", height_mm=2.0),
            shape=ShapeStyle(
                padding=Padding(top=0.3, right=0.4, bottom=0.3, left=0.4),
                border_thickness_mm=0.2,
                corner_radius_mm=0.5,
                filled=False,
            ),
        )
        vectors = self.vectorizer.render("H", style.typography)
        self.assertAlmostEqual(2.0, vectors.size.height, places=6)
        artwork = render_label_artwork(self.vectorizer, "H", style, "F.SilkS", "rounded_rectangle")
        # The outline sits outside the requested padding, rather than using
        # that padding as stroke clearance.
        self.assertAlmostEqual(vectors.size.width + 1.2, artwork.document.size.width, places=6)
        self.assertAlmostEqual(3.0, artwork.document.size.height, places=6)

    def test_icon_and_text_layout_supports_inline_stacked_and_icon_only(self):
        left = render_label_artwork(
            self.vectorizer,
            "GND",
            self.style(),
            "F.SilkS",
            "rounded_rectangle",
            icon_id="builtin.ground",
            icon_position="left",
            icon_height_mm=0.8,
            icon_gap_mm=0.25,
        )
        right = render_label_artwork(
            self.vectorizer,
            "GND",
            self.style(),
            "F.SilkS",
            "rounded_rectangle",
            icon_id="builtin.ground",
            icon_position="right",
            icon_height_mm=0.8,
            icon_gap_mm=0.25,
        )
        left_text = next(item for item in left.document.objects if isinstance(item, TextObject))
        left_icon = next(item for item in left.document.objects if isinstance(item, IconObject))
        right_text = next(item for item in right.document.objects if isinstance(item, TextObject))
        right_icon = next(item for item in right.document.objects if isinstance(item, IconObject))
        self.assertLess(left_icon.position.x, left_text.position.x)
        self.assertGreater(right_icon.position.x, right_text.position.x)
        self.assertAlmostEqual(left.document.size.width, right.document.size.width)

        above = render_label_artwork(
            self.vectorizer,
            "GND",
            self.style(),
            "F.SilkS",
            "rounded_rectangle",
            icon_id="builtin.ground",
            icon_position="above",
            icon_height_mm=0.8,
            icon_gap_mm=0.25,
        )
        below = render_label_artwork(
            self.vectorizer,
            "GND",
            self.style(),
            "F.SilkS",
            "rounded_rectangle",
            icon_id="builtin.ground",
            icon_position="below",
            icon_height_mm=0.8,
            icon_gap_mm=0.25,
        )
        above_text = next(item for item in above.document.objects if isinstance(item, TextObject))
        above_icon = next(item for item in above.document.objects if isinstance(item, IconObject))
        below_text = next(item for item in below.document.objects if isinstance(item, TextObject))
        below_icon = next(item for item in below.document.objects if isinstance(item, IconObject))
        self.assertLess(above_icon.position.y, above_text.position.y)
        self.assertGreater(below_icon.position.y, below_text.position.y)
        self.assertGreater(above.document.size.height, left.document.size.height)

        icon_only = render_label_artwork(
            self.vectorizer,
            "ignored",
            self.style(),
            "F.SilkS",
            "pill",
            icon_id="builtin.test_point",
            icon_position="only",
            icon_height_mm=1.2,
        )
        self.assertFalse(any(isinstance(item, TextObject) for item in icon_only.document.objects))
        self.assertEqual(1, len([item for item in icon_only.document.objects if isinstance(item, IconObject)]))

        bare_icon = render_label_artwork(
            self.vectorizer,
            "",
            self.style(),
            "F.SilkS",
            icon_id="builtin.lightning",
            icon_position="only",
            icon_height_mm=1.5,
        )
        self.assertFalse(any(item.kind == "shape" for item in bare_icon.document.objects))
        self.assertEqual((), bare_icon.strokes)
        self.assertGreater(len(bare_icon.filled_polygons), 0)

    def test_alignment_moves_the_measured_icon_and_text_as_one_assembly(self):
        minimum_width = 14.0
        for alignment in ("left", "center", "right"):
            with self.subTest(alignment=alignment):
                style = DocumentStyle(
                    typography=TypographyStyle(height_mm=1.0, alignment=alignment),
                    shape=ShapeStyle(
                        padding=Padding.symmetric(0.4, 0.3),
                        corner_radius_mm=0.2,
                        filled=True,
                        inverted=True,
                    ),
                )
                artwork = render_label_artwork(
                    self.vectorizer,
                    "WARNING",
                    style,
                    "F.SilkS",
                    "rounded_rectangle",
                    minimum_width_mm=minimum_width,
                    icon_id="builtin.warning",
                )
                text_object = next(
                    item for item in artwork.document.objects if isinstance(item, TextObject)
                )
                icon_object = next(
                    item for item in artwork.document.objects if isinstance(item, IconObject)
                )
                text = self.vectorizer.render("WARNING", style.typography)
                icon = render_builtin_icon("builtin.warning", 1.0)
                polygons = tuple(
                    tuple(Point(point.x + text_object.position.x, point.y) for point in polygon)
                    for polygon in text.polygons
                ) + tuple(
                    tuple(Point(point.x + icon_object.position.x, point.y) for point in polygon)
                    for polygon in icon.polygons
                )
                minimum = min(point.x for polygon in polygons for point in polygon)
                maximum = max(point.x for polygon in polygons for point in polygon)
                inner_left = -minimum_width / 2.0 + style.shape.padding.left
                inner_right = minimum_width / 2.0 - style.shape.padding.right
                if alignment == "left":
                    self.assertAlmostEqual(inner_left, minimum)
                elif alignment == "right":
                    self.assertAlmostEqual(inner_right, maximum)
                else:
                    self.assertAlmostEqual(0.0, (minimum + maximum) / 2.0)

    def test_icons_render_as_positive_and_inverted_fabrication_geometry(self):
        plain = render_label_artwork(
            self.vectorizer,
            "POWER",
            self.style(),
            "F.SilkS",
            icon_id="builtin.lightning",
        )
        inverted = render_label_artwork(
            self.vectorizer,
            "POWER",
            self.style(filled=True, inverted=True),
            "F.SilkS",
            "pill",
            icon_id="builtin.lightning",
        )
        self.assertGreater(len(plain.filled_polygons), 1)
        self.assertGreaterEqual(len(inverted.filled_polygons), 1)
        self.assertEqual((), inverted.strokes)
        self.assertTrue(any(isinstance(item, IconObject) for item in inverted.document.objects))

        for icon in BUILTIN_ICONS:
            with self.subTest(icon=icon.asset_id):
                artwork = render_label_artwork(
                    self.vectorizer,
                    "ICON",
                    self.style(filled=True, inverted=True),
                    "F.SilkS",
                    "pill",
                    icon_id=icon.asset_id,
                    icon_height_mm=1.0,
                )
                self.assertGreater(len(artwork.filled_polygons), 0)
                self.assertEqual((), artwork.strokes)

    def test_every_inverted_icon_stays_within_live_canvas_complexity_budget(self):
        for icon in BUILTIN_ICONS:
            with self.subTest(icon=icon.asset_id):
                artwork = render_label_artwork(
                    self.vectorizer,
                    "ICON",
                    self.style(filled=True, inverted=True),
                    "F.SilkS",
                    "pill",
                    icon_id=icon.asset_id,
                    icon_height_mm=1.0,
                )
                output = serialize_artwork(artwork, "encoded", "F.SilkS")
                self.assertLess(len(artwork.filled_polygons), 500)
                self.assertLess(len(output), 120000)

    def test_inverted_fill_combines_shape_and_text_as_knockouts(self):
        artwork = render_label_artwork(
            self.vectorizer,
            "GND",
            self.style(filled=True, inverted=True),
            "F.SilkS",
            "pill",
        )
        self.assertGreaterEqual(len(artwork.filled_polygons), 1)
        self.assertEqual((), artwork.strokes)
        self.assertGreater(sum(len(polygon) for polygon in artwork.filled_polygons), 100)

    def test_header_artwork_has_guides_but_does_not_export_them(self):
        spec = PinHeaderSpec(
            pin_count=4,
            pin_labels=("VCC", "GND", "SDA", "SCL"),
            pad_clearance_mm=6.0,
            shape="rounded_rectangle",
            style=self.style(),
        )
        artwork = render_header_artwork(self.vectorizer, spec)
        self.assertEqual(4, len(artwork.guides))
        output = serialize_artwork(artwork, "encoded", "F.SilkS")
        self.assertEqual(len(artwork.filled_polygons) + len(artwork.strokes), output.count("(fp_poly"))
        self.assertNotIn("pad-guide", output)

    def test_horizontal_header_rotates_every_label_with_the_pin_layout(self):
        spec = PinHeaderSpec(
            pin_count=3,
            pin_labels=("VCC", "GND", "SIGNAL"),
            orientation="horizontal",
            label_side="below",
            shape="rounded_rectangle",
            style=self.style(filled=True, inverted=True),
        )
        artwork = render_header_artwork(self.vectorizer, spec)
        labels = [item for item in artwork.document.objects if item.kind == "text"]
        self.assertEqual([90.0, 90.0, 90.0], [item.rotation_deg for item in labels])
        # Inverted blocks contain text and connector clearances in the same
        # knockout polygon while preview retains the plug envelope and one
        # alignment guide per pin.
        self.assertGreaterEqual(len(artwork.filled_polygons), 1)
        self.assertEqual(3, len(artwork.guides))

    def test_header_opening_can_be_none_continuous_or_individual(self):
        artworks = {}
        for opening_mode in ("none", "continuous", "individual"):
            spec = PinHeaderSpec(
                pin_count=3,
                pin_labels=("VCC", "GND", "SDA"),
                orientation="vertical",
                label_side="right",
                opening_mode=opening_mode,
                shape="custom_ends",
                style=self.style(filled=True, inverted=True),
            )
            artworks[opening_mode] = render_header_artwork(self.vectorizer, spec)
        signatures = {
            mode: tuple(tuple((round(point.x, 5), round(point.y, 5)) for point in polygon) for polygon in artwork.filled_polygons)
            for mode, artwork in artworks.items()
        }
        self.assertNotEqual(signatures["none"], signatures["continuous"])
        self.assertNotEqual(signatures["continuous"], signatures["individual"])

    def test_overlapping_knockouts_are_combined_instead_of_xor(self):
        outer = (
            Point(-2.0, -2.0),
            Point(2.0, -2.0),
            Point(2.0, 2.0),
            Point(-2.0, 2.0),
        )
        first = (
            Point(-1.0, -1.0),
            Point(0.5, -1.0),
            Point(0.5, 1.0),
            Point(-1.0, 1.0),
        )
        second = (
            Point(-0.5, -1.0),
            Point(1.0, -1.0),
            Point(1.0, 1.0),
            Point(-0.5, 1.0),
        )
        tiles = _knockout_tiles(outer, (first, second))
        self.assertFalse(any(_point_in_polygon(Point(0.0, 0.0), tile) for tile in tiles))
        self.assertFalse(any(_point_in_polygon(Point(0.75, 0.0), tile) for tile in tiles))
        self.assertTrue(any(_point_in_polygon(Point(1.5, 0.0), tile) for tile in tiles))

    def test_bottom_serialization_is_one_x_mirror(self):
        artwork = render_label_artwork(self.vectorizer, "R2D7", self.style(), "F.SilkS", "pointer")
        front = serialize_artwork(artwork, "encoded", "F.SilkS")
        bottom = serialize_artwork(artwork, "encoded", "B.SilkS")
        pattern = re.compile(r"\(xy (-?[0-9.]+) (-?[0-9.]+)\)")
        front_points = sorted((round(float(x), 6), round(float(y), 6)) for x, y in pattern.findall(front))
        bottom_points = sorted((round(float(x), 6), round(float(y), 6)) for x, y in pattern.findall(bottom))
        expected = sorted((round(-x, 6), y) for x, y in front_points)
        self.assertEqual(expected, bottom_points)
        self.assertIn('(layer "B.Cu")', bottom)
        self.assertIn('(layer "B.SilkS")', bottom)


if __name__ == "__main__":
    unittest.main()
