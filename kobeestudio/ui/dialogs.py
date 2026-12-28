"""Messages, questions and small prompts drawn in Kobee Studio's own style.

The native Windows boxes are always light and ignore Escape on a Yes/No
question. These follow the chosen appearance and always answer Escape. They
take the same arguments and give the same answers as their wx counterparts.
"""

from __future__ import annotations

import sys

import wx

from .theme import apply_native_theme, design_colours
from .themed_controls import (
    SurfacePanel, ThemedActionButton, ThemedCheckBox, ThemedListBox, ThemedTextField, add_dialog_footer,
    centre_when_shown, set_wrapped_label, styled_text,
)

TEXT_WIDTH = 420
MAXIMUM_TEXT_HEIGHT = 360


def _apply_colours(dialog):
    colours = design_colours(wx)
    dialog.SetBackgroundColour(colours["panel"])
    apply_native_theme(dialog, wx, {**colours, "surface": colours["panel"], "active": colours["field"]})


def _add_text(dialog, root, message):
    """Add wrapped text that scrolls when it is too long for the screen."""
    text = styled_text(dialog, "")
    set_wrapped_label(text, message, TEXT_WIDTH)
    if text.GetBestSize().height <= MAXIMUM_TEXT_HEIGHT:
        text.SetMinSize(wx.Size(TEXT_WIDTH, -1))
        root.Add(text, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 20)
        return
    text.Destroy()
    viewport = wx.ScrolledWindow(dialog, style=wx.VSCROLL | wx.BORDER_NONE)
    viewport.SetBackgroundColour(design_colours(wx)["panel"])
    viewport.SetScrollRate(0, 12)
    text = styled_text(viewport, "")
    set_wrapped_label(text, message, TEXT_WIDTH)
    size = text.GetBestSize()
    viewport.SetVirtualSize(size)
    viewport.SetMinSize(wx.Size(TEXT_WIDTH + 24, min(size.height, MAXIMUM_TEXT_HEIGHT)))
    root.Add(viewport, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 20)


