"""Regression tests for faults found while testing 1.5.21 on Windows."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import wx

from kobeestudio.core.library_archive import restore_library
from kobeestudio.core.svg_symbols import render_svg
from kobeestudio.core.text_geometry import TextGeometry
from kobeestudio.integration.ipc_artwork import IpcArtworkPlacement
from kobeestudio.ui.editor_v2 import ProfileRecallDialog, StudioEditorDialog
from kobeestudio.ui.settings_dialog import ComponentPresetDetailsDialog, PngTraceDialog, SettingsDialog, SettingsPage
from kobeestudio.ui.single_instance import StudioWindowSingleton
from kobeestudio.ui.themed_controls import buffered_paint_dc, set_wrapped_label, shows_enabled


class SingleInstanceRecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / StudioWindowSingleton._FILENAME

    def _assert_opens(self):
        window = StudioWindowSingleton(self.root)
        try:
            self.assertTrue(window.acquire_or_activate())
        finally:
            window.release()

    def test_process_probe_tells_running_from_finished(self):
        finished = subprocess.Popen([sys.executable, "-c", ""])
        finished.wait()
        self.assertTrue(StudioWindowSingleton._process_is_alive(os.getpid()))
        self.assertFalse(StudioWindowSingleton._process_is_alive(finished.pid))

    def test_opens_after_the_previous_window_was_killed(self):
        finished = subprocess.Popen([sys.executable, "-c", ""])
        finished.wait()
        self.path.write_text(json.dumps({"pid": finished.pid, "port": 1, "token": "old"}), encoding="utf-8")
        self._assert_opens()

    def test_opens_after_an_unfinished_lock_file(self):
        self.path.write_bytes(b"")
        with mock.patch.object(StudioWindowSingleton, "_STARTUP_WAIT_SECONDS", 0.1):
            self._assert_opens()


@unittest.skipUnless(sys.platform == "win32", "Windows display scaling")
class DisplayScalingTests(unittest.TestCase):
    def test_windows_redraws_text_instead_of_stretching_it(self):
        script = (
            "import ctypes, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from kobeestudio.integration.platform_branding import configure_display_scaling\n"
            "assert configure_display_scaling()\n"
            "import wx\n"
            "app = wx.App(False)\n"
            "frame = wx.Frame(None)\n"
            "user32 = ctypes.windll.user32\n"
            "user32.GetWindowDpiAwarenessContext.restype = ctypes.c_void_p\n"
            "user32.GetWindowDpiAwarenessContext.argtypes = [ctypes.c_void_p]\n"
            "user32.AreDpiAwarenessContextsEqual.argtypes = [ctypes.c_void_p, ctypes.c_void_p]\n"
            "context = user32.GetWindowDpiAwarenessContext(frame.GetHandle())\n"
            "print(user32.AreDpiAwarenessContextsEqual(context, ctypes.c_void_p(-5)), frame.GetDPI().x)\n"
        )
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([sys.executable, "-c", script, str(root)], capture_output=True, text=True, timeout=60)
        self.assertEqual("1 96", result.stdout.strip(), result.stderr)

    def test_plugin_sets_scaling_before_creating_a_window(self):
        source = (Path(__file__).resolve().parents[1] / "ipc_plugin" / "kobeestudio_ipc.py").read_text(encoding="utf-8")
        self.assertLess(source.index("    configure_display_scaling()"), source.index("app = wx.App(False)"))


class PaintingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.App.Get() or wx.App(False)

    @unittest.skipUnless(sys.platform == "win32", "Needs the immediate repaint that Windows gives")
    def test_buffered_painting_reaches_the_window(self):
        frame = wx.Frame(None, size=(200, 120))
        self.addCleanup(frame.Destroy)
        panel = wx.Panel(frame)
        panel.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        fonts = []

        def paint(event):
            dc = buffered_paint_dc(panel)
            fonts.append(dc.GetFont() == panel.GetFont())
            dc.SetBackground(wx.Brush(wx.Colour(12, 200, 34)))
            dc.Clear()

        panel.Bind(wx.EVT_PAINT, paint)
        frame.Show()
        panel.Refresh()
        panel.Update()
        self.assertEqual([True], list(set(fonts)))
        self.assertEqual((12, 200, 34), wx.ClientDC(panel).GetPixel(20, 20).Get(False))

    @unittest.skipUnless(sys.platform == "win32", "Needs the immediate repaint that Windows gives")
    def test_buffered_painting_ignores_a_moved_origin(self):
        frame = wx.Frame(None, size=(300, 200))
        self.addCleanup(frame.Destroy)
        panel = wx.Panel(frame)
        panel.SetBackgroundStyle(wx.BG_STYLE_PAINT)

        def paint(event):
            dc = buffered_paint_dc(panel)
            dc.SetBackground(wx.Brush(wx.Colour(12, 200, 34)))
            dc.Clear()
            dc.SetClippingRegion(0, 0, 90, 90)
            dc.SetDeviceOrigin(60, 40)
            dc.SetUserScale(2, 2)
            dc.SetPen(wx.TRANSPARENT_PEN)
            dc.SetBrush(wx.Brush(wx.Colour(200, 10, 20)))
            dc.DrawRectangle(0, 0, 10, 10)

        panel.Bind(wx.EVT_PAINT, paint)
        frame.Show()
        panel.Refresh()
        panel.Update()
        dc = wx.ClientDC(panel)
        self.assertEqual((12, 200, 34), dc.GetPixel(5, 5).Get(False))
        self.assertEqual((200, 10, 20), dc.GetPixel(70, 50).Get(False))
        self.assertEqual((12, 200, 34), dc.GetPixel(200, 120).Get(False))

    def test_editor_controls_paint_at_the_real_display_size(self):
        folder = Path(__file__).resolve().parents[1] / "kobeestudio" / "ui"
        for name in ("editor_v2.py", "settings_dialog.py"):
            self.assertNotIn("AutoBufferedPaintDC", (folder / name).read_text(encoding="utf-8"), name)


class DamagedFileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_incomplete_svg_path_is_an_ordinary_import_error(self):
        source = self.root / "broken.svg"
        source.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><path d="M0 0 Lx"/></svg>', encoding="utf-8")
        with self.assertRaises(ValueError):
            render_svg(source, 10.0, allow_strokes=True)

    def test_empty_backup_is_explained(self):
        source = self.root / "empty.zip"
        source.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "not a Kobee Studio backup"):
            restore_library(source, self.root / "data")


class InteractiveMoveTests(unittest.TestCase):
    def test_new_artwork_is_not_selected_before_the_move(self):
        placed = SimpleNamespace(id="new")
        board = mock.Mock()
        board.get_items_by_id.return_value = [placed]
        IpcArtworkPlacement(SimpleNamespace(board=board)).start_interactive_move(placed)
        board.add_to_selection.assert_not_called()
        board.interactive_move.assert_called_once_with("new")


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.App.Get() or wx.App(False)

    def setUp(self):
        self.frame = wx.Frame(None)
        self.addCleanup(self.frame.Destroy)

    def _editor(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        dialog = StudioEditorDialog(
            None, str(Path(directory.name) / "config.json"), TextGeometry().buzzard, lambda *_: None)

        def close():
            dialog._timer.Stop()
            dialog.Destroy()
            wx.Yield()

        self.addCleanup(close)
        return dialog

    def _assert_fits(self, text):
        needed = text.GetBestSize()
        for line in text.GetLabel().split("\n"):
            self.assertLessEqual(text.GetTextExtent(line).width, needed.width + 1)
        self.assertLessEqual(needed.width, text.GetParent().GetClientSize().width)

    def test_changed_text_wraps_again_at_the_same_width(self):
        text = wx.StaticText(self.frame, label="")
        for word in ("first", "second"):
            set_wrapped_label(text, " ".join([word] * 40), 200)
            self.assertGreater(text.GetLabel().count("\n"), 1)
            self.assertEqual([word] * 40, text.GetLabel().split())
        set_wrapped_label(text, "one\n\ntwo", 200)
        self.assertEqual("one\n\ntwo", text.GetLabel())

    def test_guidance_stays_wrapped_when_the_page_is_laid_out_again(self):
        dialog = self._editor()
        for tool in ("Variables", "Imported Graphic"):
            dialog._select_tool(tool)
            page = dialog.active_page
            for _ in range(3):
                page._apply_scheduled_layout()
                for text in page.flow_texts:
                    if text.text and text.GetParent().IsShown():
                        self._assert_fits(text)

    def test_buttons_do_not_look_disabled_behind_a_dialog(self):
        button = wx.Button(wx.Panel(self.frame))
        self.frame.Disable()
        self.assertTrue(shows_enabled(button))
        button.GetParent().Disable()
        self.assertFalse(shows_enabled(button))

    def test_focusing_a_field_does_not_scroll_to_the_box_around_it(self):
        page = SettingsPage(self.frame)
        box = wx.StaticBox(page, label="Group")
        self.assertFalse(page.ShouldScrollToChildOnFocus(box))
        self.assertTrue(page.ShouldScrollToChildOnFocus(wx.TextCtrl(box)))

    def test_component_preset_dialog_shows_its_values_in_full(self):
        dialog = ComponentPresetDetailsDialog(self.frame)
        self.addCleanup(dialog.Destroy)
        self.assertGreater(
            dialog.name.GetClientSize().width, dialog.name.GetTextExtent(dialog.name.GetValue()).width)
        self.assertGreater(dialog.shape.GetClientSize().width, dialog.shape.GetTextExtent("Rounded rectangle").width + 24)

    def test_escape_closes_the_load_profile_dialog(self):
        dialog = ProfileRecallDialog(self.frame, "Label", ())
        self.addCleanup(dialog.Destroy)
        event = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
        event.SetKeyCode(wx.WXK_ESCAPE)
        with mock.patch.object(dialog, "EndModal") as close:
            dialog.GetEventHandler().ProcessEvent(event)
        close.assert_called_once_with(wx.ID_CANCEL)

    def _misplaced_in_static_boxes(self, window):
        """Controls laid out in a static box without being its children."""
        found = []

        def visit(sizer, box):
            box = sizer.GetStaticBox() if isinstance(sizer, wx.StaticBoxSizer) else box
            for item in sizer.GetChildren():
                if item.IsSizer():
                    visit(item.GetSizer(), box)
                elif item.IsWindow() and box is not None and item.GetWindow().GetParent() != box:
                    found.append((box.GetLabel(), item.GetWindow().GetLabel()))

        if window.GetSizer() is not None:
            visit(window.GetSizer(), None)
        for child in window.GetChildren():
            found.extend(self._misplaced_in_static_boxes(child))
        return found

    def test_settings_fit_a_scaled_display(self):
        # The room left on a 1920 x 1080 display at 150% scaling.
        dialog = self._editor()
        sizes = []

        def measure(settings):
            sizes.append(settings.GetSize().Get())
            return wx.ID_CANCEL

        with mock.patch.object(SettingsDialog, "ShowModal", measure), \
                mock.patch.object(wx, "GetClientDisplayRect", return_value=wx.Rect(0, 0, 1280, 672)):
            dialog._open_settings()
        self.assertEqual([(980, 622)], sizes)

    def test_static_boxes_own_their_controls(self):
        # wx reports each misplaced control on an output that KiCad does not
        # read. Opening Settings twice was enough to fill it and freeze.
        dialog = self._editor()
        found = []
        opened = []

        def inspect(settings):
            opened.append(settings)
            found.extend(self._misplaced_in_static_boxes(settings))
            return wx.ID_CANCEL

        with mock.patch.object(SettingsDialog, "ShowModal", inspect):
            dialog._open_settings()
        self.assertEqual(1, len(opened))
        source = Path(__file__).resolve().parents[1] / "kobeestudio/resources/kobee-studio-icon.png"
        converter = PngTraceDialog(self.frame, source)
        self.addCleanup(converter.Destroy)
        found.extend(self._misplaced_in_static_boxes(converter))
        self.assertEqual([], found)


if __name__ == "__main__":
    unittest.main()
