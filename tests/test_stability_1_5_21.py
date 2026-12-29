"""Regression tests for the 1.5.21 stability fixes."""

import contextlib
import importlib.util
import io
import math
import tempfile
import os
import zipfile
from unittest import mock
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import wx

from kobeestudio.core.composition import DocumentStyle, Padding, ShapeStyle, Size, TypographyStyle
from kobeestudio.core.outline_union import resolve_overlaps, resolve_text_outlines
from kobeestudio.core.pin_header import PIN1_MARKER_CLEARANCE_MM, PinHeaderSpec, layout_pin_header
from kobeestudio.core.shape_geometry import polygon_bounds
from kobeestudio.core.studio_artwork import TextVectorizer, render_header_artwork, render_label_artwork
from kobeestudio.core.text_geometry import TextGeometry


def _rect(x0, y0, x1, y1, hole=False):
    points = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return points[::-1] if hole else points


def _area(contours):
    return sum(
        a[0] * b[1] - b[0] * a[1]
        for contour in contours for a, b in zip(contour, contour[1:] + contour[:1])
    ) / 2.0


class OutlineUnionTests(unittest.TestCase):
    def test_clean_outlines_are_left_alone(self):
        self.assertIsNone(resolve_overlaps([_rect(0, 0, 6, 7), _rect(1, 1, 5, 6, hole=True)]))

    def test_bar_through_a_counter_keeps_all_its_ink(self):
        result = resolve_overlaps([_rect(0, 0, 6, 7), _rect(1.5, 1.5, 4.5, 5.5, hole=True), _rect(.5, 3, 5.5, 4)])
        self.assertAlmostEqual(33.0, _area(result), places=3)
        self.assertEqual(3, len(result))

    def test_shared_edges_duplicates_and_diagonals(self):
        self.assertAlmostEqual(8.0, _area(resolve_overlaps([_rect(0, 0, 2, 2), _rect(2, 0, 4, 2)])), places=3)
        self.assertAlmostEqual(4.0, _area(resolve_overlaps([_rect(0, 0, 2, 2), _rect(0, 0, 2, 2)])), places=3)
        diamond = [(2, -1), (5, 2), (2, 5), (-1, 2)]
        self.assertAlmostEqual(20.0, _area(resolve_overlaps([_rect(0, 0, 4, 4), diamond])), places=3)

    def test_counter_wound_neighbours_merge_instead_of_cancelling(self):
        result = resolve_text_outlines([[_rect(0, 0, 3, 3)], [_rect(2, 0, 5, 3, hole=True)]])
        self.assertEqual(1, len(result))
        self.assertAlmostEqual(15.0, abs(_area(result[0])), places=3)

    def test_rotated_strokes_match_the_analytic_union(self):
        for degrees in range(5, 90, 7):
            angle = math.radians(degrees)

            def turn(points):
                return [(x * math.cos(angle) - y * math.sin(angle), x * math.sin(angle) + y * math.cos(angle)) for x, y in points]

            with self.subTest(degrees=degrees):
                result = resolve_overlaps([turn(_rect(-5, -1, 5, 1)), turn(_rect(-1, -5, 1, 5))])
                self.assertAlmostEqual(36.0, _area(result), places=2)


class Pin1MarkerTests(unittest.TestCase):
    def test_marker_never_touches_the_pin1_label(self):
        base = DocumentStyle(typography=TypographyStyle(height_mm=1.2), shape=ShapeStyle(filled=True, inverted=True))
        for orientation, sides in (("vertical", ("left", "right")), ("horizontal", ("above", "below"))):
            for side in sides:
                for alignment in ("left", "center", "right"):
                    for width in (2.0, 3.7):
                        with self.subTest(side=side, alignment=alignment, width=width):
                            style = replace(base, typography=replace(base.typography, alignment=alignment))
                            layout = layout_pin_header(
                                PinHeaderSpec(2, ("A", "B"), orientation=orientation, label_side=side, style=style),
                                (Size(width, 1.2), Size(3.7, 1.2)),
                            )
                            low, high = polygon_bounds((layout.pin1_marker,))
                            label = layout.label_centres[0]
                            half = Size(width / 2, 0.6) if orientation == "vertical" else Size(0.6, width / 2)
                            gap = max(
                                low.x - (label.x + half.width), label.x - half.width - high.x,
                                low.y - (label.y + half.height), label.y - half.height - high.y,
                            )
                            self.assertGreaterEqual(gap, PIN1_MARKER_CLEARANCE_MM - 1e-9)
                            unmarked = layout_pin_header(
                                replace(layout.spec, pin1_marker=False), layout.label_sizes)
                            self.assertEqual(unmarked.rail, layout.rail)


