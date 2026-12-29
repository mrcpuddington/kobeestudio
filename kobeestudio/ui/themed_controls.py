"""Painted input controls for reliable light and dark editor surfaces.

wx's Cocoa choice and spin controls intentionally keep macOS' native field
appearance, ignoring background colours in a dark custom window.  These small
controls keep the compact editor interactions while drawing their closed state
with Kobee's own palette.
"""

from __future__ import annotations

import math

import wx

from .theme import clear_native_background, design_colours, keep_text_in_view, ui_font, mono_font


def bind_click(control, handler, deferred=False):
    """Call ``handler`` for a complete click: pressed and released on ``control``.

    A release alone is not a click. After a message box closes, Cocoa can send
    the next release to the control used before it. ``deferred`` handlers run
    once the mouse event has finished, so they may open modal windows safely.
    """
    pressed = [False]

    def on_down(event):
        pressed[0] = True
        event.Skip()

    def on_up(event):
        complete = pressed[0] and control.GetClientRect().Contains(event.GetPosition())
        pressed[0] = False
        if not complete:
            event.Skip()
        elif deferred:
            wx.CallAfter(lambda: handler(None) if control else None)
        else:
            handler(event)

    control.Bind(wx.EVT_LEFT_DOWN, on_down)
    control.Bind(wx.EVT_LEFT_DCLICK, on_down)
    control.Bind(wx.EVT_LEFT_UP, on_up)


class _WindowBufferDC(wx.MemoryDC):
    """Off-screen painting that keeps the display scaling of its window.

    ``wx.AutoBufferedPaintDC`` paints into a bitmap made for the screen, which
    Windows then stretches on a scaled display. A bitmap made for the window
    itself is drawn at the real size. The result is copied to the window when
    the DC is released, at the end of the paint handler.
    """

    def __init__(self, window):
        self._window_dc = wx.PaintDC(window)
        super().__init__(self._window_dc)
        width, height = window.GetClientSize()
        self._extent = (max(1, width), max(1, height))
        bitmap = wx.Bitmap()
        bitmap.Create(*self._extent, self._window_dc)
        self.SelectObject(bitmap)
        self.SetFont(window.GetFont())
        self.SetTextForeground(window.GetForegroundColour())
        self.SetTextBackground(window.GetBackgroundColour())

    def __del__(self):
        # A handler may leave its own origin, scale or clipping behind. The copy
        # must still take the whole bitmap.
        self.DestroyClippingRegion()
        self.SetUserScale(1, 1)
        self.SetLogicalOrigin(0, 0)
        self.SetDeviceOrigin(0, 0)
        self._window_dc.Blit(0, 0, *self._extent, self, 0, 0)
        self.SelectObject(wx.NullBitmap)


def buffered_paint_dc(window):
    """Return a flicker-free DC for use inside an EVT_PAINT handler."""
    if wx.Platform == "__WXMSW__":
        return _WindowBufferDC(window)
    return wx.AutoBufferedPaintDC(window)


def shows_enabled(control):
    """Whether to paint ``control`` as enabled.

    Windows disables a whole window while a message or dialog is open in front
    of it, and does not repaint its children afterwards. Using ``IsEnabled``
    to choose colours would leave the button that opened the dialog grey.
    """
    while control is not None and not control.IsTopLevel():
        if not control.IsThisEnabled():
            return False
        control = control.GetParent()
    return True


def _breakable_words(control, paragraph, width):
    """Split a paragraph into words, cutting any (such as a path) wider than ``width``."""
    for word in paragraph.split(" "):
        while len(word) > 1 and control.GetTextExtent(word).width > width:
            count = len(word) - 1
            while count > 1 and control.GetTextExtent(word[:count]).width > width:
                count -= 1
            yield word[:count]
            word = word[count:]
        yield word


def set_wrapped_label(control, text, width):
    """Set ``text`` on a StaticText, wrapped to ``width`` pixels.

    ``wx.StaticText.Wrap`` ignores a repeated width, so changing the text and
    wrapping again leaves one long line that is cut off.
    """
    lines = []
    for paragraph in str(text).split("\n"):
        line = None
        for word in _breakable_words(control, paragraph, width):
            candidate = word if line is None else line + " " + word
            if line is not None and control.GetTextExtent(candidate).width > width:
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line or "")
    control.SetLabel("\n".join(lines))


class FieldFocusScroll:
    """Mixin for scrolling pages that group their fields in static boxes.

    Focusing a field also reports focus for the box around it. Scrolling to
    the box would move the field away from the pointer on every click.
    """

    def ShouldScrollToChildOnFocus(self, child):
        return not isinstance(child, wx.StaticBox)


GRID_STEP = 12


def _colours(control=None):
    """Return the control colours, or the preview's own when it sits on the board."""
    colours = design_colours(wx)
    if getattr(control, "on_board", False):
        for name, source in (
            ("field", "board"), ("hover", "board_grid"), ("edge", "board_edge"), ("text", "on_board"),
            ("muted", "on_board"), ("accent", "mark"),
        ):
            colours[name] = colours[source]
    return colours


def draw_grid(dc, size, colour, origin=(0, 0)):
    """Draw the fine background grid, aligned to a parent's ``origin``."""
    width, height = size
    dc.SetPen(wx.Pen(colour))
    for x in range((-origin[0]) % GRID_STEP, width, GRID_STEP):
        dc.DrawLine(x, 0, x, height)
    for y in range((-origin[1]) % GRID_STEP, height, GRID_STEP):
        dc.DrawLine(0, y, width, y)


def _grid_origin(control):
    """Offset of ``control`` within the outermost surface that shares its grid."""
    x = y = 0
    while getattr(control.GetParent(), "grid_colour", None) is not None:
        position = control.GetPosition()
        x, y = x + position.x, y + position.y
        control = control.GetParent()
    return x, y


def paint_background(dc, control):
    """Clear ``control`` so it blends into the surface behind it."""
    parent = control.GetParent()
    dc.SetBackground(wx.Brush(parent.GetBackgroundColour()))
    dc.Clear()
    grid = getattr(parent, "grid_colour", None)
    if grid is not None:
        draw_grid(dc, control.GetClientSize(), design_colours(wx)[grid], _grid_origin(control))


def draw_brackets(dc, rect, colour, length=8, width=2):
    """Draw the brand's corner brackets at the top left and bottom right."""
    dc.SetPen(wx.TRANSPARENT_PEN)
    dc.SetBrush(wx.Brush(colour))
    right, bottom = rect.x + rect.width, rect.y + rect.height
    dc.DrawRectangle(rect.x, rect.y, length, width)
    dc.DrawRectangle(rect.x, rect.y, width, length)
    dc.DrawRectangle(right - length, bottom - width, length, width)
    dc.DrawRectangle(right - width, bottom - length, width, length)


