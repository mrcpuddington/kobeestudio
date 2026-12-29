"""Regressions found while testing 1.6.0 on Windows (run tools/run_tests.py)."""

import ast
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import wx

from kobeestudio.core.measurement_units import MeasurementUnit
from kobeestudio.core.text_geometry import TextGeometry
from kobeestudio.integration.ipc_session import unique_client_name
from kobeestudio.ui import dialogs
from kobeestudio.ui.editor_v2 import LONG_TEXT_LENGTH, StudioEditorDialog
from kobeestudio.ui.settings_dialog import ComponentPresetDetailsDialog, SettingsDialog, SymbolUploadDetailsDialog
from kobeestudio.ui.themed_controls import ThemedChoice, ThemedComboField, ThemedSpinCtrlDouble

ROOT = Path(__file__).resolve().parents[1]


def _descendants(window):
    for child in window.GetChildren():
        yield child
        yield from _descendants(child)


def _key(window, code, event_type=wx.wxEVT_KEY_DOWN):
    event = wx.KeyEvent(event_type)
    event.SetKeyCode(code)
    event.SetEventObject(window)
    window.GetEventHandler().ProcessEvent(event)


class ProcessTests(unittest.TestCase):
    def test_a_reused_process_number_still_gives_a_new_client_name(self):
        self.assertNotEqual(unique_client_name(process_id=7772), unique_client_name(process_id=7772))

    def test_error_output_cannot_fill_the_pipe_kicad_does_not_read(self):
        # Run the real function alone: importing the entry point needs KiCad.
        tree = ast.parse((ROOT / "ipc_plugin/kobeestudio_ipc.py").read_text(encoding="utf-8"))
        wanted = [node for node in tree.body
                  if getattr(node, "name", "") == "_write_errors_to_file"
                  or isinstance(node, ast.Assign) and node.targets[0].id == "ERROR_LOG_LIMIT"]
        self.assertEqual(2, len(wanted))
        with tempfile.TemporaryDirectory() as folder:
            script = "import os, sys\nfrom pathlib import Path\n{}\n_write_errors_to_file(Path(sys.argv[1]))\n".format(
                ast.unparse(ast.Module(wanted, []))
            ) + "sys.stderr.write('x' * 300000)\nos.write(2, b'native' * 50000)\n"
            environment = {key: value for key, value in os.environ.items() if key != "KOBEE_STARTUP_TRACE"}
            process = subprocess.Popen(
                [sys.executable, "-c", script, folder],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment,
            )
            try:
                # Like KiCad, wait for the program without reading its output.
                self.assertEqual(0, process.wait(timeout=30))
                self.assertEqual(b"", process.stderr.read())
            finally:
                process.kill()
                process.stdout.close()
                process.stderr.close()
            self.assertEqual(600000, (Path(folder) / "kobeestudio-errors.log").stat().st_size)