@unittest.skipUnless(wx.GetApp(), "run tools/run_tests.py to initialize wx")
class UnsupportedCharacterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vectorizer = TextVectorizer(TextGeometry().buzzard)

    def test_missing_characters_are_named_not_dropped(self):
        style = TypographyStyle(font_name="FreddySpark-Regular", height_mm=1.2)
        for text in ("漢", "漢R1", "R1\n漢"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "no character for “漢”"):
                self.vectorizer.render(text, style)
        self.assertTrue(self.vectorizer.render("10Ω ±5%\tµ", style).polygons)

    def test_formatting_markers_are_not_reported_as_characters(self):
        style = TypographyStyle(font_name="FreddySpark-Regular", height_mm=1.2)
        self.assertTrue(self.vectorizer.render("~{RST} V^{2}", style, inline_format=True).polygons)


@unittest.skipUnless(wx.GetApp(), "run tools/run_tests.py to initialize wx")
class OutlineClearanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vectorizer = TextVectorizer(TextGeometry().buzzard)

    def style(self, border, alignment):
        return DocumentStyle(
            typography=TypographyStyle(
                font_name="FreddySpark-Regular", height_mm=1.2, alignment=alignment),
            shape=ShapeStyle(
                padding=Padding(top=0.5, right=0.8, bottom=0.5, left=0.8),
                filled=False, border_thickness_mm=border, corner_radius_mm=0.2),
        )

    def gaps(self, artwork):
        """Free space between the content and the border's inner edge."""
        stroke, = artwork.strokes
        low, high = polygon_bounds((stroke.points,))
        inner, outer = polygon_bounds(artwork.filled_polygons)
        half = stroke.width_mm / 2.0
        return (inner.x - low.x - half, high.x - outer.x - half,
                inner.y - low.y - half, high.y - outer.y - half)

    def test_label_keeps_its_padding_at_every_border_and_alignment(self):
        for shape in ("rectangle", "rounded_rectangle", "pill", "chamfer"):
            for alignment in ("left", "center", "right"):
                for border in (0.15, 0.6, 2.0):
                    with self.subTest(shape=shape, alignment=alignment, border=border):
                        gaps = self.gaps(render_label_artwork(
                            self.vectorizer, "ABC", self.style(border, alignment), "F.SilkS", shape=shape))
                        for expected, gap in zip((0.8, 0.8, 0.5, 0.5), gaps):
                            self.assertAlmostEqual(expected, gap, delta=0.02)

    def test_connector_border_grows_outward(self):
        for orientation, side in (("vertical", "left"), ("vertical", "right"),
                                  ("horizontal", "above"), ("horizontal", "below")):
            for alignment in ("left", "center", "right"):
                reference = None
                for border in (0.15, 0.6, 2.0):
                    with self.subTest(orientation=orientation, side=side,
                                      alignment=alignment, border=border):
                        gaps = self.gaps(render_header_artwork(self.vectorizer, PinHeaderSpec(
                            pin_count=3, pin_labels=("VCC", "GND", "SDA"), orientation=orientation,
                            label_side=side, pin1_marker=True, style=self.style(border, alignment))))
                        self.assertGreater(min(gaps), 0.0)
                        reference = reference or gaps
                        for expected, gap in zip(reference, gaps):
                            self.assertAlmostEqual(expected, gap, delta=0.02)