def draw_mark(dc, x, y, size, colour):
    """Draw the Kobee bracket mark."""
    context = wx.GraphicsContext.Create(dc)
    if context is None:
        return
    context.SetPen(wx.TRANSPARENT_PEN)
    context.SetBrush(wx.Brush(colour))
    context.Translate(x, y)
    context.Scale(size / 88.0, size / 88.0)
    path = context.CreatePath()
    path.MoveToPoint(6, 0)
    path.AddLineToPoint(53, 0)
    path.AddQuadCurveToPoint(57, 0, 57, 4)
    path.AddLineToPoint(57, 20)
    path.AddQuadCurveToPoint(57, 24, 53, 24)
    path.AddLineToPoint(28, 24)
    path.AddQuadCurveToPoint(24, 24, 24, 28)
    path.AddLineToPoint(24, 53)
    path.AddQuadCurveToPoint(24, 57, 20, 57)
    path.AddLineToPoint(4, 57)
    path.AddQuadCurveToPoint(0, 57, 0, 53)
    path.AddLineToPoint(0, 6)
    path.AddQuadCurveToPoint(0, 0, 6, 0)
    path.CloseSubpath()
    context.FillPath(path)
    context.Translate(88, 88)
    context.Rotate(math.pi)
    context.FillPath(path)


def draw_chevron(dc, x, y, colour, up=False):
    """Draw a small open arrow centred on ``x``, ``y``."""
    rise = -2 if up else 2
    dc.SetPen(wx.Pen(colour, 2))
    dc.DrawLine(x - 4, y - rise, x, y + rise)
    dc.DrawLine(x, y + rise, x + 4, y - rise)


def fit_text(dc, text, width):
    """Shorten ``text`` with an ellipsis when it is wider than ``width``."""
    return wx.Control.Ellipsize(str(text), dc, wx.ELLIPSIZE_END, max(1, width))


def styled_text(parent, label, colour="text", scale=1.0, weight="normal"):
    """Create text in one of the design colours that later theming keeps."""
    control = wx.StaticText(parent, label=str(label).replace("&", "&&"))
    control.SetFont(ui_font(wx, scale, weight))
    control.SetForegroundColour(design_colours(wx)[colour])
    control.keep_colour = True
    return control


def prepare_painted_control(control):
    """Give a painted ``control`` the behaviour native ones have by themselves.

    It repaints in full when focus or size changes; Windows otherwise paints
    only the newly uncovered part, which loses anything drawn at the right
    edge. Tab moves on: a control that receives all keys must do this itself.
    """
    def repaint(event):
        control.Refresh(False)
        event.Skip()

    def on_key(event):
        if event.GetKeyCode() == wx.WXK_TAB and not (event.ControlDown() or event.AltDown()):
            control.Navigate(
                wx.NavigationKeyEvent.IsBackward if event.ShiftDown() else wx.NavigationKeyEvent.IsForward)
        else:
            event.Skip()

    for event_type in (wx.EVT_SET_FOCUS, wx.EVT_KILL_FOCUS, wx.EVT_SIZE):
        control.Bind(event_type, repaint)
    control.Bind(wx.EVT_KEY_DOWN, on_key)


def centre_when_shown(dialog):
    """Open ``dialog`` in the middle of its parent instead of a screen corner."""
    def on_init(event):
        if dialog.GetParent() is not None:
            dialog.CentreOnParent()
        else:
            dialog.CentreOnScreen()
        event.Skip()

    dialog.Bind(wx.EVT_INIT_DIALOG, on_init)


class SurfacePanel(wx.Panel):
    """A flat panel with the optional background grid and hairline edges."""

    def __init__(self, parent, colour="window", grid=None, top=False, bottom=False, right=False):
        super().__init__(parent, style=wx.BORDER_NONE | wx.TAB_TRAVERSAL)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetBackgroundColour(design_colours(wx)[colour])
        self.grid_colour = grid
        self._lines = (top, bottom, right)
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_SIZE, lambda event: (self.Refresh(False), event.Skip()))

    def _on_paint(self, event):
        colours = design_colours(wx)
        dc = buffered_paint_dc(self)
        dc.SetBackground(wx.Brush(self.GetBackgroundColour()))
        dc.Clear()
        width, height = self.GetClientSize()
        if self.grid_colour is not None:
            draw_grid(dc, (width, height), colours[self.grid_colour], _grid_origin(self))
        dc.SetPen(wx.Pen(colours["line"]))
        top, bottom, right = self._lines
        if top:
            dc.DrawLine(0, 0, width, 0)
        if bottom:
            dc.DrawLine(0, height - 1, width, height - 1)
        if right:
            dc.DrawLine(width - 1, 0, width - 1, height)
        self.paint_content(dc, colours)

    def paint_content(self, dc, colours):
        """Draw anything a subclass adds on top of the surface."""


class Hairline(wx.Panel):
    """A one-pixel divider that Tab skips."""

    def __init__(self, parent):
        super().__init__(parent, size=wx.Size(1, 1))
        self.SetMinSize(wx.Size(1, 1))
        self.SetBackgroundColour(design_colours(wx)["line"])

    def AcceptsFocus(self):
        return False

    def AcceptsFocusFromKeyboard(self):
        return False


def add_dialog_footer(dialog, root, accept_label, accept=None, status=None):
    """Add Cancel and one blue action below ``root``, and return that action.

    The buttons are painted, so Escape and Return are handled here instead of
    by wx. ``status`` is an optional window made for the footer's left side.
    """
    accept = accept or (lambda: dialog.EndModal(wx.ID_OK))
    footer = SurfacePanel(dialog, grid="grid", top=True)
    row = wx.BoxSizer(wx.HORIZONTAL)
    footer.SetSizer(row)
    if status is not None:
        control = status(footer)
        row.Add(control, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 20)
    else:
        row.AddStretchSpacer(1)
    row.Add(
        ThemedActionButton(footer, "Cancel", lambda: dialog.EndModal(wx.ID_CANCEL), plain=True, height=40),
        0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 20,
    )
    button = ThemedActionButton(footer, accept_label, accept, primary=True, height=40)
    row.Add(button, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 12)
    footer.SetMinSize(wx.Size(-1, 62))
    root.Add(footer, 0, wx.EXPAND)

    def on_key(event):
        focus = wx.Window.FindFocus()
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            dialog.EndModal(wx.ID_CANCEL)
        elif event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and isinstance(focus, wx.TextCtrl) \
                and not focus.IsMultiLine() and button.IsEnabled():
            accept()
        else:
            event.Skip()

    dialog.Bind(wx.EVT_CHAR_HOOK, on_key)
    centre_when_shown(dialog)
    return button