class MessageDialog(wx.Dialog):
    """A message with one to three answers."""

    def __init__(self, parent, message, title, style=wx.OK, labels=None):
        super().__init__(parent, title=str(title), style=wx.DEFAULT_DIALOG_STYLE)
        self.message = str(message)
        yes, no = labels or ("Yes", "No")
        if style & wx.YES_NO:
            answers = [(yes, wx.YES), (no, wx.NO)]
        else:
            answers = [("OK", wx.OK)]
        if style & wx.CANCEL:
            answers.append(("Cancel", wx.CANCEL))
        # Escape and the window's close button give the answer that changes nothing.
        self.escape_answer = answers[-1][1]
        default = wx.NO if style & wx.NO_DEFAULT else answers[0][1]

        root = wx.BoxSizer(wx.VERTICAL)
        heading = styled_text(self, "", scale=1.3, weight="medium")
        set_wrapped_label(heading, title, TEXT_WIDTH)
        root.Add(heading, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 20)
        root.AddSpacer(10)
        _add_text(self, root, self.message)
        footer = SurfacePanel(self, grid="grid", top=True)
        row = wx.BoxSizer(wx.HORIZONTAL)
        footer.SetSizer(row)
        row.AddStretchSpacer(1)
        self.buttons = {}
        for label, answer in reversed(answers):
            button = ThemedActionButton(
                footer, label, lambda value=answer: self.EndModal(value), primary=answer == default, height=40)
            self.buttons[answer] = button
            row.Add(button, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 8)
        row.AddSpacer(12)
        footer.SetMinSize(wx.Size(max(-1, row.CalcMin().width), 62))
        root.Add(footer, 0, wx.EXPAND)
        _apply_colours(self)
        self.SetSizerAndFit(root)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_key)
        self.Bind(wx.EVT_CLOSE, lambda event: self.EndModal(self.escape_answer))
        centre_when_shown(self)
        self.buttons[default].SetFocus()

    def _on_key(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self.EndModal(self.escape_answer)
        elif event.GetKeyCode() == ord("C") and event.ControlDown():
            # Native message boxes copy their text too, for error reports.
            if wx.TheClipboard.Open():
                wx.TheClipboard.SetData(wx.TextDataObject(self.message))
                wx.TheClipboard.Close()
        else:
            event.Skip()


def message_box(message, title, style=wx.OK, parent=None, labels=None):
    """Show a message and return ``wx.OK``, ``wx.YES``, ``wx.NO`` or ``wx.CANCEL``.

    ``labels`` renames the Yes and No buttons.
    """
    if sys.platform == "darwin":
        # Native alerts already follow the chosen appearance there.
        dialog = wx.MessageDialog(parent, str(message), str(title), style)
        if labels:
            dialog.SetYesNoLabels(*labels)
        answers = {wx.ID_OK: wx.OK, wx.ID_YES: wx.YES, wx.ID_NO: wx.NO, wx.ID_CANCEL: wx.CANCEL}
        try:
            return answers.get(dialog.ShowModal(), wx.CANCEL)
        finally:
            dialog.Destroy()
    dialog = MessageDialog(parent, message, title, style, labels)
    try:
        return dialog.ShowModal()
    finally:
        dialog.Destroy()


class TextPrompt(wx.Dialog):
    """Ask for one line of text."""

    def __init__(self, parent, message, title, value="", accept_label="OK"):
        super().__init__(parent, title=str(title), style=wx.DEFAULT_DIALOG_STYLE)
        root = wx.BoxSizer(wx.VERTICAL)
        root.AddSpacer(20)
        _add_text(self, root, message)
        self.editor = ThemedTextField(self, value=value)
        self.editor.SetName(str(message))
        root.Add(self.editor, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 20)
        add_dialog_footer(self, root, accept_label)
        _apply_colours(self)
        self.SetSizerAndFit(root)
        self.editor.SetFocus()
        self.editor.editor.SelectAll()

    def GetValue(self):
        return self.editor.GetValue()


class ListPrompt(wx.Dialog):
    """Ask for one item from a list."""

    def __init__(self, parent, message, title, choices, accept_label="OK"):
        super().__init__(parent, title=str(title), style=wx.DEFAULT_DIALOG_STYLE)
        root = wx.BoxSizer(wx.VERTICAL)
        root.AddSpacer(20)
        _add_text(self, root, message)
        self.list = ThemedListBox(self, choices)
        rows = max(3, min(9, len(choices)))
        self.list.SetMinSize(wx.Size(-1, rows * self.list.row_height + 2))
        self.list.SetSelection(0)
        self.list.Bind(wx.EVT_LEFT_DCLICK, lambda event: self.EndModal(wx.ID_OK))
        root.Add(self.list, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 20)
        add_dialog_footer(self, root, accept_label)
        _apply_colours(self)
        self.SetSizerAndFit(root)
        self.list.SetFocus()

    def GetSelection(self):
        return self.list.GetSelection()


class TickPrompt(wx.Dialog):
    """Ask for any number of items from a list."""

    def __init__(self, parent, message, title, choices, accept_label="OK"):
        super().__init__(parent, title=str(title), style=wx.DEFAULT_DIALOG_STYLE)
        root = wx.BoxSizer(wx.VERTICAL)
        root.AddSpacer(20)
        _add_text(self, root, message)
        viewport = wx.ScrolledWindow(self, style=wx.VSCROLL | wx.TAB_TRAVERSAL | wx.BORDER_NONE)
        viewport.SetBackgroundColour(design_colours(wx)["panel"])
        viewport.SetScrollRate(0, 12)
        column = wx.BoxSizer(wx.VERTICAL)
        self.ticks = [ThemedCheckBox(viewport, label=choice) for choice in choices]
        for tick in self.ticks:
            column.Add(tick, 0, wx.BOTTOM, 4)
        viewport.SetSizer(column)
        height = column.CalcMin().height
        viewport.SetVirtualSize(wx.Size(-1, height))
        viewport.SetMinSize(wx.Size(-1, min(height, MAXIMUM_TEXT_HEIGHT)))
        root.Add(viewport, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 20)
        add_dialog_footer(self, root, accept_label)
        _apply_colours(self)
        self.SetSizerAndFit(root)
        if self.ticks:
            self.ticks[0].SetFocus()

    def SetSelections(self, selections):
        for index, tick in enumerate(self.ticks):
            tick.SetValue(index in selections)

    def GetSelections(self):
        return [index for index, tick in enumerate(self.ticks) if tick.GetValue()]