@unittest.skipUnless(wx.GetApp(), "run tools/run_tests.py to initialize wx")
class EditorPreviewTests(unittest.TestCase):
    def setUp(self):
        from kobeestudio.ui.editor_v2 import StudioEditorDialog

        self.data = tempfile.TemporaryDirectory(prefix="kobee-stability-")
        self.dialog = StudioEditorDialog(
            None, str(Path(self.data.name) / "config.json"), TextGeometry().buzzard, lambda *_: None)

    def tearDown(self):
        self.dialog._timer.Stop()
        self.dialog.Destroy()
        wx.Yield()
        self.data.cleanup()

    def test_opening_variables_is_quiet_and_clears_the_previous_tool(self):
        self.dialog._select_tool("Connector Overlay")
        self.dialog._regenerate_preview()
        self.assertTrue(self.dialog.polys)
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            self.dialog._select_tool("Variables")
            self.dialog._regenerate_preview()
        self.assertEqual("", output.getvalue())
        self.assertIsNone(self.dialog.artwork)
        self.assertFalse(self.dialog.polys)
        self.assertFalse(self.dialog.place_button.IsEnabled())
        self.assertIn("Enter template text", self.dialog.preview_error.GetLabel())

    def test_variables_accept_text_formatting(self):
        self.dialog._select_tool("Variables")
        controls = self.dialog.active_page.controls
        controls["inlineFormatTextbox"].SetValue(True)
        controls["VariableTemplateText"].ChangeValue("~{RST} V^{2}")
        self.dialog._regenerate_preview()
        self.assertIsNone(self.dialog.error)
        self.assertIsNotNone(self.dialog.artwork)

    def test_shortcut_places_with_either_control_key_but_never_syncs(self):
        def press(**modifiers):
            event = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
            event.SetKeyCode(wx.WXK_RETURN)
            for name, value in modifiers.items():
                getattr(event, name)(value)
            self.dialog._on_char_hook(event)

        with patch.object(self.dialog, "OnOkClick") as place:
            self.dialog._select_tool("Standard")
            press()
            place.assert_not_called()
            for modifier in ("SetControlDown", "SetRawControlDown", "SetShiftDown"):
                press(**{modifier: True})
            self.assertEqual(3, place.call_count)
            self.dialog._select_family("project_data")
            press(SetShiftDown=True)
            self.assertEqual(3, place.call_count)

    def test_unknown_and_empty_variables_are_named(self):
        self.dialog._select_tool("Variables")
        self.dialog._project_text_variables = {"BLANK": ""}
        self.dialog.active_page.controls["VariableTemplateText"].ChangeValue("A ${NOPE} ${BLANK}")
        self.dialog._regenerate_preview()
        warning = self.dialog.preview_error.GetLabel().replace("\n", " ")
        self.assertIn("Not found in this project: ${NOPE}.", warning)
        self.assertIn("Empty in this project: ${BLANK}.", warning)
        self.assertTrue(self.dialog.place_button.IsEnabled())

    def test_reopened_connector_keeps_a_height_its_pitch_allows(self):
        self.dialog._select_tool("Connector Overlay")
        page = self.dialog.active_page
        for pitch, custom in (("5.08 mm", 2.54), ("Custom", 7.5)):
            settings = dict(page.settings(), HeaderPitchChoice="2.54 mm", HeightCtrl=1.2)
            page.apply(settings)
            page.apply(dict(settings, HeaderPitchChoice=pitch, HeaderCustomPitchCtrl=custom, HeightCtrl=3.5))
            self.assertAlmostEqual(3.5, page._measurement_mm("HeightCtrl"), places=3)

    def test_guidance_wraps_inside_its_card(self):
        self.dialog._select_tool("Variables")
        page = self.dialog.active_page
        page._apply_scheduled_layout()
        for text in page.flow_texts:
            if text.IsShown() and text.GetParent().IsShown() and text.text:
                self.assertLessEqual(text.GetBestSize().width, text.GetParent().GetClientSize().width)

    def test_invalid_template_is_explained_without_a_traceback(self):
        self.dialog._select_tool("Variables")
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            self.dialog.active_page.controls["VariableTemplateText"].ChangeValue("${")
            self.dialog._regenerate_preview()
        self.assertEqual("", output.getvalue())
        self.assertIn("KiCad syntax", self.dialog.error)


@unittest.skipUnless(importlib.util.find_spec("kipy"), "kicad-python is not installed")
class FormattedTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vectorizer = TextVectorizer(TextGeometry().buzzard)
        cls.typography = TypographyStyle(font_name="UbuntuMono-B", height_mm=1.0)

    def test_formatting_keeps_brackets_and_slashes(self):
        for text in ("(NC)", "[NC]", "<NC>", "/CS/"):
            plain = self.vectorizer.render(text, self.typography)
            formatted = self.vectorizer.render(text, self.typography, inline_format=True)
            self.assertEqual(4, len(formatted.polygons), text)
            self.assertAlmostEqual(plain.size.width, formatted.size.width, places=3, msg=text)

    def test_rounded_overline_is_rounded_at_the_default_weight(self):
        square, rounded = (
            self.vectorizer.render("~{RST}", self.typography, inline_format=True, lineover_style=style)
            for style in ("Square", "Rounded")
        )
        self.assertGreater(rounded.size.width, square.size.width)
        self.assertGreater(sum(map(len, rounded.polygons)), sum(map(len, square.polygons)))