class FieldFlow(wx.Sizer):
    """Lay out labelled fields in even columns, skipping hidden ones.

    Each field is a label above its control. Fields too wide for a column, and
    those added as ``wide``, take the full width.
    """

    GAP = 12
    LABEL_GAP = 5
    ROW_GAP = 13

    def __init__(self, columns=2, minimum=132):
        super().__init__()
        self.columns = columns
        self.minimum = minimum
        self._wide = {}

    def add_field(self, label, control, wide=False):
        self.Add(label, 0)
        self.Add(control, 0)
        self._wide[control.GetId()] = wide

    def _fields(self):
        items = list(self.GetChildren())
        for label, control in zip(items[::2], items[1::2]):
            if control.IsShown() and control.GetWindow().IsShown():
                yield label, control

    @staticmethod
    def _needed(label, control):
        window = control.GetWindow()
        natural = getattr(window, "natural_width", None)
        needed = natural() if callable(natural) else 0
        text = label.GetWindow()
        return max(needed, text.GetBestSize().width if text.GetLabel() else 0)

    def _rows(self, width):
        columns = max(1, min(self.columns, (width + self.GAP) // (self.minimum + self.GAP)))
        cell = (width - self.GAP * (columns - 1)) // columns
        rows, row = [], []
        for label, control in self._fields():
            if self._wide.get(control.GetWindow().GetId()) or self._needed(label, control) > cell:
                if row:
                    rows.append(row)
                    row = []
                rows.append([(label, control, width)])
                continue
            row.append((label, control, cell))
            if len(row) == columns:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        # A drop-down on a line of its own reads better at full width.
        return [
            [(cells[0][0], cells[0][1], width)]
            if len(cells) == 1 and isinstance(cells[0][1].GetWindow(), ThemedChoice) else cells
            for cells in rows
        ]

    @staticmethod
    def _heights(row):
        label = max((
            item.GetWindow().GetBestSize().height if item.GetWindow().GetLabel() else 0
            for item, _control, _width in row
        ), default=0)
        control = max(item.GetWindow().GetEffectiveMinSize().height for _label, item, _width in row)
        return (label + FieldFlow.LABEL_GAP if label else 0), control

    def CalcMin(self):
        width = self.GetSize().width
        if width <= 0:
            window = self.GetContainingWindow()
            width = window.GetClientSize().width - 40 if window else 0
        rows = self._rows(max(self.minimum, width))
        height = sum(sum(self._heights(row)) for row in rows) + self.ROW_GAP * max(0, len(rows) - 1)
        return wx.Size(self.minimum, height)

    def RepositionChildren(self, _minimum):
        self.RecalcSizes()

    def RecalcSizes(self):
        origin, size = self.GetPosition(), self.GetSize()
        y = origin.y
        for row in self._rows(size.width):
            label_height, control_height = self._heights(row)
            x = origin.x
            for label, control, width in row:
                label.SetDimension(wx.Point(x, y), wx.Size(width, max(0, label_height - self.LABEL_GAP)))
                height = control.GetWindow().GetEffectiveMinSize().height
                control.SetDimension(
                    wx.Point(x, y + label_height + (control_height - height) // 2), wx.Size(width, height)
                )
                x += width + self.GAP
            y += label_height + control_height + self.ROW_GAP


def _scroll_ancestor_for(window):
    """Return the nearest scrolling viewport that owns ``window``."""
    parent = window.GetParent()
    while parent is not None:
        if isinstance(parent, wx.ScrolledWindow):
            return parent
        parent = parent.GetParent()
    return None


def _redirect_numeric_mousewheel(control, event):
    """Scroll the containing page without changing a numeric field value."""
    scroller = _scroll_ancestor_for(control)
    rotation = event.GetWheelRotation()
    if scroller is None or not rotation:
        # Intentionally consume the event. A wheel gesture must never alter a
        # numeric setting, even when the control is used outside a scroller.
        return
    horizontal_axis = getattr(wx, "MOUSE_WHEEL_HORIZONTAL", None)
    if horizontal_axis is not None and event.GetWheelAxis() == horizontal_axis:
        return
    delta = max(1, abs(event.GetWheelDelta()))
    notches = max(1, abs(rotation) // delta)
    lines = max(1, event.GetLinesPerAction())
    scroller.ScrollLines((-1 if rotation > 0 else 1) * notches * lines)


def bind_numeric_mousewheel_guard(control):
    """Prevent a spin control and its native editor from handling the wheel."""
    handler = lambda event: _redirect_numeric_mousewheel(control, event)
    # Keep a Python reference for older wx builds whose bound callable proxy
    # can otherwise be released before the native control is destroyed.
    control._kobee_mousewheel_guard = handler
    control.Bind(wx.EVT_MOUSEWHEEL, handler)
    for child in control.GetChildren():
        child.Bind(wx.EVT_MOUSEWHEEL, handler)


class ThemedChoice(wx.Control):
    """A dark-safe closed choice that uses a normal menu for its popup."""

    def __init__(self, parent, choices=(), on_board=False):
        super().__init__(parent, style=wx.BORDER_NONE | wx.WANTS_CHARS)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self._choices = [str(choice) for choice in choices]
        self._selection = 0 if self._choices else wx.NOT_FOUND
        self._hovered = False
        self.on_board = bool(on_board)
        self.SetMinSize(wx.Size(112, 34))
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self.Bind(wx.EVT_PAINT, self._on_paint)
        bind_click(self, self._on_click)
        self.Bind(wx.EVT_KEY_DOWN, self._on_key)
        self.Bind(wx.EVT_ENTER_WINDOW, self._on_enter)
        self.Bind(wx.EVT_LEAVE_WINDOW, self._on_leave)
        prepare_painted_control(self)

    def natural_width(self):
        """Width that shows every choice in full."""
        return 42 + max((self.GetTextExtent(choice).width for choice in self._choices), default=0)

    def GetCount(self):
        return len(self._choices)

    def GetSelection(self):
        return self._selection

    def SetSelection(self, index):
        index = int(index)
        self._selection = index if 0 <= index < len(self._choices) else wx.NOT_FOUND
        self.Refresh(False)

    def GetStringSelection(self):
        return self._choices[self._selection] if 0 <= self._selection < len(self._choices) else ""

    def SetStringSelection(self, value):
        try:
            self._selection = self._choices.index(str(value))
        except ValueError:
            return False
        self.Refresh(False)
        return True

    def SetItems(self, choices):
        selected = self.GetStringSelection()
        self._choices = [str(choice) for choice in choices]
        self._selection = self._choices.index(selected) if selected in self._choices else (0 if self._choices else wx.NOT_FOUND)
        self.Refresh(False)

    def _emit_choice(self):
        event = wx.CommandEvent(wx.EVT_CHOICE.typeId, self.GetId())
        event.SetEventObject(self)
        wx.PostEvent(self, event)

    def _select(self, index):
        if not 0 <= index < len(self._choices) or index == self._selection:
            return
        self._selection = index
        self.Refresh(False)
        self._emit_choice()

    def _show_menu(self):
        if not self._choices or not self.IsEnabled():
            return
        menu = wx.Menu()
        try:
            for index, label in enumerate(self._choices):
                item = menu.AppendRadioItem(wx.ID_ANY, label)
                item.Check(index == self._selection)
                menu.Bind(wx.EVT_MENU, lambda event, item_index=index: self._select(item_index), item)
            # Directly below the field, also when opened from the keyboard.
            self.PopupMenu(menu, wx.Point(0, self.GetClientSize().height))
        finally:
            menu.Destroy()

    def _on_click(self, event):
        self._show_menu()
        event.Skip()

    def _on_key(self, event):
        key = event.GetKeyCode()
        if key in (wx.WXK_SPACE, wx.WXK_RETURN):
            self._show_menu()
        elif key in (wx.WXK_UP, wx.WXK_LEFT):
            self._select(max(0, self._selection - 1))
        elif key in (wx.WXK_DOWN, wx.WXK_RIGHT):
            self._select(min(len(self._choices) - 1, self._selection + 1))
        else:
            event.Skip()

    def _on_enter(self, event):
        self._hovered = True
        self.Refresh(False)

    def _on_leave(self, event):
        self._hovered = False
        self.Refresh(False)

    def _on_paint(self, event):
        colours = _colours(self)
        dc = buffered_paint_dc(self)
        paint_background(dc, self)
        rect = self.GetClientRect()
        fill = colours["hover"] if self._hovered and shows_enabled(self) else colours["field"]
        dc.SetPen(wx.Pen(colours["accent"] if self.HasFocus() else colours["edge"]))
        dc.SetBrush(wx.Brush(fill))
        dc.DrawRectangle(rect)
        dc.SetTextForeground(colours["text"] if shows_enabled(self) else colours["disabled"])
        dc.DrawLabel(
            fit_text(dc, self.GetStringSelection(), rect.width - 38),
            wx.Rect(rect.x + 10, rect.y, max(1, rect.width - 38), rect.height),
            wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
        )
        draw_chevron(dc, rect.GetRight() - 15, rect.y + rect.height // 2, colours["text"])


class ThemedSpinCtrlDouble(wx.Panel):
    """Text-editable floating field with Kobee-painted increment arrows.

    A panel hands the keyboard focus to its text box, so Tab goes there.
    """

    arrow_width = 19

    def __init__(self, parent, value="0", min=0.0, max=100.0, initial=0.0, inc=0.1):
        super().__init__(parent, style=wx.BORDER_NONE | wx.TAB_TRAVERSAL)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self._minimum = float(min)
        self._maximum = float(max)
        self._increment = float(inc)
        self._digits = 2
        self._value = float(initial)
        self.editor = wx.TextCtrl(self, value=str(value), style=wx.BORDER_NONE | wx.TE_PROCESS_ENTER)
        # Make the editable portion explicit on every wx port. In particular,
        # Cocoa can otherwise treat a child editor inside a painted control as
        # a display field after the parent has handled a click.
        self.editor.SetEditable(True)
        self.editor.Enable(True)
        self._apply_colours()
        self.SetMinSize(wx.Size(84, 34))
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_SIZE, self._on_size)
        bind_click(self, self._on_click)
        self.editor.Bind(wx.EVT_TEXT, self._on_text)
        self.editor.Bind(wx.EVT_TEXT_ENTER, self._on_text_enter)
        self.editor.Bind(wx.EVT_KILL_FOCUS, self._on_leave_editor)
        bind_numeric_mousewheel_guard(self)
        self.SetValue(initial)

    def _apply_colours(self):
        colours = _colours()
        self.editor.SetOwnBackgroundColour(colours["field"])
        self.editor.SetBackgroundColour(colours["field"])
        self.editor.SetOwnForegroundColour(colours["text"])
        self.editor.SetForegroundColour(colours["text"])
        clear_native_background(self.editor)

    def _on_size(self, event):
        size = self.GetClientSize()
        # Native borderless editors draw their text at the top, so size the
        # editor to one line and centre it inside the painted field.
        available = max(1, size.height - 6)
        line = min(available, max(1, self.editor.GetBestSize().height))
        self.editor.SetPosition(wx.Point(8, 3 + (available - line) // 2))
        self.editor.SetSize(wx.Size(max(1, size.width - self.arrow_width - 10), line))
        event.Skip()

    def _finite(self, value):
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("A numeric value is required")
        return result

    def _clamp(self, value):
        return max(self._minimum, min(self._maximum, self._finite(value)))

    def GetValue(self):
        try:
            return self._clamp(self.editor.GetValue())
        except ValueError:
            return self._value

    def SetValue(self, value):
        self._value = self._clamp(value)
        self.editor.ChangeValue("{value:.{digits}f}".format(value=self._value, digits=self._digits))
        self.Refresh(False)

    def SetRange(self, minimum, maximum):
        minimum, maximum = self._finite(minimum), self._finite(maximum)
        if minimum > maximum:
            raise ValueError("Minimum cannot exceed maximum")
        self._minimum, self._maximum = minimum, maximum
        self.SetValue(self.GetValue())

    def SetIncrement(self, increment):
        increment = self._finite(increment)
        if increment <= 0:
            raise ValueError("Increment must be greater than zero")
        self._increment = increment

    def GetDigits(self):
        return self._digits

    def SetDigits(self, digits):
        digits = int(digits)
        if not 0 <= digits <= 9:
            raise ValueError("Digits must be between 0 and 9")
        self._digits = digits
        self.SetValue(self.GetValue())

    def Enable(self, enable=True):
        self.editor.Enable(enable)
        result = super().Enable(enable)
        self.Refresh(False)
        return result

    def _notify(self, event_type):
        event = wx.CommandEvent(event_type.typeId, self.GetId())
        event.SetEventObject(self)
        wx.PostEvent(self, event)

    def _on_text(self, event):
        try:
            self._value = self._clamp(self.editor.GetValue())
        except ValueError:
            pass
        changed = wx.CommandEvent(wx.EVT_TEXT.typeId, self.GetId())
        changed.SetEventObject(self)
        wx.PostEvent(self, changed)
        event.Skip()

    def _on_leave_editor(self, event):
        """Show the number in use when the typed text is unreadable or out of range."""
        try:
            typed = self._finite(self.editor.GetValue())
        except ValueError:
            typed = None
        if typed != self.GetValue():
            self.SetValue(self.GetValue())
        event.Skip()

    def _on_text_enter(self, event):
        self.SetValue(self.GetValue())
        self._notify(wx.EVT_SPINCTRLDOUBLE)

    def _on_click(self, event):
        if not self.IsEnabled():
            return
        if event.GetPosition().x < self.GetClientSize().width - self.arrow_width:
            # A click can arrive at the painted parent rather than the child
            # editor on Cocoa. Explicitly focus the editor so every numeric
            # field remains directly typeable as well as spinner-adjustable.
            self.editor.SetFocus()
            return
        # A zero-valued symbol size means "automatic" in the editor. Promote
        # it to the current text height on the first arrow press rather than
        # making a user climb up from an invisible 0.10 mm override.
        auto_value = getattr(self, "_kobee_auto_value_resolver", None)
        if self.GetValue() == 0 and callable(auto_value):
            self.SetValue(auto_value())
            self._notify(wx.EVT_SPINCTRLDOUBLE)
            return
        amount = self._increment if event.GetPosition().y < self.GetClientSize().height / 2 else -self._increment
        self.SetValue(self.GetValue() + amount)
        self._notify(wx.EVT_SPINCTRLDOUBLE)

    def _on_paint(self, event):
        colours = _colours(self)
        dc = buffered_paint_dc(self)
        paint_background(dc, self)
        rect = self.GetClientRect()
        dc.SetPen(wx.Pen(colours["edge"]))
        dc.SetBrush(wx.Brush(colours["field"]))
        dc.DrawRectangle(rect)
        x = rect.GetRight() - self.arrow_width // 2 - 2
        draw_chevron(dc, x, rect.y + rect.height // 2 - 6, colours["muted"], up=True)
        draw_chevron(dc, x, rect.y + rect.height // 2 + 6, colours["muted"])


class ThemedSpinCtrl(ThemedSpinCtrlDouble):
    """Integer counterpart for pin/component count controls."""

    def __init__(self, parent, min=0, max=100, initial=0):
        super().__init__(parent, value=str(initial), min=min, max=max, initial=initial, inc=1)
        self.SetDigits(0)

    def GetValue(self):
        return int(round(super().GetValue()))

    def SetValue(self, value):
        super().SetValue(int(round(float(value))))


class ThemedTextField(wx.Panel):
    """A compact text field with an application-painted dark surface."""

    def __init__(self, parent, value="", hint="", multiline=False, on_board=False):
        super().__init__(parent, style=wx.BORDER_NONE)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.on_board = bool(on_board)
        self.editor = wx.TextCtrl(
            self, value=str(value),
            style=wx.BORDER_NONE | (wx.TE_MULTILINE if multiline else wx.TE_PROCESS_ENTER),
        )
        # Its own colours can differ from the page's, such as on the board.
        self.editor.keep_colour = True
        self._apply_colours()
        if multiline:
            keep_text_in_view(self.editor, wx)
        if hint:
            self.SetDescriptiveText(hint)
        root = wx.BoxSizer(wx.VERTICAL)
        self.SetSizer(root)
        root.Add(self.editor, 1, wx.EXPAND | wx.ALL, 9)
        self.SetMinSize(wx.Size(160, 76 if multiline else 34))
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.editor.Bind(wx.EVT_TEXT, self._relay_text)
        for event_type in (wx.EVT_SET_FOCUS, wx.EVT_KILL_FOCUS):
            self.editor.Bind(event_type, lambda event: (self.Refresh(False), event.Skip()))

    def _apply_colours(self):
        colours = _colours(self)
        self.editor.SetOwnBackgroundColour(colours["field"])
        self.editor.SetBackgroundColour(colours["field"])
        self.editor.SetOwnForegroundColour(colours["text"])
        self.editor.SetForegroundColour(colours["text"])
        clear_native_background(self.editor)

    def GetValue(self):
        return self.editor.GetValue()

    def SetValue(self, value):
        self.editor.SetValue(str(value))

    def ChangeValue(self, value):
        self.editor.ChangeValue(str(value))

    def SetDescriptiveText(self, text):
        if hasattr(self.editor, "SetHint"):
            self.editor.SetHint(str(text))
        elif hasattr(self.editor, "SetDescriptiveText"):
            self.editor.SetDescriptiveText(str(text))

    def ShowCancelButton(self, _show=True):
        """SearchCtrl compatibility; the filter remains editable without chrome."""

    def SetFocus(self):
        return self.editor.SetFocus()

    def _relay_text(self, event):
        command = wx.CommandEvent(wx.EVT_TEXT.typeId, self.GetId())
        command.SetEventObject(self)
        wx.PostEvent(self, command)
        event.Skip()

    def _on_paint(self, event):
        colours = _colours(self)
        dc = buffered_paint_dc(self)
        paint_background(dc, self)
        dc.SetPen(wx.Pen(colours["accent"] if self.editor.HasFocus() else colours["edge"]))
        dc.SetBrush(wx.Brush(colours["field"]))
        dc.DrawRectangle(self.GetClientRect())


class ThemedComboField(ThemedTextField):
    """A text field that also offers a list of common values."""

    ARROW_WIDTH = 30

    def __init__(self, parent, value="", choices=()):
        super().__init__(parent, value=value)
        self._choices = tuple(str(choice) for choice in choices)
        root = self.GetSizer()
        row = wx.BoxSizer(wx.HORIZONTAL)
        root.Detach(self.editor)
        row.Add(self.editor, 1, wx.EXPAND | wx.TOP | wx.BOTTOM | wx.LEFT, 9)
        row.AddSpacer(self.ARROW_WIDTH)
        root.Add(row, 1, wx.EXPAND)
        bind_click(self, self._on_click)
        self.editor.Bind(wx.EVT_KEY_DOWN, self._on_key)

    def Enable(self, enable=True):
        self.editor.Enable(enable)
        result = super().Enable(enable)
        self.Refresh(False)
        return result

    def _on_key(self, event):
        if event.GetKeyCode() == wx.WXK_DOWN:
            self._show_menu()
        else:
            event.Skip()

    def _on_click(self, event):
        if event.GetPosition().x >= self.GetClientSize().width - self.ARROW_WIDTH:
            self._show_menu()
        else:
            self.editor.SetFocus()

    def _show_menu(self):
        if not self.IsEnabled():
            return
        menu = wx.Menu()
        try:
            for choice in self._choices:
                item = menu.Append(wx.ID_ANY, choice)
                menu.Bind(wx.EVT_MENU, lambda event, value=choice: self.SetValue(value), item)
            self.PopupMenu(menu, wx.Point(0, self.GetClientSize().height))
        finally:
            menu.Destroy()

    def _on_paint(self, event):
        colours = _colours(self)
        dc = buffered_paint_dc(self)
        paint_background(dc, self)
        dc.SetPen(wx.Pen(colours["accent"] if self.editor.HasFocus() else colours["edge"]))
        dc.SetBrush(wx.Brush(colours["field"]))
        rect = self.GetClientRect()
        dc.DrawRectangle(rect)
        draw_chevron(dc, rect.GetRight() - 15, rect.y + rect.height // 2,
                     colours["text"] if shows_enabled(self) else colours["disabled"])


class ThemedActionButton(wx.Control):
    """A small dialog action that does not revert to a native white button."""

    def __init__(self, parent, label, callback, primary=False, plain=False, height=34, on_board=False):
        super().__init__(parent, style=wx.BORDER_NONE | wx.WANTS_CHARS)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self._height = height
        self.SetLabel(label)
        self.callback = callback
        self.primary = bool(primary)
        self.plain = bool(plain)
        self.on_board = bool(on_board)
        self.hovered = False
        self.SetInitialSize(self._best_size)
        self.SetMinSize(self._best_size)
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self.Bind(wx.EVT_PAINT, self._on_paint)
        bind_click(self, self._on_click, deferred=True)
        self.Bind(wx.EVT_KEY_DOWN, self._on_key)
        self.Bind(wx.EVT_ENTER_WINDOW, self._on_enter)
        self.Bind(wx.EVT_LEAVE_WINDOW, self._on_leave)
        prepare_painted_control(self)

    def DoGetBestSize(self):
        return self._best_size

    def SetLabel(self, label):
        super().SetLabel(str(label))
        dc = wx.ClientDC(self)
        dc.SetFont(self.GetFont().Bold())
        width, _height = dc.GetTextExtent(str(label))
        self._best_size = wx.Size(max(self._height, width + 28), self._height)
        self.SetMinSize(self._best_size)
        self.InvalidateBestSize()
        if self.GetParent().GetSizer():
            self.GetParent().Layout()
        self.Refresh(False)

    def _on_click(self, event):
        if self.IsEnabled():
            self.callback()

    def Enable(self, enable=True):
        result = super().Enable(enable)
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND if enable else wx.CURSOR_ARROW))
        self.Refresh(False)
        return result

    def _on_key(self, event):
        if event.GetKeyCode() in (wx.WXK_SPACE, wx.WXK_RETURN) and self.IsEnabled():
            self.callback()
        else:
            event.Skip()

    def _on_enter(self, event):
        self.hovered = True
        self.Refresh(False)

    def _on_leave(self, event):
        self.hovered = False
        self.Refresh(False)

    def _on_paint(self, event):
        colours = _colours(self)
        dc = buffered_paint_dc(self)
        paint_background(dc, self)
        rect = self.GetClientRect()
        enabled = shows_enabled(self)
        if self.primary and enabled:
            fill = colours["button_hover"] if self.hovered else colours["button"]
            text, edge = colours["on_button"], fill
        else:
            fill = colours["hover"] if self.hovered and enabled else colours["field"]
            text = colours["text"] if enabled else colours["disabled"]
            edge = colours["edge"] if enabled else colours["line"]
        if self.HasFocus():
            edge = colours["text"] if self.primary else colours["accent"]
        if self.plain:
            if self.hovered and enabled:
                text = colours["accent"]
            if not self.HasFocus():
                edge = None
            dc.SetBrush(wx.TRANSPARENT_BRUSH)
        else:
            dc.SetBrush(wx.Brush(fill))
        dc.SetPen(wx.Pen(edge) if edge is not None else wx.TRANSPARENT_PEN)
        dc.DrawRectangle(rect)
        dc.SetFont(ui_font(wx, weight="medium"))
        dc.SetTextForeground(text)
        dc.DrawLabel(self.GetLabel(), rect, wx.ALIGN_CENTER)


class KobeeTab(wx.Control):
    """Navigation tab: ``family`` in the header, ``sub`` below it, ``side`` in Settings."""

    GAPS = {"family": 11, "sub": 13, "side": 12}
    HEIGHTS = {"family": 34, "sub": 47, "side": 36}

    def __init__(self, parent, label, callback, kind="sub"):
        super().__init__(parent, style=wx.BORDER_NONE | wx.WANTS_CHARS)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetLabel(label)
        self.callback = callback
        self.kind = kind
        self.active = False
        self.hovered = False
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self.set_gap(self.GAPS[kind])
        self.Bind(wx.EVT_PAINT, self._on_paint)
        bind_click(self, self._activate)
        self.Bind(wx.EVT_KEY_DOWN, self._on_key)
        self.Bind(wx.EVT_ENTER_WINDOW, self._on_enter)
        self.Bind(wx.EVT_LEAVE_WINDOW, self._on_leave)
        prepare_painted_control(self)

    def set_gap(self, gap):
        """Set the clear space on each side of the label."""
        self.gap = gap
        dc = wx.ClientDC(self)
        dc.SetFont(self._font(True))
        width = dc.GetTextExtent(self.GetLabel()).width + 2 * gap
        self._best_size = wx.Size(width, self.HEIGHTS[self.kind])
        self.SetMinSize(self._best_size)
        self.InvalidateBestSize()

    def _font(self, active):
        return ui_font(wx, 1.08 if self.kind != "sub" else 1.0, "medium" if active else "normal")

    def DoGetBestSize(self):
        return self._best_size

    def set_active(self, active):
        self.active = bool(active)
        self.Refresh(False)

    def _activate(self, event):
        self.callback()

    def _on_key(self, event):
        if event.GetKeyCode() in (wx.WXK_SPACE, wx.WXK_RETURN):
            self.callback()
        else:
            event.Skip()

    def _on_enter(self, event):
        self.hovered = True
        self.Refresh(False)

    def _on_leave(self, event):
        self.hovered = False
        self.Refresh(False)

    def _on_paint(self, event):
        colours = _colours(self)
        dc = buffered_paint_dc(self)
        paint_background(dc, self)
        rect = self.GetClientRect()
        dc.SetFont(self._font(self.active))
        if self.kind == "sub":
            colour = colours["text"] if self.active or self.hovered else colours["muted"]
        else:
            colour = colours["accent"] if self.active or self.hovered else colours["text"]
        dc.SetTextForeground(colour)
        label = wx.Rect(rect.x + self.gap, rect.y, max(1, rect.width - 2 * self.gap + 2), rect.height)
        dc.DrawLabel(self.GetLabel(), label, wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL)
        if self.active and self.kind == "sub":
            dc.SetPen(wx.TRANSPARENT_PEN)
            dc.SetBrush(wx.Brush(colours["text"]))
            dc.DrawRectangle(rect.x + self.gap, rect.height - 3, rect.width - 2 * self.gap, 3)
        elif self.active:
            draw_brackets(dc, rect, colours["accent"], length=9)
        if self.HasFocus():
            dc.SetPen(wx.Pen(colours["accent"], 1, wx.PENSTYLE_DOT))
            dc.SetBrush(wx.TRANSPARENT_BRUSH)
            dc.DrawRectangle(rect.Deflate(4, 5))


class SectionRow(wx.Control):
    """A closed settings section: its name, a short summary and a plus sign."""

    def __init__(self, parent, label, summary, callback):
        super().__init__(parent, style=wx.BORDER_NONE | wx.WANTS_CHARS)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetLabel(label)
        self.summary = summary
        self.callback = callback
        self.active = False
        self.line_below = False
        self.hovered = False
        self.SetMinSize(wx.Size(-1, 50))
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self.Bind(wx.EVT_PAINT, self._on_paint)
        bind_click(self, lambda event: self.callback())
        self.Bind(wx.EVT_KEY_DOWN, self._on_key)
        self.Bind(wx.EVT_ENTER_WINDOW, lambda event: self._set_hovered(True))
        self.Bind(wx.EVT_LEAVE_WINDOW, lambda event: self._set_hovered(False))
        prepare_painted_control(self)

    def set_active(self, active):
        self.active = bool(active)

    def _set_hovered(self, hovered):
        self.hovered = hovered
        self.Refresh(False)

    def _on_key(self, event):
        if event.GetKeyCode() in (wx.WXK_SPACE, wx.WXK_RETURN):
            self.callback()
        else:
            event.Skip()

    def _on_paint(self, event):
        colours = _colours(self)
        dc = buffered_paint_dc(self)
        paint_background(dc, self)
        width, height = self.GetClientSize()
        dc.SetPen(wx.Pen(colours["line"]))
        line = height - 1 if self.line_below else 0
        dc.DrawLine(0, line, width, line)
        dc.SetFont(ui_font(wx, 1.08, "medium"))
        dc.SetTextForeground(colours["accent"] if self.hovered or self.HasFocus() else colours["text"])
        dc.DrawLabel(self.GetLabel(), wx.Rect(20, 0, width - 60, height), wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL)
        left = 20 + dc.GetTextExtent(self.GetLabel()).width + 20
        x, y = width - 25, height // 2
        dc.SetPen(wx.Pen(colours["text"], 2))
        dc.DrawLine(x - 5, y, x + 5, y)
        dc.DrawLine(x, y - 5, x, y + 5)
        dc.SetFont(ui_font(wx, 0.93))
        dc.SetTextForeground(colours["muted"])
        space = wx.Rect(left, 0, max(1, x - 17 - left), height)
        dc.DrawLabel(fit_text(dc, self.summary(), space.width), space, wx.ALIGN_RIGHT | wx.ALIGN_CENTER_VERTICAL)


class ThemedListBox(wx.Control):
    """A small painted list used where Cocoa's native list stays light."""

    row_height = 32

    def __init__(self, parent, choices=(), details=(), mono=False):
        super().__init__(parent, style=wx.BORDER_NONE | wx.WANTS_CHARS)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self._items = [str(item) for item in choices]
        self._details = [str(item) for item in details]
        self._mono = bool(mono)
        self._visibility = None
        self._selection = wx.NOT_FOUND
        self._hover = wx.NOT_FOUND
        self._scroll_offset = 0
        self.SetMinSize(wx.Size(180, 120))
        self.Bind(wx.EVT_PAINT, self._on_paint)
        bind_click(self, self._on_click)
        self.Bind(wx.EVT_MOTION, self._on_motion)
        self.Bind(wx.EVT_LEAVE_WINDOW, self._on_leave)
        self.Bind(wx.EVT_MOUSEWHEEL, self._on_wheel)
        self.Bind(wx.EVT_KEY_DOWN, self._on_key)
        prepare_painted_control(self)

    def Set(self, choices, details=()):
        """Replace the rows. ``details`` are shown muted at the right edge."""
        self._items = [str(item) for item in choices]
        self._details = [str(item) for item in details]
        self._visibility = None
        if self._selection >= len(self._items):
            self._selection = wx.NOT_FOUND
        self._scroll_offset = min(self._scroll_offset, self._max_scroll())
        self.Refresh(False)

    def SetVisibilityRows(self, choices, visible):
        """Set rows with a painted open/closed-eye state at the leading edge."""
        self._items = [str(item) for item in choices]
        self._visibility = [bool(value) for value in visible]
        if len(self._visibility) != len(self._items):
            raise ValueError("Visibility state must be provided for every row")
        if self._selection >= len(self._items):
            self._selection = wx.NOT_FOUND
        self._scroll_offset = min(self._scroll_offset, self._max_scroll())
        self.Refresh(False)

    def GetSelection(self):
        return self._selection

    def GetStringSelection(self):
        return self._items[self._selection] if 0 <= self._selection < len(self._items) else ""

    def SetSelection(self, selection):
        selection = int(selection)
        self._selection = selection if 0 <= selection < len(self._items) else wx.NOT_FOUND
        if self._selection != wx.NOT_FOUND:
            visible = self._visible_rows()
            if self._selection < self._scroll_offset:
                self._scroll_offset = self._selection
            elif self._selection >= self._scroll_offset + visible:
                self._scroll_offset = self._selection - visible + 1
        self.Refresh(False)

    def _visible_rows(self):
        return max(1, (max(1, self.GetClientSize().height) - 2) // self.row_height)

    def _max_scroll(self):
        return max(0, len(self._items) - self._visible_rows())

    def _index_at(self, point):
        index = (point.y - 1) // self.row_height + self._scroll_offset
        return index if 0 <= index < len(self._items) else wx.NOT_FOUND

    def _on_click(self, event):
        if not self.IsEnabled():
            return
        self.SetFocus()
        index = self._index_at(event.GetPosition())
        if index == wx.NOT_FOUND:
            return
        self.SetSelection(index)
        changed = wx.CommandEvent(wx.EVT_LISTBOX.typeId, self.GetId())
        changed.SetEventObject(self)
        changed.SetInt(index)
        wx.PostEvent(self, changed)

    def _on_key(self, event):
        if not self.IsEnabled() or not self._items:
            event.Skip()
            return
        key = event.GetKeyCode()
        current = self._selection
        steps = {
            wx.WXK_UP: -1, wx.WXK_DOWN: 1,
            wx.WXK_PAGEUP: -self._visible_rows(),
            wx.WXK_PAGEDOWN: self._visible_rows(),
        }
        if key == wx.WXK_HOME:
            index = 0
        elif key == wx.WXK_END:
            index = len(self._items) - 1
        elif key in steps:
            index = 0 if current == wx.NOT_FOUND else current + steps[key]
        else:
            event.Skip()
            return
        index = max(0, min(len(self._items) - 1, index))
        if index != current:
            self.SetSelection(index)
            changed = wx.CommandEvent(wx.EVT_LISTBOX.typeId, self.GetId())
            changed.SetEventObject(self)
            changed.SetInt(index)
            wx.PostEvent(self, changed)

    def _on_motion(self, event):
        index = self._index_at(event.GetPosition())
        if index != self._hover:
            self._hover = index
            self.Refresh(False)

    def _on_leave(self, event):
        if self._hover != wx.NOT_FOUND:
            self._hover = wx.NOT_FOUND
            self.Refresh(False)

    def _on_wheel(self, event):
        rotation = event.GetWheelRotation()
        if rotation:
            step = max(1, event.GetWheelDelta())
            amount = max(1, abs(rotation) // step)
            offset = self._scroll_offset - amount if rotation > 0 else self._scroll_offset + amount
            offset = max(0, min(self._max_scroll(), offset))
            if offset != self._scroll_offset:
                self._scroll_offset = offset
                self.Refresh(False)

    def _on_paint(self, event):
        colours = _colours(self)
        dc = buffered_paint_dc(self)
        paint_background(dc, self)
        rect = self.GetClientRect()
        dc.SetPen(wx.Pen(colours["edge"]))
        dc.SetBrush(wx.Brush(colours["field"]))
        if self.HasFocus():
            dc.SetPen(wx.Pen(colours["accent"]))
        dc.DrawRectangle(rect)
        dc.SetPen(wx.TRANSPARENT_PEN)
        for index, item in enumerate(self._items):
            y = 1 + (index - self._scroll_offset) * self.row_height
            if y + self.row_height <= 1:
                continue
            if y >= rect.height:
                break
            row = wx.Rect(1, y, max(1, rect.width - 2), min(self.row_height, rect.height - 1 - y))
            colour = colours["text"]
            if index == self._selection:
                dc.SetBrush(wx.Brush(colours["selected"]))
                dc.DrawRectangle(row)
                colour = colours["on_selected"]
            elif index == self._hover:
                dc.SetBrush(wx.Brush(colours["hover"]))
                dc.DrawRectangle(row)
            row.height = self.row_height
            dc.SetTextForeground(colour)
            if self._visibility is not None:
                self._draw_visibility_icon(dc, row.x + 10, row.y + row.height // 2, self._visibility[index], colour)
                label_rect = wx.Rect(row.x + 34, row.y, max(1, row.width - 42), row.height)
            else:
                label_rect = wx.Rect(row.x + 10, row.y, max(1, row.width - 26), row.height)
            base_font = dc.GetFont()
            if index < len(self._details) and self._details[index]:
                if self._mono:
                    dc.SetFont(mono_font(wx))
                item_width = dc.GetTextExtent(item).width
                dc.SetFont(base_font)
                detail_left = label_rect.x + min(item_width + 16, label_rect.width * 2 // 3)
                detail = wx.Rect(detail_left, row.y, max(1, label_rect.GetRight() - detail_left), row.height)
                if index != self._selection:
                    dc.SetTextForeground(colours["muted"])
                dc.DrawLabel(
                    fit_text(dc, self._details[index], detail.width), detail,
                    wx.ALIGN_RIGHT | wx.ALIGN_CENTER_VERTICAL,
                )
                dc.SetTextForeground(colour)
                label_rect.width = max(1, detail_left - 12 - label_rect.x)
            if self._mono:
                dc.SetFont(mono_font(wx))
            dc.DrawLabel(fit_text(dc, item, label_rect.width), label_rect, wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL)
            dc.SetFont(base_font)
        if self._max_scroll():
            rail = wx.Rect(rect.GetRight() - 5, 6, 3, max(1, rect.height - 10))
            thumb_height = max(18, rail.height * self._visible_rows() // len(self._items))
            thumb_y = rail.y + (rail.height - thumb_height) * self._scroll_offset // self._max_scroll()
            dc.SetPen(wx.TRANSPARENT_PEN)
            dc.SetBrush(wx.Brush(colours["muted"]))
            dc.DrawRectangle(wx.Rect(rail.x, thumb_y, rail.width, thumb_height))

    @staticmethod
    def _draw_visibility_icon(dc, x, y, visible, colour):
        """Draw a theme-coloured eye without relying on an emoji font."""
        rect = wx.Rect(x, y - 6, 16, 12)
        dc.SetPen(wx.Pen(colour, 1))
        dc.SetBrush(wx.TRANSPARENT_BRUSH)
        dc.DrawEllipse(rect)
        if visible:
            dc.SetBrush(wx.Brush(colour))
            dc.DrawCircle(x + 8, y, 3)
        else:
            dc.DrawLine(x + 1, y + 7, x + 15, y - 7)


class ThemedCheckBox(wx.Control):
    """Checkbox with legible text and a non-native dark checked state."""

    def __init__(self, parent, label="", value=False):
        super().__init__(parent, style=wx.BORDER_NONE | wx.WANTS_CHARS)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetLabel(str(label))
        self._value = bool(value)
        width, _height = parent.GetTextExtent(self.GetLabel())
        self.SetMinSize(wx.Size(width + 30, 28))
        prepare_painted_control(self)
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self.Bind(wx.EVT_PAINT, self._on_paint)
        bind_click(self, self._on_click)
        self.Bind(wx.EVT_KEY_DOWN, self._on_key)

    def natural_width(self):
        """Width that shows the whole label."""
        return self.GetMinSize().width

    def GetValue(self):
        return self._value

    def SetValue(self, value):
        self._value = bool(value)
        self.Refresh(False)

    def _toggle(self):
        self._value = not self._value
        self.Refresh(False)
        event = wx.CommandEvent(wx.EVT_CHECKBOX.typeId, self.GetId())
        event.SetEventObject(self)
        event.SetInt(int(self._value))
        wx.PostEvent(self, event)

    def _on_click(self, event):
        if self.IsEnabled():
            self._toggle()

    def _on_key(self, event):
        if event.GetKeyCode() in (wx.WXK_SPACE, wx.WXK_RETURN) and self.IsEnabled():
            self._toggle()
        else:
            event.Skip()

    def _on_paint(self, event):
        colours = _colours(self)
        dc = buffered_paint_dc(self)
        paint_background(dc, self)
        box = wx.Rect(0, max(0, (self.GetClientSize().height - 16) // 2), 16, 16)
        edge = colours["button"] if self._value else colours["edge"]
        if self.HasFocus():
            edge = colours["text"] if self._value else colours["accent"]
        dc.SetPen(wx.Pen(edge))
        dc.SetBrush(wx.Brush(colours["button"] if self._value else colours["field"]))
        dc.DrawRectangle(box)
        if self._value:
            dc.SetPen(wx.Pen(colours["on_button"], 2))
            dc.DrawLine(box.x + 4, box.y + 8, box.x + 7, box.y + 11)
            dc.DrawLine(box.x + 7, box.y + 11, box.x + 12, box.y + 5)
        dc.SetTextForeground(colours["text"] if shows_enabled(self) else colours["disabled"])
        dc.DrawLabel(self.GetLabel(), wx.Rect(24, 0, max(1, self.GetClientSize().width - 24), self.GetClientSize().height), wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL)


class ThemedTextButton(wx.Control):
    """A compact utility action for glyph insertion and similar controls."""

    def __init__(self, parent, label, callback):
        super().__init__(parent, style=wx.BORDER_NONE | wx.WANTS_CHARS)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetLabel(str(label))
        self.callback = callback
        width, _height = parent.GetTextExtent(self.GetLabel())
        self.SetMinSize(wx.Size(max(28, width + 14), 28))
        prepare_painted_control(self)
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self.Bind(wx.EVT_PAINT, self._on_paint)
        bind_click(self, self._on_click, deferred=True)
        self.Bind(wx.EVT_KEY_DOWN, self._on_key)

    def _on_click(self, event):
        if self.IsEnabled():
            self.callback()

    def _on_key(self, event):
        if event.GetKeyCode() in (wx.WXK_SPACE, wx.WXK_RETURN) and self.IsEnabled():
            self.callback()
        else:
            event.Skip()

    def _on_paint(self, event):
        colours = _colours(self)
        dc = buffered_paint_dc(self)
        paint_background(dc, self)
        rect = self.GetClientRect()
        dc.SetPen(wx.Pen(colours["edge"]))
        dc.SetBrush(wx.Brush(colours["field"]))
        dc.DrawRectangle(rect)
        dc.SetTextForeground(colours["text"])
        dc.DrawLabel(self.GetLabel(), self.GetClientRect(), wx.ALIGN_CENTER)