@unittest.skipUnless(wx.GetApp(), "run tools/run_tests.py to initialize wx")
class DialogTests(unittest.TestCase):
    def setUp(self):
        self.frame = wx.Frame(None)
        self.addCleanup(self.frame.Destroy)

    def test_escape_answers_every_question_with_the_harmless_choice(self):
        for style, expected in (
            (wx.OK, wx.OK), (wx.YES_NO, wx.NO), (wx.YES_NO | wx.NO_DEFAULT, wx.NO), (wx.YES_NO | wx.CANCEL, wx.CANCEL),
        ):
            with self.subTest(style=style):
                dialog = dialogs.MessageDialog(self.frame, "Continue?", "Question", style)
                self.addCleanup(dialog.Destroy)
                with mock.patch.object(dialog, "EndModal") as close:
                    _key(dialog, wx.WXK_ESCAPE, wx.wxEVT_CHAR_HOOK)
                close.assert_called_once_with(expected)

    def test_no_default_marks_no_as_the_main_button(self):
        dialog = dialogs.MessageDialog(self.frame, "Delete?", "Question", wx.YES_NO | wx.NO_DEFAULT)
        self.addCleanup(dialog.Destroy)
        self.assertTrue(dialog.buttons[wx.NO].primary)
        self.assertFalse(dialog.buttons[wx.YES].primary)

    def test_long_messages_stay_on_the_screen(self):
        dialog = dialogs.MessageDialog(self.frame, "One failure\n" * 300, "Failures")
        self.addCleanup(dialog.Destroy)
        self.assertLess(dialog.GetSize().height, 620)

    def test_the_editor_uses_no_native_message_boxes(self):
        for name in ("editor_v2.py", "settings_dialog.py", "project_data_ui.py", "asset_picker.py"):
            text = (ROOT / "kobeestudio/ui" / name).read_text(encoding="utf-8")
            for native in ("wx.MessageBox(", "wx.MessageDialog(", "wx.TextEntryDialog(", "wx.SingleChoiceDialog(",
                           "wx.MultiChoiceDialog(", "wx.ComboBox("):
                self.assertNotIn(native, text, name)

    def test_tick_prompt_returns_the_ticked_rows(self):
        dialog = dialogs.TickPrompt(self.frame, "Faces", "Install", ("Regular", "Bold", "Italic"))
        self.addCleanup(dialog.Destroy)
        dialog.SetSelections([0, 2])
        self.assertEqual([0, 2], dialog.GetSelections())

    def test_symbol_category_accepts_a_new_name(self):
        dialog = SymbolUploadDetailsDialog(self.frame, title="Upload a symbol", name="Logo")
        self.addCleanup(dialog.Destroy)
        self.assertIsInstance(dialog.category_ctrl, ThemedComboField)
        dialog.category_ctrl.SetValue("Brands")
        self.assertEqual("Brands", dialog.values()[1])

    def test_presets_in_mils_keep_untouched_sizes_exact(self):
        dialog = ComponentPresetDetailsDialog(self.frame, unit=MeasurementUnit.MILS)
        self.addCleanup(dialog.Destroy)
        self.assertAlmostEqual(196.85, dialog.width.GetValue())
        dialog.height.SetValue(100)
        _name, width, height, _shape, radius = dialog.values()
        self.assertEqual((5.0, 0.2), (width, radius))
        self.assertAlmostEqual(2.54, height)

    def test_leaving_a_number_field_restores_an_unreadable_value(self):
        field = ThemedSpinCtrlDouble(self.frame, min=0, max=10, initial=2.5)
        for typed, shown in (("abc", "2.50"), ("99", "10.00"), ("4.125", "4.125")):
            with self.subTest(typed=typed):
                field.SetValue(2.5)
                field.editor.ChangeValue(typed)
                field._on_leave_editor(mock.Mock())
                self.assertEqual(shown, field.editor.GetValue())

    def test_a_narrower_list_repaints_its_arrow(self):
        choice = ThemedChoice(self.frame, choices=("Light", "Dark"))
        with mock.patch.object(choice, "Refresh") as refresh:
            choice.GetEventHandler().ProcessEvent(wx.SizeEvent(wx.Size(80, 34), choice.GetId()))
        refresh.assert_called()