@unittest.skipUnless(wx.GetApp(), "run tools/run_tests.py to initialize wx")
class GraphicWindowTests(unittest.TestCase):
    def test_transform_handles_stay_inside_the_preview(self):
        from kobeestudio.core.composition import Point
        from kobeestudio.ui.editor_v2 import PreviewCanvas

        frame = wx.Frame(None)
        self.addCleanup(frame.Destroy)
        preview = PreviewCanvas(frame)
        for size in ((560, 280), (280, 110)):
            preview.SetSize(wx.Size(*size))
            artwork = [[Point(-4, -4), Point(4, -4), Point(4, 4), Point(-4, 4)]]
            preview.set_artwork(artwork, (), (), "F.SilkS")
            for degrees in (0, 45, 180):
                graphic = SimpleNamespace(size=Size(20, 20), position=Point(0, 0), rotation_deg=degrees)
                preview.set_transform_handler(graphic, lambda *_: None)
                width, height = preview.GetClientSize()
                for point in (*preview._transform_corners, preview._rotation_handle):
                    self.assertLessEqual(abs(point.x), width / 2)
                    self.assertLessEqual(abs(point.y), height / 2)
                self.assertEqual(1, len(preview._cache[0]))
                self.assertEqual(0, len(preview._cache[2]))

    def test_buttons_need_a_complete_click(self):
        from kobeestudio.ui.editor_v2 import KobeeAction

        frame = wx.Frame(None)
        self.addCleanup(frame.Destroy)
        calls = []
        button = KobeeAction(frame, "Whole board", lambda: calls.append(1))
        button.SetSize(wx.Size(120, 36))

        def send(kind, x, y):
            event = wx.MouseEvent(kind)
            event.SetPosition(wx.Point(x, y))
            button.GetEventHandler().ProcessEvent(event)
            wx.Yield()

        send(wx.wxEVT_LEFT_UP, 10, 10)     # left over from a closed message
        send(wx.wxEVT_LEFT_DOWN, 10, 10)
        send(wx.wxEVT_LEFT_UP, 10, 300)    # dragged off before release
        self.assertEqual([], calls)
        send(wx.wxEVT_LEFT_DOWN, 10, 10)
        send(wx.wxEVT_LEFT_UP, 10, 10)
        send(wx.wxEVT_LEFT_DCLICK, 10, 10)  # fast second press
        send(wx.wxEVT_LEFT_UP, 10, 10)
        self.assertEqual([1, 1], calls)

    def test_png_conversion_shows_its_whole_key(self):
        from kobeestudio.ui.settings_dialog import PngTraceDialog

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "dot.png"
            image = wx.Image(8, 8)
            image.SetRGB(wx.Rect(0, 0, 8, 8), 255, 255, 255)
            image.SaveFile(str(source), wx.BITMAP_TYPE_PNG)
            dialog = PngTraceDialog(None, source)
            try:
                # Where the lines wrap depends on the system font.
                legend = " ".join(dialog.legend.GetLabel().split())
                self.assertIn("dark source pixels.", legend)
                self.assertLessEqual(dialog.legend.GetBestSize().width, 390)
            finally:
                dialog.Destroy()


