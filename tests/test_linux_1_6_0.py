"""Regressions found while testing 1.6.0 on Linux (run tools/run_tests.py)."""

import importlib.util
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import wx

from kobeestudio.core.data_paths import copy_older_linux_data
from kobeestudio.core.text_geometry import TextGeometry
from kobeestudio.integration import platform_branding
from kobeestudio.ui import theme
from kobeestudio.ui.editor_v2 import EditorTextField, StudioEditorDialog
from kobeestudio.ui.settings_dialog import PngTraceDialog, SettingsDialog

ROOT = Path(__file__).resolve().parents[1]


class InstallInstructionTests(unittest.TestCase):
    PACKAGES = "sudo apt install python3-venv python3-wxgtk4.0"

    def test_the_readme_names_the_packages_and_the_leftover_environment(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(self.PACKAGES, text)
        self.assertIn("python-environments/com.github.mrcpuddington.kobeestudio", text)

    def test_the_content_manager_description_names_the_packages(self):
        # KiCad shows no button and no message without them, so this is the
        # only text a new user sees before installing.
        data = json.loads((ROOT / "pcm" / "metadata_template.json").read_text(encoding="utf-8"))
        self.assertIn(self.PACKAGES, data["description_full"])


class FileWindowTests(unittest.TestCase):
    def _folder_after_start(self, platform):
        spec = importlib.util.spec_from_file_location("kobee_linux_entry", ROOT / "ipc_plugin" / "kobeestudio_ipc.py")
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        self.addCleanup(os.chdir, os.getcwd())
        with tempfile.TemporaryDirectory() as plugin_folder, tempfile.TemporaryDirectory() as home:
            os.chdir(plugin_folder)
            with mock.patch.object(entry.sys, "platform", platform), \
                    mock.patch.object(entry.Path, "home", return_value=Path(home)):
                entry._leave_plugin_folder()
            current = Path.cwd().resolve()
            os.chdir(ROOT)
            return "home" if current == Path(home).resolve() else "plugin"

    def test_file_windows_do_not_open_in_the_plugin_folder(self):
        # KiCad deletes that folder on every update, with any backup in it.
        self.assertEqual(self._folder_after_start("linux"), "home")

    def test_other_systems_keep_their_folder(self):
        self.assertEqual(self._folder_after_start("win32"), "plugin")


class OlderDataTests(unittest.TestCase):
    """Up to 1.5.20 everything was saved in ~/kobee-studio on Linux."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.old = self.home / "kobee-studio"
        self.new = self.home / ".config" / "kobee-studio"
        self.new.mkdir(parents=True)
        self.profile = Path("profiles") / "v1" / "labels" / "items" / "one.json"
        (self.old / self.profile).parent.mkdir(parents=True)
        (self.old / self.profile).write_text("profile", encoding="utf-8")
        (self.old / "preferences.json").write_text("dark", encoding="utf-8")
        (self.old / "ipc-config.json").write_text("last session", encoding="utf-8")

    def _copy(self, platform="linux"):
        return copy_older_linux_data(self.new, platform, self.home)

    def test_saved_items_are_still_there_after_the_upgrade(self):
        (self.new / "kobeestudio-errors.log").write_text("", encoding="utf-8")
        self.assertTrue(self._copy())
        self.assertEqual((self.new / self.profile).read_text(encoding="utf-8"), "profile")
        self.assertEqual((self.new / "preferences.json").read_text(encoding="utf-8"), "dark")
        self.assertFalse((self.new / "ipc-config.json").exists())
        self.assertTrue((self.old / self.profile).exists())
        self.assertEqual([p.name for p in self.new.iterdir() if p.name.startswith(".copy-")], [])

    def test_newer_items_are_never_replaced(self):
        (self.new / "preferences.json").write_text("light", encoding="utf-8")
        self.assertFalse(self._copy())
        self.assertEqual((self.new / "preferences.json").read_text(encoding="utf-8"), "light")
        self.assertFalse((self.new / "profiles").exists())

    def test_a_reset_does_not_bring_the_older_items_back(self):
        self._copy()
        for name in ("profiles", "preferences.json"):
            target = self.new / name
            shutil.rmtree(target) if target.is_dir() else target.unlink()
        self.assertFalse(self._copy())
        self.assertFalse((self.new / "profiles").exists())

    def test_a_failed_copy_is_tried_again_at_the_next_start(self):
        with mock.patch("kobeestudio.core.data_paths.shutil.copytree", side_effect=OSError("disk full")):
            self.assertRaises(OSError, self._copy)
        self.assertEqual(list(self.new.iterdir()), [])
        self.assertTrue(self._copy())

    def test_other_folders_and_systems_are_left_alone(self):
        self.assertFalse(self._copy("win32"))
        self.assertFalse(self._copy("darwin"))
        shutil.rmtree(self.old)
        (self.old / ".git").mkdir(parents=True)
        self.assertFalse(self._copy())
        self.assertEqual([p.name for p in self.old.iterdir()], [".git"])


class WindowFocusTests(unittest.TestCase):
    def _raise(self, display_name):
        gdk = mock.MagicMock()
        gdk.gdk_display_get_name.return_value = display_name
        gdk.gdk_x11_window_lookup_for_display.return_value = 500
        gdk.gdk_x11_get_server_time.return_value = 123456
        with mock.patch.object(platform_branding.sys, "platform", "linux"), \
                mock.patch.object(platform_branding.ctypes, "CDLL", return_value=gdk):
            return platform_branding.raise_window(77), gdk

    def test_a_reopened_window_asks_for_focus_as_of_now(self):
        # Kobee reopens its window after some Settings changes. Dated by the
        # last click, the request loses to KiCad and the window opens behind.
        raised, gdk = self._raise(b":0")
        self.assertTrue(raised)
        gdk.gdk_window_focus.assert_called_once_with(500, 123456)

    def test_x11_calls_are_not_made_on_wayland(self):
        raised, gdk = self._raise(b"wayland-0")
        self.assertFalse(raised)
        gdk.gdk_x11_window_lookup_for_display.assert_not_called()


class _ScrolledEditor:
    """Text box whose first character sits above the visible area."""

    def __init__(self):
        self.handler = None
        self.shown = []
        self.frozen = False

    def Bind(self, _event, handler):
        self.handler = handler

    def IsBeingDeleted(self):
        return False

    def IsFrozen(self):
        return self.frozen

    def GetInsertionPoint(self):
        return 0

    def PositionToCoords(self, _position):
        return wx.Point(0, 0) if self.shown else wx.Point(-10, -16)

    def ShowPosition(self, position):
        self.shown.append(position)

    def resize(self, width, height):
        self.handler(mock.Mock(GetSize=lambda: wx.Size(width, height)))


class TextBoxTests(unittest.TestCase):
    def test_text_scrolled_away_during_layout_is_brought_back(self):
        editor = _ScrolledEditor()
        with mock.patch.object(theme.sys, "platform", "linux"):
            theme.keep_text_in_view(editor, mock.Mock())
        editor.resize(0, 0)
        self.assertEqual(editor.shown, [])
        editor.resize(322, 58)
        self.assertEqual(editor.shown, [0])

    def test_a_box_that_is_not_drawing_yet_is_checked_later(self):
        editor, timer = _ScrolledEditor(), mock.Mock()
        editor.frozen = True
        with mock.patch.object(theme.sys, "platform", "linux"):
            theme.keep_text_in_view(editor, timer)
        editor.resize(322, 58)
        self.assertEqual(editor.shown, [])
        editor.frozen = False
        _delay, check, remaining = timer.CallLater.call_args.args
        check(remaining)
        self.assertEqual(editor.shown, [0])

    def test_a_later_resize_leaves_the_users_scroll_position_alone(self):
        editor = _ScrolledEditor()
        with mock.patch.object(theme.sys, "platform", "linux"):
            theme.keep_text_in_view(editor, mock.Mock())
        editor.resize(322, 58)
        editor.shown.clear()
        editor.resize(400, 58)
        self.assertEqual(editor.shown, [])

    def test_other_systems_are_left_alone(self):
        for platform in ("win32", "darwin"):
            editor = _ScrolledEditor()
            with mock.patch.object(theme.sys, "platform", platform):
                theme.keep_text_in_view(editor, mock.Mock())
            self.assertIsNone(editor.handler)


@unittest.skipUnless(wx.GetApp(), "run tools/run_tests.py to initialize wx")
class WindowTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dialog = StudioEditorDialog(
            None, str(Path(directory.name) / "config.json"), TextGeometry().buzzard, lambda *_: None)
        self.addCleanup(wx.Yield)
        self.addCleanup(self.dialog.Destroy)

    def _settle(self, seconds, laid_out=None):
        end, limit = time.monotonic() + seconds, time.monotonic() + 10
        while time.monotonic() < end or (laid_out and laid_out.GetSize().height < 2 and time.monotonic() < limit):
            wx.Yield()
            wx.MilliSleep(10)

    @unittest.skipIf(wx.Platform == "__WXMAC__", "wx cannot report text positions on macOS")
    def test_the_label_text_is_visible_when_the_editor_opens(self):
        self.dialog.Show()
        self._settle(1.2)
        place = self.dialog.active_page.controls["MultiLineText"].editor.PositionToCoords(0)
        self.assertGreaterEqual(place.x, 0)
        self.assertGreaterEqual(place.y, 0)

    @unittest.skipUnless(wx.Platform == "__WXGTK__", "GTK colours text as it is written")
    def test_text_replacing_a_hint_has_the_normal_colour(self):
        for method in ("ChangeValue", "SetValue"):
            field = EditorTextField(self.dialog, multiline=True)
            field.SetHint("Type label text")
            getattr(field, method)("PCB REV A")
            style = wx.TextAttr()
            field.editor.GetStyle(2, style)
            self.assertEqual(field.GetValue(), "PCB REV A")
            self.assertEqual(style.GetTextColour(), field.editor.GetForegroundColour(), method)

    def test_the_designators_guidance_is_as_wide_as_its_fields(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        session = SimpleNamespace(
            selected_artwork=lambda: None, selected_items=lambda: [], board=None,
            board_tools=lambda: SimpleNamespace(eligible=lambda _scope: ((), 0)))
        dialog = StudioEditorDialog(
            None, str(Path(directory.name) / "config.json"), TextGeometry().buzzard, lambda *_: None,
            editor_session=session)
        self.addCleanup(dialog.Destroy)
        dialog.Show()
        dialog._select_tool("Designators")
        self._settle(0.5)
        page = dialog.page_by_tool["Designators"]
        field = page.controls["DesignatorScopeChoice"].GetSize().width
        shown = [text for text in page.flow_texts if text.text and text.IsShownOnScreen()]
        self.assertTrue(shown)
        for text in shown:
            self.assertGreaterEqual(text.GetSize().width, field - 2, text.text)

    def test_the_png_window_shows_its_last_line_at_the_smallest_size(self):
        picture = Path(tempfile.mkdtemp()) / "logo.png"
        self.addCleanup(shutil.rmtree, picture.parent)
        wx.Bitmap(40, 40).SaveFile(str(picture), wx.BITMAP_TYPE_PNG)
        window = PngTraceDialog(self.dialog, picture)
        self.addCleanup(window.Destroy)
        window.SetSize(window.GetMinSize())
        window.Show()
        self._settle(0.5, window.status)
        line = window.status.GetRect()
        self.assertGreater(line.height, 0)
        self.assertLessEqual(line.bottom, window.status.GetParent().GetClientSize().height)

    def test_the_whole_settings_menu_fits_the_smallest_window(self):
        dialog = self.dialog
        settings = SettingsDialog(
            dialog, preferences_store=dialog.preferences_store, profile_store=dialog.profile_store,
            global_asset_store=dialog.global_asset_store, global_label_store=dialog.global_label_store,
            project_label_store=None, current_module="labels", preferences_changed=lambda *_: None,
            project_asset_store=None, symbol_catalog=dialog.symbol_catalog)
        self.addCleanup(settings.Destroy)
        settings.SetSize(settings.GetMinSize())
        settings.Show()
        last = settings._page_buttons[-1]
        self._settle(0.4, last)
        self.assertGreaterEqual(last.GetSize().height, last.GetBestSize().height)
        self.assertLessEqual(last.GetRect().GetBottom(), settings.sidebar.GetClientSize().height)


if __name__ == "__main__":
    unittest.main()