@unittest.skipUnless(wx.GetApp(), "run tools/run_tests.py to initialize wx")
class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.TemporaryDirectory(prefix="kobee-1-6-test-")
        session = SimpleNamespace(selected_artwork=lambda: None, selected_items=lambda: [], board=None)
        cls.dialog = StudioEditorDialog(
            None, str(Path(cls.data.name) / "config.json"), TextGeometry().buzzard, lambda *_: None,
            editor_session=session,
        )

    @classmethod
    def tearDownClass(cls):
        cls.dialog.Destroy()
        wx.Yield()
        cls.data.cleanup()

    def setUp(self):
        self.dialog._select_tool("Standard")

    def _resize(self, width, height=780):
        self.dialog.SetSize(wx.Size(width, height))
        self.dialog.Layout()
        for _ in range(4):
            wx.Yield()

    def test_painted_controls_pass_tab_on(self):
        painted = [
            child for child in _descendants(self.dialog)
            if type(child).__name__ in (
                "KobeeTab", "KobeeAction", "ThemedChoice", "ThemedCheckBox", "SectionRow", "SegmentedChoice", "PickerButton",
                "ThemedListBox", "ThemedActionButton", "ThemedTextButton",
            )
        ]
        self.assertGreater(len(painted), 40)
        for control in painted:
            with self.subTest(control=type(control).__name__, label=control.GetLabel()):
                with mock.patch.object(control, "Navigate") as navigate:
                    _key(control, wx.WXK_TAB)
                navigate.assert_called_once_with(wx.NavigationKeyEvent.IsForward)

    def test_every_cleanup_button_fits_the_smallest_window(self):
        self.dialog._select_tool("Cleanup")
        self.addCleanup(self._resize, 1220)
        for width in (760, 950, 1220):
            self._resize(width)
            page = self.dialog.active_page
            tops = []
            for card, _section in page.cards:
                buttons = [child for child in card.GetChildren() if type(child).__name__ == "KobeeAction"]
                self.assertEqual(2, len(buttons))
                for button in buttons:
                    with self.subTest(width=width, button=button.GetLabel()):
                        self.assertGreaterEqual(button.GetSize().width, button.GetBestSize().width)
                        self.assertLessEqual(button.GetRect().GetRight(), card.GetClientSize().width)
                        tops.append(card.GetPosition().y + button.GetPosition().y)
            self.assertEqual(1, len(set(tops)), "both halves start level")

    def test_every_layer_tick_shows_in_a_narrow_window(self):
        self.addCleanup(self._resize, 1220)
        self._resize(1220)
        self._resize(760)
        height = self.dialog.placement_bar.GetSize().height
        for toggle in self.dialog.layer_toggles.values():
            with self.subTest(layer=toggle.GetLabel()):
                self.assertLess(toggle.GetRect().GetBottom(), height)

    def test_long_text_pauses_the_preview_but_can_be_placed(self):
        field = self.dialog.active_page.controls["MultiLineText"]
        self.addCleanup(field.ChangeValue, "LABEL")
        field.ChangeValue("x" * (LONG_TEXT_LENGTH + 1))
        with mock.patch.object(self.dialog, "_render_preview") as render:
            self.dialog.request_preview(immediate=True)
            render.assert_not_called()
            self.assertTrue(self.dialog.place_button.IsEnabled())
            self.assertIn("paused", self.dialog.preview_error.GetLabel())
            self.dialog.request_preview(immediate=True, placing=True)
            render.assert_called_once()

    def test_alignment_keeps_its_stored_spelling(self):
        page = self.dialog.active_page
        self.assertEqual("Centre", page.controls["AlignmentChoice"].GetStringSelection())
        settings = page.settings()
        self.assertEqual("Center", settings["AlignmentChoice"])
        for stored in ("Left", "Center", "Right"):
            page.apply(dict(settings, AlignmentChoice=stored))
            self.assertEqual(stored, page.settings()["AlignmentChoice"])
        page.apply(settings)

    def test_reset_announces_only_the_reset(self):
        from dataclasses import replace

        dialog = self.dialog
        old = dialog.preferences
        def restore():
            dialog.preferences = old
            dialog._appearance_notice_due = False
        self.addCleanup(restore)

        def change(restart):
            def show(settings):
                dialog._on_preferences_changed(replace(old, appearance="dark"))
                settings.restart_editor = restart
                return wx.ID_OK
            return show

        with mock.patch("kobeestudio.ui.editor_v2.message_box") as message, mock.patch.object(dialog, "_cancel"):
            for restart, messages in ((True, 0), (False, 1)):
                dialog.preferences = old
                dialog._appearance_notice_due = False
                with mock.patch.object(SettingsDialog, "ShowModal", change(restart)):
                    dialog._open_settings()
                self.assertEqual(messages, message.call_count)


if __name__ == "__main__":
    unittest.main()