class UpdatePlacementTests(unittest.TestCase):
    def _placement(self, current):
        from kobeestudio.integration.ipc_artwork import IpcArtworkPlacement

        updated = []
        board = SimpleNamespace(
            get_items_by_id=lambda ids: [current] if current is not None else [],
            update_items=lambda item: updated.append(item) or [item],
            add_to_selection=lambda item: None,
        )
        session = SimpleNamespace(
            board=board, version=lambda: "10.0.5", begin_commit=lambda: object(),
            commit=lambda *_: None, discard=lambda *_: None)
        return IpcArtworkPlacement(session), updated

    @staticmethod
    def _footprint(x, y, degrees, identifier=None):
        from kipy.board_types import FootprintInstance
        from kipy.geometry import Angle, Vector2

        item = FootprintInstance()
        if identifier:
            item.proto.id.value = identifier
        item.position = Vector2.from_xy_mm(x, y)
        item.orientation = Angle.from_degrees(degrees)
        return item

    def test_update_keeps_a_move_made_while_the_editor_was_open(self):
        opened = self._footprint(0, 0, 0, "same-id")
        placement, updated = self._placement(self._footprint(77, 55, 90, "same-id"))
        with patch("sys.platform", "darwin"):
            placement._place_footprint(self._footprint(0, 0, 0), opened, False, "artwork")
        self.assertEqual((77_000_000, 55_000_000), (updated[0].position.x, updated[0].position.y))
        self.assertEqual(90, updated[0].orientation.degrees)

    @staticmethod
    def _callout(text, layer="F.SilkS", version=None, count=1):
        from kobeestudio.core.component_callout import ComponentCalloutSpec
        from kobeestudio.core.legacy_adapter import build_footprint_payload
        from kobeestudio.core.studio_artwork import render_component_callout_artwork

        spec = ComponentCalloutSpec(
            title=text, component_width_mm=2.6, component_height_mm=1.8, array_count=count, array_pitch_mm=8.0)
        artwork = render_component_callout_artwork(TextVectorizer(TextGeometry().buzzard), spec)
        payload = build_footprint_payload({"OutputLayers": [layer]}, document=artwork.document)
        if version:
            payload["generator_version"] = version
        return artwork, payload

    def _opening_after_update(self, old, new, layer="F.SilkS", degrees=0, legacy=False, flipped=False):
        """Return where the opening was and is, in nanometres on the board."""
        from kipy.geometry import Angle, Vector2
        from kobeestudio.integration.ipc_artwork import IpcArtworkPlacement

        (old_artwork, old_payload), (new_artwork, new_payload) = old, new
        builder = IpcArtworkPlacement(SimpleNamespace())
        current = builder.build_footprint(old_artwork, old_payload, layer)
        current.proto.id.value = "same-id"
        if legacy:
            current.definition.items = [
                item for item in current.definition.items if getattr(item, "name", "") != "KOBEE_STUDIO_DATA"]
        if flipped:
            current.layer = builder._api()["BoardLayer"].BL_B_Cu
        current.position = Vector2.from_xy_mm(50, 40)
        current.orientation = Angle.from_degrees(degrees)
        placement, updated = self._placement(current)
        if legacy:
            placement.session.legacy_payloads = {"same-id": old_payload}
        with patch("sys.platform", "darwin"):
            placement.place(new_artwork, new_payload, layer, old_footprint=current)

        def opening(artwork, position, origin, back, turned_over=False):
            point = next(item.position for item in artwork.document.objects
                         if item.object_id.startswith("component.safe-zone"))
            x, y = point.x - origin.x, point.y - origin.y
            local = Vector2.from_xy_mm(-x if back else x, -y if turned_over else y)
            return (position + local).rotate(Angle.from_degrees(degrees), position)

        from kobeestudio.core.shape_geometry import Point
        back = layer.startswith("B.")
        old_origin = Point() if old_payload["generator_version"] in ("1.2.1", "1.4.1") and (
            legacy or old_payload["generator_version"] == "1.2.1") else old_artwork.document.origin
        return (
            opening(old_artwork, current.position, old_origin, back, flipped),
            opening(new_artwork, updated[0].position, new_artwork.document.origin, back),
            updated[0],
        )

    def _assert_same_place(self, before, after):
        self.assertAlmostEqual(before.x, after.x, delta=5)
        self.assertAlmostEqual(before.y, after.y, delta=5)

    def test_callout_opening_stays_on_the_component(self):
        for layer in ("F.SilkS", "B.SilkS"):
            for degrees in (0, 90, 37.5, -120):
                with self.subTest(layer=layer, degrees=degrees):
                    before, after, updated = self._opening_after_update(
                        self._callout("LED", layer), self._callout("POWER SUPPLY", layer), layer, degrees)
                    self._assert_same_place(before, after)
                    self.assertNotEqual((50_000_000, 40_000_000), (updated.position.x, updated.position.y))
                    self.assertAlmostEqual(degrees, updated.orientation.degrees)

    def test_array_keeps_its_first_opening_when_it_grows(self):
        before, after, _ = self._opening_after_update(
            self._callout("A\nB", count=2), self._callout("A\nB\nLONGER", count=3), degrees=90)
        self._assert_same_place(before, after)

    def test_older_callouts_keep_their_opening(self):
        for version, legacy in (("1.2.1", False), ("1.2.1", True), ("1.4.1", False), ("1.4.1", True)):
            with self.subTest(version=version, legacy=legacy):
                before, after, _ = self._opening_after_update(
                    self._callout("LED", version=version), self._callout("POWER SUPPLY"), legacy=legacy)
                self._assert_same_place(before, after)

    def test_flipped_array_keeps_its_first_opening(self):
        before, after, _ = self._opening_after_update(
            self._callout("A\nB", count=2), self._callout("A\nLONGER", count=2), flipped=True, degrees=30)
        self._assert_same_place(before, after)

    def test_unchanged_callout_does_not_move(self):
        _, _, updated = self._opening_after_update(self._callout("LED"), self._callout("LED"), degrees=33)
        self.assertEqual((50_000_000, 40_000_000), (updated.position.x, updated.position.y))

    def test_other_artwork_still_updates_around_its_middle(self):
        from kobeestudio.integration.ipc_artwork import callout_opening

        self.assertIsNone(callout_opening({"legacy_settings": {}}, False))
        self.assertIsNone(callout_opening({"generator_version": "1.6.0", "document": {"objects": []}}, False))

    def test_update_reports_deleted_artwork(self):
        from kobeestudio.integration.ipc_artwork import ArtworkMissingError

        placement, updated = self._placement(None)
        with self.assertRaises(ArtworkMissingError):
            placement._place_footprint(self._footprint(0, 0, 0), self._footprint(0, 0, 0, "gone"), False, "artwork")
        self.assertEqual([], updated)


class BackupRestoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.root = self.base / "data"
        self.root.mkdir()
        (self.root / "preferences.json").write_text('{"appearance": "dark"}', encoding="utf-8")
        self.archive = self.base / "backup.zip"

    def _refused(self, message):
        from kobeestudio.core.library_archive import restore_library
        with self.assertRaisesRegex(ValueError, message):
            restore_library(self.archive, self.root)
        self.assertEqual('{"appearance": "dark"}', (self.root / "preferences.json").read_text(encoding="utf-8"))
        self.assertEqual({"data", "backup.zip"}, {item.name for item in self.base.iterdir()})

    def test_empty_archive_never_erases_data(self):
        with zipfile.ZipFile(self.archive, "w"):
            pass
        self._refused("no Kobee Studio data")

    def test_damaged_and_encrypted_archives_report_a_clear_error(self):
        from kobeestudio.core.library_archive import export_library
        export_library(self.root, self.archive)
        good = self.archive.read_bytes()
        start = good.index(b"preferences.json") + len("preferences.json")
        self.archive.write_bytes(good[:start] + b"\xff" * 8 + good[start + 8:])
        self._refused("damaged")
        locked = bytearray(good)
        locked[good.index(b"PK\x03\x04") + 6] |= 1
        locked[good.index(b"PK\x01\x02") + 8] |= 1
        self.archive.write_bytes(bytes(locked))
        self._refused("password protected")

    def test_highly_repetitive_data_survives_backup_and_restore(self):
        from kobeestudio.core.library_archive import export_library, reset_library, restore_library
        graphic = self.root / "assets" / "v1" / "graphic.svg"
        graphic.parent.mkdir(parents=True)
        graphic.write_text("<path/>" * 200000, encoding="utf-8")
        export_library(self.root, self.archive)
        reset_library(self.root)
        self.assertEqual(2, restore_library(self.archive, self.root))
        self.assertEqual("<path/>" * 200000, graphic.read_text(encoding="utf-8"))

    def test_interrupted_restore_puts_everything_back(self):
        from kobeestudio.core import library_archive
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr("assets/v1/new.svg", "<svg/>")
            archive.writestr("preferences.json", "{}")
        replace = os.replace

        def failing(source, destination):
            if ".library-restore-" in str(source) and str(source).endswith("preferences.json"):
                raise OSError("disk full")
            replace(source, destination)

        with mock.patch.object(library_archive.os, "replace", failing), self.assertRaises(OSError):
            library_archive.restore_library(self.archive, self.root)
        self.assertEqual('{"appearance": "dark"}', (self.root / "preferences.json").read_text(encoding="utf-8"))
        self.assertFalse((self.root / "assets").exists())
        self.assertEqual({"data", "backup.zip"}, {item.name for item in self.base.iterdir()})


if __name__ == "__main__":
    unittest.main()
